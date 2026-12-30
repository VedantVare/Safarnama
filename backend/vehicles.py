"""Our vehicles and what they cost. Everything comes from vehicles.json, so prices never come from the AI."""
import json
import re
from pathlib import Path

VEHICLES_FILE = Path(__file__).resolve().parent / "vehicles.json"


def load():
    with open(VEHICLES_FILE, "r", encoding="utf-8") as f:
        return json.load(f)


def rupees(amount):
    """1234567 becomes ₹12,34,567, the Indian way."""
    digits = str(round(amount))
    if len(digits) > 3:
        head, tail = digits[:-3], digits[-3:]
        digits = re.sub(r"(?<=\d)(?=(\d\d)+$)", ",", head) + "," + tail
    return "₹" + digits


def price(vehicle, km, days, pricing):
    """Cost of one trip: kilometres x rate, plus the driver's daily allowance.
    Like most companies we bill a minimum distance per day, because the car and driver are away all day."""
    billed_km = max(km, pricing["minimum_km_per_day"] * days)
    distance = billed_km * vehicle["rate_per_km"]
    driver = vehicle["driver_per_day"] * days
    return {"billed_km": billed_km, "distance_cost": distance, "driver_cost": driver, "total": distance + driver}


def fleet(km=0, days=0):
    """Every vehicle. With a trip each one also gets its cost."""
    data = load()
    vehicles = [{**v, "cost": price(v, km, days, data["pricing"]) if days else None} for v in data["vehicles"]]
    return {"pricing": data["pricing"], "km": km, "days": days, "vehicles": vehicles}


def find_vehicles(text):
    """Which of our vehicles does this text name? Returns them in the order of vehicles.json."""
    text, found = f" {str(text).lower().replace('-', ' ')} ", set()
    names = {}  # one name can mean two vehicles: "traveller" is both the AC and the Non-AC one
    for v in load()["vehicles"]:
        for name in [v["name"], *v["other_names"]]:
            names.setdefault(name.lower().replace("-", " "), []).append(v["id"])
    # Longest names first, and each match is cut out. So "carens clavis" doesn't count as "carens" too
    for name in sorted(names, key=len, reverse=True):
        text, count = re.subn(rf"\b{re.escape(name)}s?\b", " | ", text)
        if count:
            found.update(names[name])
    return [v["id"] for v in load()["vehicles"] if v["id"] in found]


def comparison(vehicles, trip):
    """One sentence per vehicle, cheapest first, with the difference in cost."""
    cheapest = vehicles[0]
    unit = "for your trip" if trip else "per km"
    lines = [f"{cheapest['name']} is the cheapest at {rupees(amount(cheapest))} {unit}. You get {cheapest['gives']}."]
    for v in vehicles[1:]:
        extra = amount(v) - amount(cheapest)
        cost = f"costs {rupees(extra)} more" + ("" if trip else " per km") if extra else "costs the same"
        lines.append(f"{v['name']} {cost}. You get {v['gives']}.")
    return "\n".join(lines)


def amount(vehicle):
    return vehicle["cost"]["total"] if vehicle["cost"] else vehicle["rate_per_km"]


def vehicle_card(ids, trip=None, people=None, text=None, chosen=None):
    """A card for the chat, with a table of the vehicles in ids.
    text: an answer to show instead of our own comparison. chosen: the vehicle the traveller decided on."""
    data = fleet(trip["km"], trip["days"]) if trip else fleet()
    vehicles = sorted((v for v in data["vehicles"] if v["id"] in ids), key=amount)
    if not vehicles:
        return {"title": "Vehicles", "text": f"We don't have one vehicle for {people} people. Contact us and we will "
                "plan two vehicles or a bus for you.", "points": []}
    first = vehicles[0]
    if chosen:
        title, text = f"{first['name']} chosen", first["overview"]
    elif len(vehicles) == 1:
        title, text = first["name"], text or f"{first['overview']} Best for: {first['best_for'].lower()}."
    else:
        title, text = "Compare vehicles", text or comparison(vehicles, trip)
    small = [v["name"] for v in vehicles if people and v["passengers"] < people]
    if small:
        text += f"\nToo small for {people} people: {', '.join(small)}."

    header = ["Vehicle", "People", "Trip cost" if trip else "Per km"] + (["Difference"] if len(vehicles) > 1 else [])
    rows = []
    for v in vehicles:
        row = [v["name"], str(v["passengers"]), rupees(amount(v))]
        if len(vehicles) > 1:
            extra = amount(v) - amount(first)
            row.append(f"+ {rupees(extra)}" if extra else "Cheapest" if v is first else "Same")
        rows.append(row)

    minimum = data["pricing"]["minimum_km_per_day"]
    if trip:
        billed = first["cost"]["billed_km"]
        small_print = f"{trip['days']} day{'' if trip['days'] == 1 else 's'}, {trip['km']} km."
        if billed > trip["km"]:
            small_print += f" Billed as {billed} km, because the minimum is {minimum} km a day."
        small_print += f" Driver allowance included. {data['pricing']['not_included']}"
    else:
        small_print = "Plan a trip first, and I can show the cost of the whole trip."
    return {"title": title, "text": text, "points": [], "table": {"header": header, "rows": rows},
            "small_print": small_print, "vehicles": [v["id"] for v in vehicles], "chosen": chosen}


def facts_for_ai():
    """What the AI may know about our vehicles. Without prices, so it can never write a wrong one."""
    vehicles = sorted(load()["vehicles"], key=lambda v: v["rate_per_km"])
    return "\n".join(f"- {v['id']}: {v['name']}, {v['passengers']} passengers + driver, about {v['bags']} big bags. "
                     f"{v['overview']} Best for: {v['best_for']}" for v in vehicles)