"""Job orchestration shared by the CLI, the web API and the MCP server.

Single source:  analyze(url) -> pick(job) -> prepare(job) -> render
Compilation:    compile_sources(urls|job_ids, query) -> director agent -> prepare -> render
Every stage writes status.json so the UI can show progress.
"""
import re
import subprocess
import threading
import time
from pathlib import Path

from . import agent, build, captions, ingest, render, signals, transcribe
from .common import JOBS, OUT, ROOT, account_lang, default_provider, load_json, log, save_json

COMPILATIONS = ROOT / "compilations"
FULL_TRANSCRIPT_MAX_SEC = 45 * 60

LONGFORM_MIN_MINUTES = 10  # long YouTube videos: at least 10 minutes (mid-roll ads, watch time)

DEFAULTS = {
    "mode": "shorts",          # shorts | compilation
    "count": "auto",           # auto = every strong moment (no fixed number) | a number
    "format": "auto",          # auto (facecam if found) | streamer | vertical | crop | horizontal
    "provider": None,          # claude | gemini | manual (default: CLIPPER_PROVIDER in .env, else claude)
    "lang": "auto",            # hook/title/caption language: auto = Indonesia for ID creators, else English
    "src_lang": None,          # Whisper language hint
    "whisper": "medium",
    "encoder": "nvenc",        # falls back to x264 (CPU) when there is no NVIDIA GPU
    "max_height": 1080,
    "translate": "auto",       # auto: into the posting account's language (ID creators: id, others: en) | id | en | none
    "chat": True,
    "captions": "auto",        # auto: YouTube auto-captions when present, else Whisper | asr | whisper
    "thumbnail": True,
    "censor": True,            # mask profanity in on-screen captions
    "video": "auto",           # auto: full download up to 2 h, else only clip sections | full | sections
    "edit": "simple",          # simple | advanced (agent adds SFX, meme images/GIFs, zoom, shake)
    "branding": "auto",        # auto (preset matching the channel) | none | a preset id from config/campaigns.json
    "style": "countdown",      # compilations: countdown (ranked) | montage (one short of quick cuts) | longform (16:9, chapters)
    "target_minutes": 12,      # longform: rough total length (never under LONGFORM_MIN_MINUTES)
    "target_seconds": 60,      # montage: rough total length
    "focus": "best",           # compilations: best | first (start of each stream) | topic (transcript mentions the topic)
}

_video_procs: dict[str, subprocess.Popen] = {}
_lock = threading.Lock()


def opts_with_defaults(opts: dict | None) -> dict:
    o = {**DEFAULTS, **{k: v for k, v in (opts or {}).items() if v is not None}}
    o["provider"] = o.get("provider") or default_provider()
    return o


def set_status(target: Path, stage: str, message: str = "", state: str = "running", **extra) -> None:
    path = target / "status.json"
    cur = load_json(path) if path.exists() else {}
    cur.update({"stage": stage, "message": message, "state": state, "updated": time.time(), **extra})
    save_json(path, cur)
    if message:
        log(message)


def job_dir(job_id: str) -> Path:
    return JOBS / job_id


# ---------------------------------------------------------------- single source

