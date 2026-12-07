"""LLM agent: pick viral moments (single source or multi-source compilation), translate captions.

Providers:
  claude  -> Claude Code CLI headless (`claude -p`), uses your Claude login, no API key needed
  gemini  -> Google Gemini via google-genai (needs GEMINI_API_KEY)
  manual  -> writes prompt.md; you (or an agent through the MCP server) write edl.json, then rerun
"""
import json
import re
import os
import shutil
import subprocess
from pathlib import Path

from .common import campaign_for, fmt_ts, log, save_json

EDL_SCHEMA = """{
  "title": "judul video hasil (untuk kompilasi) atau judul umum",
  "clips": [
    {
      "job": "id sumber (hanya untuk kompilasi multi-sumber)",
      "start": 123.4,
      "end": 151.0,
      "hook": "teks hook di layar, maks 8 kata, bikin penasaran",
      "title": "judul upload klip ini, maks 70 karakter",
      "description": "deskripsi upload 1-2 kalimat",
      "caption": "caption posting TikTok/Reels/Shorts: 1 kalimat pembuka yang bikin penasaran, 1-2 kalimat konteks, ajakan komentar; gaya santai",
      "hashtags": ["#gta6", "#..."],
      "reason": "kenapa momen ini berpotensi viral",
      "score": 8
    }
  ]
}"""

CRITERIA = """KRITERIA VIRAL: reaksi emosional kuat (kaget, teriak, ketawa, marah, panik), punchline/kalimat quotable,
momen tak terduga, fail/glitch lucu, kemenangan epik, interaksi lucu dengan chat, momen emosional tulus
dari streamer: kata-kata inspiratif/motivasi, momen sedih, momen haru, reaksi kagum/amazed (kandidat bertanda quote; boleh tenang,
yang penting emosinya nyata dan bisa dipahami tanpa konteks panjang). Chat yang meledak dengan
ketawa (wkwk, KEKW) atau kaget (anjir, WTF) adalah petunjuk kuat. Hindari: intro, loading, baca donasi panjang,
bagian yang butuh konteks panjang, dan bagian yang chat-nya ramai hanya karena donasi."""


def _transcript_lines(transcript: dict, start: float, end: float) -> str:
    lines = [
        f"[{fmt_ts(s['start'])}|{s['start']:.1f}s] {s['text']}"
        for s in transcript["segments"] if s["end"] >= start and s["start"] <= end
    ]
    return "\n".join(lines) or "(tidak ada ucapan terdeteksi)"


def _candidate_block(i: int, c: dict, transcript: dict, with_text: bool, prefix: str = "") -> str:
    out = [f"#{prefix}{i} {fmt_ts(c['start'])}-{fmt_ts(c['end'])} ({c['start']}s-{c['end']}s) "
           f"skor={c['score']} sinyal={c['signals']}"]
    ch = c.get("chat") or {}
    if ch:
        out.append(f"  chat: {ch['messages']} pesan, ketawa={ch['laugh']}, kaget={ch['shock']}, donasi={ch['paid']}; "
                   f"contoh: {' | '.join(ch['top'][:10])}")
    if c.get("why"):
        out.append(f"  hasil scan transkrip: {c['why']}")
    if c.get("comments"):
        out.append("  komentar penonton di sini: " + " | ".join(f"({m['likes']} likes) {m['text'][:100]}" for m in c["comments"]))
    if with_text:
        out.append(_transcript_lines(transcript, c["start"], c["end"]))
    return "\n".join(out)


def _source_header(info: dict, signals: dict) -> str:
    return (f"- Judul: {info.get('title')}\n- Channel: {info.get('channel') or info.get('uploader')}\n"
            f"- Durasi: {fmt_ts(signals['duration'])} ({signals['duration']} detik)\n- Views: {info.get('view_count')}\n"
            f"- Sinyal: {', '.join(signals['signals_used'])} (audio = lonjakan suara/teriakan, chat = lonjakan chat, "
            f"reaksi_chat = chat ketawa/kaget, heatmap = bagian paling sering diputar ulang)")


def hints_block(hints: list[str] | None) -> str:
    if not hints:
        return ""
    return ("\nMOMEN YANG SEDANG VIRAL DI X/SOSMED (dari stream ini). Kalau ada di transkrip/kandidat, PRIORITASKAN dan "
            "ambil persis momen itu; jangan mengarang kalau tidak ditemukan:\n" + "\n".join(f"- {h}" for h in hints) + "\n")


