"""ReelBot: automated movie / series recommendation Reels.

  python -m reelbot make "Dark"               # one Reel for a title you choose
  python -m reelbot make "Dune 2021" --type movie --post
  python -m reelbot auto --post               # pick the next title by itself, make it, post it
  python -m reelbot demo [--voice]            # test render with sample images (no API keys)
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from dataclasses import asdict
from pathlib import Path

from .config import ROOT, Settings


def slugify(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:60]


def build(media_type: str, tmdb_id: int, settings: Settings, post: bool) -> Path:
    from . import footage, instagram, picker, render, script as scriptmod, tts
    from .omdb import enrich_ratings
    from .tmdb import TMDB

    tmdb = TMDB(settings)
    print("1/6  Fetching details from TMDB ...")
    t = tmdb.details(media_type, tmdb_id)
    t = enrich_ratings(t, settings)
    src, val = t.best_rating
    print(f"     {t.label} | {src} {val} | {', '.join(t.genres)} | on {', '.join(p['name'] for p in t.providers) or 'n/a'}")

    out_dir = settings.output_dir / f"{slugify(t.label)}"
    work = out_dir / "work"
    work.mkdir(parents=True, exist_ok=True)

    print("2/6  Writing the spoiler-free script ...")
    sc = scriptmod.write_script(t, settings)
    print(f"     Hook: {sc.hook}")

    print("3/6  Getting stills, posters and the trailer ...")
    stills = footage.download_images(t.backdrop_urls, work / "img", "still")
    posters = footage.download_images(t.poster_urls, work / "img", "poster")
    stills, why, focus_x = footage.pick_cover(stills, t, settings)
    print(f"     Cover pick: {why}")
    trailer = footage.download_trailer(t, work) if settings.use_trailer else None

    print("4/6  Recording the voiceover ...")
    voice, words = tts.synthesize(sc.spoken, settings, work)

    print("5/6  Rendering the Reel ...")
    video = out_dir / "reel.mp4"
    res = render.render(t, sc, stills, posters, trailer, voice, words, settings, work, video,
                        focus_x=focus_x, music=render.pick_music())
    shutil.copy(res.cover, out_dir / "cover.jpg")
    (out_dir / "caption.txt").write_text(sc.full_caption, encoding="utf-8")
    (out_dir / "info.json").write_text(json.dumps({"title": asdict(t), "script": asdict(sc)}, indent=1, ensure_ascii=False))
    print(f"     {video}  ({res.duration:.1f}s)")

    media_id = ""
    if post:
        print("6/6  Posting to Instagram ...")
        media_id = instagram.publish_reel(video, sc.full_caption, settings)
        print(f"     Posted. Media id {media_id}")
    else:
        print("6/6  Not posting (review mode). Caption is in caption.txt")
    picker.record(t.media_type, t.tmdb_id, t.label, video, posted=bool(media_id), media_id=media_id)
    return video


def demo(settings: Settings, voice_on: bool = False) -> Path:
    """Offline end-to-end render using generated images and a silent voice track."""
    from PIL import Image, ImageDraw

    from . import render, tts
    from .script import template_script
    from .tmdb import Title

    out_dir = settings.output_dir / "demo"
    work = out_dir / "work"
    (work / "img").mkdir(parents=True, exist_ok=True)
    stills = []
    palette = [((180, 30, 40), (20, 10, 40)), ((10, 90, 160), (5, 15, 30)), ((230, 140, 20), (40, 10, 10)), ((30, 150, 90), (5, 20, 20))]
    for i, (a, b) in enumerate(palette):
        im = Image.new("RGB", (1920, 1080), b)
        d = ImageDraw.Draw(im)
        for r in range(520, 0, -8):
            k = r / 520
            col = tuple(int(a[j] * (1 - k) + b[j] * k) for j in range(3))
            d.ellipse((960 - r * 1.6 + i * 150 - 200, 540 - r, 960 + r * 1.6 + i * 150 - 200, 540 + r), fill=col)
        d.rectangle((860 + i * 80, 360, 1060 + i * 80, 900), fill=(15, 15, 15))  # a "figure"
        p = work / "img" / f"still_{i:02d}.jpg"
        im.save(p)
        stills.append(p)
    poster = work / "img" / "poster_00.jpg"
    Image.open(stills[0]).resize((1200, 1080)).crop((150, 0, 870, 1080)).save(poster)

    t = Title(
        tmdb_id=1, media_type="tv", name="The Night Signal", year="2024",
        overview="When a small-town radio host starts receiving calls from a listener who knows things no stranger should, "
                 "she is pulled into a mystery that the whole town seems determined to keep buried.",
        tagline="Some frequencies should stay silent.", genres=["Mystery", "Thriller"], runtime="2 seasons",
        tmdb_rating=8.1, imdb_rating="8.4", rotten_tomatoes="93%",
        providers=[{"name": "Netflix", "logo_url": ""}],
    )
    sc = template_script(t)
    sc.on_screen_hook = "Don't answer the call"
    sc.watch_if_you_liked = ["Dark", "Stranger Things"]
    if voice_on:
        voice, words = tts.synthesize(sc.spoken, settings, work)
    else:
        voice, words = tts.silent_placeholder(sc.spoken, work)
    res = render.render(t, sc, stills, [poster], None, voice, words, settings, work, out_dir / "reel.mp4")
    shutil.copy(res.cover, out_dir / "cover.jpg")
    (out_dir / "caption.txt").write_text(sc.full_caption, encoding="utf-8")
    print(f"Demo Reel: {res.video} ({res.duration:.1f}s)")
    return res.video


def demo_file(spec_path: Path, settings: Settings) -> Path:
    """Demo without API keys: title data and script from a JSON file, stills taken from the trailer itself."""
    import subprocess

    from . import footage, render, tts
    from .script import Script
    from .tmdb import Title

    spec = json.loads(Path(spec_path).read_text(encoding="utf-8"))
    t = Title(**spec["title"])
    sc = Script(**spec["script"])
    out_dir = settings.output_dir / slugify(t.label)
    work = out_dir / "work"
    (work / "img").mkdir(parents=True, exist_ok=True)

    print("Downloading the trailer ...")
    import yt_dlp
    with yt_dlp.YoutubeDL({"format": "bv*[height<=1080][ext=mp4]+ba[ext=m4a]/b[height<=1080][ext=mp4]/b",
                           "merge_output_format": "mp4", "outtmpl": str(work / "trailer.%(ext)s"),
                           "quiet": True, "noplaylist": True}) as ydl:
        ydl.download([spec["trailer_search"]])
    trailer = next(iter(sorted(work.glob("trailer.*"))))

    print("Grabbing stills from the trailer ...")
    dur = footage.probe_duration(trailer)
    frames = []
    for i in range(16):
        ts = dur * (0.08 + 0.62 * i / 15)
        p = work / "img" / f"frame_{i:02d}.jpg"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{ts:.2f}", "-i", str(trailer), "-frames:v", "1", "-q:v", "2", str(p)], check=True)
        if p.exists():
            frames.append(p)
    stills = sorted(frames, key=footage.punch_score, reverse=True)[:6]

    print("Recording the voiceover ...")
    voice, words = tts.synthesize(sc.spoken, settings, work)
    print("Rendering ...")
    res = render.render(t, sc, stills, [], trailer, voice, words, settings, work, out_dir / "reel.mp4", music=render.pick_music())
    shutil.copy(res.cover, out_dir / "cover.jpg")
    (out_dir / "caption.txt").write_text(sc.full_caption, encoding="utf-8")
    print(f"Demo Reel: {res.video} ({res.duration:.1f}s)")
    return res.video


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="reelbot", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("make", help="make a Reel for a title")
    m.add_argument("title")
    m.add_argument("--type", choices=["movie", "tv"])
    m.add_argument("--no-trailer", action="store_true", help="stills and posters only")
    m.add_argument("--post", action="store_true", help="publish to Instagram when done")
    a = sub.add_parser("auto", help="pick the next title automatically")
    a.add_argument("--post", action="store_true")
    a.add_argument("--no-trailer", action="store_true")
    d = sub.add_parser("demo", help="offline test render with sample images")
    d.add_argument("--voice", action="store_true", help="use the real neural voice (needs internet)")
    df = sub.add_parser("demo-file", help="demo from a JSON spec (no API keys), e.g. demo/dark.json")
    df.add_argument("spec")
    args = ap.parse_args(argv)

    settings = Settings()
    if getattr(args, "no_trailer", False):
        settings.use_trailer = False

    if args.cmd == "demo":
        demo(settings, voice_on=args.voice)
        return 0
    if args.cmd == "demo-file":
        demo_file(Path(args.spec), settings)
        return 0

    from .picker import auto_pick
    from .tmdb import TMDB

    if args.cmd == "make":
        media_type, tmdb_id = TMDB(settings).search(args.title, args.type)
    else:
        media_type, tmdb_id = auto_pick(TMDB(settings), settings)
    build(media_type, tmdb_id, settings, post=args.post)
    return 0


if __name__ == "__main__":
    sys.exit(main())