def analyze(url: str, opts: dict | None = None) -> str:
    """Metadata + background video download + captions/audio/chat + signals + context transcript."""
    opts = opts_with_defaults(opts)
    info = ingest.probe(url)
    job_id = ingest.make_job_id(info)
    jd = job_dir(job_id)
    jd.mkdir(parents=True, exist_ok=True)
    save_json(jd / "options.json", opts)
    set_status(jd, "metadata", f"Job {job_id}: {info.get('title')}", url=url, title=info.get("title"))
    if info.get("is_live"):
        log("Stream masih LIVE: analisis semua yang sudah tayang lewat DVR (bagian berikutnya: perintah `live`).")
    info = ingest.save_info(info, url, jd)

    if ingest.video_mode(info, opts) == "full":
        with _lock:
            proc = ingest.start_video_download(url, jd, opts["max_height"])
            if proc:
                _video_procs[job_id] = proc
    else:
        log("Stream panjang: video hanya diunduh di bagian klip terpilih.")

    set_status(jd, "download_light", "Fetching audio, captions, and chat...")
    ingest.fetch_light(url, info, jd, chat=opts["chat"])

    set_status(jd, "signals", "Computing signals...")
    sig = signals.compute(jd, info)

    set_status(jd, "transcript", "Preparing transcript for the agent...")
    tr, _ = context_transcript(jd, sig, opts)
    sig = add_quote_candidates(jd, sig, tr, opts["provider"])
    set_status(jd, "analyzed", f"Analysis done: {len(sig['candidates'])} candidates.", state="ready",
               candidates=len(sig["candidates"]))
    return job_id


def context_transcript(jd: Path, sig: dict, opts: dict) -> tuple[dict, bool]:
    """Transcript the agent reads. YouTube ASR if available (instant, whole video), else Whisper.
    Returns (transcript, is_full)."""
    ctx = jd / "context.json"
    if ctx.exists():
        data = load_json(ctx)
        return data, data.get("full", False)
    cap = captions.find_caption_file(jd)
    if cap:
        data = captions.load_json3(cap)
        data["full"] = True
    else:
        dur = sig["duration"]
        full = dur <= FULL_TRANSCRIPT_MAX_SEC
        ranges = [(0, dur)] if full else [(c["start"], c["end"]) for c in sig["candidates"]]
        info = load_json(jd / "info.json")
        data = {**transcribe.ensure_transcript(jd, ranges, opts["whisper"], transcribe.lang_hint(info, opts)),
                "full": full,
                "source": "whisper"}
    save_json(ctx, data)
    return data, data["full"]


def pick(job_id: str, opts: dict | None = None, repick: bool = False) -> dict | None:
    jd = job_dir(job_id)
    opts = opts_with_defaults({**(load_json(jd / "options.json") if (jd / "options.json").exists() else {}),
                               **(opts or {})})
    info, sig = load_json(jd / "info.json"), load_json(jd / "signals.json")
    edl_path = jd / "edl.json"
    if edl_path.exists() and not repick:
        return agent.validate(load_json(edl_path), {job_id: sig["duration"]}, opts["mode"], job_id)
    tr, full = context_transcript(jd, sig, opts)
    sig = add_quote_candidates(jd, sig, tr, opts["provider"])
    # A 4-hour ASR transcript is too long to inline; only candidate windows are shown then.
    inline_full = full and sig["duration"] <= FULL_TRANSCRIPT_MAX_SEC
    hints = load_json(jd / "x_hints.json") if (jd / "x_hints.json").exists() else None
    prompt = agent.build_prompt({**info, "_branding": opts.get("branding")}, sig, tr, opts["mode"], opts["count"],
                                text_lang(info, opts), inline_full, hints)
    set_status(jd, "agent", f"Agent ({opts['provider']}) is picking moments...")
    edl = agent.run_agent(opts["provider"], prompt, jd, {job_id: sig["duration"]}, opts["mode"], job_id)
    if edl and opts["count"] == "auto" and opts["mode"] == "shorts":
        # Quality over quantity: drop weak picks, but always keep the best one.
        strong = [c for c in edl["clips"] if float(c.get("score") or 0) >= 6.5]
        edl["clips"] = strong or edl["clips"][:1]
        save_json(jd / "edl.json", edl)
    if edl is None:
        set_status(jd, "agent", "Waiting for edl.json (manual provider).", state="waiting")
        return None
    set_status(jd, "picked", f"{len(edl['clips'])} clips picked.", state="ready")
    return edl


def text_lang(info: dict, opts: dict) -> str:
    if opts.get("lang") not in (None, "", "auto"):
        return opts["lang"]
    return "Indonesia" if account_lang(info) == "id" else "English"


