"""Oldhands web app: every page and API route."""
import contextlib
import json
import logging
import os
import sys
import time
import uuid
from collections import defaultdict, deque
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool as bg
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from . import audio, auth, db, library, partners, worker
from .gate import EVAL_SLOTS, SLOTS, STATES
from .library import Refused

HERE = Path(__file__).parent
MAX_UPLOAD = 4 * 1024 * 1024  # 10 seconds at 256 kbit/s is about 0.3 MB; a minute of speech is under 2 MB
TYPES = {"audio/webm": "webm", "audio/mp4": "mp4", "audio/ogg": "ogg", "audio/wav": "wav"}
# Kept from MediaStreamTrack.getSettings(). Device ids are dropped: they identify a phone.
SETTINGS = {"echoCancellation", "noiseSuppression", "autoGainControl", "sampleRate", "sampleSize",
            "channelCount", "latency", "mimeType", "audioBitsPerSecond"}
SECURE = os.environ.get("OLDHANDS_INSECURE") != "1"  # set to 1 only for plain-HTTP local development
SANDBOX_COOKIE = "oldhands_sandbox"
DEMO_SLOTS = {"fault": "A known problem", "normal": "A normal sound", "unknown": "A sound it does not know",
              "again": "The same unknown sound, recorded again"}

log = logging.getLogger("oldhands")
log.setLevel(logging.INFO)
if not log.handlers:
    log.addHandler(logging.StreamHandler(sys.stdout))


@contextlib.asynccontextmanager
async def lifespan(_):
    worker.kick()  # finish whatever was waiting when the Sprite stopped
    yield


app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
# Compressed only here: recordings are served in ranges, which must stay as they are.
app.mount("/static", GZipMiddleware(StaticFiles(directory=HERE / "static"), minimum_size=1000), name="static")
templates = Jinja2Templates(directory=HERE / "templates")


# --- guards

# ponytail: one shared counter per action, because the Sprite proxy's client address header is
# not documented. A flood slows public pages for everyone, but cannot run up a bill.
LIMITS = {"demo": (240, 60), "sandbox": (30, 60), "answer": (60, 60)}
_hits: dict[str, deque] = defaultdict(deque)


def limited(name: str):
    def check():
        most, window = LIMITS[name]
        now, hits = time.monotonic(), _hits[name]
        while hits and hits[0] < now - window:
            hits.popleft()
        if len(hits) >= most:
            raise HTTPException(429, "Too many requests just now. Wait a minute and try again.")
        hits.append(now)
    return Depends(check)


@app.middleware("http")
async def guard(request: Request, call_next):
    start = time.perf_counter()
    if request.method not in ("GET", "HEAD", "OPTIONS") and not _same_origin(request):
        response = JSONResponse({"error": "Request came from another site."}, status_code=403)
    else:
        try:
            response = await call_next(request)
        except Exception as e:
            log.error(json.dumps({"event": "crash", "type": type(e).__name__, "route": _route(request)}))
            response = _problem(request, "Something went wrong here. Your saved recordings are safe. Try again.", 500)
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; media-src 'self' blob:; object-src 'none'; base-uri 'none'; "
        "form-action 'self'; frame-ancestors 'none'")
    response.headers["Permissions-Policy"] = "microphone=(self), camera=(), geolocation=()"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Strict-Transport-Security"] = "max-age=31536000"
    response.headers["X-Content-Type-Options"] = "nosniff"
    if request.url.path.startswith("/static/"):
        response.headers["Cache-Control"] = "max-age=600"
    else:
        response.headers["Cache-Control"] = "no-store"
        # The route pattern, never the real path: no ids, names, addresses or tokens in the log.
        log.info(json.dumps({"event": "request", "method": request.method, "route": _route(request),
                             "status": response.status_code, "ms": round(1000 * (time.perf_counter() - start))}))
    return response


def _route(request: Request) -> str:
    return getattr(request.scope.get("route"), "path", "unmatched")


def _same_origin(request: Request) -> bool:
    site = request.headers.get("sec-fetch-site")  # set by the browser; a page cannot forge it
    if site:
        return site == "same-origin"
    origin = request.headers.get("origin")
    return bool(origin) and urlsplit(origin).netloc == request.headers.get("host")


