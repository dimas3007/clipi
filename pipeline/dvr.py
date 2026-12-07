"""Reach back into a YouTube stream that is STILL LIVE (DVR).

yt-dlp can only download a live stream from the start up to its end (`--live-from-start`), and refuses
partial ranges. YouTube serves live DASH as numbered segments though (`&sq=N`, N from 0 at stream start),
so any past moment is just a range of segments: fetch them in parallel and concatenate (each segment is
self-initializing fMP4, the same way yt-dlp writes them)."""
import subprocess
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .common import log, run, ytdlp_auth_opts

THREADS = 6


def live_formats(url: str, max_height: int = 1080) -> dict:
    """{'video': fmt, 'audio': fmt, 'start': release_ts}; fmt has url, frag (seconds), headers."""
    import yt_dlp

    with yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True, "live_from_start": True, "noplaylist": True,
                           **ytdlp_auth_opts()}) as ydl:
        info = ydl.extract_info(url, download=False, process=False)
        info = ydl.process_ie_result(info, download=False) if info.get("formats") is None else info
    fmts = [f for f in info.get("formats", []) if f.get("is_from_start") or f.get("protocol", "").startswith("http_dash")]
    if not fmts:
        raise SystemExit("Format DVR tidak tersedia untuk stream ini.")

    def pack(f):
        return {"url": f["url"], "frag": float(f.get("target_duration") or 2.0), "headers": f.get("http_headers") or {},
                "itag": f.get("format_id"), "height": f.get("height")}

    videos = [f for f in fmts if f.get("vcodec", "none") != "none" and (f.get("height") or 0) <= max_height]
    avc = [f for f in videos if (f.get("vcodec") or "").startswith("avc1")] or videos
    video = max(avc, key=lambda f: ((f.get("height") or 0), (f.get("fps") or 0)))
    audios = [f for f in fmts if f.get("vcodec") == "none" and f.get("acodec", "none") != "none"]
    audio = next((f for f in audios if f.get("format_id") == "140"), None) or max(audios, key=lambda f: f.get("abr") or 0)
    return {"video": pack(video), "audio": pack(audio), "start": info.get("release_timestamp")}


def head_seq(fmt: dict) -> int:
    """Newest segment number available now."""
    req = urllib.request.Request(fmt["url"], method="HEAD", headers=fmt["headers"])
    with urllib.request.urlopen(req, timeout=30) as r:
        return int(r.headers["X-Head-Seqnum"])


def _get(fmt: dict, sq: int) -> bytes:
    """One segment. `fmt["url"]` may be swapped for a fresh one by fetch() when YouTube expires it."""
    import time
    import urllib.error

    for attempt in range(6):
        sep = "&" if "?" in fmt["url"] else "?"
        req = urllib.request.Request(f"{fmt['url']}{sep}sq={sq}", headers=fmt["headers"])
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code in (401, 403) and fmt.get("refresh") and attempt >= 1:
                fmt["url"] = fmt["refresh"]()  # signed URL expired or was throttled: get a new one
            time.sleep(1.5 * (attempt + 1))
        except Exception:
            time.sleep(1.5 * (attempt + 1))
    raise SystemExit(f"Segmen DVR {sq} gagal diunduh setelah 6 percobaan.")


def fetch(fmt: dict, first: int, last: int, out: Path) -> Path:
    """Segments [first, last] concatenated into `out`, written in order while downloading in parallel."""
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(out.suffix + ".part")
    total = last - first + 1
    with open(tmp, "wb") as f, ThreadPoolExecutor(THREADS) as ex:
        for i, data in enumerate(ex.map(lambda sq: _get(fmt, sq), range(first, last + 1)), 1):
            f.write(data)
            if total > 500 and i % 2000 == 0:
                log(f"  DVR {out.name}: {i}/{total} segmen")
    tmp.replace(out)
    return out


def _with_refresh(url: str, kind: str, max_height: int) -> dict:
    fmt = live_formats(url, max_height)[kind]
    fmt["refresh"] = lambda: live_formats(url, max_height)[kind]["url"]
    return fmt


def audio_until_now(url: str, job_dir: Path) -> Path:
    """Audio from stream start to the live edge, for analysing hours that already passed."""
    out = job_dir / "audio_src.m4a"
    if out.exists():
        return out
    audio = _with_refresh(url, "audio", 1080)
    last = head_seq(audio) - 1
    log(f"DVR: unduh audio dari awal stream ({last * audio['frag'] / 3600:.1f} jam, {last + 1} segmen)...")
    return fetch(audio, 0, last, out)


def section(url: str, job_dir: Path, a: float, b: float, max_height: int = 1080) -> tuple[Path, float]:
    """1080p video+audio for [a, b] seconds since stream start. Returns (file, actual start second);
    the file starts on a segment boundary at or before `a`."""
    video, audio = _with_refresh(url, "video", max_height), _with_refresh(url, "audio", max_height)
    fd = video["frag"]
    first, last = int(a // fd), int(b // fd) + 1
    out_dir = job_dir / "sections"
    out = out_dir / f"dvr_{first}-{last}.mkv"
    if out.exists():
        return out, first * fd
    log(f"DVR: unduh video {a:.0f}-{b:.0f}s (segmen {first}-{last})...")
    v = fetch(video, first, last, out_dir / f"dvr_{first}-{last}.v.mp4")
    afd = audio["frag"]
    au = fetch(audio, int(a // afd), int(b // afd) + 1, out_dir / f"dvr_{first}-{last}.a.m4a")
    run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(v), "-i", str(au), "-map", "0:v:0", "-map", "1:a:0",
         "-c", "copy", str(out)])
    v.unlink()
    au.unlink()
    return out, first * fd
