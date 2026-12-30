"""Teach, ask, learn, demo, partners, deletion, backup and evaluation, with computer-made sounds."""
import json
import time
import uuid

import numpy as np
import pytest
from fastapi.testclient import TestClient

import fake_gateway
from conftest import CODE, SAME, SOUNDS, recording, sound
from oldhands import app as web
from oldhands import backup, db, evaluate, gate, library, partners, worker
from oldhands.app import app

pytestmark = pytest.mark.usefixtures("quick")
HTML = {**SAME, "accept": "text/html"}


@pytest.fixture
def gateway(tmp_path, monkeypatch):
    state, server, base = fake_gateway.start()
    tools = tmp_path / "bin"
    tools.mkdir()
    fake_gateway.install(tools, base)
    monkeypatch.setenv("PATH", f"{tools}:{__import__('os').environ['PATH']}")
    yield state
    server.shutdown()


@pytest.fixture
def machine(owner):
    r = owner.post("/machines", content="name=Test+rig", headers=SAME)
    return int(r.headers["location"].split("=")[1])


def send(c, tmp_path, name, take=0, cid=None, **params):
    return c.put(f"/api/clips/{cid or uuid.uuid4()}", params=params, content=recording(tmp_path, "wav", sound(name, take)),
                 headers={**SAME, "content-type": "audio/wav"})


def voice(tmp_path):
    return recording(tmp_path, "webm", sound("rattle", 99)[: 3 * 48_000])


def teach(c, tmp_path, machine, name, title, kind="problem", public="yes"):
    r = c.post("/teach", content=f"machine={machine}&title={title}&kind={kind}", headers=SAME)
    lesson = r.headers["location"].split("/")[-1]
    for take in range(4):
        assert send(c, tmp_path, name, take, machine=machine, lesson=lesson).status_code == 200
    if kind == "problem":
        r = c.put(f"/api/lessons/{lesson}/voice/{uuid.uuid4()}", content=voice(tmp_path), headers={**SAME, "content-type": "audio/webm"})
        assert r.status_code == 200, r.text
    r = c.post(f"/lessons/{lesson}/confirm", headers=SAME,
               content=f"title={title}&kind={kind}&expert=Test+Voice&transcript=Test+words&public={public}" if kind == "problem"
               else f"title={title}&kind=normal")
    assert r.status_code == 303, r.text
    return lesson


def ask(c, tmp_path, machine, name, take=50):
    r = send(c, tmp_path, name, take, machine=machine)
    assert r.status_code == 200, r.text
    return r.json()["next"], c.get(r.json()["next"]).text


def status(lesson):
    return library.get_lesson(lesson)["status"]


# --- teach and ask

def test_problem_plays_the_voice_and_normal_is_never_called_safe(owner, tmp_path, machine):
    lesson = teach(owner, tmp_path, machine, "scrape", "Brake")
    teach(owner, tmp_path, machine, "hum", "Normal", "normal")
    assert status(lesson) == "live"
    _, text = ask(owner, tmp_path, machine, "scrape")
    vid = library.get_lesson(lesson)["voice_id"]
    assert f"/voice/{vid}" in text and "Test Voice" in text and "Test words" in text and "Recorded" in text
    r = owner.get(f"/voice/{vid}")
    assert r.status_code == 200 and r.content[4:8] == b"ftyp"
    _, text = ask(owner, tmp_path, machine, "hum")
    assert "Closest to a normal recording" in text and "This does not mean the machine is safe." in text


def test_below_the_limit_no_label_is_shown_anywhere(owner, tmp_path, machine):
    teach(owner, tmp_path, machine, "scrape", "Brakey")
    url, text = ask(owner, tmp_path, machine, "whistle")
    assert "No match recorded" in text and "No match does not mean the machine is safe." in text
    assert "Brakey" not in text and "Test Voice" not in text and "0." not in text.split("result")[1].split("Your recording")[0]
    assert json.loads(library.get_clip(url.split("/")[-1])["result"])["lesson_id"] == ""