async def _body(request: Request, limit: int) -> bytes:
    chunks, size = [], 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > limit:
            raise HTTPException(413, "The recording is too large.")
        chunks.append(chunk)
    return b"".join(chunks)


async def _form(request: Request) -> dict[str, str]:
    """One-line text fields, trimmed. Transcripts may keep their line breaks."""
    fields = parse_qs((await _body(request, 20_000)).decode("utf-8", "replace"))
    return {k: v[0].strip()[:4000] if k == "transcript" else " ".join(v[0].split())[:80] for k, v in fields.items()}


async def _recording(request: Request) -> tuple[bytes, str]:
    ext = TYPES.get(request.headers.get("content-type", "").split(";")[0].strip().lower())
    if not ext:
        raise HTTPException(415, "This type of recording is not supported.")
    body = await _body(request, MAX_UPLOAD)
    if not body:
        raise HTTPException(400, "The recording is empty.")
    return body, ext


def _settings(text: str) -> dict:
    try:
        return {k: v for k, v in json.loads(text[:4000]).items()
                if k in SETTINGS and isinstance(v, (bool, int, float, str)) and len(str(v)) <= 80}
    except (ValueError, AttributeError):
        raise HTTPException(400, "Bad microphone settings.") from None


def _signed_in(request: Request) -> bool:
    return auth.valid_session(request.cookies.get(auth.COOKIE))


def _require_owner(request: Request) -> None:
    if not _signed_in(request):
        raise HTTPException(401, "Please sign in again.")


OWNER = [Depends(_require_owner)]


def _problem(request: Request, message: str, status: int):
    if "text/html" in request.headers.get("accept", "") and not request.url.path.startswith("/api/"):
        return page(request, "error.html", status_code=status, message=message)
    return JSONResponse({"error": message}, status_code=status)


@app.exception_handler(404)
@app.exception_handler(405)
@app.exception_handler(HTTPException)
async def http_error(request: Request, exc):
    if exc.status_code == 401 and request.method == "GET" and not request.url.path.startswith("/api/"):
        return RedirectResponse("/login", 303)
    message = "There is nothing here." if exc.detail == "Not Found" else exc.detail
    return _problem(request, message, exc.status_code)


@app.exception_handler(Refused)
async def refused(request: Request, exc: Refused):
    return _problem(request, str(exc), 409)


@app.exception_handler(audio.AudioError)
async def bad_audio(request: Request, exc: audio.AudioError):
    return _problem(request, str(exc), 422)


def page(request: Request, name: str, status_code=200, **values) -> HTMLResponse:
    values.setdefault("owner", _signed_in(request))
    return templates.TemplateResponse(request, name, values, status_code=status_code)


def _day(stamp: str) -> str:
    return time.strftime("%-d %B %Y", time.strptime(stamp[:10], "%Y-%m-%d")) if stamp else ""


def _mic(settings: str) -> str:
    s = json.loads(settings or "{}")
    word = {False: "off", True: "ON"}
    names = {"echoCancellation": "echo cancellation", "noiseSuppression": "noise suppression", "autoGainControl": "auto gain"}
    text = "Microphone: " + ", ".join(f"{n} {word.get(s.get(k), 'not reported')}" for k, n in names.items()) + "."
    if any(s.get(k) is not False for k in names):
        text += " This phone did not confirm that all processing is off, so the sound may be altered."
    return text


templates.env.filters |= {"day": _day, "mic": _mic, "loads": json.loads}


# --- health and sign-in

@app.get("/health")
def health():
    with db.connect() as con:
        con.execute("SELECT 1")
    return {"ok": True}


@app.get("/login")
def login_page(request: Request):
    return page(request, "login.html", error="", here="login")


@app.post("/login")
async def login(request: Request):
    form = parse_qs((await _body(request, 2000)).decode("utf-8", "replace"))
    if await bg(auth.locked):
        return page(request, "login.html", 429, error="Too many wrong passcodes. Wait 15 minutes and try again.")
    if not await bg(auth.check_passcode, form.get("passcode", [""])[0]):
        await bg(auth.record_failure)
        return page(request, "login.html", 401, error="That passcode is not right.")
    response = RedirectResponse("/setup" if await bg(lambda: _next(_steps())) else "/ask", 303)
    response.set_cookie(auth.COOKIE, await bg(auth.new_session), max_age=auth.SESSION_S,
                        httponly=True, secure=SECURE, samesite="strict")
    return response


