"""Real-browser tests at phone and desktop size, with Chromium's fake microphone and a stand-in partner gateway."""
import os
import re
import socket
import subprocess
import sys
import time
import urllib.request
import uuid
from pathlib import Path

import httpx
import pytest
from axe_playwright_python.sync_playwright import Axe
from playwright.sync_api import expect

import fake_gateway
from conftest import SAME, recording, sound
from oldhands import embed

# Set both to test the live site. The recorder test adds one fake clip, so it only runs while the site has none.
LIVE = os.environ.get("OLDHANDS_LIVE_URL")
CODE = os.environ["OLDHANDS_LIVE_PASSCODE"] if LIVE else "correct horse battery"
SHOTS = os.environ.get("SHOTS")
local = pytest.mark.skipif(bool(LIVE) or not embed.MODEL.exists(), reason="needs a throwaway server and the model")


@pytest.fixture
def server(tmp_path):
    if LIVE:
        yield LIVE
        return
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    _, gateway, base = fake_gateway.start()
    tools = tmp_path / "bin"
    tools.mkdir()
    fake_gateway.install(tools, base)
    env = {**os.environ, "OLDHANDS_DATA": str(tmp_path / "data"), "OLDHANDS_INSECURE": "1", "PATH": f"{tools}:{os.environ['PATH']}"}
    subprocess.run([sys.executable, "-m", "oldhands.auth"], input=CODE, text=True, env=env, check=True)
    log = open(tmp_path / "server.log", "w")
    proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "oldhands.app:app", "--port", str(port),
                             "--log-level", "warning", "--no-access-log"], env=env, stdout=log, stderr=log)
    url = f"http://127.0.0.1:{port}"
    for _ in range(100):
        try:
            urllib.request.urlopen(url + "/health")
            break
        except OSError:
            time.sleep(0.1)
    yield url
    proc.terminate()
    proc.wait(10)
    gateway.shutdown()
    assert "Traceback" not in (tmp_path / "server.log").read_text()


@pytest.fixture(scope="session")
def browser_type_launch_args(browser_type_launch_args):
    return {**browser_type_launch_args,
            "args": ["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream"]}


def watch(page):
    page.errors = []
    page.on("pageerror", lambda e: page.errors.append(str(e)))
    page.on("console", lambda m: page.errors.append(m.text) if "Content Security Policy" in m.text else None)
    return page


@pytest.fixture
def page(page, server):
    watch(page).set_viewport_size({"width": 390, "height": 844})
    page.goto(server + "/login")
    page.get_by_label("Passcode").fill(CODE)
    page.get_by_role("button", name="Sign in").click()
    page.wait_for_url(re.compile("/(ask|setup)$"))
    page.goto(server + "/ask")
    yield page
    assert page.errors == []


def check(page, name):
    """No sideways scrolling and no WCAG A/AA problems that axe can find, at phone and desktop size."""
    for width, height in ((390, 844), (1440, 900)):
        page.set_viewport_size({"width": width, "height": height})
        assert page.evaluate("document.documentElement.scrollWidth") <= width, f"{name} scrolls sideways at {width}"
        if SHOTS:
            page.evaluate("Promise.all([...document.images].map(i => { i.loading = 'eager'; return i.decode() }))")
            page.screenshot(path=Path(SHOTS) / f"{name}-{width}.png", full_page=True)
    page.set_viewport_size({"width": 390, "height": 844})
    page.wait_for_timeout(100)  # let the resize start any fades, then measure the colours people end up seeing
    page.evaluate("Promise.all(document.getAnimations().filter(a => a instanceof CSSTransition).map(a => a.finished.catch(() => {})))")
    found = Axe().run(page, options={"runOnly": ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]})
    assert found.violations_count == 0, f"{name}: {found.generate_report()}"


@pytest.fixture
def api(server, tmp_path):
    """The owner's API, to set up a library quickly."""
    with httpx.Client(base_url=server, headers=SAME, timeout=30) as c:
        # The local test server is plain HTTP; the cookie is not marked Secure there.
        assert c.post("/login", content=f"passcode={CODE.replace(' ', '+')}").status_code == 303
        c.post("/machines", content="name=Test+rig")

        def clip(name, take, **params):
            r = c.put(f"/api/clips/{uuid.uuid4()}", params={"machine": 1, **params}, headers={"content-type": "audio/wav"},
                      content=recording(tmp_path, "wav", sound(name, take)))
            assert r.status_code == 200, r.text
            return r.json()["next"]

        def lesson(name, title, kind, words=""):
            url = c.post("/teach", content=f"machine=1&title={title}&kind={kind}").headers["location"]
            for take in range(4):
                clip(name, take, lesson=url.split("/")[-1])
            if words:
                c.put(f"/api{url}/voice/{uuid.uuid4()}", headers={"content-type": "audio/webm"},
                      content=recording(tmp_path, "webm", sound("rattle", 9)[: 3 * 48_000])).raise_for_status()
            assert c.post(f"{url}/confirm", content=f"title={title}&kind={kind}&public=yes" +
                          (f"&expert=Test+Voice&transcript={words}" if words else "")).status_code == 303
            assert "Oldhands now listens for it" in c.get(url).text, c.get(url).text
            return url

        c.clip, c.lesson = clip, lesson
        yield c


