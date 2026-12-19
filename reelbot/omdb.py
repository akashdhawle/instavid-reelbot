"""OMDb (omdbapi.com) for the real IMDb rating and Rotten Tomatoes score."""
from __future__ import annotations

import requests

from .config import Settings
from .tmdb import Title


def enrich_ratings(title: Title, settings: Settings) -> Title:
    if not (settings.omdb_api_key and title.imdb_id):
        return title
    try:
        r = requests.get(
            "https://www.omdbapi.com/",
            params={"i": title.imdb_id, "apikey": settings.omdb_api_key},
            timeout=20,
        )
        r.raise_for_status()
        d = r.json()
    except requests.RequestException as e:
        print(f"  ! OMDb lookup failed ({e}); falling back to the TMDB rating")
        return title
    if d.get("Response") != "True":
        return title
    title.imdb_rating = d.get("imdbRating", "") if d.get("imdbRating") != "N/A" else ""
    title.imdb_votes = d.get("imdbVotes", "") if d.get("imdbVotes") != "N/A" else ""
    for rating in d.get("Ratings", []):
        if rating.get("Source") == "Rotten Tomatoes":
            title.rotten_tomatoes = rating.get("Value", "")
    return title