@app.post("/logout")
def logout(request: Request):
    auth.end_session(request.cookies.get(auth.COOKIE))
    response = RedirectResponse("/", 303)
    response.delete_cookie(auth.COOKIE)
    return response


# --- the public demo

@app.get("/")
def home(request: Request):
    if "app" in request.query_params and _signed_in(request):
        return RedirectResponse("/ask", 303)  # the installed app opens on the recorder, not on the story
    ready = {r["slot"]: r["name"] for r in db.rows("SELECT d.slot, m.name FROM demo_samples d JOIN clips c ON c.id = d.clip_id"
                                                   " JOIN machines m ON m.id = c.machine_id")}
    return page(request, "home.html", here="home", machine=", ".join(sorted(set(ready.values()))), samples={k: v for k, v in DEMO_SLOTS.items() if k in ready and k != "again"},
                sandbox={"unknown", "again"} <= set(ready), measured=(db.DATA / "eval.json").exists())


def _result(request: Request, result: dict, **more):
    lesson = library.get_lesson(result["lesson_id"]) if result["lesson_id"] else None
    return page(request, "_result.html", r=result, lesson=lesson, **more)


@app.get("/demo/{slot}", dependencies=[limited("demo")])
def demo_result(slot: str, request: Request):
    if slot not in DEMO_SLOTS or not library.sample(slot):
        raise HTTPException(404, "This sample is not published yet.")
    typed = library.sandbox_answer(request.cookies.get(SANDBOX_COOKIE)) if slot == "again" else ""
    result = library.demo_match(slot, typed)
    return _result(request, result, demo=True, typed=typed, slot=slot)


@app.get("/demo/{slot}/audio", dependencies=[limited("demo")])
def demo_audio(slot: str):
    clip = library.sample(slot) if slot in DEMO_SLOTS else None
    if not clip:
        raise HTTPException(404, "This sample is not published yet.")
    return FileResponse(db.wav_path(clip["id"]), media_type="audio/wav")


@app.post("/demo/teach", dependencies=[limited("sandbox")])
async def demo_teach(request: Request):
    form = await _form(request)
    if not form.get("answer"):
        raise HTTPException(400, "Type what the sound is first.")
    token = await bg(library.sandbox_teach, form["answer"])
    response = JSONResponse({"ok": True})
    response.set_cookie(SANDBOX_COOKIE, token, max_age=library.SANDBOX_S, httponly=True, secure=SECURE, samesite="strict")
    return response


@app.get("/voice/{voice_id}")
def voice(voice_id: uuid.UUID, request: Request):
    lesson = db.one("SELECT voice_public, status FROM lessons WHERE voice_id = ?", str(voice_id))
    public = lesson and lesson["voice_public"] and lesson["status"] == "live"
    path = db.voice_path(str(voice_id))
    if not (public or _signed_in(request)) or not path.is_file():
        raise HTTPException(404, "There is no such recording.")
    return FileResponse(path, media_type="audio/mp4")


@app.get("/eval")
def evaluation(request: Request):
    try:
        summary = json.loads((db.DATA / "eval.json").read_text())
    except (OSError, ValueError):
        summary = None
    return page(request, "eval.html", s=summary, here="eval")


# --- the teacher's one-time link. The token stays in the URL fragment, which browsers never send,
# so it cannot appear in any server or proxy log. The page's script sends it as a header.

@app.get("/answer")
def answer_page(request: Request):
    return page(request, "answer.html", owner=False)


def _link(request: Request):
    lesson = library.open_link(request.headers.get("x-link-token", ""))
    if not lesson:
        raise HTTPException(410, "This link has expired or was already used. Ask for a new one.")
    return lesson


@app.get("/api/answer", dependencies=[limited("answer")])
def answer_info(request: Request):
    lesson = _link(request)
    return {"machine": lesson["machine"], "expert": lesson["expert"]}


@app.get("/api/answer/audio", dependencies=[limited("answer")])
def answer_audio(request: Request):
    clip = library.lesson_clips(_link(request)["id"])[0]
    return FileResponse(db.wav_path(clip["id"]), media_type="audio/wav")


