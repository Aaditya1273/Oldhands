"""Shared helpers. Every sound here is made by code. None of it is evidence of accuracy."""
import subprocess
import uuid
import wave

import numpy as np
import pytest
from fastapi.testclient import TestClient

from oldhands import audio, auth, db, evaluate, library, partners, worker
from oldhands.app import _hits, app

SAME = {"sec-fetch-site": "same-origin"}
CODE = "correct horse battery"


@pytest.fixture(autouse=True)
def data(request, tmp_path, monkeypatch):
    if "server" in request.fixturenames:  # browser tests use a separate process
        return
    monkeypatch.setattr(db, "DATA", tmp_path / "data")
    monkeypatch.setattr(worker, "ENABLED", False)
    monkeypatch.setattr(partners, "PAUSES", (0, 0))
    partners._found.clear()
    _hits.clear()
    auth.set_passcode(CODE)


@pytest.fixture
def client():
    return TestClient(app, base_url="https://testserver", follow_redirects=False)


@pytest.fixture
def owner(client):
    assert client.post("/login", content=f"passcode={CODE.replace(' ', '+')}", headers=SAME).status_code == 303
    return client


def tone(seconds=10.5, level=0.3):
    return level * np.sin(2 * np.pi * 440 * np.arange(int(seconds * audio.RATE)) / audio.RATE)


def write_wav(path, x):
    with wave.open(str(path), "wb") as w:
        w.setparams((1, 2, audio.RATE, 0, "NONE", ""))
        w.writeframes((x * 32767).astype("<i2").tobytes())
    return path


def recording(tmp_path, ext, x=None):
    src = write_wav(tmp_path / "src.wav", tone() if x is None else x)
    if ext == "wav":
        return src.read_bytes()
    out = tmp_path / f"out.{ext}"
    codec = ["-c:a", "aac"] if ext == "mp4" else ["-c:a", "libopus"]
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", src, *codec, out], check=True)
    return out.read_bytes()


def put(client, body, cid=None, ctype="audio/wav", headers=SAME, **params):
    q = {"role": "library", "state": "normal", "slot": 1, **params}
    return client.put(f"/api/gate/clips/{cid or uuid.uuid4()}", params=q, content=body,
                      headers={**headers, "content-type": ctype})



@pytest.fixture
def quick(monkeypatch):
    """Average spectrum shape instead of the neural model: fast, and works without the model file."""
    monkeypatch.setattr(library, "vector_of",
                        lambda cid: np.pad(evaluate.baseline(audio.load(db.wav_path(cid))), (0, 512 - 64)))


SOUNDS = {"hum": (90, 180), "scrape": (3000, 3600), "tick": (900, 1100), "whistle": (7000, 7300), "rattle": (400, 500)}


def sound(name, take=0):
    """Band-limited noise around different pitches. Takes of one sound differ only in their noise."""
    rng = np.random.default_rng([take, *SOUNDS[name]])
    n = int(10.5 * audio.RATE)
    spectrum = np.fft.rfft(rng.normal(size=n))
    f = np.fft.rfftfreq(n, 1 / audio.RATE)
    lo, hi = SOUNDS[name]
    x = np.fft.irfft(spectrum * ((f > lo) & (f < hi)), n)
    return 0.3 * x / np.abs(x).max() + 1e-3 * rng.normal(size=n)
