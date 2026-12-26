"""Turns a trip request into a day-by-day plan. All facts and maths happen here, not in the LLM."""
import math
import re
from difflib import SequenceMatcher
from functools import lru_cache
from retriever import get_coordinates, find_candidates, same_place, wanted_types
from geocoder import describe
from districts import REGIONS
from travel import haversine_km, drive_table, best_order, loop_hours

DAY_HOURS = 9           # driving + sightseeing in one day
RELAXED_DAY_HOURS = 7
MAX_LEG_HOURS = 8       # longer drives are broken with a night on the way
HOME_KM = 25            # sights this close to the start are the traveller's own city
NEAR_HOURS = 2          # "near the destination" = within a 2 hour drive...
NEAR_KM = 50            # ...or this close on the map, if hill roads make the drive longer
NEAR_KM_HOURS = 3.5     # (but never more than this)
VISIT_HOURS = {"fort": 3, "hill_station": 3, "city": 3, "beach": 2,
               "attraction": 2, "temple": 1.5, "destination": 1}


# Words that don't tell us WHICH place is meant
COMMON_WORDS = {"the", "of", "at", "in", "and", "fort", "temple", "mandir", "beach", "cave", "caves",
                "lake", "city", "town", "place", "shri", "shree", "maharashtra"}


def words_of(name):
    return re.findall(r"\w+", name.lower())


def is_named(place, names):
    """True if the place matches one of the names the traveller gave.
    'Ambernath temple' matches 'Shiv Mandir, Ambarnath': common words and small spelling mistakes don't matter."""
    place_words = words_of(place["name"])
    for name in names:
        if not name:
            continue
        if name.lower() in place["name"].lower():
            return True
        important = [w for w in words_of(name) if w not in COMMON_WORDS]
        if important and all(any(SequenceMatcher(None, w, p).ratio() >= 0.85 for p in place_words)
                             for w in important):
            return True
    return False


def spread_along_route(places, direct_hours, count, parts=3):
    """Take the best places from each part of the way, so they don't bunch up in one area."""
    sections = [[] for _ in range(parts)]
    for p in places:
        sections[min(int(parts * p["from_start"] / direct_hours), parts - 1)].append(p)
    chosen = []
    for rank in range(len(places)):
        for group in sections:
            if rank < len(group):
                chosen.append(group[rank])
    return chosen[:count]


def make_schedule(order, places, km, hours, limit):
    """List everything that happens in the trip: each stop, nights on the way, and the drive home."""
    schedule = []
    for a, b in zip(order, order[1:] + [0]):
        parts = math.ceil(hours[a][b] / min(MAX_LEG_HOURS, limit)) or 1
        leg = {"drive_km": km[a][b] / parts, "drive_hours": hours[a][b] / parts}
        for _ in range(parts - 1):
            schedule.append({**leg, "name": "Night on the way", "kind": "halt", "visit_hours": 0, "text": ""})
        if b == 0:
            schedule.append({**leg, "name": "Back home", "kind": "home", "visit_hours": 0, "text": ""})
        elif leg["drive_hours"] + places[b]["visit_hours"] > limit:
            # Too much for one day: arrive in the evening, visit the next morning
            schedule.append({**leg, "name": f"Arrive at {places[b]['name']}", "kind": "arrive", "visit_hours": 0, "text": ""})
            schedule.append({**places[b], "kind": "stop", "drive_km": 0, "drive_hours": 0})
        else:
            schedule.append({**places[b], **leg, "kind": "stop"})
    return schedule


def day_load(items):
    return sum(i["drive_hours"] + i["visit_hours"] for i in items)


def split_into_days(schedule, days, limit):
    """Cut the schedule into days as evenly as possible, without changing the order."""
    @lru_cache(maxsize=None)
    def best(first, days_left):
        """Lowest cost for schedule[first:] in days_left days, and where the cuts go."""
        if days_left == 1:
            load = day_load(schedule[first:])
            return load ** 2 + 1000 * max(0, load - limit), (len(schedule),)
        options = []
        for cut in range(first + 1, len(schedule) - days_left + 2):
            load = day_load(schedule[first:cut])
            cost = load ** 2 + 1000 * max(0, load - limit)  # big penalty for an overfull day
            rest_cost, rest_cuts = best(cut, days_left - 1)
            options.append((cost + rest_cost, (cut,) + rest_cuts))
        return min(options)

    _, cuts = best(0, min(days, len(schedule)))
    return [schedule[a:b] for a, b in zip((0,) + cuts, cuts)]


