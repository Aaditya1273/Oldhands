"""Recorder, sign-in and sound gate. All audio is synthetic and is never used as evidence of accuracy."""
import json
import uuid
import wave

import numpy as np
import pytest
from fastapi.testclient import TestClient

from oldhands import audio, auth, db, embed, gate
from oldhands.app import app
from conftest import CODE, SAME, put, recording, tone, write_wav

# --- audio

@pytest.mark.parametrize("ext", ["webm", "mp4", "ogg", "wav"])
def test_recording_becomes_ten_seconds_of_48k_mono(owner, tmp_path, ext):
    cid = str(uuid.uuid4())
    r = put(owner, recording(tmp_path, ext), cid, f"audio/{ext};codecs=x")
    assert r.status_code == 200, r.text
    with wave.open(str(db.wav_path(cid))) as w:
        assert (w.getframerate(), w.getnchannels(), w.getnframes()) == (48_000, 1, 480_000)


@pytest.mark.parametrize("x,word", [(tone(4), "seconds long"), (np.zeros(504_000), "silent")])
def test_bad_audio_is_explained_and_the_raw_file_is_kept(owner, tmp_path, x, word):
    cid = str(uuid.uuid4())
    r = put(owner, recording(tmp_path, "wav", x), cid)
    assert r.status_code == 422 and word in r.json()["error"]
    assert (db.DATA / "raw" / f"{cid}.wav").exists()
    assert db.current_clips() == []


def test_ffmpeg_refuses_playlists(tmp_path):
    good = write_wav(tmp_path / "secret.wav", tone())
    evil = tmp_path / "evil.webm"
    evil.write_text(f"#EXTM3U\n#EXTINF:10,\nfile://{good}\n#EXT-X-ENDLIST\n")
    with pytest.raises(audio.AudioError):
        audio.to_wav(evil, tmp_path / "out.wav")


# --- API

def test_upload_needs_login_and_same_origin(client, owner, tmp_path):
    body = recording(tmp_path, "wav")
    assert put(TestClient(app), body).status_code == 401
    assert put(owner, body, headers={"sec-fetch-site": "cross-site"}).status_code == 403
    assert put(owner, body, headers={}).status_code == 403
    assert put(owner, body, headers={"origin": "https://testserver"}).status_code == 200


def test_upload_validation(owner):
    assert put(owner, b"x", ctype="text/html").status_code == 415
    assert put(owner, b"x", slot=9).status_code == 400
    assert put(owner, b"x", role="unknown", state="unknown").status_code == 400
    assert put(owner, b"").status_code == 400
    assert put(owner, b"x" * (4 * 1024 * 1024 + 1)).status_code == 413
    assert put(owner, b"not audio").status_code == 422
    assert put(owner, b"x", settings="[1]").status_code == 400


def test_retry_with_same_id_is_one_clip(owner, tmp_path):
    cid, body = str(uuid.uuid4()), recording(tmp_path, "wav")
    assert put(owner, body, cid).json() == put(owner, body, cid).json()
    assert len(db.current_clips()) == 1 and db.replaced_count() == 0


def test_rerecording_replaces_but_is_counted(owner, tmp_path):
    body, last = recording(tmp_path, "wav"), str(uuid.uuid4())
    put(owner, body)
    put(owner, body, last)
    assert [c["id"] for c in db.current_clips()] == [last]
    assert db.replaced_count() == 1


def test_interrupted_conversion_finishes_on_retry(owner, tmp_path):
    cid, body = str(uuid.uuid4()), recording(tmp_path, "wav")
    with db.connect():
        pass
    db.save_raw(f"{cid}.wav", body)
    db.add_clip(cid, "library", "normal", 1, "", f"{cid}.wav", {})
    assert put(owner, body, cid).json()["status"] == "ready"


def test_mic_settings_are_saved_without_device_ids(owner, tmp_path):
    given = {"noiseSuppression": False, "sampleRate": 48000, "deviceId": "abc", "groupId": "def"}
    r = put(owner, recording(tmp_path, "wav"), settings=json.dumps(given))
    assert r.json()["settings"] == {"noiseSuppression": False, "sampleRate": 48000}


def test_login_cookie_lockout_and_pages(client):
    assert client.get("/gate").headers["location"] == "/login"
    ok = client.post("/login", content="passcode=correct+horse+battery", headers=SAME)
    cookie = ok.headers["set-cookie"].lower()
    assert all(w in cookie for w in ("httponly", "secure", "samesite=strict"))
    page = client.get("/gate")
    assert page.status_code == 200 and page.text.count('class="button slot"') == 23
    for _ in range(auth.MAX_FAILURES):
        assert client.post("/login", content="passcode=no", headers=SAME).status_code == 401
    assert client.post("/login", content="passcode=correct+horse+battery", headers=SAME).status_code == 429
    assert client.get("/gate").status_code == 200  # existing sessions survive a lockout


def test_no_plain_secrets_on_disk(owner):
    blob = b"".join(p.read_bytes() for p in db.DATA.rglob("*") if p.is_file())
    assert CODE.encode() not in blob and owner.cookies[auth.COOKIE].encode() not in blob


# --- gate rule

def results(known=6, fault_as_normal=0, rejected=5):
    out = []
    truths = ["normal"] * 2 + ["brake_rub"] * 2 + ["card_spokes"] * 2
    for i, t in enumerate(truths):
        near = t if i < known else ("normal" if i >= 6 - fault_as_normal else "brake_rub")
        out.append(gate.Result(str(i), t, near, 0.9))
    return out + [gate.Result("u", "unknown", "normal", 0.6 if i < rejected else 0.9) for i in range(5)]


@pytest.mark.parametrize("kw,ok", [
    ({}, True),
    ({"known": 5, "rejected": 4}, True),
    ({"known": 4}, False),
    ({"rejected": 3}, False),
    ({"known": 5, "fault_as_normal": 1}, False),
])
def test_gate_rule(kw, ok):
    row = next(r for r in gate.sweep(results(**kw)) if r.threshold == 0.75)
    assert row.passed is ok


def test_gate_sweep_range_and_strict_threshold():
    rows = gate.sweep([gate.Result("a", "normal", "normal", 0.75)])
    assert (rows[0].threshold, rows[-1].threshold, len(rows)) == (0.50, 0.99, 50)
    by = {r.threshold: r.known_correct for r in rows}
    assert by[0.74] == 1 and by[0.75] == 0


def test_gate_refuses_to_run_with_missing_clips(capsys):
    assert gate.main() == 2
    assert "23 of 23 clips missing" in capsys.readouterr().out


# --- model

def test_log_mel_shape_and_peak():
    m = embed.log_mel(tone(5))
    assert m.shape == (1001, 64)
    centres = embed._mel_to_hz(np.linspace(embed._hz_to_mel(50), embed._hz_to_mel(14000), 66))[1:-1]
    assert abs(centres[m[500].argmax()] - 440) < 40


@pytest.mark.skipif(not embed.MODEL.exists(), reason="model not downloaded (scripts/fetch_model.sh)")
def test_embedding_is_a_repeatable_unit_vector():
    a, b = embed.embed(tone(10)), embed.embed(tone(10))
    assert a.shape == (512,) and abs(np.linalg.norm(a) - 1) < 1e-5 and np.array_equal(a, b)