def ensure_video(job_id: str) -> Path | None:
    jd = job_dir(job_id)
    src = ingest.downloaded_source(jd)
    if src:
        return src
    opts = opts_with_defaults(load_json(jd / "options.json") if (jd / "options.json").exists() else {})
    if ingest.video_mode(load_json(jd / "info.json"), opts) == "sections" or ingest.live_file(jd):
        return None  # build downloads only the clip ranges (or cuts from the live recording)
    # A download may be running in another process (CLI vs UI server): wait for it instead of
    # starting a second one, as long as its files keep changing.
    set_status(jd, "waiting_video", "Waiting for full video download...")
    while True:
        partial = [p for p in jd.glob("source.*") if p.suffix not in (".json3", ".json") and "live_chat" not in p.name]
        if ingest.downloaded_source(jd):
            set_status(jd, "video_ready", "Source video ready.", state="ready")
            return ingest.downloaded_source(jd)
        if not partial or time.time() - max(p.stat().st_mtime for p in partial) > 120 or job_id in _video_procs:
            break
        time.sleep(5)
    with _lock:
        proc = _video_procs.get(job_id)
        if proc is None:
            info = load_json(jd / "info.json")
            opts = opts_with_defaults(load_json(jd / "options.json") if (jd / "options.json").exists() else {})
            proc = ingest.start_video_download(info["url"], jd, opts["max_height"])
            if proc:
                _video_procs[job_id] = proc
    set_status(jd, "waiting_video", "Waiting for full video download...")
    src = ingest.wait_video(proc, jd)
    set_status(jd, "video_ready", "Source video ready.", state="ready")
    return src


def save_edl(job_id: str, edl: dict) -> dict:
    """Used by UI/MCP after manual edits (trim, hook text, remove clips)."""
    jd = job_dir(job_id)
    sig = load_json(jd / "signals.json")
    opts = opts_with_defaults(load_json(jd / "options.json"))
    edl = agent.validate(edl, {job_id: sig["duration"]}, opts["mode"], job_id)
    save_json(jd / "edl.json", edl)
    return edl


def prepare(job_id: str, opts: dict | None = None, on_ready=None) -> list[Path]:
    jd = job_dir(job_id)
    opts = opts_with_defaults({**load_json(jd / "options.json"), **(opts or {})})
    edl = pick(job_id, opts)
    if edl is None:
        raise SystemExit("Belum ada edl.json.")
    ensure_video(job_id)
    set_status(jd, "cut", "Trimming clips (GPU) and preparing captions...")
    props = build.build(edl, jd, opts["mode"], opts["format"], opts, on_ready=on_ready)
    set_status(jd, "prepared", f"{len(props)} props ready for preview/render.", state="ready")
    return props


def render_one(target: Path, out_dir: Path, opts: dict, p: Path, label: str = "") -> Path:
    name = p.stem.replace("props_", "")
    out = out_dir / f"{name}.mp4"
    set_status(target, "render", f"Rendering {label}{name}")
    render.render(p, out, opts["encoder"])
    if opts.get("thumbnail"):
        try:
            render.thumbnail(p, out.with_suffix(".jpg"))
        except Exception as e:  # thumbnail is a bonus, never fail the render for it
            log(f"Thumbnail gagal: {e}")
    return out


def render_outputs(target: Path, out_dir: Path, opts: dict, only: list[str] | None = None) -> list[Path]:
    props = sorted(target.glob("props_*.json"))
    if only:
        props = [p for p in props if p.stem in only or p.name in only]
    outs = [render_one(target, out_dir, opts, p, f"{i}/{len(props)}: ") for i, p in enumerate(props, 1)]
    set_status(target, "done", f"Done: {len(outs)} videos in {out_dir}", state="done",
               outputs=[str(o) for o in outs])
    return outs


