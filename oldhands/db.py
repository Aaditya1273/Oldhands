"""SQLite plus files on disk. The raw recording is always written first and never overwritten."""
import json
import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path

DATA = Path(os.environ.get("OLDHANDS_DATA", Path(__file__).parent.parent / "data"))

GATE_CLIPS = """
CREATE TABLE IF NOT EXISTS gate_clips (
  id TEXT PRIMARY KEY,
  role TEXT NOT NULL CHECK (role IN ('library', 'test', 'unknown', 'eval', 'eval_unknown')),
  state TEXT NOT NULL,
  slot INTEGER NOT NULL,
  note TEXT NOT NULL DEFAULT '',
  raw_file TEXT NOT NULL,
  settings TEXT NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('saved', 'ready', 'unusable')),
  error TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
  box_id TEXT NOT NULL DEFAULT ''
);
"""
SCHEMA = GATE_CLIPS + """
CREATE TABLE IF NOT EXISTS sessions (
  token_hash TEXT PRIMARY KEY,
  expires_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS login_failures (at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS machines (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL UNIQUE COLLATE NOCASE
);
-- One sound a machine makes, and what the teacher said about it.
CREATE TABLE IF NOT EXISTS lessons (
  id TEXT PRIMARY KEY,
  machine_id INTEGER NOT NULL REFERENCES machines(id),
  title TEXT NOT NULL DEFAULT '',
  kind TEXT NOT NULL DEFAULT '' CHECK (kind IN ('', 'normal', 'problem')),
  expert TEXT NOT NULL DEFAULT '',
  -- collecting: needs clips or an answer. answered: needs the owner's check.
  -- live: searchable. held: failed the re-test, not searchable.
  status TEXT NOT NULL DEFAULT 'collecting' CHECK (status IN ('collecting', 'answered', 'live', 'held')),
  held_reason TEXT NOT NULL DEFAULT '',
  gate_state TEXT NOT NULL DEFAULT '',
  voice_id TEXT NOT NULL DEFAULT '',
  voice_raw TEXT NOT NULL DEFAULT '',
  voice_box_id TEXT NOT NULL DEFAULT '',
  voice_public INTEGER NOT NULL DEFAULT 0,
  peaks TEXT NOT NULL DEFAULT '[]',
  transcript TEXT NOT NULL DEFAULT '',
  transcript_state TEXT NOT NULL DEFAULT '' CHECK (transcript_state IN ('', 'waiting', 'failed', 'done')),
  transcript_error TEXT NOT NULL DEFAULT '',
  answered_at TEXT NOT NULL DEFAULT '',
  link_hash TEXT UNIQUE,
  link_expires INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);
CREATE TABLE IF NOT EXISTS clips (
  id TEXT PRIMARY KEY,
  machine_id INTEGER NOT NULL REFERENCES machines(id),
  lesson_id TEXT REFERENCES lessons(id),
  raw_file TEXT NOT NULL,
  settings TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'saved' CHECK (status IN ('saved', 'ready', 'unusable')),
  error TEXT NOT NULL DEFAULT '',
  vector BLOB,
  result TEXT NOT NULL DEFAULT '',
  pinecone_ok INTEGER NOT NULL DEFAULT 0,
  box_id TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);
CREATE TABLE IF NOT EXISTS demo_samples (
  slot TEXT PRIMARY KEY,
  clip_id TEXT NOT NULL REFERENCES clips(id)
);
CREATE TABLE IF NOT EXISTS sandbox (
  token_hash TEXT PRIMARY KEY,
  answer TEXT NOT NULL,
  expires_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS usage (
  day TEXT NOT NULL, service TEXT NOT NULL, n INTEGER NOT NULL,
  PRIMARY KEY (day, service)
);
-- Copies of deleted recordings that still have to go: 'pinecone' is retried, 'box' needs a person.
CREATE TABLE IF NOT EXISTS leftovers (
  id INTEGER PRIMARY KEY,
  service TEXT NOT NULL, ref TEXT NOT NULL, name TEXT NOT NULL,
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""


@contextmanager
def connect():
    DATA.mkdir(parents=True, exist_ok=True)
    (DATA / "raw").mkdir(exist_ok=True)
    (DATA / "wav").mkdir(exist_ok=True)
    (DATA / "voice").mkdir(exist_ok=True)
    con = sqlite3.connect(DATA / "oldhands.db", timeout=10)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA foreign_keys=ON")
    try:
        _upgrade(con)
        con.executescript(SCHEMA)
        with con:
            yield con
    finally:
        con.close()


def _upgrade(con) -> None:
    """The first deployed gate_clips table did not have the evaluation roles or box_id."""
    old = con.execute("SELECT sql FROM sqlite_master WHERE name = 'gate_clips'").fetchone()
    if old and "eval_unknown" not in old[0]:
        cols = "id, role, state, slot, note, raw_file, settings, status, error, created_at"
        con.executescript(
            "BEGIN IMMEDIATE; ALTER TABLE gate_clips RENAME TO gate_clips_old;" + GATE_CLIPS +
            f"INSERT INTO gate_clips ({cols}) SELECT {cols} FROM gate_clips_old ORDER BY rowid;"
            "DROP TABLE gate_clips_old; COMMIT;")


def one(sql: str, *args):
    with connect() as con:
        return con.execute(sql, args).fetchone()


def rows(sql: str, *args) -> list[sqlite3.Row]:
    with connect() as con:
        return con.execute(sql, args).fetchall()


def run(sql: str, *args) -> int:
    with connect() as con:
        return con.execute(sql, args).rowcount


def get_meta(key: str) -> str:
    row = one("SELECT value FROM meta WHERE key = ?", key)
    return row[0] if row else ""


def set_meta(key: str, value: str) -> None:
    run("INSERT INTO meta VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value", key, value)


def voice_path(voice_id: str) -> Path:
    return DATA / "voice" / f"{voice_id}.m4a"


def wav_path(clip_id: str) -> Path:
    return DATA / "wav" / f"{clip_id}.wav"


def save_raw(name: str, body: bytes) -> None:
    """Write and flush to disk before anyone is told the clip is safe."""
    path = DATA / "raw" / name
    tmp = path.with_suffix(path.suffix + ".part")
    with open(tmp, "wb") as f:
        f.write(body)
        f.flush()
        os.fsync(f.fileno())
    tmp.replace(path)


def get_clip(clip_id: str):
    with connect() as con:
        return con.execute("SELECT * FROM gate_clips WHERE id = ?", (clip_id,)).fetchone()


def add_clip(clip_id, role, state, slot, note, raw_file, settings: dict) -> None:
    with connect() as con:
        con.execute(
            "INSERT OR IGNORE INTO gate_clips (id, role, state, slot, note, raw_file, settings, status)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, 'saved')",
            (clip_id, role, state, slot, note, raw_file, json.dumps(settings)),
        )


def set_status(clip_id: str, status: str, error: str = "") -> None:
    with connect() as con:
        con.execute("UPDATE gate_clips SET status = ?, error = ? WHERE id = ?", (status, error, clip_id))


def current_clips() -> list[sqlite3.Row]:
    """The newest usable clip for each slot. Older takes stay on disk."""
    with connect() as con:
        rows = con.execute("SELECT * FROM gate_clips WHERE status = 'ready' ORDER BY rowid").fetchall()
    return list({(r["role"], r["state"], r["slot"]): r for r in rows}.values())


def replaced_count() -> int:
    with connect() as con:
        ready = con.execute("SELECT count(*) FROM gate_clips WHERE status = 'ready'").fetchone()[0]
    return ready - len(current_clips())
