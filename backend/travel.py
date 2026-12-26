"""Driving distances and times between places, and the best order to visit them."""
import math
import time
import requests

OSRM_URL = "https://router.project-osrm.org/table/v1/driving/"
ROUTE_URL = "https://router.project-osrm.org/route/v1/driving/"
HEADERS = {"User-Agent": "MaharashtraTravelRAG/0.1 (student project)"}
SLOWDOWN = 1.3  # OSRM assumes empty roads, so add 30% for traffic and ghats


last_request = 0


def wait_for_turn():
    """The free routing server allows one request per second."""
    global last_request
    wait = 1.1 - (time.time() - last_request)
    if wait > 0:
        time.sleep(wait)
    last_request = time.time()


def haversine_km(lat1, lon1, lat2, lon2):
    """Straight-line distance between two points on Earth, in km."""
    R = 6371
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
    return 2 * R * math.asin(math.sqrt(a))


def rough_road_km(straight_km):
    """Short hill trips wind a lot (about 2x the straight line), long highway trips less (about 1.4x)."""
    return straight_km * (1.4 + 0.6 * math.exp(-straight_km / 60))


def drive_table(points):
    """Return two tables, km[i][j] and hours[i][j], for driving from point i to point j.
    points is a list of (lat, lon)."""
    n = len(points)
    # Rough guess first, used only if the routing service fails
    km = [[rough_road_km(haversine_km(*a, *b)) for b in points] for a in points]
    hours = [[d / min(35 + d / 10, 55) for d in row] for row in km]  # long trips use faster roads

    coords = ";".join(f"{lon},{lat}" for lat, lon in points)  # OSRM wants lon first
    try:
        wait_for_turn()
        response = requests.get(OSRM_URL + coords, params={"annotations": "duration,distance"},
                                headers=HEADERS, timeout=15)
        response.raise_for_status()
        data = response.json()
        for i in range(n):
            for j in range(n):
                if data["durations"][i][j] is not None:  # None means no road was found
                    km[i][j] = data["distances"][i][j] / 1000
                    hours[i][j] = data["durations"][i][j] / 3600 * SLOWDOWN
    except (requests.RequestException, KeyError, ValueError):
        print("[routing service unavailable, using rough drive times]")
    return km, hours


def route_line(points, max_points=1500):
    """Return the road through all points as a list of [lat, lon], to draw on a map.
    If the routing service fails, return straight lines between the points."""
    coords = ";".join(f"{lon},{lat}" for lat, lon in points)
    try:
        wait_for_turn()
        response = requests.get(ROUTE_URL + coords, params={"overview": "full", "geometries": "geojson"},
                                headers=HEADERS, timeout=15)
        response.raise_for_status()
        line = response.json()["routes"][0]["geometry"]["coordinates"]
        step = max(1, len(line) // max_points)  # a long route has far more points than a map needs
        return [[round(lat, 5), round(lon, 5)] for lon, lat in line[::step] + line[-1:]]
    except (requests.RequestException, KeyError, IndexError, ValueError):
        return [[lat, lon] for lat, lon in points]


def loop_hours(order, hours):
    """Total driving for a round trip: start -> every stop -> back to the start."""
    return sum(hours[a][b] for a, b in zip(order, order[1:] + order[:1]))


def best_order(hours, stops):
    """Order the stops for a round trip from point 0, to keep total driving low."""
    # 1. Greedy: always go to the nearest stop not visited yet
    left = set(stops)
    order = [0]
    while left:
        nearest = min(left, key=lambda j: hours[order[-1]][j])
        order.append(nearest)
        left.remove(nearest)

    # 2. Improve (2-opt): reverse a section of the route whenever that saves time
    improved = True
    while improved:
        improved = False
        for i in range(1, len(order) - 1):
            for j in range(i + 2, len(order) + 1):
                new = order[:i] + order[i:j][::-1] + order[j:]
                if loop_hours(new, hours) < loop_hours(order, hours) - 0.001:
                    order = new
                    improved = True
    return order