def build_prompt(info: dict, signals: dict, transcript: dict, mode: str, count: int, lang: str,
                 full_transcript: bool, hints: list[str] | None = None) -> str:
    if mode == "shorts":
        how_many = (f"{count} momen TERBAIK" if count != "auto" else
                    "SEMUA momen yang benar-benar bagus dan berpotensi viral (tidak ada jumlah tetap: video pendek bisa "
                    "1-3, stream berjam-jam bisa 10-25; kualitas di atas jumlah, jangan isi dengan momen biasa)")
        task = (f"Pilih {how_many} untuk Shorts/Reels/TikTok terpisah. Durasi menyesuaikan momennya: "
                "biasanya 20-90 detik, boleh sampai 3 menit kalau ceritanya memang butuh, jangan dipanjang-panjangkan. "
                "Harus bisa berdiri sendiri (ada setup + payoff), hook kuat di 2 detik pertama.")
    else:
        n = count if count != "auto" else "8-15"
        task = (f"Pilih {n} momen untuk satu video KOMPILASI. Tiap klip 6-40 detik, potong ketat langsung ke inti. "
                "Urutkan klip di array sesuai urutan tayang terbaik (naik menuju momen paling kuat di akhir).")
    head = f"""Kamu editor video viral (clipper YouTube/TikTok). Tugasmu menemukan momen paling berpotensi viral.

VIDEO SUMBER
{_source_header(info, signals)}

TUGAS
{task}

{CRITERIA}

ATURAN
- start/end dalam detik dari video sumber. Mulai sedikit sebelum momen (setup), akhiri setelah payoff, jangan potong kalimat.
- Klip tidak boleh tumpang tindih.
- Tulis hook, title, description, caption dalam bahasa: {lang}. Hashtag relevan (3-6).
- Balas HANYA JSON valid sesuai skema, tanpa teks lain. Field "job" boleh dihilangkan.

SKEMA
{EDL_SCHEMA}
"""
    head += hints_block(hints)
    camp = campaign_for(info.get("channel"), (info.get("_branding") or "auto"))
    if camp.get("brief"):
        head += (f"\nATURAN CAMPAIGN {camp.get('campaign', '')} (WAJIB, klip yang melanggar tidak dibayar):\n"
                 + "\n".join(f"- {b}" for b in camp["brief"]) + "\n")
        if camp.get("hashtags"):
            head += f"- Hashtag WAJIB persis dan berurutan: {' '.join(camp['hashtags'])}\n"
    body = ["\nKANDIDAT MOMEN (urut waktu; skor = gabungan sinyal):"]
    for i, c in enumerate(signals["candidates"], 1):
        body.append(_candidate_block(i, c, transcript, not full_transcript))
        body.append("")
    if full_transcript:
        body.append("TRANSKRIP LENGKAP (boleh pilih momen di luar kandidat):")
        body.append(_transcript_lines(transcript, 0, signals["duration"]))
    else:
        body.append("Catatan: pilih klip di dalam/sekitar rentang kandidat.")
    return head + "\n".join(body)


LONGFORM_SCHEMA = """{
  "title": "judul video YouTube panjang (maks 90 karakter, bikin penasaran)",
  "description": "deskripsi YouTube 2-4 kalimat (tanpa timestamp, nanti dibuat otomatis)",
  "hashtags": ["#..."],
  "clips": [
    {"job": "id sumber", "start": 0.0, "end": 0.0, "chapter": "judul chapter singkat (maks 40 karakter)",
     "hook": "teks pembuka besar (isi HANYA di klip pertama, klip lain kosong)", "title": "ringkasan segmen",
     "reason": "kenapa segmen ini masuk", "score": 1-10}
  ]
}"""


