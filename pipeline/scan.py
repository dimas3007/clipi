"""Better moment finding for themed videos ("funny moments", "police chases", ...).

Two sources the loudness/chat signals miss:
- Deep scan: an LLM reads the WHOLE transcript in ~30 min chunks and lists every moment that fits the
  theme, with setup + punchline. Works on streams without chat replay or a replay heatmap.
- Viewer comments: YouTube comments with timestamps ("2:13:05 ngakak") point straight at the moments
  people loved; likes weight them.
Results are cached per job (and per theme for the scan)."""
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

from .common import fmt_ts, load_json, log, save_json, ytdlp_auth_args

CHUNK_SEC = 30 * 60
SCAN_MODEL = "claude-sonnet-5-5"  # many chunk calls: the faster model; the final pick stays on the main model

TS = re.compile(r"(?<!\d)(?:(\d{1,2}):)?(\d{1,2}):(\d{2})(?!\d)")


# ------------------------------------------------------------------ viewer comments
def comment_marks(job_dir: Path, url: str, max_comments: int = 2000) -> list[dict]:
    """[{t, likes, text}] from top YouTube comments that contain a timestamp. Cached in comments.json."""
    cache = job_dir / "comments.json"
    if cache.exists():
        return load_json(cache)
    marks = []
    if "youtube" in url or "youtu.be" in url:
        out = job_dir / "comments_raw"
        cmd = [sys.executable, "-m", "yt_dlp", "--skip-download", "--write-comments", "--no-warnings",
               *ytdlp_auth_args(),
               "--extractor-args", f"youtube:max_comments={max_comments},all,0;comment_sort=top",
               "-o", str(out), url]
        try:
            subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", timeout=900)
            info_path = out.with_suffix(".info.json")
            data = load_json(info_path) if info_path.exists() else {}
            for c in data.get("comments") or []:
                text = c.get("text") or ""
                for m in TS.finditer(text):
                    h, mm, ss = m.group(1), int(m.group(2)), int(m.group(3))
                    if ss >= 60:
                        continue
                    t = (int(h) * 3600 if h else 0) + mm * 60 + ss
                    marks.append({"t": t, "likes": int(c.get("like_count") or 0), "text": text[:160]})
            if info_path.exists():
                info_path.unlink()
        except (subprocess.TimeoutExpired, OSError, ValueError) as e:
            log(f"Komentar tidak bisa diambil: {e}")
    save_json(cache, marks)
    log(f"Komentar bertimestamp: {len(marks)}")
    return marks


def comments_near(marks: list[dict], start: float, end: float, n: int = 4) -> list[dict]:
    near = [m for m in marks if start - 5 <= m["t"] <= end + 5]
    return sorted(near, key=lambda m: -m["likes"])[:n]


# ------------------------------------------------------------------ deep transcript scan
def _chunk_text(transcript: dict, a: float, b: float) -> str:
    return "\n".join(f"[{fmt_ts(s['start'])}|{s['start']:.0f}s] {s['text']}"
                     for s in transcript.get("segments", []) if s["start"] >= a and s["start"] < b)


SCAN_PROMPT = """Kamu menonton potongan transkrip stream {channel} ({lang_note}) dari {a} sampai {b}.
Tema yang dicari: "{theme}".
{instruction}

Temukan SEMUA momen di potongan ini yang benar-benar cocok dengan tema. Untuk tiap momen tulis start (detik,
mulai dari SETUP-nya, bukan cuma punchline) dan end (detik, setelah reaksi/punchline selesai), biasanya 8-40 detik.
Nilai "fit" 1-10 dengan jujur: 9-10 = penonton pasti ngakak/terpukau, 7-8 = bagus, <=6 = biasa. Jangan memaksakan:
kalau tidak ada momen yang kuat, balas [].

Petunjuk lucu yang nyata: salah paham, ucapan absurd, reaksi lebay, roasting, kejadian konyol di game,
timing komedi, chat/teman ikut ketawa. Teriakan keras saja BELUM tentu lucu.
Petunjuk momen sedih/haru: emosi tulus (bukan bercanda), cerita kehilangan, terima kasih tulus ke penonton.
Petunjuk kata-kata inspiratif/motivasi: nasihat hidup, cerita perjuangan, pesan tulus ke penonton, kalimat yang
bisa dikutip dan berdiri sendiri tanpa konteks. Momennya sering tenang; ambil kalimat utuh dari awal sampai selesai.
{comments}
Balas HANYA JSON array: [{{"start": 0, "end": 0, "fit": 8, "why": "alasan singkat + kutipan kalimat kuncinya"}}]

TRANSKRIP
{text}
"""


