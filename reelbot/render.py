"""Render a 1080x1920 Reel with ffmpeg: cover, trailer clips + stills, header, captions, end card."""
from __future__ import annotations

import io
import math
import random
import subprocess
from dataclasses import dataclass
from pathlib import Path

import requests
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from .config import FONTS, ROOT, Settings
from .footage import pick_clip_starts, probe_duration
from .script import Script
from .tmdb import Title
from .tts import Word

W, H, FPS = 1080, 1920, 30
FG_H, FG_Y = 900, 520          # footage window in the body segments
YELLOW = (255, 214, 10)
WHITE = (255, 255, 255)


def font(weight: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(FONTS / f"Inter-{weight}.otf"), size)


def run(cmd: list[str]) -> None:
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"ffmpeg failed:\n{' '.join(cmd)}\n{r.stderr[-3000:]}")


# ------------------------------------------------------------------ image helpers
def cover_fit(im: Image.Image, w: int, h: int, focus_x: float = 0.5, focus_y: float = 0.4) -> Image.Image:
    """Scale to fill w x h and crop around a focal point (0-1)."""
    scale = max(w / im.width, h / im.height)
    im = im.resize((math.ceil(im.width * scale), math.ceil(im.height * scale)), Image.LANCZOS)
    left = min(max(int(im.width * focus_x - w / 2), 0), im.width - w)
    top = min(max(int(im.height * focus_y - h / 2), 0), im.height - h)
    return im.crop((left, top, left + w, top + h))


