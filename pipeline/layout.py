"""Frame layouts. Detects a streamer facecam (static face position across the video) for the
classic 'facecam on top, gameplay below' Shorts layout."""
from pathlib import Path

from .common import load_json, log, run, save_json

W, H = 1080, 1920
TOP_H = 640           # facecam panel height in the streamer layout
BOT_H = H - TOP_H     # gameplay panel


def probe_size(src: Path) -> tuple[int, int]:
    res = run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height",
               "-of", "csv=p=0", str(src)], capture=True)
    # MPEG-TS lists the stream again under its program, so take the first non-empty line.
    line = next(x for x in res.stdout.splitlines() if x.strip())
    w, h = line.strip().split(",")[:2]
    return int(w), int(h)


def _even(x: float) -> int:
    return max(2, int(round(x / 2)) * 2)


def detect_facecam(src: "Path | list[Path]", ranges: list[tuple[float, float]], cache: Path) -> dict | None:
    """Returns {"x","y","w","h"} facecam box in source pixels, or None. Looks for a face that stays in
    the same spot in most sampled frames (a webcam overlay), ignoring faces that move (game characters)."""
    if cache.exists():
        return load_json(cache).get("box")
    import cv2
    import numpy as np

    # One full source, or several clip sections of a long stream (sampled together).
    srcs = src if isinstance(src, list) else [src]
    sw, sh = probe_size(srcs[0])
    cascade = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
    boxes = []
    n = 0
    per = max(8, 40 // len(srcs))
    for path in srcs:
        cap = cv2.VideoCapture(str(path))
        fps = cap.get(cv2.CAP_PROP_FPS) or 30
        dur = (cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0) / fps
        # A facecam overlay is in the same place for the whole stream: sample evenly across it,
        # plus a few frames inside the chosen clips.
        times = [dur * (0.05 + 0.9 * i / (per - 1)) for i in range(per)] if dur > 5 else []
        for s, e in (ranges if len(srcs) == 1 else []):
            times += [s + (e - s) * f for f in (0.3, 0.7)]
        for t in times:
            cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000)
            ok, frame = cap.read()
            if not ok:
                continue
            n += 1
            scale = 640 / frame.shape[1]
            small = cv2.resize(frame, (640, int(frame.shape[0] * scale)))
            gray = cv2.equalizeHist(cv2.cvtColor(small, cv2.COLOR_BGR2GRAY))
            faces = cascade.detectMultiScale(gray, scaleFactor=1.08, minNeighbors=4, minSize=(24, 24))
            for (x, y, w, h) in faces:
                boxes.append((x / scale, y / scale, w / scale, h / scale))
        cap.release()

    result = None
    if boxes and n:
        # Cluster by center. The streamer moves a bit inside the webcam frame, so allow ~10% of the
        # width; game characters move all over and never form a cluster this dense.
        best = []
        for b in boxes:
            cx, cy = b[0] + b[2] / 2, b[1] + b[3] / 2
            group = [o for o in boxes if abs(o[0] + o[2] / 2 - cx) < sw * 0.10 and abs(o[1] + o[3] / 2 - cy) < sh * 0.14]
            if len(group) > len(best):
                best = group
        fw_med = float(np.median([b[2] for b in best])) if best else 0
        cxr = float(np.median([(b[0] + b[2] / 2) / sw for b in best])) if best else 0.5
        cyr = float(np.median([(b[1] + b[3] / 2) / sh for b in best])) if best else 0.5
        # A webcam overlay is small and sits near an edge/corner; a big or central steady face is a game
        # character in a cutscene, which must not become the "facecam" panel.
        near_edge = cxr <= 0.3 or cxr >= 0.7 or cyr <= 0.25 or cyr >= 0.7
        if len(best) >= max(4, n * 0.2) and fw_med <= sw * 0.12 and near_edge:
            fx, fy, fw, fh = np.median(np.array(best), axis=0)
            # Expand face -> facecam panel with the top panel's aspect ratio.
            pw = fw * 3.6
            ph = pw * TOP_H / W
            cx, cy = fx + fw / 2, fy + fh / 2 + fh * 0.35
            pw, ph = min(pw, sw), min(ph, sh)
            x = min(max(0, cx - pw / 2), sw - pw)
            y = min(max(0, cy - ph / 2), sh - ph)
            result = {"x": _even(x), "y": _even(y), "w": _even(pw), "h": _even(ph), "hits": len(best), "samples": n}
    save_json(cache, {"box": result, "source": [sw, sh]})
    log(f"Facecam: {'terdeteksi ' + str(result) if result else 'tidak terdeteksi'}")
    return result


