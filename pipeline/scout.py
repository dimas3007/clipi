"""Scout: find trending streams/videos worth clipping.

Sources (no API key needed unless noted):
  - YouTube search via yt-dlp: live now (with concurrent viewers), top videos today / this week
  - Watchlist channels (config/scout.json): YouTube handle live check + latest streams, Twitch VODs
  - Twitch Helix official API, only when TWITCH_CLIENT_ID + TWITCH_CLIENT_SECRET are set
Score = audience size + view velocity + recency + keyword match + watchlist - competition."""
import json
import math
import os
import sys
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from .common import ROOT, load_json, log, run, save_json, ytdlp_auth_args

CONFIG = ROOT / "config" / "scout.json"
SCOUT_DIR = ROOT / "scout"
YTDLP = [sys.executable, "-m", "yt_dlp", "--no-warnings", *ytdlp_auth_args()]

# YouTube search filters ("sp" param)
SP = {
    "live": "EgJAAQ%253D%253D",       # live now
    "today": "CAMSAggC",               # uploaded today, sorted by views
    "week": "CAMSAggD",                # this week, sorted by views
}

DEFAULT_CONFIG = {
    "topic": "GTA 6",
    "keywords": ["gta 6", "gta vi", "gta6", "grand theft auto vi", "grand theft auto 6"],
    "queries": {
        "global": ["gta 6", "gta 6 gameplay", "gta 6 reaction"],
        "id": ["gta 6 indonesia", "gta 6 live indo", "main gta 6"],
    },
    "twitch_game": "Grand Theft Auto VI",
    "twitch_languages": ["id", "en"],
    "min_live_viewers": 500,
    "min_views": 5000,
    "exclude_channels": ["Rockstar Games", "IGN", "GameSpot", "PlayStation", "Xbox"],
    "exclude_title_words": ["no commentary", "walkthrough", "trailer", "review"],
    "watchlist": [
        {"name": "Windah Basudara", "youtube": "@windahbasudara", "region": "id"},
        {"name": "MiawAug", "youtube": "@MiawAug", "region": "id"},
        {"name": "DEANKT", "youtube": "@deanDEANKT", "region": "id"},
        {"name": "Jess No Limit", "youtube": "@JessNoLimit", "region": "id"},
        {"name": "Kai Cenat", "twitch": "kaicenat", "region": "global"},
        {"name": "xQc", "twitch": "xqc", "region": "global"},
        {"name": "TimTheTatman", "youtube": "@timthetatman", "region": "global"},
        {"name": "Typical Gamer", "youtube": "@TypicalGamer", "region": "global"},
    ],
}


def load_config() -> dict:
    if not CONFIG.exists():
        save_json(CONFIG, DEFAULT_CONFIG)
    return {**DEFAULT_CONFIG, **load_json(CONFIG)}


def _flat(url: str, n: int) -> list[dict]:
    try:
        res = run([*YTDLP, "--flat-playlist", "-J", "--playlist-end", str(n), url], capture=True)
        return json.loads(res.stdout).get("entries") or []
    except Exception as e:
        log(f"  gagal ambil {url}: {str(e)[:120]}")
        return []


def _probe(url: str) -> dict | None:
    try:
        res = run([*YTDLP, "-J", "--no-playlist", url], capture=True)
        return json.loads(res.stdout)
    except Exception:
        return None


def yt_search(query: str, kind: str, n: int = 15) -> list[dict]:
    url = f"https://www.youtube.com/results?search_query={urllib.parse.quote_plus(query)}&sp={SP[kind]}"
    out = []
    for e in _flat(url, n):
        if e.get("ie_key") not in (None, "Youtube") or not e.get("id"):
            continue
        out.append({
            "platform": "youtube", "id": e["id"], "url": f"https://www.youtube.com/watch?v={e['id']}",
            "title": e.get("title"), "channel": e.get("channel") or e.get("uploader"),
            "live": e.get("live_status") == "is_live", "viewers": e.get("concurrent_view_count"),
            "views": e.get("view_count"), "duration": e.get("duration"), "found_by": f"{kind}:{query}",
        })
    return out


