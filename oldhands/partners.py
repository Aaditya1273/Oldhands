"""Deepgram, Pinecone and Box, reached only through Sprites connectors.

Connectors are discovered at runtime. No API key ever reaches this code: the
Sprites gateway adds it. Paths follow the gateway's own usage notes.
"""
import json
import secrets
import subprocess
import time
import urllib.error
import urllib.request
from urllib.parse import quote

from . import db

# Attempts per UTC day, retries included. Protects the partner accounts from a runaway loop.
DAILY_LIMIT = {"deepgram": 60, "pinecone": 3000, "box": 600}
RETRY_STATUS = {429, 500, 502, 503, 504}
PAUSES = (1, 3)
INDEX, FOLDER = "oldhands", "Oldhands"


class PartnerError(Exception):
    """The message is safe to show the owner."""


class NotConnected(PartnerError):
    pass


_found: dict[str, tuple[float, str]] = {}


def base_url(name: str) -> str:
    """Ask the Sprite which connector it may use. Cached for a minute."""
    at, url = _found.get(name, (0.0, ""))
    if url and time.monotonic() - at < 60:
        return url
    try:
        out = subprocess.run(["sprite-env", "connectors", "find", name], capture_output=True, timeout=10, check=True)
        found = json.loads(out.stdout)
    except (OSError, subprocess.SubprocessError, ValueError) as e:
        raise NotConnected(f"{name.title()} is not connected.") from e
    connector = found.get("connector") or {}
    if found.get("match") != "connected" or connector.get("provider") != name:
        raise NotConnected(f"{name.title()} is not connected.")
    _found[name] = (time.monotonic(), connector["gateway_base_url"].rstrip("/"))
    return _found[name][1]


def connected(name: str) -> bool:
    try:
        return bool(base_url(name))
    except NotConnected:
        return False


def _count(name: str) -> None:
    with db.connect() as con:
        con.execute("INSERT INTO usage VALUES (date('now'), ?, 1) ON CONFLICT (day, service) DO UPDATE SET n = n + 1",
                    (name,))
        n = con.execute("SELECT n FROM usage WHERE day = date('now') AND service = ?", (name,)).fetchone()[0]
    if n > DAILY_LIMIT[name]:
        raise PartnerError(f"Today's {name.title()} limit is used up. It resets at midnight UTC.")


def _open(request, timeout):
    with urllib.request.urlopen(request, timeout=timeout) as r:
        return r.status, r.read()


def call(name: str, method: str, path: str, body: bytes | dict | None = None, content_type="application/json",
         timeout=20, ok=(), pauses=None) -> tuple[int, bytes]:
    """One request with retries. Statuses in `ok` are returned instead of raised."""
    url = base_url(name) + path
    data = json.dumps(body).encode() if isinstance(body, dict) else body
    for pause in (*(PAUSES if pauses is None else pauses), None):
        _count(name)
        request = urllib.request.Request(url, data, method=method, headers={"Content-Type": content_type} if data else {})
        try:
            return _open(request, timeout)
        except urllib.error.HTTPError as e:
            if e.code in ok:
                return e.code, e.read()
            problem = f"{name.title()} answered with an error ({e.code})."
            if e.code not in RETRY_STATUS:
                raise PartnerError(problem) from e
        except (OSError, TimeoutError) as e:
            problem = f"{name.title()} could not be reached."
        if pause is None:
            raise PartnerError(problem)
        time.sleep(pause)
    raise AssertionError("unreachable")


# --- Deepgram: speech to text

def transcribe(audio: bytes) -> str:
    # language=multi lets one answer mix English with Hindi and other languages.
    _, out = call("deepgram", "POST", "/v1/listen?model=nova-3&language=multi&smart_format=true", audio,
                  "audio/mp4", timeout=60)
    try:
        text = json.loads(out)["results"]["channels"][0]["alternatives"][0]["transcript"].strip()
    except (ValueError, LookupError, AttributeError) as e:
        raise PartnerError("Deepgram sent an answer that could not be read.") from e
    if not text:
        raise PartnerError("Deepgram heard no words. Type what was said instead.")
    return text


# --- Pinecone: nearest confirmed recording

def _namespace(machine_id: int) -> str:
    return f"machine-{machine_id}"


