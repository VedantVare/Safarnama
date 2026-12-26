"""Prints the plan. Python writes every fact (times, distances, order). The LLM only adds descriptions and tips."""
import json
from trip_extractor import call_llm
from planner import plan_trip, is_named, DAY_HOURS
from retriever import get_coordinates
from travel import route_line

DESCRIBE_PROMPT = """You are a friendly Maharashtra travel guide.
For each numbered stop, write ONE short sentence saying what it is and why it is worth visiting.

Rules:
- Use only the notes. Do not add facts, sights, activities, opening hours, prices or hotels
- Use your own words, and leave out claims like "largest" or "highest"
- If the notes say a place is on an island, say it needs a boat
- If there are no useful notes, write "I don't have details about this place."

Also write 2 or 3 short practical tips for this trip. Use the conversation for wishes like food or budget.
Do not give drive times. Do not mention weather or seasonal food unless the traveller gave dates.
If a stop is a sea fort or on an island, one tip must say to check boat timings.

Return JSON like this example, with every stop number:
{{"descriptions": {{"1": "...", "2": "..."}}, "tips": ["...", "..."]}}

Stops:
{stops}

Conversation:
{conversation}
"""

MAX_CHARS = 350  # per place, keeps the prompt small enough for Groq's free limits


def shorten(text, limit=MAX_CHARS):
    """Cut a description after a whole sentence, never in the middle of a word."""
    if len(text) <= limit:
        return text
    cut = text[:limit]
    if ". " in cut:
        return cut[:cut.rindex(". ") + 1]
    return cut[:cut.rindex(" ")] + "..."


def get_descriptions(stops, conversation):
    """Ask the LLM for one sentence per stop. If that fails, the plan is still shown with our own text."""
    notes = "\n".join(f"{n}. {shorten(s['text'])}" for n, s in enumerate(stops, start=1))
    try:
        answer = json.loads(call_llm(DESCRIBE_PROMPT.format(stops=notes, conversation=conversation),
                                     json_mode=True, max_tokens=4000))
        written = answer.get("descriptions") or {}
        tips = [str(t) for t in answer.get("tips") or []]
    except (RuntimeError, ValueError, AttributeError):
        written, tips = {}, []
    return [str(written.get(str(n)) or shorten(s["text"].split("): ", 1)[-1], 160))
            for n, s in enumerate(stops, start=1)], tips


def duration(hours):
    minutes = round(hours * 60 / 5) * 5
    h, m = divmod(minutes, 60)
    return " ".join(part for part in (f"{h} h" if h else "", f"{m} min" if m else "") if part) or "a few min"


def clock(hours):
    minutes = round(hours * 60 / 5) * 5
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def build_days(plan, start, descriptions):
    """Turn the plan into a timetable. Each day starts at 08:00 and has an hour for lunch.
    Returns a list of days, and each day has rows like a drive, a visit or lunch."""
    everything = [s for day in plan for s in day]
    texts = iter(descriptions)
    days, done, stop_number = [], 0, 0

    for number, day in enumerate(plan, start=1):
        rows, now, had_lunch = [], 8.0, False
        next_stop = start

        def lunch():
            nonlocal now, had_lunch
            if now >= 12.5 and not had_lunch:
                rows.append({"type": "lunch", "time": clock(now), "title": "Lunch break"})
                now, had_lunch = now + 1, True

        for s in day:
            done += 1
            lunch()
            next_stop = next((x["name"] for x in everything[done:] if x["text"]), start)
            if s["kind"] == "halt":
                title = f"Drive towards {next_stop}"
            elif s["kind"] == "home":
                title = f"Drive back to {start}"
            else:
                title = f"Drive to {s['name'].removeprefix('Arrive at ')}"
            if s["drive_hours"] >= 0.05:
                rows.append({"type": "drive", "time": clock(now), "title": title,
                             "km": round(s["drive_km"]), "duration": duration(s["drive_hours"])})
                now += s["drive_hours"]
            if s["kind"] == "home":
                rows.append({"type": "home", "time": clock(now), "title": f"Reach {start}"})
            if s["text"]:
                lunch()
                stop_number += 1
                rows.append({"type": "visit", "time": clock(now), "title": s["name"], "number": stop_number,
                             "duration": duration(s["visit_hours"]), "about": next(texts),
                             "lat": s["lat"], "lon": s["lon"]})
                now += s["visit_hours"]

        stay = None
        if number < len(plan) and day:
            if day[-1]["kind"] == "halt":
                stay = f"a town about here on the route to {next_stop}"
            else:
                stay = f"in or near {day[-1]['name'].removeprefix('Arrive at ')}"
        days.append({"number": number, "rows": rows, "stay": stay,
                     "driving": duration(sum(s["drive_hours"] for s in day)) if day else None,
                     "km": round(sum(s["drive_km"] for s in day))})
    return days