def test_other_machines_are_not_searched(owner, tmp_path, machine):
    teach(owner, tmp_path, machine, "scrape", "Brake")
    other = int(owner.post("/machines", content="name=Other", headers=SAME).headers["location"].split("=")[1])
    assert "No match recorded" in ask(owner, tmp_path, other, "scrape")[1]


def test_pages_start_with_the_machine_that_has_sounds(owner, tmp_path, machine):
    other = int(owner.post("/machines", content="name=Other", headers=SAME).headers["location"].split("=")[1])
    teach(owner, tmp_path, other, "hum", "Normal", "normal")
    assert "What is the Other doing?" in owner.get("/ask").text
    assert f"machine={other}&" in owner.get("/demo-setup").text.replace("&amp;", "&")
    chosen = owner.get(f"/demo-setup?machine={machine}").text.replace("&amp;", "&")
    assert f"machine={machine}&" in chosen and f"machine={other}&" not in chosen


def test_score_equal_to_the_limit_is_not_a_match(owner, tmp_path, machine, monkeypatch):
    lesson = teach(owner, tmp_path, machine, "scrape", "Brake")
    v = library._vec(library.lesson_clips(lesson)[0])
    monkeypatch.setattr(library, "search", lambda m, x: (library._confirmed(m)[0], 0.9, "x"))
    assert library.match(machine, v)["found"] == "none"


def test_a_problem_cannot_be_saved_without_a_real_answer(owner, tmp_path, machine):
    lesson = owner.post("/teach", content=f"machine={machine}&title=X&kind=problem", headers=SAME).headers["location"].split("/")[-1]
    say = lambda: owner.put(f"/api/lessons/{lesson}/voice/{uuid.uuid4()}", content=voice(tmp_path),  # noqa: E731
                            headers={**SAME, "content-type": "audio/webm"})
    assert say().status_code == 409  # four machine recordings come first
    for take in range(4):
        send(owner, tmp_path, "tick", take, machine=machine, lesson=lesson)
    r = owner.post(f"/lessons/{lesson}/confirm", content="title=X&kind=problem&expert=A&transcript=made+up", headers=SAME)
    assert r.status_code == 409 and status(lesson) == "collecting"
    assert say().status_code == say().status_code == 200  # recording the answer again replaces it
    assert len(list((db.DATA / "voice").iterdir())) == 1


# --- the learning loop

def asked(owner, tmp_path, machine, name="whistle"):
    url, _ = ask(owner, tmp_path, machine, name)
    lesson = owner.post(url + "/teach", headers=SAME).headers["location"].split("/")[-1]
    assert owner.post(url + "/teach", headers=SAME).headers["location"].endswith(lesson)  # a double tap is one lesson
    r = owner.post(f"/api/lessons/{lesson}/link", content="expert=Test+Voice", headers=SAME)
    assert r.status_code == 409
    for take in range(3):
        send(owner, tmp_path, name, take, machine=machine, lesson=lesson)
    r = owner.post(f"/api/lessons/{lesson}/link", content="expert=Test+Voice", headers=SAME)
    return lesson, r.json()["path"].split("#")[1]


def reply(tmp_path, token, vid=None, kind="problem", body=None, **params):
    return TestClient(app, base_url="https://testserver").put(
        f"/api/answer/{vid or uuid.uuid4()}", params={"kind": kind, **params}, content=body or voice(tmp_path),
        headers={**SAME, "content-type": "audio/webm", "x-link-token": token})


