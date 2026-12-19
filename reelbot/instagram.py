"""Publish a Reel with the Instagram Graph API (resumable upload of a local file, Facebook Login for Business).

Needs an Instagram Business or Creator account connected to a Facebook Page, a Meta app with
instagram_basic + instagram_content_publish permissions, the IG user id and a long-lived access token.
"""
from __future__ import annotations

import time
from pathlib import Path

import requests

from .config import Settings

GRAPH = "https://graph.facebook.com"


class InstagramError(RuntimeError):
    pass


def _check(r: requests.Response) -> dict:
    try:
        data = r.json()
    except ValueError:
        r.raise_for_status()
        raise
    if r.status_code >= 400 or "error" in data:
        raise InstagramError(str(data.get("error", data)))
    return data


def publish_reel(video: Path, caption: str, settings: Settings, share_to_feed: bool = True) -> str:
    if not (settings.ig_user_id and settings.ig_access_token):
        raise InstagramError("Set IG_USER_ID and IG_ACCESS_TOKEN to post (see README, 'Instagram setup').")
    v, auth = settings.ig_api_version, {"Authorization": f"OAuth {settings.ig_access_token}"}

    # 1) Create a container and start a resumable upload session.
    data = _check(requests.post(
        f"{GRAPH}/{v}/{settings.ig_user_id}/media",
        headers=auth,
        data={
            "media_type": "REELS",
            "upload_type": "resumable",
            "caption": caption[:2200],
            "share_to_feed": "true" if share_to_feed else "false",
            "thumb_offset": "0",  # first frame = the designed cover
        },
        timeout=60,
    ))
    container, upload_uri = data["id"], data["uri"]

    # 2) Upload the bytes.
    size = video.stat().st_size
    with open(video, "rb") as f:
        _check(requests.post(upload_uri, headers={**auth, "offset": "0", "file_size": str(size)}, data=f, timeout=600))

    # 3) Wait for Instagram to process it.
    for _ in range(60):
        st = _check(requests.get(f"{GRAPH}/{v}/{container}", headers=auth,
                                 params={"fields": "status_code,status"}, timeout=30))
        code = st.get("status_code")
        if code == "FINISHED":
            break
        if code in ("ERROR", "EXPIRED"):
            raise InstagramError(f"Processing failed: {st.get('status')}")
        time.sleep(10)
    else:
        raise InstagramError("Timed out waiting for Instagram to process the video.")

    # 4) Publish.
    pub = _check(requests.post(f"{GRAPH}/{v}/{settings.ig_user_id}/media_publish", headers=auth,
                               data={"creation_id": container}, timeout=60))
    return pub["id"]
