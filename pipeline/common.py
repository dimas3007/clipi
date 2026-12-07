import json
import os
import subprocess
import sys
from pathlib import Path

def _lower_priority() -> None:
    """Run below normal so the PC stays responsive while rendering. Child processes (node, Chrome,
    ffmpeg, the claude CLI) inherit the class. Set CLIPPER_PRIORITY=normal to turn it off."""
    if os.name != "nt" or os.environ.get("CLIPPER_PRIORITY", "low").lower() == "normal":
        return
    try:
        import ctypes
        from ctypes import wintypes
        BELOW_NORMAL_PRIORITY_CLASS = 0x4000
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.GetCurrentProcess.restype = wintypes.HANDLE
        k32.SetPriorityClass.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        k32.SetPriorityClass(k32.GetCurrentProcess(), BELOW_NORMAL_PRIORITY_CLASS)
    except Exception:
        pass


# Titles carry emoji; a redirected Windows console defaults to cp1252 and would crash on them.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

ROOT = Path(__file__).resolve().parent.parent
JOBS = ROOT / "jobs"
REMOTION = ROOT / "remotion"
REMOTION_PUBLIC = REMOTION / "public"
OUT = ROOT / "out"

# Keep every heavy write on the project drive, never C:. Child processes (yt-dlp, ffmpeg,
# npx remotion, headless Chrome) inherit these: Whisper models, Remotion bundles, temp files.
CACHE = ROOT / ".cache"


def _load_dotenv() -> None:
    """Project .env (KEY=VALUE lines) for machine-specific settings; real env vars win."""
    env = ROOT / ".env"
    if not env.exists():
        return
    for line in env.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"'))


_load_dotenv()
_lower_priority()  # after .env so CLIPPER_PRIORITY there is honored


def default_provider() -> str:
    """LLM that picks moments: claude (Claude Code CLI) | gemini (GEMINI_API_KEY) | manual. Set CLIPPER_PROVIDER."""
    return (os.environ.get("CLIPPER_PROVIDER") or "claude").strip().lower()


_NVENC: bool | None = None


def nvenc_ok() -> bool:
    """True when FFmpeg can encode with an NVIDIA GPU (h264_nvenc). CLIPPER_ENCODER=x264 forces the CPU."""
    global _NVENC
    if os.environ.get("CLIPPER_ENCODER", "").lower() == "x264":
        return False
    if _NVENC is None:
        try:
            r = subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=s=256x256:d=0.1", "-frames:v", "1",
                                "-c:v", "h264_nvenc", "-f", "null", "-"], capture_output=True, timeout=30)
            _NVENC = r.returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            _NVENC = False
    return _NVENC
# Scratch for render frames and temp files. Set CLIPPER_SCRATCH to a faster drive (not C:) when the
# project drive is a slow/SMR HDD: rendering writes thousands of small JPEG frames per clip.
TMP = Path(os.environ.get("CLIPPER_SCRATCH") or ROOT / ".tmp")
for _d in (CACHE, TMP):
    _d.mkdir(parents=True, exist_ok=True)
os.environ["HF_HOME"] = str(CACHE / "huggingface")
os.environ["HF_HUB_DISABLE_SYMLINKS_WARNING"] = "1"
os.environ["XDG_CACHE_HOME"] = str(CACHE)  # yt-dlp cache
for _k in ("TMP", "TEMP", "TMPDIR"):
    os.environ[_k] = str(TMP)
# Tools installed in the venv (deno for yt-dlp's YouTube JS challenges) must be on PATH for child processes.
_venv_bin = Path(sys.executable).parent
if str(_venv_bin) not in os.environ.get("PATH", ""):
    os.environ["PATH"] = str(_venv_bin) + os.pathsep + os.environ.get("PATH", "")


# The MCP server speaks JSON-RPC over stdout, so it switches all logging (and child process
# output) to stderr by calling use_stderr().
_LOG = sys.stdout
LOG_LINES: list[str] = []  # recent log lines, shown in the web UI


def use_stderr() -> None:
    global _LOG
    _LOG = sys.stderr


def log(msg: str) -> None:
    line = f"[clipper] {msg}"
    LOG_LINES.append(line)
    del LOG_LINES[:-300]
    print(line, file=_LOG, flush=True)