def test_unknown_to_teacher_to_recognised(owner, tmp_path, machine, gateway):
    old = teach(owner, tmp_path, machine, "scrape", "Brake")
    lesson, token = asked(owner, tmp_path, machine)
    teacher = TestClient(app, base_url="https://testserver")
    link = {"x-link-token": token}
    assert teacher.get("/api/answer", headers=link).json() == {"machine": "Test rig", "expert": "Test Voice"}
    assert teacher.get("/api/answer/audio", headers=link).content[:4] == b"RIFF"
    assert teacher.get(f"/lessons/{lesson}", headers=HTML, follow_redirects=False).status_code == 303  # the link opens nothing else

    vid = str(uuid.uuid4())
    assert reply(tmp_path, token, body=b"not audio").status_code == 422  # a bad file does not use up the link
    assert reply(tmp_path, token, vid).status_code == 200
    assert reply(tmp_path, token, vid).status_code == 200  # a retry of the same answer
    assert reply(tmp_path, token).status_code == 409       # a second answer
    assert teacher.get("/api/answer", headers=link).status_code == 410

    worker.run_once()
    assert fake_gateway.TRANSCRIPT in owner.get(f"/lessons/{lesson}").text
    assert "No match recorded" in ask(owner, tmp_path, machine, "whistle", 60)[1]  # not used before the owner confirms
    owner.post(f"/lessons/{lesson}/confirm", content="title=Loose+guard&kind=problem&expert=Test+Voice&transcript=Tighten+it", headers=SAME)
    assert status(lesson) == status(old) == "live" and len(library.lesson_clips(lesson)) == 4
    text = ask(owner, tmp_path, machine, "whistle", 61)[1]
    assert "Tighten it" in text and f"/voice/{vid}" in text
    assert "Test words" in ask(owner, tmp_path, machine, "scrape", 61)[1]


def test_link_expires_is_hashed_and_a_new_one_replaces_it(owner, tmp_path, machine):
    lesson, token = asked(owner, tmp_path, machine)
    new = owner.post(f"/api/lessons/{lesson}/link", content="expert=T", headers=SAME).json()["path"].split("#")[1]
    assert len(new) >= 43 and library.open_link(token) is None and library.open_link(new)
    assert new.encode() not in b"".join(p.read_bytes() for p in db.DATA.rglob("*") if p.is_file())
    db.run("UPDATE lessons SET link_expires = ?", int(time.time()) - 1)
    assert reply(tmp_path, new).status_code == 409 and library.open_link("") is None


def test_new_sound_that_breaks_an_old_one_is_held_with_the_reason(owner, tmp_path, machine):
    old = teach(owner, tmp_path, machine, "scrape", "Brake")
    bad = teach(owner, tmp_path, machine, "scrape", "Something+else")  # the same sound under another name
    assert (status(old), status(bad)) == ("live", "held")
    assert "stop recognising: Brake" in library.get_lesson(bad)["held_reason"]
    assert "On hold" in owner.get(f"/lessons/{bad}").text
    assert "Test words" in ask(owner, tmp_path, machine, "scrape")[1] and "Something else" not in ask(owner, tmp_path, machine, "scrape")[1]


def test_recordings_that_do_not_sound_alike_are_held(owner, tmp_path, machine):
    lesson = owner.post("/teach", content=f"machine={machine}&title=Mixed&kind=normal", headers=SAME).headers["location"].split("/")[-1]
    for name in list(SOUNDS)[:4]:
        send(owner, tmp_path, name, machine=machine, lesson=lesson)
    owner.post(f"/lessons/{lesson}/confirm", content="title=Mixed&kind=normal", headers=SAME)
    assert status(lesson) == "held" and "Only 0 of the 4" in library.get_lesson(lesson)["held_reason"]
    # the way out: swap the odd ones
    for clip in library.lesson_clips(lesson)[1:]:
        assert owner.post(f"/clips/{clip['id']}/delete", headers=SAME).status_code == 303
    assert "Recording 2 of 4" in owner.get(f"/lessons/{lesson}").text
    for take in range(1, 4):
        send(owner, tmp_path, "hum", take, machine=machine, lesson=lesson)
    owner.post(f"/lessons/{lesson}/confirm", content="title=Mixed&kind=normal", headers=SAME)
    assert status(lesson) == "live"
    assert owner.post(f"/clips/{library.lesson_clips(lesson)[0]['id']}/delete", headers=SAME).status_code == 409


# --- partners