@app.put("/api/answer/{voice_id}", dependencies=[limited("answer")])
async def put_answer(voice_id: uuid.UUID, kind: str, request: Request, public: bool = False):
    if kind not in ("normal", "problem"):
        raise HTTPException(400, "Choose Normal or Problem.")
    token = request.headers.get("x-link-token", "")
    body, ext = await _recording(request)
    await bg(library.answer_link, token, str(voice_id), ext, body, kind, public)
    worker.kick()
    return {"next": ""}


# --- the owner: ask

def _machines():
    """The machine with the most known sounds first: pages use it unless another is chosen."""
    return db.rows("SELECT m.*, (SELECT count(*) FROM lessons l WHERE l.machine_id = m.id AND l.status = 'live') AS sounds"
                   " FROM machines m ORDER BY sounds DESC, m.id")


@app.get("/ask", dependencies=OWNER)
def ask_page(request: Request, machine: int = 0):
    machines = _machines()
    chosen = next((m for m in machines if m["id"] == machine), machines[0] if machines else None)
    waiting = db.rows("SELECT l.id, l.expert, l.title, l.status, m.name AS machine FROM lessons l JOIN machines m ON m.id = l.machine_id"
                      " WHERE l.status IN ('answered', 'held') ORDER BY l.created_at")
    return page(request, "ask.html", machines=machines, chosen=chosen, waiting=waiting, here="ask")


@app.post("/machines", dependencies=OWNER)
async def add_machine(request: Request):
    name = (await _form(request)).get("name")
    if not name:
        raise HTTPException(400, "Type the machine's name.")
    await bg(db.run, "INSERT OR IGNORE INTO machines (name) VALUES (?)", name)
    row = await bg(db.one, "SELECT id FROM machines WHERE name = ?", name)
    return RedirectResponse(f"/ask?machine={row['id']}", 303)


@app.put("/api/clips/{clip_id}", dependencies=OWNER)
async def put_recording(clip_id: uuid.UUID, request: Request, machine: int, lesson: str = "", demo: str = "", settings: str = "{}"):
    """A 10-second machine recording: a question, a lesson clip or a demo sample."""
    kept, cid = _settings(settings), str(clip_id)
    clip = await bg(library.get_clip, cid)
    if clip is None:
        if not await bg(db.one, "SELECT 1 FROM machines WHERE id = ?", machine):
            raise HTTPException(400, "Choose a machine first.")
        if lesson and not await bg(db.one, "SELECT 1 FROM lessons WHERE id = ? AND machine_id = ? AND status IN ('collecting', 'held')", lesson, machine):
            raise HTTPException(409, "This lesson is not taking recordings.")
        if demo and demo not in DEMO_SLOTS:
            raise HTTPException(400, "Unknown sample.")
        body, ext = await _recording(request)
        await bg(library.add_clip, cid, machine, lesson or None, ext, body, kept)
    clip = await bg(library.prepare, cid)
    if clip["status"] == "unusable":
        raise HTTPException(422, clip["error"])
    worker.kick()
    if demo:
        await bg(db.run, "INSERT INTO demo_samples VALUES (?, ?) ON CONFLICT (slot) DO UPDATE SET clip_id = excluded.clip_id", demo, cid)
        return {"next": "/demo-setup"}
    if clip["lesson_id"]:
        return {"next": f"/lessons/{clip['lesson_id']}"}
    await bg(library.ask, cid)
    return {"next": f"/asks/{cid}"}


@app.get("/clips/{clip_id}/audio", dependencies=OWNER)
def recording_audio(clip_id: uuid.UUID):
    path = db.wav_path(str(clip_id))
    if not path.is_file():
        raise HTTPException(404, "There is no such recording.")
    return FileResponse(path, media_type="audio/wav")


def _found(row, what="recording"):
    if not row:
        raise HTTPException(404, f"That {what} was deleted or never existed.")
    return row


@app.get("/asks/{clip_id}", dependencies=OWNER)
def ask_result(clip_id: uuid.UUID, request: Request):
    clip = _found(library.get_clip(str(clip_id)))
    if clip["status"] != "ready":
        raise HTTPException(422, clip["error"] or "This recording was not finished. Record it again.")
    result = library.ask(clip["id"])
    lesson = library.get_lesson(result["lesson_id"]) if result["lesson_id"] else None
    return page(request, "ask_result.html", r=result, lesson=lesson, clip=clip, here="ask",
                gone=bool(result["lesson_id"] and not lesson))


