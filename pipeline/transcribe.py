"""faster-whisper on GPU (CUDA, int8_float16 fits 4 GB VRAM), CPU fallback.
Transcribes only the requested ranges so long streams stay fast."""
import wave
from pathlib import Path

import numpy as np

from .common import load_json, log, save_json, setup_cuda_dlls

_model = None


def get_model(name: str):
    global _model
    if _model is not None:
        return _model
    setup_cuda_dlls()
    from faster_whisper import WhisperModel

    try:
        m = WhisperModel(name, device="cuda", compute_type="int8_float16")
        # CUDA/cuDNN DLL errors only surface on first inference, so smoke-test it.
        list(m.transcribe(np.zeros(16000, dtype=np.float32))[0])
        log(f"Whisper '{name}' jalan di GPU (CUDA).")
    except Exception as e:
        log(f"GPU gagal ({e.__class__.__name__}: {e}). Fallback ke CPU.")
        m = WhisperModel(name, device="cpu", compute_type="int8")
    _model = m
    return m


def read_range(wav_path: Path, start: float, end: float) -> np.ndarray:
    with wave.open(str(wav_path), "rb") as w:
        sr = w.getframerate()
        w.setpos(min(int(start * sr), w.getnframes()))
        raw = w.readframes(int((end - start) * sr))
    return np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0


def lang_hint(info: dict | None, opts: dict) -> str | None:
    """Whisper language: explicit --src-lang, else the video's language from YouTube metadata.
    Without a hint Whisper may lock onto in-game English dialogue instead of the streamer."""
    lang = opts.get("src_lang") or (info or {}).get("language")
    return lang.split("-")[0] if lang else None


def merge_ranges(ranges):
    out = []
    for s, e in sorted(ranges):
        if out and s <= out[-1][1] + 5:
            out[-1][1] = max(out[-1][1], e)
        else:
            out.append([s, e])
    return out


def _covered(r, done) -> bool:
    return any(d[0] <= r[0] and r[1] <= d[1] for d in done)


def ensure_transcript(job_dir: Path, ranges, model_name: str = "medium", language: str | None = None) -> dict:
    path = job_dir / "transcript.json"
    data = load_json(path) if path.exists() else {"ranges": [], "segments": [], "language": None}
    todo = [r for r in merge_ranges(ranges) if not _covered(r, data["ranges"])]
    if not todo:
        return data

    model = get_model(model_name)
    wav = job_dir / "audio.wav"
    total = sum(e - s for s, e in todo)
    log(f"Transkrip {len(todo)} rentang ({total / 60:.1f} menit audio)...")
    for i, (s, e) in enumerate(todo, 1):
        audio = read_range(wav, s, e)
        segs, info = model.transcribe(
            # Only an explicit hint is forced. Each range otherwise detects its own language: locking the
            # first range's guess breaks when that range happens to be in-game English dialogue.
            audio, language=language, word_timestamps=True,
            # No VAD: in game streams the voice sits on top of loud game audio and Silero VAD drops it.
            vad_filter=False, condition_on_previous_text=False,
        )
        votes = data.setdefault("language_votes", {})
        votes[info.language] = votes.get(info.language, 0) + (e - s)
        data["language"] = language or max(votes, key=votes.get)
        for seg in segs:
            data["segments"].append({
                "start": round(seg.start + s, 2),
                "end": round(seg.end + s, 2),
                "text": seg.text.strip(),
                "words": [
                    {"start": round(w.start + s, 2), "end": round(w.end + s, 2), "word": w.word.strip()}
                    for w in (seg.words or [])
                ],
            })
        data["ranges"].append([s, e])
        log(f"  rentang {i}/{len(todo)} selesai")
    data["segments"].sort(key=lambda x: x["start"])
    data["ranges"] = merge_ranges(data["ranges"])
    save_json(path, data)
    return data


def words_in(transcript: dict, start: float, end: float) -> list[dict]:
    return [
        w for seg in transcript["segments"] if seg["end"] >= start and seg["start"] <= end
        for w in seg["words"] if w["start"] >= start and w["end"] <= end
    ]