def test_partner_outage_loses_nothing_and_a_retry_finishes(owner, tmp_path, machine, gateway):
    gateway.down = {"deepgram", "pinecone", "box"}
    lesson = teach(owner, tmp_path, machine, "scrape", "Brake")
    worker.run_once()
    assert "Test words" in ask(owner, tmp_path, machine, "scrape")[1]  # still answers, searched on the Sprite
    assert "answered with an error (503)" in owner.get("/setup").text
    gateway.down = set()
    worker.run_once()  # creates the Pinecone index
    worker.run_once()
    assert all(c["pinecone_ok"] and c["box_id"] for c in library.lesson_clips(lesson))
    text = ask(owner, tmp_path, machine, "scrape", 70)[1]
    assert "Searched by Pinecone" in text and "Test words" in text
    n = len(gateway.files)
    db.run("UPDATE clips SET box_id = ''")
    worker.run_once()  # as if the answer to an upload was lost: Box says 409 and we use that file
    assert len(gateway.files) == n + 1  # only the newest question was new
    assert not any(k.startswith("pinecone POST /indexes/oldhands/vectors/upsert") for k in gateway.calls[-n:])


def test_failed_transcript_keeps_the_voice_and_can_be_retried(owner, tmp_path, machine, gateway):
    lesson, token = asked(owner, tmp_path, machine)
    gateway.down = {"deepgram"}
    reply(tmp_path, token)
    worker.run_once()
    text = owner.get(f"/lessons/{lesson}").text
    assert "The recording is safe" in text and "Try writing it down again" in text
    gateway.down = set()
    owner.post(f"/lessons/{lesson}/transcribe", headers=SAME)
    worker.run_once()
    assert fake_gateway.TRANSCRIPT in owner.get(f"/lessons/{lesson}").text


def test_daily_limit_stops_paid_calls(gateway, monkeypatch):
    monkeypatch.setitem(partners.DAILY_LIMIT, "deepgram", 2)
    partners.transcribe(b"x")
    partners.transcribe(b"x")
    with pytest.raises(partners.PartnerError, match="limit is used up"):
        partners.transcribe(b"x")
    assert len(gateway.calls) == 2


def test_only_a_connected_connector_is_used(tmp_path, monkeypatch):
    monkeypatch.setattr(partners.subprocess, "run", lambda *a, **k: type("R", (), {"stdout": b'{"match":"restricted","connector":{"provider":"box"}}'}))
    with pytest.raises(partners.NotConnected):
        partners.base_url("box")


# --- deletion, backup

def test_delete_everywhere_and_say_what_is_left(owner, tmp_path, machine, gateway):
    lesson = teach(owner, tmp_path, machine, "scrape", "Brake")
    worker.run_once()
    worker.run_once()
    assert len(gateway.vectors[f"machine-{machine}"]) == 4
    owner.post(f"/lessons/{lesson}/delete", headers=SAME)
    worker.run_once()
    assert gateway.vectors[f"machine-{machine}"] == {}
    assert [p for d in ("raw", "wav", "voice") for p in (db.DATA / d).iterdir()] == []
    assert not db.rows("SELECT 1 FROM clips") and not db.rows("SELECT 1 FROM lessons")
    page = owner.get("/library").text
    assert page.count("I deleted it") == 6  # 4 recordings, the voice and the database copy
    item = db.one("SELECT id FROM leftovers WHERE service = 'box'")["id"]
    owner.post(f"/leftovers/{item}/done", headers=SAME)
    assert owner.get("/library").text.count("I deleted it") == 5


