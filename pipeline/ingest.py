"""Ingest for long videos/streams.

Two lanes run at the same time:
  fast lane : metadata, auto-captions, audio-only track, live chat  -> analysis can start in ~1-2 min
  slow lane : full H.264 video download in the background           -> needed only when cutting clips
"""
import glob
import json
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

from .common import JOBS, load_json, log, run, save_json, ytdlp_auth_args

YTDLP = [sys.executable, "-m", "yt_dlp", "--no-playlist", "--no-warnings", *ytdlp_auth_args()]


URL_INDEX = JOBS / "url_index.json"


def probe(url: str, retries: int = 3) -> dict:
    """yt-dlp metadata, retried. If YouTube refuses (rate limit) and this URL was analyzed before,
    fall back to the saved info.json so existing jobs can still be re-cut/re-rendered offline."""
    last = None
    for attempt in range(retries):
        try:
            res = run([*YTDLP, "-J", url], capture=True)
            info = json.loads(res.stdout)
            _remember(url, make_job_id(info))
            return info
        except subprocess.CalledProcessError as e:
            last = e
            time.sleep(5 * (attempt + 1))
    known = load_json(URL_INDEX).get(url) if URL_INDEX.exists() else None
    if known and (JOBS / known / "info.json").exists():
        log(f"Metadata online gagal, pakai info.json tersimpan untuk {known}.")
        info = load_json(JOBS / known / "info.json")
        info["extractor_key"] = info.get("extractor_key") or "Youtube"
        return info
    raise SystemExit(f"Gagal ambil metadata {url}: {(last.stderr or '')[-300:] if last else ''}")


def _remember(url: str, job_id: str) -> None:
    idx = load_json(URL_INDEX) if URL_INDEX.exists() else {}
    if job_id.endswith("_live"):  # a live recording is never the right job for a later VOD run
        return
    if idx.get(url) != job_id:
        idx[url] = job_id
        save_json(URL_INDEX, idx)


def make_job_id(info: dict) -> str:
    raw = f"{info.get('extractor_key', 'video')}_{info['id']}".lower()
    return re.sub(r"[^a-z0-9_-]+", "_", raw)


def video_format(max_height: int) -> str:
    # Prefer H.264: GTX 16xx has no AV1 hardware decode, and Chrome/Remotion seek H.264 fastest.
    h = max_height
    return (f"bv*[height<={h}][vcodec^=avc1]+ba[ext=m4a]/bv*[height<={h}][vcodec^=avc1]+ba/"
            f"bv*[height<={h}][vcodec!^=av01]+ba/b[height<={h}]/b")


def save_info(info: dict, url: str, job_dir: Path) -> dict:
    keep = {
        k: info.get(k)
        for k in (
            "id", "title", "channel", "uploader", "uploader_id", "channel_id", "channel_follower_count",
            "duration", "view_count", "like_count", "concurrent_view_count", "upload_date", "release_timestamp",
            "timestamp", "webpage_url", "extractor_key", "live_status", "was_live", "is_live", "heatmap",
            "language", "description", "thumbnail",
        )
    }
    keep["url"] = url
    if keep.get("description"):
        keep["description"] = keep["description"][:1500]
    save_json(job_dir / "info.json", keep)
    return keep


def _bg(cmd, log_path: Path) -> subprocess.Popen:
    f = open(log_path, "w", encoding="utf-8")
    return subprocess.Popen([str(c) for c in cmd], stdout=f, stderr=subprocess.STDOUT)


def downloaded_source(job_dir: Path) -> Path | None:
    for name in ("source.mkv", "source.mp4"):
        if (job_dir / name).exists():
            return job_dir / name
    return None


SECTIONS_OVER_SEC = 2 * 3600  # video="auto": longer sources download only the chosen clips


def video_mode(info: dict, opts: dict) -> str:
    if info.get("is_live"):
        return "sections"  # a stream still running can only be reached per section (DVR)
    mode = opts.get("video", "auto")
    if mode != "auto":
        return mode
    return "sections" if (info.get("duration") or 0) > SECTIONS_OVER_SEC else "full"


def download_section(url: str, job_dir: Path, a: float, b: float, max_height: int,
                     is_live: bool = False) -> tuple[Path, float]:
    """Only [a, b] seconds of the source in 1080p. Returns (file, source second the file starts at).
    VODs: keyframes forced at the cut points so the file starts exactly at `a`.
    Streams still live: DVR segments (start on a 2 s boundary at or before `a`)."""
    if is_live:
        from . import dvr
        return dvr.section(url, job_dir, a, b, max_height)
    out_dir = job_dir / "sections"
    out_dir.mkdir(exist_ok=True)
    stem = f"sec_{a:.1f}-{b:.1f}".replace(".", "_")
    found = [p for p in out_dir.glob(stem + ".*") if p.suffix in (".mkv", ".mp4", ".webm")]
    if found:
        return found[0], a
    log(f"Unduh potongan video {a:.0f}-{b:.0f}s...")
    run([*YTDLP, "-f", video_format(max_height), "--merge-output-format", "mkv",
         "--download-sections", f"*{a:.2f}-{b:.2f}", "--force-keyframes-at-cuts",
         "--concurrent-fragments", "8", "-o", str(out_dir / (stem + ".%(ext)s")), url], capture=True)
    found = [p for p in out_dir.glob(stem + ".*") if p.suffix in (".mkv", ".mp4", ".webm")]
    if not found:
        raise SystemExit(f"Gagal unduh potongan {a:.0f}-{b:.0f}s")
    return found[0], a


