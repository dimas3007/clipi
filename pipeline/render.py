"""Render a Remotion props file locally.

encoder=nvenc: Remotion writes a JPEG frame sequence + WAV, then FFmpeg encodes with h264_nvenc (GPU).
encoder=x264 : Remotion renders the MP4 itself (CPU encoder).
Chrome uses the GPU for drawing via --gl=angle in both modes."""
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from .common import REMOTION, REMOTION_PUBLIC, TMP, fmt_ts, load_json, log, nvenc_ok, run, save_json

NPX = "npx.cmd" if sys.platform == "win32" else "npx"


def _rel(path) -> str:
    """Path for the Remotion CLI (cwd = remotion/): relative when possible, absolute across drives."""
    try:
        return os.path.relpath(path, REMOTION)
    except ValueError:  # e.g. scratch on E: while the project is on F:
        return str(Path(path).resolve())


STAGE = REMOTION.parent / ".stage"  # same drive as remotion/public, so hardlinks work


def _public_files(p: dict) -> set[str]:
    files = set()
    for c in p.get("clips", []):
        files.add(c["src"])
        if (c.get("watermark") or {}).get("src"):
            files.add(c["watermark"]["src"])
        files.update(e["src"] for e in c.get("effects") or [] if e.get("src"))
    if (p.get("outro") or {}).get("src"):
        files.add(p["outro"]["src"])
    if p.get("image"):
        files.add(p["image"])
    return files


def staged_public(p: dict, name: str) -> Path:
    """A tiny public dir with only the files this render uses. Remotion copies its whole public dir into
    every bundle; remotion/public holds every clip of every project (GBs), which made each render start
    with minutes of copying. Hardlinks make staging instant and use no extra space."""
    d = STAGE / name
    if d.exists():
        shutil.rmtree(d)
    for rel in _public_files(p):
        src, dst = REMOTION_PUBLIC / rel, d / rel
        if not src.exists():
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.link(src, dst)
        except OSError:
            shutil.copy2(src, dst)
    d.mkdir(parents=True, exist_ok=True)
    return d


def _remotion(args: list, props: Path, concurrency: int | None) -> None:
    rel_props = _rel(props).replace("\\", "/")
    public = staged_public(load_json(props), props.stem)
    cmd = [NPX, "remotion", "render", "src/index.ts", "Main", *args,
           f"--props={rel_props}", f"--public-dir={public.resolve()}", "--gl=angle", "--log=warn", "--timeout=120000"]
    # Fewer parallel Chrome tabs = less CPU pressure (4-core i3 here). CLIPPER_RENDER_CONCURRENCY overrides.
    concurrency = concurrency or int(os.environ.get("CLIPPER_RENDER_CONCURRENCY", "3"))
    cmd.append(f"--concurrency={concurrency}")
    # Headless Chrome sometimes misses Remotion's 30 s startup window on Windows; just retry.
    for attempt in range(3):
        try:
            run(cmd, cwd=REMOTION)
            return
        except subprocess.CalledProcessError:
            if attempt == 2:
                raise
            log(f"Render Remotion gagal, coba lagi ({attempt + 2}/3)...")


