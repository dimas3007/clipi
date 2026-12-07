# Tutorial AI Clipper

## 0. Menyalakan aplikasi

Buka PowerShell di folder proyek lalu jalankan:

```powershell
.venv\Scripts\python clipper.py serve
```

Buka **http://localhost:8765** di browser. Biarkan jendela PowerShell tetap terbuka selama memakai aplikasi
(proses render berjalan di situ). Kalau halaman terlihat lama/aneh setelah update, tekan **Ctrl+F5**.

## Peta menu

| Menu | Isi |
|---|---|
| **Sources** | Stream, VOD, klip viral, live yang kamu tambahkan. Tiap source punya Shorts sendiri, kotak *Ask the agent*, dan daftar *Made from this source*. |
| **Compilations** | Semua video gabungan: *Short montage*, *Countdown*, *Long video*. Tombol **+ New compilation** untuk membuat baru. |
| **Library** | Semua video yang sudah dirender (Shorts, montage, countdown, long video). Filter tipe dan Indonesia/International, putar, download, copy caption. |
| **Scout trending** | Cari stream/video GTA 6 yang sedang ramai. |

## 1. Membuat klip dari link

1. Di halaman **Proyek**, tempel link YouTube/Twitch/X di kolom besar.
2. (Opsional) klik **Pengaturan**:
   - **Jumlah klip**: biarkan *Otomatis* (agent ambil semua momen yang bagus).
   - **Format**: *Otomatis* = facecam di atas + gameplay di bawah (kalau ada facecam).
   - **Mode edit**: *Simple* (hook + subtitle) atau *Advance* (+ SFX, meme, zoom, shake).
   - **Branding / watermark**: *Otomatis* (Windah otomatis Motion Klip), **Motion Klip**, atau *Tanpa branding*.
   - **Bahasa**: *Otomatis* (kreator Indonesia = Indonesia, lainnya = English).
3. Klik **Buat klip**. Kartu proyek muncul; klik untuk melihat progres.
4. Klip muncul **satu per satu** di tab **Klip** begitu siap. Tidak perlu menunggu semuanya.

Stream yang masih **LIVE**: centang *Stream sedang LIVE* sebelum klik Buat klip.

## 2. Mengedit klip (sebelum render)

1. Buka proyek, klik **Edit** pada kartu klip.
2. Preview di kiri langsung berubah saat kamu mengetik (belum dirender).
3. Tab di kanan:
   - **Teks**: hook di layar, judul upload, caption posting, deskripsi, hashtag.
   - **Subtitle**: perbaiki teks subtitle per baris (klik di luar kotak untuk menerapkan).
   - **Potong**: geser mulai/selesai (tombol −1, −0.2, +0.2, +1) atau klik **Mulai** / **Akhiri** di kalimat transkrip.
   - **Layout**: Streamer / Blur / Crop, dan **Branding** (Motion Klip / Tanpa) untuk klip ini saja.
   - **Efek**: lihat/hapus efek, atau minta agent membuat ulang efek.
4. Klik **Simpan**. Kalau potongan atau layout diubah, video preview diproses ulang (beberapa detik sampai 1 menit).

## 3. Render

- **Satu klip**: di editor klik **Render klip ini** (atau **Simpan & render** kalau ada perubahan),
  atau di kartu klip klik **Render**.
- **Semua klip proyek**: di halaman proyek klik **Render semua** (kanan atas).
- **Render ulang** setelah mengedit: cukup klik tombol render lagi; file lama ditimpa versi baru.
- Progres terlihat di baris status proyek ("Render ...") dan di tombol **Log** kiri bawah.
- Satu Short ±1 menit butuh sekitar 2-6 menit (lebih lama kalau ada download besar berjalan, karena HDD F:).

Tombol render abu-abu (tidak bisa diklik) artinya proyek itu sedang memproses sesuatu. Tunggu status
jadi *Siap* / *Selesai*.

## 4. Mengambil hasil

Tab **Hasil render** di proyek:
- **MP4**: unduh video.
- **Thumbnail**: unduh gambar sampul.
- **Salin caption**: caption posting + hashtag siap tempel.

File juga ada di folder `out\<id proyek>\` (`.mp4`, `.jpg`, dan `.txt` berisi judul, deskripsi, caption, hashtag, kredit).

## 5. Watermark Motion Klip

- Klip **Windah Basudara** otomatis memakai Motion Klip: watermark banner, outro 4 detik di akhir,
  dan hashtag wajib `#windahbasudara #GTAVI #windahGTAVI #motionklip #ezklip`.
- Untuk video lain: pilih **Branding = Motion Klip** di *Pengaturan* sebelum membuat klip,
  atau di editor tab **Layout** untuk klip tertentu. Lalu render (ulang).
- Mematikan: pilih **Tanpa branding**.
- File asset ada di `assets\watermark_motionklip.png` dan `assets\outro_motionklip.mp4`;
  aturannya di `config\campaigns.json` (bisa ditambah preset program clipper lain).

Aturan campaign Motion Klip yang tetap harus kamu cek sendiri sebelum upload: kliplah momen Windah main
GTA VI (ada gameplay), tanpa narasi negatif/SARA, dan upload mulai 18 November.

## 6. Kandidat momen (pilih sendiri)

Tab **Kandidat momen** di proyek: daftar momen yang terdeteksi dari sinyal (suara, chat, heatmap).
Klik **Putar momen ini** untuk menonton, lalu **+ Jadikan klip** untuk menambahkannya ke daftar klip.

