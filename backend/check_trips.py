"""Plans many trips and checks each one against the rules. No LLM calls, so it is quick and free."""
import time
from planner import plan_trip, day_load, DAY_HOURS
from retriever import get_coordinates

# All 36 district towns, plus some smaller ones
TOWNS = """Ahilyanagar, Akola, Alibag, Amravati, Beed, Bhandara, Buldhana, Chandrapur,
Chhatrapati Sambhajinagar, Dharashiv, Dhule, Gadchiroli, Gondia, Hingoli, Jalgaon, Jalna, Kolhapur,
Latur, Mumbai, Bandra, Nagpur, Nanded, Nandurbar, Nashik, Oros, Palghar, Parbhani, Pune, Ratnagiri,
Sangli, Satara, Solapur, Thane, Wardha, Washim, Yavatmal,
Wai, Karad, Phaltan, Baramati, Junnar, Bhor, Pandharpur, Chiplun, Dapoli, Malvan, Sawantwadi,
Ichalkaranji, Miraj, Tuljapur, Shegaon, Bhusawal, Malegaon, Manmad, Igatpuri, Karjat"""

TRIPS = [
    # start, end, days, options
    ("Pune", "Mahabaleshwar", 3, {}),
    ("Mumbai", "Bhimashankar Temple", 5, {"around": True}),
    ("Mumbai", "Kolhapur", 5, {}),
    ("Pune", "Ganpatipule", 3, {"interests": ["beaches", "forts"]}),
    ("Mumbai", "Alibag", 2, {"interests": ["beaches"]}),
    ("Mumbai", "Alibag", 1, {}),
    ("Pune", "Lonavala", 1, {}),
    ("Pune", "Lonavala", 2, {"relaxed": True}),
    ("Mumbai", "Nashik", 3, {"interests": ["temples"]}),
    ("Pune", "Shirdi", 2, {}),
    ("Nashik", "Ellora Caves", 3, {}),
    ("Mumbai", "Tarkarli", 5, {"interests": ["beaches"]}),
    ("Nagpur", "Tadoba Andhari Tiger Reserve", 3, {}),
    ("Mumbai", "Nagpur", 6, {}),
    ("Pune", "Pune", 2, {}),
    ("Pune", "Mahabaleshwar", 3, {"must_visit": ["Pratapgad"], "avoid": ["Raigad"]}),
    ("Mumbai", "Matheran", 2, {}),
    ("Kolhapur", "Panhala", 1, {}),
    ("Wai", "Shirdi", 3, {}),
    ("Pune", "Wai", 1, {}),
    ("Satara", "Ajanta Caves", 5, {}),
    ("Latur", "Pandharpur", 2, {"interests": ["temples"]}),
    ("Chiplun", "Nashik", 4, {}),
    ("Amravati", "Chandrapur", 3, {}),
    ("Mumbai", "Malvan", 7, {"on_the_way": True, "region": "Konkan"}),
    ("Mumbai", "Malvan", 5, {}),
    ("Mumbai", "Ratnagiri", 4, {"on_the_way": True, "must_visit": ["Marleshwar"]}),
    ("Nashik", "Kolhapur", 7, {"on_the_way": True}),
    ("Pune", "Nagpur", 8, {"on_the_way": True}),
]


# Places a local would expect. These stop a good plan from getting worse without us noticing
EXPECTED = {
    "Bhimashankar Temple": ["Shivneri", "Lenyadri", "Ozar"],
    "Mahabaleshwar": ["Pratapgad"],
    "Kolhapur": ["Mahalakshmi"],
    "Ellora Caves": ["Daulatabad"],
    "Tarkarli": ["Sindhudurg"],
    "Wai": ["Dholya Ganpati"],
    "Ratnagiri": ["Marleshwar"],
}


def find_problems(plan, days, end, options):
    problems = []
    stops = [s for day in plan for s in day if s["text"]]
    names = [s["name"] for s in stops]
    if len(plan) != days:
        problems.append("wrong number of days")
    if len(names) != len(set(names)):
        problems.append("a stop is repeated")
    if any(day_load(day) > DAY_HOURS + 0.1 for day in plan):
        problems.append("a day is too full")
    if not any(s.get("index") == 1 for s in stops):
        problems.append("the destination is missing")
    region = options.get("region")
    if region and any(s["region"] not in (region, None) and not s["must"] for s in stops):
        problems.append(f"a stop is outside {region}")
    if options.get("on_the_way"):
        if sum(not s["near"] for s in stops) < len(stops) / 2:
            problems.append("too few stops along the route")
        if end == "Malvan" and "Ganpatipule" not in names:
            problems.append("Ganpatipule is missing")
    elif days >= 3 and len(stops) >= 4 and sum(s["near"] for s in stops) < len(stops) / 2:
        problems.append("too little time around the destination")
    for expected in EXPECTED.get(end, []):
        if not any(expected in name for name in names):
            problems.append(f"{expected} is missing")
    return problems


def check_towns():
    """Can we find every town on the map? Slow the first time, instant after that (saved in a file)."""
    towns = [t.strip() for t in TOWNS.replace("\n", " ").split(",")]
    missing = [t for t in towns if get_coordinates(t) is None]
    print(f"{len(towns) - len(missing)} of {len(towns)} towns found. Missing: {missing or 'none'}")


if __name__ == "__main__":
    print("Looking up towns, about a minute the first time...")
    check_towns()
    failed = 0
    for start, end, days, options in TRIPS:
        print(f"\n=== {start} -> {end}, {days} days {options or ''}")
        try:
            plan = plan_trip(start, end, days, **options)
        except (ValueError, RuntimeError) as error:
            print("  FAILED:", error)
            failed += 1
            continue
        for number, day in enumerate(plan, start=1):
            stops = ", ".join(f"{s['name']} ({s['drive_hours']:.1f}h)" for s in day)
            print(f"  Day {number} [{day_load(day):.1f}h]: {stops or 'free day'}")
        problems = find_problems(plan, days, end, options)
        if problems:
            failed += 1
            print("  PROBLEM:", "; ".join(problems))
        time.sleep(1)  # the routing service allows one request per second
    print(f"\n{len(TRIPS) - failed} of {len(TRIPS)} trips passed")
