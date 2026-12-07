"""Local web API + UI host. Run: python clipper.py serve  ->  http://localhost:8765

Static mounts:
  /jobs/...   remotion/public/jobs  (cut clips, used by the Remotion Player preview via staticFile)
  /out/...    rendered videos, thumbnails, metadata
  /           built UI (ui/dist)"""
import sys
import threading
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from fastapi import Body, FastAPI, HTTPException  # noqa: E402
from fastapi.responses import FileResponse, JSONResponse  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402

from pipeline import agent, common, ingest, jobs, live, scout  # noqa: E402
from pipeline.common import JOBS, OUT, REMOTION_PUBLIC, fmt_ts, load_json, save_json  # noqa: E402

app = FastAPI(title="AI Clipper")
_tasks: dict[str, threading.Thread] = {}
UI_DIST = ROOT / "ui" / "dist"


def _target(tid: str) -> Path:
    for base in (JOBS, jobs.COMPILATIONS):
        if (base / tid).is_dir():
            return base / tid
    raise HTTPException(404, f"{tid} not found")


def _out_dir(target: Path) -> Path:
    return OUT / target.name if target.parent == JOBS else OUT / "compilations" / target.name


def _bg(key: str, target: Path | None, fn, *args, **kw) -> None:
    if key in _tasks and _tasks[key].is_alive():
        raise HTTPException(409, "A process is still running for this item.")

    def wrap():
        try:
            fn(*args, **kw)
        except BaseException as e:
            common.log(f"ERROR {key}: {e}")
            t = target
            if t is None:
                for base in (JOBS, jobs.COMPILATIONS):
                    if (base / key).is_dir():
                        t = base / key
            if t is not None and t.exists():
                jobs.set_status(t, "error", str(e), state="error", trace=traceback.format_exc()[-2000:])
    th = threading.Thread(target=wrap, daemon=True)
    _tasks[key] = th
    th.start()


def _busy(tid: str) -> bool:
    return tid in _tasks and _tasks[tid].is_alive()


# ------------------------------------------------------------------ jobs

@app.get("/api/jobs")
def list_jobs():
    return [{**j, "busy": _busy(j["id"])} for j in jobs.list_jobs()]


@app.get("/api/library")
def library():
    return jobs.library()


@app.post("/api/jobs")
def create_job(body: dict = Body(...)):
    url = body.get("url", "").strip()
    if not url:
        raise HTTPException(400, "url is empty")
    opts = body.get("options") or {}
    info = ingest.probe(url)
    job_id = ingest.make_job_id(info)
    jd = JOBS / job_id
    jd.mkdir(parents=True, exist_ok=True)
    jobs.set_status(jd, "queued", "Antri...", title=info.get("title"))
    auto = body.get("auto", "pick")  # analyze | pick | render

    def go():
        jobs.analyze(url, opts)
        if auto in ("pick", "render") and jobs.opts_with_defaults(opts)["provider"] != "manual":
            jobs.pick(job_id, opts, repick=bool(body.get("repick")))
            if auto == "render":
                o = jobs.opts_with_defaults(opts)
                # Each clip renders as soon as it is cut (clip 1 done while clip 2 is prepared).
                jobs.prepare(job_id, opts, on_ready=lambda p: jobs.render_one(jd, OUT / job_id, o, p))
                jobs.set_status(jd, "done", "Selesai.", state="done")
            else:
                jobs.prepare(job_id, opts)
    _bg(job_id, jd, go)
    return {"id": job_id, "title": info.get("title")}


