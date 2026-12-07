"""MCP server `clipper`: lets Claude (Code/Desktop) or any MCP client run the clipper agentically.

Two ways to use it:
  1. Claude itself is the editor: scout_trending -> analyze_video -> get_candidates -> set_clips -> render_job
  2. Fully automatic: analyze_video -> auto_pick (claude CLI / gemini) -> render_job

Long steps run in background threads; poll job_status. Register in .mcp.json (already in the repo root)."""
import sys
import threading
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from pipeline import common  # noqa: E402

common.use_stderr()  # stdout belongs to the MCP protocol

from mcp.server.mcpserver import MCPServer  # noqa: E402

from pipeline import agent, jobs, scout  # noqa: E402
from pipeline.common import JOBS, OUT, fmt_ts, load_json  # noqa: E402

mcp = MCPServer("clipper")
_threads: dict[str, threading.Thread] = {}


def _bg(key: str, fn, *args, **kw) -> None:
    def wrap():
        try:
            fn(*args, **kw)
        except BaseException as e:  # SystemExit included: report, don't kill the server
            target = jobs.COMPILATIONS / key if (jobs.COMPILATIONS / key).exists() else JOBS / key
            if target.exists():
                jobs.set_status(target, "error", f"{e}", state="error", trace=traceback.format_exc()[-1500:])
    t = threading.Thread(target=wrap, daemon=True)
    _threads[key] = t
    t.start()


@mcp.tool()
def scout_trending(region: str = "all", limit: int = 15, competition: bool = False) -> list[dict]:
    """Find trending GTA 6 (or configured topic) streams and videos worth clipping right now.
    region: all | id (Indonesia) | global. Returns items sorted by score with url, live viewers or views,
    channel, and suggested action ('run' for VOD, 'live' for live streams). Takes ~1-2 minutes."""
    return scout.scout(region, limit, details=True, check_competition=competition)


@mcp.tool()
def analyze_video(url: str, mode: str = "shorts", count: int = 5, format: str = "auto",
                  translate: str | None = None, lang: str = "Indonesia") -> dict:
    """Start analyzing a YouTube/Twitch video or finished stream (runs in background).
    Downloads captions/audio/chat first (fast) and the full video in parallel, then scores candidate
    moments. mode: shorts | compilation. format: auto | streamer | vertical | crop | horizontal.
    translate: e.g. 'id' to translate captions. Returns job_id; poll job_status until stage 'analyzed'."""
    from pipeline import ingest
    info = ingest.probe(url)
    job_id = ingest.make_job_id(info)
    opts = {"mode": mode, "count": count, "format": format, "translate": translate, "lang": lang}
    _bg(job_id, jobs.analyze, url, opts)
    return {"job_id": job_id, "title": info.get("title"), "channel": info.get("channel"),
            "duration": info.get("duration"), "is_live": info.get("is_live")}


@mcp.tool()
def job_status(job_id: str) -> dict:
    """Current stage/state/message of a job or compilation (state: running | ready | waiting | done | error)."""
    for base in (JOBS, jobs.COMPILATIONS):
        st = base / job_id / "status.json"
        if st.exists():
            data = load_json(st)
            data["thread_alive"] = _threads.get(job_id).is_alive() if job_id in _threads else False
            req = base / job_id / "requests.json"
            if req.exists():  # agent_request progress (latest 3)
                data["requests"] = [{k: r.get(k) for k in ("id", "prompt", "state", "message", "result")}
                                    for r in load_json(req)[-3:]]
            return data
    return {"error": "job tidak ditemukan"}


@mcp.tool()
def get_candidates(job_id: str, limit: int = 25, with_transcript: bool = True) -> dict:
    """Candidate moments for an analyzed job, ranked by signal score, each with transcript text and a
    chat digest (laugh/shock counts, top messages). Use this to decide clips yourself, then call set_clips."""
    jd = JOBS / job_id
    sig = load_json(jd / "signals.json")
    info = load_json(jd / "info.json")
    tr, _ = jobs.context_transcript(jd, sig, jobs.opts_with_defaults(load_json(jd / "options.json")))
    cands = sorted(sig["candidates"], key=lambda c: -c["score"])[:limit]
    out = []
    for c in sorted(cands, key=lambda c: c["start"]):
        item = {"start": c["start"], "end": c["end"], "time": f"{fmt_ts(c['start'])}-{fmt_ts(c['end'])}",
                "score": c["score"], "signals": c["signals"], "chat": c.get("chat")}
        if with_transcript:
            item["transcript"] = agent._transcript_lines(tr, c["start"], c["end"])
        out.append(item)
    return {"job_id": job_id, "title": info.get("title"), "channel": info.get("channel"),
            "duration": sig["duration"], "signals_used": sig["signals_used"], "candidates": out}


