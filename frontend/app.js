// The whole frontend. It sends the chat to /api/reply, draws the answer, and saves the chat in the browser.

// The signboards on the first screen
const SIGNS = [
  { place: "Malvan", about: "Konkan coast, 7 days from Mumbai", ask: "7 days from Mumbai to Malvan, exploring all of Konkan on the way" },
  { place: "Mahabaleshwar", about: "Hills and forts, 3 days from Pune", ask: "3 days from Pune to Mahabaleshwar" },
  { place: "Bhimashankar", about: "Temples and ghats, 5 days from Mumbai", ask: "5 days from Mumbai to Bhimashankar and the places around it" },
];

// Suggestions for From and To. Any other town works too
const TOWNS = ["Ahilyanagar", "Akola", "Alibag", "Amravati", "Baramati", "Beed", "Chandrapur", "Chhatrapati Sambhajinagar",
  "Chiplun", "Dapoli", "Dharashiv", "Dhule", "Ganpatipule", "Igatpuri", "Jalgaon", "Karad", "Kolhapur", "Latur", "Lonavala",
  "Mahabaleshwar", "Malvan", "Matheran", "Mumbai", "Nagpur", "Nanded", "Nashik", "Palghar", "Panchgani", "Pandharpur",
  "Pune", "Ratnagiri", "Sangli", "Satara", "Sawantwadi", "Shirdi", "Solapur", "Tarkarli", "Thane", "Wai", "Wardha"];

// One colour per day, used for the day's stone, pins and road
const DAY_COLOURS = ["#0c5a45", "#b0432b", "#1f6a94", "#7a3f8f", "#855e00", "#a62a5b", "#46601c"];
const dayColour = (number) => DAY_COLOURS[(number - 1) % DAY_COLOURS.length];

const $ = (id) => document.getElementById(id);
let currentChat = null;      // id of the open chat, or null for a new one
let waitingChats = new Set(); // chats that are waiting for an answer

// ---------- Small helpers ----------

// Make an HTML element. Text is always set as text, never as HTML, so it is safe to show.
function make(tag, className, text) {
  const element = document.createElement(tag);
  if (className) element.className = className;
  if (text !== undefined) element.textContent = text;
  return element;
}

// The part of a message the server needs. For a trip: its details and stops, without the map
function forServer({ role, kind, text, trip }) {
  if (!trip) return { role, kind, text };
  const days = trip.days.length;
  const stops = trip.days.flatMap((day) =>
    day.rows.filter((row) => row.type === "visit").map((row) => ({ name: row.title, day: day.number })));
  const details = trip.details || { start: trip.start, end: trip.end, days };
  return { role, kind, text, trip: { start: trip.start, end: trip.end, days, stops, details } };
}

// Ask the server for the next message
async function askServer(messages) {
  let response;
  try {
    response = await fetch("/api/reply", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ messages: messages.slice(-60).map(forServer) }),
    });
  } catch {
    throw new Error("Can't reach the server. Check your internet, then try again.");
  }
  if (!response.ok) {
    const problem = await response.json().catch(() => ({}));
    throw new Error(typeof problem.detail === "string" ? problem.detail : "The server could not answer. Try again.");
  }
  return response.json();
}

// ---------- Saved chats: kept in this browser only, so visitors never see each other's trips ----------

const STORE = "travel-chats";
let chats = [];
try { chats = JSON.parse(localStorage.getItem(STORE)) || []; } catch { chats = []; }

function saveChats() {
  chats.sort((a, b) => b.updated - a.updated);
  // If the browser's storage is full, drop the oldest chats until it fits
  for (let keep = chats.length; keep > 0; keep--) {
    try {
      localStorage.setItem(STORE, JSON.stringify(chats.slice(0, keep)));
      return;
    } catch { /* too big, or storage is blocked: try with one chat less */ }
  }
  try { localStorage.removeItem(STORE); } catch { /* storage is blocked */ }
}

function findChat(id) {
  return chats.find((chat) => chat.id === id);
}

