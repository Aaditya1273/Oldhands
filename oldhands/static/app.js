import { Recorder } from "./recorder.js";
import { wire } from "./player.js";

const $ = (id) => document.getElementById(id);
// The Android app has no Web Share, so it lends the page Android's own share sheet.
const share = navigator.share ? (d) => navigator.share(d) : window.OldhandsApp && (async (d) => window.OldhandsApp.share(`${d.text} ${d.url}`));
if (window.OldhandsApp) document.documentElement.classList.add("in-app");

const online = () => { $("offline").hidden = navigator.onLine; };
addEventListener("online", online);
addEventListener("offline", online);
online();

for (const el of document.querySelectorAll(".recorder:not([data-manual])")) new Recorder(el);
wire(document);

// Reload when the teacher answers or the transcript is ready, but never over unsaved typing.
const watched = document.querySelector("[data-watch]");
if (watched) {
  let typed = false, tries = 0;
  document.addEventListener("input", () => { typed = true; });
  const timer = setInterval(async () => {
    if (document.hidden) return;
    if (typed || ++tries > 60) { clearInterval(timer); return; } // stop, so an idle Sprite can sleep
    try {
      const { state } = await (await fetch(watched.dataset.watch)).json();
      if (state && state.trim() !== watched.dataset.state.trim() && !typed) location.reload();
    } catch { /* offline; try again next time */ }
  }, 3000);
}

const form = $("link-form");
form?.addEventListener("submit", async (e) => {
  e.preventDefault();
  const error = form.querySelector(".error");
  error.hidden = true;
  let body;
  try {
    const res = await fetch(form.dataset.url, { method: "POST", body: new URLSearchParams(new FormData(form)) });
    body = await res.json();
    if (!res.ok) throw new Error(body.error);
  } catch (x) {
    error.textContent = body?.error || "Could not make the link. Check the connection and try again.";
    error.hidden = false;
    return;
  }
  form.hidden = true;
  $("link-out").hidden = false;
  $("link").value = new URL(body.path, location.href);
  $("share").hidden = !share;
  $("link").focus();
  $("link").select();
});
$("share")?.addEventListener("click", () => share({ text: "Do you know this sound? Tap to listen and answer.", url: $("link").value }).catch(() => {}));
$("copy")?.addEventListener("click", async () => {
  try { await navigator.clipboard.writeText($("link").value); $("link-status").textContent = "Copied"; } catch { $("link").select(); $("link-status").textContent = "Press and hold the link to copy it."; }
});

if ($("stage-title")) import("./home.js");
