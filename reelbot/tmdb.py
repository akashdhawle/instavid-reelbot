"""TMDB (themoviedb.org) client: search, details, images, trailer, India streaming."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import requests

from .config import Settings

API = "https://api.themoviedb.org/3"
IMG = "https://image.tmdb.org/t/p"


@dataclass
class Title:
    tmdb_id: int
    media_type: str  # "movie" or "tv"
    name: str
    year: str
    overview: str
    tagline: str = ""
    genres: list[str] = field(default_factory=list)
    keywords: list[str] = field(default_factory=list)
    cast: list[str] = field(default_factory=list)
    creators: list[str] = field(default_factory=list)  # directors / creators
    runtime: str = ""  # "2h 28m" or "3 seasons"
    certification: str = ""
    tmdb_rating: float = 0.0
    tmdb_votes: int = 0
    imdb_id: str = ""
    imdb_rating: str = ""
    imdb_votes: str = ""
    rotten_tomatoes: str = ""
    original_language: str = ""
    providers: list[dict] = field(default_factory=list)  # [{"name", "logo_url"}] streaming in region
    trailer_youtube_key: str = ""
    poster_urls: list[str] = field(default_factory=list)
    backdrop_urls: list[str] = field(default_factory=list)

    @property
    def label(self) -> str:
        return f"{self.name} ({self.year})" if self.year else self.name

    @property
    def trailer_url(self) -> str:
        return f"https://www.youtube.com/watch?v={self.trailer_youtube_key}" if self.trailer_youtube_key else ""

    @property
    def best_rating(self) -> tuple[str, str]:
        """(source, value) to show on screen."""
        if self.imdb_rating and self.imdb_rating != "N/A":
            return "IMDb", self.imdb_rating
        return "TMDB", f"{self.tmdb_rating:.1f}"


class TMDB:
    def __init__(self, settings: Settings):
        self.s = settings
        if not (settings.tmdb_api_key or settings.tmdb_read_token):
            raise RuntimeError("Set TMDB_API_KEY or TMDB_READ_TOKEN (free at themoviedb.org/settings/api).")
        self.http = requests.Session()
        if settings.tmdb_read_token:
            self.http.headers["Authorization"] = f"Bearer {settings.tmdb_read_token}"

    def get(self, path: str, **params: Any) -> dict:
        if self.s.tmdb_api_key and not self.s.tmdb_read_token:
            params["api_key"] = self.s.tmdb_api_key
        params.setdefault("language", self.s.language)
        r = self.http.get(f"{API}{path}", params=params, timeout=30)
        r.raise_for_status()
        return r.json()

    # ---------- finding titles ----------
    def search(self, query: str, media_type: str | None = None) -> tuple[str, int]:
        """Return (media_type, id) of the best match for a free-text title like 'Dark' or 'Dune 2021'."""
        year = None
        parts = query.rsplit(" ", 1)
        if len(parts) == 2 and parts[1].isdigit() and len(parts[1]) == 4:
            query, year = parts[0], parts[1]
        if media_type in ("movie", "tv"):
            params = {"query": query}
            if year:
                params["year" if media_type == "movie" else "first_air_date_year"] = year
            results = [dict(r, media_type=media_type) for r in self.get(f"/search/{media_type}", **params)["results"]]
        else:
            results = [r for r in self.get("/search/multi", query=query)["results"] if r.get("media_type") in ("movie", "tv")]
            if year:
                dated = [r for r in results if (r.get("release_date") or r.get("first_air_date") or "").startswith(year)]
                results = dated or results
        if not results:
            raise LookupError(f"No movie or series found on TMDB for '{query}'.")
        # Prefer exact name matches, then popularity.
        q = query.lower()
        results.sort(key=lambda r: ((r.get("title") or r.get("name") or "").lower() != q, -r.get("popularity", 0)))
        return results[0]["media_type"], results[0]["id"]

    def trending(self, window: str = "week", pages: int = 2) -> list[dict]:
        out = []
        for p in range(1, pages + 1):
            out += [r for r in self.get(f"/trending/all/{window}", page=p)["results"] if r.get("media_type") in ("movie", "tv")]
        return out

    def discover_streaming(self, media_type: str, pages: int = 2) -> list[dict]:
        """Well-rated titles that are on subscription streaming in the region."""
        out = []
        for p in range(1, pages + 1):
            res = self.get(
                f"/discover/{media_type}",
                page=p,
                watch_region=self.s.region,
                with_watch_monetization_types="flatrate",
                sort_by="popularity.desc",
                **{"vote_average.gte": self.s.min_rating, "vote_count.gte": self.s.min_votes},
            )["results"]
            out += [dict(r, media_type=media_type) for r in res]
        return out

    # ---------- full details ----------
    def details(self, media_type: str, tmdb_id: int) -> Title:
        extra = "videos,images,external_ids,keywords,watch/providers," + (
            "credits,release_dates" if media_type == "movie" else "aggregate_credits,content_ratings"
        )
        d = self.get(
            f"/{media_type}/{tmdb_id}",
            append_to_response=extra,
            include_image_language="en,null",
            include_video_language="en,null," + self.s.language.split("-")[0],
        )
        is_movie = media_type == "movie"
        name = d.get("title") if is_movie else d.get("name")
        date = (d.get("release_date") if is_movie else d.get("first_air_date")) or ""

        if is_movie:
            mins = d.get("runtime") or 0
            runtime = f"{mins // 60}h {mins % 60}m" if mins else ""
            crew = d.get("credits", {}).get("crew", [])
            creators = [c["name"] for c in crew if c.get("job") == "Director"][:2]
            cast = [c["name"] for c in d.get("credits", {}).get("cast", [])[:5]]
            kw = [k["name"] for k in d.get("keywords", {}).get("keywords", [])]
            cert = ""
            for rel in d.get("release_dates", {}).get("results", []):
                if rel["iso_3166_1"] in (self.s.region, "US"):
                    c = next((x["certification"] for x in rel["release_dates"] if x.get("certification")), "")
                    if c:
                        cert = c
                        if rel["iso_3166_1"] == self.s.region:
                            break
        else:
            n = d.get("number_of_seasons") or 0
            runtime = f"{n} season{'s' if n != 1 else ''}" if n else ""
            creators = [c["name"] for c in d.get("created_by", [])][:2]
            cast = [c["name"] for c in d.get("aggregate_credits", {}).get("cast", [])[:5]]
            kw = [k["name"] for k in d.get("keywords", {}).get("results", [])]
            cert = ""
            for cr in d.get("content_ratings", {}).get("results", []):
                if cr["iso_3166_1"] in (self.s.region, "US") and cr.get("rating"):
                    cert = cr["rating"]
                    if cr["iso_3166_1"] == self.s.region:
                        break

        # Streaming providers in the region (subscription first, then free/ads).
        prov_region = d.get("watch/providers", {}).get("results", {}).get(self.s.region, {})
        providers, seen = [], set()
        for kind in ("flatrate", "free", "ads"):
            for p in prov_region.get(kind, []):
                if p["provider_name"] not in seen:
                    seen.add(p["provider_name"])
                    providers.append({"name": p["provider_name"], "logo_url": f"{IMG}/w154{p['logo_path']}" if p.get("logo_path") else ""})

        # Official YouTube trailer, best first.
        vids = [v for v in d.get("videos", {}).get("results", []) if v.get("site") == "YouTube"]
        vids.sort(key=lambda v: (v.get("type") != "Trailer", not v.get("official"), v.get("iso_639_1") != "en", -(v.get("size") or 0)))
        trailer = vids[0]["key"] if vids and vids[0].get("type") in ("Trailer", "Teaser") else ""

        imgs = d.get("images", {})
        backdrops = sorted(imgs.get("backdrops", []), key=lambda i: (i.get("iso_639_1") is not None, -i.get("vote_average", 0)))
        posters = sorted(imgs.get("posters", []), key=lambda i: (i.get("iso_639_1") not in ("en", None), -i.get("vote_average", 0)))
        backdrop_urls = [f"{IMG}/original{b['file_path']}" for b in backdrops[:10]]
        poster_urls = [f"{IMG}/w780{p['file_path']}" for p in posters[:3]]
        if not backdrop_urls and d.get("backdrop_path"):
            backdrop_urls = [f"{IMG}/original{d['backdrop_path']}"]
        if not poster_urls and d.get("poster_path"):
            poster_urls = [f"{IMG}/w780{d['poster_path']}"]

        return Title(
            tmdb_id=tmdb_id,
            media_type=media_type,
            name=name,
            year=date[:4],
            overview=d.get("overview", ""),
            tagline=d.get("tagline", ""),
            genres=[g["name"] for g in d.get("genres", [])],
            keywords=kw[:12],
            cast=cast,
            creators=creators,
            runtime=runtime,
            certification=cert,
            tmdb_rating=float(d.get("vote_average") or 0),
            tmdb_votes=int(d.get("vote_count") or 0),
            imdb_id=d.get("external_ids", {}).get("imdb_id") or d.get("imdb_id") or "",
            original_language=d.get("original_language", ""),
            providers=providers,
            trailer_youtube_key=trailer,
            poster_urls=poster_urls,
            backdrop_urls=backdrop_urls,
        )