@app.get("/api/jobs/{tid}")
def get_job(tid: str):
    t = _target(tid)
    res = {"id": tid, "kind": "job" if t.parent == JOBS else "compilation", "busy": _busy(tid)}
    for name in ("status", "info", "options", "edl"):
        p = t / f"{name}.json"
        res[name] = load_json(p) if p.exists() else None
    if res["info"]:
        res["info"].pop("heatmap", None)
    sig = t / "signals.json"
    if sig.exists():
        s = load_json(sig)
        res["signals"] = {"duration": s["duration"], "signals_used": s["signals_used"],
                          "chat_messages": s.get("chat_messages"), "candidates": len(s["candidates"])}
    res["props"] = [{"name": p.stem, "data": load_json(p)} for p in sorted(t.glob("props_*.json"))]
    out = _out_dir(t)
    current_names = {pp["name"].replace("props_", "", 1) for pp in res["props"]}
    res["render_queue"] = list(_render_queue.get(tid, []))
    if t.parent == JOBS:
        from pipeline import request
        res["requests"] = request.history(t)[::-1]
        res["asking"] = f"ask:{tid}" in _tasks and _tasks[f"ask:{tid}"].is_alive()
    res["rendering"] = _render_progress(t, res["status"] or {})
    if res["rendering"] and res["rendering"].get("stale") and not res["busy"]:
        # Render died (server restart / crash): nothing has written frames for minutes.
        res["status"] = {**res["status"], "state": "error",
                         "message": f"Render stopped: {res['rendering']['name']}. Click render again."}
        res["rendering"] = None
    res["outputs"] = []
    if out.exists():
        seen = set()
        for mp4 in sorted(out.rglob("*.mp4"), key=lambda f: -f.stat().st_mtime):
            if mp4.stem in seen:  # re-renders: newest file wins
                continue
            seen.add(mp4.stem)
            rel = mp4.relative_to(OUT).as_posix()
            meta = mp4.with_suffix(".json")
            res["outputs"].append({
                "name": mp4.stem, "video": f"/out/{rel}",
                "thumb": f"/out/{rel[:-4]}.jpg" if mp4.with_suffix(".jpg").exists() else None,
                "txt": f"/out/{rel[:-4]}.txt" if mp4.with_suffix(".txt").exists() else None,
                "meta": load_json(meta) if meta.exists() else None,
                "size": mp4.stat().st_size,
                "mtime": mp4.stat().st_mtime,
                "current": mp4.stem in current_names,
            })
    return res


def _render_progress(t: Path, status: dict) -> dict | None:
    """Which clip is rendering and how far: frames written by Remotion vs. frames in the props."""
    if status.get("stage") != "render" or status.get("state") != "running":
        return None
    msg = status.get("message", "")
    name = msg.split(": ", 1)[1].strip() if ": " in msg else ""
    props = t / f"props_{name}.json"
    if not name or not props.exists():
        return {"name": name, "phase": "starting", "done": 0, "total": 0}
    from pipeline.common import TMP
    p = load_json(props)
    total = sum(c["durationInFrames"] for c in p["clips"]) + ((p.get("outro") or {}).get("durationInFrames") or 0)
    frames_dir = TMP / "frames" / name
    done = len([f for f in frames_dir.glob("*.jpeg")]) if frames_dir.exists() else 0
    out_mp4 = _out_dir(t) / f"{name}.mp4"
    phase = "frames" if 0 < done < total else ("encoding" if done >= total else "starting")
    if not frames_dir.exists() and out_mp4.exists() and out_mp4.stat().st_mtime > status.get("updated", 0):
        phase = "thumbnail"
    import time
    # A new frame file bumps the folder mtime, so this is the last sign of life.
    last = max(status.get("updated", 0), frames_dir.stat().st_mtime if frames_dir.exists() else 0)
    clip = p["clips"][0]
    return {"stale": time.time() - last > 180, "name": name, "phase": phase, "done": done, "total": total, "hook": clip.get("hook"),
            "title": clip.get("title"), "edl_index": (clip.get("meta") or {}).get("edl_index")}


@app.get("/api/jobs/{tid}/candidates")
def candidates(tid: str, limit: int = 40):
    jd = _target(tid)
    sig = load_json(jd / "signals.json")
    # Candidates show up as soon as signals exist; transcript text appears once it is ready (never
    # trigger a Whisper run from the UI just to list them).
    if (jd / "context.json").exists():
        tr = load_json(jd / "context.json")
    else:
        from pipeline import captions
        cap = captions.find_caption_file(jd)
        tr = captions.load_json3(cap) if cap else {"segments": []}
    out = []
    for c in sorted(sorted(sig["candidates"], key=lambda c: -c["score"])[:limit], key=lambda c: c["start"]):
        out.append({**c, "time": f"{fmt_ts(c['start'])}-{fmt_ts(c['end'])}",
                    "transcript": agent._transcript_lines(tr, c["start"], c["end"])})
    return out


