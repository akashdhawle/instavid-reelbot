"""Settings, read from environment variables (or a .env file in the project root)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FONTS = ROOT / "assets" / "fonts"
DATA = ROOT / "data"


def _load_dotenv() -> None:
    env = ROOT / ".env"
    if not env.exists():
        return
    for line in env.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        os.environ.setdefault(key.strip(), val.strip().strip('"').strip("'"))


_load_dotenv()


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


@dataclass
class Settings:
    # Data sources
    tmdb_api_key: str = field(default_factory=lambda: _env("TMDB_API_KEY"))
    tmdb_read_token: str = field(default_factory=lambda: _env("TMDB_READ_TOKEN"))
    omdb_api_key: str = field(default_factory=lambda: _env("OMDB_API_KEY"))
    region: str = field(default_factory=lambda: _env("REGION", "IN"))
    language: str = field(default_factory=lambda: _env("LANGUAGE", "en-US"))

    # Script writing
    anthropic_model: str = field(default_factory=lambda: _env("ANTHROPIC_MODEL", "claude-opus-5-5"))
    handle: str = field(default_factory=lambda: _env("IG_HANDLE", "@yourhandle"))

    # Voice (Microsoft Edge neural voices). en-IN-PrabhatNeural / en-IN-NeerjaNeural / hi-IN-MadhurNeural ...
    voice: str = field(default_factory=lambda: _env("TTS_VOICE", "en-IN-PrabhatNeural"))
    voice_rate: str = field(default_factory=lambda: _env("TTS_RATE", "+8%"))

    # Footage
    use_trailer: bool = field(default_factory=lambda: _env("USE_TRAILER", "1") == "1")
    trailer_audio_volume: float = field(default_factory=lambda: float(_env("TRAILER_AUDIO_VOLUME", "0.0")))
    clip_seconds: float = field(default_factory=lambda: float(_env("CLIP_SECONDS", "1.8")))
    still_seconds: float = field(default_factory=lambda: float(_env("STILL_SECONDS", "2.2")))

    # Auto-pick filters
    min_rating: float = field(default_factory=lambda: float(_env("MIN_RATING", "7.0")))
    min_votes: int = field(default_factory=lambda: int(_env("MIN_VOTES", "300")))

    # Instagram (Graph API, Facebook Login for Business)
    ig_user_id: str = field(default_factory=lambda: _env("IG_USER_ID"))
    ig_access_token: str = field(default_factory=lambda: _env("IG_ACCESS_TOKEN"))
    ig_api_version: str = field(default_factory=lambda: _env("IG_API_VERSION", "v23.0"))

    output_dir: Path = field(default_factory=lambda: Path(_env("OUTPUT_DIR", str(ROOT / "output"))))