## 7. Scout dan kompilasi

- **Scout trending**: klik *Cari sekarang* untuk melihat stream/video GTA 6 yang sedang ramai (Indonesia dan luar),
  lalu **Klip** / **Klip live**. Centang beberapa untuk *Kompilasi dari terpilih*.
- **Kompilasi**: isi tema, pilih cari otomatis atau tempel link, lalu *Buat kompilasi*.

### Agent mode (ketik permintaan)

Di halaman proyek stream/video ada kotak **Ask the agent**. Tulis permintaan bebas, contoh:

- `cariin semua momen windah dikejar polisi`: agent menambah klip Shorts baru ke proyek ini.
- `buatin short 60 detik momen kocak windah main gta 6`: agent membuat proyek montage baru (tombol **Open**).
- `buatin short 45 detik reaksi windah lihat map gta 6`: montage dari bagian transkrip yang membahas map.
- `buatin video youtube 12 menit dari stream ini`: video panjang dengan chapter.
- `gabungin reaksi pertama windah dan kai cenat`: agent boleh memakai proyek lain yang sudah dianalisis.

Hasil montage/video panjang muncul sebagai proyek baru: cek preview, edit, lalu **Render all**.
Dari Antigravity / Claude (MCP): tool `agent_request(job_id, prompt)` melakukan hal yang sama, dan
`make_compilation(..., style="montage"|"longform", focus="best"|"first"|"topic", instruction="...")` untuk kontrol penuh.

### Mengedit kompilasi

Buka kompilasi di menu **Compilations**:
- **Video details** (atas): player video utuh, judul/caption/hashtag, **Layout** (16:9 atau 9:16), dan
  **Make portrait version (Shorts)** untuk membuat salinan 9:16.
- Tab **Segments**: **Remove** membuang segmen dari video (ada **Undo remove**), panah **↑ ↓** mengubah urutan,
  **Edit segment** untuk trim, teks di layar, subtitle, dan layout segmen itu.
- Setelah selesai, klik **Render video**.

### Short montage (satu Shorts berisi banyak potongan)

Menu **Compilations & long videos**, pilih **Short montage (multi-clip)**, atur *Target length (seconds)*, centang satu
atau beberapa proyek. Preset: *Funny moments short*, *GTA 6 map reactions short*. Lewat perintah:
`.venv\Scripts\python clipper.py compile "Momen kocak Windah main GTA 6" <id> --montage --seconds 60`

### Video panjang (YouTube 16:9, dengan chapter)

Menu **Compilations & long videos**, pilih **Long video (YouTube, chapters)**. Tiga preset siap pakai:

| Preset | Contoh tema | Sumber | Momen |
|---|---|---|---|
| One streamer playing GTA 6 | Momen Windah main GTA 6 | centang 1 proyek stream | Best moments |
| Streamer reactions playing GTA 6 | Reaksi streamer pertama kali main GTA 6 | centang beberapa proyek | First reactions |
| GTA 6 features | Fitur-fitur baru GTA 6 | satu atau beberapa proyek | About the topic |

- **Target length**: perkiraan total menit. Agent memilih segmen 25 detik sampai 3 menit dan mengelompokkannya ke chapter.
- **About the topic**: agent membuat kata kunci dari tema (Indonesia, Inggris, slang), lalu mencari bagian transkrip yang
  membahasnya. Paling bagus untuk stream yang punya auto-caption YouTube.
- Hasil: hook besar hanya di awal video, judul chapter muncul di kiri atas tiap chapter baru, subtitle di bawah.
- File `.txt` berisi judul, deskripsi dengan **timestamp chapter YouTube** (mulai `00:00`), dan hashtag.
- Motion Klip di video 16:9: watermark otomatis jadi logo di pojok kanan atas; outro 9:16 dilewati.
- Render video panjang lama: kira-kira 4 sampai 6 menit render per 1 menit video di GTX 1650.

## 8. Lewat perintah (alternatif tanpa UI)

```powershell
# Klip dari link (tanpa render, edit dulu di UI)
.venv\Scripts\python clipper.py run "<link>" --no-render

# Dengan Motion Klip dan mode advance
.venv\Scripts\python clipper.py run "<link>" --branding motionklip --edit advanced

# Render ulang semua klip satu proyek
.venv\Scripts\python clipper.py render <id proyek>

# Kompilasi reaksi pertama dari beberapa proyek
.venv\Scripts\python clipper.py compile "Reaksi pertama main GTA 6" <id1> <id2> --focus first

# Video panjang 12 menit dari satu stream / fitur GTA 6 dari beberapa stream
.venv\Scripts\python clipper.py compile "Momen Windah main GTA 6" <id> --long --minutes 12
.venv\Scripts\python clipper.py compile "Fitur-fitur baru GTA 6" <id1> <id2> --long --focus topic
```

ID proyek terlihat di alamat browser saat membuka proyek, mis. `#/project/youtube_45r3oyaxvfe`.

## Masalah umum

| Gejala | Solusi |
|---|---|
| Halaman tidak berubah setelah update | Ctrl+F5 |
| Tombol render abu-abu | Proyek sedang diproses, tunggu status Siap/Selesai |
| Render sangat lama | Ada download/analisis besar di latar (HDD sibuk); tunggu atau render nanti |
| YouTube error "confirm you're not a bot" | Perbarui `.cache\youtube_cookies.txt` (ekspor ulang dari Chrome) |
| Watermark tidak muncul | Cek Branding = Motion Klip / Otomatis, lalu render ulang |