@app.post("/api/jobs/{tid}/ask")
def ask_agent(tid: str, body: dict = Body(...)):
    """Agent mode: free-text request ("find every police chase", "make a 45 s short of map reactions")."""
    from pipeline import request
    t = _target(tid)
    if t.parent != JOBS:
        raise HTTPException(400, "Agent requests work on stream/video projects.")
    prompt = (body.get("prompt") or "").strip()
    if not prompt:
        raise HTTPException(400, "Write what the agent should do.")
    key = f"ask:{tid}"
    if key in _tasks and _tasks[key].is_alive():
        raise HTTPException(409, "The agent is still working on your previous request.")
    if _busy(tid):
        raise HTTPException(409, "This project is busy. Try again when it is ready.")
    import uuid
    eid = uuid.uuid4().hex[:8]
    _bg(key, None, request.run, tid, prompt, body.get("options") or {}, eid)
    return {"id": eid}


@app.post("/api/jobs/{tid}/pick")
def pick(tid: str, body: dict = Body(default={})):
    """Re-pick moments (no fixed clip count unless given), save that choice in the job options, then cut
    the new clips one by one so they show up in the UI as they finish."""
    jd = _target(tid)
    opts = {"count": "auto", **(body.get("options") or {})}
    saved = load_json(jd / "options.json") if (jd / "options.json").exists() else {}
    save_json(jd / "options.json", {**saved, **opts})

    def go():
        if jobs.pick(tid, opts, True):
            jobs.prepare(tid, opts)
    _bg(tid, jd, go)
    return {"started": True}


@app.put("/api/jobs/{tid}/edl")
def put_edl(tid: str, body: dict = Body(...)):
    t = _target(tid)
    if t.parent == JOBS:
        return jobs.save_edl(tid, body)
    durations = {}
    for c in body.get("clips", []):
        durations[c["job"]] = load_json(JOBS / c["job"] / "signals.json")["duration"]
    copts = load_json(t / "options.json") if (t / "options.json").exists() else {}
    style = copts.get("style")
    mode = "manual" if copts.get("manual_edl") else (style if style in ("montage", "longform") else "compilation")
    edl = agent.validate(body, durations, mode)
    save_json(t / "edl.json", edl)
    return edl


@app.patch("/api/jobs/{tid}/clips/{idx}")
def patch_clip(tid: str, idx: int, body: dict = Body(...)):
    """Editor save for one clip. Changing start/end marks the clip manual (no sentence snapping) and
    drops edited subtitle text that no longer lines up."""
    t = _target(tid)
    edl = load_json(t / "edl.json")
    if not 0 <= idx < len(edl["clips"]):
        raise HTTPException(404, "clip not found")
    clip = dict(edl["clips"][idx])
    if ("start" in body and abs(float(body["start"]) - clip["start"]) > 0.01) or \
            ("end" in body and abs(float(body["end"]) - clip["end"]) > 0.01):
        clip["manual"] = True
    clip.update(body)
    clips = list(edl["clips"])
    clips[idx] = clip
    n = len(clips)
    saved = put_edl(tid, {**edl, "clips": clips})
    if len(saved["clips"]) != n:
        save_json(t / "edl.json", edl)  # roll back: validation dropped a clip (too short / overlapping)
        raise HTTPException(400, "Invalid trim: too short or overlaps another clip.")
    return saved


@app.get("/api/jobs/{tid}/transcript")
def transcript(tid: str, start: float, end: float, job: str | None = None):
    """Transcript lines around a clip, for trimming by sentence in the editor."""
    jd = JOBS / (job or tid)
    sig = load_json(jd / "signals.json")
    tr, _ = jobs.context_transcript(jd, sig, jobs.opts_with_defaults(load_json(jd / "options.json")))
    return [{"start": s["start"], "end": s["end"], "text": s["text"]}
            for s in tr["segments"] if s["end"] >= start and s["start"] <= end]


