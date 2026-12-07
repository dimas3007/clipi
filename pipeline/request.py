"""Agent mode: a free-text request on a project ("find every time he crashes into the police",
"make a 45 s short of his map reactions") is turned into a plan by the LLM and then run with the
normal pipeline pieces: new clips appended to this project, or a montage / countdown / long video."""
import time
import uuid

from . import agent, jobs
from .common import load_json, log, save_json

ACTIONS = ("clips", "montage", "countdown", "longform")

ROUTER = """Kamu asisten aplikasi clipper video. User mengetik permintaan di proyek stream/video berikut.
Ubah permintaannya jadi rencana JSON.

PROYEK SAAT INI
- id: {job}
- judul: {title}
- channel: {channel}
- durasi: {duration} detik

PROYEK LAIN YANG SUDAH DIANALISIS (boleh dipakai kalau user minta gabung beberapa streamer/video)
{others}

AKSI
- "clips": cari momen tertentu lalu jadikan Shorts terpisah di proyek ini (mis. "cariin momen dia nabrak polisi").
- "montage": SATU Shorts vertikal berisi banyak potongan cepat bertema (mis. "momen kocak", "reaksi lihat map").
- "countdown": kompilasi ranking #N sampai #1.
- "longform": video YouTube panjang 16:9 dengan chapter (minimal 10 menit).

Balas HANYA JSON:
{{"action": "clips|montage|countdown|longform",
  "title": "judul/tema video hasil, bahasa sama dengan user",
  "search": "frasa pendek inti yang dicari di transkrip (kosongkan kalau permintaannya umum seperti 'momen terbaik')",
  "focus": "best|first|topic (topic kalau user minta hal spesifik; first kalau soal reaksi pertama kali/awal stream)",
  "count": "auto atau angka (khusus clips, hanya kalau user menyebut jumlah)",
  "target_seconds": 60, "target_minutes": 12,
  "sources": ["{job}", "...id proyek lain hanya kalau user minta"],
  "instruction": "permintaan user ditulis ulang jelas dan lengkap untuk editor agent"}}

PERMINTAAN USER
{prompt}
"""


def _log_path(target_dir):
    return target_dir / "requests.json"


def _save(target_dir, entry: dict) -> None:
    path = _log_path(target_dir)
    items = load_json(path) if path.exists() else []
    items = [e for e in items if e["id"] != entry["id"]] + [entry]
    save_json(path, items[-30:])


def history(target_dir) -> list[dict]:
    path = _log_path(target_dir)
    return load_json(path) if path.exists() else []


def plan(provider: str, job_id: str, prompt: str) -> dict:
    jd = jobs.job_dir(job_id)
    info, sig = load_json(jd / "info.json"), load_json(jd / "signals.json")
    others = [j for j in jobs.list_jobs() if j["kind"] == "job" and j["id"] != job_id and j.get("duration")]
    other_lines = "\n".join(f"- {j['id']}: {j.get('channel')} | {j.get('title')}" for j in others[:40]) or "- (tidak ada)"
    raw = agent.ask(provider, ROUTER.format(job=job_id, title=info.get("title"), channel=info.get("channel"),
                                            duration=round(sig["duration"]), others=other_lines, prompt=prompt))
    p = agent.extract_json(raw)
    if p.get("action") not in ACTIONS:
        p["action"] = "clips"
    known = {j["id"] for j in others} | {job_id}
    p["sources"] = [s for s in dict.fromkeys([job_id] + list(p.get("sources") or [])) if s in known]
    p["instruction"] = p.get("instruction") or prompt
    if p.get("search") and p.get("focus") == "best":
        p["focus"] = "topic"
    return p