def _faces(frames, cascade):
    """Haar faces per frame, in source pixels."""
    import cv2
    boxes = []
    for frame in frames:
        # 960 px wide: webcam faces are small (often under 60 px at 1080p) and get lost at 640.
        scale = 960 / frame.shape[1]
        small = cv2.resize(frame, (960, int(frame.shape[0] * scale)))
        gray = cv2.equalizeHist(cv2.cvtColor(small, cv2.COLOR_BGR2GRAY))
        for (x, y, w, h) in cascade.detectMultiScale(gray, scaleFactor=1.06, minNeighbors=4, minSize=(22, 22)):
            boxes.append((x / scale, y / scale, w / scale, h / scale))
    return boxes


def _panel_border(frames, face):
    """The webcam overlay's real rectangle around `face` (x, y, w, h in source px).
    Gameplay changes from frame to frame but the overlay's border stays put, so edges averaged over
    many frames are strong exactly on that border. Returns (x, y, w, h) or None."""
    import cv2
    import numpy as np
    sh, sw = frames[0].shape[:2]
    s = 640 / sw
    hh = int(sh * s)
    ex = np.zeros((hh, 640), np.float32)
    ey = np.zeros_like(ex)
    for f in frames:
        g = cv2.cvtColor(cv2.resize(f, (640, hh)), cv2.COLOR_BGR2GRAY).astype(np.float32)
        ex += np.abs(cv2.Sobel(g, cv2.CV_32F, 1, 0, ksize=3))
        ey += np.abs(cv2.Sobel(g, cv2.CV_32F, 0, 1, ksize=3))
    ex /= len(frames)
    ey /= len(frames)
    fx, fy, fw, fh = [v * s for v in face]
    x0, x1 = int(max(0, fx - 5 * fw)), int(min(640, fx + 6 * fw))
    y0, y1 = int(max(0, fy - 1.5 * fh)), int(min(hh, fy + 3.5 * fh))
    row = ey[:, x0:x1].mean(axis=1)
    col = ex[y0:y1, :].mean(axis=0)

    def strongest(profile, lo, hi, frame_edge):
        # Panels flush with the frame edge have no border line: the frame edge is the border.
        if lo <= 2 or hi >= len(profile) - 2:
            fallback = frame_edge
        else:
            fallback = None
        lo, hi = int(max(0, lo)), int(min(len(profile), hi))
        if hi - lo >= 3:
            seg = profile[lo:hi]
            k = int(np.argmax(seg))
            if seg[k] > 2.2 * (np.median(profile[max(0, lo - 20):hi + 20]) + 1e-3):
                return lo + k
        return fallback

    top = strongest(row, fy - 3 * fh, fy - fh * 0.2, 0)
    bot = strongest(row, fy + fh * 1.2, fy + fh + 3.5 * fh, hh)
    left = strongest(col, fx - 7 * fw, fx - fw * 0.3, 0)
    right = strongest(col, fx + fw * 1.3, fx + fw + 7 * fw, 640)
    if sum(v is not None for v in (top, bot, left, right)) < 3:
        return None
    top = top if top is not None else max(0, fy - 1.2 * fh)
    bot = bot if bot is not None else min(hh, fy + fh + 1.5 * fh)
    left = left if left is not None else max(0, fx - 1.5 * fw)
    right = right if right is not None else min(640, fx + fw + 1.5 * fw)
    w, h = right - left, bot - top
    # Sanity: a webcam panel is wider than the face and not most of the screen.
    if w < 1.8 * fw or h < 1.5 * fh or w > 0.6 * 640 or h > 0.6 * hh:
        return None
    return left / s, top / s, w / s, h / s


