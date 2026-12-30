// Records, keeps the recording on this device until the server confirms it, and sends it.
const RAW = { echoCancellation: false, noiseSuppression: false, autoGainControl: false };
const KEPT = [...Object.keys(RAW), "sampleRate", "sampleSize", "channelCount", "latency"];
const wait = (ms) => new Promise((r) => setTimeout(r, ms));

// --- unsent recordings, in IndexedDB so they survive a closed tab
function store(mode, action) {
  return new Promise((ok, no) => {
    const open = indexedDB.open("oldhands", 1);
    open.onupgradeneeded = () => open.result.createObjectStore("unsent");
    open.onerror = () => no(open.error);
    open.onsuccess = () => {
      const tx = open.result.transaction("unsent", mode);
      const req = action(tx.objectStore("unsent"));
      tx.oncomplete = () => { open.result.close(); ok(req.result); };
      tx.onerror = tx.onabort = () => { open.result.close(); no(tx.error); };
    };
  });
}
// Private windows may refuse storage. The recording is then kept in memory only.
const keep = (key, value) => store("readwrite", (s) => s.put(value, key)).catch(() => {});
const forget = (key) => store("readwrite", (s) => s.delete(key)).catch(() => {});
const kept = (key) => store("readonly", (s) => s.get(key)).catch(() => undefined);

/** How loud the microphone is, 0 to 1. Only for the ring around the button; it never touches the recording. */
function listen(stream) {
  try {
    const context = new AudioContext(), ear = context.createAnalyser(), wave = new Float32Array(ear.fftSize = 8192); // 0.17 s, longer than the 0.1 s between looks, so a short knock is never missed
    context.createMediaStreamSource(stream).connect(ear);
    return { close: () => context.close().catch(() => {}), level() {
      ear.getFloatTimeDomainData(wave);
      return Math.min(1, 4 * Math.sqrt(wave.reduce((sum, v) => sum + v * v, 0) / wave.length));
    } };
  } catch { return null; }
}

/** Record sound. `raw` asks the phone to leave the sound alone. `stop` is a promise that ends it early. */
export async function capture({ seconds, raw, onStart, onTick, stop }) {
  let stream, ears;
  try {
    stream = await navigator.mediaDevices.getUserMedia({ audio: raw ? RAW : true });
    const mimeType = ["audio/webm;codecs=opus", "audio/mp4", "audio/ogg;codecs=opus"].find((t) => MediaRecorder.isTypeSupported(t));
    const rec = new MediaRecorder(stream, { mimeType, audioBitsPerSecond: raw ? 256000 : 128000 });
    const chunks = [];
    rec.ondataavailable = (e) => { if (e.data.size) chunks.push(e.data); };
    const ended = new Promise((ok, no) => { rec.onstop = ok; rec.onerror = () => no(new Error("The phone stopped recording.")); });
    for (let n = 3; n > 0; n--) { onStart(`Starting in ${n}`); await wait(1000); }
    // Count from when sound is really being captured; a busy phone can take a moment.
    const started = new Promise((ok) => { rec.onstart = ok; });
    rec.start(1000);
    await Promise.race([started, ended]);
    ears = listen(stream);
    const begin = performance.now();
    let over = false;
    stop?.then(() => { over = true; });
    ended.then(() => { over = true; }, () => { over = true; });
    for (let t = 0; !over && t < seconds; t = (performance.now() - begin) / 1000) { onTick(t, ears?.level()); await wait(100); }
    if (raw) await wait(700); // a little extra; the server trims to exactly 10 seconds
    if (rec.state !== "inactive") rec.stop();
    await ended;
    const s = stream.getAudioTracks()[0].getSettings();
    const settings = { ...Object.fromEntries(KEPT.filter((k) => k in s).map((k) => [k, s[k]])), mimeType: rec.mimeType, audioBitsPerSecond: rec.audioBitsPerSecond };
    return { blob: new Blob(chunks, { type: rec.mimeType }), settings };
  } catch (e) {
    if (e.name === "NotAllowedError") throw new Error("The microphone is blocked. Allow it in the browser settings, then try again.");
    if (e.name === "NotFoundError") throw new Error("This device has no microphone.");
    throw new Error(navigator.mediaDevices ? `Could not record. ${e.message}` : "This browser cannot record. Open the page in Safari or Chrome.");
  } finally {
    stream?.getTracks().forEach((t) => t.stop());
    ears?.close();
  }
}

