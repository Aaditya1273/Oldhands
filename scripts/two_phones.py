"""Simulate the two-phone test: one phone plays a machine noise, Oldhands listens on another.

This is a simulation, not an accuracy result. The noises are real recordings from ESC-50
(https://github.com/karolpiczak/ESC-50, CC BY-NC, downloaded for the test and not included here).
The phone speaker, the room, the background noise and the changing start point are made by code.
It uses the app's own converter, sound model and 0.90 limit. Nothing is tuned on it.

    uv run python scripts/two_phones.py > docs/two_phones.txt
"""
import csv
import io
import subprocess
import sys
import tempfile
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent.parent))
from oldhands import audio, embed, library  # noqa: E402

ESC = "https://raw.githubusercontent.com/karolpiczak/ESC-50/master"
KINDS = ("engine", "washing_machine", "vacuum_cleaner", "chainsaw", "hand_saw", "clock_tick", "helicopter", "train")
SR, SECONDS, TAKES = 48000, 10, 5  # takes 0-3 teach, take 4 asks
LIMIT = library.PROVISIONAL_LIMIT


def fetch(path: str) -> bytes:
    with urllib.request.urlopen(f"{ESC}/{path}", timeout=60) as r:
        return r.read()


def pick() -> list[tuple[str, str]]:
    """The first four different source recordings of each kind, in the dataset's own order."""
    chosen, seen = {k: [] for k in KINDS}, set()
    for row in csv.DictReader(io.StringIO(fetch("meta/esc50.csv").decode())):
        source = row["filename"].split("-")[1]
        if row["category"] in chosen and len(chosen[row["category"]]) < 4 and (row["category"], source) not in seen:
            seen.add((row["category"], source))
            chosen[row["category"]].append(row["filename"])
    return [(k, f) for k in KINDS for f in chosen[k]]


def play_and_record(x: np.ndarray, seed: int) -> np.ndarray:
    r, n = np.random.default_rng(seed), SR * SECONDS
    x = np.resize(np.roll(x, -r.integers(len(x))), n)  # the noise loops and starts anywhere
    hz = np.fft.rfftfreq(2 * n, 1 / SR)
    low, high = r.uniform(300, 500), r.uniform(7000, 11000)  # a small speaker
    speaker = 1 / np.sqrt(1 + (low / np.maximum(hz, 1)) ** 6) / np.sqrt(1 + (hz / high) ** 6)
    t = np.arange(SR // 4) / SR
    room = r.normal(size=len(t)) * np.exp(-t / r.uniform(.03, .08)) * r.uniform(.01, .03)
    room[0] = 1
    x = np.fft.irfft(np.fft.rfft(x, 2 * n) * speaker * np.fft.rfft(room, 2 * n))[:n]
    x *= r.uniform(.03, .1) / (np.sqrt((x ** 2).mean()) + 1e-9)
    hiss = np.fft.irfft(np.fft.rfft(r.normal(size=n)) / np.sqrt(np.maximum(np.fft.rfftfreq(n, 1 / SR), 50)))
    x += hiss / hiss.std() * np.sqrt((x ** 2).mean()) * 10 ** (-r.uniform(20, 32) / 20)
    return np.clip(x, -1, 1).astype("<f4")


def main() -> None:
    chosen = pick()
    with tempfile.TemporaryDirectory() as tmp, ThreadPoolExecutor(4) as pool:
        def takes(job):
            k, (_, name) = job
            pcm = subprocess.run(["ffmpeg", "-v", "error", "-i", "-", "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"],
                                 input=fetch(f"audio/{name}"), capture_output=True, check=True).stdout
            x, paths = np.trim_zeros(np.frombuffer(pcm, "<f4")), []
            for i in range(TAKES):
                raw, wav = Path(tmp, f"{k}-{i}.webm"), Path(tmp, f"{k}-{i}.wav")
                subprocess.run(["ffmpeg", "-v", "error", "-f", "f32le", "-ar", str(SR), "-ac", "1", "-i", "-",
                                "-c:a", "libopus", "-b:a", "64k", str(raw)], input=play_and_record(x, 1000 * k + i).tobytes(), check=True)
                audio.to_wav(raw, wav)
                paths.append(wav)
            return paths

        files = list(pool.map(takes, enumerate(chosen)))
        v = np.stack([[embed.embed(audio.load(p)) for p in row] for row in files])

    taught, asked = v[:, :4], v[:, 4]
    alike = np.einsum("kid,kjd->kij", taught, taught) - 2 * np.eye(4)
    learned = (alike.max(2) > LIMIT).sum(1) >= 3  # the app's own rule for accepting a new sound
    score = np.einsum("kid,qd->kqi", taught, asked).max(2)
    kind = np.array([k for k, _ in chosen])
    other_kind, other_same = kind[:, None] != kind, (kind[:, None] == kind) & ~np.eye(len(kind), dtype=bool)
    print(f"Simulation, not an accuracy result. Limit {LIMIT:.2f}. Source sounds: ESC-50.\n")
    print(f"{'noise':36} {'learned':8} {'same noise again':>17} {'closest other kind':>19} {'closest same kind':>18}")
    for k, (name, file) in enumerate(chosen):
        print(f"{name + ' ' + file:36} {'yes' if learned[k] else 'refused':8} {score[k, k]:17.3f}"
              f" {score[k][other_kind[k]].max():19.3f} {score[k][other_same[k]].max():18.3f}")
    wins = learned & (score.diagonal() > LIMIT)
    print(f"\nLearned, then recognised: {wins.sum()} of {len(chosen)}")
    print(f"Refused while teaching: {(~learned).sum()}. Learned, then missed: {(learned & ~wins).sum()}")
    print(f"Matched a different kind of machine: {((score > LIMIT) & other_kind).sum()} of {other_kind.sum()} pairs")
    print(f"Matched another machine of the same kind: {((score > LIMIT) & other_same).sum()} of {other_same.sum()} pairs")


if __name__ == "__main__":
    main()
