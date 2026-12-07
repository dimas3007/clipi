"""EDL -> cut clips (FFmpeg CUDA + NVENC, pre-composed to the output frame) -> Remotion props.
Handles single-source and multi-source (compilation) EDLs; every clip carries its own "job"."""
import json
import re
import shutil
import time
from pathlib import Path

from . import agent, captions, ingest, layout
from .common import JOBS, REMOTION_PUBLIC, ROOT, account_lang, campaign_for, default_provider, load_json, log, nvenc_ok, run, save_json
from .transcribe import ensure_transcript, lang_hint

FPS = 30
TRANSITION_FRAMES = 8  # fade between clips in compilation mode (video in Remotion, audio in FFmpeg)
PAD = 4.0              # seconds transcribed around a clip, so boundaries can snap to sentences
AUTO_TARGET = "id"     # translate="auto": captions in other languages (not id/en) become Indonesian
CUDA_DECODABLE = {"h264", "hevc", "vp9", "mpeg2video", "mpeg4"}  # GTX 16xx NVDEC: no AV1


def video_codec(src: Path) -> str:
    res = run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=codec_name",
               "-of", "default=nw=1:nk=1", str(src)], capture=True)
    out = res.stdout.split()  # MPEG-TS repeats the stream under its program
    return out[0] if out else ""


def cut_clip(src: Path, start: float, end: float, out: Path, vfilter: str, gpu: bool | None = None) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    if gpu is None:
        gpu = nvenc_ok()
    venc = ["-c:v", "h264_nvenc", "-preset", "p5", "-rc", "vbr", "-cq", "20", "-b:v", "0"] if gpu \
        else ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20"]
    cmd = ["ffmpeg", "-y", "-loglevel", "error"]
    if gpu and video_codec(src) in CUDA_DECODABLE:
        cmd += ["-hwaccel", "cuda"]
    cmd += ["-ss", f"{start:.2f}", "-i", str(src), "-t", f"{end - start:.2f}",
            "-filter_complex", vfilter, "-map", "[v]", "-map", "0:a?",
            *venc, "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-movflags", "+faststart", str(out)]
    try:
        run(cmd)
    except Exception:
        if not gpu:
            raise
        log("NVENC/CUDA gagal untuk klip ini, ulang pakai CPU (libx264).")
        cut_clip(src, start, end, out, vfilter, gpu=False)


def snap(start: float, end: float, segments: list[dict]) -> tuple[float, float]:
    """Move clip edges to sentence boundaries (within a few seconds) so speech isn't cut mid-word."""
    s2, e2 = start, end
    for seg in segments:
        if seg["start"] <= start < seg["end"] and start - seg["start"] <= 3:
            s2 = seg["start"] - 0.15
            break
    for seg in segments:
        if seg["start"] < end <= seg["end"] and seg["end"] - end <= 3:
            e2 = seg["end"] + 0.3
            break
    return max(0.0, round(s2, 2)), round(e2, 2)


def _segments_in(tr: dict, s: float, e: float) -> list[dict]:
    return [seg for seg in tr["segments"] if seg["end"] > s and seg["start"] < e]


def _words_rel(segs: list[dict], s: float, e: float) -> list[dict]:
    return [
        {"start": round(w["start"] - s, 2), "end": round(w["end"] - s, 2), "word": w["word"]}
        for seg in segs for w in seg.get("words", []) if w["start"] >= s and w["end"] <= e + 0.2
    ]


def _spread(text: str, s0: float, s1: float) -> list[dict]:
    words = text.split()
    if not words:
        return []
    step = max(0.05, (s1 - s0) / len(words))
    return [{"start": round(s0 + i * step, 2), "end": round(s0 + (i + 1) * step, 2), "word": w} for i, w in enumerate(words)]


# On-screen profanity hurts ad suitability on YouTube/TikTok; the audio is left untouched.
PROFANITY = re.compile(
    r"^(anjing|anjg|anjir|njir|anjay|goblok|goblog|bangsat|bajingan|kontol|memek|tolol|babi|asu|jancok|jancuk|"
    r"cok|tai|taik|fuck\w*|shit\w*|bitch\w*|motherfucker|dick|pussy|nigga|bastard)$", re.I)


def censor(word: str) -> str:
    core = re.sub(r"[^\w]", "", word)
    if len(core) < 3 or not PROFANITY.match(core):
        return word
    masked = core[0] + "*" * (len(core) - 2) + core[-1]
    return word.replace(core, masked)


