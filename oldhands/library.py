"""What Oldhands knows: machines, recordings, and what the teacher said about them.

It only ever repeats a confirmed answer. Below the match limit it returns no label.
"""
import hashlib
import json
import secrets
import threading
import time
import uuid

import numpy as np

from . import audio, db, embed, partners
from .gate import STATES

CLIPS_NEEDED = 4
LINK_S = 48 * 3600
PROVISIONAL_LIMIT = 0.90  # used only until evaluate.py freezes a limit measured on real recordings
GATE_TITLES = {"normal": ("Normal", "normal"), "problem_a": ("Problem A", "problem"),
               "problem_b": ("Problem B", "problem")}
_model = threading.Lock()  # one embedding at a time keeps memory use flat


class Refused(Exception):
    """The request cannot be done. The message is safe to show."""


def limit() -> tuple[float, bool]:
    """(match limit, whether it was measured and frozen)."""
    try:
        return json.loads((db.DATA / "threshold.json").read_text())["clap"], True
    except (OSError, ValueError, KeyError):
        return PROVISIONAL_LIMIT, False


def vector_of(clip_id: str) -> np.ndarray:
    with _model:
        return embed.embed(audio.load(db.wav_path(clip_id)))


# --- recordings

def add_clip(cid: str, machine_id: int, lesson_id: str | None, ext: str, body: bytes, settings: dict) -> None:
    """Save the raw recording before anything that can fail. The same id is the same clip."""
    raw = f"{cid}.{ext}"
    db.save_raw(raw, body)
    db.run("INSERT OR IGNORE INTO clips (id, machine_id, lesson_id, raw_file, settings) VALUES (?, ?, ?, ?, ?)",
           cid, machine_id, lesson_id, raw, json.dumps(settings))


def get_clip(cid: str):
    return db.one("SELECT * FROM clips WHERE id = ?", cid)


def prepare(cid: str):
    """Convert and embed. Safe to run again if it was interrupted."""
    clip = get_clip(cid)
    if clip["status"] == "saved":
        try:
            audio.to_wav(db.DATA / "raw" / clip["raw_file"], db.wav_path(cid))
            v = vector_of(cid)
            db.run("UPDATE clips SET status = 'ready', vector = ? WHERE id = ?", v.astype("<f4").tobytes(), cid)
        except audio.AudioError as e:
            db.run("UPDATE clips SET status = 'unusable', error = ? WHERE id = ?", str(e), cid)
    return get_clip(cid)


def _vec(row) -> np.ndarray:
    return np.frombuffer(row["vector"], "<f4")


def lesson_clips(lesson_id: str) -> list:
    return db.rows("SELECT * FROM clips WHERE lesson_id = ? AND status = 'ready' ORDER BY rowid", lesson_id)


def get_lesson(lesson_id: str):
    return db.one("SELECT l.*, m.name AS machine FROM lessons l JOIN machines m ON m.id = l.machine_id WHERE l.id = ?",
                  lesson_id)


# --- matching

def _confirmed(machine_id: int) -> list:
    return db.rows("SELECT c.id, c.vector, c.pinecone_ok, c.lesson_id, l.kind, l.title FROM clips c"
                   " JOIN lessons l ON l.id = c.lesson_id"
                   " WHERE l.machine_id = ? AND l.status = 'live' AND c.status = 'ready' ORDER BY c.rowid", machine_id)


def _nearest_here(known: list, v: np.ndarray, skip: str = ""):
    known = [r for r in known if r["id"] != skip]
    if not known:
        return None, 0.0
    scores = np.stack([_vec(r) for r in known]) @ v
    i = int(scores.argmax())
    return known[i], float(scores[i])


def search(machine_id: int, v: np.ndarray):
    """(nearest confirmed clip or None, score, who searched). Pinecone searches; the Sprite is the backup."""
    known = _confirmed(machine_id)
    if known and all(r["pinecone_ok"] for r in known):
        try:
            hit = partners.nearest(machine_id, [float(x) for x in v])
            by_id = {r["id"]: r for r in known}
            if hit and hit[0] in by_id:
                return by_id[hit[0]], hit[1], "Pinecone"
        except partners.PartnerError:
            pass
    row, score = _nearest_here(known, v)
    return row, score, "this Sprite"


def match(machine_id: int, v: np.ndarray) -> dict:
    """The only place that decides what the user is told. No label leaves here below the limit."""
    start = time.perf_counter()
    row, score, engine = search(machine_id, v)
    lim, measured = limit()
    hit = row is not None and score > lim
    return {"found": row["kind"] if hit else "none", "lesson_id": row["lesson_id"] if hit else "",
            "score": round(score, 4), "limit": lim, "measured": measured, "engine": engine,
            "ms": round(1000 * (time.perf_counter() - start), 1)}