@app.post("/api/jobs/{tid}/preview")
def candidate_preview(tid: str, body: dict = Body(...)):
    """Cut (or fetch, for long/live streams) a playable preview of a candidate moment."""
    from pipeline import preview
    _target(tid)
    try:
        return {"src": preview.candidate_preview(tid, float(body["start"]), float(body["end"]))}
    except SystemExit as e:
        raise HTTPException(500, str(e))


_render_queue: dict[str, list[int]] = {}
_render_current: dict[str, int] = {}


def _render_worker(tid: str, t: Path) -> None:
    o = jobs.opts_with_defaults(load_json(t / "options.json"))
    try:
        while _render_queue.get(tid):
            idx = _render_queue[tid][0]
            _render_current[tid] = idx
            try:
                # Rebuild props first (cached cuts make this quick) so edits/branding are picked up.
                if t.parent == JOBS:
                    jobs.prepare(tid, {})
                else:
                    from pipeline import build
                    build.build(load_json(t / "edl.json"), t, "compilation", o["format"], o)
                names = [pp.stem for pp in sorted(t.glob("props_*.json"))
                         if any(c.get("meta", {}).get("edl_index") == idx for c in load_json(pp)["clips"])]
                jobs.render_outputs(t, _out_dir(t), o, names if o["mode"] == "shorts" else None)
            finally:
                _render_queue[tid].pop(0)
    finally:
        _render_current.pop(tid, None)


@app.post("/api/jobs/{tid}/clips/{idx}/render")
def render_clip(tid: str, idx: int):
    """Queue one clip for rendering. Clicking several clips renders them one after another."""
    t = _target(tid)
    queue = _render_queue.setdefault(tid, [])
    if idx not in queue:
        queue.append(idx)
    worker_alive = tid in _tasks and _tasks[tid].is_alive() and _tasks[tid].name == "render-queue"
    if not worker_alive:
        if _busy(tid):
            queue.remove(idx)
            raise HTTPException(409, "This project is busy (picking or preparing clips). Try again when it is ready.")
        th = threading.Thread(target=_render_worker, args=(tid, t), daemon=True, name="render-queue")
        _tasks[tid] = th
        th.start()
    return {"queued": queue.index(idx) if idx in queue else 0}


@app.delete("/api/jobs/{tid}/outputs/{name}")
def delete_output(tid: str, name: str):
    """Delete one rendered video with its thumbnail and upload texts (only inside this project's out dir)."""
    t = _target(tid)
    out = _out_dir(t).resolve()
    import time
    removed, locked = 0, []
    for f in out.rglob(f"{name}.*"):
        if f.suffix in (".mp4", ".jpg", ".json", ".txt") and out in f.resolve().parents:
            for attempt in range(5):  # Windows: a player or reader may hold the file for a moment
                try:
                    f.unlink()
                    removed += 1
                    break
                except PermissionError:
                    time.sleep(0.5)
            else:
                locked.append(f.name)
    if locked:
        raise HTTPException(409, f"Could not delete {', '.join(locked)}: the file is open in another program. Close it and try again.")
    if not removed:
        raise HTTPException(404, "Render not found")
    return {"removed": removed}


FORMATS = ("auto", "streamer", "vertical", "crop", "horizontal")


@app.post("/api/jobs/{tid}/format")
def set_format(tid: str, body: dict = Body(...)):
    """Compilation layout switch (e.g. 16:9 -> 9:16 facecam): saves the option and rebuilds the props."""
    t = _target(tid)
    fmt = body.get("format")
    if fmt not in FORMATS:
        raise HTTPException(400, "Unknown format.")
    if t.parent == JOBS:
        raise HTTPException(400, "Use the clip editor's Layout tab for single clips.")
    if _busy(tid):
        raise HTTPException(409, "This compilation is busy. Try again when it is ready.")
    o = load_json(t / "options.json")
    o["format"] = fmt
    save_json(t / "options.json", o)
    o = jobs.opts_with_defaults(o)
    _bg(tid, t, jobs.compile_sources, o.get("sources") or [], o.get("query", tid), o, True)
    return {"format": fmt}