function shorten(text) {
  return text.length <= 40 ? text : text.slice(0, 40).replace(/\s+\S*$/, "") + "...";
}

function scrollToElement(element) {
  element.scrollIntoView({ block: "start", behavior: "auto" });
}

// ---------- Top bar ----------

function loadChats() {
  $("chat-list").replaceChildren(...chats.map(chatItem));
  $("no-trips").hidden = chats.length > 0;
}

function chatItem(chat) {
  const item = make("li", chat.id === currentChat ? "current" : "");
  const open = make("button", "open", chat.title);
  open.type = "button";
  if (chat.id === currentChat) open.setAttribute("aria-current", "true");
  open.onclick = () => openChat(chat.id);

  // Deleting needs two clicks, so nobody loses a trip by accident
  const remove = make("button", "delete", "Delete");
  remove.type = "button";
  remove.setAttribute("aria-label", `Delete ${chat.title}`);
  remove.onclick = () => {
    if (!remove.classList.contains("sure")) {
      remove.classList.add("sure");
      remove.textContent = "Sure?";
      remove.onblur = () => { remove.classList.remove("sure"); remove.textContent = "Delete"; };
      return;
    }
    chats = chats.filter((c) => c.id !== chat.id);
    saveChats();
    if (chat.id === currentChat) goHome();
    else loadChats();
  };
  item.append(open, remove);
  return item;
}

function showTrips(open) {
  $("trips-panel").hidden = !open;
  $("open-trips").setAttribute("aria-expanded", open);
}

// Contact details come straight from our server, so this works without the AI
async function showContact() {
  const trip = latestTrip();
  const about = trip ? "?" + new URLSearchParams({ start: trip.start, end: trip.end, days: trip.days.length }) : "";
  let card;
  try {
    const response = await fetch("/api/contact" + about);
    if (!response.ok) throw new Error();
    card = await response.json();
  } catch {
    card = { title: "Contact us", text: "The contact details didn't load. Check your internet, then try again.", points: [] };
  }
  $("contact-card").replaceChildren(answerCard(card));
  $("contact").showModal();
}

// ---------- The two screens ----------

function goHome() {
  currentChat = null;
  history.replaceState(null, "", location.pathname);
  $("desk").hidden = true;
  $("home").hidden = false;
  showTrips(false);
  loadChats();
}

// Open the guide and the plan, empty
function openDesk() {
  $("home").hidden = true;
  $("desk").hidden = false;
  showTrips(false);
  $("messages").replaceChildren();
  say("Namaskar! Tell me where you start, where you want to go and for how many days. You can also ask me about any place in Maharashtra.");
  showBoard(null);
  showTab("guide");
  updateControls();
}

function openChat(id) {
  const chat = findChat(id);
  if (!chat) { goHome(); return; }
  currentChat = id;
  history.replaceState(null, "", "#" + id); // so a page reload opens the same trip
  openDesk();
  let last;
  for (const message of chat.messages) last = showMessage(message);
  if (waitingChats.has(id)) last = showWaiting();
  const trip = latestTrip();
  if (trip) { showBoard(trip); showTab("plan"); }
  loadChats();
  updateControls();
  if (last) scrollToElement(last);
}

// On a phone there is room for only one side at a time
function showTab(name) {
  $("desk").dataset.tab = name;
  $("tab-guide").setAttribute("aria-pressed", name === "guide");
  $("tab-plan").setAttribute("aria-pressed", name === "plan");
}

function latestTrip() {
  return findChat(currentChat)?.messages.findLast((message) => message.kind === "trip")?.trip;
}

// Show a trip on the right side. null means there is no plan yet
function showBoard(trip) {
  document.querySelectorAll(".ticket").forEach((ticket) => ticket.setAttribute("aria-pressed", ticket.trip === trip));
  if (!trip) {
    const empty = make("div", "empty");
    empty.append(make("p", "", "Your plan appears here, day by day, with the road on a map."));
    $("board").replaceChildren(empty);
    return;
  }
  const isLatest = trip === latestTrip();
  const parts = [tripCard(trip, isLatest)];
  if (!isLatest) {
    const old = make("p", "old-version", "This is an earlier version of your plan. ");
    const back = make("button", "", "Show the latest");
    back.type = "button";
    back.onclick = () => showBoard(latestTrip());
    old.append(back);
    parts.unshift(old);
  }
  $("board").replaceChildren(...parts);
  $("board").scrollTop = 0;
}

