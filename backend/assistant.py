"""Decides how to answer a message: plan a trip, ask for missing details, or answer a question."""
import json
import traceback
from itinerary import create_itinerary, trip_to_text
from retriever import collection
from planner import is_named
from trip_extractor import ask_for_missing, call_llm, extract_changes, extract_trip_details, find_missing

QUESTION_PROMPT = """You are a friendly Maharashtra travel guide. Answer the traveller's latest question.

Rules:
- Use the notes and the current itinerary first
- If they do not contain the answer, you may use general knowledge, but start that part with
  "From general knowledge, please verify:"
- Never invent opening hours, prices, phone numbers or hotel names
- Keep it under 120 words, in plain text without markdown

Notes from our database:
{notes}

Current itinerary:
{itinerary}

Conversation:
{conversation}
"""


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
    """Plain RAG: find the closest places in ChromaDB, then let the LLM answer from them."""
    results = collection.query(query_texts=[question], n_results=6)
    notes = "\n".join(f"- {doc[:500]}" for doc in results["documents"][0])
    trips = [m["text"] for m in messages if m["kind"] == "trip"]
    itinerary = trips[-1] if trips else "None yet"
    return call_llm(QUESTION_PROMPT.format(notes=notes, itinerary=itinerary, conversation=conversation))


def message(kind, text, trip=None, title=None):
    return {"role": "assistant", "kind": kind, "text": text, "trip": trip, "title": title}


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
    if changes.get("intent") == "question":
        return "question", None, trip
    both_new = all(mentioned(changes.get(key), text) and not is_named({"name": trip[key]}, [changes[key]])
                   for key in ("start", "end"))
    if changes.get("intent") == "new_trip" or both_new:
        details = extract_trip_details(since)
        end = details.get("end")
        if end and not is_named({"name": trip["end"]}, [end]):
            return "plan", details, None
    return "plan", apply_changes(trip, changes, text), trip


def reply_to(messages):
    """Work out the answer to the last message of a chat."""
    question = messages[-1]["text"]
    conversation = build_conversation(messages)
    try:
        intent, details, earlier = understand(messages)
        print("UNDERSTOOD:", intent, details)
        if intent == "question":
            return message("text", answer_question(question, conversation, messages))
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