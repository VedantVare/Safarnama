"""Decides how to answer a message: plan a trip, ask for missing details, or answer a question."""
import json
import re
import traceback
from contact import contact_card
from itinerary import create_itinerary, trip_to_text
from retriever import collection
from planner import is_named
from vehicles import facts_for_ai, find_vehicles, fleet, vehicle_card
from trip_extractor import ask_for_missing, call_llm, extract_changes, extract_trip_details, find_missing

QUESTION_PROMPT = """You are the travel guide of the app Safarnama, which plans road trips in Maharashtra.
Answer the traveller's latest question like a local friend: direct, specific and warm.

Rules:
- Answer the exact question first. No introduction, no "As an AI", no general advice they didn't ask for
- Use the numbered notes and the current itinerary. Name real places, distances and days from them
- If they don't contain the answer, use general knowledge and set "from_notes" to false
- Never name travel agencies, booking websites, hotels, restaurants or drivers
- Never invent opening hours, prices or phone numbers
- Plain text only. No markdown and no symbols like * or #

Return JSON with exactly these keys:
- "answer": 1 to 3 short sentences
- "points": 0 to 4 useful details, each like {{"title": "2 to 4 words", "text": "one short sentence"}}
- "places": the numbers of up to 3 notes your answer is really about, like [1, 3], or an empty list
- "from_notes": true if the notes or itinerary contained the answer, otherwise false
- "next": 2 short messages the traveller could send next, in their words. Only trip requests with a start,
  a destination in Maharashtra and days, changes to their trip, or questions about a place

Notes from our database:
{notes}

Current itinerary:
{itinerary}

Conversation:
{conversation}
"""


VEHICLE_PROMPT = """You help a traveller of a tours and travels company choose a vehicle with a driver.
Use only these vehicles and facts:
{vehicles}

People travelling: {people}
Their trip: {trip}

Answer the traveller's latest question and return JSON with exactly these keys:
- "vehicles": the ids of the 1 to 4 vehicles that fit best, or every id if they ask about the whole fleet.
  Never pick one with fewer passenger seats than the people travelling
- "answer": 1 to 3 short sentences saying which one suits them and why. Plain text, no symbols like *.
  Do not write any price or number of rupees, because a table with the costs is shown below your answer

Conversation:
{conversation}
"""


def clean(text):
    """Remove formatting symbols like ** and #, in case the AI still uses them."""
    text = re.sub(r"[*`#]+|__", "", str(text))
    return re.sub(r"[ \t]+", " ", text).strip(" -•\n")


def build_conversation(messages):
    """Turn the chat into text for the LLM. A message that failed is left out."""
    lines = []
    for message in messages:
        if message["role"] == "user":
            lines.append(f"User: {message['text']}")
        elif message["kind"] == "error":
            if lines:
                lines.pop()  # forget the user message that failed
        elif message["kind"] == "trip":
            lines.append("Guide: (gave the itinerary)")
        else:
            lines.append(f"Guide: {message['text']}")
    return "\n".join(lines[-40:])


def answer_question(question, conversation, messages):
    """RAG: find the closest places in ChromaDB, then let the LLM answer from them.
    The answer comes back in parts, so the screen can show it as a card with photos."""
    results = collection.query(query_texts=[question], n_results=6)
    documents, metadatas = results["documents"][0], results["metadatas"][0]
    notes = "\n".join(f"{n}. {doc[:500]}" for n, doc in enumerate(documents, start=1))
    trips = [m["text"] for m in messages if m["kind"] == "trip"]
    answer = json.loads(call_llm(QUESTION_PROMPT.format(
        notes=notes, itinerary=trips[-1] if trips else "None yet", conversation=conversation),
        json_mode=True, max_tokens=2000))

    points = [{"title": clean(p.get("title", "")), "text": clean(p["text"])}
              for p in answer.get("points") or [] if isinstance(p, dict) and p.get("text")]
    places = [metadatas[n - 1]["name"] for n in answer.get("places") or []
              if isinstance(n, int) and 1 <= n <= len(metadatas)]
    text = clean(answer.get("answer") or "")
    if not text:
        raise RuntimeError("I couldn't find a good answer. Could you ask it in another way?")
    return {"text": text, "points": points[:4], "places": places[:3],
            "verify": answer.get("from_notes") is not True,
            "next": [clean(n) for n in answer.get("next") or [] if isinstance(n, str)][:2]}


def answer_vehicles(asked, conversation, trip, chosen, people):
    """Answer about vehicles. Python makes the table with the costs, the AI only gives advice in words."""
    found = asked.get("people")
    people = found if isinstance(found, int) and found > 0 else people
    question = conversation.rsplit("User: ", 1)[-1]
    ids = find_vehicles(" , ".join(str(v) for v in asked.get("vehicles") or [])) or find_vehicles(question)
    if len(ids) == 1 and asked.get("choose_vehicle") is True:
        card = vehicle_card(ids, trip, people, chosen=ids[0])
    elif len(ids) > 1:
        card = vehicle_card(ids, trip, people)
    else:
        big_enough = [v["id"] for v in fleet()["vehicles"] if not people or v["passengers"] >= people]
        text, picked = None, []
        if big_enough:
            try:
                answer = json.loads(call_llm(VEHICLE_PROMPT.format(
                    vehicles=facts_for_ai(), people=people or "not told yet", conversation=conversation,
                    trip=f"{trip['start']} to {trip['end']}, {trip['days']} days" if trip else "not planned yet"),
                    json_mode=True, max_tokens=1500))
                picked = [v for v in answer.get("vehicles") or [] if v in big_enough]
                text = clean(answer.get("answer") or "")
                if re.search(r"₹|\bRs\b|rupee", text, re.IGNORECASE):
                    text = None  # prices come only from vehicles.json
            except (RuntimeError, ValueError, AttributeError):
                pass  # the table alone is still a useful answer
        card = vehicle_card(ids or picked or ([chosen] if chosen in big_enough else big_enough), trip, people, text=text)
    card["people"] = people
    return card