def create_itinerary(details, conversation, with_map=True, earlier_stops=()):
    """Plan the trip and return everything the screen needs, as a dictionary."""
    start = details["start"]
    days = int(details["days"])
    notes = []
    plan = plan_trip(start, details["end"], days, details.get("interests") or [],
                     around=bool(details.get("around")),
                     on_the_way=bool(details.get("on_the_way")),
                     region=details.get("region"),
                     must_visit=details.get("must_visit") or [],
                     avoid=details.get("avoid") or [],
                     relaxed=bool(details.get("relaxed")),
                     packed=bool(details.get("packed")),
                     keep=earlier_stops,
                     day_requests=details.get("day_requests") or [],
                     notes=notes)
    stops = [s for day in plan for s in day if s["text"]]
    # Remember only the day wishes that worked, so we don't repeat the same "doesn't fit" message
    details = {**details, "day_requests": [
        (name, day) for name, day in details.get("day_requests") or []
        if 1 <= day <= len(plan) and any(is_named(s, [name]) for s in plan[day - 1])]}
    descriptions, tips = get_descriptions(stops, conversation)
    tips.append("Drive times are estimates. Check a map app before you leave.")

    names = [s["name"] for s in stops]
    if earlier_stops:  # tell the traveller what is different now
        added = [n for n in names if n not in earlier_stops]
        removed = [n for n in earlier_stops if n not in names]
        if removed:
            notes.insert(0, f"Removed: {'; '.join(removed)}.")
        if added:
            notes.insert(0, f"Added: {'; '.join(added)}.")
    driving = sum(s["drive_hours"] for day in plan for s in day)
    if driving > days * DAY_HOURS / 2:
        notes.append(f"About {driving:.0f} hours of this trip is driving. "
                     "Consider adding days, or going by train or flight.")

    trip = {"start": start, "end": details["end"], "stops": names,
            "days": build_days(plan, start, descriptions), "tips": tips, "note": " ".join(notes) or None,
            "details": details}  # remembered, so the next message can change this trip
    if with_map:
        home = get_coordinates(start)
        points = [home] + [(s["lat"], s["lon"]) for s in stops] + [home]
        trip["map"] = {"home": home, "line": route_line(points)}
    return trip


def trip_to_text(trip):
    """The same itinerary as plain text, for the terminal and for the LLM to read."""
    lines = ["Route: " + " → ".join([trip["start"]] + trip["stops"] + [trip["start"]])]
    for day in trip["days"]:
        lines.append(f"\nDay {day['number']}" + (f" (driving: {day['driving']})" if day["rows"] else ""))
        if not day["rows"]:
            lines.append("  Free day. Rest, or explore at your own pace.")
        for r in day["rows"]:
            text = f"  {r['time']}  {r['title']}"
            if r["type"] == "drive":
                text += f": {r['km']} km, about {r['duration']}"
            elif r["type"] == "visit":
                text += f" (about {r['duration']}): {r['about']}"
            lines.append(text)
        if day["stay"]:
            lines.append(f"  Stay: {day['stay']}")
    lines.append("\nTips:\n" + "\n".join(f"- {t}" for t in trip["tips"]))
    if trip["note"]:
        lines.append(f"\nNote: {trip['note']}")
    return "\n".join(lines)


def generate_itinerary(details, conversation):
    """Used by chat.py, the terminal version."""
    return trip_to_text(create_itinerary(details, conversation, with_map=False))