def ask(cid: str) -> dict:
    clip = get_clip(cid)
    if not clip["result"]:
        result = match(clip["machine_id"], _vec(clip))
        db.run("UPDATE clips SET result = ? WHERE id = ?", json.dumps(result), cid)
        return result
    return json.loads(clip["result"])


# --- learning

def new_lesson(machine_id: int, title="", kind="", first_clip: str = "") -> str:
    if not db.one("SELECT 1 FROM machines WHERE id = ?", machine_id):
        raise Refused("Choose a machine first.")
    lid = str(uuid.uuid4())
    with db.connect() as con:
        con.execute("INSERT INTO lessons (id, machine_id, title, kind) VALUES (?, ?, ?, ?)", (lid, machine_id, title, kind))
        if first_clip and not con.execute(
                "UPDATE clips SET lesson_id = ? WHERE id = ? AND lesson_id IS NULL AND machine_id = ?",
                (lid, first_clip, machine_id)).rowcount:
            raise Refused("That recording is already part of a lesson.")
    return lid


def save_voice(voice_id: str, ext: str, body: bytes) -> list[int]:
    raw = f"voice-{voice_id}.{ext}"
    db.save_raw(raw, body)
    return audio.to_voice(db.DATA / "raw" / raw, db.voice_path(voice_id))