def build_audio(p: dict, wav: Path) -> None:
    """Concatenate clip audio; in compilation mode crossfade over the same frames as the video fade."""
    clips = [REMOTION_PUBLIC / c["src"] for c in p["clips"]]
    cmd = ["ffmpeg", "-y", "-loglevel", "error"]
    for c in clips:
        cmd += ["-i", str(c)]
    if len(clips) == 1 or p["mode"] != "compilation":
        cmd += ["-map", "0:a"]
    else:
        d = p.get("transitionFrames", 8) / p["fps"]
        chain, last = [], "[0:a]"
        for i in range(1, len(clips)):
            out = f"[x{i}]"
            chain.append(f"{last}[{i}:a]acrossfade=d={d:.3f}:c1=tri:c2=tri{out}")
            last = out
        cmd += ["-filter_complex", ";".join(chain), "-map", last]
    outro = p.get("outro")
    # Sound effects (advanced edit), placed on the timeline: clip start in the body + effect time.
    fps, trans = p["fps"], (p.get("transitionFrames", 8) if p["mode"] == "compilation" else 0)
    sfx, start = [], 0
    for c in p["clips"]:
        for e in c.get("effects") or []:
            if e.get("type") == "sfx" and e.get("src"):
                sfx.append((start / fps + e["t"], REMOTION_PUBLIC / e["src"], e.get("volume", 0.8)))
        start += c["durationInFrames"] - trans
    body_wav = wav.with_name("body.wav") if (outro or sfx) else wav
    cmd += ["-ac", "2", "-ar", "48000", "-c:a", "pcm_s16le", str(body_wav)]
    run(cmd)
    if sfx:
        mixed = wav.with_name("body_fx.wav")
        mix = ["ffmpeg", "-y", "-loglevel", "error", "-i", str(body_wav)]
        chains, labels = [], ["[0:a]"]
        for k, (at, src, vol) in enumerate(sfx, 1):
            mix += ["-i", str(src)]
            ms = int(at * 1000)
            chains.append(f"[{k}:a]aresample=48000,aformat=channel_layouts=stereo,volume={vol:.2f},adelay={ms}|{ms}[s{k}]")
            labels.append(f"[s{k}]")
        chains.append(f"{''.join(labels)}amix=inputs={len(labels)}:normalize=0:duration=first[a]")
        run([*mix, "-filter_complex", ";".join(chains), "-map", "[a]", "-c:a", "pcm_s16le", str(mixed)])
        body_wav.unlink()
        if outro:
            body_wav = mixed
        else:
            mixed.replace(wav)
    if outro:
        # Campaign end card: its own audio (or silence) appended for exactly its duration.
        src = REMOTION_PUBLIC / outro["src"]
        dur = outro["durationInFrames"] / p["fps"]
        has_audio = bool(run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=index",
                              "-of", "csv=p=0", str(src)], capture=True).stdout.strip())
        tail = ["-i", str(src)] if has_audio else ["-f", "lavfi", "-t", f"{dur:.3f}", "-i", "anullsrc=r=48000:cl=stereo"]
        run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(body_wav), *tail, "-filter_complex",
             f"[1:a]aresample=48000,aformat=channel_layouts=stereo,apad,atrim=0:{dur:.3f}[t];[0:a][t]concat=n=2:v=0:a=1[a]",
             "-map", "[a]", "-c:a", "pcm_s16le", str(wav)])
        body_wav.unlink()


def chapter_marks(props: dict) -> list[tuple[float, str]]:
    """(start second in the final video, chapter title) for each new chapter; first one at 0:00."""
    fps, trans = props["fps"], props.get("transitionFrames", 0)
    marks, frame, last = [], 0, None
    for k, c in enumerate(props["clips"]):
        name = c.get("chapter") or (c.get("meta") or {}).get("title") or ""
        if name and name != last:
            t = 0.0 if not marks else frame / fps
            if not marks or t - marks[-1][0] >= 10:  # YouTube ignores chapters under 10 s
                marks.append((t, name))
            last = name
        frame += c["durationInFrames"] - (trans if k < len(props["clips"]) - 1 else 0)
    return marks


def export_meta(props: dict, out_mp4: Path) -> None:
    """Upload package next to the video: .json (machine) + .txt (copy-paste)."""
    clips = props["clips"]
    first = clips[0]["meta"]
    if props["mode"] == "shorts":
        title, desc, tags = first["title"], first["description"], first["hashtags"]
    elif props.get("style") == "montage":
        title, desc = props.get("title") or first["title"], props.get("description") or ""
        tags = (props.get("hashtags") or []) if all(c["meta"].get("branding") for c in clips) else             list(dict.fromkeys((props.get("hashtags") or []) + [t for c in clips for t in c["meta"].get("hashtags", [])]))[:8]
    elif props.get("style") == "longform":
        title = props.get("title") or first["title"]
        tags = list(dict.fromkeys((props.get("hashtags") or [])
                                  + [t for c in clips for t in c["meta"].get("hashtags", [])]))[:10]
        desc = (props.get("description") or "").strip()
        chapters = chapter_marks(props)
        if len(chapters) >= 3:  # YouTube needs 0:00 first and at least 3 chapters
            desc += "\n\nChapters:\n" + "\n".join(f"{fmt_ts(t)} {name}" for t, name in chapters)
    else:
        title, desc = props.get("title") or first["title"], ""
        tags = list(dict.fromkeys(t for c in clips for t in c["meta"].get("hashtags", [])))[:8]
    credits = list(dict.fromkeys(f"{c['credit']}: {c['meta']['source_url']}" for c in clips))
    caption = ((first.get("caption") or desc) if props["mode"] == "shorts"
               else (props.get("caption") or title) if props.get("style") == "montage" else title)
    names = ", ".join(dict.fromkeys(c["credit"] for c in clips))
    post = f"{caption}\n\n{' '.join(tags)}\n\nCredit: {names}"
    meta = {"title": title, "description": desc, "caption": post, "hashtags": tags, "credits": credits,
            "clips": [c["meta"] for c in clips]}
    save_json(out_mp4.with_suffix(".json"), meta)
    txt = (f"=== JUDUL (YouTube) ===\n{title}\n\n=== DESKRIPSI (YouTube) ===\n{desc}\n\n{' '.join(tags)}\n\n"
           "Sumber:\n" + "\n".join(credits) + f"\n\n=== CAPTION (TikTok / Reels / Shorts) ===\n{post}\n")
    out_mp4.with_suffix(".txt").write_text(txt, encoding="utf-8")