@app.post("/asks/{clip_id}/teach", dependencies=OWNER)
def teach_from_ask(clip_id: uuid.UUID):
    clip = _found(library.get_clip(str(clip_id)))
    lesson = clip["lesson_id"] or library.new_lesson(clip["machine_id"], first_clip=clip["id"])
    return RedirectResponse(f"/lessons/{lesson}", 303)


@app.post("/asks/{clip_id}/delete", dependencies=OWNER)
def delete_ask(clip_id: uuid.UUID):
    library.delete([_found(library.get_clip(str(clip_id)))])
    worker.kick()
    return RedirectResponse("/ask", 303)


@app.post("/clips/{clip_id}/delete", dependencies=OWNER)
def delete_clip(clip_id: uuid.UUID):
    """Take one bad recording out of an unfinished lesson."""
    clip = _found(library.get_clip(str(clip_id)))
    lesson = library.get_lesson(clip["lesson_id"]) if clip["lesson_id"] else None
    if not lesson or lesson["status"] not in ("collecting", "held"):
        raise Refused("Only recordings of an unfinished sound can be removed one by one.")
    if lesson["gate_state"]:
        raise Refused("This recording is part of the sound check, so it is kept as evidence.")
    library.delete([clip])
    worker.kick()
    return RedirectResponse(f"/lessons/{lesson['id']}", 303)


# --- the owner: teach

@app.get("/teach", dependencies=OWNER)
def teach_page(request: Request):
    return page(request, "teach.html", machines=_machines(), here="teach",
                titles=[r[0] for r in db.rows("SELECT DISTINCT title FROM lessons WHERE title != '' ORDER BY title")])


@app.post("/teach", dependencies=OWNER)
async def teach(request: Request):
    form = await _form(request)
    if not form.get("title") or form.get("kind") not in ("normal", "problem") or not form.get("machine", "").isdigit():
        raise HTTPException(400, "Choose the machine, name the sound, and say if it is normal or a problem.")
    lesson = await bg(library.new_lesson, int(form["machine"]), form["title"], form["kind"])
    return RedirectResponse(f"/lessons/{lesson}", 303)


@app.get("/lessons/{lesson_id}", dependencies=OWNER)
def lesson_page(lesson_id: uuid.UUID, request: Request):
    lesson = _found(library.get_lesson(str(lesson_id)), "lesson")
    return page(request, "lesson.html", l=lesson, clips=library.lesson_clips(lesson["id"]), needed=library.CLIPS_NEEDED,
                here="library", link_open=lesson["status"] == "collecting" and lesson["link_expires"] > time.time())


@app.post("/api/lessons/{lesson_id}/link", dependencies=OWNER)
async def lesson_link(lesson_id: uuid.UUID, request: Request):
    expert = (await _form(request)).get("expert")
    if not expert:
        raise HTTPException(400, "Type the teacher's name first.")
    _found(await bg(library.get_lesson, str(lesson_id)), "lesson")
    # Shown once. Only its hash is stored.
    return {"path": f"/answer#{await bg(library.make_link, str(lesson_id), expert)}"}


@app.put("/api/lessons/{lesson_id}/voice/{voice_id}", dependencies=OWNER)
async def lesson_voice(lesson_id: uuid.UUID, voice_id: uuid.UUID, request: Request):
    _found(await bg(library.get_lesson, str(lesson_id)), "lesson")
    body, ext = await _recording(request)
    await bg(library.answer_here, str(lesson_id), str(voice_id), ext, body)
    worker.kick()
    return {"next": f"/lessons/{lesson_id}"}


@app.post("/lessons/{lesson_id}/transcribe", dependencies=OWNER)
def lesson_transcribe(lesson_id: uuid.UUID):
    db.run("UPDATE lessons SET transcript_state = 'waiting', transcript_error = '' WHERE id = ? AND status = 'answered'"
           " AND transcript_state = 'failed'", str(lesson_id))
    worker.kick()
    return RedirectResponse(f"/lessons/{lesson_id}", 303)


@app.get("/api/lessons/{lesson_id}/state", dependencies=OWNER)
def lesson_state(lesson_id: uuid.UUID):
    lesson = _found(library.get_lesson(str(lesson_id)), "lesson")
    return {"state": f"{lesson['status']} {lesson['transcript_state']}"}