def blurred_bg(im: Image.Image) -> Image.Image:
    bg = cover_fit(im.convert("RGB"), W // 4, H // 4).filter(ImageFilter.GaussianBlur(8)).resize((W, H), Image.LANCZOS)
    return Image.blend(bg, Image.new("RGB", (W, H), (0, 0, 0)), 0.45)


def vgradient(w: int, h: int, top_alpha: int, bottom_alpha: int) -> Image.Image:
    g = Image.new("L", (1, h))
    for y in range(h):
        g.putpixel((0, y), int(top_alpha + (bottom_alpha - top_alpha) * (y / max(h - 1, 1))))
    black = Image.new("RGBA", (w, h), (0, 0, 0, 255))
    black.putalpha(g.resize((w, h)))
    return black


def wrap(draw: ImageDraw.ImageDraw, text: str, fnt: ImageFont.FreeTypeFont, max_w: int) -> list[str]:
    lines, cur = [], ""
    for word in text.split():
        trial = f"{cur} {word}".strip()
        if draw.textlength(trial, font=fnt) <= max_w:
            cur = trial
        else:
            if cur:
                lines.append(cur)
            cur = word
    if cur:
        lines.append(cur)
    return lines


def fit_text(draw, text, weight, max_w, max_lines, start, minimum=40):
    size = start
    while size > minimum:
        f = font(weight, size)
        lines = wrap(draw, text, f, max_w)
        if len(lines) <= max_lines and all(draw.textlength(l, font=f) <= max_w for l in lines):
            return f, lines
        size -= 4
    f = font(weight, minimum)
    return f, wrap(draw, text, f, max_w)[:max_lines]


def text_block(draw, lines, fnt, cx, y, fill=WHITE, stroke=0, spacing=1.12, shadow=True):
    lh = int(fnt.size * spacing)
    for i, line in enumerate(lines):
        tw = draw.textlength(line, font=fnt)
        x = cx - tw / 2
        if shadow:
            draw.text((x + 4, y + i * lh + 5), line, font=fnt, fill=(0, 0, 0, 170))
        draw.text((x, y + i * lh), line, font=fnt, fill=fill, stroke_width=stroke, stroke_fill=(0, 0, 0))
    return y + lh * len(lines)


def star(draw, cx, cy, r, fill=YELLOW):
    pts = []
    for i in range(10):
        a = -math.pi / 2 + i * math.pi / 5
        rr = r if i % 2 == 0 else r * 0.45
        pts.append((cx + rr * math.cos(a), cy + rr * math.sin(a)))
    draw.polygon(pts, fill=fill)


def load_logo(url: str, size: int) -> Image.Image | None:
    if not url:
        return None
    try:
        r = requests.get(url, timeout=20)
        r.raise_for_status()
        im = Image.open(io.BytesIO(r.content)).convert("RGBA").resize((size, size), Image.LANCZOS)
        mask = Image.new("L", (size, size), 0)
        ImageDraw.Draw(mask).rounded_rectangle((0, 0, size, size), radius=size // 5, fill=255)
        im.putalpha(mask)
        return im
    except Exception:  # noqa: BLE001
        return None


def rating_pill(t: Title, height: int = 84) -> Image.Image:
    """'★ IMDb 8.7/10 · 🍅 94%' style pill."""
    src, val = t.best_rating
    f_big, f_small = font("Black", int(height * 0.55)), font("Bold", int(height * 0.34))
    tmp = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
    parts = [(f"{src} ", f_small, (40, 40, 40)), (val, f_big, (0, 0, 0)), ("/10", f_small, (40, 40, 40))]
    if t.rotten_tomatoes:
        parts += [("   RT ", f_small, (40, 40, 40)), (t.rotten_tomatoes, f_big, (0, 0, 0))]
    width = int(height * 1.1) + sum(tmp.textlength(p[0], font=p[1]) for p in parts) + height // 2
    pill = Image.new("RGBA", (int(width), height), (0, 0, 0, 0))
    d = ImageDraw.Draw(pill)
    d.rounded_rectangle((0, 0, width - 1, height - 1), radius=height // 2, fill=YELLOW)
    star(d, height * 0.55, height / 2, height * 0.3, fill=(0, 0, 0))
    x = height * 1.0
    for text, f, col in parts:
        bbox = d.textbbox((0, 0), text, font=f)
        d.text((x, (height - (bbox[3] + bbox[1])) / 2), text, font=f, fill=col)
        x += d.textlength(text, font=f)
    return pill


def meta_line(t: Title) -> str:
    bits = [t.year, " / ".join(t.genres[:2]), t.runtime]
    return "  •  ".join(b for b in bits if b)


# ------------------------------------------------------------------ static artwork
def make_cover(still: Path, t: Title, script: Script, out: Path, focus_x: float) -> Path:
    im = Image.open(still).convert("RGB")
    frame = cover_fit(im, W, H, focus_x=focus_x, focus_y=0.42).convert("RGBA")
    frame.alpha_composite(vgradient(W, 760, 235, 0), (0, 0))
    frame.alpha_composite(vgradient(W, 760, 0, 245), (0, H - 760))
    d = ImageDraw.Draw(frame)

    hook = script.on_screen_hook.upper()
    f, lines = fit_text(d, hook, "Black", W - 140, 3, 120, 64)
    text_block(d, lines, f, W / 2, 200, fill=WHITE, stroke=3)

    ft, tl = fit_text(d, t.name.upper(), "Black", W - 160, 2, 92, 52)
    y = text_block(d, tl, ft, W / 2, H - 620, fill=YELLOW, stroke=2)
    fm = font("SemiBold", 38)
    text_block(d, [meta_line(t)], fm, W / 2, y + 10)
    pill = rating_pill(t, 84)
    frame.alpha_composite(pill, (int((W - pill.width) / 2), y + 80))
    frame.convert("RGB").save(out, quality=95)
    return out


def make_header(t: Title, out: Path) -> Path:
    """Transparent overlay shown over the body: title, meta, rating, where to stream."""
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    img.alpha_composite(vgradient(W, 520, 200, 0), (0, 0))
    d = ImageDraw.Draw(img)
    f, lines = fit_text(d, t.name.upper(), "Black", W - 120, 2, 76, 48)
    y = text_block(d, lines, f, W / 2, 120, stroke=2)
    y = text_block(d, [meta_line(t)], font("SemiBold", 34), W / 2, y + 6)
    pill = rating_pill(t, 72)
    row = [pill]
    prov = t.providers[0] if t.providers else None
    logo = load_logo(prov["logo_url"], 72) if prov else None
    total = pill.width + ((24 + 72) if logo else 0)
    x = int((W - total) / 2)
    img.alpha_composite(pill, (x, y + 22))
    if logo:
        img.alpha_composite(logo, (x + pill.width + 24, y + 22))
    del row
    img.save(out)
    return out


def make_endcard(t: Title, script: Script, poster: Path | None, still: Path, out: Path, handle: str) -> Path:
    base = Image.open(poster or still).convert("RGB")
    frame = blurred_bg(base).convert("RGBA")
    d = ImageDraw.Draw(frame)
    y = 170
    if poster:
        p = Image.open(poster).convert("RGB")
        pw = 560
        p = p.resize((pw, int(p.height * pw / p.width)), Image.LANCZOS)
        if p.height > 840:
            p = p.crop((0, 0, pw, 840))
        shadow = Image.new("RGBA", (p.width + 60, p.height + 60), (0, 0, 0, 0))
        ImageDraw.Draw(shadow).rounded_rectangle((30, 40, p.width + 30, p.height + 40), 24, fill=(0, 0, 0, 160))
        frame.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(18)), (int((W - p.width) / 2) - 30, y - 30))
        mask = Image.new("L", p.size, 0)
        ImageDraw.Draw(mask).rounded_rectangle((0, 0, *p.size), 24, fill=255)
        frame.paste(p, (int((W - p.width) / 2), y), mask)
        y += p.height + 50
    pill = rating_pill(t, 96)
    frame.alpha_composite(pill, (int((W - pill.width) / 2), y))
    y += 96 + 40
    if t.providers:
        names = ", ".join(p["name"] for p in t.providers[:2])
        f, lines = fit_text(d, f"Streaming on {names}", "Bold", W - 160, 2, 52, 36)
        y = text_block(d, lines, f, W / 2, y)
    if script.watch_if_you_liked:
        y = text_block(d, ["If you liked " + ", ".join(script.watch_if_you_liked[:2])], font("Medium", 34), W / 2, y + 18,
                       fill=(230, 230, 230))
    text_block(d, [f"Follow {handle} for daily picks"], font("Black", 46), W / 2, H - 470, fill=YELLOW)
    frame.convert("RGB").save(out, quality=95)
    return out


def body_layers(still: Path, folder: Path, idx: int) -> tuple[Path, Path]:
    im = Image.open(still).convert("RGB")
    bg = folder / f"bg_{idx:02d}.jpg"
    fg = folder / f"fg_{idx:02d}.jpg"
    blurred_bg(im).save(bg, quality=90)
    cover_fit(im, W * 2, FG_H * 2, focus_y=0.45).save(fg, quality=93)  # 2x for smooth zoompan
    return bg, fg


# ------------------------------------------------------------------ video segments
ENC = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p", "-r", str(FPS),
       "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "160k"]


def zoom_expr(frames: int, zoom_in: bool, amount: float = 0.08) -> str:
    if zoom_in:
        return f"1+{amount}*on/{frames}"
    return f"{1 + amount}-{amount}*on/{frames}"


def seg_fullframe(img: Path, dur: float, out: Path, zoom_in: bool = True) -> Path:
    n = int(round(dur * FPS))
    big = img.with_name(img.stem + "_2x.jpg")
    Image.open(img).convert("RGB").resize((W * 2, H * 2), Image.LANCZOS).save(big, quality=93)
    z = zoom_expr(n, zoom_in, 0.06)
    run(["ffmpeg", "-y", "-v", "error", "-loop", "1", "-i", str(big), "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo",
         "-filter_complex", f"[0:v]zoompan=z='{z}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={n}:s={W}x{H}:fps={FPS},setsar=1[v]",
         "-map", "[v]", "-map", "1:a", "-frames:v", str(n), "-t", f"{dur:.3f}", *ENC, str(out)])
    return out


def seg_still(bg: Path, fg: Path, dur: float, out: Path, variant: int) -> Path:
    n = int(round(dur * FPS))
    z = zoom_expr(n, variant % 2 == 0, 0.16)
    # Alternate a slow pan left/right on odd segments.
    x = "iw/2-(iw/zoom/2)" if variant % 3 == 0 else (
        f"(iw-iw/zoom)*on/{n}" if variant % 3 == 1 else f"(iw-iw/zoom)*(1-on/{n})")
    run(["ffmpeg", "-y", "-v", "error", "-loop", "1", "-i", str(bg), "-loop", "1", "-i", str(fg),
         "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo",
         "-filter_complex",
         f"[1:v]zoompan=z='{z}':x='{x}':y='ih/2-(ih/zoom/2)':d={n}:s={W}x{FG_H}:fps={FPS}[f];"
         f"[0:v]fps={FPS},scale={W}:{H}[b];[b][f]overlay=0:{FG_Y},setsar=1[v]",
         "-map", "[v]", "-map", "2:a", "-frames:v", str(n), "-t", f"{dur:.3f}", *ENC, str(out)])
    return out


def seg_clip(video: Path, start: float, dur: float, out: Path, has_audio: bool) -> Path:
    audio = ["-map", "0:a:0"] if has_audio else ["-map", "1:a"]
    run(["ffmpeg", "-y", "-v", "error", "-ss", f"{start:.3f}", "-t", f"{dur:.3f}", "-i", str(video),
         "-f", "lavfi", "-t", f"{dur:.3f}", "-i", "anullsrc=r=48000:cl=stereo",
         "-filter_complex",
         f"[0:v]fps={FPS},split[a][b];"
         f"[a]scale={W // 4}:{H // 4}:force_original_aspect_ratio=increase,crop={W // 4}:{H // 4},boxblur=6:2,"
         f"scale={W}:{H},eq=brightness=-0.18[bg];"
         f"[b]scale=-2:{FG_H},crop='min(iw,{W})':{FG_H}[fg];"
         f"[bg][fg]overlay=(W-w)/2:{FG_Y},setsar=1[v]",
         "-map", "[v]", *audio, "-t", f"{dur:.3f}", *ENC, str(out)])
    return out


def has_audio_stream(path: Path) -> bool:
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=index", "-of", "csv=p=0", str(path)],
                       capture_output=True, text=True)
    return bool(r.stdout.strip())