def deep_scan(job_dir: Path, info: dict, transcript: dict, theme: str, instruction: str, provider: str,
              comments: list[dict] | None = None) -> list[dict]:
    """Theme-fit moments over the whole transcript, as candidate dicts (start, end, score, why)."""
    from . import agent
    key = hashlib.sha1(f"{theme}|{instruction}".encode("utf-8")).hexdigest()[:10]
    cache = job_dir / f"scan_{key}.json"
    if cache.exists():
        return load_json(cache)
    segs = transcript.get("segments", [])
    if not segs:
        return []
    dur = segs[-1]["end"]
    found = []
    lang_note = "bahasa Indonesia, transkrip otomatis, ejaan bisa salah" if (info.get("language") or "").startswith("id") \
        else "transkrip otomatis"
    if True:
        a = 0.0
        while a < dur:
            b = a + CHUNK_SEC
            text = _chunk_text(transcript, a, b + 20)
            if len(text) > 200:
                near = [m for m in (comments or []) if a <= m["t"] < b]
                ctext = ""
                if near:
                    top = sorted(near, key=lambda m: -m["likes"])[:15]
                    ctext = ("\nKOMENTAR PENONTON BERTIMESTAMP DI BAGIAN INI (likes):\n"
                             + "\n".join(f"- {fmt_ts(m['t'])} ({m['likes']}): {m['text'][:120]}" for m in top) + "\n")
                prompt = SCAN_PROMPT.format(channel=info.get("channel") or "", lang_note=lang_note, a=fmt_ts(a),
                                            b=fmt_ts(min(b, dur)), theme=theme, instruction=instruction or "",
                                            comments=ctext, text=text)
                try:
                    items = agent.extract_json(agent.ask(provider, prompt, SCAN_MODEL))
                    for it in items if isinstance(items, list) else []:
                        s, e = float(it.get("start", 0)), float(it.get("end", 0))
                        if e - s >= 4 and float(it.get("fit", 0)) >= 6:
                            found.append({"peak": s, "start": round(max(0.0, s - 2), 2), "end": round(e + 1.5, 2),
                                          "score": float(it["fit"]), "signals": {"scan": float(it["fit"])},
                                          "chat": {}, "why": str(it.get("why", ""))[:200]})
                except Exception as err:  # one bad chunk must not sink the scan
                    log(f"Scan {fmt_ts(a)}: {err}")
            log(f"Scan tema '{theme}': {fmt_ts(min(b, dur))}/{fmt_ts(dur)}, {len(found)} momen")
            a = b
    found.sort(key=lambda c: c["start"])
    save_json(cache, found)
    return found


QUOTE_PROMPT = """Berikut potongan transkrip stream {channel} ({lang_note}). Potongan ini ditemukan lewat kata kunci,
jadi BANYAK yang salah tangkap (misal "rumah impian" di dalam game, "intinya kita betulin mobil").

Pilih HANYA potongan yang berisi momen emosional yang tulus dari streamer:
- motivasi: kata-kata inspiratif, nasihat hidup, cerita perjuangan, pesan semangat ke penonton
- sedih: streamer sedih/nangis/kecewa beneran, cerita kehilangan, momen game yang bikin dia emosional
- haru: terima kasih tulus ke penonton/keluarga, momen menyentuh, curhat
- kagum: reaksi takjub yang nyata (grafis, detail, pemandangan, fitur game) dengan ucapan yang jelas
  ("gila detailnya", "look at this"); kagum datar satu kata saja TIDAK lolos
Kalimatnya harus bisa dipahami tanpa konteks panjang. Sedih/kesal pura-pura atau bercanda TIDAK lolos.
Untuk tiap yang lolos tulis start dan end (detik) yang mencakup momen utuhnya (biasanya 15-60 detik),
type (motivasi|sedih|haru|kagum), fit 1-10 dengan jujur, dan quote = kalimat kuncinya. Kalau tidak ada, balas [].

Balas HANYA JSON array: [{{"id": 0, "start": 0, "end": 0, "type": "haru", "fit": 8, "quote": "..."}}]

{windows}
"""


def quote_check(info: dict, transcript: dict, windows: list[dict], provider: str) -> list[dict]:
    """LLM filter for keyword-found 'inspirational words' windows. Returns candidate dicts (fit >= 7)."""
    from . import agent
    if not windows:
        return []
    lang_note = "bahasa Indonesia, transkrip otomatis, ejaan bisa salah" if (info.get("language") or "").startswith("id") \
        else "transkrip otomatis"
    blocks = "\n\n".join(f"### id {i} ({fmt_ts(w['start'])}-{fmt_ts(w['end'])})\n{_chunk_text(transcript, w['start'], w['end'])}"
                         for i, w in enumerate(windows))
    prompt = QUOTE_PROMPT.format(channel=info.get("channel") or "", lang_note=lang_note, windows=blocks)
    items = agent.extract_json(agent.ask(provider, prompt, SCAN_MODEL))
    out = []
    for it in items if isinstance(items, list) else []:
        s, e, fit = float(it.get("start", 0)), float(it.get("end", 0)), float(it.get("fit", 0))
        if e - s >= 6 and fit >= 7:
            out.append({"peak": s, "start": round(max(0.0, s - 1.5), 2), "end": round(e + 1.5, 2),
                        "score": round(min(3.5, fit / 3), 2), "signals": {"quote": fit}, "chat": {},
                        "kind": "quote", "mood": str(it.get("type", "motivasi")),
                        "why": f"[{it.get('type', 'motivasi')}] " + str(it.get("quote", ""))[:200]})
    return out


def merge_candidates(scanned: list[dict], signal_cands: list[dict], k: int) -> list[dict]:
    """Scan results first (best fit), topped up with signal moments that don't overlap them."""
    out = sorted(scanned, key=lambda c: -c["score"])[:k]
    for c in sorted(signal_cands, key=lambda c: -c["score"]):
        if len(out) >= k + 6:
            break
        if not any(c["start"] < x["end"] and c["end"] > x["start"] for x in out):
            out.append(c)
    return sorted(out, key=lambda c: c["start"])
