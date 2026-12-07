"""Cheap per-second signals (audio loudness, chat density + reactions, YouTube 'most replayed')
combined into ranked candidate windows for the agent to judge."""
import wave
from pathlib import Path

import numpy as np

from . import chat as chatmod
from .common import log, save_json

CHAT_LAG_SEC = 8  # chat reacts a few seconds after the moment


def audio_db_per_sec(wav_path: Path) -> np.ndarray:
    out = []
    with wave.open(str(wav_path), "rb") as w:
        sr = w.getframerate()
        while True:
            raw = w.readframes(sr * 60)
            if not raw:
                break
            a = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
            n = len(a) // sr
            if n == 0:
                break
            a = a[: n * sr].reshape(n, sr)
            out.append(20 * np.log10(np.sqrt(np.mean(a * a, axis=1) + 1e-12)))
    return np.concatenate(out) if out else np.zeros(0)


def heatmap_per_sec(info: dict, dur: int) -> np.ndarray | None:
    hm = info.get("heatmap")
    if not hm:
        return None
    arr = np.zeros(dur + 1)
    for seg in hm:
        a, b = int(seg["start_time"]), int(seg["end_time"])
        arr[max(a, 0): min(b, dur) + 1] = seg["value"]
    return arr


def robust_z(x: np.ndarray) -> np.ndarray:
    med = np.median(x)
    mad = np.median(np.abs(x - med)) * 1.4826
    if mad < 1e-6:
        mad = np.std(x) + 1e-6
    return (x - med) / mad


def smooth(x: np.ndarray, w: int) -> np.ndarray:
    if len(x) < w:
        return x
    return np.convolve(x, np.ones(w) / w, mode="same")


def compute(job_dir: Path, info: dict, k: int | None = None, window: tuple[float, float] | None = None,
            save: bool = True) -> dict:
    """window: only pick candidates whose peak falls in [a, b] seconds (e.g. the first hour of a stream
    for "first reaction" compilations). save=False leaves signals.json untouched."""
    audio = audio_db_per_sec(job_dir / "audio.wav")
    dur = len(audio)
    if dur == 0:
        raise SystemExit("Audio kosong, tidak bisa hitung sinyal.")

    # Loudness relative to the local level (60 s), so a quiet hour doesn't hide its peaks.
    loud = audio - smooth(audio, 60)
    series = {"audio": (smooth(robust_z(loud), 5), 1.0)}

    msgs = chatmod.load_messages(job_dir)
    if len(msgs) >= 50:
        ps = chatmod.per_second(msgs, dur - 1)
        lag = lambda a: np.roll(smooth(np.asarray(a, dtype=float), 10), -CHAT_LAG_SEC)
        series["chat"] = (robust_z(lag(ps["total"])), 1.2)
        react = np.asarray(ps["laugh"], float) + np.asarray(ps["shock"], float)
        series["reaksi_chat"] = (robust_z(lag(react)), 1.8)
        paid = lag(ps["paid"])
    else:
        paid = None
    heat = heatmap_per_sec(info, dur - 1)
    if heat is not None:
        series["heatmap"] = (robust_z(smooth(heat, 5)), 2.0)

    wsum = sum(w for _, w in series.values())
    combined = sum(np.clip(z, -3, 6) * w for z, w in series.values()) / wsum
    if paid is not None:  # donation readings are rarely viral; damp windows dominated by paid chat
        combined = combined - np.clip(robust_z(paid), 0, 3) * 0.3
    combined = smooth(combined, 10)

    if k is None:
        k = int(np.clip(dur / 240, 10, 50)) if dur > 1800 else int(np.clip(dur / 60, 6, 15))
    min_gap = 60 if dur > 1800 else 20
    edge = 120 if dur > 1800 else 0  # skip "starting soon" and outro screens on streams
    picked: list[int] = []
    for t in np.argsort(-combined):
        t = int(t)
        if window and not (window[0] <= t <= window[1]):
            continue
        if not window and (t < edge or t > dur - edge // 2):
            continue
        if all(abs(t - p) >= min_gap for p in picked):
            picked.append(t)
        if len(picked) >= k:
            break

    pre, post = (45, 35) if dur > 600 else (20, 20)
    cands = []
    for t in sorted(picked):
        s, e = max(0, t - pre), min(dur, t + post)
        cands.append({
            "peak": t,
            "start": s,
            "end": e,
            "score": round(float(combined[t]), 2),
            "signals": {name: round(float(z[t]), 2) for name, (z, _) in series.items()},
            "chat": chatmod.summarize(msgs, t - 10, t + 25) if msgs else {},
        })
    result = {"duration": dur, "signals_used": list(series.keys()), "chat_messages": len(msgs),
              "candidates": cands}
    if save:
        save_json(job_dir / "signals.json", result)
    log(f"Sinyal: {', '.join(series)} | chat {len(msgs)} pesan | {len(cands)} kandidat momen.")
    return result