async function send(text) {
  text = text.trim();
  if (!text || waitingChats.has(currentChat)) return;

  let chat = findChat(currentChat);
  if (!chat) {
    chat = { id: String(Date.now()), title: shorten(text), updated: Date.now(), messages: [] };
    chats.push(chat);
    currentChat = chat.id;
    history.replaceState(null, "", "#" + chat.id);
    openDesk();
  }
  chat.messages.push({ role: "user", kind: "text", text });
  chat.updated = Date.now();
  waitingChats.add(chat.id);
  saveChats();
  loadChats();
  updateControls();
  showTab("guide");
  showMessage(chat.messages.at(-1));
  scrollToElement(showWaiting());

  let answer;
  try {
    answer = await askServer(chat.messages);
  } catch (error) {
    answer = { role: "assistant", kind: "error", text: error.message };
  }
  waitingChats.delete(chat.id);
  if (!findChat(chat.id)) return; // the trip was deleted while we were waiting
  chat.messages.push(answer);
  if (answer.title) chat.title = answer.title;
  chat.updated = Date.now();
  saveChats();
  loadChats();
  if (currentChat !== chat.id) return;
  document.querySelectorAll(".waiting").forEach((element) => element.remove());
  scrollToElement(showMessage(answer, text));
  if (answer.kind === "trip") { showBoard(answer.trip); showTab("plan"); }
  updateControls();
}

// The send button, and one-tap wishes that fit the current plan
function updateControls() {
  const waiting = waitingChats.has(currentChat);
  $("send").disabled = !$("input").value.trim() || waiting;
  $("board").classList.toggle("busy", waiting);
  const trip = latestTrip();
  const wishes = [];
  if (trip) {
    wishes.push("Add more places", "Make it more relaxed");
    if (trip.days.length < 15) wishes.push(`Make it ${trip.days.length + 1} days`);
  }
  $("quick").replaceChildren(...wishes.map((wish) => {
    const button = make("button", "", wish);
    button.type = "button";
    button.disabled = waiting;
    button.onclick = () => send(wish);
    return button;
  }));
}

// ---------- Talking with the guide ----------

function addToGuide(element, fromGuide = true) {
  const row = make("div", fromGuide ? "from-guide" : "from-you");
  if (fromGuide) {
    const face = make("img", "face");
    face.src = "guide.svg";
    face.alt = "";
    row.append(face);
  }
  row.append(element);
  $("messages").append(row);
  return row;
}

function say(text) {
  return addToGuide(make("p", "speech", text));
}

function showWaiting() {
  const element = make("div", "speech");
  const road = make("div", "road");
  road.append(make("span", "bus"));
  const text = make("p", "", "Checking places and roads…");
  element.append(text, road);
  const row = addToGuide(element);
  row.classList.add("waiting");
  // The free server sleeps when nobody uses it, and the first answer is slow
  setTimeout(() => { text.textContent = "Still working. The first answer can take up to a minute while the server wakes up."; }, 9000);
  return row;
}

function showMessage(message, question) {
  if (message.role === "user") return addToGuide(make("p", "wish", message.text), false);
  if (message.kind === "trip") return addToGuide(tripTicket(message.trip));
  if (message.kind === "card") return addToGuide(answerCard(message.card));

  const element = make("div", `speech ${message.kind}`, message.text.replace(/\*\*/g, "")); // old answers may contain **
  if (message.kind === "error" && question) {
    const retry = make("button", "", "Send again");
    retry.type = "button";
    retry.onclick = () => send(question);
    element.append(retry);
  }
  return addToGuide(element);
}

