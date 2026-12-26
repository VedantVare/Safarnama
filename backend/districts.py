"""The districts of Maharashtra: which region each belongs to, and where its main town is."""
import re
from travel import haversine_km

# district: (region, lat, lon, other names)
DISTRICTS = {
    "Mumbai": ("Konkan", 19.08, 72.88, ["Mumbai City", "Mumbai Suburban"]),
    "Thane": ("Konkan", 19.22, 72.98, []),
    "Palghar": ("Konkan", 19.70, 72.77, []),
    "Raigad": ("Konkan", 18.64, 72.88, []),
    "Ratnagiri": ("Konkan", 16.99, 73.30, []),
    "Sindhudurg": ("Konkan", 16.10, 73.70, []),
    "Pune": ("Western Maharashtra", 18.52, 73.86, []),
    "Satara": ("Western Maharashtra", 17.68, 74.00, []),
    "Sangli": ("Western Maharashtra", 16.85, 74.58, []),
    "Kolhapur": ("Western Maharashtra", 16.70, 74.24, []),
    "Solapur": ("Western Maharashtra", 17.66, 75.91, []),
    "Nashik": ("North Maharashtra", 20.00, 73.79, ["Nasik"]),
    "Ahilyanagar": ("North Maharashtra", 19.09, 74.74, ["Ahmednagar", "Ahmadnagar", "Aahilyanagar"]),
    "Dhule": ("North Maharashtra", 20.90, 74.77, []),
    "Nandurbar": ("North Maharashtra", 21.37, 74.24, []),
    "Jalgaon": ("North Maharashtra", 21.01, 75.56, []),
    "Chhatrapati Sambhajinagar": ("Marathwada", 19.88, 75.32, ["Aurangabad", "Sambhajinagar", "Sambhaji Nagar"]),
    "Jalna": ("Marathwada", 19.84, 75.88, []),
    "Beed": ("Marathwada", 18.99, 75.76, []),
    "Dharashiv": ("Marathwada", 18.19, 76.04, ["Osmanabad"]),
    "Latur": ("Marathwada", 18.40, 76.56, []),
    "Nanded": ("Marathwada", 19.15, 77.32, []),
    "Parbhani": ("Marathwada", 19.27, 76.77, []),
    "Hingoli": ("Marathwada", 19.72, 77.15, []),
    "Buldhana": ("Vidarbha", 20.53, 76.18, ["Buldana"]),
    "Akola": ("Vidarbha", 20.71, 77.00, []),
    "Washim": ("Vidarbha", 20.11, 77.13, []),
    "Amravati": ("Vidarbha", 20.93, 77.75, []),
    "Yavatmal": ("Vidarbha", 20.39, 78.13, []),
    "Wardha": ("Vidarbha", 20.74, 78.60, []),
    "Nagpur": ("Vidarbha", 21.15, 79.09, []),
    "Bhandara": ("Vidarbha", 21.17, 79.65, []),
    "Gondia": ("Vidarbha", 21.46, 80.20, ["Gondiya"]),
    "Chandrapur": ("Vidarbha", 19.95, 79.30, []),
    "Gadchiroli": ("Vidarbha", 20.18, 80.00, []),
}
REGIONS = sorted({info[0] for info in DISTRICTS.values()})


def district_names(district):
    return [district] + DISTRICTS[district][3]


def district_from_text(text):
    """Find the first '<name> district' (or 'district of <name>') in a description."""
    first = None
    for district in DISTRICTS:
        for name in district_names(district):
            match = re.search(rf"{name} dist|dist\w*\.? (?:of )?{name}", text, re.IGNORECASE)
            if match and (first is None or match.start() < first[0]):
                first = (match.start(), district)
    return first[1] if first else None


def region_of(place):
    """Region from the description, or else from the nearest district town."""
    district = district_from_text(place.get("description", ""))
    if district is None:
        if "lat" not in place:
            return "unknown"
        district = min(DISTRICTS, key=lambda d: haversine_km(place["lat"], place["lon"], *DISTRICTS[d][1:3]))
    return DISTRICTS[district][0]