export class Recorder {
  /** extra() gives more query values at send time. onReady runs after recording when the page sends by itself. */
  constructor(el, { headers = {}, extra = () => ({}), onReady, onSent, key = el.dataset.url } = {}) {
    Object.assign(this, { el, headers, extra, onReady, onSent, key, voice: "voice" in el.dataset });
    this.q = (s) => el.querySelector(s);
    this.button = this.q(".big");
    this.button.addEventListener("click", () => (this.finish ? this.finish() : this.record()));
    this.q(".retry").addEventListener("click", () => this.send());
    this.q(".discard").addEventListener("click", () => { this.drop(); this.error(""); });
    addEventListener("beforeunload", (e) => { if (this.busy) e.preventDefault(); });
    this.restored = kept(this.key).then((p) => {
      if (!p || this.pending || this.busy) return;
      this.pending = p;
      this.error("A recording from before was not sent yet.");
      this.offer(true);
      this.onReady?.(p);
    });
  }

  error(text) { const e = this.q(".error"); e.textContent = text; e.hidden = !text; }
  status(text) { this.q(".status").textContent = text; }
  offer(on) { this.q(".retry").hidden = !on || !!this.onReady; this.q(".discard").hidden = !on; this.button.hidden = on; }
  drop() { this.pending = null; forget(this.key); this.offer(false); this.button.textContent = this.el.dataset.label; this.onDrop?.(); }

  async record() {
    const field = this.el.dataset.note && document.querySelector(this.el.dataset.note);
    const note = field?.value.trim();
    if (field && !note) { this.error("First type what this sound is."); field.focus(); return; }
    this.error("");
    this.busy = true;
    const seconds = this.voice ? 60 : 10, meter = this.q("progress");
    let stop;
    if (this.voice) stop = new Promise((ok) => { this.arm = () => { this.finish = ok; }; });
    this.button.disabled = true;
    try {
      const got = await capture({
        seconds, raw: !this.voice, stop,
        onStart: (t) => { this.button.textContent = t; },
        onTick: (t, level = 0) => {
          this.button.style.setProperty("--level", level.toFixed(2));
          if (meter.hidden) { meter.hidden = false; this.button.classList.add("recording"); this.status("Recording"); if (this.arm) { this.arm(); this.button.disabled = false; } }
          meter.value = t / seconds;
          this.button.textContent = this.voice ? `Recording ${Math.floor(t)} s. Tap to stop` : `Recording: ${Math.ceil(seconds - t)}`;
        },
      });
      this.pending = { id: crypto.randomUUID(), note, ...got };
      await keep(this.key, this.pending);
    } catch (e) {
      this.error(e.message);
    } finally {
      this.finish = this.arm = null;
      this.busy = false;
      meter.hidden = true;
      this.status("");
      this.button.disabled = false;
      this.button.classList.remove("recording");
      this.button.style.removeProperty("--level");
      this.button.textContent = this.el.dataset.label;
    }
    if (!this.pending) return;
    if (this.onReady) { this.offer(true); this.onReady(this.pending); } else await this.send();
  }

  async send() {
    const p = this.pending;
    this.error("");
    this.offer(false);
    this.button.disabled = true;
    this.button.textContent = "Saving";
    this.status("Saving the recording");
    const url = new URL(this.el.dataset.url.replace("{id}", p.id), location.href);
    if (!this.voice) url.searchParams.set("settings", JSON.stringify(p.settings));
    if (p.note) url.searchParams.set("note", p.note);
    for (const [k, v] of Object.entries(this.extra())) url.searchParams.set(k, v);
    let res, body;
    try {
      res = await fetch(url, { method: "PUT", body: p.blob, headers: { "Content-Type": p.blob.type, ...this.headers }, signal: AbortSignal.timeout(90000) });
      body = await res.json();
    } catch { res = null; }
    this.button.disabled = false;
    this.button.textContent = this.el.dataset.label;
    this.status("");
    if (res?.ok) {
      this.pending = null;
      await forget(this.key);
      if (this.onSent) this.onSent(body); else location.assign(body.next);
    } else if (res && [400, 415, 422].includes(res.status)) {
      this.drop(); // the server has judged this recording; sending it again cannot help
      this.error(`${body.error}${res.status === 422 ? " Record it again." : ""}`);
    } else {
      this.offer(true);
      const again = this.onReady ? "choose again" : "tap Send again";
      this.error(res?.status === 401 ? `You are signed out. Sign in again in another tab, then ${again}.`
        : [409, 410, 429].includes(res?.status) ? `${body.error} Your recording is still here.`
          : `Not saved yet. Your recording is still here. Check the connection and ${again}.`);
    }
  }
}
