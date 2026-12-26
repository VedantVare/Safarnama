"""Finds the coordinates of any town, village or sight in Maharashtra."""
import json
import os
import time
import requests

NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"  # OpenStreetMap's place search
WIKI_URL = "https://en.wikipedia.org/w/api.php"
HEADERS = {"User-Agent": "MaharashtraTravelRAG/0.1 (student project)"}
CACHE_FILE = "geocode_cache.json"

# A box around Maharashtra: west, north, east, south
WEST, NORTH, EAST, SOUTH = 72.6, 22.1, 80.95, 15.55
last_request = 0


def load_cache():
    if os.path.exists(CACHE_FILE):
        with open(CACHE_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    return {}


cache = load_cache()


def in_box(lat, lon):
    return SOUTH <= lat <= NORTH and WEST <= lon <= EAST


def search_map(name, districts=(), sight=False):
    """Ask OpenStreetMap. Returns (lat, lon) or None.
    districts: if given, the result must be in one of these. sight: True for a fort or temple, not a town."""
    global last_request
    wait = 1.1 - (time.time() - last_request)  # their rule: at most 1 request per second
    if wait > 0:
        time.sleep(wait)
    last_request = time.time()

    params = {"q": f"{name}, Maharashtra, India", "format": "json", "limit": 10,
              "countrycodes": "in", "accept-language": "en",
              "viewbox": f"{WEST},{NORTH},{EAST},{SOUTH}", "bounded": 1}
    response = requests.get(NOMINATIM_URL, params=params, headers=HEADERS, timeout=10)
    response.raise_for_status()
    results = [r for r in response.json() if "Maharashtra" in r.get("display_name", "")]
    if districts:
        results = [r for r in results if any(d.lower() in r["display_name"].lower() for d in districts)]
    if sight:  # a road, bus stop or shop named after the temple is not the temple
        results = [r for r in results if r.get("class") not in ("highway", "shop", "office", "railway")]
    if not results:
        return None
    # For a town, prefer a real town or village. For a sight, prefer the sight itself
    preferred = [r for r in results if (r.get("class") == "place") != sight]
    best = (preferred or results)[0]
    return float(best["lat"]), float(best["lon"])


def search_wikipedia(name):
    """Backup. Town pages are often called 'Wai, Maharashtra', so try that title first."""
    for title in (f"{name}, Maharashtra", name):
        params = {"action": "query", "format": "json", "redirects": 1,
                  "prop": "coordinates", "titles": title}
        response = requests.get(WIKI_URL, params=params, headers=HEADERS, timeout=10)
        response.raise_for_status()
        for page in response.json().get("query", {}).get("pages", {}).values():
            if page.get("coordinates"):
                c = page["coordinates"][0]
                if in_box(c["lat"], c["lon"]):
                    return c["lat"], c["lon"]
    return None


def geocode(name):
    """Return (lat, lon), or None if there is no such place in Maharashtra."""
    key = name.strip().lower()
    if key in cache:
        return tuple(cache[key])

    failures = 0
    for search in (search_map, search_wikipedia):
        try:
            coords = search(name.strip())
        except (requests.RequestException, ValueError):
            failures += 1
            continue
        if coords:
            cache[key] = coords  # remember it, so we never ask twice
            with open(CACHE_FILE, "w", encoding="utf-8") as f:
                json.dump(cache, f, ensure_ascii=False, indent=2)
            return coords
    if failures == 2:
        raise RuntimeError("I couldn't reach the map services. Please check your internet and try again.")
    return None


def describe(name):
    """Get a short description of a town from Wikipedia, or an empty string."""
    for title in (f"{name}, Maharashtra", name):
        params = {"action": "query", "format": "json", "redirects": 1, "prop": "extracts",
                  "exintro": 1, "explaintext": 1, "titles": title}
        try:
            response = requests.get(WIKI_URL, params=params, headers=HEADERS, timeout=10)
            response.raise_for_status()
            for page in response.json().get("query", {}).get("pages", {}).values():
                if "Maharashtra" in page.get("extract", ""):
                    return page["extract"]
        except (requests.RequestException, ValueError):
            return ""
    return ""