def test_restore_from_box_into_a_new_folder(owner, tmp_path, machine, gateway, monkeypatch):
    lesson = teach(owner, tmp_path, machine, "scrape", "Brake")
    worker.run_once()
    worker.run_once()
    before = library.get_lesson(lesson)
    copies = sum(n.endswith(".db") for n, _ in gateway.files.values())
    worker.run_once()
    assert copies == sum(n.endswith(".db") for n, _ in gateway.files.values()) == 1  # nothing changed, no new copy
    target = tmp_path / "restored"
    result = backup.restore(target)
    assert result["missing"] == [] and result["recordings"] == 5
    monkeypatch.setattr(db, "DATA", target)
    after = library.get_lesson(lesson)
    assert after["status"] == "live"
    assert after["transcript"] == before["transcript"] and db.voice_path(after["voice_id"]).is_file()
    assert not db.rows("SELECT 1 FROM sessions")
    v = library.vector_of(library.lesson_clips(lesson)[0]["id"])
    assert library.match(machine, v)["lesson_id"] == lesson
    with pytest.raises(SystemExit):
        backup.restore(target)  # never overwrites


# --- the public demo

@pytest.fixture
def demo(owner, tmp_path, machine):
    lesson = teach(owner, tmp_path, machine, "scrape", "Brake")
    teach(owner, tmp_path, machine, "hum", "Normal", "normal")
    for slot, name, take in (("fault", "scrape", 80), ("normal", "hum", 80), ("unknown", "whistle", 80), ("again", "whistle", 81)):
        assert send(owner, tmp_path, name, take, machine=machine, demo=slot).json()["next"] == "/demo-setup"
    assert owner.get("/demo-setup").text.count("Remove from the demo") == 4
    return lesson


def test_demo_needs_no_login_and_uses_the_real_matcher(demo):
    judge = TestClient(app, base_url="https://testserver")
    home = judge.get("/").text
    assert home.count('class="big sample"') == 4 and "Teach it yourself" in home
    assert "Test words" in judge.get("/demo/fault").text
    assert judge.get(f"/voice/{library.get_lesson(demo)['voice_id']}").status_code == 200
    assert "Closest to a normal recording" in judge.get("/demo/normal").text
    assert "No match recorded" in judge.get("/demo/unknown").text
    assert judge.get("/demo/fault/audio").content[:4] == b"RIFF"


def test_sandbox_learns_for_one_visitor_and_never_touches_the_library(demo):
    before = [tuple(r) for t in ("lessons", "clips") for r in db.rows(f"SELECT * FROM {t}")]
    a, b = (TestClient(app, base_url="https://testserver") for _ in range(2))
    assert "No match recorded" in a.get("/demo/again").text
    assert a.post("/demo/teach", content="answer=<b>loose</b>+guard", headers=SAME).status_code == 200
    text = a.get("/demo/again").text
    assert "It learned your answer" in text and "&lt;b&gt;loose&lt;/b&gt; guard" in text and "Sandbox" in text
    assert "No match recorded" in b.get("/demo/again").text and "No match recorded" in a.get("/demo/unknown").text
    assert before == [tuple(r) for t in ("lessons", "clips") for r in db.rows(f"SELECT * FROM {t}")]
    db.run("UPDATE sandbox SET expires_at = 1")
    assert "No match recorded" in a.get("/demo/again").text and not db.rows("SELECT 1 FROM sandbox")


def test_private_voice_stays_private(owner, tmp_path, machine):
    lesson = teach(owner, tmp_path, machine, "scrape", "Brake", public="")
    send(owner, tmp_path, "scrape", 80, machine=machine, demo="fault")
    judge = TestClient(app, base_url="https://testserver")
    vid = library.get_lesson(lesson)["voice_id"]
    text = judge.get("/demo/fault").text
    assert "has not agreed" in text and vid not in text and "Test words" not in text
    assert judge.get(f"/voice/{vid}").status_code == 404


def test_permission_does_not_carry_over_to_a_new_recording(owner, tmp_path, machine):
    lesson, token = asked(owner, tmp_path, machine)
    reply(tmp_path, token, public=True)
    assert library.get_lesson(lesson)["voice_public"] == 1
    owner.put(f"/api/lessons/{lesson}/voice/{uuid.uuid4()}", content=voice(tmp_path), headers={**SAME, "content-type": "audio/webm"})
    assert library.get_lesson(lesson)["voice_public"] == 0