// A plan in the conversation is a ticket. Press it to see that version on the right
function tripTicket(trip) {
  const ticket = make("button", "ticket");
  ticket.type = "button";
  ticket.trip = trip;
  const count = trip.days.length;
  ticket.append(make("strong", "", `${trip.start} to ${trip.end}`),
    make("span", "", `${count} day${count === 1 ? "" : "s"}, ${trip.stops.length} stops, ${tripKm(trip)} km`));
  if (trip.note) ticket.append(make("span", "changes", trip.note));
  ticket.onclick = () => { showBoard(trip); showTab("plan"); };
  return ticket;
}

function tripKm(trip) {
  return trip.days.reduce((sum, day) => sum + day.km, 0);
}

// ---------- Answers and contact details ----------

function answerCard(card) {
  const element = make("article", "answer");
  if (card.title) element.append(make("h2", "", card.title));
  element.append(make("p", "lead", card.text));

  if (card.places?.length) {
    const photos = make("div", "places");
    for (const name of new Set(card.places)) {
      const place = make("figure", "place-card");
      place.dataset.place = name;
      place.append(make("figcaption", "", name));
      photos.append(place);
    }
    element.append(photos);
    addPhotos(element, card.places);
  }
  if (card.points.length) {
    const list = make("dl", "points");
    for (const point of card.points) {
      const row = make("div");
      if (point.title) row.append(make("dt", "", point.title));
      row.append(make("dd", "", point.text));
      list.append(row);
    }
    element.append(list);
  }
  if (card.verify) element.append(make("p", "verify", "This comes from general knowledge, not our own place data. Check it before you travel."));

  if (card.buttons?.length) {
    const buttons = make("div", "contact-buttons");
    for (const { label, link } of card.buttons) {
      if (!/^(https:\/\/wa\.me\/|tel:|mailto:)/.test(link)) continue;
      const button = make("a", "", label);
      button.href = link;
      if (link.startsWith("https:")) { button.target = "_blank"; button.rel = "noopener"; }
      buttons.append(button);
    }
    element.append(buttons);
  }
  if (card.next?.length) {
    const next = make("div", "next");
    for (const text of card.next) {
      const button = make("button", "", text);
      button.type = "button";
      button.onclick = () => send(text);
      next.append(button);
    }
    element.append(next);
  }
  return element;
}

// ---------- The itinerary ----------

function tripCard(trip, canChange) {
  const card = make("article", "trip");
  const head = make("header", "trip-head");
  // Photos of a few stops. Places without a photo stay hidden
  const banner = make("div", "banner");
  const step = Math.max(1, Math.floor(trip.stops.length / 5));
  for (const name of trip.stops.filter((_, i) => i % step === 0).slice(0, 5)) {
    const photo = make("figure", "place-card");
    photo.dataset.place = name;
    photo.append(make("figcaption", "", name));
    banner.append(photo);
  }
  head.append(banner, make("h2", "", `${trip.start} to ${trip.end}`));
  const facts = make("ul", "facts");
  for (const [number, unit] of [[trip.days.length, "days"], [trip.stops.length, "stops"], [tripKm(trip), "km there and back"]]) {
    const fact = make("li");
    fact.append(make("b", "", String(number)), ` ${number === 1 ? unit.replace(/s$/, "") : unit}`);
    facts.append(fact);
  }
  head.append(facts);
  if (trip.note) head.append(make("p", "note", trip.note));

  const mapBox = make("div", "trip-map");
  const mapElement = make("div", "map");
  const mapBar = make("div", "map-bar");
  const mapLabel = make("span", "", "Whole trip");
  const wholeTrip = make("button", "", "Show whole trip");
  wholeTrip.type = "button";
  wholeTrip.hidden = true;
  mapBar.append(mapLabel, wholeTrip);
  mapBox.append(mapElement, mapBar);

  const stones = [];
  const map = tripMap(mapElement, trip);
  const showDay = (number) => {
    stones.forEach((stone, i) => stone.setAttribute("aria-pressed", i + 1 === number));
    mapLabel.textContent = number ? `Day ${number}` : "Whole trip";
    wholeTrip.hidden = !number;
    map.showDay(number);
  };
  wholeTrip.onclick = () => showDay(null);

  const days = make("div", "days");
  for (const day of trip.days) {
    const section = make("section", "day");
    section.style.setProperty("--day", dayColour(day.number));
    const stone = make("button", "stone");
    stone.type = "button";
    stone.setAttribute("aria-label", `Show day ${day.number} on the map, ${day.km} km`);
    stone.setAttribute("aria-pressed", "false");
    const distance = make("span", "", String(day.km));
    distance.append(make("small", "", "km"));
    stone.append(make("b", "", `Day ${day.number}`), distance);
    stone.onclick = () => showDay(stone.getAttribute("aria-pressed") === "true" ? null : day.number);
    stones.push(stone);
    section.append(stone, dayDetails(day, trip, map, canChange));
    days.append(section);
  }

  const tips = make("section", "tips");
  tips.append(make("h3", "", "Before you go"));
  const list = make("ul");
  trip.tips.forEach((tip) => list.append(make("li", "", tip)));
  tips.append(list);

  card.append(head, mapBox, days, tips);
  addPhotos(card, trip.stops);
  return card;
}