def test_record_survives_a_lost_connection_and_a_closed_tab(page, server):
    page.goto(server + "/gate")
    expect(page.locator("#progress")).to_contain_text("0 of 23 recorded.")
    page.route("**/api/gate/clips/**", lambda r: r.abort())
    page.get_by_role("button", name="Record 10 seconds").click()
    retry = page.get_by_role("button", name="Send again")
    retry.wait_for(timeout=25_000)
    assert "Your recording is still here" in page.inner_text(".recorder .error")
    page.goto(server + "/ask")
    page.goto(server + "/gate")  # a new page: the recording comes back from browser storage
    expect(page.locator(".recorder .error")).to_have_text("A recording from before was not sent yet.")

    page.unroute("**/api/gate/clips/**")
    retry.click()
    expect(page.locator("#progress")).to_contain_text("1 of 23 recorded.", timeout=30_000)
    assert "echo cancellation off, noise suppression off, auto gain off" in page.inner_text("#mic")
    page.locator("#player").evaluate("a => a.readyState || new Promise(ok => a.onloadedmetadata = ok)")
    assert page.locator("#player").evaluate("a => a.duration") == pytest.approx(10, abs=0.01)
    check(page, "gate")


def test_the_menu_leads_to_the_next_step(page, server):
    page.get_by_role("navigation").get_by_role("link", name="Set-up").click()
    page.locator("main a.big").click()
    expect(page.get_by_role("heading", level=1)).to_have_text(re.compile("Sound check|What Oldhands|Public demo|accurate"))


def test_unknown_sound_needs_a_name(page, server):
    page.goto(server + "/gate")
    page.get_by_role("link", name="Unknown sound 1").click()
    page.get_by_role("button", name="Record 10 seconds").click()
    assert "First type what this sound is" in page.inner_text(".recorder .error")


@local
def test_the_whole_loop_from_unknown_sound_to_the_teachers_voice(page, server, api, browser):
    page.reload()
    page.get_by_role("button", name="Record 10 seconds").click()
    page.get_by_role("button", name="Ask my teacher").wait_for(timeout=30_000)
    expect(page.get_by_role("heading", name="No match recorded")).to_be_visible()
    check(page, "no-match")
    recorded = api.get(page.locator("audio").first.get_attribute("src")).content
    page.get_by_role("button", name="Ask my teacher").click()
    page.wait_for_url("**/lessons/**")
    expect(page.get_by_text("Recording 2 of 4")).to_be_visible()
    check(page, "collecting")
    lesson = page.url.split("/")[-1]
    for _ in range(3):  # the same fake-microphone sound again, sent directly to save half a minute
        api.put(f"/api/clips/{uuid.uuid4()}", params={"machine": 1, "lesson": lesson}, content=recorded,
                headers={"content-type": "audio/wav"}).raise_for_status()
    page.reload()
    page.get_by_label("Who are you asking?").fill("Test Voice")
    page.get_by_role("button", name="Make a link to send").click()
    expect(page.get_by_label("Send this link")).to_be_visible()
    link = page.get_by_label("Send this link").input_value()
    check(page, "link")

    phone = browser.new_context(viewport={"width": 390, "height": 844})  # the teacher's phone: no login
    t = watch(phone.new_page())
    sent = []
    t.on("request", lambda r: sent.append(r.url))
    t.goto(link)
    expect(t.get_by_role("heading", name="Test Voice, do you know this sound?")).to_be_visible()
    t.get_by_role("button", name="Record your answer").click()
    t.get_by_text("Tap to stop").wait_for(timeout=10_000)
    time.sleep(2)
    t.locator(".recorder .big").click()
    t.get_by_label("You may also play my answer").check()
    check(t, "answer")
    t.get_by_role("button", name="Problem").click()
    expect(t.get_by_role("heading", name="Thank you. Your answer is saved.")).to_be_visible(timeout=20_000)
    assert not any(link.split("#")[1] in u for u in sent)  # the secret never appears in a request line
    t.goto("about:blank")
    t.goto(link)
    expect(t.get_by_role("heading", name="This link is closed")).to_be_visible()
    assert t.errors == []
    phone.close()

    page.goto(f"{server}/lessons/{lesson}")
    expect(page.get_by_label("What they said")).to_have_value(fake_gateway.TRANSCRIPT, timeout=20_000)
    check(page, "confirm")
    page.get_by_label("Name of the sound").fill("Test beep")
    page.get_by_role("button", name="Save and test").click()
    expect(page.get_by_text("Oldhands now listens for it")).to_be_visible(timeout=20_000)

    page.goto(server + "/ask")
    page.get_by_role("button", name="Record 10 seconds").click()
    page.evaluate("""() => new Promise(ok => { const b = document.querySelector('.recorder .big');
        const t = setInterval(() => { if (b.style.getPropertyValue('--level') > 0) { clearInterval(t); ok(); } }, 30); })""")  # the ring hears the sound
    expect(page.get_by_role("heading", name="Test Voice has heard this before")).to_be_visible(timeout=30_000)
    page.get_by_role("button", name="Play Test Voice's answer").click()
    expect(page.locator(".voice.playing")).to_be_visible()
    check(page, "match")