def run_all(url: str, opts: dict | None = None, repick: bool = False, no_render: bool = False) -> list[Path]:
    opts = opts_with_defaults(opts)
    job_id = analyze(url, opts)
    edl = pick(job_id, opts, repick=repick)
    if edl is None:
        return []
    for i, c in enumerate(edl["clips"], 1):
        log(f"  {i}. {c['start']:.0f}-{c['end']:.0f}s skor={c.get('score')} | {c.get('hook')}")
    if no_render:
        prepare(job_id, opts)
        return []
    # Render each clip as soon as it is cut: clip 1 is finished while clip 2 is still being prepared.
    jd, outs = job_dir(job_id), []
    prepare(job_id, opts, on_ready=lambda p: outs.append(render_one(jd, OUT / job_id, opts, p, f"{len(outs) + 1}: ")))
    set_status(jd, "done", f"Done: {len(outs)} videos in {OUT / job_id}", state="done", outputs=[str(o) for o in outs])
    return outs


# ---------------------------------------------------------------- multi-source compilation

def topic_candidates(transcript: dict, keywords: list[str], duration: float, k: int = 20) -> list[dict]:
    """Windows where the transcript mentions the topic (e.g. GTA 6 features), scored by keyword hits."""
    kws = [w.lower() for w in keywords if w]
    hits = []
    for seg in transcript.get("segments", []):
        text = f" {seg['text'].lower()} "
        n = sum(text.count(w) for w in kws)
        if n:
            hits.append((seg["start"], seg["end"], n))
    windows = []
    for a, b, n in sorted(hits):
        if windows and a - windows[-1]["end"] < 40:
            w = windows[-1]
            w["end"], w["hits"] = max(w["end"], b), w["hits"] + n
        else:
            windows.append({"start": a, "end": b, "hits": n})
    cands = []
    for w in sorted(windows, key=lambda w: -w["hits"])[:k]:
        s, e = max(0.0, w["start"] - 20), min(duration, max(w["end"] + 25, w["start"] + 45))
        cands.append({"peak": w["start"], "start": round(s, 2), "end": round(e, 2), "score": float(w["hits"]),
                      "signals": {"topik": float(w["hits"])}, "chat": {}})
    return sorted(cands, key=lambda c: c["start"])


# Heartfelt talk: inspirational/motivational, sad, touching. These moments are calm, so loudness and chat spikes miss them; the
# transcript is the only reliable signal.
QUOTE_KEYWORDS = [
    # Indonesia
    "jangan pernah", "jangan menyerah", "pantang menyerah", "jangan nyerah", "kerja keras", "usaha", "berjuang",
    "perjuangan", "mimpi", "impian", "cita-cita", "bersyukur", "syukuri", "proses", "hidup itu", "hidup ini",
    "pelajaran", "percaya sama diri", "percaya diri", "sukses", "gagal", "kegagalan", "bangkit", "semangat",
    "kalian pasti bisa", "kalian bisa", "orang tua", "ibu kalian", "jangan takut", "intinya", "yang penting",
    "nikmatin", "sabar", "doa", "ikhlas", "rezeki", "masa depan", "hargai",
    "sedih", "nangis", "menangis", "terharu", "sedih banget", "air mata", "makasih banyak", "terima kasih banyak",
    "kangen", "rindu", "maafin", "minta maaf", "meninggal", "almarhum", "kehilangan", "pergi selamanya",
    "berat banget", "capek", "sendirian", "keluarga", "sayang kalian", "makasih kalian", "dari nol", "dulu gua",
    # English
    "never give up", "don't give up", "keep going", "hard work", "work hard", "dream", "believe in yourself",
    "believe in", "grateful", "blessed", "never stop", "you can do it", "proud of", "the lesson", "life is",
    "your parents", "be yourself", "stay humble", "chase your", "keep pushing", "don't quit", "success",
    "sad", "crying", "cry", "tears", "emotional", "thank you so much", "love you guys", "i love y'all", "miss you",
    "passed away", "rest in peace", "my mom", "my dad", "my family", "i'm sorry", "means a lot", "from nothing",
]

