"""AI clipper: link/stream -> viral moments (agent) -> Remotion edit -> local GPU render.

  python clipper.py run <url> [opsi]                    satu video / VOD stream (panjang juga)
  python clipper.py live <url> [--interval 600]         klip stream yang SEDANG live
  python clipper.py compile "<tema>" --search [--videos 6] | compile "<tema>" <url|job> <url|job> ...
  python clipper.py compile "<tema>" <url|job> ... --long [--minutes 12] [--focus best|first|topic]
  python clipper.py scout [--region id|global|all] [--auto 3] [--competition]
  python clipper.py render <job_id|compilation_slug>
  python clipper.py serve                               UI web di http://localhost:8765
"""
import argparse
import sys
import urllib.parse

from pipeline import jobs, live, scout
from pipeline.common import JOBS, OUT, log


def count_arg(v: str):
    return v if v == "auto" else int(v)


def add_common(p: argparse.ArgumentParser) -> None:
    p.add_argument("--count", type=count_arg, help="jumlah klip, atau auto (default: semua momen bagus)")
    p.add_argument("--format", choices=["auto", "streamer", "vertical", "crop", "horizontal"],
                   help="auto = facecam di atas + gameplay di bawah bila facecam terdeteksi, selain itu 9:16 blur")
    p.add_argument("--provider", choices=["claude", "gemini", "manual"])
    p.add_argument("--lang", help="bahasa hook/judul/caption (default auto: Indonesia untuk kreator ID, English lainnya)")
    p.add_argument("--src-lang", help="kode bahasa video untuk Whisper (en, id, ...)")
    p.add_argument("--translate", help="auto (default: bahasa selain id/en -> Indonesia), id, en, atau none")
    p.add_argument("--whisper", help="small | medium | large-v3")
    p.add_argument("--captions", choices=["auto", "asr", "whisper"], help="sumber caption (default auto)")
    p.add_argument("--encoder", choices=["nvenc", "x264"])
    p.add_argument("--max-height", type=int)
    p.add_argument("--no-chat", action="store_true", help="lewati download chat")
    p.add_argument("--no-thumbnail", action="store_true")
    p.add_argument("--no-censor", action="store_true", help="jangan sensor kata kasar di caption")
    p.add_argument("--edit", choices=["simple", "advanced"], help="advanced = agent menambah SFX, meme, zoom, shake")
    p.add_argument("--branding", help="auto (preset sesuai channel), none, atau id preset di config/campaigns.json")


def opts_from(a) -> dict:
    o = {k: getattr(a, k, None) for k in ("count", "format", "provider", "lang", "src_lang", "translate", "captions", "edit", "branding",
                                          "whisper", "encoder", "max_height")}
    if getattr(a, "mode", None):
        o["mode"] = a.mode
    if getattr(a, "no_chat", False):
        o["chat"] = False
    if getattr(a, "no_censor", False):
        o["censor"] = False
    if getattr(a, "no_thumbnail", False):
        o["thumbnail"] = False
    return o


def cmd_run(a):
    outs = jobs.run_all(a.url, opts_from(a), repick=a.repick, no_render=a.no_render)
    for o in outs:
        print(f"  {o}")


def cmd_live(a):
    live.run_live(a.url, opts_from(a), interval=a.interval, max_rounds=a.max_rounds)


def cmd_compile(a):
    sources = a.sources
    if a.search:
        log(f"Cari video untuk '{a.topic}'...")
        found = scout.yt_search(a.topic, a.period, n=a.videos * 3)
        found = [f for f in found if not f["live"]]
        found.sort(key=lambda f: -(f.get("views") or 0))
        sources = [f["url"] for f in found[: a.videos]]
        for f in found[: a.videos]:
            log(f"  {f.get('views')} views | {f['channel']} | {f['title']}")
    if not sources:
        sys.exit("Tidak ada sumber. Beri URL/job id atau pakai --search.")
    opts = opts_from(a)
    opts.setdefault("count", None)
    opts.update({"focus": a.focus, "first_minutes": a.first_minutes,
                 "style": "longform" if a.long else ("montage" if a.montage else "countdown"),
                 "target_minutes": a.minutes, "target_seconds": a.seconds})
    outs = jobs.compile_sources(sources, a.topic, {**opts, "count": a.count or "auto"}, no_render=a.no_render,
                                repick=a.repick)
    for o in outs:
        print(f"  {o}")