def yt_watch_channel(handle: str, name: str, region: str) -> list[dict]:
    out = []
    # Streams tab for VODs/live, Videos tab for creators who upload edited episodes instead.
    entries = _flat(f"https://www.youtube.com/{handle}/streams", 3) + _flat(f"https://www.youtube.com/{handle}/videos", 2)
    for e in entries:
        if not e.get("id"):
            continue
        out.append({
            "platform": "youtube", "id": e["id"], "url": f"https://www.youtube.com/watch?v={e['id']}",
            "title": e.get("title"), "channel": e.get("channel") or name, "live": e.get("live_status") == "is_live",
            "viewers": e.get("concurrent_view_count"), "views": e.get("view_count"), "duration": e.get("duration"),
            "found_by": f"watchlist:{name}", "region": region, "watchlist": True,
        })
    return out


def twitch_watch_channel(login: str, name: str, region: str) -> list[dict]:
    out = []
    for e in _flat(f"https://www.twitch.tv/{login}/videos?filter=archives&sort=time", 3):
        out.append({
            "platform": "twitch", "id": e.get("id"), "url": e.get("url") or f"https://www.twitch.tv/videos/{e.get('id')}",
            "title": e.get("title"), "channel": name, "live": False, "viewers": None, "views": e.get("view_count"),
            "duration": e.get("duration"), "found_by": f"watchlist:{name}", "region": region, "watchlist": True,
        })
    return out


def _helix_token() -> str | None:
    cid, secret = os.environ.get("TWITCH_CLIENT_ID"), os.environ.get("TWITCH_CLIENT_SECRET")
    if not (cid and secret):
        return None
    body = urllib.parse.urlencode({"client_id": cid, "client_secret": secret, "grant_type": "client_credentials"})
    with urllib.request.urlopen("https://id.twitch.tv/oauth2/token", body.encode()) as r:
        return json.load(r)["access_token"]


def _helix(path: str, token: str) -> dict:
    req = urllib.request.Request(f"https://api.twitch.tv/helix/{path}",
                                 headers={"Client-Id": os.environ["TWITCH_CLIENT_ID"], "Authorization": f"Bearer {token}"})
    with urllib.request.urlopen(req) as r:
        return json.load(r)


def twitch_live(game: str, languages: list[str]) -> list[dict]:
    token = _helix_token()
    if not token:
        return []
    games = _helix(f"games?name={urllib.parse.quote(game)}", token).get("data") or []
    if not games:
        return []
    out = []
    for lang in languages:
        for s in _helix(f"streams?game_id={games[0]['id']}&first=25&language={lang}", token).get("data", []):
            out.append({
                "platform": "twitch", "id": s["user_login"], "url": f"https://www.twitch.tv/{s['user_login']}",
                "title": s["title"], "channel": s["user_name"], "live": True, "viewers": s["viewer_count"],
                "views": None, "duration": None, "found_by": f"twitch:{lang}", "region": "id" if lang == "id" else "global",
                "started": s["started_at"],
            })
    return out


def _details(item: dict) -> dict:
    d = _probe(item["url"]) if item["platform"] == "youtube" else None
    if d:
        item.update({
            "views": d.get("view_count") or item.get("views"),
            "viewers": d.get("concurrent_view_count") or item.get("viewers"),
            "duration": d.get("duration") or item.get("duration"),
            "released": d.get("release_timestamp") or d.get("timestamp"),
            "live": d.get("live_status") == "is_live",
            "was_live": d.get("was_live"),
            "followers": d.get("channel_follower_count"),
            "language": d.get("language"),
        })
    return item


def competition(item: dict) -> int:
    """How many other channels already uploaded clips of this streamer + topic today."""
    entries = _flat("https://www.youtube.com/results?search_query="
                    + urllib.parse.quote_plus(f"{item['channel']} gta 6") + f"&sp={SP['today']}", 15)
    return sum(1 for e in entries if (e.get("channel") or "") != item["channel"])


def score(item: dict, keywords: list[str]) -> float:
    s = 0.0
    if item.get("live"):
        # A live stream is the freshest source there is: rank it on the same scale as hot VODs.
        s += 6 + 2.5 * math.log10((item.get("viewers") or 0) + 1)
    else:
        views = item.get("views") or 0
        hours = max(1.0, (time.time() - item["released"]) / 3600) if item.get("released") else 24.0
        s += 2 * math.log10(views / hours + 1) + 0.7 * math.log10(views + 1)
        s += 1.5 if hours < 24 else 0.8 if hours < 72 else 0
        item["velocity_per_hour"] = round(views / hours)
    title = (item.get("title") or "").lower()
    on_topic = any(k in title for k in keywords)
    s += 1.0 if on_topic else -2.0
    if item.get("watchlist"):
        s += 1.0
    dur = item.get("duration") or 0
    if dur >= 1800 or item.get("was_live"):
        s += 0.5  # long streams hold many moments
    elif not item.get("live") and 0 < dur < 600:
        s -= 1.5  # trailers/reviews/short edits: little to clip, often already an edit
    s -= 0.3 * min(item.get("competition") or 0, 10)
    return round(s, 2)