def run(cmd, capture: bool = False, cwd=None) -> subprocess.CompletedProcess:
    cmd = [str(c) for c in cmd]
    if not capture:
        print("  $ " + " ".join(cmd), file=_LOG, flush=True)
    return subprocess.run(
        cmd,
        check=True,
        cwd=cwd,
        stdout=None if capture or _LOG is sys.stdout else sys.stderr,
        capture_output=capture,
        text=capture,
        encoding="utf-8" if capture else None,
        errors="replace" if capture else None,
    )


def load_json(path: Path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def save_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)


def fmt_ts(sec: float) -> str:
    sec = int(sec)
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def setup_cuda_dlls() -> None:
    """faster-whisper (CTranslate2) on Windows needs cuBLAS + cuDNN DLLs on the search path.
    They come from the nvidia-cublas-cu12 / nvidia-cudnn-cu12 pip packages."""
    if sys.platform != "win32":
        return
    for mod_name in ("nvidia.cublas", "nvidia.cudnn"):
        try:
            mod = __import__(mod_name, fromlist=["_"])
        except ImportError:
            continue
        for base in mod.__path__:
            bin_dir = Path(base) / "bin"
            if bin_dir.is_dir():
                os.add_dll_directory(str(bin_dir))
                os.environ["PATH"] = str(bin_dir) + os.pathsep + os.environ.get("PATH", "")


CAMPAIGNS = ROOT / "config" / "campaigns.json"


def campaigns() -> dict:
    """{preset_id: rules}. Each preset may list "channels" it applies to automatically."""
    if not CAMPAIGNS.exists():
        return {}
    data = {k: v for k, v in load_json(CAMPAIGNS).items() if not k.startswith("_")}
    # Old format keyed by channel name: treat the key as the channel.
    return {k: ({**v, "channels": v.get("channels") or [k]}) for k, v in data.items()}


def campaign_for(channel: str | None, choice: str | None = "auto") -> dict:
    """Branding/campaign rules (watermark, outro, hashtags, brief) for a clip.
    choice: "auto" = the preset whose channels include `channel`; "none" = no branding; or a preset id."""
    presets = campaigns()
    # A preset marked "required" always applies to its channels (e.g. Motion Klip for every Windah short),
    # whatever was picked in the UI.
    for preset in presets.values():
        if preset.get("required") and channel and channel in preset.get("channels", []):
            return preset
    if choice in (None, "", "auto"):
        for preset in presets.values():
            if channel and channel in preset.get("channels", []):
                return preset
        return {}
    if choice == "none":
        return {}
    return presets.get(choice, {})


def account_lang(info: dict) -> str:
    """'id' for Indonesian creators (posted on the Indonesian account), else 'en'."""
    if (info.get("language") or "").startswith("id"):
        return "id"
    scout_cfg = ROOT / "config" / "scout.json"
    if scout_cfg.exists():
        for w in load_json(scout_cfg).get("watchlist", []):
            if w.get("region") == "id" and w.get("name", "").lower() == (info.get("channel") or "").lower():
                return "id"
    return "en"


# YouTube sometimes demands sign-in ("confirm you're not a bot") after many requests. With the user's
# consent yt-dlp can use their YouTube session: a cookies.txt export (YTDLP_COOKIES, default
# .cache/youtube_cookies.txt) or a browser profile (YTDLP_COOKIES_BROWSER, e.g. "firefox").
def ytdlp_auth_args() -> list[str]:
    cookie_file = Path(os.environ.get("YTDLP_COOKIES") or CACHE / "youtube_cookies.txt")
    if cookie_file.exists():
        return ["--cookies", str(cookie_file)]
    if os.environ.get("YTDLP_COOKIES_BROWSER"):
        return ["--cookies-from-browser", os.environ["YTDLP_COOKIES_BROWSER"]]
    return []


def ytdlp_auth_opts() -> dict:
    """Same as ytdlp_auth_args, for the yt_dlp Python API."""
    args = ytdlp_auth_args()
    if args[:1] == ["--cookies"]:
        return {"cookiefile": args[1]}
    if args[:1] == ["--cookies-from-browser"]:
        return {"cookiesfrombrowser": (args[1],)}
    return {}