@local
def test_a_judge_can_try_everything_without_login_or_microphone(server, api, browser):
    api.lesson("scrape", "Brake+rub", "problem", "Test+words+for+a+screenshot")
    api.lesson("hum", "Normal", "normal")
    context = browser.new_context(viewport={"width": 390, "height": 844}, permissions=[])
    p = watch(context.new_page())
    p.goto(server)
    expect(p.get_by_text("not published yet")).to_be_visible()
    check(p, "home-empty")
    for path in p.evaluate("""async () => { const m = await (await fetch(document.querySelector('[rel=manifest]').href)).json();
            return [...m.icons.map(i => '/static/' + i.src), ...[...document.images].map(i => i.getAttribute('src')), ...[...document.querySelectorAll('source')].map(i => i.getAttribute('srcset'))] }""") + ["/static/art/share.jpg"]:
        assert p.request.get(server + path).ok, path
    for slot, name, take in (("fault", "scrape", 50), ("normal", "hum", 50), ("unknown", "whistle", 50), ("again", "whistle", 51)):
        api.clip(name, take, demo=slot)
    start = time.monotonic()
    p.goto(server)
    check(p, "home")
    p.get_by_role("button", name="A known problem").click()
    expect(p.get_by_role("heading", name="Test Voice has heard this before")).to_be_visible(timeout=15_000)
    expect(p.locator(".voice.playing")).to_be_visible()  # the voice starts by itself
    check(p, "home-fault")
    p.get_by_role("button", name="A normal sound").click()
    expect(p.get_by_text("This does not mean the machine is safe.")).to_be_visible(timeout=15_000)
    p.get_by_role("button", name="A sound it does not know").click()
    expect(p.get_by_role("heading", name="No match recorded")).to_be_visible(timeout=15_000)
    p.get_by_label("Your answer").fill("loose mudguard")
    check(p, "home-teach")
    p.get_by_role("button", name="Teach Oldhands").click()
    p.get_by_role("button", name="Play it again").click()
    expect(p.get_by_role("heading", name="It learned your answer")).to_be_visible(timeout=15_000)
    expect(p.locator("#result blockquote")).to_have_text("loose mudguard")
    assert time.monotonic() - start < 60
    check(p, "home-learned")
    p.goto(server + "/eval")
    check(p, "eval-empty")
    assert p.errors == []
    context.close()


@local
def test_owner_pages(page, server, api):
    lesson = api.lesson("scrape", "Brake+rub", "problem", "Test+words")
    for name, path in (("ask", "/ask"), ("teach", "/teach"), ("library", "/library"), ("setup", "/setup"), ("demo-setup", "/demo-setup"),
                       ("lesson", lesson), ("error", "/lessons/" + str(uuid.uuid4()))):
        page.goto(server + path)
        check(page, name)
    page.goto(server + "/ask")
    page.context.set_offline(True)
    expect(page.locator("#offline")).to_be_visible()
    page.context.set_offline(False)
    expect(page.locator("#offline")).to_be_hidden()


def test_the_story_and_the_game(server, browser):
    context = browser.new_context(viewport={"width": 390, "height": 844}, permissions=[])
    p = watch(context.new_page())
    p.goto(server)
    expect(p.get_by_role("heading", level=1)).to_be_in_viewport()
    for part, says in ((0.1, "Hold it near the noise"), (0.9, "Next time, you hear them")):  # the phone stays while the steps change
        p.evaluate("f => { const e = document.querySelector('.how'); scrollTo(0, e.offsetTop - 64 + f * (e.offsetHeight - innerHeight + 64)) }", part)
        expect(p.locator(".device")).to_be_in_viewport()
        expect(p.locator(".how li", has_text=says)).to_have_css("opacity", "1")
    p.get_by_role("button", name="It was A").click()
    expect(p.locator("#verdict")).to_have_text("Play the mystery noise first.")
    for turn in ("Round 2 of 3", "Round 3 of 3", "of 3. Now imagine"):
        expect(p.locator("#picks .yes, #picks .no")).to_have_count(0)
        p.locator("#mystery").click()
        p.get_by_role("button", name="Play B").click()
        p.get_by_role("button", name="It was B").click()
        expect(p.locator("#verdict")).to_contain_text(turn)
        expect(p.locator("#picks .yes")).to_have_count(1)
    p.locator("#mystery").click()
    expect(p.locator("#verdict")).to_contain_text("Round 1 of 3")
    p.emulate_media(reduced_motion="reduce")  # the same page, with nothing hidden and nothing pinned
    assert p.evaluate("[...document.querySelectorAll('.lines p, .how li')].every(e => getComputedStyle(e).opacity === '1')")
    assert p.evaluate("getComputedStyle(document.querySelector('.how .pin')).position") == "relative"
    check(p, "home-still")
    assert p.errors == []
    context.close()