def test_owner_cannot_overrule_a_teacher_who_said_no(owner, tmp_path, machine):
    lesson, token = asked(owner, tmp_path, machine)
    reply(tmp_path, token, public=False)
    owner.post(f"/lessons/{lesson}/confirm", content="title=G&kind=problem&expert=T&transcript=W&public=yes", headers=SAME)
    assert status(lesson) == "live" and library.get_lesson(lesson)["voice_public"] == 0


# --- safety

def test_every_private_route_needs_the_owner():
    c = TestClient(app, base_url="https://testserver", follow_redirects=False)
    public = {"/", "/health", "/login", "/logout", "/eval", "/answer", "/api/answer", "/api/answer/audio", "/api/answer/{voice_id}",
              "/demo/{slot}", "/demo/{slot}/audio", "/demo/teach", "/voice/{voice_id}", "/static"}
    seen = 0
    for route in app.routes:
        if route.path in public:
            continue
        path = route.path
        for name in ("clip_id", "lesson_id", "voice_id"):
            path = path.replace("{%s}" % name, str(uuid.uuid4()))
        path = path.replace("{slot}", "fault").replace("{item}", "1")
        for method in route.methods - {"HEAD"}:
            q = "?machine=1&role=library&state=normal&slot=1"
            r = c.request(method, path + q, headers=SAME)
            assert r.status_code in (303, 401), (method, path, r.status_code)
            assert r.status_code == 401 or r.headers["location"] == "/login"
            seen += 1
    assert seen >= 25


def test_forms_from_other_sites_are_refused(owner):
    for path in ("/machines", "/sync", "/demo/teach", "/logout"):
        assert owner.post(path, content="name=x", headers={"sec-fetch-site": "cross-site"}).status_code == 403


def test_public_routes_are_rate_limited(client, monkeypatch):
    monkeypatch.setitem(web.LIMITS, "sandbox", (2, 60))
    codes = [client.post("/demo/teach", content="answer=x", headers=SAME).status_code for _ in range(3)]
    assert codes == [200, 200, 429]


def test_logs_hold_no_private_data(owner, tmp_path, machine):
    import io
    import logging
    out = io.StringIO()
    h = logging.StreamHandler(out)
    web.log.addHandler(h)
    try:
        _, token = asked(owner, tmp_path, machine)
        reply(tmp_path, token)
    finally:
        web.log.removeHandler(h)
    text = out.getvalue()
    ids = [r["id"] for r in db.rows("SELECT id FROM clips UNION SELECT id FROM lessons")]
    assert '"route": "/api/answer/{voice_id}"' in text
    assert not any(x in text for x in (token, "Test Voice", "Test rig", CODE, "testclient", *ids))
    assert all(json.loads(line) for line in text.splitlines())


def test_errors_are_pages_for_people_and_json_for_scripts(owner):
    r = owner.get(f"/lessons/{uuid.uuid4()}", headers=HTML)
    assert r.status_code == 404 and "That lesson was deleted" in r.text and "<h1>" in r.text
    assert "There is nothing here." in owner.get("/nope", headers=HTML).text
    assert owner.get(f"/clips/{uuid.uuid4()}/audio").json()["error"]
    assert owner.post("/logout", headers=SAME).status_code == 303 and owner.get("/ask").status_code == 303


def test_old_database_is_upgraded_without_losing_clips(tmp_path, monkeypatch):
    import sqlite3
    monkeypatch.setattr(db, "DATA", tmp_path / "old")
    db.DATA.mkdir()
    con = sqlite3.connect(db.DATA / "oldhands.db")
    con.executescript(db.GATE_CLIPS.replace(", 'eval', 'eval_unknown'", "").replace(",\n  box_id TEXT NOT NULL DEFAULT ''", ""))
    con.execute("INSERT INTO gate_clips (id, role, state, slot, raw_file, settings, status) VALUES ('a','library','normal',1,'a.webm','{}','ready')")
    con.commit()
    con.close()
    assert [c["id"] for c in db.current_clips()] == ["a"]
    db.add_clip("b", "eval_unknown", "unknown", 1, "bell", "b.webm", {})
    assert db.get_clip("b")["box_id"] == ""


