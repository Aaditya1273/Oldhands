// A listening game with sounds made in the browser. No microphone, nothing sent anywhere.
import { pause } from "./player.js";

const $ = (id) => document.getElementById(id);
const RATE = 24000, SECONDS = 2.4;
// A hum, knocks per second, a squeal and a hiss. Each round has three machines, and rounds get closer together.
const ROUNDS = [
  [{ hum: 70, knock: 7 }, { squeal: 1500, turn: 2 }, { hiss: 0.5, hum: 150 }],
  [{ hum: 90, knock: 4 }, { hum: 90, knock: 9 }, { hum: 60, squeal: 900, turn: 3 }],
  [{ hum: 110, squeal: 1200, turn: 2 }, { hum: 110, squeal: 1200, turn: 5 }, { hum: 110, hiss: 0.3, knock: 5 }],
];
let context, playing, round = 0, right = 0, answer = 0, heard = false, over = false, sounds = [];

/** The same machine never sounds exactly the same twice, so `take` moves everything a little. */
function make({ hum = 0, knock = 0, squeal = 0, turn = 0, hiss = 0 }, take) {
  const out = new Float32Array(RATE * SECONDS), shift = 1 + (take - 0.5) * 0.05;
  let low = 0, ring = 0, next = take * 0.1, peak = 0.001;
  for (let i = 0; i < out.length; i++) {
    const t = i / RATE, noise = Math.random() * 2 - 1;
    let v = noise * 0.02;
    if (hum) v += 0.35 * Math.sin(2 * Math.PI * hum * shift * t) + 0.15 * Math.sin(4 * Math.PI * hum * shift * t) + 0.08 * Math.sin(10 * Math.PI * hum * shift * t);
    if (hiss) { low += 0.25 * (noise - low); v += low * hiss * 1.6; }
    if (squeal) v += 0.3 * Math.pow(0.5 + 0.5 * Math.sin(2 * Math.PI * turn * shift * t), 3) * Math.sin(2 * Math.PI * squeal * shift * t + 3 * Math.sin(2 * Math.PI * 7 * t));
    if (knock) {
      if (t >= next) { ring = 1; next += (1 / (knock * shift)) * (0.97 + 0.06 * Math.random()); }
      ring *= 0.9975;
      v += ring * (0.5 * noise + 0.5 * Math.sin(2 * Math.PI * 420 * shift * t));
    }
    out[i] = v * Math.min(1, t * 20, (SECONDS - t) * 20);
    peak = Math.max(peak, Math.abs(out[i]));
  }
  return out.map((v) => (v / peak) * 0.5);
}

function draw(canvas, sound) {
  const c = canvas.getContext("2d"), n = 50, size = Math.floor(sound.length / n);
  c.clearRect(0, 0, 300, 90);
  c.fillStyle = "#ffc83d";
  for (let i = 0; i < n; i++) {
    const h = 6 + 150 * Math.max(...sound.subarray(i * size, (i + 1) * size).map(Math.abs));
    c.fillRect(i * 6, 45 - h / 2, 3.5, h);
  }
}

function hear(sound, button) {
  pause(); // the teacher's voice, if a sample is playing
  context ??= new AudioContext();
  context.resume();
  playing?.stop();
  const buffer = context.createBuffer(1, sound.length, RATE), source = context.createBufferSource();
  buffer.copyToChannel(sound, 0);
  source.buffer = buffer;
  source.connect(context.destination);
  button.classList.add("sounding");
  source.onended = () => button.classList.remove("sounding");
  source.start();
  playing = source;
}

const picks = [...document.querySelectorAll("#picks li")];
function deal() {
  answer = Math.floor(Math.random() * 3);
  heard = false;
  sounds = ROUNDS[round].map((m) => make(m, 0));
  sounds.push(make(ROUNDS[round][answer], 1));
  picks.forEach((li, i) => { li.classList.remove("yes", "no"); draw(li.querySelector("canvas"), sounds[i]); });
}

$("mystery").addEventListener("click", () => {
  if (over) { over = false; round = right = 0; deal(); }
  if (!heard) $("verdict").textContent = `Round ${round + 1} of 3. Now listen to the three machines.`;
  heard = true;
  $("mystery").querySelector("span").textContent = "Play it again";
  hear(sounds[3], $("mystery"));
});
picks.forEach((li, i) => {
  li.querySelector(".hear").addEventListener("click", (e) => hear(sounds[i], e.currentTarget));
  li.querySelector(".pick").addEventListener("click", () => {
    if (over) return;
    if (!heard) { $("verdict").textContent = "Play the mystery noise first."; $("mystery").focus(); return; }
    const good = i === answer, letter = "ABC"[answer];
    if (good) right++;
    picks[answer].classList.add("yes");
    if (!good) li.classList.add("no");
    const said = good ? `Yes, machine ${letter}.` : `It was machine ${letter}.`;
    heard = false;
    if (round === 2) {
      over = true;
      $("mystery").querySelector("span").textContent = "Play again from the start";
      $("verdict").textContent = `${said} You got ${right} of 3. Now imagine fifty noises, and a teacher who has gone home.`;
      return;
    }
    round++;
    $("verdict").textContent = `${said} Round ${round + 1} of 3 is harder. Play the new mystery noise.`;
    $("mystery").querySelector("span").textContent = "Play the mystery noise";
    setTimeout(deal, 1200);
  });
});
deal();
