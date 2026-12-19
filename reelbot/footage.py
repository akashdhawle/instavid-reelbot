"""Footage: official stills/posters from TMDB, the trailer from YouTube, and the cover pick."""
from __future__ import annotations

import base64
import io
import json
import re
import subprocess
from pathlib import Path

import requests
from PIL import Image, ImageStat

from .config import Settings
from .tmdb import Title


# ---------------------------------------------------------------- stills
def download_images(urls: list[str], folder: Path, prefix: str) -> list[Path]:
    folder.mkdir(parents=True, exist_ok=True)
    out = []
    for i, url in enumerate(urls):
        path = folder / f"{prefix}_{i:02d}.jpg"
        if not path.exists():
            try:
                r = requests.get(url, timeout=60)
                r.raise_for_status()
                Image.open(io.BytesIO(r.content)).convert("RGB").save(path, quality=92)
            except Exception as e:  # noqa: BLE001 - a missing still shouldn't stop the Reel
                print(f"  ! could not download {url}: {e}")
                continue
        out.append(path)
    return out


def punch_score(path: Path) -> float:
    """Cheap 'does this pop' score: colourfulness + contrast, penalising very dark or washed-out frames."""
    im = Image.open(path).convert("RGB").resize((256, 144))
    r, g, b = [list(c.getdata()) for c in im.split()]
    rg = [abs(x - y) for x, y in zip(r, g)]
    yb = [abs((x + y) / 2 - z) for x, y, z in zip(r, g, b)]
    colourful = (sum(rg) / len(rg)) + 0.5 * (sum(yb) / len(yb))
    lum = ImageStat.Stat(im.convert("L"))
    contrast, bright = lum.stddev[0], lum.mean[0]
    penalty = 40 if bright < 45 else (25 if bright > 200 else 0)
    return colourful + contrast - penalty


def _b64_thumb(path: Path, width: int = 640) -> str:
    im = Image.open(path).convert("RGB")
    im.thumbnail((width, width))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=80)
    return base64.standard_b64encode(buf.getvalue()).decode()


def pick_cover(stills: list[Path], title: Title, settings: Settings) -> tuple[list[Path], str, float]:
    """Order stills best-first; stills[0] becomes the cover. Uses Claude's vision, falls back to punch_score."""
    if not stills:
        return stills, "no stills", 0.5
    ranked = sorted(stills, key=punch_score, reverse=True)
    candidates = ranked[:8]
    try:
        import anthropic

        content: list[dict] = []
        for i, p in enumerate(candidates):
            content.append({"type": "text", "text": f"Image {i}:"})
            content.append({"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": _b64_thumb(p)}})
        content.append(
            {
                "type": "text",
                "text": (
                    f"These are official stills from '{title.label}' ({', '.join(title.genres)}). "
                    "Pick the ONE image most likely to make someone stop scrolling on Instagram Reels and tap: "
                    "a striking face or intense expression, high drama, tension, glamour or a 'what is happening here?' moment, "
                    "bold colour and clear subject that still reads when small. Avoid images that reveal a twist or ending, "
                    "group shots where nobody stands out, logos/text, and dark or blurry frames. "
                    "Then rank the rest from most to least eye-catching. The cover is cropped to a tall 9:16 frame, so also give focus_x: where the main subject sits horizontally in the best image, so the crop keeps it."
                ),
            }
        )
        schema = {
            "type": "object",
            "properties": {
                "best": {"type": "integer"},
                "ranking": {"type": "array", "items": {"type": "integer"}},
                "reason": {"type": "string"},
                "focus_x": {"type": "number", "description": "Horizontal position (0=left, 1=right) of the main subject in the best image."},
            },
            "required": ["best", "ranking", "reason", "focus_x"],
            "additionalProperties": False,
        }
        client = anthropic.Anthropic()
        resp = client.beta.messages.create(
            model=settings.anthropic_model,
            max_tokens=4000,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            output_config={"effort": "low", "format": {"type": "json_schema", "schema": schema}},
            messages=[{"role": "user", "content": content}],
        )
        if resp.stop_reason == "refusal":
            raise RuntimeError("declined")
        data = json.loads(next(b.text for b in resp.content if b.type == "text"))
        order = [data["best"]] + [i for i in data["ranking"] if i != data["best"]]
        order = [i for i in dict.fromkeys(order) if 0 <= i < len(candidates)]
        order += [i for i in range(len(candidates)) if i not in order]
        chosen = [candidates[i] for i in order] + ranked[8:]
        fx = min(max(float(data.get("focus_x", 0.5)), 0.0), 1.0)
        return chosen, f"Claude: {data['reason']}", fx
    except Exception as e:  # noqa: BLE001 - fall back to the heuristic
        return ranked, f"heuristic (colour + contrast); Claude unavailable: {type(e).__name__}", 0.5


