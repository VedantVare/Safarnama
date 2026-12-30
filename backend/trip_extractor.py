import json
import os
import groq
from dotenv import load_dotenv
from vehicles import load

load_dotenv()
if not os.getenv("GROQ_API_KEY"):
    raise SystemExit("GROQ_API_KEY is missing. Add it to your .env file.")

# max_retries=0: the library must not retry secretly, our own loop below handles failures
client = groq.Groq(api_key=os.getenv("GROQ_API_KEY"), timeout=30, max_retries=0)
MODELS = ["openai/gpt-oss-120b", "openai/gpt-oss-20b"]
OUR_VEHICLES = ", ".join(v["name"] for v in load()["vehicles"])

VEHICLE_KEYS = """- "people": how many people travel, as an integer, or null if not mentioned
- "vehicles": the vehicles the latest message is about, named exactly as in this list: {our_vehicles}.
  "both" or "all Innovas" means each of them. An empty list if it names none
- "choose_vehicle": true only if they decide on one vehicle (like "book the Ertiga"), otherwise false"""

EXTRACT_PROMPT = """You extract trip details from a conversation with a traveller.
Return JSON with exactly these keys:
- "intent": "contact" if the LATEST user message asks who to contact, call or book with, or wants a human to help;
  "vehicle" if it is about cars, vehicles, fares, the cost of the trip, or which vehicle suits their group;
  "question" if it only asks for information (like "what is Raigad known for?"
  or "how long is the drive on day 2?"), otherwise "plan" (they want a trip, give details, or change the plan)
- "start": the starting place, or null if not mentioned
- "end": the destination, or null if not mentioned
- "days": the number of days as an integer, or null if not mentioned
- "interests": a list of things they want (like "forts", "beaches"), or an empty list
- "around": true if they want to explore the places around the destination, otherwise false
- "on_the_way": true if they want to explore the places along the route, otherwise false
- "region": the region they want to explore, exactly one of "Konkan", "Western Maharashtra",
  "North Maharashtra", "Marathwada", "Vidarbha", or null if they did not name one
- "must_visit": a list of specific places they ask to include, or an empty list
- "avoid": a list of specific places they do not want, or an empty list
- "relaxed": true if they want a slower or easier trip, otherwise false
""" + VEHICLE_KEYS + """
Correct the spelling of place names. If a detail changed, use the latest one.
If they start asking about a different trip, ignore everything about the earlier trip.

Conversation:
{conversation}
"""


def call_llm(prompt, json_mode=False, max_tokens=1000):
    """Send a prompt to Groq. If one model fails, try the next one."""
    options = {}
    if json_mode:
        options["response_format"] = {"type": "json_object"}

    for model in MODELS:
        try:
            response = client.chat.completions.create(
                model=model,
                messages=[{"role": "user", "content": prompt}],
                reasoning_effort="low",
                max_completion_tokens=max_tokens,
                **options,
            )
            text = response.choices[0].message.content
            if text:
                return text
            print(f"[{model} returned an empty answer]")
        except groq.AuthenticationError:
            raise RuntimeError("Groq rejected the API key. Check GROQ_API_KEY in .env.")
        except groq.APIError as error:
            print(f"[{model} failed: {error}]")

    raise RuntimeError("The AI models are unavailable right now. Please try again in a minute.")


def extract_trip_details(conversation):
    prompt = EXTRACT_PROMPT.format(conversation=conversation, our_vehicles=OUR_VEHICLES)
    return json.loads(call_llm(prompt, json_mode=True))


CHANGE_PROMPT = """A traveller already has this trip plan:
From {start} to {end}, {days} days.
Stops:
{stops}

Read their new messages and return JSON with exactly these keys:
- "intent": "contact" if the latest message asks who to contact, call or book with, or wants a human to help,
  "vehicle" if it is about cars, vehicles, fares, the cost of the trip, or which vehicle suits their group,
  "question" if it only asks for information, "new_trip" if they want a completely
  different trip, otherwise "change"
- "remove": stops they no longer want, copied exactly from the list above, or an empty list
- "add": places they want to include, or an empty list
- "day_requests": places they want on a certain day, like [{{"place": "Raigad Fort", "day": 1}}], or an empty list
- "more_places": true if they want more stops or free time filled, otherwise false
- "relaxed": true if they want a slower trip with fewer stops, false if they want a faster one, null if not mentioned
- "days": the new number of days, or null if not mentioned. "day 1" or "last day" is not a number of days
- "start": a new starting place, or null if not mentioned
- "end": a new main destination, or null if not mentioned. Adding a stop does not change the destination
- "interests": new interests like "forts" or "beaches", or an empty list
""" + VEHICLE_KEYS + """
Correct the spelling of place names.

New messages:
{conversation}
"""


def extract_changes(trip, conversation):
    """Ask the LLM only what should CHANGE. The trip itself is remembered by us, not by the LLM."""
    stops = "\n".join(f"- Day {s['day']}: {s['name']}" for s in trip["stops"])
    prompt = CHANGE_PROMPT.format(start=trip["start"], end=trip["end"], days=trip["days"],
                                  stops=stops, conversation=conversation, our_vehicles=OUR_VEHICLES)
    return json.loads(call_llm(prompt, json_mode=True))


def find_missing(details):
    missing = []
    for key in ["start", "end", "days"]:
        if not details.get(key):
            missing.append(key)
    return missing


QUESTIONS = {
    "start": "Where will you be starting your trip from?",
    "end": "Where would you like to go?",
    "days": "How many days do you have for the trip?",
}


def ask_for_missing(missing):
    questions = [QUESTIONS[key] for key in missing]
    return "To plan your trip, I need a few details:\n" + "\n".join(f"- {q}" for q in questions)


if __name__ == "__main__":
    tests = [
        "Plan a 3 days trip from Pune to Ratnagiri, I love forts and beaches",
        "I want to go to Mahabaleswar",
        "Hi",
    ]
    for message in tests:
        details = extract_trip_details(message)
        print("Message:", message)
        print("Details:", details)
        print("Missing:", find_missing(details))
        print()