@mcp.tool()
def get_transcript(job_id: str, start: float, end: float) -> str:
    """Transcript lines between start and end seconds (to look around a candidate before deciding)."""
    jd = JOBS / job_id
    sig = load_json(jd / "signals.json")
    tr, _ = jobs.context_transcript(jd, sig, jobs.opts_with_defaults(load_json(jd / "options.json")))
    return agent._transcript_lines(tr, start, end)


@mcp.tool()
def set_clips(job_id: str, clips: list[dict], title: str = "") -> dict:
    """Save the chosen clips (the EDL) for a job. Each clip: {start, end, hook, title, description,
    hashtags, reason, score}. start/end in seconds of the source; 15-60 s for shorts. Edges are snapped
    to sentence boundaries automatically. Returns the validated EDL."""
    return jobs.save_edl(job_id, {"title": title, "clips": clips})


@mcp.tool()
def auto_pick(job_id: str, provider: str | None = None, count: int | None = None) -> dict:
    """Let the built-in agent (claude CLI or gemini) choose clips for an analyzed job. Blocks ~1 min."""
    edl = jobs.pick(job_id, {"provider": provider, **({"count": count} if count else {})}, repick=True)
    return edl or {"error": "provider manual: tulis clips lewat set_clips"}


@mcp.tool()
def render_job(job_id: str, format: str | None = None, translate: str | None = None) -> dict:
    """Cut the chosen clips (waits for the full video download), build Remotion props, render on the GPU,
    make thumbnails + upload metadata. Runs in background; poll job_status until state 'done'."""
    opts = {k: v for k, v in {"format": format, "translate": translate}.items() if v}

    def go():
        jobs.prepare(job_id, opts)
        o = jobs.opts_with_defaults({**load_json(JOBS / job_id / "options.json"), **opts})
        jobs.render_outputs(JOBS / job_id, OUT / job_id, o)
    _bg(job_id, go)
    return {"job_id": job_id, "started": True}


@mcp.tool()
def make_compilation(topic: str, sources: list[str] | None = None, search: bool = False, videos: int = 5,
                     count: int | str = "auto", format: str = "auto", provider: str | None = None,
                     style: str = "countdown", focus: str = "best", target_seconds: int = 60,
                     target_minutes: int = 10, instruction: str = "") -> dict:
    """Build one video from one or more videos/streams.
    style: countdown (ranked #N..#1) | montage (one vertical short of quick cuts, e.g. funny moments) |
    longform (16:9 YouTube video with chapters). focus: best | first (start of each stream) |
    topic (parts of the transcript about `topic`). instruction: extra wishes for the editor agent.
    sources: URLs or job ids (one source is fine for montage/longform); or search=True to take the
    most viewed videos this week. Runs in background; poll job_status with the returned id."""
    if search:
        found = [f for f in scout.yt_search(topic, "week", n=videos * 3) if not f["live"]]
        found.sort(key=lambda f: -(f.get("views") or 0))
        sources = [f["url"] for f in found[:videos]]
    if not sources:
        return {"error": "tidak ada sumber"}
    cid = jobs.slugify(topic)
    (jobs.COMPILATIONS / cid).mkdir(parents=True, exist_ok=True)
    if format == "auto" and style == "longform":
        format = "horizontal"
    _bg(cid, jobs.compile_sources, sources, topic,
        {"count": count, "format": format, "provider": provider, "style": style, "focus": focus,
         "target_seconds": target_seconds, "target_minutes": target_minutes, "instruction": instruction},
        no_render=True, repick=True)
    return {"compilation_id": cid, "sources": sources}


@mcp.tool()
def agent_request(job_id: str, prompt: str, provider: str | None = None) -> dict:
    """Agent mode on an analyzed project: a free-text request such as "find every time he crashes into
    the police" (adds shorts to this project) or "make a 45 s short of his map reactions" /
    "make a 12 minute YouTube video of his best moments" (builds a montage / long video). The clipper's
    own agent plans and runs it in background; follow progress with job_status (field requests)."""
    from pipeline import request
    import uuid
    eid = uuid.uuid4().hex[:8]
    _bg(f"ask:{job_id}", request.run, job_id, prompt, {"provider": provider}, eid)
    return {"request_id": eid, "job_id": job_id}


@mcp.tool()
def list_jobs() -> list[dict]:
    """All jobs and compilations with their status."""
    return [{k: j.get(k) for k in ("id", "kind", "title", "channel", "stage", "state", "message")}
            for j in jobs.list_jobs()]


@mcp.tool()
def get_outputs(job_id: str) -> list[dict]:
    """Rendered videos for a job/compilation: mp4 path, thumbnail, and upload metadata (title, hashtags)."""
    d = OUT / job_id if (OUT / job_id).exists() else OUT / "compilations" / job_id
    res = []
    for mp4 in sorted(d.rglob("*.mp4")):
        meta = mp4.with_suffix(".json")
        res.append({"video": str(mp4), "thumbnail": str(mp4.with_suffix(".jpg")) if mp4.with_suffix(".jpg").exists() else None,
                    "meta": load_json(meta) if meta.exists() else None})
    return res


if __name__ == "__main__":
    mcp.run()