def ensure_index() -> None:
    status, out = call("pinecone", "GET", f"/indexes/{INDEX}", ok=(404,))
    if status == 404:
        call("pinecone", "POST", "/indexes", {
            "name": INDEX, "dimension": 512, "metric": "cosine",
            "spec": {"serverless": {"cloud": "aws", "region": "us-east-1"}}}, ok=(409,))
        raise PartnerError("Pinecone is preparing the index. Try again in a minute.")
    if not json.loads(out).get("status", {}).get("ready", True):
        raise PartnerError("Pinecone is preparing the index. Try again in a minute.")


def upsert(machine_id: int, vectors: list[dict]) -> None:
    """Returns only once Pinecone can read the vectors back, because writes appear with a delay."""
    ns = _namespace(machine_id)
    call("pinecone", "POST", f"/indexes/{INDEX}/vectors/upsert", {"vectors": vectors, "namespace": ns})
    ids = "&".join("ids=" + quote(v["id"]) for v in vectors)
    for _ in range(8):
        _, out = call("pinecone", "GET", f"/indexes/{INDEX}/vectors/fetch?{ids}&namespace={ns}")
        if len(json.loads(out).get("vectors", {})) == len(vectors):
            return
        time.sleep(1)
    raise PartnerError("Pinecone has not finished saving yet.")


def nearest(machine_id: int, vector: list[float]) -> tuple[str, float] | None:
    # One short try: someone is waiting, and the Sprite can search by itself.
    _, out = call("pinecone", "POST", f"/indexes/{INDEX}/query",
                  {"vector": vector, "topK": 1, "namespace": _namespace(machine_id)}, timeout=4, pauses=())
    matches = json.loads(out).get("matches") or []
    return (matches[0]["id"], float(matches[0].get("score", 0))) if matches else None


def remove_vectors(machine_id: int, ids: list[str]) -> None:
    call("pinecone", "POST", f"/indexes/{INDEX}/vectors/delete", {"ids": ids, "namespace": _namespace(machine_id)}, ok=(404,))


# --- Box: a copy of every original recording, off the Sprite

def box_folder() -> str:
    if folder := db.get_meta("box_folder"):
        return folder
    status, out = call("box", "POST", "/2.0/folders", {"name": FOLDER, "parent": {"id": "0"}}, ok=(409,))
    found = json.loads(out)
    folder = found["id"] if status != 409 else _conflict(found)
    db.set_meta("box_folder", folder)
    return folder


def _conflict(error: dict) -> str:
    """Box answers 409 with the item that already has this name. That is our earlier, retried upload."""
    try:
        conflicts = error["context_info"]["conflicts"]
        return (conflicts[0] if isinstance(conflicts, list) else conflicts)["id"]
    except (LookupError, TypeError) as e:
        raise PartnerError("Box refused the file. The account may be full.") from e


def box_upload(name: str, body: bytes) -> str:
    edge = secrets.token_hex(16)
    attributes = json.dumps({"name": name, "parent": {"id": box_folder()}})
    # Box requires "attributes" before "file".
    form = (f'--{edge}\r\nContent-Disposition: form-data; name="attributes"\r\n\r\n{attributes}\r\n'
            f'--{edge}\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\n'
            "Content-Type: application/octet-stream\r\n\r\n").encode() + body + f"\r\n--{edge}--\r\n".encode()
    status, out = call("box", "POST", "/upload/files/content", form, f"multipart/form-data; boundary={edge}",
                       timeout=60, ok=(409,))
    found = json.loads(out)
    return _conflict(found) if status == 409 else found["entries"][0]["id"]


def box_files() -> dict[str, str]:
    """name -> id for everything in our folder."""
    folder, files, offset = box_folder(), {}, 0
    while True:
        _, out = call("box", "GET", f"/2.0/folders/{folder}/items?fields=id,name,type&limit=1000&offset={offset}")
        page = json.loads(out)
        files |= {e["name"]: e["id"] for e in page["entries"] if e["type"] == "file"}
        offset += len(page["entries"])
        if not page["entries"] or offset >= page["total_count"]:
            return files


def box_download(file_id: str) -> bytes:
    return call("box", "GET", f"/2.0/files/{file_id}/content", timeout=60)[1]
