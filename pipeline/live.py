"""Clip a stream while it is still LIVE.

Records the HLS stream to live.* (MPEG-TS, stays readable while it grows). Every `interval` seconds:
re-extract audio, score the NEW part only, transcribe candidates, let the agent pick, cut + render.
Clips land in out/<job>/live/ minutes after the moment happened. Stops when the stream ends."""
import subprocess
import sys
import time
from pathlib import Path

from . import agent, build, ingest, signals, transcribe
from .common import JOBS, OUT, load_json, log, run, save_json, ytdlp_auth_args
from .jobs import opts_with_defaults, render_outputs, set_status, text_lang

TAIL_GUARD = 20  # seconds at the live edge left for the next round (moment may still be unfolding)


def start_recording(url: str, jd: Path, max_height: int) -> subprocess.Popen:
    log_f = open(jd / "dl_live.log", "w", encoding="utf-8")
    # YouTube live serves video and audio as separate HLS streams; FFmpeg muxes them straight into
    # MPEG-TS, which stays readable while it grows.
    cmd = [sys.executable, "-m", "yt_dlp", "--no-warnings", *ytdlp_auth_args(), "--newline", "--no-part", "--hls-use-mpegts",
           "--downloader", "ffmpeg",
           "-f", f"bv*[height<={max_height}][vcodec^=avc1]+ba/b[height<={max_height}]/b",
           "-o", str(jd / "live.%(ext)s"), url]
    return subprocess.Popen(cmd, stdout=log_f, stderr=subprocess.STDOUT)


def stop_recording(proc: subprocess.Popen) -> None:
    """yt-dlp records through a child FFmpeg; on Windows only a tree kill stops both."""
    if proc.poll() is not None:
        return
    if sys.platform == "win32":
        subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True)
    else:
        proc.terminate()


def extract_audio(jd: Path) -> None:
    tmp = jd / "audio.tmp.wav"
    run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(ingest.live_file(jd)), "-vn", "-ac", "1", "-ar", "16000",
         "-c:a", "pcm_s16le", str(tmp)])
    tmp.replace(jd / "audio.wav")


def process_window(job_id: str, jd: Path, info: dict, opts: dict, since: float, n: int) -> float:
    extract_audio(jd)
    sig = signals.compute(jd, info, k=max(6, opts["count"] * 3))
    dur = sig["duration"]
    until = dur - TAIL_GUARD
    fresh = [c for c in sig["candidates"] if c["peak"] >= since and c["end"] <= dur]
    if not fresh:
        log(f"Round {n}: no new candidates yet ({since:.0f}-{until:.0f}s).")
        return max(since, until)
    window_sig = {**sig, "candidates": fresh}
    tr = transcribe.ensure_transcript(jd, [(c["start"], c["end"]) for c in fresh], opts["whisper"],
                                     transcribe.lang_hint(info, opts))
    hints = load_json(jd / "x_hints.json") if (jd / "x_hints.json").exists() else None
    prompt = agent.build_prompt(info, window_sig, tr, "shorts", opts["count"], text_lang(info, opts), False, hints)
    prompt += (f"\n\nCatatan: ini stream yang SEDANG LIVE, ronde {n}. Pilih hanya momen yang benar-benar kuat; "
               f"boleh kurang dari {opts['count']} atau kosong (\"clips\": []) kalau tidak ada yang layak.")
    rdir = jd / f"live_{n:03d}"
    rdir.mkdir(exist_ok=True)
    try:
        edl = agent.run_agent(opts["provider"], prompt, rdir, {job_id: dur}, "shorts", job_id)
    except SystemExit as e:
        log(f"Round {n}: agent picked no clips ({e}).")
        return max(since, until)
    if edl and edl["clips"]:
        build.build(edl, rdir, "shorts", opts["format"], opts)
        render_outputs(rdir, OUT / job_id / "live" / f"ronde_{n:03d}", opts)
    return max(since, until)


def run_live(url: str, opts: dict | None = None, interval: int = 600, max_rounds: int = 0) -> None:
    opts = opts_with_defaults({"count": 2, **(opts or {})})
    info_raw = ingest.probe(url)
    if not info_raw.get("is_live"):
        raise SystemExit("Stream ini tidak sedang live. Pakai `run` untuk VOD.")
    job_id = ingest.make_job_id(info_raw) + "_live"
    jd = JOBS / job_id
    jd.mkdir(parents=True, exist_ok=True)
    info = ingest.save_info(info_raw, url, jd)
    save_json(jd / "options.json", opts)
    proc = start_recording(url, jd, opts["max_height"])
    set_status(jd, "live", f"Merekam live: {info.get('title')} (cek tiap {interval}s)", url=url, title=info.get("title"))
    since, n = 60.0, 0
    try:
        while True:
            deadline = time.time() + interval
            while time.time() < deadline and proc.poll() is None:
                time.sleep(5)
            ended = proc.poll() is not None
            if not ingest.live_file(jd):
                if ended:
                    raise SystemExit(f"Rekaman gagal, cek {jd / 'dl_live.log'}")
                continue
            n += 1
            set_status(jd, "live", f"Round {n}: analyzing from {since:.0f}s...")
            try:
                since = process_window(job_id, jd, info, opts, since, n)
            except Exception as e:  # one bad round must not stop the recording
                log(f"Round {n} failed: {e}")
            if ended or (max_rounds and n >= max_rounds):
                break
    except KeyboardInterrupt:
        log(f"Dihentikan. Rekaman disimpan di {ingest.live_file(jd)}.")
    finally:
        stop_recording(proc)
    set_status(jd, "done", f"Live selesai. Hasil di {OUT / job_id / 'live'}", state="done")
