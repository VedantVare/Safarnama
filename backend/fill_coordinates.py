"""Looks up every place in places.json that has no coordinates. Without them, the planner can't use a place.
Run once after collecting data. Answers are saved, so running it again is quick."""
import json
import time
import requests
from districts import district_from_text, district_names
from geocoder import search_map

SAVED = "coordinates_cache.json"


def fill(filename, saved):
    with open(filename, "r", encoding="utf-8") as f:
        places = json.load(f)
    todo = [p for p in places if "lat" not in p]
    print(f"{filename}: {len(todo)} of {len(places)} places have no coordinates")

    not_found = []
    for number, place in enumerate(todo, start=1):
        name = place["name"]
        if name not in saved:
            district = district_from_text(place["description"])
            try:
                # Only accept a match in the right district: many villages share a name
                saved[name] = search_map(name, district_names(district) if district else [], sight=True)
            except requests.RequestException:
                print("Map service not reachable. Run this script again later.")
                break
            with open(SAVED, "w", encoding="utf-8") as f:
                json.dump(saved, f, ensure_ascii=False, indent=2)
        if saved[name]:
            place["lat"], place["lon"] = saved[name]
        else:
            not_found.append(name)
        if number % 20 == 0:
            print(f"  {number} of {len(todo)}...")

    with open(filename, "w", encoding="utf-8") as f:
        json.dump(places, f, ensure_ascii=False, indent=2)
    print(f"  Not found ({len(not_found)}):", ", ".join(not_found) or "none")


if __name__ == "__main__":
    try:
        with open(SAVED, "r", encoding="utf-8") as f:
            saved = json.load(f)
    except FileNotFoundError:
        saved = {}
    fill("places.json", saved)
    fill("extra_places.json", saved)
