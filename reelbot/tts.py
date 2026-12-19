"""Voiceover with Microsoft Edge neural voices (free, via edge-tts), with per-word timings for captions."""
from __future__ import annotations

import asyncio
import json
import subprocess
from dataclasses import dataclass
from pathlib import Path

from .config import Settings


@dataclass
class Word:
    text: str
    start: float
    end: float


async def _edge(text: str, voice: str, rate: str, out: Path) -> list[Word]:
    import edge_tts

    comm = edge_tts.Communicate(text, voice, rate=rate, boundary="WordBoundary")
    words: list[Word] = []
    with open(out, "wb") as f:
        async for chunk in comm.stream():
            if chunk["type"] == "audio":
                f.write(chunk["data"])
            elif chunk["type"] == "WordBoundary":
                start = chunk["offset"] / 1e7
                words.append(Word(chunk["text"], start, start + chunk["duration"] / 1e7))
    return words


def synthesize(text: str, settings: Settings, folder: Path) -> tuple[Path, list[Word]]:
    folder.mkdir(parents=True, exist_ok=True)
    audio = folder / "voice.mp3"
    words = asyncio.run(_edge(text, settings.voice, settings.voice_rate, audio))
    (folder / "words.json").write_text(json.dumps([w.__dict__ for w in words], indent=1))
    return audio, words


def silent_placeholder(text: str, folder: Path, wps: float = 2.7) -> tuple[Path, list[Word]]:
    """For offline testing only: silence with estimated word timings."""
    folder.mkdir(parents=True, exist_ok=True)
    words, t = [], 0.3
    for w in text.split():
        d = max(0.18, len(w) / (wps * 5.5))
        words.append(Word(w, t, t + d))
        t += d + (0.25 if w[-1] in ".!?" else 0.04)
    audio = folder / "voice.mp3"
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "anullsrc=r=24000:cl=mono", "-t", f"{t + 0.3:.2f}", str(audio)],
        check=True,
    )
    return audio, words