def build_longform_prompt(sources: list[dict], query: str, lang: str, target_minutes: float,
                          focus: str | None = None) -> str:
    """One horizontal YouTube video (8-20+ min) with chapters, from one or many sources."""
    n_src = len(sources)
    head = f"""Kamu editor video YouTube PANJANG (16:9) dari {"satu" if n_src == 1 else str(n_src)} stream/video. Tema: "{query}".

TUGAS
Susun satu video berdurasi total sekitar {target_minutes:g} menit. MINIMAL 10 menit (wajib, jangan kurang); boleh lebih
sampai +25%. Ini bukan kompilasi kilat:
- Segmen 25-180 detik, utuh dengan setup, kejadian, dan reaksi. Jangan potong di tengah kalimat atau cerita.
- Kelompokkan segmen ke dalam chapter bertema (3-10 chapter). Segmen berurutan dengan chapter sama = satu chapter.
  Tulis "chapter" di setiap klip; klip lanjutan dalam chapter yang sama memakai teks chapter yang persis sama.
- Urutan: alur cerita yang enak ditonton. {"Satu sumber: ikuti urutan waktu stream." if n_src == 1 else "Banyak sumber: kelompokkan per tema/kejadian, variasikan streamer, buka dengan yang paling kuat."}
- Klip pertama: momen paling memancing (cold open) boleh diambil dari tengah, lalu lanjut alur normal.
- Buang bagian membosankan: loading lama, diam, baca donasi, urusan teknis, menunggu.
- Total durasi semua klip harus mendekati {target_minutes:g} menit dan tidak boleh di bawah 10 menit. Hitung sebelum
  menjawab; kalau kurang, tambah segmen atau perpanjang segmen yang ada.

{CRITERIA}

ATURAN
- Setiap klip WAJIB punya "job" = id sumber persis seperti tertulis; start/end detik dari video sumber itu.
- start/end boleh melebar di luar jendela kandidat supaya ceritanya utuh (pakai transkrip sebagai patokan).
- Tulis title, description, chapter, hook dalam bahasa: {lang}.
- Balas HANYA JSON valid sesuai skema, tanpa teks lain.

SKEMA
{LONGFORM_SCHEMA}
"""
    if focus == "first":
        head += """
FOKUS: REAKSI PERTAMA KALI MAIN GTA 6. Kandidat dari bagian AWAL stream. Ambil perjalanan pertama tiap streamer:
membuka game, intro, kagum pada grafis/kota, kontrol pertama, misi/kejadian pertama. Satu chapter per streamer cocok.
"""
    elif focus == "topic":
        head += f"""
FOKUS TOPIK: kandidat dipilih karena transkripnya menyebut hal yang berhubungan dengan "{query}". Ambil segmen yang
benar-benar membahas/menunjukkan topik itu (misal fitur game: streamer mencoba, menjelaskan, atau kaget melihatnya).
Satu chapter per fitur/subtopik.
"""
    body = []
    for s in sources:
        body.append(f"\n=== SUMBER job={s['job']} ===\n{_source_header(s['info'], s['signals'])}")
        for i, c in enumerate(s["signals"]["candidates"], 1):
            body.append(_candidate_block(i, c, s["transcript"], True))
    return head + "\n".join(body)


MONTAGE_SCHEMA = """{
  "title": "judul Shorts (maks 70 karakter)",
  "description": "deskripsi singkat 1-2 kalimat",
  "caption": "caption posting TikTok/Reels/Shorts 1-2 kalimat",
  "hashtags": ["#..."],
  "clips": [
    {"job": "id sumber", "start": 0.0, "end": 0.0,
     "hook": "teks hook besar (isi HANYA di klip pertama, klip lain kosong)", "title": "isi potongan ini",
     "reason": "kenapa masuk", "score": 1-10}
  ]
}"""


def build_montage_prompt(sources: list[dict], query: str, lang: str, target_seconds: float,
                         focus: str | None = None) -> str:
    """One vertical short made of several quick cuts on one theme (e.g. funny moments, map reactions)."""
    head = f"""Kamu editor Shorts/Reels/TikTok. Buat SATU video vertikal berisi beberapa potongan cepat dengan satu tema: "{query}".

TUGAS
- Total durasi semua potongan sekitar {target_seconds:g} detik (boleh +-20%). Hitung sebelum menjawab.
- 4-10 potongan, masing-masing 6-20 detik: SETUP singkat + punchline + reaksi. Potongan yang hanya berisi teriakan
  tanpa konteks itu garing, jangan.
- Setiap potongan harus benar-benar sesuai tema dan berdiri sendiri. Lebih baik 4 potongan yang kuat daripada 8 yang
  biasa: kalau ragu, buang. Durasi total boleh di bawah target kalau momen kuatnya memang sedikit.
- Utamakan kandidat dengan "hasil scan transkrip" skor tinggi dan yang disebut di komentar penonton.
- Urutan: buka dengan potongan terkuat (hook 2 detik pertama), tutup dengan yang paling kocak/kuat juga.
- Variasikan momen; jangan dua potongan dari kejadian yang sama.

{CRITERIA}

ATURAN
- Setiap klip WAJIB punya "job" = id sumber persis seperti tertulis; start/end detik dari video sumber itu.
- Tulis semua teks dalam bahasa: {lang}.
- Balas HANYA JSON valid sesuai skema, tanpa teks lain.

SKEMA
{MONTAGE_SCHEMA}
"""
    if focus == "first":
        head += "\nFOKUS: reaksi pertama kali main GTA 6 (kandidat dari awal tiap stream).\n"
    elif focus == "topic":
        head += (f'\nFOKUS TOPIK: kandidat dipilih karena transkripnya menyebut hal terkait "{query}". Ambil potongan '
                 "yang benar-benar menunjukkan topik itu.\n")
    body = []
    for s in sources:
        body.append(f"\n=== SUMBER job={s['job']} ===\n{_source_header(s['info'], s['signals'])}")
        for i, c in enumerate(s["signals"]["candidates"], 1):
            body.append(_candidate_block(i, c, s["transcript"], True))
    return head + "\n".join(body)


