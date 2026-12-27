from pathlib import Path
import chromadb
from chromadb.utils.embedding_functions import ONNXMiniLM_L6_V2
from geocoder import geocode
from travel import haversine_km

# Use the embedding model that is stored in our project, so the server never has to download it
MODEL_FOLDER = Path(__file__).resolve().parent / "onnx_model"
if MODEL_FOLDER.exists():
    ONNXMiniLM_L6_V2.DOWNLOAD_PATH = MODEL_FOLDER

client = chromadb.PersistentClient(path="./chroma_db")
collection = client.get_collection(name="maharashtra_places")


def get_coordinates(place_name):
    """Find a place's coordinates: our own database first, then a map search."""
    name = place_name.strip().title()
    for title in (name, f"{name}, Maharashtra"):
        found = collection.get(where={"name": title})
        if found["metadatas"] and "lat" in found["metadatas"][0]:
            meta = found["metadatas"][0]
            return meta["lat"], meta["lon"]
    return geocode(place_name)


# Words in the traveller's interests that match a type of place in our data
TYPE_WORDS = {
    "fort": ["fort", "trek", "history"],
    "temple": ["temple", "religious", "pilgrim", "spiritual"],
    "beach": ["beach", "sea", "konkan", "coast"],
    "hill_station": ["hill", "nature", "mountain"],
}


def wanted_types(interests):
    text = " ".join(interests).lower()
    return [t for t, words in TYPE_WORDS.items() if any(w in text for w in words)]


def same_place(a, b):
    """Two Wikipedia pages about one place, like 'Panhala' and 'Panhala Fort'."""
    same_first_word = a["name"].split()[0].strip(",") == b["name"].split()[0].strip(",")
    return same_first_word and haversine_km(a["lat"], a["lon"], b["lat"], b["lon"]) < 3


def find_candidates(start_coords, end_coords, interests):
    """Get every place in the area of the trip from ChromaDB, best ones first."""
    # 1. Only places inside a rectangle around start and end
    margin = 0.6  # in degrees, about 65 km
    where = {"$and": [
        {"lat": {"$gte": min(start_coords[0], end_coords[0]) - margin}},
        {"lat": {"$lte": max(start_coords[0], end_coords[0]) + margin}},
        {"lon": {"$gte": min(start_coords[1], end_coords[1]) - margin}},
        {"lon": {"$lte": max(start_coords[1], end_coords[1]) + margin}},
    ]}

    # 2. Semantic search, most relevant to the interests first
    query_text = "tourist places to visit: " + (", ".join(interests) or "popular sights")
    results = collection.query(query_texts=[query_text], n_results=400, where=where)

    places = []
    for doc, meta in zip(results["documents"][0], results["metadatas"][0]):
        places.append({**meta, "text": doc})

    # 3. Meaning search doesn't know what is popular, so put the wanted types first and
    #    rank by popularity. Unusual interests (like "wildlife") keep the search order
    types = wanted_types(interests)
    if types or not interests:
        places.sort(key=lambda p: (p["type"] in types, p["famous"], p["views"]), reverse=True)

    # 4. Keep only the best page for each place
    unique = []
    for p in places:
        if not any(same_place(p, q) for q in unique):
            unique.append(p)
    return unique