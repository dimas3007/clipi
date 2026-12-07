# Notes for AI coding agents (Antigravity / Gemini, Claude Code, others)

This repo is an AI clipper for game streams: it finds viral moments in long YouTube/Twitch streams and
renders Shorts, montages, countdown compilations and long 16:9 videos. Read `README.md` (setup) and
`TUTORIAL.md` (how the app is used) first.

## Layout

- `pipeline/`: Python core. `jobs.py` (analyze, pick, compile), `signals.py` (audio/chat/heatmap peaks),
  `scan.py` (LLM transcript scan, viewer comments, heartfelt/amazed moments), `agent.py` (prompts and the
  LLM call: `ask()` routes to Claude CLI or Gemini), `build.py` (cut clips, layout), `render.py` (Remotion +
  FFmpeg), `request.py` (free-text "agent mode" requests).
- `server/app.py`: FastAPI for the web UI (port 8765). `server/mcp_server.py`: MCP tools.
- `ui/`: React + Vite web UI (build with `npm run build`, served by the FastAPI server).
- `remotion/`: video compositions (captions, hooks, effects, thumbnails).
- `config/`: `scout.json` (topic, watchlist), `campaigns.json` (branding presets).
- Generated data lives in `jobs/`, `compilations/`, `out/` and is git-ignored.

## Running

- Python: always the venv, `.venv/Scripts/python` (Windows) or `.venv/bin/python`.
- UI + API: `python clipper.py serve`, then http://localhost:8765.
- CLI: `python clipper.py --help` (run, compile, scout, render, live).
- The LLM is chosen by `CLIPPER_PROVIDER` in `.env` (`gemini`, `claude` or `manual`).

## Using it as an agent through MCP

Register `server/mcp_server.py` as an MCP server (see `mcp.example.json`). Then either:
- let the built-in picker work: `analyze_video` then `auto_pick` (uses `CLIPPER_PROVIDER`), or
- be the editor yourself: `get_candidates` + `get_transcript`, then `set_clips`, then `render_job`.
`make_compilation` and `agent_request` handle compilations and free-text requests.

## Rules

- Never commit `.env`, `.cache/` (holds YouTube login cookies) or anything under `jobs/`, `out/`.
- Rendering is heavy: do not start renders the user did not ask for.
- UI text is English; LLM prompts are Indonesian on purpose (most creators are Indonesian).