def topic_keywords(provider: str, query: str) -> list[str]:
    """Search words (Indonesian + English, incl. slang) to find where streams talk about the topic."""
    words = list(dict.fromkeys(w for w in re.findall(r"\w+", query.lower()) if len(w) > 3))
    if provider not in ("claude", "gemini"):
        return words
    prompt = (f'Topik video: "{query}". Beri 25-40 kata kunci pendek (1-2 kata, huruf kecil) yang kemungkinan DIUCAPKAN '
              "streamer Indonesia atau luar saat membahas/mengalami topik ini di stream (campur Indonesia, Inggris, "
              "slang, nama fitur/tempat/item game). Balas HANYA JSON array string.")
    try:
        got = extract_json(ask(provider, prompt))
        return list(dict.fromkeys([str(w).lower().strip() for w in got if str(w).strip()] + words))
    except Exception as e:  # keyword list is a helper; the query words still work
        log(f"Kata kunci topik gagal ({e}); pakai kata dari judul.")
        return words


def build_director_prompt(sources: list[dict], query: str, count, lang: str, focus: str | None = None) -> str:
    """sources: [{job, info, signals, transcript}] -> one compilation across videos."""
    head = f"""Kamu sutradara video KOMPILASI viral dari beberapa video/stream. Tema: "{query}".

TUGAS
Pilih total {count if count != "auto" else "8-15"} klip dari semua sumber di bawah untuk satu video kompilasi. Tiap klip 6-35 detik, potong ketat ke inti
reaksi. Usahakan variasi streamer (maks 2 klip per sumber kecuali sumbernya jauh lebih kuat). Urutkan klip di array sesuai
urutan tayang terbaik: buka dengan yang kuat, tutup dengan yang paling kuat.

{CRITERIA}

ATURAN
- Setiap klip WAJIB punya field "job" = id sumber persis seperti tertulis.
- start/end dalam detik dari video sumber itu.
- Tulis hook, title, description, caption dalam bahasa: {lang}. "title" di level atas = judul video kompilasi.
- Balas HANYA JSON valid sesuai skema, tanpa teks lain.

SKEMA
{EDL_SCHEMA}
"""
    if focus == "first":
        head += """
FOKUS KOMPILASI: REAKSI PERTAMA KALI MAIN GTA 6.
Kandidat diambil dari bagian AWAL stream tiap streamer. Pilih momen saat mereka pertama kali: membuka game/loading
pertama, melihat intro atau logo, kagum pada grafis/kota, mencoba kontrol pertama kali, misi atau kejadian pertama.
Jangan ambil obrolan sebelum game dibuka (starting soon, baca donasi, setting kamera). Satu momen terbaik per streamer
dulu, baru tambah momen kedua bila sangat kuat. Hook dan judul menonjolkan "pertama kali main GTA 6".
"""
    body = []
    for s in sources:
        body.append(f"\n=== SUMBER job={s['job']} ===\n{_source_header(s['info'], s['signals'])}")
        for i, c in enumerate(s["signals"]["candidates"], 1):
            body.append(_candidate_block(i, c, s["transcript"], True))
    return head + "\n".join(body)


def extract_json(text: str):
    starts = [i for i in (text.find("{"), text.find("[")) if i >= 0]
    if not starts:
        raise ValueError("Respons agent tidak berisi JSON.")
    a = min(starts)
    b = max(text.rfind("}"), text.rfind("]"))
    return json.loads(text[a: b + 1])


def _ask_claude(prompt: str, model: str | None = None) -> str:
    exe = shutil.which("claude")
    if not exe:
        raise SystemExit("CLI `claude` tidak ditemukan. Pakai --provider gemini atau manual.")
    cmd = [exe, "-p", "--output-format", "text", "--model", model or os.environ.get("CLAUDE_MODEL", "claude-opus-5-5")]
    res = subprocess.run(cmd, input=prompt, capture_output=True, text=True, encoding="utf-8")
    out = (res.stdout or "") + (res.stderr or "")
    if res.returncode != 0 or out.lstrip().startswith("API Error"):
        hint = " Jalankan `claude update`." if "version_too_old" in out else ""
        raise SystemExit(f"CLI claude gagal: {out.strip()[:400]}{hint}")
    return res.stdout


