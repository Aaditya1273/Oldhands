"""Work that can wait: transcripts, Pinecone, Box and deletions.

SQLite is the to-do list, so a crash, a sleeping Sprite or a partner outage only
delays work. It runs after requests and at start-up; there is no timer, because an
idle Sprite is suspended.
"""
import hashlib
import json
import logging
import threading
import time

from . import backup, db, library, partners

ENABLED = True
_lock = threading.Lock()
_again = threading.Event()
log = logging.getLogger("oldhands")


def kick() -> None:
    _again.set()
    if ENABLED and not _lock.locked():
        threading.Thread(target=_drain, daemon=True).start()


def _drain() -> None:
    if not _lock.acquire(blocking=False):
        return
    try:
        while _again.is_set():
            _again.clear()
            run_once()
    finally:
        _lock.release()
    if _again.is_set():  # asked again between the last check and the release
        kick()


def run_once() -> None:
    library.sandbox_answer(None)  # drops expired sandbox text, also at every start-up
    for service, job in (("deepgram", _transcripts), ("pinecone", _pinecone), ("box", _box)):
        try:
            job()
            error = ""
        except partners.NotConnected:
            error = "Not connected yet."
        except partners.PartnerError as e:
            error = str(e)
        except Exception as e:  # a bug here must not stop the other partners
            log.error(json.dumps({"event": "worker_error", "service": service, "type": type(e).__name__}))
            error = "Something went wrong. It will be tried again."
        db.set_meta(f"error:{service}", error)


def _transcripts() -> None:
    for row in db.rows("SELECT id FROM lessons WHERE transcript_state = 'waiting' AND status = 'answered'"):
        library.transcribe(row["id"])


def _pinecone() -> None:
    gone = db.rows("SELECT * FROM leftovers WHERE service = 'pinecone'")
    new = db.rows("SELECT c.* FROM clips c JOIN lessons l ON l.id = c.lesson_id"
                  " WHERE l.status = 'live' AND c.status = 'ready' AND c.pinecone_ok = 0")
    if not gone and not new:
        partners.base_url("pinecone")
        return
    partners.ensure_index()
    for g in gone:
        partners.remove_vectors(int(g["name"]), [g["ref"]])
        db.run("DELETE FROM leftovers WHERE id = ?", g["id"])
    for machine in {c["machine_id"] for c in new}:
        batch = [c for c in new if c["machine_id"] == machine]
        partners.upsert(machine, [{"id": c["id"], "values": [float(x) for x in library._vec(c)],
                                   "metadata": {"lesson": c["lesson_id"]}} for c in batch])
        for c in batch:
            if not db.run("UPDATE clips SET pinecone_ok = 1 WHERE id = ?", c["id"]):  # deleted meanwhile
                partners.remove_vectors(machine, [c["id"]])


def _box() -> None:
    partners.base_url("box")
    done: dict[str, str] = {}
    for table, name, ref in (("clips", "raw_file", "box_id"), ("gate_clips", "raw_file", "box_id"),
                             ("lessons", "voice_raw", "voice_box_id")):
        for row in db.rows(f"SELECT id, {name} AS name FROM {table} WHERE {ref} = '' AND {name} != ''"):
            if row["name"] not in done:
                path = db.DATA / "raw" / row["name"]
                if not path.is_file():
                    continue
                done[row["name"]] = partners.box_upload(row["name"], path.read_bytes())
            if not db.run(f"UPDATE {table} SET {ref} = ? WHERE id = ?", done[row["name"]], row["id"]):
                db.run("INSERT INTO leftovers (service, ref, name) VALUES ('box', ?, ?)", done[row["name"]], row["name"])
    # A database copy whenever what Oldhands knows has changed.
    known = json.dumps([list(r) for r in db.rows(
        "SELECT l.id, l.title, l.transcript, l.voice_public, c.id FROM lessons l JOIN clips c ON c.lesson_id = l.id"
        " WHERE l.status = 'live' ORDER BY c.id")])
    mark = hashlib.sha256(known.encode()).hexdigest()
    if known != "[]" and db.get_meta("copied") != mark:
        name = f"oldhands-{time.strftime('%Y-%m-%d-%H%M%S', time.gmtime())}.db"
        db.set_meta(f"snapshot:{name}", partners.box_upload(name, backup.snapshot()))
        db.set_meta("copied", mark)