def cmd_scout(a):
    items = scout.scout(a.region, a.limit, details=not a.fast, check_competition=a.competition)
    last = None
    for it in items:
        if it.get("region") != last:
            last = it.get("region")
            print(f"\n=== {'INDONESIA' if last == 'id' else 'LUAR NEGERI'} === (* = watchlist)")
            print(f"{'skor':>5}  {'status':<6} {'penonton/views':>14}  {'naik/jam':>9}  channel | judul")
        aud = f"{it.get('viewers') or 0:,} live" if it.get("live") else f"{it.get('views') or 0:,}"
        vel = f"{it['velocity_per_hour']:,}" if it.get("velocity_per_hour") else "-"
        star = "*" if it.get("watchlist") else " "
        print(f"{it['score']:>5}  {'LIVE' if it.get('live') else 'VOD':<6} {aud:>14}  {vel:>9} {star}"
              f"{it.get('channel')} | {(it.get('title') or '')[:65]}")
        print(f"       {it['url']}")
    if a.auto:
        for it in [i for i in items if not i.get("live")][: a.auto]:
            log(f"Auto clip: {it['url']}")
            try:
                jobs.run_all(it["url"], {"count": a.count or 3})
            except (SystemExit, Exception) as e:
                log(f"  gagal: {e}")


def cmd_render(a):
    from pipeline.jobs import COMPILATIONS, opts_with_defaults, render_outputs
    from pipeline.common import load_json
    target = JOBS / a.target if (JOBS / a.target).exists() else COMPILATIONS / a.target
    if not target.exists():
        sys.exit(f"Tidak ditemukan: {a.target}")
    opts = opts_with_defaults(load_json(target / "options.json"))
    if a.encoder:
        opts["encoder"] = a.encoder
    out = OUT / a.target if target.parent == JOBS else OUT / "compilations" / a.target
    for o in render_outputs(target, out, opts):
        print(f"  {o}")


def cmd_serve(a):
    import uvicorn
    print(f"UI: http://localhost:{a.port}")
    uvicorn.run("server.app:app", host="127.0.0.1", port=a.port, log_level="warning")


def main():
    ap = argparse.ArgumentParser(description="AI clipper")
    sub = ap.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("run", help="proses satu link video/VOD")
    r.add_argument("url")
    r.add_argument("--mode", choices=["shorts", "compilation"])
    add_common(r)
    r.add_argument("--repick", action="store_true", help="paksa agent pilih ulang momen")
    r.add_argument("--no-render", action="store_true", help="berhenti setelah props siap (preview di UI)")
    r.set_defaults(func=cmd_run)

    lv = sub.add_parser("live", help="klip stream yang sedang live")
    lv.add_argument("url")
    lv.add_argument("--interval", type=int, default=600, help="detik antar ronde analisis")
    lv.add_argument("--max-rounds", type=int, default=0, help="berhenti setelah N ronde (0 = sampai stream selesai)")
    add_common(lv)
    lv.set_defaults(func=cmd_live)

    c = sub.add_parser("compile", help="kompilasi dari banyak video")
    c.add_argument("topic", help='tema, mis. "first reaction gta 6"')
    c.add_argument("sources", nargs="*", help="URL atau job id")
    c.add_argument("--search", action="store_true", help="cari sumber otomatis di YouTube berdasarkan tema")
    c.add_argument("--videos", type=int, default=5, help="jumlah video sumber saat --search")
    c.add_argument("--period", choices=["today", "week"], default="week")
    c.add_argument("--focus", choices=["best", "first", "topic"], default="best",
                   help="first = reaksi pertama kali main (awal tiap stream); topic = bagian yang membahas tema "
                        "(mis. fitur GTA 6, dicari dari transkrip)")
    c.add_argument("--long", action="store_true",
                   help="video YouTube panjang 16:9 dengan chapter (bukan kompilasi countdown)")
    c.add_argument("--minutes", type=float, default=12, help="target durasi video panjang (menit, minimal 10)")
    c.add_argument("--montage", action="store_true",
                   help="satu Shorts vertikal berisi banyak potongan cepat bertema (mis. momen kocak)")
    c.add_argument("--seconds", type=float, default=60, help="target durasi montage (detik)")
    c.add_argument("--first-minutes", type=int, default=75, help="seberapa jauh dari awal stream untuk --focus first")
    add_common(c)
    c.add_argument("--repick", action="store_true")
    c.add_argument("--no-render", action="store_true")
    c.set_defaults(func=cmd_compile)

    s = sub.add_parser("scout", help="cari stream/video trending")
    s.add_argument("--region", choices=["all", "id", "global"], default="all")
    s.add_argument("--limit", type=int, default=10, help="jumlah hasil per region")
    s.add_argument("--fast", action="store_true", help="tanpa ambil detail per video")
    s.add_argument("--competition", action="store_true", help="hitung clipper lain yang sudah upload")
    s.add_argument("--auto", type=int, default=0, help="langsung klip N VOD teratas")
    s.add_argument("--count", type=int)
    s.set_defaults(func=cmd_scout)

    rr = sub.add_parser("render", help="render ulang job/kompilasi")
    rr.add_argument("target")
    rr.add_argument("--encoder", choices=["nvenc", "x264"])
    rr.set_defaults(func=cmd_render)

    sv = sub.add_parser("serve", help="jalankan UI web lokal")
    sv.add_argument("--port", type=int, default=8765)
    sv.set_defaults(func=cmd_serve)

    a = ap.parse_args()
    a.func(a)


if __name__ == "__main__":
    main()
