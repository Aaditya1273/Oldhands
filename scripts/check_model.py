"""Compare our NumPy + ONNX embeddings with the original PyTorch CLAP. Needs about 1 GB of downloads.

uv run --no-project --python 3.13 --index https://download.pytorch.org/whl/cpu --index-strategy unsafe-best-match \
  --with torch --with transformers --with onnxruntime --with numpy python scripts/check_model.py [clip.wav ...]
"""
import sys
from pathlib import Path

import numpy as np
import torch
from transformers import ClapFeatureExtractor, ClapModel

sys.path.insert(0, str(Path(__file__).parent.parent))
from oldhands import audio, embed  # noqa: E402

REPO, REV = "laion/clap-htsat-unfused", "8fa0f1c6d0433df6e97c127f64b2a1d6c0dcda8a"
fe = ClapFeatureExtractor.from_pretrained(REPO, revision=REV)
model = ClapModel.from_pretrained(REPO, revision=REV).eval()

rng, t = np.random.default_rng(0), np.arange(10 * audio.RATE) / audio.RATE
clips = {
    "noise": 0.1 * rng.normal(size=t.size),
    "tone 440 Hz": 0.3 * np.sin(2 * np.pi * 440 * t),
    "clicks 8 per s": 0.5 * rng.normal(size=t.size) * ((t * 8) % 1 < 0.03),
}
clips |= {Path(p).name: audio.load(Path(p)) for p in sys.argv[1:]}

worst = 1.0
for name, x in clips.items():
    x = x.astype(np.float32)
    n = int(embed.WINDOW_S * audio.RATE)
    wins = [x[int(s * audio.RATE):][:n] for s in embed.STARTS_S]
    f = fe(wins, sampling_rate=audio.RATE, return_tensors="pt")
    diff = max(np.abs(f["input_features"][i, 0].numpy() - embed.log_mel(w)).max() for i, w in enumerate(wins))
    with torch.no_grad():
        out = model.get_audio_features(**f)
    ref = embed.unit(getattr(out, "pooler_output", out).numpy().mean(axis=0))
    cos = float(ref @ embed.embed(x))
    worst = min(worst, cos)
    print(f"{name:40} features max diff {diff:.4f} dB   cosine with original {cos:.6f}")
print(f"worst cosine {worst:.6f}:", "OK" if worst > 0.999 else "MISMATCH")
sys.exit(worst <= 0.999)
