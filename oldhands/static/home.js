import { capture } from "./recorder.js";
import { play, pause, wire } from "./player.js";

const $ = (id) => document.getElementById(id);
const wait = (ms) => new Promise((r) => setTimeout(r, ms));
const LISTEN_MS = 5000; // enough to recognise the sound without making a visitor wait for all ten seconds
let turn = 0, mine = null;
// On a phone the answer opens below the buttons, so bring it to the top. On a wide screen it is already in view.
const bring = (el) => el.scrollIntoView({ block: matchMedia("(min-width: 60rem)").matches ? "nearest" : "start" });

async function run(button) {
  const me = ++turn, slot = button.dataset.slot;
  $("stage-error").hidden = true;
  $("result").replaceChildren();
  for (const id of ["sandbox", "again"]) if ($(id)) $(id).hidden = true;
  $("stage-title").hidden = false;
  $("stage-title").textContent = "Listening";
  $("stage-status").textContent = `Playing: ${button.textContent}`;
  $("stage-status").classList.remove("unseen");
  bring($("stage-title"));
  const meter = $("listening");
  meter.hidden = false;
  const sound = play(`/demo/${slot}/audio`).catch(() => {});
  const answer = fetch(`/demo/${slot}`).then(async (r) => (r.ok ? r.text() : Promise.reject(new Error((await r.json()).error))));
  answer.catch(() => {});
  await sound;
  const begin = performance.now();
  for (let t = 0; t < 1 && me === turn; t = (performance.now() - begin) / LISTEN_MS) { meter.value = t; await wait(60); }
  if (me !== turn) return;
  let html;
  try { html = await answer; } catch (e) {
    $("stage-error").textContent = navigator.onLine ? e.message || "Could not get the answer. Press the sound again." : "You are offline. Press the sound again when you are back.";
    $("stage-error").hidden = false;
    $("stage-status").textContent = "";
    $("stage-title").textContent = "No answer yet";
    return;
  } finally { if (me === turn) { meter.hidden = true; pause(); } }
  if (me !== turn) return;
  $("stage-title").hidden = true;
  $("result").innerHTML = html; // our own server's page fragment; every value in it is escaped there
  $("stage-status").classList.add("unseen"); // the heading below shows it; this announces it to screen readers
  $("stage-status").textContent = $("result").querySelector("h2").textContent;
  bring($("result"));
  const voice = wire($("result"), mine);
  if (voice) voice.click(); // if the phone blocks this, the button is right there
  const found = $("result").firstElementChild.dataset.found;
  if (slot === "unknown" && $("sandbox") && found === "none") $("sandbox").hidden = false;
}
for (const b of document.querySelectorAll(".sample")) b.addEventListener("click", () => run(b));

$("sandbox")?.addEventListener("submit", async (e) => {
  e.preventDefault();
  $("stage-error").hidden = true;
  try {
    const res = await fetch("/demo/teach", { method: "POST", body: new URLSearchParams(new FormData($("sandbox"))) });
    if (!res.ok) throw new Error((await res.json()).error);
  } catch (x) {
    $("stage-error").textContent = navigator.onLine ? x.message : "You are offline. Try again when you are back.";
    $("stage-error").hidden = false;
    return;
  }
  $("result").replaceChildren();
  $("stage-status").textContent = "";
  $("sandbox").hidden = true;
  $("again").hidden = false;
  $("again").querySelector("button").focus();
});

let stop = null;
$("sandbox-voice")?.addEventListener("click", async () => {
  const b = $("sandbox-voice"), say = (t) => { $("sandbox-voice-status").textContent = t; };
  if (stop) { stop(); return; }
  pause();
  const ended = new Promise((ok) => { stop = ok; });
  try {
    const { blob } = await capture({ seconds: 15, raw: false, stop: ended, onStart: (t) => { b.textContent = t; }, onTick: (t) => { b.textContent = `Stop (${Math.ceil(15 - t)} s left)`; } });
    if (mine) URL.revokeObjectURL(mine);
    mine = URL.createObjectURL(blob); // stays in this tab; never uploaded
    say("Your voice is ready.");
  } catch (e) { say(e.message); }
  stop = null;
  b.textContent = mine ? "Record it again" : "Add your voice (optional)";
});
