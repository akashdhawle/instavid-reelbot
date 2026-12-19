"""Write the spoiler-free voiceover script, caption and hashtags with Claude."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from .config import Settings
from .tmdb import Title

SYSTEM = """You write scripts for short vertical video Reels that recommend one movie or series.
The audience scrolls fast, so the first line must stop the scroll.

Hard rules:
- NO SPOILERS. Use only the official synopsis and tagline you are given. Describe the setup and the
  feeling of watching it, never twists, deaths, reveals, endings, or anything past the first act.
- Never invent facts (awards, box office, cast, quotes). Only use the data provided.
- Speak like a friend recommending a show: warm, punchy, conversational, simple English that reads
  well aloud in an Indian English voice. Short sentences. No emojis or hashtags in the voiceover.
- Do not read out the rating numbers in the voiceover; they are shown on screen.
"""

SCHEMA = {
    "type": "object",
    "properties": {
        "hook": {"type": "string", "description": "First spoken line, max 12 words, a curiosity hook. No title name."},
        "voiceover": {
            "type": "string",
            "description": "Everything spoken after the hook: name the title once, the spoiler-free premise, why it's worth watching, who it's for. 60-85 words. End with a short call to save or follow.",
        },
        "on_screen_hook": {"type": "string", "description": "3-6 word text shown big on the first frame."},
        "watch_if_you_liked": {"type": "array", "items": {"type": "string"}, "description": "2-3 well-known similar titles."},
        "caption": {"type": "string", "description": "Instagram caption, 2-4 short lines, may use a few emojis, mention where to stream if known, ask a question to drive comments. No hashtags here."},
        "hashtags": {"type": "array", "items": {"type": "string"}, "description": "12-18 relevant hashtags without the # sign, mix of broad and niche (genre, platform, India)."},
    },
    "required": ["hook", "voiceover", "on_screen_hook", "watch_if_you_liked", "caption", "hashtags"],
    "additionalProperties": False,
}


@dataclass
class Script:
    hook: str
    voiceover: str
    on_screen_hook: str
    caption: str
    hashtags: list[str] = field(default_factory=list)
    watch_if_you_liked: list[str] = field(default_factory=list)

    @property
    def spoken(self) -> str:
        return f"{self.hook.strip()} {self.voiceover.strip()}".strip()

    @property
    def full_caption(self) -> str:
        tags = " ".join("#" + re.sub(r"[^\w]", "", t) for t in self.hashtags if t)
        return f"{self.caption.strip()}\n\n{tags}".strip()


def _facts(t: Title) -> str:
    src, val = t.best_rating
    return json.dumps(
        {
            "title": t.name,
            "type": "movie" if t.media_type == "movie" else "TV series",
            "year": t.year,
            "genres": t.genres,
            "runtime_or_seasons": t.runtime,
            "certification": t.certification,
            "official_synopsis": t.overview,
            "tagline": t.tagline,
            "keywords": t.keywords,
            "starring": t.cast,
            "director_or_creator": t.creators,
            "original_language": t.original_language,
            f"{src}_rating": val,
            "rotten_tomatoes": t.rotten_tomatoes,
            "streaming_in_india_on": [p["name"] for p in t.providers],
        },
        ensure_ascii=False,
        indent=1,
    )


def write_script(t: Title, settings: Settings) -> Script:
    try:
        import anthropic
    except ImportError:
        print("  ! anthropic package not installed; using the template script")
        return template_script(t)

    try:
        client = anthropic.Anthropic()
        response = client.beta.messages.create(
            model=settings.anthropic_model,
            max_tokens=16000,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            system=SYSTEM,
            output_config={"effort": "medium", "format": {"type": "json_schema", "schema": SCHEMA}},
            messages=[{"role": "user", "content": f"Write the Reel for this title. Data:\n{_facts(t)}"}],
        )
    except anthropic.AuthenticationError:
        print("  ! No working Anthropic credentials (set ANTHROPIC_API_KEY); using the template script")
        return template_script(t)
    except anthropic.APIError as e:
        print(f"  ! Claude API error ({e}); using the template script")
        return template_script(t)

    if response.stop_reason == "refusal":
        print("  ! Claude declined this title; using the template script")
        return template_script(t)
    text = next(b.text for b in response.content if b.type == "text")
    data = json.loads(text)
    return Script(**data)


def template_script(t: Title) -> Script:
    """Offline fallback when there is no Anthropic key: built only from the official synopsis."""
    kind = "movie" if t.media_type == "movie" else "series"
    genre = " ".join(g.lower() for g in t.genres[:2]) or kind
    sentences = re.split(r"(?<=[.!?])\s+", t.overview.strip())
    premise = " ".join(sentences[:2])
    where = f" It's streaming on {t.providers[0]['name']}." if t.providers else ""
    return Script(
        hook=f"Looking for a {genre} {kind} you can't stop watching?",
        voiceover=f"Watch {t.name}. {premise}{where} Save this for your next binge and follow for daily picks.",
        on_screen_hook=f"Your next {kind} binge",
        caption=f"{t.label} 🎬\n{t.tagline or ''}\nHave you watched it? Tell us below 👇",
        hashtags=["movierecommendations", "whattowatch", "bingewatch", "moviereels", "indianmovielovers"]
        + [re.sub(r"\W", "", g.lower()) for g in t.genres[:3]]
        + ([re.sub(r"\W", "", t.providers[0]["name"].lower())] if t.providers else []),
        watch_if_you_liked=[],
    )
