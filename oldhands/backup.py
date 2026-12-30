"""Backup and restore. Box holds every original recording and a copy of the database
from each time the library changed.

Restore (into a new, empty folder; it never touches the live data):
    python -m oldhands.backup restore /home/sprite/data-restored
"""
import re
import sqlite3
import sys
import tempfile
from pathlib import Path

from . import audio, db, partners


def snapshot() -> bytes:
    """A consistent copy of the database without sessions, links or sandbox text."""
    with tempfile.TemporaryDirectory(dir=db.DATA) as tmp:
        path = Path(tmp) / "copy.db"
        copy = sqlite3.connect(path)
        try:
            with db.connect() as con:
                con.backup(copy)
            copy.execute("PRAGMA journal_mode=DELETE")
            copy.executescript("DELETE FROM sessions; DELETE FROM login_failures; DELETE FROM sandbox;"
                               "UPDATE lessons SET link_hash = NULL; VACUUM;")
        finally:
            copy.close()
        return path.read_bytes()


def restore(target: Path) -> dict:
    """Rebuild a data folder from Box. Returns counts; anything missing is reported, not hidden."""
    if target.exists() and any(target.iterdir()):
        raise SystemExit(f"{target} is not empty. Choose a new folder.")
    files = partners.box_files()
    copies = sorted(n for n in files if re.fullmatch(r"oldhands-\d{4}-\d\d-\d\d-\d{6}\.db", n))
    if not copies:
        raise SystemExit("There is no database copy in Box yet.")
    body = partners.box_download(files[copies[-1]])
    target.mkdir(parents=True, exist_ok=True)
    live, db.DATA = db.DATA, target
    try:
        (target / "oldhands.db").write_bytes(body)
        wanted = {r["raw_file"]: ("clip", r["id"]) for t in ("clips", "gate_clips")
                  for r in db.rows(f"SELECT id, raw_file FROM {t} WHERE status != 'unusable'")}
        wanted |= {r["voice_raw"]: ("voice", r["voice_id"]) for r in db.rows("SELECT * FROM lessons WHERE voice_raw != ''")}
        missing = []
        for name, (what, ref) in wanted.items():
            if name not in files:
                missing.append(name)
                continue
            db.DATA = live  # partner calls count against the live daily limit
            content = partners.box_download(files[name])
            db.DATA = target
            db.save_raw(name, content)
            src = target / "raw" / name
            audio.to_wav(src, db.wav_path(ref)) if what == "clip" else audio.to_voice(src, db.voice_path(ref))
        return {"database": copies[-1], "recordings": len(wanted) - len(missing), "missing": missing}
    finally:
        db.DATA = live


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] != "restore":
        sys.exit(__doc__)
    result = restore(Path(sys.argv[2]))
    print(result)
    print("Set a new passcode for it, then point OLDHANDS_DATA at the new folder. See the README.")
    sys.exit(bool(result["missing"]))
