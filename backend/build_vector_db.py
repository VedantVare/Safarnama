import json
from collections import Counter
import chromadb
from backend.districts import region_of

COLLECTION = "maharashtra_places"

# Pages that sit in the Wikipedia categories but are not places to visit
NOT_PLACES = {
    "Javji Bamble", "Nag Nayak of Sinhagad", "Deccan Odyssey",
    "Protected areas of India", "Shakta Pithas in Maharashtra",
    "Conservation reserves and community reserves of India",
    "Bharat Durga Mandir", "Pettah of Ahmednagar", "Deep Space (roller coaster)",
    "Scream Machine (Adlabs Imagica)", "Nitro (Imagicaa)",
    # ordinary towns and villages
    "Nallasopara", "Bhoom", "Kharda", "Songir", "Thalner", "Yerad", "Mulher",
}


# Well-known places in every region. Page views alone can miss some of these
WELL_KNOWN = {
    "Ganpatipule", "Harihareshwar", "Tarkarli", "Suvarnadurg", "Elephanta Caves", "Alibag", "Matheran",  # Konkan
    "Mahabaleshwar", "Panchgani", "Lonavala", "Panhala Fort", "Kas Plateau Reserved Forest",
    "Mahalakshmi Temple, Kolhapur", "Jyotiba Temple", "Vithoba Temple",             # Western Maharashtra
    "Shirdi", "Shri Sai Baba Temple, Shirdi", "Shani Shingnapur", "Saptashrungi",
    "Bhandardara", "Igatpuri", "Ratangad", "Toranmal",                              # North Maharashtra
    "Ellora Caves", "Daulatabad Fort", "Tulja Bhavani Temple", "Mahur, Maharashtra", "Mhaismal",  # Marathwada
    "Tadoba Andhari Tiger Reserve", "Lonar Wildlife Sanctuary", "Nagzira", "Anand Sagar", "Gawilghur",  # Vidarbha
}


def is_good_place(place):
    if place["name"] in NOT_PLACES:
        return False
    if place["name"].startswith(("List of", "Template:")):
        return False
    if len(place["description"]) < 80:
        return False
    return True


def in_maharashtra_area(place):
    """Rough box around the state. Catches wrong coordinates on Wikipedia."""
    return 15 <= place["lat"] <= 23 and 72 <= place["lon"] <= 81


def main():
    with open("places.json", "r", encoding="utf-8") as f:
        places = json.load(f)
    # Places we added by hand, because Wikipedia has no page for them
    with open("extra_places.json", "r", encoding="utf-8") as f:
        extra = json.load(f)
    extra_names = {p["name"] for p in extra}
    places = [p for p in places if p["name"] not in extra_names] + extra  # our own entry wins
    print("Loaded:", len(places))

    places = [p for p in places if is_good_place(p)]
    print("After cleaning:", len(places))

    ids, documents, metadatas = [], [], []
    for i, place in enumerate(places):
        ids.append(f"place_{i}")
        documents.append(f"{place['name']} ({place['type']}): {place['description']}")
        metadata = {"name": place["name"], "type": place["type"],
                    "famous": place.get("famous", False) or place["name"] in WELL_KNOWN, "views": place.get("views", 0), "region": region_of(place)}
        if "lat" in place and "lon" in place and in_maharashtra_area(place):
            metadata["lat"] = place["lat"]
            metadata["lon"] = place["lon"]
        metadatas.append(metadata)

    client = chromadb.PersistentClient(path="./chroma_db")
    # Start clean, so entries from an older run never stay behind
    if COLLECTION in [c.name for c in client.list_collections()]:
        client.delete_collection(COLLECTION)
    collection = client.create_collection(name=COLLECTION)
    for i in range(0, len(ids), 500):  # in batches, so a big list is never too much at once
        collection.add(ids=ids[i:i + 500], documents=documents[i:i + 500], metadatas=metadatas[i:i + 500])

    print("Stored in ChromaDB:", collection.count())
    print("With coordinates:", sum("lat" in m for m in metadatas))
    print("No coordinates, so never used:", sum("lat" not in m for m in metadatas))
    print(Counter(p["type"] for p in places))
    print(Counter(m["region"] for m in metadatas))


if __name__ == "__main__":
    main()