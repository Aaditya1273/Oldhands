import { Recorder } from "./recorder.js";

const $ = (id) => document.getElementById(id);
const token = location.hash.slice(1), headers = { "X-Link-Token": token };

function closed(title, text, again) {
  $("answer").hidden = true;
  $("closed").hidden = false;
  $("closed-title").textContent = title;
  $("closed-text").textContent = text;
  $("reopen").hidden = !again;
}

async function open() {
  closed("Opening the sound", "One moment.", false);
  let info, sound;
  try {
    const res = await fetch("/api/answer", { headers });
    if (res.status === 410) { closed("This link is closed", (await res.json()).error, false); return; }
    if (!res.ok) throw new Error();
    info = await res.json();
    sound = await (await fetch("/api/answer/audio", { headers })).blob();
  } catch { closed("Could not open the sound", "Check the connection and try again.", true); return; }
  $("hello").textContent = `${info.expert},`;
  $("machine").textContent = info.machine;
  $("sound").src = URL.createObjectURL(sound);
  $("closed").hidden = true;
  $("answer").hidden = false;
}
$("reopen").addEventListener("click", open);

let kind = "";
const buttons = [...document.querySelectorAll("[data-kind]")];
const rec = new Recorder(document.querySelector(".recorder"), {
  headers, key: "answer", // one key, so an answer that missed an expired link is offered again on the next one
  extra: () => ({ kind, public: $("public").checked }),
  onReady: (p) => { $("choices").hidden = false; $("mine").src = URL.createObjectURL(p.blob); $("sound").pause(); },
  onSent: () => { $("answer").hidden = true; $("done").hidden = false; },
});
rec.onDrop = () => { $("choices").hidden = true; };
for (const b of buttons) b.addEventListener("click", async () => {
  kind = b.dataset.kind;
  buttons.forEach((x) => { x.disabled = true; });
  await rec.send();
  buttons.forEach((x) => { x.disabled = false; });
});
open();