# Amazed reactions (graphics, details, scenery). Often a quiet "wow, look at this", so loudness misses many.
REACTION_KEYWORDS = [
    "keren banget", "bagus banget", "gila sih", "gila banget", "cantik banget", "indah banget", "detail banget",
    "detailnya", "realistis", "kayak nyata", "kayak asli", "grafiknya", "grafik", "lihat ini", "lihat tuh", "liat tuh",
    "liat ini", "masya allah", "masyaallah", "ya ampun", "merinding", "sumpah keren", "gak nyangka", "nggak nyangka",
    "wow", "wah gila", "cakep", "mantap banget",
    "look at this", "look at that", "beautiful", "gorgeous", "insane", "no way", "oh my god", "the details",
    "so realistic", "it looks real", "graphics", "unbelievable", "this is crazy", "holy", "chills", "goosebumps",
]


def add_quote_candidates(jd: Path, sig: dict, transcript: dict, provider: str | None = None) -> dict:
    """Append heartfelt (inspiring / sad / touching) and amazed-reaction candidates (signals.quote) to signals.json once per job.
    Keywords find rough windows; an LLM keeps only the real ones (keywords alone catch "dream house" in-game)."""
    if sig.get("quotes_added") or not transcript.get("segments"):
        return sig
    from . import scan
    provider = provider or default_provider()
    dur = sig["duration"]
    k = int(min(10, max(3, dur / 1800)))
    windows = [c for c in topic_candidates(transcript, QUOTE_KEYWORDS, dur, k * 3) if c["score"] >= 2]
    for c in sorted(topic_candidates(transcript, REACTION_KEYWORDS, dur, k * 3), key=lambda c: -c["score"]):
        if c["score"] >= 3 and not any(c["start"] < w["end"] and c["end"] > w["start"] for w in windows):
            windows.append(c)
    windows.sort(key=lambda c: c["start"])
    try:
        checked = scan.quote_check(load_json(jd / "info.json"), transcript, windows, provider)
    except Exception as e:  # retried on the next analyze/pick
        log(f"Cek kata-kata inspiratif gagal: {e}")
        return sig
    added = []
    for c in sorted(checked, key=lambda c: -c["score"]):
        if len(added) >= k * 2:
            break
        if not any(c["start"] < x["end"] and c["end"] > x["start"] for x in added):
            added.append(c)
    sig["candidates"] = sorted(sig["candidates"] + added, key=lambda c: c["start"])
    sig["quotes_added"] = True
    save_json(jd / "signals.json", sig)
    if added:
        log(f"Momen emosional/reaksi kagum: {len(added)} kandidat tambahan.")
    return sig


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:50] or "kompilasi"


