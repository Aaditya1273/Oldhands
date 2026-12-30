"""Turn a browser recording into the 48 kHz mono samples the model needs."""
import subprocess
import wave
from pathlib import Path

import numpy as np

RATE = 48_000
SECONDS = 10
MIN_SECONDS = 9.5
VOICE_SECONDS = 60
SILENCE_RMS = 1e-4  # about -80 dBFS: nothing was captured

# What MediaRecorder produces, plus WAV. Keeps ffmpeg away from playlist
# formats, which can make it open other files or URLs.
FORMATS = "matroska,webm,mov,mp4,m4a,3gp,3g2,mj2,ogg,wav"


class AudioError(ValueError):
    """The recording cannot be used. The message is safe to show the user."""


def _ffmpeg(src: Path, *outputs: str) -> None:
    cmd = ["ffmpeg", "-nostdin", "-v", "error", "-y", "-protocol_whitelist", "file",
           "-format_whitelist", FORMATS, "-i", str(src), *outputs]
    try:
        subprocess.run(cmd, check=True, capture_output=True, timeout=30)
    except subprocess.TimeoutExpired as e:
        raise AudioError("The recording took too long to read.") from e
    except subprocess.CalledProcessError as e:
        raise AudioError("The recording could not be read as audio.") from e


def _wav_args(seconds: int, out: Path) -> list[str]:
    return ["-map", "0:a:0", "-ac", "1", "-ar", str(RATE), "-t", str(seconds),
            "-map_metadata", "-1", "-bitexact", "-c:a", "pcm_s16le", str(out)]


def to_wav(src: Path, dst: Path) -> None:
    """Convert to exactly 10 seconds of 48 kHz mono 16-bit WAV."""
    tmp = dst.with_suffix(".tmp.wav")
    try:
        # Cut here, not with ffmpeg: versions differ by a few milliseconds on Opus.
        _ffmpeg(src, *_wav_args(SECONDS + 1, tmp))
        with wave.open(str(tmp)) as w:
            pcm = w.readframes(SECONDS * RATE)
        with wave.open(str(tmp), "wb") as w:
            w.setparams((1, 2, RATE, 0, "NONE", ""))
            w.writeframes(pcm)
        x = _read(tmp)
        if len(x) < MIN_SECONDS * RATE:
            raise AudioError(f"The recording is only {len(x) / RATE:.1f} seconds long. It needs 10.")
        _check_sound(x)
        tmp.replace(dst)
    finally:
        tmp.unlink(missing_ok=True)


def to_voice(src: Path, dst: Path) -> list[int]:
    """Convert a spoken answer to AAC, which every phone can play. Returns 48 bar heights (0-100).

    The voice itself is not processed: no denoising, no levelling.
    """
    wav, m4a = dst.with_suffix(".tmp.wav"), dst.with_suffix(".tmp.m4a")
    try:
        _ffmpeg(src, *_wav_args(VOICE_SECONDS, wav),
                "-map", "0:a:0", "-ac", "1", "-t", str(VOICE_SECONDS), "-map_metadata", "-1",
                "-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart", str(m4a))
        x = _read(wav)
        if len(x) < RATE:
            raise AudioError("The answer is too short. Speak for at least a second.")
        _check_sound(x)
        m4a.replace(dst)
        bars = np.array([np.sqrt(np.mean(part**2)) for part in np.array_split(x, 48)])
        return [max(6, int(round(100 * b / bars.max()))) for b in bars]
    finally:
        wav.unlink(missing_ok=True)
        m4a.unlink(missing_ok=True)


def _check_sound(x: np.ndarray) -> None:
    if np.sqrt(np.mean(x**2)) < SILENCE_RMS:
        raise AudioError("The recording is silent. Check the microphone.")


def _read(path: Path) -> np.ndarray:
    with wave.open(str(path), "rb") as w:
        if (w.getframerate(), w.getnchannels(), w.getsampwidth()) != (RATE, 1, 2):
            raise AudioError("Expected 48 kHz mono 16-bit WAV.")
        return np.frombuffer(w.readframes(w.getnframes()), "<i2").astype(np.float32) / 32768


def load(path: Path) -> np.ndarray:
    """Read a converted WAV as float32, padded with silence to exactly 10 seconds."""
    x = _read(path)[: SECONDS * RATE]
    return np.pad(x, (0, SECONDS * RATE - len(x)))