# ---------------------------------------------------------------- trailer
def download_trailer(title: Title, folder: Path) -> Path | None:
    if not title.trailer_youtube_key:
        return None
    folder.mkdir(parents=True, exist_ok=True)
    out = folder / "trailer.mp4"
    if out.exists():
        return out
    try:
        import yt_dlp
    except ImportError:
        print("  ! yt-dlp not installed; using stills only")
        return None
    opts = {
        "format": "bv*[height<=1080][ext=mp4]+ba[ext=m4a]/b[height<=1080][ext=mp4]/b",
        "merge_output_format": "mp4",
        "outtmpl": str(folder / "trailer.%(ext)s"),
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
    }
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            ydl.download([title.trailer_url])
    except Exception as e:  # noqa: BLE001
        print(f"  ! trailer download failed ({e}); using stills only")
        return None
    return out if out.exists() else next(iter(sorted(folder.glob("trailer.*"))), None)


def probe_duration(path: Path) -> float:
    r = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
        capture_output=True, text=True, check=True,
    )
    return float(r.stdout.strip())


def _frame_brightness(video: Path, t: float) -> float:
    r = subprocess.run(
        ["ffmpeg", "-v", "error", "-ss", f"{t:.2f}", "-i", str(video), "-frames:v", "1", "-vf", "scale=160:-2", "-f", "image2pipe", "-vcodec", "png", "-"],
        capture_output=True,
    )
    if not r.stdout:
        return 0.0
    return ImageStat.Stat(Image.open(io.BytesIO(r.stdout)).convert("L")).mean[0]


def pick_clip_starts(video: Path, count: int, clip_len: float) -> list[float]:
    """Choose clip start times right after scene cuts, spread across the first ~70% of the trailer.

    The last part of a trailer holds the biggest moments (most spoiler risk) plus title/credit cards,
    and the first seconds are usually studio logos, so both are skipped.
    """
    dur = probe_duration(video)
    lo, hi = dur * 0.06, dur * 0.75
    r = subprocess.run(
        ["ffmpeg", "-hide_banner", "-i", str(video), "-an", "-vf", "scale=320:-2,select='gt(scene,0.32)',showinfo", "-f", "null", "-"],
        capture_output=True, text=True,
    )
    cuts = [float(m) for m in re.findall(r"pts_time:([\d.]+)", r.stderr)]
    # A usable shot starts at a cut and lasts at least clip_len before the next cut.
    shots = []
    for i, c in enumerate(cuts):
        nxt = cuts[i + 1] if i + 1 < len(cuts) else dur
        if lo <= c <= hi - clip_len and nxt - c >= clip_len * 0.9:
            shots.append(c + 0.08)
    if len(shots) < count:  # not enough clean shots: fall back to even spacing
        step = (hi - lo - clip_len) / max(count, 1)
        shots = sorted(set(shots + [lo + step * i for i in range(count * 2)]))
    shots = [s for s in shots if _frame_brightness(video, s + clip_len / 2) > 35] or shots
    if len(shots) <= count:
        return shots
    # Spread picks evenly across the window.
    idx = [round(i * (len(shots) - 1) / (count - 1)) for i in range(count)] if count > 1 else [len(shots) // 2]
    return [shots[i] for i in dict.fromkeys(idx)]
