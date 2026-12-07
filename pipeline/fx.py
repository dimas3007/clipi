"""Advanced edit: the agent places sound effects, meme images/GIFs, zoom punches and shakes on a clip.

Assets come only from the local library (assets/sfx, assets/memes); file names double as the agent's
vocabulary. Effects are stored on the EDL clip ("effects"), so they survive rebuilds and can be removed
in the editor before rendering."""
import json
import shutil
from pathlib import Path

from . import agent
from .common import REMOTION_PUBLIC, ROOT, load_json, log, run

ASSETS = ROOT / "assets"
SFX_EXT = {".wav", ".mp3", ".ogg", ".m4a"}
MEME_EXT = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
POSITIONS = ["top", "center", "bottom-left", "bottom-right"]


def _duration(path: Path) -> float:
    res = run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)], capture=True)
    try:
        return round(float(res.stdout.split()[0]), 2)
    except (ValueError, IndexError):
        return 1.0


def library() -> dict:
    desc = load_json(ASSETS / "library.json") if (ASSETS / "library.json").exists() else {}
    lib = {"sfx": {}, "meme": {}}
    for kind, folder, exts in (("sfx", "sfx", SFX_EXT), ("meme", "memes", MEME_EXT)):
        for f in sorted((ASSETS / folder).glob("*")):
            if f.suffix.lower() in exts:
                item = {"file": f, "desc": desc.get(f.stem, f.stem.replace("_", " "))}
                if kind == "sfx":
                    item["dur"] = _duration(f)
                else:
                    item["gif"] = f.suffix.lower() == ".gif"
                lib[kind][f.stem] = item
    return lib


def _prompt(clip: dict, lang: str, lib: dict) -> str:
    dur = clip["durationInFrames"] / 30
    words = " ".join(f"[{w['start']:.1f}]{w['word']}" for w in clip["words"])
    sfx = "\n".join(f"- {k}: {v['desc']} ({v['dur']} dtk)" for k, v in lib["sfx"].items()) or "(kosong)"
    memes = "\n".join(f"- {k}: {v['desc']}{' (GIF)' if v['gif'] else ''}" for k, v in lib["meme"].items()) or "(kosong)"
    return f"""Kamu editor video Shorts/TikTok gaya meme. Tambahkan efek yang MENGUATKAN momen lucu/kaget/epik di klip ini,
tidak berlebihan: maksimal 1 efek tiap ±4 detik, total 3-8 efek untuk klip {dur:.0f} detik. Efek harus pas di detik kejadian
(lihat timing kata). Jangan menaruh efek di 2 detik pertama (ada hook) kecuali sangat pas.

KLIP: hook "{clip.get('hook', '')}", durasi {dur:.1f} detik. Transkrip dengan detik mulai tiap kata:
{words or '(tanpa ucapan)'}

PUSTAKA SFX (hanya boleh pakai nama ini):
{sfx}

PUSTAKA MEME (hanya boleh pakai nama ini):
{memes}

JENIS EFEK
- sfx: {{"t": detik, "type": "sfx", "asset": nama, "volume": 0.3-1.0}}
- meme: {{"t": detik, "type": "meme", "asset": nama, "dur": 0.6-3, "pos": "top|center|bottom-left|bottom-right"}}
- zoom: {{"t": detik, "type": "zoom", "dur": 0.3-2, "scale": 1.05-1.4}}  (punch-in ke reaksi)
- shake: {{"t": detik, "type": "shake", "dur": 0.2-1}}  (kaget, ledakan, teriak)
Pasangkan sfx dengan zoom/shake/meme di detik yang sama bila cocok. Teks apa pun tetap bahasa {lang}.

Balas HANYA JSON: {{"effects": [ ... ]}}"""


def validate(effects: list, dur: float, lib: dict) -> list:
    out = []
    for e in effects or []:
        try:
            t = round(min(max(float(e["t"]), 0.0), dur - 0.2), 2)
        except (KeyError, TypeError, ValueError):
            continue
        kind = e.get("type")
        if kind == "sfx" and e.get("asset") in lib["sfx"]:
            out.append({"t": t, "type": "sfx", "asset": e["asset"], "volume": min(max(float(e.get("volume", 0.8)), 0.1), 1.0)})
        elif kind == "meme" and e.get("asset") in lib["meme"]:
            pos = e.get("pos") if e.get("pos") in POSITIONS else "center"
            out.append({"t": t, "type": "meme", "asset": e["asset"], "pos": pos,
                        "dur": min(max(float(e.get("dur", 1.5)), 0.4), 3.0)})
        elif kind == "zoom":
            out.append({"t": t, "type": "zoom", "dur": min(max(float(e.get("dur", 0.8)), 0.2), 2.0),
                        "scale": min(max(float(e.get("scale", 1.15)), 1.02), 1.5)})
        elif kind == "shake":
            out.append({"t": t, "type": "shake", "dur": min(max(float(e.get("dur", 0.4)), 0.1), 1.0)})
    return sorted(out, key=lambda e: e["t"])


def plan(provider: str, clip: dict, lang: str) -> list:
    """Ask the agent for effects on one built clip (props clip: words relative to the clip start)."""
    lib = library()
    if provider == "manual":
        return []
    raw = agent.ask(provider, _prompt(clip, lang, lib))
    try:
        data = agent.extract_json(raw)
    except (ValueError, json.JSONDecodeError):
        log("Agent efek tidak mengembalikan JSON valid; klip tanpa efek.")
        return []
    return validate(data.get("effects", []) if isinstance(data, dict) else data, clip["durationInFrames"] / 30, lib)


def materialize(effects: list) -> list:
    """Copy used assets into remotion/public/fx/ and attach public paths (+ sfx durations)."""
    lib = library()
    out = []
    for e in effects:
        e = dict(e)
        if e["type"] in ("sfx", "meme"):
            item = lib["sfx" if e["type"] == "sfx" else "meme"].get(e["asset"])
            if not item:
                continue
            rel = f"fx/{item['file'].name}"
            dst = REMOTION_PUBLIC / rel
            if not dst.exists() or dst.stat().st_mtime < item["file"].stat().st_mtime:
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(item["file"], dst)
            e["src"] = rel
            if e["type"] == "sfx":
                e["len"] = item["dur"]
            else:
                e["gif"] = item["gif"]
        out.append(e)
    return out
