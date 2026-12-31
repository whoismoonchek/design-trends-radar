English | [Русский](HOW_IT_WORKS.ru.md). Back to the [guide](../README.md)

# How it works

Details for the curious. You don't need them to use the bot.

## The path of one issue

```mermaid
flowchart TD
    A["sources.json + CropDen + Product Hunt + GitHub"] --> B["Collectors<br/>RSS + Google News + YouTube + YouTube API + Social Sizes + PH + GitHub"]
    M["archive/<br/>past issues"] --> C
    B --> C["Relevance Filter<br/>Drop sponsored and already linked + Gemini 1-10 score (keep 6+) + repeat mark"]
    C --> D["Gemini Pass 1<br/>Structured Research Dossier"]
    B --> E["Gemini Thumbnail Vision<br/>15-20 top-viewed thumbnails via Part.from_bytes"]
    D --> F["Gemini Pass 2<br/>Issue + Title + Telegram Teaser"]
    E --> F
    F --> H["Archive first<br/>archive/YYYY-WXX.md"]
    H --> G["Telegraph API (4 retries, 30s timeout)<br/>Instant View or GitHub Archive Fallback"]
    G --> I["Telegram Bot API<br/>Teaser + Stats + Telegraph / GitHub Link"]
    I --> J["GitHub Actions<br/>Commit archive/ and data/"]
```

1. **Collects fresh materials** from the last `DAYS_BACK` days:
   - **RSS feeds** (`sources.json` → `rss`): full-text extraction via `trafilatura` with RSS summary fallback and automatic sponsored/advertorial filtering.
   - **Google News RSS** (`sources.json` → `news_queries`): up to 5 items per query, redirect URL decoding via `googlenewsdecoder` (with RSS metadata fallback), and title deduplication.
   - **YouTube channels** (`sources.json` → `youtube`): `@handle` resolution, Atom RSS feeds, view stats, and video transcripts via `youtube-transcript-api`.
   - **YouTube Data API v3 Search** (`sources.json` → `youtube_search`, optional via `YOUTUBE_API_KEY`): top weekly videos by view count (up to 7 search calls), pulling metadata, view counts, and `maxres`/`high` thumbnails.
   - **Social Media Image Sizes Diff** (CropDen JSON over HTTP): saves a snapshot to `data/social_sizes.json` and adds a corpus alert whenever platform dimensions or safe zones change.
   - **Product Hunt API v2** (optional via `PRODUCTHUNT_TOKEN`): top weekly launches across `design`, `artificial-intelligence`, and `productivity`, filtered to graphics, video, and 3D tools.
   - **GitHub** (`sources.json` → `github_topics`): projects created in the last 60 days with at least 15 stars. No extra key is needed.
2. **Filters relevance with Gemini**: drops sponsored content immediately, then scores every item from 1 to 10 against the reader profile from your settings, passing only `6+` items to Pass 1.
   - **Memory:** materials that a past issue already linked to are removed. Gemini also gets the text of the last 4 issues and marks materials about the same stories. They don't take the place of fresh topics, and after Pass 1 the code removes them from every section except *Updates on past stories*.
   - A copy of the project ignores the issues of the previous owner (`data/owner.txt` keeps the start date).
3. **Runs multimodal & two-pass Gemini synthesis** (`google-genai`):
   - **Pass 1 (Research Dossier):** Synthesizes news, platform/tool updates, AI tools, motion & 3D insights, an interview discussion case, portfolio exercises, verified URLs, and images — distinguishing single-author opinions from multi-source trends.
   - **Thumbnail Vision Analysis:** Downloads the 15–20 most-viewed YouTube thumbnails and sends them to Gemini as images (`types.Part.from_bytes`) to break down composition, faces/emotions, text styling, color, background, and feed standout factors.
   - **Pass 2 (Sunday Issue):** Writes a practical issue in your language structured into focused sections (omitting any section with no real data), embeds 1–2 analyzed thumbnails, and generates a short title and Telegram teaser (`<= 900` chars).
4. **Archives & Publishes Safely**: saves the full issue to `archive/YYYY-WXX.md` and updates `archive/README.md` *before* calling Telegraph so an issue is never lost. Publishes Markdown to **Telegraph** (retried up to 4 times with 10/30/60s pauses and a 30s timeout) and sends the teaser, stats, and Instant View link to **Telegram**. If Telegraph fails, the bot does not abort — it still sends the teaser to Telegram with a direct link to the archive file on GitHub. After delivery, records the timestamp in `data/last_run.txt` to prevent duplicate runs within 72 hours.

## What each file is for

| File | Purpose |
|---|---|
| `settings.json` | Example settings: language and who the digest is for. Put yours here in a private copy, or into the `SETTINGS_JSON` secret |
| `sources.json` | Websites, YouTube channels, search phrases and GitHub topics |
| `digest.py` | The bot itself: collects, filters, writes, publishes |
| `settings.py` | Finds your settings (the secret, `settings.local.json` or `settings.json`) and explains typos |
| `i18n.py` | Message texts and section names in four languages |
| `check.py` | The "Check my setup" button |
| `archive/` | All issues. The bot reads them to avoid repeats |
| `data/` | Time of the last run, owner of the copy and the latest social media sizes |
| `tests/` | Tests that don't use any API |

The instructions for Gemini inside `digest.py` are in Russian. For other languages `i18n.py` swaps the section names and asks for the whole issue in your language.

## Schedule

GitHub starts the bot on Sundays at 17:37 UTC. To change it, edit `cron` in `.github/workflows/weekly_digest.yml`.

GitHub can start scheduled runs late. If you need an exact time, let the free [cron-job.org](https://cron-job.org) press the run button for you through GitHub's `workflow_dispatch`. If both fire, the second run stops by itself: there is a 72-hour guard. The `force` box skips it.

## Run it on your computer

```bash
python -m venv .venv
source .venv/bin/activate               # Windows: .\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
cp .env.example .env                    # put your keys into .env
cp settings.json settings.local.json    # put your settings there and remove the "example" line

python check.py                         # check the keys
python digest.py --dry-run              # collect and filter only, nothing is sent
python digest.py                        # a real run
python -m unittest discover -s tests    # tests, no limits spent
```

Optional: `TELEGRAPH_ACCESS_TOKEN` keeps all issues under one Telegraph account (created automatically if empty). Secrets `GIT_AUTHOR_NAME` and `GIT_AUTHOR_EMAIL` set the author of automatic commits.