def _fit_panel(panel, face, sw, sh):
    """Crop the panel to the top-slot aspect (1080x640), keeping the face centered."""
    px, py, pw, ph = panel
    fx, fy, fw, fh = face
    ratio = TOP_H / W
    cx, cy = fx + fw / 2, fy + fh / 2
    if ph / pw > ratio:      # taller than the slot: keep the width, cut height around the face
        h = pw * ratio
        y = min(max(py, cy - h / 2), py + ph - h)
        x, w = px, pw
    else:                    # wider: keep the height, cut width around the face
        w = ph / ratio
        x = min(max(px, cx - w / 2), px + pw - w)
        y, h = py, ph
    x, y = max(0, x), max(0, y)
    w, h = min(w, sw - x), min(h, sh - y)
    return {"x": _even(x), "y": _even(y), "w": _even(w), "h": _even(h)}


def detect_clip_facecam(src: Path, t0: float, t1: float, cache: Path) -> dict | None:
    """Facecam box for one clip, from that clip's own frames: streamers move or resize their webcam
    overlay during long streams, so one box per stream is not enough. Cached per clip."""
    if cache.exists():
        return load_json(cache).get("box")
    import cv2
    import numpy as np
    cap = cv2.VideoCapture(str(src))
    frames = []
    n = 16
    for i in range(n):
        cap.set(cv2.CAP_PROP_POS_MSEC, (t0 + (t1 - t0) * (0.03 + 0.94 * i / (n - 1))) * 1000)
        ok, f = cap.read()
        if ok:
            frames.append(f)
    cap.release()
    result = None
    if len(frames) >= 4:
        sh, sw = frames[0].shape[:2]
        cascade = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
        boxes = _faces(frames, cascade)
        best = []
        for b in boxes:
            cx, cy = b[0] + b[2] / 2, b[1] + b[3] / 2
            group = [o for o in boxes if abs(o[0] + o[2] / 2 - cx) < sw * 0.06 and abs(o[1] + o[3] / 2 - cy) < sh * 0.09]
            if len(group) > len(best):
                best = group
        if len(best) >= max(3, len(frames) * 0.25):
            face = tuple(float(v) for v in np.median(np.array(best), axis=0))
            cxr, cyr = (face[0] + face[2] / 2) / sw, (face[1] + face[3] / 2) / sh
            near_edge = cxr <= 0.3 or cxr >= 0.7 or cyr <= 0.25 or cyr >= 0.7
            if face[2] <= sw * 0.12 and near_edge:
                panel = _panel_border(frames, face)
                if panel is None:  # no clear border: a generous box centered on the face
                    pw = face[2] * 4.2
                    panel = (face[0] + face[2] / 2 - pw / 2, face[1] + face[3] / 2 - pw * 0.28, pw, pw * 0.62)
                result = {**_fit_panel(panel, face, sw, sh), "panel": [round(v) for v in panel]}
    cache.parent.mkdir(parents=True, exist_ok=True)
    save_json(cache, {"box": result})
    return result


def filter_for(fmt: str, src: Path | None = None, facecam: dict | None = None) -> str:
    if fmt == "streamer" and facecam and src is not None:
        sw, sh = probe_size(src)
        gw = _even(min(sw, sh * W / BOT_H))      # gameplay crop with bottom-panel aspect, full height
        gx = _even((sw - gw) / 2)
        f = facecam
        return (f"[0:v]split=2[a][b];"
                f"[a]crop={f['w']}:{f['h']}:{f['x']}:{f['y']},scale={W}:{TOP_H}[top];"
                f"[b]crop={gw}:{sh}:{gx}:0,scale={W}:{BOT_H}[bot];"
                f"[top][bot]vstack,fps=30,format=yuv420p[v]")
    if fmt in ("vertical", "streamer"):
        return ("[0:v]split=2[a][b];"
                "[a]scale=270:480:force_original_aspect_ratio=increase,crop=270:480,boxblur=12:2,"
                "eq=brightness=-0.12,scale=1080:1920[bg];"
                "[b]scale=1080:-2[fg];"
                "[bg][fg]overlay=(W-w)/2:(H-h)/2,fps=30,format=yuv420p[v]")
    if fmt == "crop":
        return "[0:v]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,fps=30,format=yuv420p[v]"
    if fmt == "horizontal":
        return ("[0:v]scale=1920:1080:force_original_aspect_ratio=decrease,"
                "pad=1920:1080:(ow-iw)/2:(oh-ih)/2,fps=30,format=yuv420p[v]")
    raise ValueError(fmt)


SIZES = {"vertical": (1080, 1920), "crop": (1080, 1920), "streamer": (1080, 1920), "horizontal": (1920, 1080)}
