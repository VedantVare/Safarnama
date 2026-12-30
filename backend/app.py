"""The web server. It gives the browser its pages, and answers messages under /api."""
import mimetypes
import os
import shutil
import sys
import time
from collections import defaultdict, deque
from pathlib import Path

BACKEND = Path(__file__).resolve().parent
sys.path.insert(0, str(BACKEND))  # so "import assistant" works on Vercel too

if os.getenv("VERCEL"):
    # On Vercel only /tmp can be written to, so work on a copy of our data there
    work = Path("/tmp/travel")
    work.mkdir(exist_ok=True)
    shutil.copytree(BACKEND / "chroma_db", work / "chroma_db", dirs_exist_ok=True)
    if (BACKEND / "geocode_cache.json").exists():
        shutil.copy(BACKEND / "geocode_cache.json", work)
    os.environ["HOME"] = "/tmp"  # ChromaDB downloads its embedding model into the home folder
    os.chdir(work)
else:
    os.chdir(BACKEND)

from typing import Literal, Optional
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from assistant import reply_to
from contact import contact_card
from vehicles import fleet

mimetypes.add_type("text/javascript", ".js")  # some Windows computers get this wrong
app = FastAPI(title="Safarnama")

MESSAGES_PER_MINUTE = 6
recent = defaultdict(deque)  # visitor's address -> times of their last messages


class Stop(BaseModel):
    name: str = Field(max_length=200)
    day: int


class TripState(BaseModel):
    """What we need to know about an earlier trip to be able to change it."""
    start: str = Field(max_length=100)
    end: str = Field(max_length=100)
    days: int = Field(ge=1, le=60)
    km: int = Field(0, ge=0, le=100000)
    stops: list[Stop] = Field(max_length=60)
    details: dict


class Message(BaseModel):
    role: Literal["user", "assistant"]
    kind: Literal["text", "trip", "card", "error"]
    text: str = Field(min_length=1, max_length=20000)
    trip: Optional[TripState] = None


class Chat(BaseModel):
    messages: list[Message] = Field(min_length=1, max_length=60)
    vehicle: Optional[str] = Field(None, max_length=50)  # what the visitor chose on the screen
    people: Optional[int] = Field(None, ge=1, le=500)


def check_speed(request):
    """Stop one visitor from using up the free AI limit for everyone."""
    visitor = request.headers.get("x-forwarded-for", request.client.host).split(",")[0]
    times = recent[visitor]
    while times and times[0] < time.time() - 60:
        times.popleft()
    if len(times) >= MESSAGES_PER_MINUTE:
        raise HTTPException(429, "That's a lot of messages in one minute. Wait a little, then send it again.")
    times.append(time.time())


@app.post("/api/reply")
def reply(chat: Chat, request: Request):
    """The browser sends the whole chat, and we return the next message. We store nothing."""
    last = chat.messages[-1]
    if last.role != "user" or not last.text.strip() or len(last.text) > 2000:
        raise HTTPException(422, "Send a message of up to 2000 characters.")
    check_speed(request)
    return reply_to([m.model_dump() for m in chat.messages], chat.vehicle, chat.people)


@app.get("/api/vehicles")
def vehicles(km: int = Query(0, ge=0, le=100000), days: int = Query(0, ge=0, le=60)):
    """All our vehicles. With km and days, each one also has the cost of that trip."""
    return fleet(km, days)


@app.get("/api/contact")
def contact(start: str = Query("", max_length=100), end: str = Query("", max_length=100),
            days: int = Query(0, ge=0, le=60), km: int = Query(0, ge=0, le=100000),
            vehicle: str = Query("", max_length=50)):
    """Our contact details. The trip and vehicle are optional: they go into the traveller's message to us."""
    trip = {"start": start, "end": end, "days": days, "km": km} if start and end and days else None
    return contact_card(trip, vehicle)


# Everything that is not /api comes from the frontend folder. This must stay last
app.mount("/", StaticFiles(directory=BACKEND.parent / "frontend", html=True))

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=8000)