def _find_clips(job_id: str, p: dict, opts: dict) -> dict:
    """Agent picks shorts for the request; they are appended to this project's EDL."""
    jd = jobs.job_dir(job_id)
    info, sig = load_json(jd / "info.json"), load_json(jd / "signals.json")
    tr, full = jobs.context_transcript(jd, sig, opts)
    cands = []
    if full:  # whole-transcript scan for the request (much better than keyword hits alone)
        from . import scan
        marks = scan.comment_marks(jd, info.get("webpage_url") or info.get("url") or "")
        cands = scan.deep_scan(jd, info, tr, p.get("search") or p["instruction"][:80], p["instruction"],
                               opts["provider"], marks)
        for c in cands:
            c["comments"] = scan.comments_near(marks, c["start"], c["end"])
        log(f"Permintaan: scan transkrip menemukan {len(cands)} momen.")
    if p.get("search") and len(cands) < 8:
        kws = agent.topic_keywords(opts["provider"], p["search"])
        cands += [c for c in jobs.topic_candidates(tr, kws, sig["duration"], 25)
                  if not any(c["start"] < x["end"] and c["end"] > x["start"] for x in cands)]
        log(f"Permintaan: {len(cands)} bagian transkrip cocok dengan '{p['search']}'.")
    if len(cands) < 8:  # general requests (or nothing matched): add the strongest signal moments
        extra = sorted(sig["candidates"], key=lambda c: -c["score"])[: 20 - len(cands)]
        cands += [c for c in extra if not any(c["start"] < x["end"] and c["end"] > x["start"] for x in cands)]
    cands.sort(key=lambda c: c["start"])
    count = p.get("count") if str(p.get("count", "auto")).isdigit() else "auto"
    prompt = agent.build_prompt({**info, "_branding": opts.get("branding")}, {**sig, "candidates": cands}, tr, "shorts",
                                int(count) if count != "auto" else "auto", jobs.text_lang(info, opts), False)
    prompt += (f"\n\nPERMINTAAN USER (WAJIB DIIKUTI, ini prioritas utama di atas kriteria umum):\n{p['instruction']}\n"
               "Pilih hanya momen yang sesuai permintaan ini. Kalau tidak ada yang cocok, balas {\"clips\": []}.\n")
    work = jd / "request_tmp"  # keeps the project's own prompt.md / edl.json untouched
    work.mkdir(exist_ok=True)
    found = agent.run_agent(opts["provider"], prompt, work, {job_id: sig["duration"]}, "shorts", job_id)
    new = (found or {}).get("clips", [])
    edl_path = jd / "edl.json"
    edl = load_json(edl_path) if edl_path.exists() else {"title": info.get("title", ""), "clips": []}
    added = 0
    for c in new:
        if any(c["start"] < x["end"] and c["end"] > x["start"] for x in edl["clips"]):
            continue
        edl["clips"].append({**c, "job": job_id, "request": p["instruction"][:200]})
        added += 1
    save_json(edl_path, edl)
    return {"added": added, "total": len(edl["clips"])}


def run(job_id: str, prompt: str, opts_in: dict | None = None, entry_id: str | None = None) -> dict:
    """Plan and run one request. Progress is kept in the project's requests.json."""
    jd = jobs.job_dir(job_id)
    opts = jobs.opts_with_defaults({**(load_json(jd / "options.json") if (jd / "options.json").exists() else {}),
                                    **(opts_in or {})})
    entry = {"id": entry_id or uuid.uuid4().hex[:8], "prompt": prompt, "state": "running", "created": time.time(),
             "message": "Agent is reading your request..."}
    _save(jd, entry)
    try:
        p = plan(opts["provider"], job_id, prompt)
        entry.update({"plan": p, "message": f"Plan: {p['action']} - {p.get('title', '')}"})
        _save(jd, entry)
        log(f"Permintaan '{prompt}' -> {p}")
        if p["action"] == "clips":
            res = _find_clips(job_id, p, opts)
            if res["added"]:
                entry["message"] = f"Added {res['added']} clip(s). Preparing them..."
                _save(jd, entry)
                jobs.prepare(job_id, {})
                entry.update({"state": "done", "result": {"kind": "job", "id": job_id, **res},
                              "message": f"Added {res['added']} clip(s) to this project."})
            else:
                entry.update({"state": "done", "result": {"kind": "job", "id": job_id, **res},
                              "message": "No moment matched the request."})
        else:
            copts = {**{k: v for k, v in opts.items() if k not in ("mode",)}, "style": p["action"],
                     "focus": p.get("focus") or "best", "instruction": p["instruction"],
                     "topic_query": p.get("search") or "",
                     "target_seconds": p.get("target_seconds") or 60, "target_minutes": max(10, float(p.get("target_minutes") or 12)),
                     "format": "horizontal" if p["action"] == "longform" else "auto", "count": "auto"}
            title = p.get("title") or prompt[:60]
            cid = jobs.slugify(title)
            entry.update({"result": {"kind": "compilation", "id": cid}, "message": f"Building {p['action']}: {title}"})
            _save(jd, entry)
            jobs.compile_sources(p["sources"], title, copts, no_render=True, repick=True)
            entry.update({"state": "done", "message": f"{p['action'].capitalize()} ready to preview: {title}"})
    except (SystemExit, Exception) as e:
        entry.update({"state": "error", "message": str(e)[:300]})
    entry["finished"] = time.time()
    _save(jd, entry)
    return entry
