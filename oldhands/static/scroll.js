// The home page's scroll story. Every moving part is CSS that reads three numbers set here:
// --p, how far through a scene you are (0 to 1); --s, how far through its current step; --d, how far a strip is from the middle.
// Without this script, or when the visitor asks for less motion, the page is a normal page with everything visible.
const still = matchMedia("(prefers-reduced-motion: reduce)");
const clamp = (x) => Math.min(1, Math.max(0, x));
const head = document.querySelector("header");
const scenes = [...document.querySelectorAll("[data-scene]")], strips = [...document.querySelectorAll("[data-drift]")];

// The harsh noise that calms into a voice. Same numbers on every visit.
const wave = document.getElementById("wave");
let seed = 7;
const random = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
for (let i = 0; i < 64; i++) {
  const bar = document.createElement("i"), x = i / 63;
  bar.style.setProperty("--harsh", (0.15 + 0.85 * random()).toFixed(3));
  bar.style.setProperty("--calm", (0.08 + 0.8 * Math.sin(Math.PI * x) * Math.abs(Math.sin(x * 19) * 0.7 + Math.sin(x * 47) * 0.3)).toFixed(3));
  wave.append(bar);
}

let queued = false;
function draw() {
  queued = false;
  const h = innerHeight, top = head.offsetHeight;
  for (const el of scenes) {
    const box = el.getBoundingClientRect();
    if (box.bottom < -h || box.top > 2 * h) continue;
    const p = clamp((top - box.top) / Math.max(1, box.height - h + top)), steps = Number(el.dataset.steps || 1);
    const step = Math.min(steps - 1, Math.floor(p * steps));
    el.style.setProperty("--p", p.toFixed(4));
    el.style.setProperty("--s", clamp(p * steps - step).toFixed(4));
    if (steps > 1 && el.dataset.step !== String(step)) el.dataset.step = step;
    if (el.dataset.out) el.dataset.out = Number(p > 0.25); // the faded headline's buttons can no longer be reached
  }
  for (const el of strips) {
    const box = el.getBoundingClientRect();
    if (box.bottom < -h || box.top > 2 * h) continue;
    el.style.setProperty("--d", (((box.top + box.height / 2) / h - 0.5) * el.dataset.drift).toFixed(4));
  }
}
const ask = () => { if (!queued && !still.matches) { queued = true; requestAnimationFrame(draw); } };
addEventListener("scroll", ask, { passive: true });
addEventListener("resize", ask);
still.addEventListener("change", ask);
ask();

// The two layers lean a little towards the mouse.
if (matchMedia("(hover: hover) and (pointer: fine)").matches) {
  const hero = document.querySelector(".hero");
  hero.addEventListener("pointermove", (e) => hero.style.setProperty("--mx", (e.clientX / innerWidth - 0.5).toFixed(3)));
}

// Once the first screen is complete, fetch the lower pictures too, so a quick scroll on a slow line finds them ready.
addEventListener("load", () => { for (const img of document.querySelectorAll("img[loading=lazy]")) img.loading = "eager"; });
