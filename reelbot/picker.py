"""Choose what to post next: your queue first, then trending / top streaming titles not posted before."""
from __future__ import annotations

import json
import random
from datetime import datetime, timezone
from pathlib import Path

from .config import DATA, Settings
from .tmdb import TMDB

HISTORY = DATA / "history.json"
QUEUE = DATA / "queue.txt"


def load_history() -> list[dict]:
    return json.loads(HISTORY.read_text()) if HISTORY.exists() else []


def posted_keys() -> set[str]:
    return {f"{h['media_type']}:{h['tmdb_id']}" for h in load_history()}


def record(media_type: str, tmdb_id: int, name: str, video: Path, posted: bool, media_id: str = "") -> None:
    hist = load_history()
    hist.append({
        "media_type": media_type, "tmdb_id": tmdb_id, "name": name,
        "video": str(video), "posted": posted, "ig_media_id": media_id,
        "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    })
    HISTORY.parent.mkdir(parents=True, exist_ok=True)
    HISTORY.write_text(json.dumps(hist, indent=1, ensure_ascii=False))


def pop_queue() -> str | None:
    """Take the first line of data/queue.txt (one title per line, optional 'movie:' / 'tv:' prefix)."""
    if not QUEUE.exists():
        return None
    lines = [l for l in QUEUE.read_text(encoding="utf-8").splitlines() if l.strip() and not l.startswith("#")]
    if not lines:
        return None
    first, rest = lines[0], lines[1:]
    comments = [l for l in QUEUE.read_text(encoding="utf-8").splitlines() if l.startswith("#")]
    QUEUE.write_text("\n".join(comments + rest) + "\n", encoding="utf-8")
    return first.strip()


def auto_pick(tmdb: TMDB, settings: Settings) -> tuple[str, int]:
    """Return (media_type, tmdb_id) for the next title to make a Reel about."""
    queued = pop_queue()
    done = posted_keys()
    if queued:
        mt = None
        if ":" in queued and queued.split(":", 1)[0] in ("movie", "tv"):
            mt, queued = queued.split(":", 1)
        media_type, tmdb_id = tmdb.search(queued.strip(), mt)
        if f"{media_type}:{tmdb_id}" not in done:
            return media_type, tmdb_id

    # Alternate series / movies day by day.
    prefer = "tv" if len(load_history()) % 2 == 0 else "movie"
    pool = tmdb.discover_streaming(prefer) + tmdb.trending()
    good = [
        r for r in pool
        if f"{r['media_type']}:{r['id']}" not in done
        and (r.get("vote_average") or 0) >= settings.min_rating
        and (r.get("vote_count") or 0) >= settings.min_votes
        and r.get("backdrop_path")
        and r.get("overview")
    ]
    if not good:
        raise LookupError("No new titles passed the filters; lower MIN_RATING / MIN_VOTES or add titles to data/queue.txt")
    # Weighted towards the most popular, with some variety.
    good.sort(key=lambda r: -(r.get("popularity") or 0))
    choice = random.choice(good[: min(8, len(good))])
    return choice["media_type"], choice["id"]