def add_missing_must_visits(candidates, destination_name, must_visit):
    """If the traveller names a place we have no entry for, find it on the map and add it."""
    for name in must_visit:
        if not name or any(is_named(p, [name]) for p in candidates) or name.lower() in destination_name.lower():
            continue
        coords = get_coordinates(name)
        if coords is None:
            raise ValueError(f"Sorry, I couldn't find '{name}' in Maharashtra. Could you check the spelling?")
        candidates.append({"name": name, "type": "attraction", "lat": coords[0], "lon": coords[1],
                           "text": describe(name) or f"{name}: no description in the database.",
                           "views": 0, "famous": False, "region": None})


def plan_trip(start, end, days, interests=(), around=False, on_the_way=False, region=None,
              must_visit=(), avoid=(), relaxed=False, packed=False, keep=(), day_requests=(), notes=None):
    """Return a list of days. Each day is a list of stops with drive and visit times.
    around: explore the area of the destination. on_the_way: explore the whole route.
    packed: fit in more stops. keep: stops of the earlier plan, so a small change doesn't shuffle everything.
    day_requests: like [("Raigad Fort", 1)]. notes: a list where we add messages for the traveller."""
    if days < 1:
        raise ValueError("The trip needs at least 1 day.")
    if days > 15:
        raise ValueError("I can plan trips of up to 15 days. Could you split this into two trips?")
    start_coords = get_coordinates(start)
    end_coords = get_coordinates(end)
    for name, coords in [(start, start_coords), (end, end_coords)]:
        if coords is None:
            raise ValueError(f"Sorry, I couldn't find '{name}' in Maharashtra. This guide only covers "
                             "Maharashtra. Could you check the spelling, or add the district?")

    limit = RELAXED_DAY_HOURS if relaxed else DAY_HOURS
    per_day = 1.5 if relaxed else 3 if packed else 2.5 if on_the_way else 2
    max_stops = min(math.ceil(days * per_day), 20)
    trip_km = haversine_km(*start_coords, *end_coords)
    local_trip = trip_km < 15  # like "2 days in Pune"

    # 1. Candidates from the database. Skip sights in the traveller's own city
    candidates = []
    destination = None
    town = {"name": end.strip().title(), "lat": end_coords[0], "lon": end_coords[1]}
    found = find_candidates(start_coords, end_coords, list(interests))
    add_missing_must_visits(found, end, must_visit)
    # "Popular" means: in the most viewed third of the places in this area
    views = sorted((p["views"] for p in found), reverse=True)
    popular_views = max(views[len(views) // 3], 1) if views else 1
    for p in found:
        if is_named(p, avoid):
            continue
        p["kept"] = p["name"] in keep
        p["popular"] = p["famous"] or p["kept"] or p["views"] >= popular_views
        p["visit_hours"] = VISIT_HOURS.get(p["type"], 2)
        p["end_km"] = haversine_km(p["lat"], p["lon"], *end_coords)
        p["must"] = is_named(p, must_visit)
        # Our entry for the destination itself, like 'Kolhapur', or 'Shivneri Fort' for "Shivneri"
        exact = p["name"].lower() == town["name"].lower()
        if exact or (destination is None and same_place(p, town)):
            if destination:
                candidates.append(destination)
            destination = p
        elif region in REGIONS and p["region"] != region and not p["must"]:
            continue  # they asked for one region only
        elif local_trip or p["must"] or haversine_km(*start_coords, p["lat"], p["lon"]) > HOME_KM:
            candidates.append(p)
    if destination is None:
        destination = {"name": end, "type": "destination", "lat": end_coords[0], "lon": end_coords[1],
                       "text": describe(end) or f"{end}: no description in the database.", "views": 0, "famous": False, "popular": True, "kept": False,
                       "region": None, "visit_hours": VISIT_HOURS["destination"], "end_km": 0}
    destination["must"] = True

    must = [p for p in candidates if p["must"]]
    close = [p for p in candidates if not p["must"] and p["end_km"] <= 60][:35]
    further = [p for p in candidates if not p["must"] and p["end_km"] > 60][:35]
    places = [None, destination] + must[:10] + close + further  # 0 is the start, 1 the destination

    # 2. Real driving times between all of them, in one request
    km, hours = drive_table([start_coords] + [(p["lat"], p["lon"]) for p in places[1:]])
    direct = max(hours[0][1], 0.1)
    near, along = [], []
    max_detour = max(1, direct * (0.35 if on_the_way else 0.25))
    types = wanted_types(list(interests) + [region or ""])  # exploring Konkan means beaches too
    for i, p in enumerate(places[1:], start=1):
        p["index"], p["from_start"], p["to_end"] = i, hours[0][i], hours[i][1]
        p["near"] = (p["to_end"] <= NEAR_HOURS
                     or (p["end_km"] <= NEAR_KM and p["to_end"] <= NEAR_KM_HOURS))
        detour = hours[0][i] + hours[i][1] - direct
        if p["must"]:
            continue
        if p["near"]:
            near.append(p)
        elif detour <= max_detour and (p["popular"] or p["type"] in types):
            # Only good places are worth a stop on the way. No fillers
            along.append(p)

    # 3. Choose stops. The destination area gets most of the trip, unless they want to explore the route.
    #    Balance popularity (position in the list) against how far each place is from the destination
    rank = {p["index"]: position for position, p in enumerate(near)}
    #    Famous sights inside the destination town itself always come first
    along.sort(key=lambda p: not p["kept"])
    near.sort(key=lambda p: (not p["kept"], not (p["famous"] and p["end_km"] < 3), rank[p["index"]] + 8 * p["to_end"]))
    free = max(max_stops - 1 - len(must[:10]), 0)
    near_share = 0.25 if on_the_way else 0.7 if around else 0.6
    way_count = free - min(math.ceil(free * near_share), len(near))
    if not on_the_way:
        way_count = min(way_count, len(near) + 1)  # never more on the way than at the destination
    way = spread_along_route(along, direct, way_count, parts=max(3, days - 1) if on_the_way else 3)
    chosen = [destination] + must[:10] + near[:free - len(way)] + way

    # 4. Order them and split into days. While a day is too full, drop the least worthwhile stop
    def build(stops):
        """Return (order, plan, does every day fit?) for a set of stops."""
        order = best_order(hours, [p["index"] for p in stops])
        if order.index(1) > len(order) / 2:  # a loop can be driven both ways: reach the destination sooner
            order = [0] + order[1:][::-1]
        plan = split_into_days(make_schedule(order, places, km, hours, limit), days, limit)
        return order, plan, max(day_load(day) for day in plan) <= limit + 0.01

    while True:
        order, plan, fits = build(chosen)
        if fits:
            break

        def hours_saved_per_value(stop):
            i = order.index(stop["index"])
            before, after = order[i - 1], (order + [0])[i + 1]
            saved = hours[before][stop["index"]] + hours[stop["index"]][after] - hours[before][after]
            value = (2 if stop["famous"] else 1.5 if stop["popular"] else 1)
            if stop["near"] and not on_the_way:
                value *= 3
            if stop["kept"]:
                value *= 4
            return (saved + stop["visit_hours"]) / value

        droppable = [p for p in chosen if not p["must"]] or [p for p in chosen if p is not destination]
        if not droppable:
            raise ValueError(f"{start} to {end} and back is about {hours[0][1] + hours[1][0]:.0f} hours of "
                             f"driving, which doesn't fit in {days} day(s). Could you add more days?")
        chosen.remove(max(droppable, key=hours_saved_per_value))

    # 5. Spare time left? Add good places that are almost on our route
    for p in [p for p in near + along if p not in chosen and (packed or p["popular"] or p["type"] in types)][:30]:
        if len(chosen) >= max_stops:
            break
        near_total = sum(q["near"] for q in chosen)
        if not on_the_way and not p["near"] and near_total < (len(chosen) + 1) / 2:
            continue  # keep the destination as the focus
        new_order, new_plan, fits = build(chosen + [p])
        if fits and loop_hours(new_order, hours) - loop_hours(order, hours) <= (1.5 if packed else 1):
            chosen.append(p)
            order, plan = new_order, new_plan

    # 6. "Put this stop on day 1": try it at every position of the route and keep the shortest plan that works
    def day_of(some_plan, stop):
        return next(n for n, day in enumerate(some_plan, start=1) for s in day if s.get("index") == stop["index"])

    granted = []
    for name, wanted_day in day_requests:
        stop = next((p for p in chosen if is_named(p, [name])), None)
        if stop is None or day_of(plan, stop) == wanted_day:
            if stop:
                granted.append((stop, wanted_day))
            continue
        options = []
        others = [x for x in order if x != stop["index"]]
        for position in range(1, len(others) + 1):
            new_order = others[:position] + [stop["index"]] + others[position:]
            new_plan = split_into_days(make_schedule(new_order, places, km, hours, limit), days, limit)
            if max(day_load(day) for day in new_plan) <= limit + 0.01 and all(
                    day_of(new_plan, s) == d for s, d in granted + [(stop, wanted_day)]):
                options.append((loop_hours(new_order, hours), new_order, new_plan))
        if options:
            _, order, plan = min(options, key=lambda option: option[0])
            granted.append((stop, wanted_day))
        elif notes is not None:
            notes.append(f"{stop['name']} doesn't fit on day {wanted_day}, so it is on day {day_of(plan, stop)}. "
                         f"A day has at most {limit} hours of driving and sightseeing.")

    # 7. More days than things to do: free time at the destination
    for _ in range(days - len(plan)):
        at = next(n for n, day in enumerate(plan) if any(s.get("index") == 1 for s in day))
        plan.insert(at + 1, [])
    return plan