function dayDetails(day, trip, map, canChange) {
  const box = make("div");
  if (!day.rows.length) {
    box.append(make("p", "", "Free day. Rest, or explore at your own pace."));
    return box;
  }
  const rows = make("ol", "rows");
  for (const row of day.rows) {
    const item = make("li", `row ${row.type}`);
    item.append(make("time", "", row.time));
    const content = make("div");
    if (row.type === "visit") {
      const place = make("button", "place");
      place.type = "button";
      place.append(make("span", "pin", String(row.number)), make("span", "place-name", row.title));
      place.onclick = () => map.showStop(row.number);
      const about = make("p", "", row.about + " ");
      about.append(make("span", "length", `Allow ${row.duration}.`));
      if (canChange && row.title !== trip.end) {
        const remove = make("button", "remove", "Remove");
        remove.type = "button";
        remove.setAttribute("aria-label", `Remove ${row.title} from the plan`);
        remove.onclick = () => send(`Remove ${row.title}`);
        about.append(" ", remove);
      }
      content.append(place, about);
      item.dataset.place = row.title;
    } else if (row.type === "drive") {
      content.textContent = `${row.title}, ${row.km} km, about ${row.duration}`;
    } else {
      content.textContent = row.title;
    }
    item.append(content);
    rows.append(item);
  }
  box.append(rows);

  const visits = day.rows.filter((row) => row.type === "visit");
  if (visits.length) {
    const end = make("p", "day-end");
    const link = make("a", "", "Open this day in Google Maps");
    link.href = googleMapsLink(day, visits, trip);
    link.target = "_blank";
    link.rel = "noopener";
    end.append(link);
    box.append(end);
  }
  return box;
}

// Directions from last night's stop, through today's stops
function googleMapsLink(day, visits, trip) {
  const point = (row) => `${row.lat},${row.lon}`;
  const earlier = trip.days.slice(0, day.number - 1).flatMap((d) => d.rows).filter((r) => r.type === "visit");
  const home = trip.map.home.join(",");
  const stops = [earlier.length ? point(earlier.at(-1)) : home, ...visits.map(point)];
  if (day.rows.at(-1).type === "home") stops.push(home);
  const url = new URL("https://www.google.com/maps/dir/");
  url.searchParams.set("api", "1");
  url.searchParams.set("travelmode", "driving");
  url.searchParams.set("origin", stops[0]);
  url.searchParams.set("destination", stops.at(-1));
  if (stops.length > 2) url.searchParams.set("waypoints", stops.slice(1, -1).join("|"));
  return url.href;
}

// ---------- Photos ----------

