"""Phase 1 sound gate. The pass rule is fixed in PLAN.md and must not be weakened."""
import json
import sys
from dataclasses import asdict, dataclass

import numpy as np

STATES = ("normal", "brake_rub", "card_spokes")
LIBRARY_PER_STATE, TESTS_PER_STATE, UNKNOWNS = 4, 2, 5
THRESHOLDS = [t / 100 for t in range(50, 100)]
SLOTS = (
    [("library", s, i) for s in STATES for i in range(1, LIBRARY_PER_STATE + 1)]
    + [("test", s, i) for s in STATES for i in range(1, TESTS_PER_STATE + 1)]
    + [("unknown", "unknown", i) for i in range(1, UNKNOWNS + 1)]
)
# Round 2 is recorded on a later day, after the match limit is frozen. It is never used for tuning.
EVAL_SLOTS = (
    [("eval", s, i) for s in STATES for i in range(1, 5)]
    + [("eval_unknown", "unknown", i) for i in range(1, 7)]
)


@dataclass
class Result:
    clip: str
    truth: str
    nearest: str
    score: float


@dataclass
class Row:
    threshold: float
    known_correct: int
    faults_as_normal: int
    unknown_rejected: int

    @property
    def passed(self) -> bool:
        return self.known_correct >= 5 and self.faults_as_normal == 0 and self.unknown_rejected >= 4


def score(queries, library) -> list[Result]:
    """Both are lists of (name, state, unit vector). Each query takes its nearest library clip."""
    states = [s for _, s, _ in library]
    matrix = np.stack([v for _, _, v in library])
    out = []
    for name, truth, v in queries:
        sims = matrix @ v
        i = int(sims.argmax())
        out.append(Result(name, truth, states[i], float(sims[i])))
    return out


def sweep(results: list[Result], thresholds=THRESHOLDS) -> list[Row]:
    known = [r for r in results if r.truth != "unknown"]
    faults = [r for r in known if r.truth != "normal"]
    unknown = [r for r in results if r.truth == "unknown"]
    return [
        Row(
            t,
            sum(r.nearest == r.truth and r.score > t for r in known),
            sum(r.nearest == "normal" and r.score > t for r in faults),
            sum(not r.score > t for r in unknown),
        )
        for t in thresholds
    ]


def main() -> int:
    from . import audio, db, embed

    clips = {(c["role"], c["state"], c["slot"]): c for c in db.current_clips()}
    missing = [s for s in SLOTS if s not in clips]
    if missing:
        print(f"NOT READY: {len(missing)} of {len(SLOTS)} clips missing")
        for role, state, i in missing:
            print(f"  {role} {state} {i}")
        return 2

    def vectors(*roles):
        rows = []
        for role, state, i in SLOTS:
            if role in roles:
                c = clips[role, state, i]
                name = f"{role} {state} {i}" + (f" ({c['note']})" if c["note"] else "")
                rows.append((name, state, embed.embed(audio.load(db.wav_path(c["id"])))))
        return rows

    results = score(vectors("test", "unknown"), vectors("library"))
    rows = sweep(results)

    print(f"{'clip':44} {'truth':12} {'nearest':12} {'cosine':>7}")
    for r in results:
        print(f"{r.clip[:44]:44} {r.truth:12} {r.nearest:12} {r.score:7.4f}")
    print(f"\n{'threshold':>9} {'known/6':>8} {'fault=normal/4':>15} {'unknown rejected/5':>19}  pass")
    for r in rows:
        print(f"{r.threshold:9.2f} {r.known_correct:8} {r.faults_as_normal:15} {r.unknown_rejected:19}  {'YES' if r.passed else 'no'}")
    good = [r.threshold for r in rows if r.passed]
    replaced = db.replaced_count()
    print(f"\nRe-recorded clips (replaced, kept on disk): {replaced}")
    print(f"GATE: PASS at {good[0]:.2f} to {good[-1]:.2f} ({len(good)} thresholds)" if good else "GATE: FAIL")

    out = db.DATA / "gate_clap.json"
    out.write_text(json.dumps({
        "model": "clap-htsat-unfused", "replaced_clips": replaced, "passing_thresholds": good,
        "results": [asdict(r) for r in results], "sweep": [asdict(r) for r in rows],
    }, indent=1))
    print(f"Raw results: {out}")
    return 0 if good else 1


if __name__ == "__main__":
    sys.exit(main())