# --- evaluation

def fill(tmp_path, slots, take):
    names = {"normal": "hum", "problem_a": "scrape", "problem_b": "tick", "unknown": "whistle"}
    for role, state, i in slots:
        cid = str(uuid.uuid4())
        db.save_raw(f"{cid}.wav", recording(tmp_path, "wav", sound(names[state], take + i)))
        db.add_clip(cid, role, state, i, "", f"{cid}.wav", {})
        web._convert(db.get_clip(cid))


def page_with_big_button(owner):
    """The part of the set-up page that holds the current step."""
    text = owner.get("/setup").text
    assert text.count('aria-current="step"') == 1
    return text.split('aria-current="step"')[1].split("</li>")[0]


def test_limit_is_frozen_once_and_later_clips_are_scored(owner, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(evaluate.embed, "embed", lambda x: evaluate.baseline(x))
    monkeypatch.setattr(evaluate, "RESULTS", tmp_path / "results")
    with pytest.raises(SystemExit, match="Freeze the limit first"):
        evaluate.run()
    body = recording(tmp_path, "wav")
    early = lambda: owner.put(f"/api/gate/clips/{uuid.uuid4()}", params={"role": "eval", "state": "normal", "slot": 1},  # noqa: E731
                              content=body, headers={**SAME, "content-type": "audio/wav"})
    assert early().status_code == 409
    for i, role in enumerate(("library", "test", "unknown")):
        fill(tmp_path, [s for s in gate.SLOTS if s[0] == role], 100 * i)
    assert "Not measured yet" in owner.get("/eval").text
    limits = evaluate.freeze()
    assert library.limit() == (limits["clap"], True)
    with pytest.raises(SystemExit, match="Already frozen"):
        evaluate.freeze()
    fill(tmp_path, gate.EVAL_SLOTS, 1000)
    db.run("UPDATE gate_clips SET created_at = '2020-01-01T00:00:00Z' WHERE role = 'eval' AND slot = 1")
    with pytest.raises(SystemExit, match="recorded before the limit was frozen"):
        evaluate.run()
    db.run("UPDATE gate_clips SET created_at = '2099-01-01T00:00:00Z' WHERE role LIKE 'eval%'")
    summary = evaluate.run()
    clap = summary["methods"]["clap"]
    assert clap["known"] == [12, 12] and clap["fault_as_normal"] == [0, 8] and clap["unknown_rejected"] == [6, 6]
    again = evaluate.summarise(json.loads((tmp_path / "results/vectors.json").read_text()))
    assert again == summary  # the table can be rebuilt from the saved vectors
    evaluate.show(summary)
    assert "12/12" in capsys.readouterr().out
    page = owner.get("/eval").text
    assert "12 of 12" in page and "Median time" in page

    assert '<h2>2. Put the recordings' in page_with_big_button(owner)
    mid = library.import_gate()
    assert "<h2>3. Get the teacher" in page_with_big_button(owner)
    clip = db.one("SELECT id FROM clips")["id"]
    assert owner.post(f"/clips/{clip}/delete", headers=SAME).status_code == 409 and db.get_clip(clip)
    assert library.import_gate() == mid and db.one("SELECT count(*) FROM lessons")[0] == 3


def test_limit_choice_rule():
    row = lambda t, k, f, u: gate.Row(t, k, f, u)  # noqa: E731
    assert evaluate.choose([row(.5, 6, 0, 3), row(.6, 6, 0, 4), row(.7, 6, 0, 5), row(.8, 5, 0, 5), row(.9, 4, 0, 5)]) == .7
    assert evaluate.choose([row(.5, 6, 1, 5), row(.6, 3, 0, 4), row(.7, 2, 0, 5)]) == .7  # none passes: never prefer missed faults
    assert np.isclose(np.linalg.norm(evaluate.baseline(sound("hum")[:480_000])), 1)