// Most places in our data are named after their Wikipedia page, so Wikipedia can give us a photo.
// It returns only freely licensed ones. A place without a photo simply shows its text.
async function addPhotos(card, names) {
  const url = new URL("https://en.wikipedia.org/w/api.php");
  url.search = new URLSearchParams({
    action: "query", format: "json", formatversion: "2", origin: "*", redirects: "1",
    prop: "pageimages", piprop: "thumbnail|name", pithumbsize: "500", pilimit: "50",
    titles: names.slice(0, 50).join("|"),
  });
  let query;
  try {
    query = (await (await fetch(url)).json()).query;
  } catch {
    return; // no photos today, the plan still works
  }
  if (!query) return;
  const finalName = {}; // Wikipedia may have moved "Sinhagad" to "Sinhagad Fort"
  for (const change of [...(query.normalized || []), ...(query.redirects || [])]) finalName[change.from] = change.to;
  const pages = new Map(query.pages.map((page) => [page.title, page]));

  for (const item of card.querySelectorAll("[data-place]")) {
    let title = item.dataset.place;
    for (let i = 0; i < 3 && finalName[title]; i++) title = finalName[title];
    const page = pages.get(title);
    if (!page?.thumbnail) continue;
    const image = make("img");
    image.src = page.thumbnail.source;
    image.alt = item.dataset.place;
    image.loading = "lazy";
    const credit = make("a", "photo");
    credit.href = "https://commons.wikimedia.org/wiki/File:" + encodeURIComponent(page.pageimage);
    credit.target = "_blank";
    credit.rel = "noopener";
    credit.title = "See the photographer and licence";
    credit.append(image, make("span", "", "Photo credit"));
    image.onerror = () => { credit.remove(); item.classList.remove("with-photo"); };
    item.classList.add("with-photo");
    item.append(credit);
  }
}

// ---------- The map ----------

// Cut the road into one piece per day, by finding where the road passes each day's last stop
function roadByDay(trip) {
  const line = trip.map.line;
  const pieces = [];
  let from = 0;
  for (const day of trip.days) {
    const last = day.rows.filter((row) => row.type === "visit").at(-1);
    let to = from;
    if (day.number === trip.days.length) {
      to = line.length - 1;
    } else if (last) {
      const distance = ([lat, lon]) => Math.hypot(lat - last.lat, lon - last.lon);
      const rest = line.slice(from);
      const closest = Math.min(...rest.map(distance));
      to = from + rest.findIndex((point) => distance(point) <= closest + 0.004); // the first time it gets there
    }
    pieces.push({ day: day.number, points: line.slice(from, to + 1) });
    from = to;
  }
  return pieces.filter((piece) => piece.points.length > 1);
}

function tripMap(element, trip) {
  const stops = trip.days.flatMap((day) =>
    day.rows.filter((row) => row.type === "visit").map((row) => ({ ...row, day: day.number })));
  const markers = new Map();
  let map = null;
  let wanted = null; // what to show once the map exists

  const roads = new Map(); // day number -> its road on the map

  function pin(text, extra = "", colour = "") {
    const dot = make("span", `pin ${extra}`, text);
    if (colour) dot.style.background = colour;
    return L.divIcon({ className: "pin-box", html: dot.outerHTML, iconSize: [30, 30] });
  }

  function label(title, detail) {
    const box = make("div");
    box.append(make("strong", "", title), make("div", "", detail));
    return box;
  }

  function create() {
    map = L.map(element, { scrollWheelZoom: false, zoomSnap: 0.5 });
    map.fitBounds(L.latLngBounds([...trip.map.line, trip.map.home]), { animate: false }); // a map needs a position first
    L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
      maxZoom: 18,
      attribution: '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors, routes by OSRM',
    }).addTo(map);
    L.polyline(trip.map.line, { color: "#ffffff", weight: 9 }).addTo(map);
    for (const piece of roadByDay(trip)) {
      roads.set(piece.day, L.polyline(piece.points, { color: dayColour(piece.day), weight: 5 }).addTo(map));
    }
    L.marker(trip.map.home, { icon: pin("S", "start"), title: `Start: ${trip.start}`, alt: `Start: ${trip.start}` })
      .bindPopup(label(trip.start, "Start and end")).addTo(map);
    for (const stop of stops) {
      const marker = L.marker([stop.lat, stop.lon], { icon: pin(String(stop.number), "", dayColour(stop.day)), title: stop.title, alt: stop.title })
        .bindPopup(label(stop.title, `Day ${stop.day}, ${stop.time}`)).addTo(map);
      markers.set(stop.number, marker);
    }
    if (wanted) wanted(); else showDay(null);
  }

  function showDay(number) {
    if (!map) { wanted = () => showDay(number); return; }
    map.closePopup();
    const chosen = stops.filter((stop) => !number || stop.day === number);
    for (const stop of stops) {
      markers.get(stop.number).getElement().classList.toggle("faded", !chosen.includes(stop));
    }
    for (const [day, road] of roads) road.setStyle({ opacity: !number || day === number ? 1 : 0.2 });
    const points = chosen.map((stop) => [stop.lat, stop.lon]);
    if (number && roads.has(number)) points.push(...roads.get(number).getLatLngs());
    if (!number || !points.length) points.push(...trip.map.line, trip.map.home);
    map.fitBounds(L.latLngBounds(points), { padding: [28, 28], maxZoom: 13, animate: false });
  }

  function showStop(number) {
    if (!map) { wanted = () => showStop(number); return; }
    const marker = markers.get(number);
    marker.getElement().classList.remove("faded");
    map.setView(marker.getLatLng(), Math.max(map.getZoom(), 11), { animate: false });
    marker.openPopup();
    if (element.getBoundingClientRect().bottom < 0) element.scrollIntoView({ block: "center" });
  }

  // Build the map only when it comes into view, so a long chat stays fast
  new IntersectionObserver((entries, observer) => {
    if (entries.some((entry) => entry.isIntersecting)) {
      observer.disconnect();
      create();
    }
  }).observe(element);

  return { showDay, showStop };
}