@app.post("/api/jobs/{tid}/duplicate")
def duplicate(tid: str, body: dict = Body(...)):
    """Copy a compilation with another layout (e.g. a 9:16 version of a 16:9 video for Shorts).
    Same segments and texts; only the framing changes."""
    import shutil
    t = _target(tid)
    if t.parent == JOBS:
        raise HTTPException(400, "Only compilations can be duplicated.")
    fmt = body.get("format", "auto")
    if fmt not in FORMATS:
        raise HTTPException(400, "Unknown format.")
    o = load_json(t / "options.json")
    label = "portrait" if fmt != "horizontal" else "16x9"
    query = f"{o.get('query', tid)} ({label})"
    nid = jobs.slugify(query)
    nd = jobs.COMPILATIONS / nid
    if nd.exists() and (nd / "edl.json").exists():
        return {"id": nid, "existing": True}
    nd.mkdir(parents=True, exist_ok=True)
    shutil.copy2(t / "edl.json", nd / "edl.json")
    no = {**o, "format": fmt, "query": query}
    save_json(nd / "options.json", no)
    jobs.set_status(nd, "queued", f"Building the {label} version...", title=query)
    no = jobs.opts_with_defaults(no)
    _bg(nid, nd, jobs.compile_sources, no.get("sources") or [], query, no, True)
    return {"id": nid}


@app.post("/api/jobs/{tid}/prepare")
def prepare(tid: str, body: dict = Body(default={})):
    t = _target(tid)
    opts = body.get("options") or {}
    if t.parent == JOBS:
        _bg(tid, t, jobs.prepare, tid, opts)
    else:
        o = jobs.opts_with_defaults({**load_json(t / "options.json"), **opts})
        src = o.get("sources") or []
        _bg(tid, t, jobs.compile_sources, src, o.get("query", tid), o, True)
    return {"started": True}


@app.post("/api/jobs/{tid}/render")
def render(tid: str, body: dict = Body(default={})):
    t = _target(tid)
    o = jobs.opts_with_defaults({**load_json(t / "options.json"), **(body.get("options") or {})})
    _bg(tid, t, jobs.render_outputs, t, _out_dir(t), o, body.get("only"))
    return {"started": True}


# ------------------------------------------------------------------ compilations, live, scout

@app.post("/api/compilations")
def create_compilation(body: dict = Body(...)):
    topic = body.get("topic", "").strip()
    if not topic:
        raise HTTPException(400, "topic is empty")
    cid = jobs.slugify(topic)
    cdir = jobs.COMPILATIONS / cid
    cdir.mkdir(parents=True, exist_ok=True)
    jobs.set_status(cdir, "queued", "Antri...", title=topic)
    opts = body.get("options") or {}
    sources = [s.strip() for s in body.get("sources") or [] if s.strip()]

    def go():
        src = sources
        if body.get("search"):
            jobs.set_status(cdir, "search", f"Cari video untuk '{topic}'...")
            found = [f for f in scout.yt_search(topic, body.get("period", "week"), n=int(body.get("videos", 5)) * 3)
                     if not f["live"]]
            found.sort(key=lambda f: -(f.get("views") or 0))
            src = [f["url"] for f in found[: int(body.get("videos", 5))]]
        jobs.compile_sources(src, topic, opts, no_render=body.get("auto") != "render")
    _bg(cid, cdir, go)
    return {"id": cid}