@app.post("/lessons/{lesson_id}/confirm", dependencies=OWNER)
async def lesson_confirm(lesson_id: uuid.UUID, request: Request):
    form = await _form(request)
    lesson = _found(await bg(library.get_lesson, str(lesson_id)), "lesson")
    await bg(library.confirm, lesson["id"], form.get("title", ""), form.get("kind", ""), form.get("expert", ""), form.get("transcript", ""))
    # A teacher who answered by link gave or refused permission on that page. The owner cannot change it.
    if not lesson["link_hash"]:
        await bg(db.run, "UPDATE lessons SET voice_public = ? WHERE id = ?", int(form.get("public") == "yes"), lesson["id"])
    worker.kick()
    return RedirectResponse(f"/lessons/{lesson_id}", 303)


@app.post("/lessons/{lesson_id}/delete", dependencies=OWNER)
def lesson_delete(lesson_id: uuid.UUID):
    _found(library.get_lesson(str(lesson_id)), "lesson")
    library.delete_lesson(str(lesson_id))
    worker.kick()
    return RedirectResponse("/library", 303)


# --- the owner: library, demo samples, sound check

@app.get("/library", dependencies=OWNER)
def library_page(request: Request):
    lessons = db.rows("SELECT l.*, m.name AS machine, (SELECT count(*) FROM clips c WHERE c.lesson_id = l.id AND c.status = 'ready') AS clips,"
                      " (SELECT count(*) FROM clips c WHERE c.lesson_id = l.id AND c.status = 'ready' AND c.pinecone_ok = 0) AS unsearched"
                      " FROM lessons l JOIN machines m ON m.id = l.machine_id ORDER BY m.id, l.created_at")
    return page(request, "library.html", lessons=lessons, here="library",
                leftovers=db.rows("SELECT * FROM leftovers WHERE service = 'box' ORDER BY id"))


def _steps() -> list[dict]:
    """What the owner still has to do, in order."""
    have = {(c["role"], c["state"], c["slot"]) for c in db.current_clips()}
    clips, later = len(have & set(SLOTS)), len(have & set(EVAL_SLOTS))
    lessons = db.rows("SELECT id, status FROM lessons WHERE gate_state != '' ORDER BY rowid")
    ready = sum(l["status"] == "live" for l in lessons)
    unfinished = next((l["id"] for l in lessons if l["status"] != "live"), "")
    samples = db.one("SELECT count(*) FROM demo_samples")[0]
    frozen = library.limit()[1]
    return [
        {"title": "Record the sound check", "status": f"{clips} of {len(SLOTS)} recorded.", "done": clips == len(SLOTS),
         "url": "/gate", "action": "Record the next clip" if clips else "Start recording"},
        {"title": "Put the recordings in the library", "done": bool(lessons), "url": "/library/import-gate", "post": True,
         "status": "" if lessons else "Do this only after the sound check has been scored and has passed.", "action": "Use these recordings"},
        {"title": "Get the teacher's answers", "done": bool(lessons) and not unfinished,
         "status": f"{ready} of {len(STATES)} sounds ready.", "url": f"/lessons/{unfinished}" if unfinished else "/library", "action": "Open the next sound"},
        {"title": "Record the demo sounds", "status": f"{samples} of {len(DEMO_SLOTS)} published on the home page.",
         "done": samples == len(DEMO_SLOTS), "url": "/demo-setup", "action": "Record demo sounds"},
        {"title": "Measure the accuracy", "done": frozen and later == len(EVAL_SLOTS), "url": "/gate" if frozen else "/eval",
         "status": f"{later} of {len(EVAL_SLOTS)} new clips recorded." if frozen else "Needs new clips, recorded on a later day, after the match limit is frozen.",
         "action": "Record the new clips" if frozen else "See the accuracy page"},
    ]


def _next(steps: list[dict]) -> dict | None:
    return next((s for s in steps if not s["done"]), None)


@app.get("/setup", dependencies=OWNER)
def setup_page(request: Request):
    used = {r["service"]: r["n"] for r in db.rows("SELECT * FROM usage WHERE day = date('now')")}
    services = [{"name": n.title(), "job": job, "error": db.get_meta(f"error:{n}"), "used": used.get(n, 0), "most": partners.DAILY_LIMIT[n]}
                for n, job in (("deepgram", "writes down the answer"), ("pinecone", "finds the nearest sound"), ("box", "keeps a copy of every recording"))]
    steps = _steps()
    return page(request, "setup.html", steps=steps, next=_next(steps), services=services, here="setup")