def watermark_for(camp: dict, vertical: bool = True) -> dict | None:
    """Campaign watermark copied to remotion/public/brand/. mode "fullframe": the template is laid over
    the whole frame untouched (its designer chose the position); "auto": margins trimmed, placed in
    the social-UI safe zone. Returns {"src", "mode"} or None."""
    wm = camp.get("watermark")
    if not wm:
        return None
    src = ROOT / wm["file"]
    if not src.exists():
        log(f"Watermark {camp.get('name', '')} belum ada: taruh file di {src}")
        return None
    mode = wm.get("mode", "auto")
    if mode == "fullframe" and not vertical:  # 9:16 template on a 16:9 video: use just the logo, in a corner
        mode = "auto"
    rel = f"brand/{src.stem}_{mode}.png"
    out = REMOTION_PUBLIC / rel
    if mode == "fullframe":
        if not out.exists() or out.stat().st_mtime < src.stat().st_mtime:
            out.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, out)
        return {"src": rel, "mode": mode}
    if not out.exists() or out.stat().st_mtime < src.stat().st_mtime:
        import cv2
        import numpy as np

        img = cv2.imread(str(src), cv2.IMREAD_UNCHANGED)
        if img is not None and img.ndim == 3 and img.shape[2] == 4:
            ys, xs = np.where(img[:, :, 3] > 8)
            if len(xs):
                pad = 6
                img = img[max(0, ys.min() - pad): ys.max() + pad, max(0, xs.min() - pad): xs.max() + pad]
        out.parent.mkdir(parents=True, exist_ok=True)
        cv2.imwrite(str(out), img)
    return {"src": rel, "mode": mode}


def outro_for(camp: dict, vertical: bool = True) -> dict | None:
    """Campaign end card (e.g. the mandatory 3 s template), copied to remotion/public/brand/."""
    rel_src = camp.get("outro")
    if not rel_src:
        return None
    src = ROOT / rel_src
    if not src.exists():
        log(f"Video outro {camp.get('name', '')} belum ada: taruh file di {src}")
        return None
    rel = f"brand/{src.name}"
    out = REMOTION_PUBLIC / rel
    if not out.exists() or out.stat().st_mtime < src.stat().st_mtime:
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, out)
    res = run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height:format=duration",
               "-of", "default=nw=1", str(out)], capture=True)
    vals = dict(line.split("=", 1) for line in res.stdout.split() if "=" in line)
    if vertical != (int(vals.get("height", 1)) > int(vals.get("width", 0))):
        log(f"Outro {camp.get('name', '')} beda orientasi dengan video ini, dilewati.")
        return None
    return {"src": rel, "durationInFrames": max(1, round(float(vals["duration"]) * FPS))}


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")[:40] or "clip"


def _progress(out_dir: Path, message: str) -> None:
    st = out_dir / "status.json"
    cur = load_json(st) if st.exists() else {}
    cur.update({"stage": "cut", "message": message, "state": "running", "updated": time.time()})
    save_json(st, cur)
    log(message)