def scout(region: str = "all", limit: int = 20, details: bool = True, check_competition: bool = False) -> list[dict]:
    cfg = load_config()
    regions = ["id", "global"] if region == "all" else [region]
    jobs = []
    for r in regions:
        for q in cfg["queries"].get(r, []):
            jobs += [(yt_search, (q, "live"), r), (yt_search, (q, "today"), r)]
    for w in cfg["watchlist"]:
        if region != "all" and w.get("region") != region:
            continue
        if w.get("youtube"):
            jobs.append((yt_watch_channel, (w["youtube"], w["name"], w.get("region", "global")), w.get("region")))
        if w.get("twitch"):
            jobs.append((twitch_watch_channel, (w["twitch"], w["name"], w.get("region", "global")), w.get("region")))
    log(f"Scout: {len(jobs)} pencarian (paralel)...")
    items = {}
    with ThreadPoolExecutor(6) as ex:
        futs = [(ex.submit(fn, *args), r) for fn, args, r in jobs]
        for f, r in futs:
            for it in f.result():
                it.setdefault("region", r)
                key = (it["platform"], it["id"])
                if key in items:
                    items[key]["found_by"] += f", {it['found_by']}"
                    if it.get("watchlist"):  # the watchlist knows the streamer's region better than a query
                        items[key]["watchlist"] = True
                        items[key]["region"] = it["region"]
                else:
                    items[key] = it
    for it in twitch_live(cfg["twitch_game"], cfg["twitch_languages"]):
        items[("twitch", it["id"])] = it

    kw = cfg["keywords"]
    excl_ch = {c.lower() for c in cfg.get("exclude_channels", [])}
    excl_words = [w.lower() for w in cfg.get("exclude_title_words", [])]
    found = [it for it in items.values()
             if (any(k in (it.get("title") or "").lower() for k in kw) or it.get("watchlist"))
             and (it.get("channel") or "").lower() not in excl_ch
             and not any(w in (it.get("title") or "").lower() for w in excl_words)]
    for it in found:
        it["score"] = score(it, kw)
    found.sort(key=lambda x: -x["score"])
    # Rank per region so Indonesian streamers aren't buried under global numbers.
    top = []
    for r in regions:
        top += [it for it in found if it.get("region") == r][: limit * 2]
    if details:
        log(f"Detail {len(top)} kandidat teratas...")
        with ThreadPoolExecutor(6) as ex:
            top = list(ex.map(_details, top))
    if check_competition:
        for it in top:
            it["competition"] = competition(it)
    top = [it for it in top
           if (it.get("live") and (it.get("viewers") or 0) >= cfg["min_live_viewers"])
           or (not it.get("live") and (it.get("views") or 0) >= cfg["min_views"])
           or it.get("watchlist")]
    for it in top:
        if not it.get("watchlist"):
            # Indonesian queries also return foreign videos: only keep "id" when the video says so.
            title = (it.get("title") or "").lower()
            is_id = (it.get("language") or "").startswith("id") or any(
                w in title for w in ("indonesia", " indo ", "indo)", "bahasa", "akhirnya", "aku ", "gua ", "gue "))
            it["region"] = "id" if is_id else "global"
        it["score"] = score(it, kw)
        it["action"] = "live" if it.get("live") else "run"
    top.sort(key=lambda x: -x["score"])
    top = [it for r in regions for it in [x for x in top if x.get("region") == r][:limit]]  # limit per region
    top.sort(key=lambda x: (regions.index(x["region"]) if x.get("region") in regions else 9, -x["score"]))
    SCOUT_DIR.mkdir(exist_ok=True)
    result = {"time": time.time(), "region": region, "items": top}
    save_json(SCOUT_DIR / "latest.json", result)
    save_json(SCOUT_DIR / f"scout_{time.strftime('%Y%m%d_%H%M')}.json", result)
    return top
