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
GATE_TITLES = {"normal": ("Normal", "normal"), "brake_rub": ("Brake rub", "problem"),
               "card_spokes": ("Card in spokes", "problem")}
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
