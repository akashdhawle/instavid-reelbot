# ReelBot: automated movie and series recommendation Reels

You type a title, or let it choose one, and it makes a ready-to-post 1080x1920 Instagram Reel:

1. **Cover.** Claude looks at the official stills and picks the most scroll-stopping one that doesn't spoil anything. It's cropped around the subject and the bold hook text goes on top. This frame is the Reel's first frame and its Instagram cover.
2. **Body.** Short trailer clips (from the first ~70% of the trailer, cut on scene changes) mixed with official stills that slowly zoom and pan.
3. **On screen.** The title, year, genre, runtime or seasons, the **IMDb rating** (plus Rotten Tomatoes), the logo of where it streams in India, and big word-by-word captions.
4. **Voiceover.** A spoiler-free script written by Claude from the official synopsis only, read by a free Indian English neural voice.
5. **End card.** The poster, rating, "Streaming on …", "If you liked …" and "Follow @you".
6. **Caption and hashtags** are written for you, and it can **post to Instagram** by itself.

## Quick start (on your computer)

You need Python 3.10+ and ffmpeg (`brew install ffmpeg` on Mac, `winget install ffmpeg` on Windows).

```bash
pip install -r requirements.txt
cp .env.example .env        # then fill in the keys below
python -m reelbot demo      # offline test render, no keys needed
python -m reelbot make "Dark"
python -m reelbot make "Dune 2021" --type movie
python -m reelbot auto      # picks the next title by itself
```

Each run writes `output/<title>/reel.mp4`, `cover.jpg`, `caption.txt` and `info.json`. Add `--post` to publish, or `--no-trailer` to use stills only.

## Keys (all free except Claude, which costs about ₹1–3 per Reel)

| Key | Where | Used for |
|---|---|---|
| `TMDB_READ_TOKEN` | themoviedb.org → sign up → Settings → API → "API Read Access Token" | plot, stills, posters, trailer link, India streaming |
| `OMDB_API_KEY` | omdbapi.com/apikey.aspx (free) | IMDb rating, Rotten Tomatoes |
| `ANTHROPIC_API_KEY` | console.anthropic.com → API keys | script, caption, hashtags, cover pick |

Without the Claude key it still works: it uses a simple template script and picks the cover by colour and contrast.

## Choosing titles automatically

`auto` works through `data/queue.txt` first (one title per line, top to bottom). When the queue is empty, it picks from TMDB's trending titles and popular titles that stream in India, rated `MIN_RATING`+ with `MIN_VOTES`+ votes. It alternates series and movies and never repeats anything in `data/history.json`.

## Instagram setup (one time, about 20 minutes)

Posting uses the official Instagram Graph API.

1. In the Instagram app, switch the account to **Professional** (Creator or Business), then link it to a **Facebook Page** (Settings → Account Center, or from the Page's settings).
2. Go to developers.facebook.com → **Create app** → choose the "Business" type, and add the **Instagram** product (API setup with Facebook login).
3. In the **Graph API Explorer**, choose your app and request `instagram_basic`, `instagram_content_publish`, `pages_show_list` and `pages_read_engagement`. Generate a user token, then **exchange it for a long-lived token** (60 days) with the Access Token Debugger's "Extend" button.
4. Get your IG user id: `GET /me/accounts`, then `GET /{page-id}?fields=instagram_business_account`.
5. Put `IG_USER_ID` and `IG_ACCESS_TOKEN` in `.env` (or in GitHub secrets).

Instagram allows 50 API posts per 24 hours. The long-lived token lasts 60 days, so refresh it before it expires (or use a System User token from Business Settings, which doesn't expire).

## Run it every day

**Option A: GitHub Actions (free, runs in the cloud).** Push this folder to a **private** GitHub repo. Add the keys under Settings → Secrets and variables → Actions as secrets (`TMDB_READ_TOKEN`, `OMDB_API_KEY`, `ANTHROPIC_API_KEY`, `IG_USER_ID`, `IG_ACCESS_TOKEN`), and add a variable `IG_HANDLE`. It runs every day at 6 PM IST. Each run's Reel can be downloaded from the run page. When you're happy with the results, add the variable `AUTO_POST=1` and it posts by itself. You can also start a run by hand from the Actions tab, with a title.
> YouTube often blocks downloads from cloud servers. When that happens, the run continues with stills only. For trailer clips every day, use option B.

**Option B: your computer.** Schedule `python -m reelbot auto --post` once a day, with cron on Mac or Linux (`0 18 * * * cd /path/to/instavid && python3 -m reelbot auto --post`) or Task Scheduler on Windows.

## Tuning

Everything is in `.env`: the voice (`TTS_VOICE`, for example `hi-IN-MadhurNeural` for Hindi), the speed (`TTS_RATE`), the clip and still lengths, `USE_TRAILER`, and `TRAILER_AUDIO_VOLUME`. Put royalty-free music in `assets/music/` and it's mixed in quietly.

## Copyright, honestly

The trailer clips and stills belong to the studios. Short clips with your own commentary and voice are common on Instagram, but Reels can still be muted or removed, and repeated claims can hurt the account. To lower the risk, keep the clips short (the default is 1.8s), keep the trailer audio off (the default), and use your own voice and commentary. If an account starts getting flagged, set `USE_TRAILER=0`. Fonts: Inter (SIL Open Font License).