// ---------- Start ----------

$("composer").onsubmit = (event) => {
  event.preventDefault();
  if ($("send").disabled) return;
  const text = $("input").value;
  $("input").value = "";
  resizeInput();
  send(text);
};

function resizeInput() {
  $("input").style.height = "auto";
  $("input").style.height = $("input").scrollHeight + "px";
}

$("input").oninput = () => { resizeInput(); $("send").disabled = !$("input").value.trim() || waitingChats.has(currentChat); };
$("input").onkeydown = (event) => {
  // Enter sends. Shift+Enter makes a new line. Ignore Enter while typing Marathi with an input tool
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    $("composer").requestSubmit();
  }
};
// The planner form writes a sentence, so the guide understands it like any other message
$("planner").onsubmit = (event) => {
  event.preventDefault();
  const form = new FormData($("planner"));
  const days = Number(form.get("days"));
  let text = `${days} day${days === 1 ? "" : "s"} from ${form.get("from").trim()} to ${form.get("to").trim()}`;
  if (form.get("way")) text += ", exploring the places on the way";
  const likes = form.getAll("like");
  if (likes.length) text += `. I like ${likes.join(" and ")}`;
  send(text);
};
$("fewer").onclick = () => $("days").stepDown();
$("more").onclick = () => $("days").stepUp();
for (const town of TOWNS) {
  const option = make("option");
  option.value = town;
  $("towns").append(option);
}
for (const sign of SIGNS) {
  const button = make("button", "sign");
  button.type = "button";
  button.append(make("strong", "", sign.place), make("span", "", sign.about));
  button.onclick = () => send(sign.ask);
  $("signs").append(button);
}

$("describe").onclick = () => { openDesk(); $("input").focus(); };
$("brand").onclick = goHome;
$("new-trip").onclick = goHome;
$("open-trips").onclick = (event) => { event.stopPropagation(); showTrips($("trips-panel").hidden); };
$("trips-panel").onclick = (event) => event.stopPropagation();
document.addEventListener("click", () => showTrips(false));
document.addEventListener("keydown", (event) => { if (event.key === "Escape") showTrips(false); });
$("open-contact").onclick = showContact;
$("close-contact").onclick = () => $("contact").close();
$("tab-guide").onclick = () => showTab("guide");
$("tab-plan").onclick = () => showTab("plan");

if (location.hash.length > 1) openChat(location.hash.slice(1));
else goHome();