# ------------------------------------------------------------------ captions (ASS)
def _ass_time(t: float) -> str:
    t = max(t, 0)
    h, rem = divmod(t, 3600)
    m, s = divmod(rem, 60)
    return f"{int(h)}:{int(m):02d}:{s:05.2f}"


def chunk_words(words: list[Word], max_words: int = 3, max_chars: int = 18) -> list[list[Word]]:
    chunks, cur = [], []
    for w in words:
        cur.append(w)
        text = " ".join(x.text for x in cur)
        if len(cur) >= max_words or len(text) >= max_chars or w.text[-1:] in ".,!?;:":
            chunks.append(cur)
            cur = []
    if cur:
        chunks.append(cur)
    return chunks


def write_ass(words: list[Word], start_after: float, out: Path, y: int = 1530) -> Path:
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 2

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Cap,Inter Black,86,&H00FFFFFF,&H00FFFFFF,&H00000000,&H96000000,0,0,0,0,100,100,0,0,1,7,3,5,60,60,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    lines = []
    body = [w for w in words if w.start >= start_after - 0.05]
    for chunk in chunk_words(body):
        for i, w in enumerate(chunk):
            start = w.start
            end = chunk[i + 1].start if i + 1 < len(chunk) else w.end + 0.12
            parts = []
            for j, x in enumerate(chunk):
                txt = x.text.upper().replace("{", "").replace("}", "")
                if j == i:
                    parts.append(r"{\c&H0AD6FF&\fscx108\fscy108}" + txt + r"{\c&HFFFFFF&\fscx100\fscy100}")
                else:
                    parts.append(txt)
            pop = r"\t(0,80,\fscx104\fscy104)" if i == 0 else ""
            lines.append(f"Dialogue: 0,{_ass_time(start)},{_ass_time(end)},Cap,,0,0,0,,{{\\pos(540,{y}){pop}}}" + " ".join(parts))
    out.write_text(header + "\n".join(lines) + "\n", encoding="utf-8")
    return out


