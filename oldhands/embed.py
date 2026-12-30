"""CLAP audio embeddings on CPU: NumPy log-mel features, then the ONNX audio encoder.

The features follow Hugging Face's ClapFeatureExtractor for clap-htsat-unfused
(Slaney mel, "repeatpad"). scripts/check_model.py compares both with the original.
"""
import os
from functools import lru_cache
from pathlib import Path

import numpy as np

from .audio import RATE

MODEL = Path(os.environ.get("OLDHANDS_MODEL", Path(__file__).parent.parent / "models/clap_audio.onnx"))
N_FFT, HOP, MELS, FMIN, FMAX = 1024, 480, 64, 50, 14_000
WINDOW_S, STARTS_S = 5.0, (0.0, 2.5, 5.0)
MODEL_SAMPLES = 10 * RATE


def _hz_to_mel(f):
    f = np.asarray(f, dtype=np.float64)
    return np.where(f < 1000, 3 * f / 200, 15 + np.log(np.maximum(f, 1e-9) / 1000) * 27 / np.log(6.4))


def _mel_to_hz(m):
    return np.where(m < 15, 200 * m / 3, 1000 * np.exp(np.log(6.4) / 27 * (m - 15)))


@lru_cache(maxsize=1)
def _filters() -> np.ndarray:
    bins = np.linspace(0, RATE // 2, N_FFT // 2 + 1)
    edges = _mel_to_hz(np.linspace(_hz_to_mel(FMIN), _hz_to_mel(FMAX), MELS + 2))
    widths = np.diff(edges)
    slopes = edges[None, :] - bins[:, None]
    down = -slopes[:, :-2] / widths[:-1]
    up = slopes[:, 2:] / widths[1:]
    return np.maximum(0, np.minimum(down, up)) * (2 / (edges[2:] - edges[:-2]))


def log_mel(x: np.ndarray) -> np.ndarray:
    """(1001, 64) log-mel in dB for up to 10 seconds. Shorter input is repeated to fill."""
    x = np.tile(x, MODEL_SAMPLES // len(x))
    x = np.pad(x, (0, MODEL_SAMPLES - len(x))).astype(np.float64)
    x = np.pad(x, N_FFT // 2, mode="reflect")
    window = 0.5 - 0.5 * np.cos(2 * np.pi * np.arange(N_FFT) / N_FFT)
    frames = np.lib.stride_tricks.sliding_window_view(x, N_FFT)[::HOP]
    power = np.abs(np.fft.rfft(frames * window, axis=1)) ** 2
    return (10 * np.log10(np.maximum(1e-10, power @ _filters()))).astype(np.float32)


@lru_cache(maxsize=1)
def _session():
    import onnxruntime as ort

    opts = ort.SessionOptions()
    opts.intra_op_num_threads = min(4, os.cpu_count() or 1)
    return ort.InferenceSession(str(MODEL), opts, providers=["CPUExecutionProvider"])


def unit(v: np.ndarray) -> np.ndarray:
    return v / np.linalg.norm(v, axis=-1, keepdims=True)


def embed(x: np.ndarray) -> np.ndarray:
    """10 seconds of audio -> one L2-normalised vector, averaged over three 5-second windows."""
    n = int(WINDOW_S * RATE)
    batch = np.stack([log_mel(x[int(s * RATE):][:n]) for s in STARTS_S])[:, None]
    s = _session()
    out = s.run(["audio_embeds"], {s.get_inputs()[0].name: batch})[0]
    return unit(out.mean(axis=0)).astype(np.float32)
