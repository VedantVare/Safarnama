"""Our own contact details. They come from company.json, never from the AI, so they are always right."""
import json
import re
from pathlib import Path
from urllib.parse import quote

COMPANY_FILE = Path(__file__).resolve().parent / "company.json"


def contact_card(trip=None):
    """Return the contact details and buttons. Fields left empty in company.json are not shown.
    trip: the traveller's current plan, so their message to us already says which trip it is."""
    with open(COMPANY_FILE, "r", encoding="utf-8") as f:
        company = {key: str(value).strip() for key, value in json.load(f).items()}
    name = company["name"]
    subject = f"{trip['start']} to {trip['end']}, {trip['days']} days" if trip else "a trip in Maharashtra"
    hello = quote(f"Hello {name}, I would like help with my trip: {subject}.")

    buttons = []
    if company.get("whatsapp"):
        # WhatsApp needs the number with country code and only digits, like 919876543210
        number = re.sub(r"\D", "", company["whatsapp"])
        buttons.append({"label": "Chat on WhatsApp", "link": f"https://wa.me/{number}?text={hello}"})
    if company.get("phone"):
        buttons.append({"label": f"Call {company['phone']}", "link": "tel:" + re.sub(r"[^\d+]", "", company["phone"])})
    if company.get("email"):
        buttons.append({"label": f"Email {company['email']}",
                        "link": f"mailto:{company['email']}?subject={quote('Trip: ' + subject)}&body={hello}"})

    rows = [{"title": title, "text": company[key]} for key, title in
            [("contact_person", "Ask for"), ("hours", "Hours"), ("address", "Office")] if company.get(key)]
    if buttons:
        text = f"The {name} team can help you with your trip plan."
        if trip:
            text += f" Your message will already mention your trip: {subject}."
    else:
        text = f"{name} hasn't added its contact details yet. You can keep planning and changing your trip here."
    return {"title": f"Contact {name}", "text": text, "points": rows, "buttons": buttons}