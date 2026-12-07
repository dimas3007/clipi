"""Live-chat replay parsing (YouTube live_chat.json, TwitchDownloader JSON) and reaction features."""
import json
import re
from collections import Counter
from pathlib import Path

from .common import load_json, save_json

# Reaction vocab, Indonesian + English stream chat.
LAUGH = re.compile(r"(wk(wk)+|w+k+w+k+|awok|ngakak|kocak|lucu|h[ae]h[ae]+|haha|lol\b|lmao|kekw|lul\b|xd\b|\U0001F923|\U0001F602)", re.I)
SHOCK = re.compile(r"(anjir|anjay|anjing|njir|buset|astag|waduh|wadu|loh\b|hah\?|wtf|omg|what|\?\?\?|kaget|\U0001F631|\U0001F62E)", re.I)
HYPE = re.compile(r"(\bgg\b|pog|gila|mantap|keren|gokil|sadis|\bw+\b|goat|clip|\U0001F525|\U0001F44F)", re.I)


def _yt_text(item: dict) -> tuple[str, bool] | None:
    for key in ("liveChatTextMessageRenderer", "liveChatPaidMessageRenderer"):
        r = item.get(key)
        if not r:
            continue
        parts = []
        for run in r.get("message", {}).get("runs", []):
            if "text" in run:
                parts.append(run["text"])
            elif "emoji" in run:
                sc = run["emoji"].get("shortcuts") or [""]
                parts.append(sc[0])
        return " ".join(parts).strip(), key == "liveChatPaidMessageRenderer"
    return None


def load_messages(job_dir: Path) -> list[tuple[int, str, bool]]:
    """Returns [(second, text, is_paid)]; cached to chat_messages.json."""
    cache = job_dir / "chat_messages.json"
    if cache.exists():
        return [tuple(m) for m in load_json(cache)]
    msgs = []
    yt = job_dir / "source.live_chat.json"
    if yt.exists():
        with open(yt, encoding="utf-8") as f:
            for line in f:
                try:
                    d = json.loads(line)
                    act = d["replayChatItemAction"]
                    sec = int(act["videoOffsetTimeMsec"]) // 1000
                    for a in act.get("actions", []):
                        item = a.get("addChatItemAction", {}).get("item", {})
                        got = _yt_text(item)
                        if got:
                            msgs.append((sec, got[0], got[1]))
                except (KeyError, ValueError, json.JSONDecodeError):
                    continue
    tw = job_dir / "twitch_chat.json"
    if tw.exists():
        for c in load_json(tw).get("comments", []):
            sec = int(c.get("content_offset_seconds", -1))
            body = (c.get("message") or {}).get("body", "")
            if sec >= 0:
                msgs.append((sec, body, bool((c.get("message") or {}).get("bits_spent"))))
    msgs.sort(key=lambda m: m[0])
    if msgs:
        save_json(cache, msgs)
    return msgs


def per_second(msgs, dur: int) -> dict:
    total = [0] * (dur + 1)
    laugh = [0] * (dur + 1)
    shock = [0] * (dur + 1)
    paid = [0] * (dur + 1)
    for sec, text, is_paid in msgs:
        if 0 <= sec <= dur:
            total[sec] += 1
            laugh[sec] += bool(LAUGH.search(text))
            shock[sec] += bool(SHOCK.search(text))
            paid[sec] += is_paid
    return {"total": total, "laugh": laugh, "shock": shock, "paid": paid}


def summarize(msgs, start: int, end: int, k: int = 12) -> dict:
    """Short chat digest for one window: most repeated messages + reaction counts."""
    window = [m for m in msgs if start <= m[0] <= end]
    if not window:
        return {}
    norm = Counter(re.sub(r"\s+", " ", t.lower())[:60] for _, t, _ in window if t)
    return {
        "messages": len(window),
        "laugh": sum(bool(LAUGH.search(t)) for _, t, _ in window),
        "shock": sum(bool(SHOCK.search(t)) for _, t, _ in window),
        "paid": sum(p for *_, p in window),
        "top": [f"{t} (x{n})" if n > 1 else t for t, n in norm.most_common(k)],
    }
