"""Light preview videos for candidate moments (play before deciding to make a clip)."""
from pathlib import Path

from . import ingest
from .common import JOBS, REMOTION_PUBLIC, load_json, log, nvenc_ok, run


def candidate_preview(job_id: str, start: float, end: float) -> str:
    """540p H.264 MP4 of [start, end] seconds of the source; returns its public path (/jobs/...)."""
    jd = JOBS / job_id
    rel = f"jobs/{job_id}/preview/cand_{start:.0f}-{end:.0f}.mp4"
    out = REMOTION_PUBLIC / rel
    if out.exists():
        return "/" + rel
    out.parent.mkdir(parents=True, exist_ok=True)
    full = ingest.downloaded_source(jd) or ingest.live_file(jd)
    if full:
        src, offset = full, 0.0
    else:
        info = load_json(jd / "info.json")
        opts = load_json(jd / "options.json") if (jd / "options.json").exists() else {}
        src, offset = ingest.download_section(info.get("webpage_url") or info["url"], jd, max(0.0, start - 1), end + 1,
                                              opts.get("max_height", 1080), bool(info.get("is_live")))
    log(f"Preview kandidat {start:.0f}-{end:.0f}s...")
    run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{start - offset:.2f}", "-i", str(src), "-t", f"{end - start:.2f}",
         "-vf", "scale=-2:540",
         *(["-c:v", "h264_nvenc", "-preset", "p4", "-cq", "28"] if nvenc_ok() else ["-c:v", "libx264", "-preset", "veryfast", "-crf", "28"]), "-c:a", "aac", "-b:a", "128k",
         "-movflags", "+faststart", str(out)])
    return "/" + rel
