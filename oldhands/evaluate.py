"""Measure Oldhands on recordings it was not tuned on.

    python -m oldhands.evaluate freeze   choose the match limit on the Dec 29 clips, once
    python -m oldhands.evaluate run      score the later clips at that limit, save results/
    python -m oldhands.evaluate table    recompute the table from results/vectors.json (no audio needed)

The rule for choosing a limit is the same for CLAP and for the baseline, and was written
before any clip was recorded: among the limits that pass the gate, take the middle one. If
none passes, take the middle of the limits with the fewest faults matched as normal, then
the most correct answers. CLAP may only be frozen if it passes the gate.
"""
import json
import statistics
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from . import audio, db, embed
from .gate import EVAL_SLOTS, SLOTS, STATES, THRESHOLDS, score, sweep

RESULTS = Path(__file__).parent.parent / "results"
FINE = THRESHOLDS + [t / 1000 for t in range(991, 1000)]  # the baseline's scores bunch up near 1
METHODS = {"clap": "CLAP embeddings", "baseline": "Log-mel nearest neighbour"}


def baseline(x: np.ndarray) -> np.ndarray:
    """The average spectrum shape in 64 mel bands: what you would try before using a neural model."""
    v = embed.log_mel(x).mean(axis=0)
    return embed.unit(v - v.mean()).astype(np.float32)


def choose(rows) -> float:
    best = [r for r in rows if r.passed]
    if not best:
        key = lambda r: (-r.faults_as_normal, r.known_correct + r.unknown_rejected)  # noqa: E731
        top = max(map(key, rows))
        best = [r for r in rows if key(r) == top]
    return best[len(best) // 2].threshold


def collect(slots) -> list[dict]:
    clips = {(c["role"], c["state"], c["slot"]): c for c in db.current_clips()}
    missing = [s for s in slots if s not in clips]
    if missing:
        sys.exit(f"NOT READY: {len(missing)} of {len(slots)} clips missing: " + ", ".join(f"{r} {s} {i}" for r, s, i in missing))
    out = []
    for role, state, i in slots:
        c = clips[role, state, i]
        x = audio.load(db.wav_path(c["id"]))
        start = time.perf_counter()
        v = embed.embed(x)
        out.append({"name": f"{role} {state} {i}" + (f" ({c['note']})" if c["note"] else ""), "role": role, "state": state,
                    "recorded": c["created_at"], "ms": round(1000 * (time.perf_counter() - start), 1),
                    "clap": [round(float(a), 6) for a in v], "baseline": [round(float(a), 6) for a in baseline(x)]})
    return out


def _score(clips, library_role, query_roles, method):
    as_rows = lambda roles: [(c["name"], c["state"], np.array(c[method], np.float32)) for c in clips if c["role"] in roles]  # noqa: E731
    return score(as_rows(query_roles), as_rows((library_role,)))


def freeze() -> dict:
    path = db.DATA / "threshold.json"
    if path.exists():
        sys.exit(f"Already frozen: {path.read_text()}")
    clips = collect(SLOTS)
    limits = {}
    for method, thresholds in (("clap", THRESHOLDS), ("baseline", FINE)):
        rows = sweep(_score(clips, "library", ("test", "unknown"), method), thresholds)
        if method == "clap" and not any(r.passed for r in rows):
            sys.exit("GATE: FAIL. Nothing was frozen.")
        limits[method] = choose(rows)
    limits["frozen_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    path.write_text(json.dumps(limits))
    return limits


def summarise(data: dict) -> dict:
    """Everything on /eval comes from here."""
    methods = {}
    for method, label in METHODS.items():
        lim = data["limits"][method]
        results = _score(data["clips"], "library", ("eval", "eval_unknown"), method)
        said = [(r, r.nearest if r.score > lim else "no match") for r in results]
        columns = [*STATES, "no match"]
        methods[method] = {
            "label": label, "limit": lim,
            "known": [sum(s == r.truth for r, s in said), sum(r.truth != "unknown" for r, _ in said)],
            "fault_as_normal": [sum(s == "normal" and r.truth not in ("normal", "unknown") for r, s in said),
                                sum(r.truth not in ("normal", "unknown") for r, _ in said)],
            "unknown_rejected": [sum(s == "no match" and r.truth == "unknown" for r, s in said),
                                 sum(r.truth == "unknown" for r, _ in said)],
            "confusion": {t: {c: sum(r.truth == t and s == c for r, s in said) for c in columns} for t in (*STATES, "unknown")},
            "clips": [{"clip": r.clip, "truth": r.truth, "said": s, "score": round(r.score, 4),
                       "ok": s == (r.truth if r.truth != "unknown" else "no match")} for r, s in said],
        }
    queries = [c for c in data["clips"] if c["role"] != "library"]
    return {"frozen_at": data["limits"]["frozen_at"], "methods": methods, "library": len(data["clips"]) - len(queries),
            "recorded": sorted({c["recorded"][:10] for c in queries}),
            "median_ms": statistics.median(c["ms"] for c in queries), "replaced": data["replaced"]}


def show(s: dict) -> None:
    print(f"Limit frozen {s['frozen_at']}. Test clips recorded {', '.join(s['recorded'])}. Library: {s['library']} clips.\n")
    print(f"{'':28}{'known correct':>15}{'fault as normal':>17}{'unknown rejected':>18}{'limit':>8}")
    for m in s["methods"].values():
        cells = ["{}/{}".format(*m[k]) for k in ("known", "fault_as_normal", "unknown_rejected")]
        print(f"{m['label']:28}{cells[0]:>15}{cells[1]:>17}{cells[2]:>18}{m['limit']:>8}")
    print(f"\nMedian time to embed a clip: {s['median_ms']} ms. Re-recorded clips: {s['replaced']}")
    for m in s["methods"].values():
        print(f"\n{m['label']}: rows are the truth, columns are what it said")
        columns = list(next(iter(m["confusion"].values())))
        print(f"{'':14}" + "".join(f"{c:>13}" for c in columns))
        for truth, row in m["confusion"].items():
            print(f"{truth:14}" + "".join(f"{row[c]:>13}" for c in columns))
        for c in m["clips"]:
            if not c["ok"]:
                print(f"  WRONG: {c['clip']} -> {c['said']} ({c['score']})")


def run() -> dict:
    try:
        limits = json.loads((db.DATA / "threshold.json").read_text())
    except OSError:
        sys.exit("Freeze the limit first: python -m oldhands.evaluate freeze")
    clips = collect([s for s in SLOTS if s[0] == "library"] + EVAL_SLOTS)
    early = [c["name"] for c in clips if c["role"] != "library" and c["recorded"] <= limits["frozen_at"]]
    if early:
        sys.exit(f"These clips were recorded before the limit was frozen, so they cannot be used: {early}")
    data = {"limits": limits, "clips": clips, "replaced": db.replaced_count()}
    summary = summarise(data)
    RESULTS.mkdir(exist_ok=True)
    (RESULTS / "vectors.json").write_text(json.dumps(data))
    (RESULTS / "eval.json").write_text(json.dumps(summary, indent=1))
    (db.DATA / "eval.json").write_text(json.dumps(summary))
    return summary


if __name__ == "__main__":
    action = sys.argv[1] if len(sys.argv) == 2 else ""
    if action == "freeze":
        print("Frozen:", freeze())
    elif action == "run":
        show(run())
    elif action == "table":
        show(summarise(json.loads((RESULTS / "vectors.json").read_text())))
    else:
        sys.exit(__doc__)