def _ask_gemini(prompt: str, fast: bool = False) -> str:
    """fast=True for the many small scan calls (GEMINI_SCAN_MODEL), else the main pick (GEMINI_MODEL)."""
    from google import genai

    if not os.environ.get("GEMINI_API_KEY") and not os.environ.get("GOOGLE_API_KEY"):
        raise SystemExit("GEMINI_API_KEY belum diisi di .env (ambil di https://aistudio.google.com/apikey).")
    client = genai.Client()  # reads GEMINI_API_KEY
    model = (os.environ.get("GEMINI_SCAN_MODEL", "gemini-flash-latest") if fast
             else os.environ.get("GEMINI_MODEL", "gemini-pro-latest"))
    resp = client.models.generate_content(
        model=model,
        contents=prompt,
        config={"response_mime_type": "application/json"},
    )
    return resp.text


def ask(provider: str, prompt: str, model: str | None = None) -> str:
    """model: Claude model id override (e.g. a faster one for many small calls). For Gemini any override
    means "use the fast scan model"."""
    if provider == "claude":
        return _ask_claude(prompt, model)
    return _ask_gemini(prompt, fast=model is not None)


def validate(edl: dict, durations: dict, mode: str, default_job: str | None = None) -> dict:
    """durations: {job_id: seconds}. Drops invalid/overlapping clips, clamps lengths."""
    # "manual": clips the user picked by hand keep their exact length.
    lo, hi = {"shorts": (8, 180), "longform": (10, 240), "montage": (4, 25), "manual": (1, 900)}.get(mode, (3, 60))
    clips = []
    for c in edl.get("clips", []):
        job = c.get("job") or default_job
        if job not in durations:
            continue
        s, e = max(0.0, float(c["start"])), min(float(durations[job]), float(c["end"]))
        if e - s < lo:
            continue
        e = min(e, s + hi)
        if any(x["job"] == job and s < x["end"] and e > x["start"] for x in clips):
            continue
        clips.append({**c, "job": job, "start": round(s, 2), "end": round(e, 2)})
    if not clips:
        raise ValueError("Tidak ada klip valid dari agent.")
    if mode == "shorts":
        clips.sort(key=lambda c: -float(c.get("score", 0)))
    edl["clips"] = clips
    return edl


def run_agent(provider: str, prompt: str, out_dir: Path, durations: dict, mode: str,
              default_job: str | None = None) -> dict | None:
    (out_dir / "prompt.md").write_text(prompt, encoding="utf-8")
    if provider == "manual":
        log(f"Prompt ditulis ke {out_dir / 'prompt.md'}. Tulis hasilnya ke {out_dir / 'edl.json'}, lalu jalankan lagi.")
        return None
    last_err = None
    for attempt in range(2):
        log(f"Agent ({provider}) memilih momen... (percobaan {attempt + 1})")
        raw = ask(provider, prompt)
        (out_dir / "agent_raw.txt").write_text(raw, encoding="utf-8")
        try:
            parsed = extract_json(raw)
            if isinstance(parsed, dict) and parsed.get("clips") == []:
                log("Agent: tidak ada momen yang layak.")
                return {"title": parsed.get("title", ""), "clips": []}
            edl = validate(parsed, durations, mode, default_job)
            save_json(out_dir / "edl.json", edl)
            log(f"Agent memilih {len(edl['clips'])} klip.")
            return edl
        except (ValueError, KeyError, TypeError, json.JSONDecodeError) as e:
            last_err = e
            prompt += "\n\nRespons sebelumnya tidak valid. Balas HANYA JSON valid sesuai skema."
    raise SystemExit(f"Agent gagal menghasilkan EDL valid: {last_err}")


def translate_lines(provider: str, lines: list[str], target: str) -> list[str]:
    """Translate caption lines 1:1 (keeps slang/gamer tone). Returns same length list."""
    if not lines or provider == "manual":
        return lines
    prompt = (f"Terjemahkan setiap baris subtitle stream game berikut ke bahasa {target}. Gaya santai seperti subtitle "
              f"clipper, pertahankan slang/umpatan ringan, nama, dan istilah game. Balas HANYA JSON array string dengan "
              f"jumlah elemen PERSIS {len(lines)}, urutan sama.\n\n" + json.dumps(lines, ensure_ascii=False))
    for _ in range(2):
        try:
            out = extract_json(ask(provider, prompt))
            if isinstance(out, list) and len(out) == len(lines):
                return [str(x) for x in out]
        except (ValueError, json.JSONDecodeError):
            pass
    log("Terjemahan gagal, pakai caption asli.")
    return lines