def message(kind, text, trip=None, title=None, card=None):
    return {"role": "assistant", "kind": kind, "text": text, "trip": trip, "title": title, "card": card}


def card_message(card):
    """A card for the screen, and the same thing as plain text for the chat history."""
    lines = [card["text"]] + [f"{p['title']}: {p['text']}" for p in card["points"]]
    lines += [", ".join(row) for row in (card.get("table") or {}).get("rows", [])]
    return message("card", "\n".join(lines), card=card)


def mentioned(place, text):
    """Did the traveller really write this place name? Small spelling mistakes are fine."""
    return bool(place) and is_named({"name": text}, [place])


def apply_changes(trip, changes, text):
    """Change the remembered trip. Plain Python, so nothing gets lost by accident."""
    details = dict(trip["details"])
    for key in ("start", "end"):
        if mentioned(changes.get(key), text) and not is_named({"name": details[key]}, [changes[key]]):
            details[key] = changes[key]
    if isinstance(changes.get("days"), int) and changes["days"] > 0:
        details["days"] = changes["days"]

    requests = [(r["place"], r["day"]) for r in changes.get("day_requests") or []
                if isinstance(r, dict) and r.get("place") and isinstance(r.get("day"), int)]
    remove = [n for n in changes.get("remove") or [] if isinstance(n, str)]
    add = [n for n in (changes.get("add") or []) + [place for place, _ in requests]
           if isinstance(n, str) and not is_named({"name": n}, remove)]
    # A new wish replaces an old one about the same place
    must = [n for n in details.get("must_visit") or [] if not is_named({"name": n}, remove)]
    avoid = [n for n in details.get("avoid") or [] if not is_named({"name": n}, add)]
    details["must_visit"] = list(dict.fromkeys(must + add))
    details["avoid"] = list(dict.fromkeys(avoid + remove))
    old_requests = [(p, d) for p, d in details.get("day_requests") or []
                    if not is_named({"name": p}, remove + [place for place, _ in requests])]
    details["day_requests"] = old_requests + requests

    if changes.get("more_places"):
        details["packed"], details["relaxed"] = True, False
    if changes.get("relaxed") is not None:
        details["relaxed"] = bool(changes["relaxed"])
        if details["relaxed"]:
            details["packed"] = False
    if changes.get("interests"):
        details["interests"] = changes["interests"]
    if isinstance(changes.get("people"), int) and changes["people"] > 0:
        details["people"] = changes["people"]
    return details


def understand(messages):
    """Return (intent, trip details, the earlier trip or None)."""
    last = next((i for i in range(len(messages) - 1, -1, -1) if messages[i].get("trip")), None)
    if last is None:
        details = extract_trip_details(build_conversation(messages))
        return details.get("intent"), details, None

    trip = messages[last]["trip"]
    since = build_conversation(messages[last + 1:])
    text = " ".join(m["text"] for m in messages[last + 1:] if m["role"] == "user")
    changes = extract_changes(trip, since)
    if changes.get("intent") in ("question", "contact"):
        return changes["intent"], None, trip
    if changes.get("intent") == "vehicle":
        return "vehicle", changes, trip
    both_new = all(mentioned(changes.get(key), text) and not is_named({"name": trip[key]}, [changes[key]])
                   for key in ("start", "end"))
    if changes.get("intent") == "new_trip" or both_new:
        details = extract_trip_details(since)
        end = details.get("end")
        if end and not is_named({"name": trip["end"]}, [end]):
            return "plan", details, None
    return "plan", apply_changes(trip, changes, text), trip


def reply_to(messages, vehicle=None, people=None):
    """Work out the answer to the last message of a chat.
    vehicle and people: what the traveller already chose on the screen, if anything."""
    question = messages[-1]["text"]
    conversation = build_conversation(messages)
    try:
        intent, details, earlier = understand(messages)
        print("UNDERSTOOD:", intent, details)
        if intent == "question":
            return card_message(answer_question(question, conversation, messages))
        if intent == "contact":
            return card_message(contact_card(earlier, vehicle))
        if intent == "vehicle":
            return card_message(answer_vehicles(details, conversation, earlier, vehicle, people))
        missing = find_missing(details)
        if missing:
            return message("text", ask_for_missing(missing))

        earlier_stops = [s["name"] for s in earlier["stops"]] if earlier else []
        trip = create_itinerary(details, conversation, earlier_stops=earlier_stops)
        days = len(trip["days"])
        title = f"{trip['start']} to {trip['end']}, {days} day{'s' if days > 1 else ''}"
        return message("trip", trip_to_text(trip), trip, title)
    except json.JSONDecodeError:
        problem = "The AI sent an answer I couldn't read. Send your message again."
    except (RuntimeError, ValueError) as error:
        problem = str(error)  # our own messages, written for the traveller
    except Exception:
        traceback.print_exc()  # the details go to the log, not to the screen
        problem = "Something went wrong on our side. Send your message again."
    return message("error", problem)