// One audio element for the whole page. Phones only allow sound after a tap; reusing the
// element that the first tap started lets the teacher's voice follow the sample by itself.
const audio = new Audio();
let button = null;

function draw() {
  if (!button) return;
  const on = !audio.paused && !audio.ended;
  button.classList.toggle("playing", on);
  const rects = button.querySelectorAll("rect"), done = audio.duration ? audio.currentTime / audio.duration : 0;
  rects.forEach((r, i) => r.classList.toggle("on", i / rects.length < done));
}
for (const e of ["play", "pause", "ended", "timeupdate"]) audio.addEventListener(e, draw);

export async function play(src, from = null) {
  if (button !== from) { audio.pause(); draw(); }
  button = from;
  if (audio.dataset.src !== src) { audio.src = src; audio.dataset.src = src; }
  await audio.play();
}
export const pause = () => audio.pause();

/** Voice buttons inside `root` play and pause. `mine` is the visitor's own unsent voice, if any. */
export function wire(root, mine) {
  for (const b of root.querySelectorAll(".voice")) {
    const src = b.dataset.src || mine;
    if (!src) continue;
    b.hidden = false;
    b.addEventListener("click", () => { if (button === b && !audio.paused) pause(); else play(src, b).catch(() => {}); });
  }
  return root.querySelector(".voice:not([hidden])");
}