@app.post("/library/import-gate", dependencies=OWNER)
def import_gate():
    library.import_gate()
    return RedirectResponse("/library", 303)


@app.post("/sync", dependencies=OWNER)
def sync():
    worker.kick()
    return RedirectResponse("/setup", 303)


@app.post("/leftovers/{item}/done", dependencies=OWNER)
def leftover_done(item: int):
    db.run("DELETE FROM leftovers WHERE id = ? AND service = 'box'", item)
    return RedirectResponse("/library", 303)


@app.get("/demo-setup", dependencies=OWNER)
def demo_setup(request: Request, machine: int = 0):
    slots, machines = [], _machines()
    chosen = next((m for m in machines if m["id"] == machine), machines[0] if machines else None)
    for slot, label in DEMO_SLOTS.items():
        clip = library.sample(slot)
        result = library.demo_match(slot) if clip else None
        slots.append({"slot": slot, "label": label, "clip": clip, "result": result,
                      "lesson": library.get_lesson(result["lesson_id"]) if result and result["lesson_id"] else None})
    return page(request, "demo_setup.html", slots=slots, machines=machines, chosen=chosen, here="setup")


@app.post("/demo-setup/{slot}/remove", dependencies=OWNER)
def demo_remove(slot: str):
    clip = library.sample(slot)
    if clip:
        library.delete([clip])
        worker.kick()
    return RedirectResponse("/demo-setup", 303)


@app.get("/gate", dependencies=OWNER)
def gate_page(request: Request, clip: str = ""):
    clips = {(c["role"], c["state"], c["slot"]): c for c in db.current_clips()}
    frozen = library.limit()[1]
    slots = [{"role": r, "state": s, "slot": i, "id": f"{r}-{s}-{i}", "clip": clips.get((r, s, i))}
             for r, s, i in SLOTS + (EVAL_SLOTS if frozen else [])]
    chosen = next((s for s in slots if s["id"] == clip), None) or next((s for s in slots if not s["clip"]), slots[0])
    last = max(clips.values(), key=lambda c: c["created_at"], default=None)
    return page(request, "gate.html", slots=slots, now=chosen, last=last, done=sum(bool(s["clip"]) for s in slots), here="setup")


@app.put("/api/gate/clips/{clip_id}", dependencies=OWNER)
async def put_clip(clip_id: uuid.UUID, role: str, state: str, slot: int, request: Request,
                   note: str = "", settings: str = "{}"):
    """Save the raw recording first, then convert. Retrying with the same id is safe."""
    if (role, state, slot) not in SLOTS + EVAL_SLOTS:
        raise HTTPException(400, "Unknown recording slot.")
    if role.startswith("eval") and not (await bg(library.limit))[1]:
        raise HTTPException(409, "The match limit must be frozen before these clips are recorded.")
    note = " ".join(note.split())[:80]
    if state == "unknown" and not note:
        raise HTTPException(400, "Say what the unknown sound is.")
    kept, cid = _settings(settings), str(clip_id)
    clip = await bg(db.get_clip, cid)
    if clip is None:
        body, ext = await _recording(request)
        raw = f"{cid}.{ext}"
        await bg(db.save_raw, raw, body)
        await bg(db.add_clip, cid, role, state, slot, note, raw, kept)
        clip = await bg(db.get_clip, cid)
    if clip["status"] == "saved":
        await bg(_convert, clip)
        clip = await bg(db.get_clip, cid)
    if clip["status"] == "unusable":
        raise HTTPException(422, clip["error"])
    worker.kick()
    return {"id": cid, "status": clip["status"], "settings": json.loads(clip["settings"]), "next": "/gate"}


def _convert(clip) -> None:
    try:
        audio.to_wav(db.DATA / "raw" / clip["raw_file"], db.wav_path(clip["id"]))
    except audio.AudioError as e:
        db.set_status(clip["id"], "unusable", str(e))
    else:
        db.set_status(clip["id"], "ready")


@app.get("/api/gate/clips/{clip_id}/audio", dependencies=OWNER)
def clip_audio(clip_id: uuid.UUID):
    return recording_audio(clip_id)