def compile_sources(sources: list[str], query: str, opts: dict | None = None, no_render: bool = False,
                    repick: bool = False) -> list[Path]:
    raw_edit = (opts or {}).get("edit")
    """sources: URLs or existing job ids. Analyzes each (in sequence; downloads overlap), then one
    director agent call picks and orders clips across all of them."""
    opts = opts_with_defaults({**(opts or {}), "mode": "compilation"})
    longform = opts.get("style") == "longform"
    montage = opts.get("style") == "montage"
    if raw_edit is None and opts.get("style") in ("montage", "countdown"):
        opts["edit"] = "advanced"  # short compilations get SFX / memes / zoom unless asked otherwise
    if longform:
        opts["target_minutes"] = max(LONGFORM_MIN_MINUTES, float(opts.get("target_minutes") or 12))
    agent_mode = "longform" if longform else ("montage" if montage else "compilation")
    if longform and opts.get("format") in (None, "auto"):
        opts["format"] = "horizontal"
    cdir = COMPILATIONS / slugify(query)
    cdir.mkdir(parents=True, exist_ok=True)
    save_json(cdir / "options.json", {**opts, "query": query, "sources": sources})
    job_ids = []
    for i, s in enumerate(sources, 1):
        set_status(cdir, "analyze", f"Analyzing source {i}/{len(sources)}: {s}")
        try:
            job_ids.append(s if (JOBS / s / "signals.json").exists() else analyze(s, {**opts, "mode": "compilation"}))
        except (SystemExit, Exception) as e:
            log(f"Sumber dilewati ({s}): {e}")
    if not job_ids:
        set_status(cdir, "error", "No sources were analyzed successfully.", state="error")
        raise SystemExit("No sources were analyzed successfully.")

    edl_path = cdir / "edl.json"
    durations = {j: load_json(JOBS / j / "signals.json")["duration"] for j in job_ids}
    if edl_path.exists() and not repick:
        edl = agent.validate(load_json(edl_path), durations, "manual" if opts.get("manual_edl") else agent_mode)
    else:
        srcs = []
        keywords = (agent.topic_keywords(opts["provider"], opts.get("topic_query") or query)
                    if opts.get("focus") == "topic" else [])
        if keywords:
            log(f"Kata kunci topik: {', '.join(keywords[:40])}")
        per_source = 30 if (longform or montage) and len(job_ids) == 1 else (20 if longform or montage else 12)
        for j in job_ids:
            jd = JOBS / j
            if opts.get("focus") == "first":
                # First-reaction compilation: candidates only from the start of each stream (game launch).
                limit = float(opts.get("first_minutes", 75)) * 60
                sig = signals.compute(jd, load_json(jd / "info.json"), k=per_source, window=(60, limit), save=False)
                tr, full = context_transcript(jd, load_json(jd / "signals.json"), opts)
                if not full:  # Whisper-only sources: transcribe these early windows too
                    tr = transcribe.ensure_transcript(jd, [(c["start"], c["end"]) for c in sig["candidates"]],
                                                      opts["whisper"], transcribe.lang_hint(load_json(jd / "info.json"), opts))
            elif keywords:
                sig = load_json(jd / "signals.json")
                tr, full = context_transcript(jd, sig, opts)
                found = topic_candidates(tr, keywords, sig["duration"], per_source)
                if not found:
                    log(f"Sumber {j}: topik tidak disebut di transkrip, pakai momen terkuat.")
                    found = sorted(sorted(sig["candidates"], key=lambda c: -c["score"])[:per_source // 2],
                                   key=lambda c: c["start"])
                sig = {**sig, "candidates": found}
            else:
                sig = load_json(jd / "signals.json")
                # Fewer candidates per source keeps the director prompt focused.
                sig = {**sig, "candidates": sorted(sig["candidates"], key=lambda c: -c["score"])[:per_source]}
                sig["candidates"].sort(key=lambda c: c["start"])
                tr, _ = context_transcript(jd, sig, opts)
            info_j = load_json(jd / "info.json")
            if (montage or longform) and opts.get("focus") != "first":
                # Read the whole transcript for the theme instead of trusting loudness alone.
                tr_full, full_ok = context_transcript(jd, load_json(jd / "signals.json"), opts)
                if full_ok:
                    from . import scan
                    marks = scan.comment_marks(jd, info_j.get("webpage_url") or info_j.get("url") or "")
                    scanned = scan.deep_scan(jd, info_j, tr_full, query, opts.get("instruction") or "",
                                             opts["provider"], marks)
                    sig = {**sig, "candidates": scan.merge_candidates(scanned, sig["candidates"], per_source)}
                    for c in sig["candidates"]:
                        c["comments"] = scan.comments_near(marks, c["start"], c["end"])
                    tr = tr_full
            srcs.append({"job": j, "info": info_j, "signals": sig, "transcript": tr})
        # Compilation language follows its sources: all Indonesian creators -> Indonesia, else English.
        langs = {text_lang(s["info"], opts) for s in srcs}
        lang = langs.pop() if len(langs) == 1 else "English"
        if montage:
            prompt = agent.build_montage_prompt(srcs, query, lang, float(opts.get("target_seconds") or 60),
                                                opts.get("focus"))
            set_status(cdir, "agent", f"Editor agent is cutting a ~{opts.get('target_seconds')} s montage "
                                      f"from {len(job_ids)} source(s)...")
        elif longform:
            prompt = agent.build_longform_prompt(srcs, query, lang, float(opts.get("target_minutes") or 10),
                                                 opts.get("focus"))
            set_status(cdir, "agent", f"Editor agent is building a ~{opts.get('target_minutes')} min video "
                                      f"from {len(job_ids)} source(s)...")
        else:
            prompt = agent.build_director_prompt(srcs, query, opts["count"], lang, opts.get("focus"))
            set_status(cdir, "agent", f"Director agent is picking {opts['count']} clips from {len(job_ids)} sources...")
        if opts.get("instruction"):  # agent mode: the user's own words outrank the generic rules
            prompt += "\n\nPERMINTAAN USER (WAJIB DIIKUTI, prioritas utama):\n" + opts["instruction"] + "\n"
        edl = agent.run_agent(opts["provider"], prompt, cdir, durations, agent_mode)
        target = (float(opts.get("target_seconds") or 60) if montage
                  else float(opts.get("target_minutes") or 10) * 60 if longform else 0)
        got = sum(c["end"] - c["start"] for c in edl["clips"]) if edl else 0
        short_long = longform and got < LONGFORM_MIN_MINUTES * 60
        if edl is not None and target and (got < 0.6 * target or short_long):
            # Too short (agent stopped early or wrote broken times): one retry with feedback.
            log(f"Hasil agent {got:.0f} dtk, target {target:.0f} dtk: minta ulang.")
            set_status(cdir, "agent", f"Result was only {got:.0f}s of ~{target:.0f}s, asking the agent again...")
            retry = (prompt + f"\n\nCATATAN: jawaban sebelumnya hanya {got:.0f} detik dari target {target:.0f} detik "
                     f"(klip valid: {len(edl['clips'])}). Tambah klip sampai total mendekati target. Pastikan setiap "
                     "end lebih besar dari start dan masih di dalam durasi sumber.\n")
            edl2 = agent.run_agent(opts["provider"], retry, cdir, durations, agent_mode)
            if edl2 and sum(c["end"] - c["start"] for c in edl2["clips"]) > got:
                edl = edl2
            else:
                save_json(edl_path, edl)
        if edl is None:
            set_status(cdir, "agent", "Waiting for edl.json (manual provider).", state="waiting")
            return []
    for j in {c["job"] for c in edl["clips"]}:
        ensure_video(j)
    set_status(cdir, "cut", "Trimming clips from all sources...")
    build.build(edl, cdir, "compilation", opts["format"], opts)
    set_status(cdir, "prepared", "Compilation props ready.", state="ready")
    if no_render:
        return []
    return render_outputs(cdir, OUT / "compilations" / cdir.name, opts)


_orient: dict[str, bool] = {}


def _is_vertical(mp4: Path, kind: str) -> bool:
    """Orientation from the thumbnail (cached); shorts/montages are always vertical."""
    if kind in ("short", "montage"):
        return True
    key = str(mp4)
    if key not in _orient:
        jpg = mp4.with_suffix(".jpg")
        import cv2
        img = cv2.imread(str(jpg)) if jpg.exists() else None
        _orient[key] = bool(img is not None and img.shape[0] > img.shape[1])
    return _orient[key]


def library() -> list[dict]:
    """Every finished video across projects (newest first), with what it is and where it came from."""
    items = []
    if not OUT.exists():
        return items
    for mp4 in OUT.rglob("*.mp4"):
        rel = mp4.relative_to(OUT)
        parts = rel.parts
        comp = parts[0] == "compilations"
        project = parts[1] if comp else parts[0]
        if not comp and not (JOBS / project).exists():
            continue
        meta = load_json(mp4.with_suffix(".json")) if mp4.with_suffix(".json").exists() else {}
        name = mp4.stem
        kind = ("longform" if name.startswith("longform_") else "montage" if name.startswith("montage_")
                else "countdown" if name.startswith("compilation_") else "short")
        clips = meta.get("clips") or []
        channels = list(dict.fromkeys(c.get("job", "") for c in clips))
        langs = set()
        for j in channels:
            info_p = JOBS / j / "info.json"
            if info_p.exists():
                langs.add(account_lang(load_json(info_p)))
        st = mp4.stat()
        items.append({
            "name": name, "kind": kind, "project": project, "project_kind": "compilation" if comp else "job",
            "video": "/out/" + rel.as_posix(),
            "thumb": "/out/" + rel.with_suffix(".jpg").as_posix() if mp4.with_suffix(".jpg").exists() else None,
            "txt": "/out/" + rel.with_suffix(".txt").as_posix() if mp4.with_suffix(".txt").exists() else None,
            "title": meta.get("title") or name, "caption": meta.get("caption"),
            "credits": [c.split(":")[0] for c in meta.get("credits", [])],
            "region": "id" if langs == {"id"} else ("global" if langs else "unknown"),
            "vertical": _is_vertical(mp4, kind),
            "size": st.st_size, "mtime": st.st_mtime,
        })
    return sorted(items, key=lambda x: -x["mtime"])


def list_jobs() -> list[dict]:
    out = []
    for base, kind in ((JOBS, "job"), (COMPILATIONS, "compilation")):
        if not base.exists():
            continue
        for d in base.iterdir():
            st = d / "status.json"
            if not d.is_dir() or not st.exists():
                continue
            info = load_json(d / "info.json") if (d / "info.json").exists() else {}
            edl = load_json(d / "edl.json") if (d / "edl.json").exists() else {}
            ext = (info.get("extractor_key") or "").lower()
            if kind == "compilation":
                source = "compilation"
            elif d.name.endswith("_live") or info.get("is_live"):
                source = "live"
            elif ext.startswith("youtube") and ((info.get("duration") or 0) > 1800 or info.get("was_live")):
                source = "stream"
            else:
                source = "clip"  # Twitch clips, X videos, short YouTube videos
            props = sorted(d.glob("props_*.json"))
            preview = None
            if props:
                try:
                    preview = "/" + load_json(props[0])["clips"][0]["src"]
                except (KeyError, IndexError, ValueError):
                    pass
            extra = {}
            if kind == "compilation":
                o = load_json(d / "options.json") if (d / "options.json").exists() else {}
                extra = {"style": o.get("style") or "countdown", "query": o.get("query"),
                         "sources": [str(x) for x in o.get("sources") or []],
                         "video_title": edl.get("title")}
            # Region for the Indonesia / International filter: the posting account's language.
            if kind == "compilation":
                langs = set()
                for sid in extra.get("sources", []):
                    ip = JOBS / sid / "info.json"
                    if ip.exists():
                        langs.add(account_lang(load_json(ip)))
                if not langs and o.get("lang"):
                    langs = {"id" if str(o["lang"]).lower().startswith("indo") else "en"}
                extra["region"] = "id" if langs == {"id"} else ("global" if langs else "unknown")
            else:
                extra["region"] = ("id" if account_lang(info) == "id" else "global") if info else "unknown"
            out_dir = OUT / ("compilations/" + d.name if kind == "compilation" else d.name)
            extra["videos"] = len(list(out_dir.rglob("*.mp4"))) if out_dir.exists() else 0
            out.append({"id": d.name, "kind": kind, "source": source, **extra,
                        "title": (extra.get("query") if kind == "compilation" else None)
                        or info.get("title") or edl.get("title") or d.name,
                        "channel": info.get("channel"), "duration": info.get("duration"),
                        "source_id": info.get("id"), "extractor": info.get("extractor_key"),
                        "thumbnail": info.get("thumbnail"), "preview": preview,
                        "clips": len(edl.get("clips", [])), **load_json(st)})
    return sorted(out, key=lambda x: -x.get("updated", 0))
