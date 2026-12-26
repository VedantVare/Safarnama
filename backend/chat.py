import time
from trip_extractor import extract_trip_details, find_missing, ask_for_missing
from itinerary import generate_itinerary

history = []
last_itinerary = ""
print("Maharashtra Travel Guide (type 'quit' to exit)")
print("Map data (c) OpenStreetMap contributors. Place descriptions from Wikipedia.\n")

while True:
    user_message = input("You: ").strip()

    if user_message.lower() == "quit":
        break
    if not user_message:
        continue

    history.append(f"User: {user_message}")
    conversation = "\n".join(history)
    started = time.perf_counter()

    try:
        details = extract_trip_details(conversation)
        missing = find_missing(details)

        if missing:
            reply = ask_for_missing(missing)
            history.append(f"Guide: {reply}")
        else:
            print("Guide: Planning your trip, this may take a few seconds...\n")
            if last_itinerary:
                conversation += f"\n\nPrevious itinerary:\n{last_itinerary}"
            reply = generate_itinerary(details, conversation)
            last_itinerary = reply
            history.append("Guide: (gave the itinerary)")
    except (RuntimeError, ValueError) as error:
        print("Guide:", error, "\n")
        history.pop()  # forget the message that failed
        continue

    print("Guide:", reply)
    print(f"[took {time.perf_counter() - started:.1f}s]\n")