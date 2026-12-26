import json
import time
import requests
from geocoder import geocode

URL = "https://en.wikipedia.org/w/api.php"
HEADERS = {"User-Agent": "MaharashtraTravelRAG/0.1 (student project)"}

CITIES = [
    "Mumbai", "Pune", "Lonavala", "Mahabaleshwar", "Nashik",
    "Kolhapur", "Nagpur", "Matheran", "Shirdi", "Alibag",
]

CATEGORIES = {
    "fort": "Category:Forts in Maharashtra",
    "beach": "Category:Beaches of Maharashtra",
    "hill_station": "Category:Hill stations in Maharashtra",
    "temple": "Category:Hindu temples in Maharashtra",
    "attraction": "Category:Tourist attractions in Maharashtra",
}

# Famous places that Wikipedia keeps in subcategories, so the categories above miss them.
# Keep each list to 20 titles or fewer (the API's limit for text extracts).
FAMOUS = {
    "fort": [
        "Shivneri Fort", "Raigad Fort", "Rajgad Fort", "Sinhagad", "Pratapgad",
        "Lohagad", "Torna Fort", "Purandar Fort", "Harishchandragad", "Sindhudurg Fort",
        "Murud-Janjira", "Vijaydurg Fort", "Visapur Fort", "Rajmachi",
        "Daulatabad Fort", "Sajjangad", "Panhala Fort", "Ajinkyatara",
    ],
    "temple": [
        "Bhimashankar Temple", "Lenyadri", "Vigneshwara Temple, Ozar", "Trimbakeshwar Shiva Temple",
        "Grishneshwar Temple", "Morgaon", "Chintamani Temple, Theur", "Ranjangaon Ganpati",
        "Khandoba Temple, Jejuri",
        "Siddhivinayak Temple, Mumbai", "Alandi", "Dehu", "Tulja Bhavani Temple", "Vithoba Temple",
        "Mahalakshmi Temple, Kolhapur", "Jyotiba Temple", "Shani Shingnapur", "Saptashrungi",
        "Shri Sai Baba Temple, Shirdi",
    ],
    "attraction": [
        "Ajanta Caves", "Karla Caves", "Bhaja Caves", "Naneghat",
        "Kalsubai", "Gateway of India", "Shaniwar Wada", "Aga Khan Palace",
        "Bibi Ka Maqbara", "Deekshabhoomi", "Pandavleni Caves",
        "Ellora Caves", "Elephanta Caves", "Lonar Lake", "Thoseghar Waterfalls",
        "Kas Plateau Reserved Forest", "Tadoba Andhari Tiger Reserve",
    ],
    "beach": ["Malvan", "Guhagar", "Vengurla"],
}

# We also open subcategories (like forts of one district), but only if the name has one of these words
GOOD_SUBCATEGORY = ["fort", "temple", "beach", "hill station", "cave", "tourist attraction",
                    "waterfall", "wildlife", "national park", "museum", "palace", "monument"]

BASE_PARAMS = {
    "action": "query", "format": "json", "redirects": 1,
    "prop": "extracts|coordinates|pageviews",
    "exintro": 1, "explaintext": 1, "exlimit": 20,
    "colimit": 500, "coprimary": "all",
    "pvipdays": 30,  # page views in the last 30 days: how popular is this place?
}


def pick_coordinates(coordinates):
    """Prefer the page's main coordinate. Accept another only if it is the only one."""
    for c in coordinates:
        if "primary" in c:
            return c
    if len(coordinates) == 1:
        return coordinates[0]
    return None


def fetch_pages(extra_params, place_type, places, famous=False):
    """Fetch pages from Wikipedia (handling pagination) and add them to places."""
    base = {**BASE_PARAMS, **extra_params}
    bookmark = {}
    while True:
        # Build the request fresh each time, so an old bookmark never leaks into the next one
        params = {**base, **bookmark}
        response = requests.get(URL, params=params, headers=HEADERS, timeout=30)

        if response.status_code == 429:
            print("Too many requests, waiting 10 seconds...")
            time.sleep(10)
            continue

        response.raise_for_status()
        result = response.json()

        for page in result.get("query", {}).get("pages", {}).values():
            if "missing" in page:
                print("NOT FOUND on Wikipedia, check the title:", page["title"])
                continue
            place = places.setdefault(page["title"], {"name": page["title"], "type": place_type})
            if famous:
                place["famous"] = True
            if page.get("extract"):
                place["description"] = page["extract"]
            if page.get("pageviews"):
                place["views"] = sum(v or 0 for v in page["pageviews"].values())
            if page.get("coordinates"):
                c = pick_coordinates(page["coordinates"])
                if c:
                    place["lat"] = c["lat"]
                    place["lon"] = c["lon"]

        if "continue" not in result:
            break
        bookmark = result["continue"]
        time.sleep(1)


def find_subcategories(category, depth=2):
    """List a category and its useful subcategories, going down a few levels."""
    found = [category]
    if depth == 0:
        return found
    params = {"action": "query", "format": "json", "list": "categorymembers",
              "cmtitle": category, "cmtype": "subcat", "cmlimit": 200}
    while True:
        response = requests.get(URL, params=params, headers=HEADERS, timeout=30)
        if response.status_code != 429:
            break
        print("Too many requests, waiting 10 seconds...")
        time.sleep(10)
    response.raise_for_status()
    time.sleep(1)
    for sub in response.json().get("query", {}).get("categorymembers", []):
        title = sub["title"].lower()
        if any(word in title for word in GOOD_SUBCATEGORY) and "people" not in title:
            found += find_subcategories(sub["title"], depth - 1)
    return found


if __name__ == "__main__":
    places = {}

    fetch_pages({"titles": "|".join(CITIES)}, "city", places)
    print("Cities - done")

    for place_type, titles in FAMOUS.items():
        fetch_pages({"titles": "|".join(titles)}, place_type, places, famous=True)
        time.sleep(1)
    print("Famous places - done")

    done = set()
    for place_type, category in CATEGORIES.items():
        for name in find_subcategories(category):
            if name in done:
                continue
            done.add(name)
            fetch_pages({"generator": "categorymembers", "gcmtitle": name,
                         "gcmtype": "page", "gcmnamespace": 0, "gcmlimit": 20},
                        place_type, places)
            print(name, "- done")
            time.sleep(1)

    # A famous place without coordinates can never be found, so look it up on the map
    for p in places.values():
        if p.get("famous") and "lat" not in p:
            coords = geocode(p["name"])
            if coords:
                p["lat"], p["lon"] = coords
            else:
                print("NO COORDINATES for famous place:", p["name"])

    places = [p for p in places.values() if p.get("description")]
    print("Total places:", len(places))
    print("With coordinates:", sum("lat" in p for p in places))
    print("With page views:", sum("views" in p for p in places))

    with open("places.json", "w", encoding="utf-8") as f:
        json.dump(places, f, ensure_ascii=False, indent=2)
