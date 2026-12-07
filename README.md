# AI Clipper

Clipper agentic untuk stream dan video: cari yang sedang trending, temukan momen paling berpotensi viral,
edit dengan Remotion, render lokal (GPU NVIDIA bila ada, CPU bila tidak). Mendukung Shorts terpisah, kompilasi dari banyak video,
dan stream yang masih live.

## Isi

| Fitur | Perintah / tempat |
|---|---|
| Klip dari satu video atau VOD stream (berjam-jam) | `clipper.py run <url>` |
| Klip stream yang sedang LIVE (rekam + klip tiap interval) | `clipper.py live <url>` |
| Kompilasi dari banyak video (cari otomatis atau link sendiri) | `clipper.py compile "<tema>" --search` |
| Cari stream/video trending (YouTube, watchlist, Twitch) | `clipper.py scout` |
| UI web lokal dengan preview Remotion Player | `clipper.py serve` lalu buka http://localhost:8765 |
| Server MCP untuk Antigravity / Claude Code | `server/mcp_server.py` (contoh: `mcp.example.json`) |

## Setup sekali

Butuh:
- **Python 3.11+**, **Node.js 18+**, **FFmpeg** (ada di PATH), **deno** (dipakai yt-dlp untuk tantangan JS YouTube).
- Salah satu agent pemilih momen: **Gemini API key** (gratis di https://aistudio.google.com/apikey) atau
  CLI `claude` yang sudah login.
- GPU NVIDIA opsional. Dengan GPU: Whisper dan encode video pakai GPU. Tanpa GPU: otomatis pakai CPU (lebih lambat).

```powershell
git clone https://github.com/dimas3007/clipi.git
cd clipi
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
cd remotion; npm install; cd ..
cd ui; npm install; npm run build; cd ..
copy .env.example .env
```

Lalu isi `.env`: `CLIPPER_PROVIDER=gemini` dan `GEMINI_API_KEY=...`. Login YouTube: isi
`YTDLP_COOKIES_BROWSER=firefox` (baca cookie dari browser yang sudah login YouTube; Chrome di Windows sering diblokir), atau ekspor cookies.txt
dari browser sendiri ke `.cache\youtube_cookies.txt`. Jangan pernah commit `.env` atau `.cache\`.

Jalankan: `.venv\Scripts\python clipper.py serve`, buka http://localhost:8765.

Semua cache dan file sementara (model Whisper, bundle Remotion, temp) disimpan di `.cache\` dan `.tmp\` di folder proyek, bukan di C:.

### Pakai dari Antigravity (Gemini)

1. Buka folder repo di Antigravity. Agent membaca `GEMINI.md` / `AGENTS.md` untuk konteks proyek.
2. Daftarkan server MCP: di panel Agent, menu `...` > MCP Servers > Manage MCP Servers > View raw config,
   tempel isi `mcp.example.json` dan ganti `C:/path/to/clipi` dengan lokasi repo. Simpan, lalu refresh.
3. Minta ke agent, misalnya: "scout stream GTA 6 Indonesia terbaru, analisis yang teratas, pilih 5 momen
   terbaik, jangan render dulu". Agent bisa memakai pemilih bawaan (`auto_pick`, pakai `CLIPPER_PROVIDER`)
   atau memilih sendiri lewat `get_candidates` + `set_clips` (set `CLIPPER_PROVIDER=manual` agar tidak ada
   panggilan LLM tambahan dari pipeline).

## Cara kerja untuk stream panjang

```
link ─┬─ jalur cepat: metadata, auto-caption YouTube, audio saja, replay chat   (1-2 menit)
      │     └─ sinyal per detik: lonjakan suara, lonjakan chat, chat ketawa/kaget, heatmap "most replayed"
      │     └─ 10-50 kandidat momen + digest chat + teks caption
      │     └─ agent memilih momen (judul, hook, deskripsi, hashtag, alasan, skor)
      └─ jalur latar: download video penuh 1080p H.264 (paralel)
                        └─ Whisper GPU hanya di klip terpilih (timing per kata, batas klip dipaskan ke kalimat)
                        └─ potong FFmpeg CUDA + NVENC, layout facecam/blur
                        └─ Remotion: hook, caption kata per kata, ranking, kredit
                        └─ encode NVENC + thumbnail + teks upload
```

- Auto-caption YouTube dipakai untuk membaca seluruh stream secara instan, dan juga untuk caption di video
  (lebih akurat daripada Whisper untuk bahasa Indonesia gaul di atas suara game). Whisper dipakai bila caption tidak ada
  (Twitch, video tanpa caption) atau dengan `--captions whisper`.
- Caption berbahasa selain Indonesia/Inggris otomatis diterjemahkan ke Indonesia (`--translate auto`, default).
  `--translate id` menerjemahkan semua termasuk Inggris, `--translate none` mematikan.
- Chat yang meledak dengan `wkwk`, `KEKW`, `anjir`, `WTF` diberi bobot lebih. Momen baca donasi diturunkan.
- Jendela 2 menit pertama stream (layar "starting soon") dilewati.

## Perintah

```powershell
# Shorts dari VOD stream, layout otomatis (facecam di atas bila terdeteksi)
.venv\Scripts\python clipper.py run "https://www.youtube.com/live/45r3OyaxvFE" --count 5

# Streamer luar negeri, caption diterjemahkan ke Indonesia
.venv\Scripts\python clipper.py run "<url>" --count 5 --translate id

# Stream yang sedang live: analisis tiap 10 menit, 2 klip per ronde (sampai stream selesai atau Ctrl+C).
# Tambahkan --src-lang id untuk streamer Indonesia bila metadata bahasanya kosong.
.venv\Scripts\python clipper.py live "<url>" --interval 600 --count 2 [--max-rounds 6]

# Kompilasi: cari 5 video terpopuler minggu ini untuk tema itu
.venv\Scripts\python clipper.py compile "first reaction gta 6" --search --videos 5 --count 8 --format horizontal

# Kompilasi dari link/job sendiri
.venv\Scripts\python clipper.py compile "windah vs miawaug" <url1> <url2>

# Scout trending (Indonesia saja), plus cek jumlah clipper lain
.venv\Scripts\python clipper.py scout --region id --competition

# Pilih ulang momen tanpa download ulang / render ulang
.venv\Scripts\python clipper.py run "<url>" --repick
.venv\Scripts\python clipper.py render <job_id atau slug kompilasi>
```

Opsi umum:

| Opsi | Nilai |
|---|---|
| `--format` | `auto` (default), `streamer`, `vertical` (blur), `crop`, `horizontal` |
| `--provider` | `claude` (default, CLI `claude`), `gemini` (`GEMINI_API_KEY`), `manual` |
| `--translate` | `auto` (default), `id`, `en`, `none` |
| `--lang` | bahasa hook/judul di layar, default Indonesia |
| `--whisper` | `small`, `medium` (default, aman untuk 4 GB VRAM), `large-v3` |
| `--captions` | `auto` (default: auto-caption YouTube bila ada), `asr`, `whisper` |
| `--encoder` | `nvenc` (default) atau `x264` |
| `--no-render` | berhenti setelah klip dipotong, lanjutkan preview/edit di UI |
| `--no-censor` | jangan sensor kata kasar di caption (default disensor, mis. `a****g`; audio tidak diubah) |

## UI web

`.venv\Scripts\python clipper.py serve` lalu buka http://localhost:8765.

- **Klip baru**: tempel link, pilih mode/format/agent, centang "LIVE" untuk stream yang sedang berjalan.
- **Job**: status per tahap, kartu klip dengan preview Remotion Player, edit start/end, hook, judul,
  hapus klip, tambah klip dari tab **Kandidat momen** (berisi transkrip + digest chat). Lalu "Simpan + siapkan preview"
  dan "Render semua".
- **Hasil render**: video, thumbnail, teks upload (judul, deskripsi, hashtag, kredit sumber).
- **Scout trending**: cari sekarang, klik "Klip" (VOD) atau "Klip live", atau centang beberapa lalu "Kompilasi dari terpilih".
- **Kompilasi**: tema + cari otomatis atau daftar link.

Pengembangan UI: `cd ui; npm run dev` (port 5173, proxy ke API 8765).

## MCP (agentic dengan Claude Code atau Antigravity)

Antigravity: lihat "Pakai dari Antigravity" di atas. Claude Code: salin `mcp.example.json` jadi `.mcp.json`
(ganti path-nya) untuk mendaftarkan server `clipper`. Buka Claude Code di folder ini (CLI `claude` atau tab Code
di aplikasi desktop), setujui server `clipper` saat diminta, lalu minta
misalnya: "cari 3 stream GTA 6 Indonesia paling ramai hari ini, analisis yang teratas, pilih 5 momen terbaik, render".

Tool: `scout_trending`, `analyze_video`, `job_status`, `get_candidates`, `get_transcript`, `set_clips`, `auto_pick`,
`render_job`, `make_compilation`, `list_jobs`, `get_outputs`.
Dengan `get_candidates` + `set_clips`, Claude sendiri yang menjadi editor; dengan `auto_pick`, agent bawaan yang memilih.

## Scout

Konfigurasi di `config/scout.json` (dibuat otomatis): kata kunci, query per region, watchlist streamer, batas minimum.
- YouTube: pencarian live (jumlah penonton live), video hari ini urut views, tab `/streams` channel di watchlist. Tanpa API key.
- Twitch: VOD channel watchlist via yt-dlp. Daftar stream live per kategori butuh API resmi Helix:
  set `TWITCH_CLIENT_ID` dan `TWITCH_CLIENT_SECRET` (gratis di dev.twitch.tv).
- Skor: penonton live / kecepatan views per jam, umur video, kecocokan kata kunci, watchlist, durasi, dikurangi jumlah clipper lain.

Jalankan berkala dengan Task Scheduler Windows, misalnya tiap jam:
`.venv\Scripts\python clipper.py scout --region all --auto 2`

## GPU (GTX 1650, 4 GB)

| Tahap | Perangkat |
|---|---|
| Whisper | CUDA `int8_float16` (fallback CPU otomatis) |
| Potong klip + layout | FFmpeg `-hwaccel cuda` + `h264_nvenc` |
| Gambar overlay | Chrome headless `--gl=angle` (tangkap frame tetap CPU) |
| Encode akhir | `h264_nvenc` |

Sumber AV1 tidak bisa di-decode GPU 16xx, jadi download memilih H.264. Video sumber disimpan sebagai `.mkv`
supaya merge tidak menulis ulang file multi-GB (penting di HDD).

### Disk: bottleneck utama di mesin ini

Drive F: berada di **Toshiba MQ04ABF100**, HDD laptop 2,5" ber-teknologi SMR. Setelah banyak tulis
(download multi-GB, ribuan frame JPEG), latensi tulisnya naik sampai ±0,8 detik per operasi.

| Kondisi F: | Render |
|---|---|
| tenang | ±15 fps (Shorts 1 menit ±2 menit) |
| ramai download / chat replay | 1–4 fps |
| setelah tulis besar (cache SMR penuh) | <1 fps |

CPU dan GPU sendiri menganggur saat itu. Opsi:
- Render setelah download selesai, jangan bersamaan.
- Arahkan file sementara render (frame JPEG, temp Chrome) ke drive lain yang bukan C:, misalnya D: (WDC, HDD biasa):
  ```powershell
  $env:CLIPPER_SCRATCH = "D:\clipper-scratch"
  ```
  Download, klip, dan hasil akhir tetap di folder proyek.
- Paling ideal: SSD terpisah untuk folder proyek.

## Struktur

```
clipper.py              CLI
pipeline/jobs.py        orkestrasi (dipakai CLI, API, MCP)
pipeline/ingest.py      yt-dlp: info, caption, audio, chat, video latar
pipeline/captions.py    auto-caption YouTube (json3) -> transkrip
pipeline/chat.py        parser chat + kata reaksi
pipeline/signals.py     skor per detik -> kandidat
pipeline/transcribe.py  faster-whisper GPU
pipeline/agent.py       prompt, provider, validasi EDL, terjemahan
pipeline/layout.py      deteksi facecam + filter layout
pipeline/build.py       snap batas, potong klip, props Remotion
pipeline/render.py      render Remotion + NVENC, thumbnail, metadata
pipeline/live.py        mode live
pipeline/scout.py       pencari trending
server/app.py           API + host UI
server/mcp_server.py    server MCP
remotion/src/           komposisi Main (video) dan Thumb (thumbnail)
ui/                     React + Remotion Player
jobs/<id>/              data kerja per video
compilations/<slug>/    data kerja kompilasi
out/                    hasil akhir (.mp4, .jpg, .json, .txt)
```

## Catatan

- Kebijakan "reused content" YouTube: tambah nilai (hook, caption, terjemahan, susunan kompilasi). Kredit sumber selalu tampil.
- Hormati streamer yang melarang re-upload; keluarkan dari watchlist.
- Upload otomatis belum ada: file `.txt`/`.json` di `out/` berisi judul, deskripsi, hashtag, dan kredit siap tempel.