def build(edl: dict, out_dir: Path, mode: str, fmt: str, opts: dict, on_ready=None) -> list[Path]:
    """edl clips: [{job, start, end, hook, title, ...}]. Writes props_*.json into out_dir.
    Shorts are finished one at a time: each clip's props file is written (and `on_ready(path)` called,
    e.g. to render it) as soon as that clip is cut, while the next one is still being prepared."""
    whisper_model = opts.get("whisper", "medium")
    provider = opts.get("provider") or default_provider()
    translate_to = opts.get("translate")  # e.g. "id"; None = keep original language
    infos, transcripts, facecams = {}, {}, {}
    out_fmt = fmt

    # 1) Transcribe padded clip ranges per job (word timings for captions + boundary snapping).
    by_job: dict[str, list[dict]] = {}
    for c in edl["clips"]:
        by_job.setdefault(c["job"], []).append(c)
    for job, clips in by_job.items():
        jd = JOBS / job
        infos[job] = load_json(jd / "info.json")
        ranges = [(max(0, c["start"] - PAD), c["end"] + PAD) for c in clips]
        # YouTube's ASR beats Whisper on slangy Indonesian over loud game audio, and costs nothing.
        cap = captions.find_caption_file(jd) if opts.get("captions", "auto") != "whisper" else None
        if cap:
            transcripts[job] = captions.load_json3(cap)
        else:
            transcripts[job] = ensure_transcript(jd, ranges, whisper_model, lang_hint(infos[job], opts))
    if fmt == "auto":
        out_fmt = "streamer"  # per-clip fallback to blur when that source has no facecam
    width, height = layout.SIZES[out_fmt]

    # 2) Optional caption translation, one LLM call for all clips.
    plan = []
    for c in edl["clips"]:
        tr = transcripts[c["job"]]
        # Edges set by hand in the editor are kept exactly; agent picks get snapped to sentences.
        s, e = (round(c["start"], 2), round(c["end"], 2)) if c.get("manual") else snap(c["start"], c["end"], tr["segments"])
        segs = _segments_in(tr, s, e)
        plan.append((c, s, e, segs))
    # Per source: "auto" translates only languages the audience can't read (not id/en), e.g. a Hindi
    # stream inside an Indonesian compilation; an explicit code ("id") translates every other language.
    # "auto": per source, into the language of the account it is posted on (Indonesian creators: id,
    # where English stays readable; everyone else: en).
    def target_for(job):
        if translate_to == "auto":
            return account_lang(infos[job])
        return None if translate_to in (None, "", "none") else translate_to
    needs = {}
    for job, tr in transcripts.items():
        tgt, lang = target_for(job), (tr.get("language") or "").split("-")[0]
        keep = {tgt, "en"} if translate_to == "auto" and tgt == "id" else {tgt}
        if tgt and lang and lang not in keep:
            needs[job] = tgt
    translated = {}
    for tgt in sorted(set(needs.values())):
        lines = [seg["text"] for c, _, _, segs in plan if needs.get(c["job"]) == tgt for seg in segs]
        if not lines:
            continue
        log(f"Terjemahkan {len(lines)} baris caption -> {tgt}...")
        it = iter(agent.translate_lines(provider, lines, tgt))
        for idx, (c, _, _, segs) in enumerate(plan):
            if needs.get(c["job"]) == tgt:
                translated[idx] = [next(it) for _ in segs]

    # Facecam for sources already on disk; long/live streams detect it from their first downloaded section.
    if fmt in ("auto", "streamer"):
        for job in by_job:
            full = ingest.downloaded_source(JOBS / job) or ingest.live_file(JOBS / job)
            if full:
                facecams[job] = layout.detect_facecam(full, [(c["start"], c["end"]) for c in by_job[job]],
                                                      JOBS / job / "facecam.json")

    branding = opts.get("branding", "auto")
    camps = [campaign_for(infos[c["job"]].get("channel"), c.get("branding") or branding) for c, *_ in plan]
    # One end card when every clip shares the same campaign (shorts: each clip is its own video).
    outros = {json.dumps(outro_for(cp, height > width)) for cp in camps}
    outro = json.loads(outros.pop()) if len(outros) == 1 else None
    longform = mode != "shorts" and opts.get("style") == "longform"
    montage = mode != "shorts" and opts.get("style") == "montage"
    base = {"fps": FPS, "width": width, "height": height, "mode": mode, "title": edl.get("title", ""),
            "transitionFrames": 3 if montage else TRANSITION_FRAMES, "outro": outro,  # montage: near-hard cuts
            "style": "longform" if longform else ("montage" if montage else ("countdown" if mode != "shorts" else "short"))}
    if longform or montage:
        base.update({"description": edl.get("description", ""), "hashtags": edl.get("hashtags", []),
                     "caption": edl.get("caption", "")})
        camp_tags = {tuple(cp.get("hashtags") or []) for cp in camps}
        if len(camp_tags) == 1 and next(iter(camp_tags)):  # campaign rules fix the hashtags exactly
            base["hashtags"] = list(next(iter(camp_tags)))
    for old in out_dir.glob("props_*.json"):  # `render` must only see the latest build
        old.unlink()

    advanced = opts.get("edit") == "advanced"
    if advanced or any(c.get("effects_abs") or c.get("want_effects") for c in edl["clips"]):
        from . import fx
    props_files, clips = [], []
    for i, (c, s, e, segs) in enumerate(plan, 1):
        job = c["job"]
        jd = JOBS / job
        info = infos[job]
        camp = camps[i - 1]
        # 3) Video: the full download / live recording, or (long streams) just this clip's section.
        full = ingest.downloaded_source(jd) or ingest.live_file(jd)
        if full:
            src, offset = full, 0.0
        else:
            src = None
            for attempt in range(2):  # YouTube hiccups (429, expired URL): retry once, then drop just this clip
                try:
                    src, offset = ingest.download_section(info.get("webpage_url") or info["url"], jd, max(0.0, s - 3),
                                                          e + 3, opts.get("max_height", 1080), bool(info.get("is_live")))
                    break
                except Exception as err:
                    log(f"Download potongan {s:.0f}-{e:.0f} gagal (percobaan {attempt + 1}): {err}")
                    time.sleep(5)
            if src is None:
                log(f"Klip {i} dilewati: sumbernya tidak bisa diunduh.")
                continue
        if fmt in ("auto", "streamer") and job not in facecams:
            facecams[job] = layout.detect_facecam([src], [], jd / "facecam.json")
        cam = None
        if fmt in ("auto", "streamer") or c.get("layout") == "streamer":
            # Per clip first (overlays move during long streams); the stream-wide box is the fallback.
            cam = layout.detect_clip_facecam(src, max(0.0, s - offset), e - offset,
                                             jd / "facecam" / f"{s:.2f}-{e:.2f}.json") or facecams.get(job)
        clip_fmt = "streamer" if out_fmt == "streamer" and cam else ("vertical" if out_fmt == "streamer" else out_fmt)
        wanted = c.get("layout")  # per-clip override from the editor (vertical outputs only)
        if wanted in ("streamer", "vertical", "crop") and height > width:
            clip_fmt = "vertical" if wanted == "streamer" and not cam else wanted
        tag = f"_{cam['x']}x{cam['y']}w{cam['w']}" if clip_fmt == "streamer" and cam else ""  # new crop = new cut
        rel = f"jobs/{job}/clip_{s:.2f}-{e:.2f}_{clip_fmt}{tag}.mp4".replace(".", "_", 2)
        out = REMOTION_PUBLIC / rel
        if not out.exists():
            _progress(out_dir, f"Trimming clip {i}/{len(plan)}: {c.get('title') or c.get('hook') or ''}")
            cut_clip(src, s - offset, e - offset, out, layout.filter_for(clip_fmt, src, cam))
        if c.get("words_abs"):  # subtitle text edited in the editor (absolute source seconds)
            words = [{"start": round(w["start"] - s, 2), "end": round(w["end"] - s, 2), "word": w["word"]}
                     for w in c["words_abs"] if s - 0.05 <= w["start"] <= e]
        elif i - 1 in translated:
            words = []
            for seg, text in zip(segs, translated[i - 1]):
                words += _spread(text, max(seg["start"], s) - s, min(seg["end"], e) - s)
        else:
            words = _words_rel(segs, s, e)
        if opts.get("censor", True):
            words = [{**w, "word": censor(w["word"])} for w in words]
        prev_chapter = plan[i - 2][0].get("chapter") if i > 1 else None
        clip = {
            "src": rel,
            "durationInFrames": max(1, round((e - s) * FPS)),
            # Long-form: the big hook only opens the video; each new chapter gets a lower-third instead.
            "hook": c.get("hook", "") if not (longform or montage) or i == 1 else "",
            "chapter": c.get("chapter") or None,
            "showChapter": bool(longform and c.get("chapter") and c.get("chapter") != prev_chapter),
            "chapterNo": len(dict.fromkeys(pc.get("chapter") for pc, *_ in plan[:i] if pc.get("chapter"))) or None,
            "title": c.get("title", ""),
            "credit": info.get("channel") or info.get("uploader") or "",
            "layout": clip_fmt,
            "words": words,
            "watermark": watermark_for(camp, height > width),
            "hideCredit": bool(camp.get("hide_credit")),
            "meta": {
                "job": job, "start": s, "end": e, "source_url": info.get("webpage_url") or info.get("url"),
                "title": c.get("title", ""), "description": c.get("description", ""), "caption": c.get("caption", ""),
                "hashtags": camp.get("hashtags") or c.get("hashtags", []),
                "reason": c.get("reason", ""), "score": c.get("score"),
                "edl_index": i - 1, "edited_words": bool(c.get("words_abs")),
                "branding": camp.get("name") or "",
            },
        }
        # Advanced edit: SFX / memes / zoom / shake, planned once per clip and stored in the EDL with
        # absolute source times (stable across re-cuts and editable in the UI).
        if c.get("effects_abs") is not None or advanced or c.get("want_effects"):
            if c.get("effects_abs") is None:
                c.pop("want_effects", None)
                lang = "Indonesia" if account_lang(info) == "id" else "English"
                _progress(out_dir, f"Effects agent, clip {i}/{len(plan)}...")
                c["effects_abs"] = [{**fx_e, "t": round(fx_e["t"] + s, 2)} for fx_e in fx.plan(provider, clip, lang)]
                save_json(out_dir / "edl.json", edl)
            rel_fx = [{**fx_e, "t": round(fx_e["t"] - s, 2)} for fx_e in c["effects_abs"] or [] if s <= fx_e["t"] < e]
            clip["effects"] = fx.materialize(rel_fx)
        clips.append(clip)
        if mode == "shorts":
            p = out_dir / f"props_short_{i:02d}_{_slug(clip['title'] or clip['hook'])}.json"
            save_json(p, {**base, "clips": [{**clip, "rank": None}]})
            props_files.append(p)
            _progress(out_dir, f"Clip {i}/{len(plan)} ready: open it in the editor")
            if on_ready:
                on_ready(p)

    if mode != "shorts":
        n = len(clips)
        ranked = [{**cl, "rank": None if longform or montage else n - k} for k, cl in enumerate(clips)]  # countdown: #N ... #1
        kind = "longform" if longform else ("montage" if montage else "compilation")
        p = out_dir / f"props_{kind}_{_slug(edl.get('title', 'kompilasi'))}.json"
        save_json(p, {**base, "clips": ranked})
        props_files.append(p)
        if on_ready:
            on_ready(p)
    return props_files