# ------------------------------------------------------------------ main render
@dataclass
class RenderResult:
    video: Path
    cover: Path
    duration: float


def render(t: Title, script: Script, stills: list[Path], posters: list[Path], trailer: Path | None,
           voice: Path, words: list[Word], settings: Settings, work: Path, out: Path,
           focus_x: float = 0.5, music: Path | None = None) -> RenderResult:
    work.mkdir(parents=True, exist_ok=True)
    seg_dir = work / "segments"
    seg_dir.mkdir(exist_ok=True)
    rnd = random.Random(t.tmdb_id)
    if not stills and posters:
        stills = posters[:]
    if not stills:
        raise RuntimeError("No stills or posters available for this title.")

    voice_dur = probe_duration(voice)
    hook_words = len(script.hook.split())
    hook_end = words[hook_words - 1].end if len(words) >= hook_words else 2.2
    cover_dur = min(max(hook_end + 0.15, 1.8), 3.6)
    body_end = voice_dur + 0.35
    end_dur = 3.0

    # 1) Cover (first frame = Instagram cover)
    cover = make_cover(stills[0], t, script, work / "cover.jpg", focus_x)
    segments = [seg_fullframe(cover, cover_dur, seg_dir / "s000.mp4", zoom_in=True)]

    # 2) Body: alternate trailer clips with stills
    body_len = body_end - cover_dur
    plan: list[str] = []
    acc = 0.0
    use_clips = trailer is not None and settings.use_trailer
    # Mostly fast trailer cuts; a still every 5th shot for the "wow" frames.
    pattern = ["clip", "clip", "clip", "clip", "still"] if use_clips else ["still"]
    # Without a trailer, cut stills as fast as clips so the Reel keeps moving.
    still_len = settings.still_seconds if use_clips else min(settings.still_seconds, settings.clip_seconds)
    while acc < body_len - 0.3:
        kind = pattern[len(plan) % len(pattern)]
        plan.append(kind)
        acc += settings.clip_seconds if kind == "clip" else still_len
    clip_starts: list[float] = []
    if use_clips:
        n_clips = plan.count("clip")
        clip_starts = pick_clip_starts(trailer, n_clips, settings.clip_seconds)
        if not clip_starts:
            plan = ["still"] * len(plan)
    trailer_audio = use_clips and has_audio_stream(trailer)

    still_pool = stills[1:] + stills[:1] if len(stills) > 1 else stills
    si = ci = 0
    t_cursor = 0.0
    for k, kind in enumerate(plan):
        remaining = body_len - t_cursor
        if remaining < 0.4:
            break
        if kind == "clip" and ci < len(clip_starts):
            dur = min(settings.clip_seconds, remaining)
            segments.append(seg_clip(trailer, clip_starts[ci], dur, seg_dir / f"s{k + 1:03d}.mp4", trailer_audio))
            ci += 1
        else:
            dur = min(still_len, remaining)
            bg, fg = body_layers(still_pool[si % len(still_pool)], work, si)
            segments.append(seg_still(bg, fg, dur, seg_dir / f"s{k + 1:03d}.mp4", variant=si + rnd.randint(0, 2)))
            si += 1
        t_cursor += dur

    # 3) End card
    endcard = make_endcard(t, script, posters[0] if posters else None, stills[0], work / "endcard.jpg", settings.handle)
    segments.append(seg_fullframe(endcard, end_dur, seg_dir / "s999.mp4", zoom_in=False))

    concat = work / "concat.txt"
    concat.write_text("".join(f"file '{s.resolve()}'\n" for s in segments))
    joined = work / "joined.mp4"
    run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(concat), "-c", "copy", str(joined)])
    total = probe_duration(joined)

    # 4) Overlays + audio mix
    header = make_header(t, work / "header.png")
    ass = write_ass(words, start_after=hook_end + 0.01, out=work / "captions.ass")
    inputs = ["-i", str(joined), "-i", str(voice), "-loop", "1", "-i", str(header)]
    music_idx = None
    if music:
        inputs += ["-stream_loop", "-1", "-i", str(music)]
        music_idx = 3
    ass_arg = str(ass).replace("\\", "/").replace(":", "\\:")
    fonts_arg = str(FONTS).replace("\\", "/").replace(":", "\\:")
    vf = (f"[2:v]format=rgba[hdr];[0:v][hdr]overlay=0:0:shortest=1:enable='between(t,{cover_dur:.2f},{body_end:.2f})',"
          f"subtitles='{ass_arg}':fontsdir='{fonts_arg}'[v]")
    tv = settings.trailer_audio_volume
    af = f"[0:a]volume={tv}[ta];[1:a]aresample=48000,apad[vo];"
    mix = ["[ta]", "[vo]"]
    if music_idx is not None:
        af += f"[{music_idx}:a]aresample=48000,volume=0.10,afade=t=out:st={max(total - 2, 0):.2f}:d=2[mu];"
        mix.append("[mu]")
    af += f"{''.join(mix)}amix=inputs={len(mix)}:normalize=0:duration=first,alimiter=limit=0.95[a]"
    out.parent.mkdir(parents=True, exist_ok=True)
    run(["ffmpeg", "-y", "-v", "error", *inputs, "-filter_complex", vf + ";" + af, "-map", "[v]", "-map", "[a]",
         "-t", f"{total:.3f}", "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-profile:v", "high",
         "-pix_fmt", "yuv420p", "-r", str(FPS), "-c:a", "aac", "-ar", "48000", "-b:a", "192k",
         "-movflags", "+faststart", str(out)])
    return RenderResult(out, cover, total)


def pick_music() -> Path | None:
    folder = ROOT / "assets" / "music"
    tracks = sorted(folder.glob("*.mp3")) + sorted(folder.glob("*.m4a")) if folder.exists() else []
    return random.choice(tracks) if tracks else None