def start_video_download(url: str, job_dir: Path, max_height: int) -> subprocess.Popen | None:
    if downloaded_source(job_dir):
        return None
    log("Download video penuh di latar...")
    # MKV merge: no "+faststart" second pass, which rewrites the whole file (painful on an HDD with
    # multi-GB streams). The source is only read locally by FFmpeg/OpenCV, so MP4 brings nothing.
    return _bg([*YTDLP, "--newline", "-f", video_format(max_height), "--merge-output-format", "mkv",
                "--concurrent-fragments", "8", "-o", str(job_dir / "source.%(ext)s"), url],
               job_dir / "dl_video.log")


def wait_video(proc: subprocess.Popen | None, job_dir: Path) -> Path:
    if proc is not None:
        if proc.poll() is None:
            log("Menunggu download video penuh selesai...")
        rc = proc.wait()
        if rc != 0 or not downloaded_source(job_dir):
            raise SystemExit(f"Download video gagal, cek {job_dir / 'dl_video.log'}")
    src = downloaded_source(job_dir)
    if not src:
        raise SystemExit("Video sumber belum ada.")
    return src


def caption_langs(info: dict) -> str:
    lang = (info.get("language") or "en").split("-")[0]
    # Few tracks = few requests: YouTube answers caption bursts with HTTP 429.
    return f"{lang}-orig,{lang}" if info.get("language") else "en-orig,en"


def fetch_light(url: str, info: dict, job_dir: Path, chat: bool = True) -> None:
    """Captions + audio-only + chat, in parallel. Blocks until all three finish."""
    if info.get("is_live"):
        # Still live: no captions or chat replay yet; audio from the stream start up to now via DVR.
        from . import dvr
        dvr.audio_until_now(url, job_dir)
    procs = []
    if not info.get("is_live") and not glob.glob(str(job_dir / "source.*.json3")):
        procs.append(("caption", _bg([*YTDLP, "--skip-download", "--write-auto-subs", "--write-subs",
                                      "--sub-langs", caption_langs(info), "--sub-format", "json3",
                                      "-o", str(job_dir / "source.%(ext)s"), url], job_dir / "dl_caps.log")))
    done_audio = [p for p in glob.glob(str(job_dir / "audio_src.*")) if not p.endswith((".part", ".ytdl"))]
    if not done_audio and not (job_dir / "audio.wav").exists():
        procs.append(("audio", _bg([*YTDLP, "--newline", "-f", "ba[ext=m4a]/ba/b",
                                    "-o", str(job_dir / "audio_src.%(ext)s"), url], job_dir / "dl_audio.log")))
    extractor = (info.get("extractor_key") or "").lower()
    if chat and not info.get("is_live") and extractor.startswith("youtube") and (info.get("was_live") or info.get("live_status") == "was_live") \
            and not (job_dir / "source.live_chat.json").exists():
        procs.append(("chat", _bg([*YTDLP, "--skip-download", "--write-subs", "--sub-langs", "live_chat",
                                   "-o", str(job_dir / "source.%(ext)s"), url], job_dir / "dl_chat.log")))
    if chat and extractor.startswith("twitch") and not (job_dir / "twitch_chat.json").exists():
        exe = shutil.which("TwitchDownloaderCLI")
        if exe:
            procs.append(("chat", _bg([exe, "chatdownload", "--id", str(info["id"]).lstrip("v"),
                                       "-o", str(job_dir / "twitch_chat.json")], job_dir / "dl_chat.log")))
        else:
            log("TwitchDownloaderCLI tidak ditemukan: sinyal chat Twitch dilewati.")

    if procs:
        log("Ambil " + ", ".join(n for n, _ in procs) + " (paralel)...")
    for name, p in procs:
        rc = p.wait()
        if rc != 0:
            log(f"  {name} gagal (rc={rc}), lanjut tanpa {name}.")

    wav = job_dir / "audio.wav"
    if not wav.exists():
        srcs = [p for p in glob.glob(str(job_dir / "audio_src.*")) if not p.endswith(".part")]
        src = srcs[0] if srcs else str(downloaded_source(job_dir) or job_dir / "source.mkv")
        log("Ekstrak audio 16 kHz...")
        run(["ffmpeg", "-y", "-loglevel", "error", "-i", src, "-vn", "-ac", "1", "-ar", "16000",
             "-c:a", "pcm_s16le", str(wav)])


def source_path(job_dir: Path) -> Path:
    """Full video for cutting: finished download, or the growing recording of a live stream."""
    src = downloaded_source(job_dir)
    if src:
        return src
    live = live_file(job_dir)
    return live if live else job_dir / "source.mkv"


def live_file(job_dir: Path) -> Path | None:
    """Recording of a live stream (MPEG-TS; yt-dlp picks the extension)."""
    found = [p for p in job_dir.glob("live.*") if p.suffix not in (".log", ".json", ".wav")]
    return found[0] if found else None