@app.post("/api/compilations/from-clips")
def compilation_from_clips(body: dict = Body(...)):
    """A compilation made of clips the user ticked in a project, in the order given, kept as they are."""
    jid = body.get("job", "")
    jd = JOBS / jid
    if not (jd / "edl.json").exists():
        raise HTTPException(404, "Project not found.")
    edl = load_json(jd / "edl.json")
    idx = [int(i) for i in body.get("indices") or [] if 0 <= int(i) < len(edl["clips"])]
    if len(idx) < 2:
        raise HTTPException(400, "Pick at least 2 clips.")
    style = body.get("style", "montage")
    if style not in ("montage", "countdown", "longform"):
        raise HTTPException(400, "Unknown style.")
    info = load_json(jd / "info.json")
    title = (body.get("title") or "").strip() or f"Best of {info.get('channel') or jid}"
    clips = []
    for k, i in enumerate(idx):
        c = dict(edl["clips"][i])
        c.update({"job": jid, "manual": True})
        if style != "countdown" and k > 0:
            c["hook"] = ""  # montage / long video: only the opening clip keeps its big hook
        c.pop("effects_abs", None)
        clips.append(c)
    cid = jobs.slugify(title)
    cdir = jobs.COMPILATIONS / cid
    if _busy(cid):
        raise HTTPException(409, "A compilation with this title is being built. Use another title.")
    cdir.mkdir(parents=True, exist_ok=True)
    for old in cdir.glob("props_*.json"):
        old.unlink()
    save_json(cdir / "edl.json", {"title": title, "description": body.get("description", ""),
                                  "caption": body.get("caption") or title, "hashtags": edl["clips"][idx[0]].get("hashtags", []),
                                  "clips": clips})
    o = jobs.opts_with_defaults({**load_json(jd / "options.json"), "mode": "compilation", "style": style,
                                 "query": title, "sources": [jid], "manual_edl": True,
                                 "format": body.get("format") or ("horizontal" if style == "longform" else "auto"),
                                 "edit": body.get("edit") or ("simple" if style == "longform" else "advanced")})
    save_json(cdir / "options.json", o)
    jobs.set_status(cdir, "queued", f"Building {style} from {len(clips)} picked clips...", title=title)
    _bg(cid, cdir, jobs.compile_sources, [jid], title, o, True)
    return {"id": cid}


@app.post("/api/live")
def start_live(body: dict = Body(...)):
    url = body.get("url", "").strip()
    info = ingest.probe(url)
    if not info.get("is_live"):
        raise HTTPException(400, "Stream is not live.")
    key = ingest.make_job_id(info) + "_live"
    _bg(key, None, live.run_live, url, body.get("options") or {}, int(body.get("interval", 600)))
    return {"id": key}


_scout_state = {"running": False}


@app.post("/api/scout")
def run_scout(body: dict = Body(default={})):
    if _scout_state["running"]:
        raise HTTPException(409, "Scout is still running.")

    def go():
        _scout_state["running"] = True
        try:
            scout.scout(body.get("region", "all"), int(body.get("limit", 20)), True, bool(body.get("competition")))
        finally:
            _scout_state["running"] = False
    threading.Thread(target=go, daemon=True).start()
    return {"started": True}


@app.get("/api/scout")
def get_scout():
    p = scout.SCOUT_DIR / "latest.json"
    data = load_json(p) if p.exists() else {"items": []}
    return {**data, "running": _scout_state["running"]}


@app.get("/api/branding")
def branding_presets():
    from pipeline.common import campaigns
    return [{"id": k, "name": v.get("name", k), "channels": v.get("channels", [])} for k, v in campaigns().items()]


@app.get("/api/scout/config")
def get_scout_config():
    return scout.load_config()


@app.put("/api/scout/config")
def put_scout_config(body: dict = Body(...)):
    save_json(scout.CONFIG, body)
    return body


@app.get("/api/logs")
def logs(n: int = 80):
    return common.LOG_LINES[-n:]


# ------------------------------------------------------------------ static

(REMOTION_PUBLIC / "jobs").mkdir(parents=True, exist_ok=True)
OUT.mkdir(exist_ok=True)
app.mount("/jobs", StaticFiles(directory=REMOTION_PUBLIC / "jobs"), name="clips")
app.mount("/out", StaticFiles(directory=OUT), name="out")
if (UI_DIST / "assets").exists():
    app.mount("/assets", StaticFiles(directory=UI_DIST / "assets"), name="assets")


@app.get("/{path:path}")
def spa(path: str):
    index = UI_DIST / "index.html"
    if index.exists():
        return FileResponse(index)
    return JSONResponse({"error": "UI belum di-build: cd ui && npm install && npm run build"}, 404)
