"""One owner passcode. Only hashes of the passcode and session tokens are stored."""
import hashlib
import hmac
import os
import secrets
import sys
import time

from . import db

COOKIE = "oldhands_session"
SESSION_S = 7 * 86_400
# ponytail: one global limit, because the Sprite proxy's client IP header is not documented.
# Someone could lock logins for 15 minutes; existing sessions keep working.
MAX_FAILURES, FAILURE_WINDOW_S = 30, 900


def _file():
    return db.DATA / "passcode.hash"


def _scrypt(passcode: str, salt: bytes) -> bytes:
    return hashlib.scrypt(passcode.strip().encode(), salt=salt, n=2**14, r=8, p=1)


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def set_passcode(passcode: str) -> None:
    db.DATA.mkdir(parents=True, exist_ok=True)
    salt = secrets.token_bytes(16)
    _file().write_text(f"{salt.hex()}:{_scrypt(passcode, salt).hex()}")
    os.chmod(_file(), 0o600)


def check_passcode(passcode: str) -> bool:
    try:
        salt, want = _file().read_text().split(":")
    except FileNotFoundError:
        return False
    return hmac.compare_digest(_scrypt(passcode, bytes.fromhex(salt)).hex(), want)


def locked() -> bool:
    now = int(time.time())
    with db.connect() as con:
        con.execute("DELETE FROM login_failures WHERE at < ?", (now - FAILURE_WINDOW_S,))
        return con.execute("SELECT count(*) FROM login_failures").fetchone()[0] >= MAX_FAILURES


def record_failure() -> None:
    with db.connect() as con:
        con.execute("INSERT INTO login_failures VALUES (?)", (int(time.time()),))


def new_session() -> str:
    token, now = secrets.token_urlsafe(32), int(time.time())
    with db.connect() as con:
        con.execute("DELETE FROM sessions WHERE expires_at < ?", (now,))
        con.execute("INSERT INTO sessions VALUES (?, ?)", (_token_hash(token), now + SESSION_S))
    return token


def end_session(token: str | None) -> None:
    with db.connect() as con:
        con.execute("DELETE FROM sessions WHERE token_hash = ?", (_token_hash(token or ""),))


def valid_session(token: str | None) -> bool:
    if not token:
        return False
    with db.connect() as con:
        return con.execute(
            "SELECT 1 FROM sessions WHERE token_hash = ? AND expires_at > ?",
            (_token_hash(token), int(time.time())),
        ).fetchone() is not None


if __name__ == "__main__":
    # Reads the passcode from stdin so it never appears in the process list.
    code = sys.stdin.readline().strip()
    if len(code) < 12:
        sys.exit("Passcode must be at least 12 characters.")
    set_passcode(code)
    print("passcode set")