def thumbnail(props_path: Path, out_jpg: Path) -> Path:
    """Frame from the strongest moment + big hook text, rendered as a Remotion still."""
    p = load_json(props_path)
    if p.get("style") == "montage":  # opening cut carries the hook
        clip = p["clips"][0]
    elif p.get("style") == "longform":  # strongest segment, titled with the opening hook
        clip = max(p["clips"], key=lambda c: (c.get("meta") or {}).get("score") or 0)
        clip = {**clip, "hook": p["clips"][0].get("hook") or clip.get("chapter") or ""}
    else:
        clip = p["clips"][-1] if p["mode"] == "compilation" else p["clips"][0]  # #1 = last in countdown
    src = REMOTION_PUBLIC / clip["src"]
    frame_rel = clip["src"].rsplit(".", 1)[0] + "_thumb.jpg"
    t = clip["durationInFrames"] / p["fps"] * 0.45
    run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{t:.2f}", "-i", str(src), "-frames:v", "1",
         "-q:v", "2", str(REMOTION_PUBLIC / frame_rel)])
    vertical = p["height"] > p["width"]
    tprops = {"image": frame_rel, "text": clip["hook"] or p.get("title") or clip["title"],
              "credit": clip["credit"], "width": 1080 if vertical else 1280, "height": 1920 if vertical else 720}
    tp = props_path.with_name(props_path.stem.replace("props_", "thumbprops_") + ".json")
    save_json(tp, tprops)
    rel_props = _rel(tp).replace("\\", "/")
    public = staged_public(tprops, tp.stem)
    for attempt in range(3):
        try:
            run([NPX, "remotion", "still", "src/index.ts", "Thumb", _rel(out_jpg),
                 f"--props={rel_props}", f"--public-dir={public.resolve()}", "--log=warn", "--timeout=120000"],
                cwd=REMOTION)
            break
        except subprocess.CalledProcessError:
            if attempt == 2:
                raise
    tp.unlink()
    return out_jpg


def render(props: Path, out_mp4: Path, encoder: str = "nvenc", concurrency: int | None = None) -> Path:
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    rel_out = _rel(out_mp4)
    pdata = load_json(props)
    if encoder == "nvenc" and not nvenc_ok():
        encoder = "x264"  # no NVIDIA GPU: Remotion encodes on the CPU
    if encoder == "x264":
        # The composition is silent (clip audio, SFX and outro are mixed by FFmpeg), so mux that mix in.
        tmp = TMP / "frames" / out_mp4.stem
        tmp.mkdir(parents=True, exist_ok=True)
        silent = tmp / "video.mp4"
        _remotion([_rel(silent), "--codec=h264", "--x264-preset=veryfast", "--muted"], props, concurrency)
        wav = tmp / "audio.wav"
        build_audio(pdata, wav)
        run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(silent), "-i", str(wav), "-map", "0:v", "-map", "1:a",
             "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart", str(out_mp4)])
        shutil.rmtree(tmp, ignore_errors=True)
        export_meta(pdata, out_mp4)
        return out_mp4

    fps = pdata["fps"]
    tmp = TMP / "frames" / out_mp4.stem
    if tmp.exists():
        shutil.rmtree(tmp)
    tmp.mkdir(parents=True)
    log("Remotion: render frame...")
    _remotion([_rel(tmp), "--sequence", "--image-format=jpeg", "--jpeg-quality=92"],
              props, concurrency)
    # Audio straight from the cut clips: a Remotion audio-only render would re-render every frame.
    wav = tmp / "audio.wav"
    build_audio(load_json(props), wav)

    frames = sorted(f for f in os.listdir(tmp) if f.lower().endswith((".jpeg", ".jpg")))
    if not frames:
        raise SystemExit("Remotion tidak menghasilkan frame.")
    m = re.match(r"^(.*?)(\d+)\.(jpe?g)$", frames[0])
    prefix, digits, ext = m.group(1), m.group(2), m.group(3)
    pattern = str(tmp / f"{prefix}%0{len(digits)}d.{ext}")

    log("FFmpeg: encode NVENC (GPU)...")
    run(["ffmpeg", "-y", "-loglevel", "error", "-framerate", str(fps), "-start_number", str(int(digits)),
         "-i", pattern, "-i", str(wav),
         "-c:v", "h264_nvenc", "-preset", "p6", "-rc", "vbr", "-cq", "23", "-b:v", "0",
         "-maxrate", "10M", "-bufsize", "20M", "-pix_fmt", "yuv420p",
         "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart", str(out_mp4)])
    shutil.rmtree(tmp)
    export_meta(pdata, out_mp4)
    return out_mp4
