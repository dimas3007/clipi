"""YouTube auto-captions (json3) -> transcript with word timings.
Lets the agent read a 4-hour stream instantly; Whisper is then only needed for the final clips."""
import glob
import json
from pathlib import Path


def find_caption_file(job_dir: Path) -> Path | None:
    files = glob.glob(str(job_dir / "source.*.json3"))
    if not files:
        return None
    # Prefer the original-language ASR track ("xx-orig").
    files.sort(key=lambda f: (0 if "-orig." in f else 1, f))
    return Path(files[0])


def load_json3(path: Path) -> dict:
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    segments = []
    for ev in data.get("events", []):
        segs = ev.get("segs")
        if not segs or "tStartMs" not in ev:
            continue
        t0 = ev["tStartMs"] / 1000
        dur = ev.get("dDurationMs", 0) / 1000
        words = []
        for s in segs:
            txt = s.get("utf8", "").strip()
            if not txt:
                continue
            words.append({"start": round(t0 + s.get("tOffsetMs", 0) / 1000, 2), "word": txt})
        if not words:
            continue
        for i, w in enumerate(words):
            nxt = words[i + 1]["start"] if i + 1 < len(words) else t0 + dur
            w["end"] = round(max(w["start"] + 0.1, min(nxt, w["start"] + 1.2)), 2)
        segments.append({
            "start": words[0]["start"],
            "end": words[-1]["end"],
            "text": " ".join(w["word"] for w in words),
            "words": words,
        })
    lang = path.name.split(".")[-2].replace("-orig", "")
    return {"source": "youtube_asr", "language": lang, "segments": segments}