def _attach_voice(con, lesson, voice_id, ext, peaks, **more) -> int:
    values = {"voice_id": voice_id, "voice_raw": f"voice-{voice_id}.{ext}", "voice_box_id": "",
              "peaks": json.dumps(peaks), "status": "answered", "transcript": "", "transcript_state": "waiting",
              "transcript_error": "", "answered_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), **more}
    sets = ", ".join(f"{k} = ?" for k in values)
    return con.execute(f"UPDATE lessons SET {sets} WHERE id = ? AND status IN ('collecting', 'answered')",
                       (*values.values(), lesson["id"])).rowcount


def answer_here(lesson_id: str, voice_id: str, ext: str, body: bytes) -> None:
    """The teacher answers on the owner's phone."""
    lesson = get_lesson(lesson_id)
    if lesson["voice_id"] == voice_id:
        return
    if lesson["status"] not in ("collecting", "answered"):
        raise Refused("This lesson is already finished.")
    if len(lesson_clips(lesson_id)) < CLIPS_NEEDED:
        raise Refused(f"Record the machine {CLIPS_NEEDED} times first.")
    peaks = save_voice(voice_id, ext, body)
    with db.connect() as con:
        # A new recording needs its own permission, and any link sent earlier stops working.
        _attach_voice(con, lesson, voice_id, ext, peaks, voice_public=0, link_hash=None)
        if lesson["voice_box_id"]:
            con.execute("INSERT INTO leftovers (service, ref, name) VALUES ('box', ?, ?)",
                        (lesson["voice_box_id"], lesson["voice_raw"]))
    if lesson["voice_id"]:  # the owner recorded the answer again
        (db.DATA / "raw" / lesson["voice_raw"]).unlink(missing_ok=True)
        db.voice_path(lesson["voice_id"]).unlink(missing_ok=True)


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def make_link(lesson_id: str, expert: str) -> str:
    """A random link for one answer. Only its hash is stored. A new link replaces the old one."""
    if len(lesson_clips(lesson_id)) < CLIPS_NEEDED:
        raise Refused(f"Record the machine {CLIPS_NEEDED} times first.")
    token = secrets.token_urlsafe(32)
    if not db.run("UPDATE lessons SET link_hash = ?, link_expires = ?, expert = ? WHERE id = ? AND status = 'collecting'",
                  _hash(token), int(time.time()) + LINK_S, expert, lesson_id):
        raise Refused("This lesson already has an answer.")
    return token


def open_link(token: str):
    row = db.one("SELECT id FROM lessons WHERE link_hash = ? AND link_expires > ? AND status = 'collecting'",
                 _hash(token), int(time.time()))
    return get_lesson(row["id"]) if row else None


def answer_link(token: str, voice_id: str, ext: str, body: bytes, kind: str, public: bool) -> None:
    """Save the answer and use up the link in one step. A retry of the same answer is fine."""
    if db.one("SELECT 1 FROM lessons WHERE link_hash = ? AND voice_id = ?", _hash(token), voice_id):
        return
    lesson = open_link(token)
    if not lesson:
        raise Refused("This link has expired or was already used.")
    peaks = save_voice(voice_id, ext, body)
    with db.connect() as con:
        # The hash stays so that a retry is recognised. The status change is what uses the link up.
        still = con.execute("SELECT 1 FROM lessons WHERE id = ? AND status = 'collecting' AND link_hash = ?",
                            (lesson["id"], _hash(token))).fetchone()
        if not still or not _attach_voice(con, lesson, voice_id, ext, peaks, kind=kind, voice_public=int(public)):
            raise Refused("This link has expired or was already used.")


def transcribe(lesson_id: str) -> None:
    lesson = get_lesson(lesson_id)
    try:
        text = partners.transcribe(db.voice_path(lesson["voice_id"]).read_bytes())
    except partners.PartnerError as e:
        state, text, error = "failed", "", str(e)
    else:
        state, error = "done", ""
    db.run("UPDATE lessons SET transcript = ?, transcript_state = ?, transcript_error = ?"
           " WHERE id = ? AND voice_id = ? AND status = 'answered'", text, state, error, lesson_id, lesson["voice_id"])


def _key(kind: str, title: str) -> str:
    return "normal" if kind == "normal" else "problem:" + title.casefold()


def retest(lesson) -> str:
    """Would adding this lesson break an older sound? Returns the reason, or '' if all is well.

    Every confirmed clip is matched against all the others, before and after. The gate's
    Dec 29 test clips are checked too. The Dec 30 evaluation clips are never used here.
    """
    lim, _ = limit()
    mine = _key(lesson["kind"], lesson["title"])
    old = _confirmed(lesson["machine_id"])
    new = [{"id": c["id"], "vector": c["vector"], "kind": lesson["kind"], "title": lesson["title"]}
           for c in lesson_clips(lesson["id"])]

    def heard(v, known, skip=""):
        row, score = _nearest_here(known, v, skip)
        return _key(row["kind"], row["title"]) if row is not None and score > lim else None

    checks = [(_vec(r), r["id"], _key(r["kind"], r["title"]), r["title"]) for r in old]
    learned = db.rows("SELECT gate_state, kind, title FROM lessons WHERE machine_id = ? AND status = 'live' AND gate_state != ''",
                      lesson["machine_id"])
    for state in learned:
        for c in db.current_clips():
            if c["role"] == "test" and c["state"] == state["gate_state"]:
                checks.append((vector_of(c["id"]), "", _key(state["kind"], state["title"]), state["title"]))
    broken = sorted({title for v, cid, want, title in checks
                     if heard(v, old, cid) == want and heard(v, old + new, cid) != want})
    if broken:
        return f"Adding it would make Oldhands stop recognising: {', '.join(broken)}."
    ok = sum(heard(_vec(c), old + new, c["id"]) == mine for c in new)
    if ok < len(new) - 1:
        return f"Only {ok} of the {len(new)} new recordings were recognised as the same sound. Remove the odd ones and record them again."
    return ""


def confirm(lesson_id: str, title: str, kind: str, expert: str, transcript: str) -> str:
    """The owner has checked the words. Re-test, then make the clips searchable or hold them."""
    lesson = get_lesson(lesson_id)
    if lesson["status"] == "live":
        return ""
    if len(lesson_clips(lesson_id)) < CLIPS_NEEDED:
        raise Refused(f"Record the machine {CLIPS_NEEDED} times first.")
    if kind not in ("normal", "problem") or not title:
        raise Refused("Give the sound a name and choose Normal or Problem.")
    if kind == "problem" and not (lesson["voice_id"] and expert and transcript):
        raise Refused("A problem needs the teacher's recorded answer, their name and the words they said.")
    if lesson["voice_id"] and not (expert and transcript):
        raise Refused("Add the teacher's name and the words they said.")
    db.run("UPDATE lessons SET title = ?, kind = ?, expert = ?, transcript = ?, transcript_state = ? WHERE id = ?",
           title, kind, expert, transcript, "done" if transcript else "", lesson_id)
    reason = retest(get_lesson(lesson_id))
    db.run("UPDATE lessons SET status = ?, held_reason = ? WHERE id = ?", "held" if reason else "live", reason, lesson_id)
    return reason


def import_gate(machine_name="Sound check machine") -> int:
    """Start the library from the gate's own library clips, one lesson for each state."""
    clips = [c for c in db.current_clips() if c["role"] == "library"]
    if len(clips) < len(STATES) * CLIPS_NEEDED:
        raise Refused("Record all 12 library clips on the sound check page first.")
    vectors = {c["id"]: vector_of(c["id"]).astype("<f4").tobytes() for c in clips}
    with db.connect() as con:
        con.execute("INSERT OR IGNORE INTO machines (name) VALUES (?)", (machine_name,))
        mid = con.execute("SELECT id FROM machines WHERE name = ?", (machine_name,)).fetchone()[0]
        for state in STATES:
            if con.execute("SELECT 1 FROM lessons WHERE machine_id = ? AND gate_state = ?", (mid, state)).fetchone():
                continue
            lid, (title, kind) = str(uuid.uuid4()), GATE_TITLES[state]
            con.execute("INSERT INTO lessons (id, machine_id, title, kind, gate_state) VALUES (?, ?, ?, ?, ?)",
                        (lid, mid, title, kind, state))
            for c in clips:
                if c["state"] == state:
                    con.execute("INSERT OR IGNORE INTO clips (id, machine_id, lesson_id, raw_file, settings, status, vector, box_id)"
                                " VALUES (?, ?, ?, ?, ?, 'ready', ?, ?)",
                                (c["id"], mid, lid, c["raw_file"], c["settings"], vectors[c["id"]], c["box_id"]))
    return mid


# --- deleting

def delete(clips: list, lesson=None) -> None:
    """Remove from the Sprite now, from Pinecone as soon as it answers, and list what only a person can delete in Box."""
    box = [(c["box_id"], c["raw_file"]) for c in clips]
    files = [db.DATA / "raw" / c["raw_file"] for c in clips] + [db.wav_path(c["id"]) for c in clips]
    if lesson and lesson["voice_id"]:
        box.append((lesson["voice_box_id"], lesson["voice_raw"]))
        files += [db.DATA / "raw" / lesson["voice_raw"], db.voice_path(lesson["voice_id"])]
    with db.connect() as con:
        for c in clips:
            con.execute("DELETE FROM demo_samples WHERE clip_id = ?", (c["id"],))
            con.execute("DELETE FROM clips WHERE id = ?", (c["id"],))
            con.execute("DELETE FROM gate_clips WHERE id = ?", (c["id"],))
            if c["pinecone_ok"]:
                con.execute("INSERT INTO leftovers (service, ref, name) VALUES ('pinecone', ?, ?)", (c["id"], str(c["machine_id"])))
        if lesson:
            con.execute("DELETE FROM lessons WHERE id = ?", (lesson["id"],))
        # Daily database copies in Box may hold the deleted transcript.
        old = con.execute("SELECT value, key FROM meta WHERE key LIKE 'snapshot:%'").fetchall() if lesson else []
        con.execute("DELETE FROM meta WHERE key LIKE 'snapshot:%' AND ?", (bool(lesson),))
        for ref, name in [*box, *((o["value"], o["key"].split(":", 1)[1]) for o in old)]:
            if ref:
                con.execute("INSERT INTO leftovers (service, ref, name) VALUES ('box', ?, ?)", (ref, name))
    for f in files:
        f.unlink(missing_ok=True)


def delete_lesson(lesson_id: str) -> None:
    delete(db.rows("SELECT * FROM clips WHERE lesson_id = ?", lesson_id), get_lesson(lesson_id))


# --- the judges' sandbox. It keeps one typed line for an hour and never touches a lesson.

SANDBOX_S = 3600


def _purge_sandbox(con) -> None:
    con.execute("DELETE FROM sandbox WHERE expires_at < ?", (int(time.time()),))


def sandbox_teach(answer: str) -> str:
    token = secrets.token_urlsafe(32)
    with db.connect() as con:
        _purge_sandbox(con)
        if con.execute("SELECT count(*) FROM sandbox").fetchone()[0] >= 500:
            raise Refused("The sandbox is busy. Try again in a few minutes.")
        con.execute("INSERT INTO sandbox VALUES (?, ?, ?)", (_hash(token), answer, int(time.time()) + SANDBOX_S))
    return token


def sandbox_answer(token: str | None) -> str:
    with db.connect() as con:
        _purge_sandbox(con)
        row = con.execute("SELECT answer FROM sandbox WHERE token_hash = ?", (_hash(token or ""),)).fetchone()
    return row["answer"] if row else ""


def sample(slot: str):
    return db.one("SELECT c.* FROM demo_samples d JOIN clips c ON c.id = d.clip_id WHERE d.slot = ?", slot)


def demo_match(slot: str, sandbox_text: str = "") -> dict:
    """The real matcher on a published sample. With a sandbox answer, the taught sample competes too."""
    clip = sample(slot)
    result = match(clip["machine_id"], _vec(clip))
    taught = sample("unknown")
    if slot == "again" and sandbox_text and taught:
        score = float(_vec(taught) @ _vec(clip))
        if score > result["limit"] and score > result["score"]:
            return {**result, "found": "sandbox", "lesson_id": "", "score": round(score, 4), "engine": "this Sprite"}
    return result
