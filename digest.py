#!/usr/bin/env python3
"""Design Trends Radar — Weekly Deep Research Bot for Graphic & Digital Designers.

Pipeline:
1. Collects recent items (last DAYS_BACK days) from RSS feeds, YouTube channels
   (Atom RSS + transcripts), and Reddit (top weekly posts + top 5 comments).
2. Runs a two-pass analysis with Gemini (`google-genai`):
   - Pass 1: Synthesizes a structured research dossier with verified URLs & images.
   - Pass 2: Writes a 10,000–16,000-character Sunday issue (language: your settings) plus a
     short title and Telegram teaser (<= 900 chars).
3. Converts Markdown to Telegraph Node objects and publishes via api.telegra.ph
   (auto-creating an account if TELEGRAPH_ACCESS_TOKEN is not set).
4. Sends the teaser, source stats, and Telegraph Instant View link to Telegram.
5. Archives the full issue to `archive/YYYY-WXX.md` and lists it in `archive/README.md`.
"""

from __future__ import annotations

import argparse
import calendar
import html
import json
import logging
import os
import re
import sys
import time
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote_plus, urljoin, urlparse

import feedparser
import requests
import trafilatura
from dotenv import load_dotenv
from google import genai
from google.genai import types
from youtube_transcript_api import YouTubeTranscriptApi

from i18n import TEXTS, localize_prompt, set_language, t
from settings import SettingsError, build_project_goal, load_active_settings

try:
    from googlenewsdecoder import gnewsdecoder
except ImportError:  # pragma: no cover
    gnewsdecoder = None

# ---------------------------------------------------------------------------
# Paths & Constants
# ---------------------------------------------------------------------------

BASE_DIR = Path(__file__).resolve().parent
SOURCES_PATH = BASE_DIR / "sources.json"
ARCHIVE_DIR = BASE_DIR / "archive"
DATA_DIR = BASE_DIR / "data"
SOCIAL_SIZES_PATH = DATA_DIR / "social_sizes.json"
LAST_RUN_PATH = DATA_DIR / "last_run.txt"
OWNER_PATH = DATA_DIR / "owner.txt"
ARCHIVE_INDEX_PATH = ARCHIVE_DIR / "README.md"
MIN_HOURS_BETWEEN_RUNS = 72

# Memory: the bot reads its own recent issues so that it doesn't tell the same story twice.
RECENT_ISSUES_LIMIT = 4
MAX_RECENT_ISSUE_CHARS = 12_000
MAX_COVERED_ITEMS = 8

GITHUB_SEARCH_URL = "https://api.github.com/search/repositories"
GITHUB_DAYS_BACK = 60
GITHUB_MIN_STARS = 15
MAX_GITHUB_REPOS_PER_TOPIC = 5
MAX_GITHUB_REPOS = 15

CROPDEN_JSON_URL = "https://cropden.com/data/social-media-image-sizes.json"
CROPDEN_PAGE_URL = "https://cropden.com/social-media-image-sizes"
DEFAULT_REPOSITORY = "whoismoonchek/design-trends-radar"
PRODUCT_HUNT_GRAPHQL_URL = "https://api.producthunt.com/v2/api/graphql"
PRODUCT_HUNT_TOPICS = ("design", "artificial-intelligence", "productivity")
PRODUCT_HUNT_VISUAL_RE = re.compile(
    r"\b("
    r"graphic|graphics|image|images|photo|photos|photography|illustration|vector|svg|"
    r"font|fonts|typography|icon|icons|logo|logos|banner|banners|thumbnail|thumbnails|"
    r"poster|mockup|mockups|canvas|figma|photoshop|illustrator|indesign|canva|"
    r"palette|color|colour|creative|creatives|visual|visuals|upscal\w*|inpaint\w*|outpaint\w*|"
    r"background\s+remov\w*|texture|textures|layout|template|templates|ad\s+creative|"
    r"video|videos|motion|animation|animate|animated|after\s+effects|premiere|"
    r"reels?|shorts|vfx|storyboard|footage|cinematic|keyframe|lottie|"
    r"3d|blender|render|rendering|mesh|shader|modeling|modelling|sculpt\w*|spline|c4d|cinema\s*4d|gltf"
    r")\b",
    re.I,
)

ARCHIVE_START_MARKER = "<!-- ARCHIVE_LIST_START -->"
ARCHIVE_END_MARKER = "<!-- ARCHIVE_LIST_END -->"

HTTP_TIMEOUT = 20
ARTICLE_TIMEOUT = 15
TELEGRAPH_TIMEOUT = 30
TELEGRAPH_RETRY_DELAYS = (10, 30, 60)
TELEGRAM_RETRY_DELAYS = (10, 30, 60, 120)
MAX_RSS_ITEMS_PER_FEED = 8
MAX_GNEWS_ITEMS_PER_QUERY = 5
MAX_YT_VIDEOS_PER_CHANNEL = 5
MAX_YT_SEARCH_CALLS = 7
MAX_YT_SEARCH_RESULTS = 10
MAX_THUMBNAILS_TO_ANALYZE = 20
MAX_REDDIT_POSTS_PER_SUB = 6
MAX_REDDIT_COMMENTS = 5
MAX_ARTICLE_CHARS = 3500
MAX_TRANSCRIPT_CHARS = 5000
MAX_REDDIT_TEXT_CHARS = 3000
MAX_CORPUS_CHARS = 240_000
SPONSORED_KEYWORDS = ("sponsored", "partner-content", "advertorial", "paid-post")
RELEVANCE_MIN_SCORE = 6
MAX_ITEMS_PER_SOURCE_AFTER_FILTER = 4
FILTER_BATCH_SIZE = 300

# Описание читателя для Gemini. Заполняется из личных настроек при запуске (см. main).
PROJECT_GOAL = build_project_goal({})

BROWSER_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9,ru;q=0.8",
}

REDDIT_HEADERS = {
    "User-Agent": "DesignTrendsRadar/1.0 (weekly design research bot; +https://github.com/whoismoonchek/design-trends-radar)",
    "Accept": "application/json",
}

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("design_trends_radar")
logging.getLogger("httpx").setLevel(logging.WARNING)


# ---------------------------------------------------------------------------
# Data Structures
# ---------------------------------------------------------------------------

@dataclass
class ContentItem:
    source_type: str  # "rss" | "google_news" | "youtube" | "youtube_search" | "social_sizes" | "product_hunt" | "github" | "reddit"
    source_name: str
    title: str
    url: str
    published_at: str
    text: str
    image_url: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class CollectionStats:
    rss_total: int = 0
    rss_ok: int = 0
    google_news_total: int = 0
    google_news_ok: int = 0
    youtube_total: int = 0
    youtube_ok: int = 0
    youtube_search_total: int = 0
    youtube_search_ok: int = 0
    social_sizes_total: int = 0
    social_sizes_ok: int = 0
    product_hunt_total: int = 0
    product_hunt_ok: int = 0
    github_total: int = 0
    github_ok: int = 0
    reddit_total: int = 0
    reddit_ok: int = 0
    items_count: int = 0

    @property
    def sources_ok(self) -> int:
        return (
            self.rss_ok
            + self.google_news_ok
            + self.youtube_ok
            + self.youtube_search_ok
            + self.social_sizes_ok
            + self.product_hunt_ok
            + self.github_ok
            + self.reddit_ok
        )

    @property
    def sources_total(self) -> int:
        return (
            self.rss_total
            + self.google_news_total
            + self.youtube_total
            + self.youtube_search_total
            + self.social_sizes_total
            + self.product_hunt_total
            + self.github_total
            + self.reddit_total
        )

    def format_breakdown(self) -> str:
        parts: list[str] = []
        if self.rss_total > 0:
            parts.append(f"RSS: {self.rss_ok}")
        if self.google_news_total > 0:
            parts.append(f"Google News: {self.google_news_ok}")
        if self.youtube_total > 0:
            parts.append(f"YouTube: {self.youtube_ok}")
        if self.youtube_search_total > 0:
            parts.append(f"YouTube Search: {self.youtube_search_ok}")
        if self.social_sizes_total > 0:
            parts.append(f"CropDen: {self.social_sizes_ok}")
        if self.product_hunt_total > 0:
            parts.append(f"Product Hunt: {self.product_hunt_ok}")
        if self.github_total > 0:
            parts.append(f"GitHub: {self.github_ok}")
        if self.reddit_total > 0:
            parts.append(f"Reddit: {self.reddit_ok}")
        return ", ".join(parts)


# ---------------------------------------------------------------------------
# Text & URL Utilities
# ---------------------------------------------------------------------------

def clean_whitespace(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def is_sponsored_content(title: str, url: str) -> bool:
    lower_title = (title or "").lower()
    lower_url = (url or "").lower()
    return any(kw in lower_url or kw in lower_title for kw in SPONSORED_KEYWORDS)


def normalize_title_key(title: str) -> str:
    cleaned = clean_whitespace(title).lower()
    cleaned = re.sub(r"[^\w\s]", "", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


def strip_html(raw_html: str) -> str:
    if not raw_html:
        return ""
    no_scripts = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", raw_html, flags=re.I | re.S)
    no_tags = re.sub(r"<[^>]+>", " ", no_scripts)
    return clean_whitespace(html.unescape(no_tags))


def truncate_text(text: str, max_chars: int) -> str:
    text = text.strip()
    if len(text) <= max_chars:
        return text
    cut = text[:max_chars].rsplit(" ", 1)[0]
    return (cut if cut else text[:max_chars]) + "…"


def is_valid_image_url(url: str | None) -> bool:
    if not url or not isinstance(url, str):
        return False
    url = url.strip()
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return False
    lower_path = parsed.path.lower()
    if lower_path.endswith((".svg", ".ico", ".gif")):
        return False
    blocked_fragments = ("pixel", "spacer", "1x1", "doubleclick", "gravatar.com/avatar")
    if any(frag in url.lower() for frag in blocked_fragments):
        return False
    return True


def normalize_url(url: str | None, base_url: str = "") -> str | None:
    if not url:
        return None
    url = html.unescape(url.strip())
    if base_url and not url.startswith(("http://", "https://")):
        url = urljoin(base_url, url)
    parsed = urlparse(url)
    if parsed.scheme in ("http", "https") and parsed.netloc:
        return url
    return None


def extract_meta_image(page_html: str, base_url: str) -> str | None:
    if not page_html:
        return None
    patterns = [
        r'<meta[^>]+property=["\']og:image(?::secure_url)?["\'][^>]+content=["\']([^"\']+)["\']',
        r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']og:image(?::secure_url)?["\']',
        r'<meta[^>]+name=["\']twitter:image(?::src)?["\'][^>]+content=["\']([^"\']+)["\']',
        r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+name=["\']twitter:image(?::src)?["\']',
    ]
    for pattern in patterns:
        match = re.search(pattern, page_html, flags=re.I)
        if match:
            candidate = normalize_url(match.group(1), base_url)
            if is_valid_image_url(candidate):
                return candidate
    return None


def extract_rss_entry_image(entry: Any, base_url: str) -> str | None:
    # 1. media_content
    for media in entry.get("media_content", []) or []:
        url = normalize_url(media.get("url"), base_url)
        media_type = (media.get("type") or "").lower()
        medium = (media.get("medium") or "").lower()
        if url and (not media_type or media_type.startswith("image/") or medium == "image"):
            if is_valid_image_url(url):
                return url

    # 2. media_thumbnail
    for thumb in entry.get("media_thumbnail", []) or []:
        url = normalize_url(thumb.get("url"), base_url)
        if is_valid_image_url(url):
            return url

    # 3. enclosures / links
    for enc in entry.get("enclosures", []) or []:
        enc_type = (enc.get("type") or "").lower()
        url = normalize_url(enc.get("href") or enc.get("url"), base_url)
        if url and (enc_type.startswith("image/") or re.search(r"\.(jpe?g|png|webp)(\?|$)", url, re.I)):
            if is_valid_image_url(url):
                return url

    # 4. <img src=...> in content or summary
    html_blobs = []
    for content_block in entry.get("content", []) or []:
        if isinstance(content_block, dict) and content_block.get("value"):
            html_blobs.append(content_block["value"])
    if entry.get("summary"):
        html_blobs.append(entry["summary"])

    for blob in html_blobs:
        for img_match in re.finditer(r'<img[^>]+src=["\']([^"\']+)["\']', blob, flags=re.I):
            candidate = normalize_url(img_match.group(1), base_url)
            if is_valid_image_url(candidate):
                return candidate

    return None


def parse_feed_entry_datetime(entry: Any) -> datetime | None:
    for key in ("published_parsed", "updated_parsed", "created_parsed"):
        parsed_struct = entry.get(key)
        if parsed_struct:
            try:
                ts = calendar.timegm(parsed_struct)
                return datetime.fromtimestamp(ts, tz=timezone.utc)
            except (TypeError, ValueError, OverflowError):
                continue
    return None


# ---------------------------------------------------------------------------
# Collectors: RSS, YouTube, Reddit
# ---------------------------------------------------------------------------

def collect_rss(
    rss_sources: list[dict[str, str]],
    cutoff_dt: datetime,
    stats: CollectionStats,
) -> list[ContentItem]:
    items: list[ContentItem] = []
    stats.rss_total = len(rss_sources)

    for source in rss_sources:
        name = source.get("name", "Unknown RSS")
        feed_url = source.get("url", "")
        if not feed_url:
            continue

        logger.info("Fetching RSS: %s (%s)", name, feed_url)
        try:
            resp = requests.get(feed_url, headers=BROWSER_HEADERS, timeout=HTTP_TIMEOUT)
            resp.raise_for_status()
            parsed = feedparser.parse(resp.content)
        except Exception as exc:
            logger.warning("RSS feed failed [%s]: %s", name, exc)
            continue

        if getattr(parsed, "bozo", False) and not parsed.entries:
            logger.warning("RSS feed malformed [%s]: %s", name, getattr(parsed, "bozo_exception", "unknown"))
            continue

        stats.rss_ok += 1
        collected_for_feed = 0

        for entry in parsed.entries:
            if collected_for_feed >= MAX_RSS_ITEMS_PER_FEED:
                break

            pub_dt = parse_feed_entry_datetime(entry)
            if pub_dt is not None and pub_dt < cutoff_dt:
                continue

            link = normalize_url(entry.get("link"))
            title = clean_whitespace(entry.get("title", "Без заголовка"))
            if not link:
                continue

            if is_sponsored_content(title, link):
                logger.info("Skipping sponsored RSS item [%s]: %s (%s)", name, title, link)
                continue

            image_url = extract_rss_entry_image(entry, link)
            extracted_text = ""

            # Fetch article HTML and extract full text via trafilatura
            try:
                art_resp = requests.get(link, headers=BROWSER_HEADERS, timeout=ARTICLE_TIMEOUT)
                if art_resp.ok and art_resp.text:
                    extracted = trafilatura.extract(
                        art_resp.text,
                        url=link,
                        include_comments=False,
                        include_tables=False,
                        favor_precision=True,
                    )
                    if extracted and len(extracted.strip()) >= 180:
                        extracted_text = clean_whitespace(extracted)
                    if not image_url:
                        image_url = extract_meta_image(art_resp.text, link)
            except Exception as exc:
                logger.warning("Article fetch/extract failed [%s] %s: %s", name, link, exc)

            # Fallback to RSS content/summary
            if not extracted_text:
                raw_fallback = ""
                if entry.get("content"):
                    raw_fallback = " ".join(
                        c.get("value", "") for c in entry.get("content", []) if isinstance(c, dict)
                    )
                if not raw_fallback:
                    raw_fallback = entry.get("summary") or entry.get("description") or ""
                extracted_text = strip_html(raw_fallback)

            if not extracted_text:
                continue

            items.append(
                ContentItem(
                    source_type="rss",
                    source_name=name,
                    title=title,
                    url=link,
                    published_at=(pub_dt or datetime.now(timezone.utc)).strftime("%Y-%m-%d"),
                    text=truncate_text(extracted_text, MAX_ARTICLE_CHARS),
                    image_url=image_url,
                )
            )
            collected_for_feed += 1

        logger.info("RSS [%s]: collected %d recent items", name, collected_for_feed)

    return items


def decode_google_news_url(gnews_url: str) -> str | None:
    """Resolve a Google News RSS redirect URL to the publisher's real URL."""
    if not gnews_url:
        return None
    parsed = urlparse(gnews_url)
    if "news.google.com" not in (parsed.netloc or "").lower():
        return normalize_url(gnews_url)
    if gnewsdecoder is None:
        return None
    try:
        result = gnewsdecoder(gnews_url, interval=0.5)
        if isinstance(result, dict) and (result.get("status") or result.get("success")):
            decoded = normalize_url(result.get("decoded_url"))
            if decoded and "news.google.com" not in urlparse(decoded).netloc.lower():
                return decoded
    except Exception as exc:
        logger.debug("Google News URL decode failed (%s): %s", gnews_url, exc)
    return None


def collect_google_news(
    queries: list[str],
    cutoff_dt: datetime,
    days_back: int,
    stats: CollectionStats,
) -> list[ContentItem]:
    items: list[ContentItem] = []
    clean_queries = [q.strip() for q in queries if isinstance(q, str) and q.strip()]
    stats.google_news_total = len(clean_queries)
    seen_titles: set[str] = set()
    seen_urls: set[str] = set()

    if clean_queries and gnewsdecoder is None:
        logger.warning("googlenewsdecoder is not installed; Google News items will use RSS metadata only.")

    for idx_q, query in enumerate(clean_queries):
        if idx_q > 0:
            time.sleep(1.0)
        rss_url = (
            f"https://news.google.com/rss/search?q={quote_plus(query)}+when:{days_back}d"
            f"&hl=en-US&gl=US&ceid=US:en"
        )
        logger.info("Fetching Google News RSS: %r", query)
        try:
            resp = requests.get(rss_url, headers=BROWSER_HEADERS, timeout=HTTP_TIMEOUT)
            if resp.status_code == 429:
                logger.warning("Google News rate-limited [%s] (429); retrying after 4s...", query)
                time.sleep(4.0)
                resp = requests.get(rss_url, headers=BROWSER_HEADERS, timeout=HTTP_TIMEOUT)
            resp.raise_for_status()
            parsed = feedparser.parse(resp.content)
        except Exception as exc:
            logger.warning("Google News query failed [%s]: %s", query, exc)
            continue

        if getattr(parsed, "bozo", False) and not parsed.entries:
            logger.warning(
                "Google News feed malformed [%s]: %s",
                query,
                getattr(parsed, "bozo_exception", "unknown"),
            )
            continue

        stats.google_news_ok += 1
        collected_for_query = 0

        for entry in parsed.entries:
            if collected_for_query >= MAX_GNEWS_ITEMS_PER_QUERY:
                break

            pub_dt = parse_feed_entry_datetime(entry)
            if pub_dt is not None and pub_dt < cutoff_dt:
                continue

            gnews_link = normalize_url(entry.get("link"))
            raw_title = clean_whitespace(entry.get("title", ""))
            if not gnews_link or not raw_title:
                continue

            # Extract publisher name from <source> tag or trailing " - Publisher"
            source_obj = entry.get("source")
            publisher = ""
            if isinstance(source_obj, dict):
                publisher = clean_whitespace(source_obj.get("title", ""))
            elif source_obj is not None:
                publisher = clean_whitespace(getattr(source_obj, "title", ""))

            title = raw_title
            if publisher and title.endswith(f" - {publisher}"):
                title = title[: -(len(publisher) + 3)].strip()
            elif " - " in title:
                maybe_title, maybe_pub = title.rsplit(" - ", 1)
                if maybe_title and len(maybe_pub) <= 60:
                    title = maybe_title.strip()
                    if not publisher:
                        publisher = maybe_pub.strip()

            title_key = normalize_title_key(title)
            if not title_key or title_key in seen_titles:
                continue

            if is_sponsored_content(title, gnews_link):
                logger.info("Skipping sponsored Google News item [%s]: %s", query, title)
                continue

            decoded_url = decode_google_news_url(gnews_link)
            final_url = decoded_url or gnews_link

            if final_url in seen_urls:
                continue
            if decoded_url and is_sponsored_content(title, decoded_url):
                logger.info("Skipping sponsored decoded Google News item [%s]: %s (%s)", query, title, decoded_url)
                continue

            summary_text = strip_html(entry.get("summary") or entry.get("description") or "")
            extracted_text = ""
            image_url = None

            if decoded_url:
                try:
                    art_resp = requests.get(decoded_url, headers=BROWSER_HEADERS, timeout=ARTICLE_TIMEOUT)
                    if art_resp.ok and art_resp.text:
                        extracted = trafilatura.extract(
                            art_resp.text,
                            url=decoded_url,
                            include_comments=False,
                            include_tables=False,
                            favor_precision=True,
                        )
                        if extracted and len(extracted.strip()) >= 180:
                            extracted_text = clean_whitespace(extracted)
                        image_url = extract_meta_image(art_resp.text, decoded_url)
                except Exception as exc:
                    logger.debug("Google News article fetch failed [%s] %s: %s", query, decoded_url, exc)

            if not extracted_text:
                fallback_parts = [f"Заголовок: {title}"]
                if publisher:
                    fallback_parts.append(f"Источник: {publisher}")
                if summary_text:
                    fallback_parts.append(f"Описание: {summary_text}")
                extracted_text = "\n".join(fallback_parts)

            seen_titles.add(title_key)
            seen_urls.add(final_url)

            source_label = f"Google News ({publisher})" if publisher else f"Google News ({query})"
            items.append(
                ContentItem(
                    source_type="google_news",
                    source_name=source_label,
                    title=title,
                    url=final_url,
                    published_at=(pub_dt or datetime.now(timezone.utc)).strftime("%Y-%m-%d"),
                    text=truncate_text(extracted_text, MAX_ARTICLE_CHARS),
                    image_url=image_url,
                    extra={
                        "query": query,
                        "publisher": publisher,
                        "decoded": bool(decoded_url),
                    },
                )
            )
            collected_for_query += 1

        logger.info("Google News [%s]: collected %d items", query, collected_for_query)

    return items


def resolve_youtube_channel_id(handle: str) -> str | None:
    clean_handle = handle.strip()
    if clean_handle.startswith("UC") and len(clean_handle) == 24:
        return clean_handle
    if not clean_handle.startswith("@"):
        clean_handle = f"@{clean_handle}"

    url = f"https://www.youtube.com/{clean_handle}"
    session = requests.Session()
    session.headers.update(BROWSER_HEADERS)
    session.cookies.set(
        "SOCS",
        "CAISNQgDEitib3FfaWRlbnRpdHlmcm9udGVuZHVpc2VydmVyXzIwMjMwODI5LjA3X3AxGgJlbiADGgYIgJnPpwY",
        domain=".youtube.com",
    )

    resp = session.get(url, timeout=HTTP_TIMEOUT)
    resp.raise_for_status()
    page = resp.text

    patterns = [
        r'<link[^>]+rel="canonical"[^>]+href="https://www\.youtube\.com/channel/(UC[a-zA-Z0-9_-]{22})"',
        r'"externalId":"(UC[a-zA-Z0-9_-]{22})"',
        r'"channelId":"(UC[a-zA-Z0-9_-]{22})"',
        r'https://www\.youtube\.com/channel/(UC[a-zA-Z0-9_-]{22})',
    ]
    for pattern in patterns:
        match = re.search(pattern, page)
        if match:
            return match.group(1)
    return None


def fetch_youtube_transcript(video_id: str) -> str:
    preferred_langs = ["en", "en-US", "en-GB", "ru"]

    # youtube-transcript-api >= 1.0.0
    try:
        api = YouTubeTranscriptApi()
        if hasattr(api, "fetch"):
            try:
                fetched = api.fetch(video_id, languages=preferred_langs)
                snippets = fetched.to_raw_data() if hasattr(fetched, "to_raw_data") else fetched
            except Exception:
                transcript_list = api.list(video_id)
                transcript = next(iter(transcript_list), None)
                if transcript is None:
                    return ""
                fetched = transcript.fetch()
                snippets = fetched.to_raw_data() if hasattr(fetched, "to_raw_data") else fetched

            parts: list[str] = []
            for snippet in snippets:
                text = snippet.get("text", "") if isinstance(snippet, dict) else getattr(snippet, "text", "")
                if text:
                    parts.append(text.strip())
            return clean_whitespace(" ".join(parts))
    except TypeError:
        pass
    except Exception as exc:
        logger.debug("Transcript v1 fetch failed for %s: %s", video_id, exc)
        return ""

    # Legacy youtube-transcript-api < 1.0.0 fallback
    if hasattr(YouTubeTranscriptApi, "get_transcript"):
        try:
            snippets = YouTubeTranscriptApi.get_transcript(video_id, languages=preferred_langs)
            return clean_whitespace(" ".join(s.get("text", "").strip() for s in snippets if s.get("text")))
        except Exception:
            try:
                transcript_list = YouTubeTranscriptApi.list_transcripts(video_id)
                transcript = next(iter(transcript_list), None)
                if transcript is not None:
                    snippets = transcript.fetch()
                    return clean_whitespace(" ".join(s.get("text", "").strip() for s in snippets if s.get("text")))
            except Exception as exc:
                logger.debug("Transcript legacy fetch failed for %s: %s", video_id, exc)

    return ""


def collect_youtube(
    yt_sources: list[Any],
    cutoff_dt: datetime,
    stats: CollectionStats,
) -> list[ContentItem]:
    items: list[ContentItem] = []
    stats.youtube_total = len(yt_sources)

    for entry_cfg in yt_sources:
        if isinstance(entry_cfg, str):
            handle = entry_cfg
            channel_id = None
        else:
            handle = entry_cfg.get("handle", "")
            channel_id = entry_cfg.get("channel_id")

        if not handle and not channel_id:
            continue

        label = handle or str(channel_id)
        logger.info("Fetching YouTube channel: %s", label)

        try:
            if not channel_id:
                channel_id = resolve_youtube_channel_id(handle)
            if not channel_id:
                logger.warning("Could not resolve YouTube channel_id for %s", label)
                continue

            atom_url = f"https://www.youtube.com/feeds/videos.xml?channel_id={channel_id}"
            resp = requests.get(atom_url, headers=BROWSER_HEADERS, timeout=HTTP_TIMEOUT)
            resp.raise_for_status()
            parsed = feedparser.parse(resp.content)
        except Exception as exc:
            logger.warning("YouTube channel failed [%s]: %s", label, exc)
            continue

        stats.youtube_ok += 1
        collected_for_channel = 0

        for entry in parsed.entries:
            if collected_for_channel >= MAX_YT_VIDEOS_PER_CHANNEL:
                break

            pub_dt = parse_feed_entry_datetime(entry)
            if pub_dt is not None and pub_dt < cutoff_dt:
                continue

            video_id = entry.get("yt_videoid")
            link = normalize_url(entry.get("link"))
            if not video_id and link:
                vid_match = re.search(r"(?:v=|/shorts/|youtu\.be/)([a-zA-Z0-9_-]{11})", link)
                if vid_match:
                    video_id = vid_match.group(1)
            if not video_id:
                continue
            if not link:
                link = f"https://www.youtube.com/watch?v={video_id}"

            title = clean_whitespace(entry.get("title", "Без названия"))
            thumbnail_url = extract_rss_entry_image(entry, link) or f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg"
            description = strip_html(entry.get("summary") or "")

            views = 0
            media_stats = entry.get("media_statistics")
            if isinstance(media_stats, dict):
                try:
                    views = int(media_stats.get("views", 0) or 0)
                except (TypeError, ValueError):
                    views = 0
            elif isinstance(media_stats, list) and media_stats and isinstance(media_stats[0], dict):
                try:
                    views = int(media_stats[0].get("views", 0) or 0)
                except (TypeError, ValueError):
                    views = 0

            transcript = ""
            try:
                transcript = fetch_youtube_transcript(video_id)
            except Exception as exc:
                logger.warning("YouTube transcript failed [%s / %s]: %s", label, video_id, exc)

            logger.info(
                "YouTube [%s] video %s (%s): subtitles=%s",
                label,
                video_id,
                title,
                f"{len(transcript)} chars" if transcript else "нет",
            )

            if transcript:
                combined_text = f"Субтитры видео: {truncate_text(transcript, MAX_TRANSCRIPT_CHARS)}"
                if description:
                    combined_text += f"\nОписание: {truncate_text(description, 600)}"
            elif description:
                combined_text = f"Описание видео (субтитры недоступны): {truncate_text(description, 2000)}"
            else:
                combined_text = f"Видео на канале {label}: {title}"

            items.append(
                ContentItem(
                    source_type="youtube",
                    source_name=f"YouTube {label}",
                    title=title,
                    url=link,
                    published_at=(pub_dt or datetime.now(timezone.utc)).strftime("%Y-%m-%d"),
                    text=combined_text,
                    image_url=thumbnail_url if is_valid_image_url(thumbnail_url) else None,
                    extra={"video_id": video_id, "channel": label, "views": views},
                )
            )
            collected_for_channel += 1

        logger.info("YouTube [%s]: collected %d recent videos", label, collected_for_channel)

    return items


def collect_youtube_search(
    queries: list[str],
    cutoff_dt: datetime,
    api_key: str,
    stats: CollectionStats,
) -> list[ContentItem]:
    items: list[ContentItem] = []
    clean_queries = [q.strip() for q in queries if isinstance(q, str) and q.strip()]
    if not clean_queries:
        return items

    if not api_key:
        logger.warning("YOUTUBE_API_KEY is not set; skipping YouTube Data API search.")
        return items

    selected_queries = clean_queries[:MAX_YT_SEARCH_CALLS]
    if len(clean_queries) > MAX_YT_SEARCH_CALLS:
        logger.warning(
            "Limiting YouTube search queries from %d to %d (API quota cap).",
            len(clean_queries),
            MAX_YT_SEARCH_CALLS,
        )

    stats.youtube_search_total = len(selected_queries)
    published_after = cutoff_dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    seen_video_ids: set[str] = set()
    search_calls = 0

    for query in selected_queries:
        if search_calls >= MAX_YT_SEARCH_CALLS:
            break

        logger.info("Searching YouTube Data API: %r", query)
        search_calls += 1
        try:
            search_resp = requests.get(
                "https://www.googleapis.com/youtube/v3/search",
                headers={"X-Goog-Api-Key": api_key},
                params={
                    "part": "snippet",
                    "q": query,
                    "type": "video",
                    "publishedAfter": published_after,
                    "order": "viewCount",
                    "maxResults": MAX_YT_SEARCH_RESULTS,
                },
                timeout=HTTP_TIMEOUT,
            )
            search_resp.raise_for_status()
            search_data = search_resp.json()
        except Exception as exc:
            safe_exc = str(exc).replace(api_key, "***")
            logger.warning("YouTube search.list failed [%s]: %s", query, safe_exc)
            continue

        video_ids: list[str] = []
        for entry in search_data.get("items", []):
            vid = (entry.get("id") or {}).get("videoId")
            if vid and vid not in seen_video_ids:
                video_ids.append(vid)

        if not video_ids:
            stats.youtube_search_ok += 1
            logger.info("YouTube Search [%s]: 0 new videos found", query)
            continue

        try:
            videos_resp = requests.get(
                "https://www.googleapis.com/youtube/v3/videos",
                headers={"X-Goog-Api-Key": api_key},
                params={
                    "part": "snippet,statistics",
                    "id": ",".join(video_ids),
                },
                timeout=HTTP_TIMEOUT,
            )
            videos_resp.raise_for_status()
            videos_data = videos_resp.json()
        except Exception as exc:
            safe_exc = str(exc).replace(api_key, "***")
            logger.warning("YouTube videos.list failed [%s]: %s", query, safe_exc)
            continue

        stats.youtube_search_ok += 1
        collected_for_query = 0

        for video in videos_data.get("items", []):
            vid = video.get("id")
            if not vid or vid in seen_video_ids:
                continue
            seen_video_ids.add(vid)

            snippet = video.get("snippet") or {}
            statistics = video.get("statistics") or {}
            title = clean_whitespace(snippet.get("title", "Без названия"))
            channel = clean_whitespace(snippet.get("channelTitle", "Unknown channel"))
            description = clean_whitespace(snippet.get("description", ""))
            published_raw = snippet.get("publishedAt", "")
            pub_date = published_raw[:10] if len(published_raw) >= 10 else datetime.now(timezone.utc).strftime("%Y-%m-%d")

            try:
                views = int(statistics.get("viewCount", 0) or 0)
            except (TypeError, ValueError):
                views = 0

            thumbs = snippet.get("thumbnails") or {}
            thumb_url = (
                (thumbs.get("maxres") or {}).get("url")
                or (thumbs.get("high") or {}).get("url")
                or (thumbs.get("standard") or {}).get("url")
                or (thumbs.get("medium") or {}).get("url")
                or f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg"
            )
            video_url = f"https://www.youtube.com/watch?v={vid}"

            text_parts = [
                f"Канал: {channel}",
                f"Просмотры: {views:,}",
            ]
            if description:
                text_parts.append(f"Описание: {truncate_text(description, 1500)}")

            items.append(
                ContentItem(
                    source_type="youtube_search",
                    source_name=f"YouTube Search ({channel})",
                    title=title,
                    url=video_url,
                    published_at=pub_date,
                    text="\n".join(text_parts),
                    image_url=thumb_url if is_valid_image_url(thumb_url) else None,
                    extra={
                        "query": query,
                        "channel": channel,
                        "views": views,
                        "video_id": vid,
                    },
                )
            )
            collected_for_query += 1

        logger.info("YouTube Search [%s]: collected %d videos", query, collected_for_query)

    return items


def _localized_label(val: Any, fallback: str = "") -> str:
    if isinstance(val, dict):
        return str(val.get("en") or next(iter(val.values()), fallback))
    if isinstance(val, str) and val.strip():
        return val.strip()
    return fallback


def diff_social_sizes(old_data: dict[str, Any], new_data: dict[str, Any]) -> tuple[list[str], list[str]]:
    """Compare two CropDen snapshots and return (human-readable changes, affected platforms)."""
    old_groups = {
        g.get("id"): g for g in (old_data.get("groups") or []) if isinstance(g, dict) and g.get("id")
    }
    new_groups = {
        g.get("id"): g for g in (new_data.get("groups") or []) if isinstance(g, dict) and g.get("id")
    }

    changes: list[str] = []
    platforms: list[str] = []

    def _add_platform(plat: str) -> None:
        if plat and plat not in platforms:
            platforms.append(plat)

    for gid, ng in new_groups.items():
        platform = str(ng.get("platform") or gid)
        gname = _localized_label(ng.get("name"), gid)
        if gid not in old_groups:
            changes.append(f"{platform} ({gname}): добавлена новая группа форматов ({len(ng.get('sizes') or [])} размеров).")
            _add_platform(platform)
            continue

        og = old_groups[gid]
        if og.get("formats") != ng.get("formats"):
            changes.append(f"{platform} ({gname}): изменились поддерживаемые форматы ({og.get('formats')} -> {ng.get('formats')}).")
            _add_platform(platform)
        if og.get("facts") != ng.get("facts"):
            changes.append(f"{platform} ({gname}): обновились технические лимиты/ограничения платформы.")
            _add_platform(platform)

        old_sizes = {
            s.get("id"): s for s in (og.get("sizes") or []) if isinstance(s, dict) and s.get("id")
        }
        new_sizes = {
            s.get("id"): s for s in (ng.get("sizes") or []) if isinstance(s, dict) and s.get("id")
        }

        for sid, ns in new_sizes.items():
            sname = _localized_label(ns.get("name"), sid)
            if sid not in old_sizes:
                changes.append(
                    f"{platform} · {sname} ({sid}): добавлен размер {ns.get('width')}x{ns.get('height')} ({ns.get('ratio')})."
                )
                _add_platform(platform)
                continue

            os_item = old_sizes[sid]
            diffs: list[str] = []
            if (os_item.get("width"), os_item.get("height")) != (ns.get("width"), ns.get("height")):
                diffs.append(
                    f"размер {os_item.get('width')}x{os_item.get('height')} -> {ns.get('width')}x{ns.get('height')}"
                )
            if os_item.get("ratio") != ns.get("ratio"):
                diffs.append(f"пропорции {os_item.get('ratio')} -> {ns.get('ratio')}")
            if (os_item.get("minWidth"), os_item.get("minHeight")) != (ns.get("minWidth"), ns.get("minHeight")):
                diffs.append(
                    f"минимум {os_item.get('minWidth')}x{os_item.get('minHeight')} -> {ns.get('minWidth')}x{ns.get('minHeight')}"
                )
            if os_item.get("maxBytes") != ns.get("maxBytes"):
                diffs.append(f"лимит веса {os_item.get('maxBytes')} -> {ns.get('maxBytes')} байт")
            if os_item.get("recommended") != ns.get("recommended"):
                diffs.append(f"рекомендованный формат: {os_item.get('recommended')} -> {ns.get('recommended')}")
            if (os_item.get("zones") or []) != (ns.get("zones") or []):
                diffs.append("обновились безопасные зоны / UI-оверлеи")

            if diffs:
                changes.append(f"{platform} · {sname} ({sid}): " + "; ".join(diffs) + ".")
                _add_platform(platform)

        for sid, os_item in old_sizes.items():
            if sid not in new_sizes:
                sname = _localized_label(os_item.get("name"), sid)
                changes.append(f"{platform} · {sname} ({sid}): формат удалён из спецификации.")
                _add_platform(platform)

    for gid, og in old_groups.items():
        if gid not in new_groups:
            platform = str(og.get("platform") or gid)
            gname = _localized_label(og.get("name"), gid)
            changes.append(f"{platform} ({gname}): группа форматов удалена.")
            _add_platform(platform)

    return changes, platforms


def collect_social_sizes(
    stats: CollectionStats,
    save_snapshot: bool = True,
) -> list[ContentItem]:
    """Fetch CropDen social media image sizes JSON, diff against data/social_sizes.json, and save snapshot."""
    stats.social_sizes_total = 1
    logger.info("Fetching social media sizes from CropDen (%s)", CROPDEN_JSON_URL)

    try:
        resp = requests.get(CROPDEN_JSON_URL, headers=BROWSER_HEADERS, timeout=HTTP_TIMEOUT)
        resp.raise_for_status()
        current_data = resp.json()
    except Exception as exc:
        logger.warning("CropDen social sizes fetch failed: %s", exc)
        return []

    if not isinstance(current_data, dict) or "groups" not in current_data:
        logger.warning("CropDen response had unexpected JSON format.")
        return []

    stats.social_sizes_ok = 1
    previous_data: dict[str, Any] | None = None
    if SOCIAL_SIZES_PATH.exists():
        try:
            previous_data = json.loads(SOCIAL_SIZES_PATH.read_text(encoding="utf-8"))
        except Exception as exc:
            logger.warning("Failed to parse previous snapshot %s: %s", SOCIAL_SIZES_PATH, exc)

    items: list[ContentItem] = []
    if previous_data is None:
        logger.info("No previous social sizes snapshot found; initializing baseline (%d groups).", len(current_data.get("groups") or []))
    else:
        changes, platforms = diff_social_sizes(previous_data, current_data)
        if changes:
            platforms_label = ", ".join(platforms[:5]) + (" и др." if len(platforms) > 5 else "")
            title = f"Изменились размеры/безопасные зоны: {platforms_label}"
            body = (
                "Изменились размеры/безопасные зоны в спецификации соцсетей (CropDen, "
                f"версия {current_data.get('version', 'unknown')}):\n- "
                + "\n- ".join(changes)
            )
            items.append(
                ContentItem(
                    source_type="social_sizes",
                    source_name="CropDen Social Sizes",
                    title=title,
                    url=CROPDEN_PAGE_URL,
                    published_at=datetime.now(timezone.utc).strftime("%Y-%m-%d"),
                    text=truncate_text(body, MAX_ARTICLE_CHARS),
                    extra={"changes_count": len(changes), "platforms": platforms},
                )
            )
            logger.info("CropDen social sizes: detected %d changes across %s", len(changes), platforms_label)
        else:
            logger.info("CropDen social sizes: no changes since last snapshot.")

    if save_snapshot:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        SOCIAL_SIZES_PATH.write_text(
            json.dumps(current_data, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        logger.info("Saved CropDen social sizes snapshot to %s", SOCIAL_SIZES_PATH)

    return items


def collect_product_hunt(
    cutoff_dt: datetime,
    token: str,
    stats: CollectionStats,
) -> list[ContentItem]:
    """Fetch top weekly Product Hunt launches in design/AI/productivity related to graphics, video, or 3D."""
    if not token:
        logger.info("PRODUCTHUNT_TOKEN is not set; skipping Product Hunt.")
        return []

    stats.product_hunt_total = len(PRODUCT_HUNT_TOPICS)
    posted_after = cutoff_dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
        "Accept": "application/json",
        "User-Agent": BROWSER_HEADERS["User-Agent"],
    }
    graphql_query = """
    query TopWeeklyPosts($postedAfter: DateTime!, $topic: String!) {
      posts(first: 20, order: VOTES, postedAfter: $postedAfter, topic: $topic) {
        edges {
          node {
            id
            name
            tagline
            description
            url
            website
            votesCount
            createdAt
            thumbnail {
              url
            }
            topics(first: 6) {
              edges {
                node {
                  name
                  slug
                }
              }
            }
          }
        }
      }
    }
    """

    collected: list[tuple[int, ContentItem]] = []
    seen_ids: set[str] = set()

    for topic in PRODUCT_HUNT_TOPICS:
        logger.info("Fetching Product Hunt API v2 topic: %s", topic)
        try:
            resp = requests.post(
                PRODUCT_HUNT_GRAPHQL_URL,
                headers=headers,
                json={
                    "query": graphql_query,
                    "variables": {"postedAfter": posted_after, "topic": topic},
                },
                timeout=HTTP_TIMEOUT,
            )
            resp.raise_for_status()
            payload = resp.json()
        except Exception as exc:
            logger.warning("Product Hunt request failed [%s]: %s", topic, exc)
            continue

        if payload.get("errors"):
            logger.warning("Product Hunt GraphQL errors [%s]: %s", topic, payload["errors"])
            continue

        stats.product_hunt_ok += 1
        edges = ((payload.get("data") or {}).get("posts") or {}).get("edges") or []
        kept_for_topic = 0

        for edge in edges:
            node = (edge or {}).get("node") or {}
            pid = str(node.get("id") or "").strip()
            if not pid or pid in seen_ids:
                continue

            name = clean_whitespace(node.get("name", ""))
            tagline = clean_whitespace(node.get("tagline", ""))
            description = clean_whitespace(node.get("description", ""))
            topic_names = [
                clean_whitespace(((te or {}).get("node") or {}).get("name", ""))
                for te in ((node.get("topics") or {}).get("edges") or [])
            ]
            topic_names = [t for t in topic_names if t]

            combined_check = f"{name} {tagline} {description} {' '.join(topic_names)}"
            if not PRODUCT_HUNT_VISUAL_RE.search(combined_check):
                continue

            post_url = normalize_url(node.get("url")) or normalize_url(node.get("website"))
            if not name or not post_url:
                continue

            seen_ids.add(pid)
            votes = int(node.get("votesCount") or 0)
            created_raw = str(node.get("createdAt") or "")
            pub_date = created_raw[:10] if len(created_raw) >= 10 else datetime.now(timezone.utc).strftime("%Y-%m-%d")
            thumb_url = normalize_url((node.get("thumbnail") or {}).get("url"))

            body_parts = [f"{name} — {tagline}" if tagline else name]
            body_parts.append(f"Апвоуты на Product Hunt: {votes}")
            if topic_names:
                body_parts.append(f"Темы: {', '.join(topic_names)}")
            if description:
                body_parts.append(f"Описание: {truncate_text(description, 1500)}")
            website_url = normalize_url(node.get("website"))
            if website_url and website_url != post_url:
                body_parts.append(f"Сайт: {website_url}")

            item = ContentItem(
                source_type="product_hunt",
                source_name="Product Hunt",
                title=f"{name}: {tagline}" if tagline else name,
                url=post_url,
                published_at=pub_date,
                text="\n".join(body_parts),
                image_url=thumb_url if is_valid_image_url(thumb_url) else None,
                extra={"topic": topic, "votes": votes, "topics": topic_names},
            )
            collected.append((votes, item))
            kept_for_topic += 1

        logger.info("Product Hunt [%s]: kept %d graphics/video/3D launches", topic, kept_for_topic)

    collected.sort(key=lambda pair: pair[0], reverse=True)
    return [item for _, item in collected[:15]]


def collect_github(
    topics: list[str],
    now_utc: datetime,
    token: str,
    stats: CollectionStats,
) -> list[ContentItem]:
    """Find new popular GitHub projects for designers: plugins, fonts, icons, add-ons."""
    clean_topics = [str(x).strip().lower() for x in topics if str(x).strip()]
    stats.github_total = len(clean_topics)
    created_after = (now_utc - timedelta(days=GITHUB_DAYS_BACK)).strftime("%Y-%m-%d")
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "design-trends-radar"}
    if token:
        headers["Authorization"] = f"Bearer {token}"

    found: dict[str, tuple[int, ContentItem]] = {}
    for topic in clean_topics:
        logger.info("Searching GitHub topic: %s", topic)
        try:
            resp = requests.get(
                GITHUB_SEARCH_URL,
                headers=headers,
                params={
                    "q": f"topic:{topic} created:>{created_after} stars:>={GITHUB_MIN_STARS} archived:false",
                    "sort": "stars",
                    "order": "desc",
                    "per_page": MAX_GITHUB_REPOS_PER_TOPIC,
                },
                timeout=HTTP_TIMEOUT,
            )
            if resp.status_code in (403, 429):
                logger.warning("GitHub search limit reached; skipping the remaining topics.")
                break
            resp.raise_for_status()
            repos = resp.json().get("items") or []
        except Exception as exc:
            logger.warning("GitHub search failed [%s]: %s", topic, type(exc).__name__)
            continue

        stats.github_ok += 1
        for repo in repos:
            url = normalize_url(repo.get("html_url"))
            name = clean_whitespace(repo.get("name") or "")
            description = clean_whitespace(repo.get("description") or "")
            if not url or not name or not description or url in found:
                continue
            stars = int(repo.get("stargazers_count") or 0)
            license_id = str((repo.get("license") or {}).get("spdx_id") or "")
            body = [
                f"{name}: {truncate_text(description, 600)}",
                f"Звёзды на GitHub: {stars}",
                f"Темы: {', '.join(repo.get('topics') or [])}",
                f"Лицензия: {license_id if license_id not in ('', 'NOASSERTION') else 'не указана'}",
            ]
            homepage = normalize_url(repo.get("homepage"))
            if homepage:
                body.append(f"Сайт: {homepage}")
            item = ContentItem(
                source_type="github",
                source_name="GitHub",
                title=f"{name}: {truncate_text(description, 120)}",
                url=url,
                published_at=str(repo.get("created_at") or "")[:10],
                text="\n".join(body),
                extra={"topic": topic, "stars": stars},
            )
            found[url] = (stars, item)

    ranked = sorted(found.values(), key=lambda pair: pair[0], reverse=True)
    return [item for _, item in ranked[:MAX_GITHUB_REPOS]]


def extract_reddit_image(post: dict[str, Any]) -> str | None:
    direct_url = post.get("url_overridden_by_dest") or post.get("url")
    if direct_url and re.search(r"\.(jpe?g|png|webp)(\?|$)", direct_url, re.I):
        candidate = normalize_url(direct_url)
        if is_valid_image_url(candidate):
            return candidate

    preview = post.get("preview") or {}
    images = preview.get("images") or []
    if images:
        source_url = (images[0].get("source") or {}).get("url")
        candidate = normalize_url(source_url)
        if is_valid_image_url(candidate):
            return candidate

    media_meta = post.get("media_metadata") or {}
    for meta in media_meta.values():
        if isinstance(meta, dict):
            s = meta.get("s") or {}
            candidate = normalize_url(s.get("u"))
            if is_valid_image_url(candidate):
                return candidate

    return None


def fetch_reddit_top_comments(subreddit: str, post_id: str, limit: int = MAX_REDDIT_COMMENTS) -> list[str]:
    comments_url = f"https://www.reddit.com/r/{subreddit}/comments/{post_id}.json"
    params = {"sort": "top", "limit": limit + 5, "depth": 1}
    resp = requests.get(comments_url, headers=REDDIT_HEADERS, params=params, timeout=HTTP_TIMEOUT)
    resp.raise_for_status()
    payload = resp.json()

    if not isinstance(payload, list) or len(payload) < 2:
        return []

    children = payload[1].get("data", {}).get("children", [])
    comments: list[str] = []
    for child in children:
        if child.get("kind") != "t1":
            continue
        data = child.get("data", {})
        author = (data.get("author") or "").lower()
        body = clean_whitespace(data.get("body") or "")
        if not body or author in ("automoderator", "[deleted]") or body in ("[deleted]", "[removed]"):
            continue
        score = data.get("score", 0)
        comments.append(f"[+{score}] {truncate_text(body, 450)}")
        if len(comments) >= limit:
            break
    return comments


def collect_reddit(
    subreddits: list[str],
    cutoff_dt: datetime,
    stats: CollectionStats,
) -> list[ContentItem]:
    items: list[ContentItem] = []
    stats.reddit_total = len(subreddits)
    cutoff_ts = cutoff_dt.timestamp()

    for sub in subreddits:
        subreddit = sub.strip().removeprefix("r/")
        if not subreddit:
            continue

        logger.info("Fetching Reddit: r/%s", subreddit)
        url = f"https://www.reddit.com/r/{subreddit}/top.json"
        payload = None
        try:
            resp = requests.get(
                url,
                headers=REDDIT_HEADERS,
                params={"t": "week", "limit": 12},
                timeout=HTTP_TIMEOUT,
            )
            resp.raise_for_status()
            payload = resp.json()
        except Exception as exc:
            logger.warning("Reddit JSON fetch failed [r/%s]: %s — trying RSS fallback", subreddit, exc)

        if payload is None:
            # Polite RSS fallback when unauthenticated .json is restricted
            try:
                time.sleep(1.5)
                rss_url = f"https://www.reddit.com/r/{subreddit}/top.rss"
                rss_resp = requests.get(
                    rss_url,
                    headers=REDDIT_HEADERS,
                    params={"t": "week"},
                    timeout=HTTP_TIMEOUT,
                )
                rss_resp.raise_for_status()
                parsed_rss = feedparser.parse(rss_resp.content)
                if parsed_rss.entries:
                    stats.reddit_ok += 1
                    collected_for_sub = 0
                    for entry in parsed_rss.entries:
                        if collected_for_sub >= MAX_REDDIT_POSTS_PER_SUB:
                            break
                        pub_dt = parse_feed_entry_datetime(entry)
                        if pub_dt is not None and pub_dt < cutoff_dt:
                            continue
                        link = normalize_url(entry.get("link"))
                        if not link:
                            continue
                        title = clean_whitespace(entry.get("title", "Без заголовка"))
                        raw_body = ""
                        if entry.get("content"):
                            raw_body = " ".join(c.get("value", "") for c in entry.get("content", []) if isinstance(c, dict))
                        if not raw_body:
                            raw_body = entry.get("summary") or ""
                        body_text = strip_html(raw_body)
                        image_url = extract_rss_entry_image(entry, link)
                        items.append(
                            ContentItem(
                                source_type="reddit",
                                source_name=f"r/{subreddit}",
                                title=title,
                                url=link,
                                published_at=(pub_dt or datetime.now(timezone.utc)).strftime("%Y-%m-%d"),
                                text=truncate_text(body_text or title, MAX_REDDIT_TEXT_CHARS),
                                image_url=image_url,
                            )
                        )
                        collected_for_sub += 1
                    logger.info("Reddit RSS fallback [r/%s]: collected %d posts", subreddit, collected_for_sub)
            except Exception as rss_exc:
                logger.warning("Reddit RSS fallback also failed [r/%s]: %s", subreddit, rss_exc)
            continue

        stats.reddit_ok += 1
        children = payload.get("data", {}).get("children", [])
        collected_for_sub = 0

        for child in children:
            if collected_for_sub >= MAX_REDDIT_POSTS_PER_SUB:
                break

            post = child.get("data", {})
            if post.get("stickied"):
                continue

            created_utc = post.get("created_utc", 0)
            if created_utc and created_utc < cutoff_ts:
                continue

            post_id = post.get("id")
            permalink = post.get("permalink")
            if not post_id or not permalink:
                continue

            post_url = f"https://www.reddit.com{permalink}"
            title = clean_whitespace(post.get("title", "Без заголовка"))
            selftext = clean_whitespace(post.get("selftext", ""))
            score = post.get("score", 0)
            num_comments = post.get("num_comments", 0)
            image_url = extract_reddit_image(post)

            top_comments: list[str] = []
            try:
                time.sleep(0.5)  # Polite pacing for Reddit JSON endpoints
                top_comments = fetch_reddit_top_comments(subreddit, post_id, MAX_REDDIT_COMMENTS)
            except Exception as exc:
                logger.warning("Reddit comments failed [r/%s / %s]: %s", subreddit, post_id, exc)

            parts = [f"Рейтинг поста: {score} апвоутов, {num_comments} комментариев."]
            if selftext:
                parts.append(f"Текст поста: {truncate_text(selftext, 1200)}")
            if top_comments:
                parts.append("Топ-5 комментариев сообщества:\n- " + "\n- ".join(top_comments))

            pub_date = (
                datetime.fromtimestamp(created_utc, tz=timezone.utc).strftime("%Y-%m-%d")
                if created_utc
                else datetime.now(timezone.utc).strftime("%Y-%m-%d")
            )

            items.append(
                ContentItem(
                    source_type="reddit",
                    source_name=f"r/{subreddit}",
                    title=title,
                    url=post_url,
                    published_at=pub_date,
                    text=truncate_text("\n".join(parts), MAX_REDDIT_TEXT_CHARS),
                    image_url=image_url,
                    extra={"score": score, "num_comments": num_comments},
                )
            )
            collected_for_sub += 1

        logger.info("Reddit [r/%s]: collected %d top posts", subreddit, collected_for_sub)
        time.sleep(0.5)

    return items


# ---------------------------------------------------------------------------
# Gemini Two-Pass Deep Research (google-genai)
# ---------------------------------------------------------------------------

def build_corpus_prompt(items: list[ContentItem]) -> tuple[str, set[str], set[str]]:
    blocks: list[str] = []
    valid_urls: set[str] = set()
    valid_image_urls: set[str] = set()
    total_chars = 0

    for idx, item in enumerate(items, start=1):
        valid_urls.add(item.url)
        if item.image_url:
            valid_image_urls.add(item.image_url)

        block = (
            f"=== ITEM #{idx} ===\n"
            f"Type: {item.source_type}\n"
            f"Source: {item.source_name}\n"
            f"Date: {item.published_at}\n"
            f"Already covered: {'YES' if item.extra.get('covered') else 'no'}\n"
            f"Title: {item.title}\n"
            f"URL: {item.url}\n"
            f"Image URL: {item.image_url or 'NONE'}\n"
            f"Content:\n{item.text}\n"
        )
        if total_chars + len(block) > MAX_CORPUS_CHARS:
            logger.warning("Corpus reached %d char budget; truncating remaining items.", MAX_CORPUS_CHARS)
            break
        blocks.append(block)
        total_chars += len(block)

    return "\n".join(blocks), valid_urls, valid_image_urls


def parse_json_response(raw_text: str) -> dict[str, Any]:
    text = (raw_text or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    return json.loads(text)


def is_daily_quota_error(err_str: str) -> bool:
    """Return True if a Gemini 429 / RESOURCE_EXHAUSTED error indicates daily quota exhaustion."""
    upper = err_str.upper()
    if "429" not in err_str and "RESOURCE_EXHAUSTED" not in upper:
        return False

    lower = err_str.lower()
    if any(marker in lower for marker in ("perday", "per day", "daily", "в сутки", "за сутки")):
        return True
    if re.search(r"\brpd\b", lower):
        return True
    if "quota" in lower and ("day" in lower or "сутки" in lower):
        return True

    # Also detect daily reset delays (>= 1 hour) in RetryInfo / message
    if "quota" in lower or "resource_exhausted" in lower:
        if re.search(r"retry\s+in\s+\d+h", lower):
            return True
        delay_match = re.search(r"retrydelay['\"]?\s*[:=]\s*['\"]?(\d+)s", lower)
        if delay_match and int(delay_match.group(1)) >= 3600:
            return True

    return False


def generate_with_retry(
    client: genai.Client,
    model: str,
    contents: Any,
    config: types.GenerateContentConfig,
    max_attempts: int = 5,
) -> Any:
    """Call Gemini generate_content with backoff on 503/500/504 and per-minute 429; abort immediately on daily quota 429."""
    delays = [5, 15, 30, 60]
    last_exc: Exception | None = None
    for attempt in range(1, max_attempts + 1):
        try:
            return client.models.generate_content(
                model=model,
                contents=contents,
                config=config,
            )
        except Exception as exc:
            last_exc = exc
            err_str = str(exc)
            if is_daily_quota_error(err_str):
                logger.error("Gemini daily limit is used up; try again after it resets.")
                logger.debug("Gemini daily quota error details: %s", err_str[:400])
                sys.exit(1)

            is_transient = any(
                marker in err_str
                for marker in ("503", "UNAVAILABLE", "500", "504", "DEADLINE_EXCEEDED", "429", "RESOURCE_EXHAUSTED")
            )
            if not is_transient or attempt >= max_attempts:
                raise
            wait_sec = delays[min(attempt - 1, len(delays) - 1)]
            logger.warning(
                "Gemini transient error on attempt %d/%d (%s). Retrying in %ds...",
                attempt,
                max_attempts,
                err_str[:180],
                wait_sec,
            )
            time.sleep(wait_sec)
    raise last_exc  # pragma: no cover


def generate_json_with_retry(
    client: genai.Client,
    model: str,
    contents: Any,
    config: types.GenerateContentConfig,
    json_retries: int = 2,
) -> dict[str, Any]:
    """Call Gemini and parse JSON, retrying the request up to `json_retries` times on JSONDecodeError."""
    total_attempts = 1 + json_retries
    for attempt in range(1, total_attempts + 1):
        response = generate_with_retry(
            client=client,
            model=model,
            contents=contents,
            config=config,
        )
        try:
            return parse_json_response(response.text)
        except json.JSONDecodeError as exc:
            if attempt >= total_attempts:
                raise
            logger.warning(
                "Gemini returned invalid JSON on attempt %d/%d (%s). Retrying request...",
                attempt,
                total_attempts,
                exc,
            )
            time.sleep(3)
    raise RuntimeError("Unreachable")  # pragma: no cover


def analyze_youtube_thumbnails(
    client: genai.Client,
    model: str,
    items: list[ContentItem],
    week_label: str,
    max_thumbnails: int = MAX_THUMBNAILS_TO_ANALYZE,
) -> dict[str, Any]:
    """Download top 15-20 most-viewed YouTube thumbnails and analyze them with Gemini Vision."""
    # Deduplicate YouTube items by video_id / URL, keeping the highest-view / highest-res entry
    by_video: dict[str, ContentItem] = {}
    for item in items:
        if item.source_type not in ("youtube", "youtube_search") or not item.image_url:
            continue
        vid_key = str(item.extra.get("video_id") or item.url)
        existing = by_video.get(vid_key)
        if existing is None:
            by_video[vid_key] = item
        else:
            existing_views = int(existing.extra.get("views") or 0)
            new_views = int(item.extra.get("views") or 0)
            if new_views > existing_views or (
                new_views == existing_views and "maxres" in (item.image_url or "")
            ):
                by_video[vid_key] = item

    candidates = sorted(
        by_video.values(),
        key=lambda it: int(it.extra.get("views") or 0),
        reverse=True,
    )
    if not candidates:
        logger.info("No YouTube thumbnails available for multimodal analysis.")
        return {}

    downloaded: list[tuple[ContentItem, bytes, str]] = []
    for item in candidates:
        if len(downloaded) >= max_thumbnails:
            break
        thumb_url = item.image_url
        if not thumb_url:
            continue
        try:
            resp = requests.get(thumb_url, headers=BROWSER_HEADERS, timeout=ARTICLE_TIMEOUT)
            resp.raise_for_status()
            img_bytes = resp.content
            if not img_bytes or len(img_bytes) < 1000 or len(img_bytes) > 10_000_000:
                continue
            content_type = (resp.headers.get("Content-Type") or "image/jpeg").split(";")[0].strip().lower()
            if content_type not in ("image/jpeg", "image/png", "image/webp"):
                content_type = "image/jpeg"
            downloaded.append((item, img_bytes, content_type))
        except Exception as exc:
            logger.debug("Thumbnail download failed (%s): %s", thumb_url, exc)

    if not downloaded:
        logger.warning("Failed to download any YouTube thumbnails for multimodal analysis.")
        return {}

    logger.info(
        "Running Gemini thumbnail visual analysis on %d thumbnails with model %s...",
        len(downloaded),
        model,
    )

    total_n = len(downloaded)
    intro_prompt = f"""Ты — опытный дизайнер YouTube-превью и арт-директор.
Ниже {total_n} превью самых просматриваемых видео за неделю {week_label}.

Проанализируй визуальные приёмы на этих превью с точки зрения практикующего начинающего графического дизайнера, который делает превью для YouTube и обложки для соцсетей.

ШАГ 1 — СНАЧАЛА ОБЩИЕ ЗАКОНОМЕРНОСТИ ПО ВСЕМ {total_n} ПРЕВЬЮ (с точным счётом «X из {total_n}»):
Заполни объект `overall_patterns` и `patterns_summary`, внимательно посчитав показатели по ВСЕМ {total_n} отправленным изображениям:
- `faces_count` — у скольких из {total_n} превью есть лицо/персонаж (точное число из {total_n}) и какие эмоции преобладают.
- `text_stats` — среднее число слов в тексте на превью, у скольких из {total_n} текста нет вообще, как чаще оформляют текст (обводка, тень, плашка).
- `common_colors_and_fonts` — самые частые цвета/контрастные сочетания и шрифты/начертания (с указанием количества из {total_n}).
- `typical_composition` — типичная композиция и решение фона среди всех {total_n} превью (с указанием количества из {total_n}).
- `patterns_summary` — цельная сводка общих закономерностей по всем {total_n} превью с цифрами «X из {total_n}».
- `key_takeaways` — 3–5 конкретных приёмов, которые дизайнер может повторить уже на этой неделе.

ШАГ 2 — И ТОЛЬКО ПОТОМ 2–3 ПОКАЗАТЕЛЬНЫХ ПРИМЕРА (`thumbnails`):
Выбери ровно 2–3 самых показательных и разнообразных превью (включая топ по просмотрам), которые лучше всего иллюстрируют найденные закономерности, и для каждого разбери:
1. `composition` — композиция, сетка, расположение фокуса и баланс в кадре.
2. `face_and_emotion` — есть ли лицо/персонаж, какая эмоция, взгляд, масштаб, или чем заменили лицо.
3. `text_style` — текст на превью: сколько слов (или без текста), какой шрифт/начертание, обводка/тень/плашка, читаемость в малом масштабе.
4. `colors` — цветовая схема, контраст, акценты.
5. `background` — как решён фон (размытие, градиент, сцена, 3D, вырезка).
6. `standout_factor` — что именно заставляет глаз зацепиться за это превью в ленте YouTube.

КРИТИЧЕСКИ ВАЖНО:
- Пиши на русском языке, простым практическим языком без воды.
- Считай честно по фактическим изображениям — не придумывай цифры.
- Поля `thumbnail_url` и `video_url` копируй СТРОГО символ в символ из подписей к изображениям ниже, ничего не придумывай.
"""

    contents: list[Any] = [localize_prompt(intro_prompt)]
    valid_thumb_urls: set[str] = set()
    valid_video_urls: set[str] = set()

    for idx, (item, img_bytes, mime_type) in enumerate(downloaded, start=1):
        channel = str(item.extra.get("channel") or item.source_name)
        views = int(item.extra.get("views") or 0)
        thumb_url = item.image_url or ""
        valid_thumb_urls.add(thumb_url)
        valid_video_urls.add(item.url)

        contents.append(
            f"=== THUMBNAIL #{idx} ===\n"
            f"Title: {item.title}\n"
            f"Channel: {channel}\n"
            f"Views: {views}\n"
            f"Video URL: {item.url}\n"
            f"Thumbnail URL: {thumb_url}\n"
        )
        contents.append(types.Part.from_bytes(data=img_bytes, mime_type=mime_type))

    thumbnail_schema = types.Schema(
        type=types.Type.OBJECT,
        required=["analyzed_count", "overall_patterns", "patterns_summary", "key_takeaways", "thumbnails"],
        properties={
            "analyzed_count": types.Schema(type=types.Type.INTEGER),
            "overall_patterns": types.Schema(
                type=types.Type.OBJECT,
                required=["faces_count", "text_stats", "common_colors_and_fonts", "typical_composition"],
                properties={
                    "faces_count": types.Schema(type=types.Type.STRING),
                    "text_stats": types.Schema(type=types.Type.STRING),
                    "common_colors_and_fonts": types.Schema(type=types.Type.STRING),
                    "typical_composition": types.Schema(type=types.Type.STRING),
                },
            ),
            "patterns_summary": types.Schema(type=types.Type.STRING),
            "key_takeaways": types.Schema(type=types.Type.ARRAY, items=types.Schema(type=types.Type.STRING)),
            "thumbnails": types.Schema(
                type=types.Type.ARRAY,
                items=types.Schema(
                    type=types.Type.OBJECT,
                    required=[
                        "video_title",
                        "channel",
                        "views",
                        "video_url",
                        "thumbnail_url",
                        "composition",
                        "face_and_emotion",
                        "text_style",
                        "colors",
                        "background",
                        "standout_factor",
                    ],
                    properties={
                        "video_title": types.Schema(type=types.Type.STRING),
                        "channel": types.Schema(type=types.Type.STRING),
                        "views": types.Schema(type=types.Type.INTEGER),
                        "video_url": types.Schema(type=types.Type.STRING),
                        "thumbnail_url": types.Schema(type=types.Type.STRING),
                        "composition": types.Schema(type=types.Type.STRING),
                        "face_and_emotion": types.Schema(type=types.Type.STRING),
                        "text_style": types.Schema(type=types.Type.STRING),
                        "colors": types.Schema(type=types.Type.STRING),
                        "background": types.Schema(type=types.Type.STRING),
                        "standout_factor": types.Schema(type=types.Type.STRING),
                    },
                ),
            ),
        },
    )

    try:
        result = generate_json_with_retry(
            client=client,
            model=model,
            contents=contents,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                response_schema=thumbnail_schema,
                temperature=0.3,
                max_output_tokens=16000,
            ),
            json_retries=2,
        )
    except Exception as exc:
        logger.warning("Gemini thumbnail visual analysis failed: %s", exc)
        return {}

    verified_thumbs: list[dict[str, Any]] = []
    seen_thumbs: set[str] = set()
    for entry in result.get("thumbnails", []) or []:
        t_url = (entry.get("thumbnail_url") or "").strip()
        v_url = (entry.get("video_url") or "").strip()
        if t_url in valid_thumb_urls and t_url not in seen_thumbs:
            seen_thumbs.add(t_url)
            if v_url not in valid_video_urls:
                v_url = next((it.url for it, _, _ in downloaded if it.image_url == t_url), "")
            entry["thumbnail_url"] = t_url
            entry["video_url"] = v_url
            verified_thumbs.append(entry)

    result["analyzed_count"] = len(downloaded)
    result["thumbnails"] = verified_thumbs[:3]
    logger.info(
        "Thumbnail analysis complete: analyzed %d images, %d detailed examples verified.",
        len(downloaded),
        len(result["thumbnails"]),
    )
    return result


# ---------------------------------------------------------------------------
# Memory of past issues
# ---------------------------------------------------------------------------

def _link_key(url: str) -> str:
    """Make links comparable: one key for all forms of the same address."""
    vid = _extract_youtube_video_id(url)
    if vid:
        return f"yt:{vid}"
    parsed = urlparse(url.strip())
    host = parsed.netloc.lower().removeprefix("www.")
    query = "&".join(p for p in parsed.query.split("&") if p and not p.lower().startswith("utm_"))
    return f"{host}{parsed.path.rstrip('/')}" + (f"?{query}" if query else "")


def load_past_issues(limit: int = RECENT_ISSUES_LIMIT) -> tuple[str, set[str]]:
    """Read our own issues from archive/. Returns (text of the latest ones, links from all of them).

    A copy of the project comes with the author's issues. They are skipped: the new owner never got them
    (the second line of data/owner.txt holds the day the copy started).
    """
    owner_lines = OWNER_PATH.read_text(encoding="utf-8").split() if OWNER_PATH.exists() else []
    started = owner_lines[1] if len(owner_lines) > 1 else ""

    issues: list[tuple[str, str, str]] = []
    for path in ARCHIVE_DIR.glob("*.md"):
        if path.name == ARCHIVE_INDEX_PATH.name:
            continue
        text = path.read_text(encoding="utf-8")
        match = re.search(r"(\d{4}-\d{2}-\d{2}) \(UTC\)", text)
        published = match.group(1) if match else ""
        if started and published < started:
            continue
        issues.append((published, path.stem, text))
    issues.sort()

    links = {
        _link_key(url)
        for _, _, text in issues
        for url in re.findall(r"(?<!!)\[[^\]]*\]\((https?://[^)\s]+)\)", text)
    }
    links_heading = "|".join(re.escape(name) for name in TEXTS["links"].values())
    blocks: list[str] = []
    for published, _, text in issues[-limit:]:
        text = re.split(rf"\n### (?:{links_heading})\s*\n", text)[0]
        text = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", text)
        text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)
        text = re.sub(r"(?m)^- \*\*[^*\n]+:\*\* .*$", "", text, count=4)
        text = re.sub(r"\n{3,}", "\n\n", text).strip()
        blocks.append(f"=== ПРОШЛЫЙ ВЫПУСК ОТ {published} ===\n{truncate_text(text, MAX_RECENT_ISSUE_CHARS)}")
    return "\n\n".join(blocks), links


def drop_published_links(items: list[ContentItem], published_links: set[str]) -> list[ContentItem]:
    """Remove materials that a past issue already linked to (social media sizes always share one link)."""
    fresh = [
        item for item in items
        if item.source_type == "social_sizes" or _link_key(item.url) not in published_links
    ]
    logger.info("Memory: %d of %d materials were already linked in past issues.", len(items) - len(fresh), len(items))
    return fresh


DOSSIER_SECTIONS = (
    "main_news",
    "graphic_design",
    "social_and_ads",
    "youtube_and_thumbnails",
    "adobe_figma_canva",
    "ai_tools",
    "motion_and_video",
    "blender_and_3d",
    "free_finds",
    "top_links",
)


def keep_only_fresh_topics(dossier: dict[str, Any], covered_urls: set[str]) -> None:
    """Safety net after Pass 1: topics from past issues may stay only in `past_updates`."""
    covered = {_link_key(url) for url in covered_urls}
    if not covered:
        dossier["past_updates"] = []
        return

    def is_repeat(entry: dict[str, Any]) -> bool:
        urls = entry.get("urls") or [entry.get("url")]
        keys = [_link_key(u) for u in urls if isinstance(u, str) and u.strip()]
        return bool(keys) and all(key in covered for key in keys)

    for section in DOSSIER_SECTIONS:
        entries = dossier.get(section) or []
        fresh = [entry for entry in entries if not is_repeat(entry)]
        if len(fresh) < len(entries):
            logger.info("Memory: removed %d repeated topic(s) from %s.", len(entries) - len(fresh), section)
        dossier[section] = fresh

    if is_repeat(dossier.get("interview_case") or {}):
        dossier["interview_case"] = {}
    dossier["verified_images"] = [
        image for image in dossier.get("verified_images") or []
        if _link_key(image.get("source_url") or "") not in covered
    ]
    dossier["past_updates"] = [
        entry for entry in dossier.get("past_updates") or []
        if is_repeat(entry) and str(entry.get("whats_new") or "").strip()
    ][:3]


def _item_bucket(item: ContentItem) -> str:
    if item.source_type == "google_news":
        query = item.extra.get("query")
        return f"Google News [{query}]" if query else item.source_name
    if item.source_type == "youtube_search":
        query = item.extra.get("query")
        return f"YouTube Search [{query}]" if query else item.source_name
    return item.source_name


def filter_relevant_items(
    client: genai.Client,
    model: str,
    items: list[ContentItem],
    min_score: int = RELEVANCE_MIN_SCORE,
    max_per_source: int = MAX_ITEMS_PER_SOURCE_AFTER_FILTER,
    past_issues: str = "",
) -> tuple[list[ContentItem], dict[str, Any]]:
    """Drop sponsored items, score the rest 1-10 via Gemini, mark topics from past issues and cap per source."""
    sponsored_dropped: list[ContentItem] = []
    candidates: list[ContentItem] = []

    for item in items:
        if is_sponsored_content(item.title, item.url):
            sponsored_dropped.append(item)
            logger.info("Filter dropped sponsored [%s]: %s (%s)", _item_bucket(item), item.title, item.url)
        else:
            candidates.append(item)

    if not candidates:
        return [], {
            "total": len(items),
            "sponsored_dropped": len(sponsored_dropped),
            "low_score_dropped": 0,
            "capped_dropped": 0,
            "covered": 0,
            "kept": 0,
            "dropped_by_source": Counter(_item_bucket(i) for i in sponsored_dropped),
            "capped_by_source": Counter(),
            "kept_by_source": Counter(),
        }

    num_batches = (len(candidates) + FILTER_BATCH_SIZE - 1) // FILTER_BATCH_SIZE
    logger.info(
        "Running Gemini relevance filter on %d items in %d request(s) (dropped %d sponsored immediately) with model %s...",
        len(candidates),
        num_batches,
        len(sponsored_dropped),
        model,
    )

    scores_schema = types.Schema(
        type=types.Type.OBJECT,
        required=["ratings"],
        properties={
            "ratings": types.Schema(
                type=types.Type.ARRAY,
                items=types.Schema(
                    type=types.Type.OBJECT,
                    required=["id", "score", "covered"],
                    properties={
                        "id": types.Schema(type=types.Type.INTEGER),
                        "score": types.Schema(type=types.Type.INTEGER),
                        "covered": types.Schema(type=types.Type.BOOLEAN),
                    },
                ),
            ),
        },
    )

    memory_block = f"""
ЧТО УЖЕ БЫЛО В ПРОШЛЫХ ВЫПУСКАХ:
{past_issues}

КОНЕЦ ПРОШЛЫХ ВЫПУСКОВ.
""" if past_issues else "\nПрошлых выпусков ещё нет, поэтому `covered` везде false.\n"

    scores_by_idx: dict[int, int] = {}
    covered_idx: set[int] = set()
    for start in range(0, len(candidates), FILTER_BATCH_SIZE):
        batch = candidates[start : start + FILTER_BATCH_SIZE]
        lines: list[str] = []
        for offset, item in enumerate(batch):
            item_id = start + offset + 1
            snippet = truncate_text(clean_whitespace(item.text), 300)
            lines.append(
                f"#{item_id} | Источник: {item.source_name} ({item.source_type}) | Заголовок: {item.title}\n"
                f"Текст: {snippet}"
            )

        filter_prompt = f"""Ты — строгий редактор-отборщик для еженедельной рассылки «Design Trends Radar».

ЦЕЛЬ ПРОЕКТА И ПРОФИЛЬ ЧИТАТЕЛЯ:
{PROJECT_GOAL}
Профиль нужен только для отбора и подачи. Выпуск публичный: не пересказывай профиль и не упоминай город, опыт, уровень языков или личные планы читателя.

ЗАДАЧА:
Оцени КАЖДЫЙ материал ниже по шкале от 1 до 10 по практической пользе для этого читателя:
- 9–10: прямое попадание в работу графического дизайнера: графика для соцсетей, баннеры и реклама, логотипы и айдентика, типографика и шрифты, цвет, плакаты, упаковка, превью; новые функции Photoshop, Illustrator, InDesign, Figma, Canva, Affinity, After Effects, Premiere, Blender; форматы и размеры соцсетей; полезные бесплатные ресурсы и открытые проекты на GitHub (плагины, шрифты, иконки, мокапы, аддоны); конкурсы для дизайнеров; сильные кейсы для собеседования.
- 6–8: полезный контекст, приёмы, разборы работ, тренды и антитренды, смежные советы.
- 1–5: нерелевантно (чистые UX-исследования, архитектура, общие бизнес/политические/крипто-новости, ИИ-новости без практической пользы для дизайнера, проекты GitHub только для программистов, реклама или вода).
Оценивай тему, а не громкость: разбор логотипа или бесплатный шрифт могут быть полезнее очередной новости про нейросеть.

ПОВТОРЫ (поле `covered`):
- `covered` = true, если главное событие, инструмент или продукт материала уже описаны в прошлых выпусках ниже. Другой сайт, другой угол, обзор или мнение о той же новости — это тоже true.
- `covered` = false, если темы не было, или вышла новая версия, или это другая, отдельная новость о том же инструменте (например, раньше писали об одной функции Photoshop, а материал о другой).
- Оценку `score` ставь как обычно, не снижай её за повтор.

Верни строго валидный JSON со списком `ratings` для КАЖДОГО номера из списка ниже (`id`, целое число `score` от 1 до 10 и `covered`).
{memory_block}
СПИСОК МАТЕРИАЛОВ:
""" + "\n\n".join(lines)

        result = generate_json_with_retry(
            client=client,
            model=model,
            contents=localize_prompt(filter_prompt),
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                response_schema=scores_schema,
                temperature=0.1,
                max_output_tokens=16384,
            ),
            json_retries=2,
        )
        for entry in result.get("ratings", []) or []:
            try:
                rid = int(entry.get("id"))
                rscore = max(1, min(10, int(entry.get("score"))))
                scores_by_idx[rid] = rscore
                if entry.get("covered") and past_issues:
                    covered_idx.add(rid)
            except (TypeError, ValueError):
                continue

    scored_kept: list[ContentItem] = []
    low_score_dropped: list[ContentItem] = []

    for idx, item in enumerate(candidates, start=1):
        score = scores_by_idx.get(idx, 0)
        item.extra["relevance_score"] = score
        item.extra["covered"] = idx in covered_idx and item.source_type != "social_sizes"
        if score >= min_score:
            scored_kept.append(item)
        else:
            low_score_dropped.append(item)

    # Sort descending by relevance_score and keep at most `max_per_source` per source/query (CropDen exempt)
    scored_kept.sort(key=lambda it: int(it.extra.get("relevance_score", 0)), reverse=True)

    kept: list[ContentItem] = []
    capped_dropped: list[ContentItem] = []
    covered: list[ContentItem] = []
    per_source_counts: Counter[str] = Counter()

    for item in scored_kept:
        if item.extra["covered"]:
            covered.append(item)  # doesn't take the place of fresh topics
            continue
        if item.source_type == "social_sizes":
            kept.append(item)
            continue
        bucket = _item_bucket(item)
        if per_source_counts[bucket] < max_per_source:
            per_source_counts[bucket] += 1
            kept.append(item)
        else:
            capped_dropped.append(item)

    # A few of them stay, marked, in case an old story has an important update.
    fresh_count = len(kept)
    kept.extend(covered[:MAX_COVERED_ITEMS])
    logger.info("Memory: %d fresh materials, %d about topics from past issues.", fresh_count, len(covered))

    dropped_by_source = Counter(_item_bucket(i) for i in (sponsored_dropped + low_score_dropped))
    capped_by_source = Counter(_item_bucket(i) for i in capped_dropped)
    kept_by_source = Counter(_item_bucket(i) for i in kept)
    dropped_by_type = Counter(i.source_type for i in (sponsored_dropped + low_score_dropped))

    logger.info(
        "Relevance filter complete: kept %d/%d items (score >= %d, max %d/source); "
        "dropped %d sponsored, %d low-score, %d trimmed by per-source limit.",
        len(kept),
        len(items),
        min_score,
        max_per_source,
        len(sponsored_dropped),
        len(low_score_dropped),
        len(capped_dropped),
    )
    if dropped_by_type:
        type_summary = ", ".join(f"{k}: {v}" for k, v in dropped_by_type.most_common())
        logger.info("Dropped by source type: %s", type_summary)
    if dropped_by_source:
        src_summary = ", ".join(f"{k}: {v}" for k, v in dropped_by_source.most_common())
        logger.info("Dropped by source: %s", src_summary)
    if capped_by_source:
        cap_summary = ", ".join(f"{k}: {v}" for k, v in capped_by_source.most_common())
        logger.info("Trimmed by per-source limit (max %d): %s", max_per_source, cap_summary)

    report = {
        "total": len(items),
        "sponsored_dropped": len(sponsored_dropped),
        "low_score_dropped": len(low_score_dropped),
        "capped_dropped": len(capped_dropped),
        "covered": len(covered),
        "kept": len(kept),
        "dropped_by_source": dropped_by_source,
        "capped_by_source": capped_by_source,
        "kept_by_source": kept_by_source,
    }
    return kept, report


def run_pass1_dossier(
    client: genai.Client,
    model: str,
    corpus_text: str,
    valid_urls: set[str],
    valid_image_urls: set[str],
    week_label: str,
    days_back: int,
    past_issues: str = "",
) -> dict[str, Any]:
    logger.info("Running Gemini Pass 1 (research dossier synthesis) with model %s...", model)

    prompt = f"""Ты — ведущий дизайн-исследователь и арт-директор, который готовит еженедельное исследовательское досье для рассылки «Design Trends Radar».

ЦЕЛЬ ПРОЕКТА И ПРОФИЛЬ ЧИТАТЕЛЯ:
{PROJECT_GOAL}
Профиль нужен только для отбора и подачи. Выпуск публичный: не пересказывай профиль и не упоминай город, опыт, уровень языков или личные планы читателя.

Ниже собранный и отфильтрованный массив материалов за последние {days_back} дней (неделя {week_label}) из RSS-медиа, Google News, YouTube-каналов, YouTube Search, CropDen (размеры соцсетей), Product Hunt и GitHub.

ЗАДАЧА (ПРОХОД 1 — ДОСЬЕ):
Проанализируй ВЕСЬ массив и верни строго валидный JSON по заданной схеме:
1. `main_news` — 3–4 самые важные новости недели для графического дизайнера (заголовок, суть, почему важно для работы, подтверждающие URL строго из массива). Новости должны быть на РАЗНЫЕ темы: не больше одной про ИИ и не больше одной про YouTube и превью.
2. `graphic_design` — графический дизайн в целом: логотипы и айдентика, типографика и новые шрифты, цвет, плакаты, упаковка, иллюстрация, тренды, сильные работы недели и чему на них научиться (тема, суть, практическое применение, URL). Это главный раздел выпуска, старайся найти 3–5 тем.
3. `social_and_ads` — графика для соцсетей, баннеры, рекламные креативы, e-commerce, новые функции и форматы Instagram, TikTok, Pinterest, LinkedIn, Meta Ads, а также изменения размеров и безопасных зон из CropDen (тема, суть, практическое применение, URL).
4. `youtube_and_thumbnails` — новости YouTube и приёмы по превью (тема, суть, практическое применение, URL). Не больше 2 тем.
5. `adobe_figma_canva` — обновления Photoshop, Illustrator, InDesign, Figma, Canva, Affinity: инструмент, что обновилось, как конкретно ускоряет работу дизайнера, URL.
6. `ai_tools` — ИИ-инструменты для дизайнера: инструмент, что вышло, что умеет, бесплатно ли / модель доступа (только если это есть в данных, иначе «в источнике не уточняется»), стоит ли пробовать, URL. Не больше 3 самых полезных.
7. `motion_and_video` — After Effects, Premiere, анимация для соцсетей и рекламных креативов (тема, суть, практическое применение, URL).
8. `blender_and_3d` — релизы Blender, приёмы, 3D в баннерах, плакатах и обложках (тема, суть, практическое применение, URL).
9. `free_finds` — до 5 находок недели: бесплатные шрифты, мокапы, текстуры, иконки, плагины, открытые проекты с GitHub, конкурсы для дизайнеров (название, что это, чем полезно, условия — цена, лицензия или срок, только если они есть в данных, URL).
10. `past_updates` — до 3 тем, которые уже были в прошлых выпусках, но на этой неделе в них появилось что-то ВАЖНОЕ и новое (тема, что именно изменилось — одним предложением, URL). Если это просто ещё одна статья о том же, не включай. Чаще всего здесь пустой массив.
11. `interview_case` — 1 сильный кейс или профессиональный спор недели для собеседования (название, суть, аргументы «за», аргументы «против», как коротко и уверенно сформулировать своё мнение, URL). Тема должна отличаться от тем для собеседования в прошлых выпусках; если там уже обсуждали ИИ, выбери другую область. Если сильного кейса нет — оставь поля пустыми строками.
12. `weekly_exercises` — 2–3 практических упражнения на основе тем этой недели, результат которых можно положить в портфолио (название, конкретное задание, инструменты, что получится). Не повторяй упражнения из прошлых выпусков и бери разные форматы, а не только превью.
13. `top_links` — 6–10 лучших ссылок строго из поля `URL:` исходных данных (title, url, why_important).
14. `verified_images` — до 6 проверенных Image URL СТРОГО из поля `Image URL:` исходных данных (не придумывай и не меняй ни одного символа в URL; выбирай самые показательные).

ПОВТОРЫ:
- Материалы с пометкой `Already covered: YES` используй ТОЛЬКО для `past_updates`. В остальные разделы их не включай.
- Сверься с прошлыми выпусками ниже и сам: если тема там уже была, не рассказывай её заново, даже если пометки нет.

КРИТИЧЕСКИЕ ПРАВИЛА:
- Никаких выдуманных ссылок, фактов, цен или Image URL — используй ТОЛЬКО то, что есть в исходном массиве.
- Если для какого-то раздела (например, `motion_and_video` или `blender_and_3d`) в исходных материалах нет реальных новостей или приёмов — верни пустой массив `[]`, ничего не выдумывай!
- Пиши на русском языке, конкретно, с привязкой к задачам графического дизайнера (читаемость, композиция, конверсия, скорость работы).
- Различай новости/факты и авторские колонки/мнения. Мнение одного автора подавай как мнение с указанием издания ('по мнению колумниста Creative Bloq…'), а не как тренд индустрии. Трендом называй только то, что подтверждают минимум 2 разных источника.
- Каждый конкретный факт (название и версия модели, новая функция, цифра, решение компании, утверждение о рынке) должен иметь ссылку на источник из досье прямо в тексте. Если источника нет — не пиши этот факт. Не делай общих утверждений о рынке без источника.

ПРОШЛЫЕ ВЫПУСКИ (только чтобы не повторяться, фактов отсюда не бери):
{past_issues or "Их ещё не было."}

ИСХОДНЫЙ МАССИВ ДАННЫХ:
{corpus_text}
"""

    def entries(*fields: str) -> types.Schema:
        return types.Schema(
            type=types.Type.ARRAY,
            items=types.Schema(
                type=types.Type.OBJECT,
                required=list(fields),
                properties={name: types.Schema(type=types.Type.STRING) for name in fields},
            ),
        )

    dossier_schema = types.Schema(
        type=types.Type.OBJECT,
        required=[
            "main_news",
            "graphic_design",
            "free_finds",
            "past_updates",
            "youtube_and_thumbnails",
            "social_and_ads",
            "ai_tools",
            "adobe_figma_canva",
            "motion_and_video",
            "blender_and_3d",
            "interview_case",
            "weekly_exercises",
            "top_links",
            "verified_images",
        ],
        properties={
            "main_news": types.Schema(
                type=types.Type.ARRAY,
                items=types.Schema(
                    type=types.Type.OBJECT,
                    required=["headline", "summary", "why_important", "urls"],
                    properties={
                        "headline": types.Schema(type=types.Type.STRING),
                        "summary": types.Schema(type=types.Type.STRING),
                        "why_important": types.Schema(type=types.Type.STRING),
                        "urls": types.Schema(type=types.Type.ARRAY, items=types.Schema(type=types.Type.STRING)),
                    },
                ),
            ),
            "graphic_design": entries("topic", "summary", "application", "url"),
            "free_finds": entries("name", "what", "useful_for", "terms", "url"),
            "past_updates": entries("topic", "whats_new", "url"),
            "youtube_and_thumbnails": types.Schema(
                type=types.Type.ARRAY,
                items=types.Schema(
                    type=types.Type.OBJECT,
                    required=["topic", "summary", "application", "url"],
                    properties={
                        "topic": types.Schema(type=types.Type.STRING),
                        "summary": types.Schema(type=types.Type.STRING),
                        "application": types.Schema(type=types.Type.STRING),
                        "url": types.Schema(type=types.Type.STRING),
                    },
                ),
            ),
            "social_and_ads": types.Schema(
                type=types.Type.ARRAY,
                items=types.Schema(
                    type=types.Type.OBJECT,
                    required=["topic", "summary", "application", "url"],
                    properties={
                        "topic": types.Schema(type=types.Type.STRING),
                        "summary": types.Schema(type=types.Type.STRING),
                        "application": types.Schema(type=types.Type.STRING),
                        "url": types.Schema(type=types.Type.STRING),
                    },
                ),
            ),
            "ai_tools": types.Schema(
                type=types.Type.ARRAY,
                items=types.Schema(
                    type=types.Type.OBJECT,
                    required=["tool", "what_is_new", "capabilities", "pricing_or_free", "worth_trying", "url"],
                    properties={
                        "tool": types.Schema(type=types.Type.STRING),
                        "what_is_new": types.Schema(type=types.Type.STRING),
                        "capabilities": types.Schema(type=types.Type.STRING),
                        "pricing_or_free": types.Schema(type=types.Type.STRING),
                        "worth_trying": types.Schema(type=types.Type.STRING),
                        "url": types.Schema(type=types.Type.STRING),
                    },
                ),
            ),
            "adobe_figma_canva": types.Schema(
                type=types.Type.ARRAY,
                items=types.Schema(
                    type=types.Type.OBJECT,
                    required=["tool", "update", "workflow_speedup", "url"],
                    properties={
                        "tool": types.Schema(type=types.Type.STRING),
                        "update": types.Schema(type=types.Type.STRING),
                        "workflow_speedup": types.Schema(type=types.Type.STRING),
                        "url": types.Schema(type=types.Type.STRING),
                    },
                ),
            ),
            "motion_and_video": types.Schema(
                type=types.Type.ARRAY,
                items=types.Schema(
                    type=types.Type.OBJECT,
                    required=["topic", "summary", "application", "url"],
                    properties={
                        "topic": types.Schema(type=types.Type.STRING),
                        "summary": types.Schema(type=types.Type.STRING),
                        "application": types.Schema(type=types.Type.STRING),
                        "url": types.Schema(type=types.Type.STRING),
                    },
                ),
            ),
            "blender_and_3d": types.Schema(
                type=types.Type.ARRAY,
                items=types.Schema(
                    type=types.Type.OBJECT,
                    required=["topic", "summary", "application", "url"],
                    properties={
                        "topic": types.Schema(type=types.Type.STRING),
                        "summary": types.Schema(type=types.Type.STRING),
                        "application": types.Schema(type=types.Type.STRING),
                        "url": types.Schema(type=types.Type.STRING),
                    },
                ),
            ),
            "interview_case": types.Schema(
                type=types.Type.OBJECT,
                required=["title", "summary", "pros", "cons", "junior_take", "url"],
                properties={
                    "title": types.Schema(type=types.Type.STRING),
                    "summary": types.Schema(type=types.Type.STRING),
                    "pros": types.Schema(type=types.Type.ARRAY, items=types.Schema(type=types.Type.STRING)),
                    "cons": types.Schema(type=types.Type.ARRAY, items=types.Schema(type=types.Type.STRING)),
                    "junior_take": types.Schema(type=types.Type.STRING),
                    "url": types.Schema(type=types.Type.STRING),
                },
            ),
            "weekly_exercises": types.Schema(
                type=types.Type.ARRAY,
                items=types.Schema(
                    type=types.Type.OBJECT,
                    required=["title", "task", "tools", "portfolio_outcome"],
                    properties={
                        "title": types.Schema(type=types.Type.STRING),
                        "task": types.Schema(type=types.Type.STRING),
                        "tools": types.Schema(type=types.Type.STRING),
                        "portfolio_outcome": types.Schema(type=types.Type.STRING),
                    },
                ),
            ),
            "top_links": types.Schema(
                type=types.Type.ARRAY,
                items=types.Schema(
                    type=types.Type.OBJECT,
                    required=["title", "url", "why_important"],
                    properties={
                        "title": types.Schema(type=types.Type.STRING),
                        "url": types.Schema(type=types.Type.STRING),
                        "why_important": types.Schema(type=types.Type.STRING),
                    },
                ),
            ),
            "verified_images": types.Schema(
                type=types.Type.ARRAY,
                items=types.Schema(
                    type=types.Type.OBJECT,
                    required=["image_url", "caption", "source_url"],
                    properties={
                        "image_url": types.Schema(type=types.Type.STRING),
                        "caption": types.Schema(type=types.Type.STRING),
                        "source_url": types.Schema(type=types.Type.STRING),
                    },
                ),
            ),
        },
    )

    dossier = generate_json_with_retry(
        client=client,
        model=model,
        contents=localize_prompt(prompt),
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=dossier_schema,
            temperature=0.3,
            max_output_tokens=32000,
        ),
        json_retries=2,
    )

    # Strictly filter verified_images to only URLs present in collected data (up to 6)
    clean_images: list[dict[str, str]] = []
    seen_img: set[str] = set()
    for img in dossier.get("verified_images", []):
        img_url = (img.get("image_url") or "").strip()
        if img_url in valid_image_urls and img_url not in seen_img:
            seen_img.add(img_url)
            clean_images.append(
                {
                    "image_url": img_url,
                    "caption": clean_whitespace(img.get("caption", "")),
                    "source_url": (img.get("source_url") or "").strip(),
                }
            )
        if len(clean_images) >= 6:
            break
    dossier["verified_images"] = clean_images

    # Filter top_links to verified URLs when possible
    filtered_links = [
        link for link in dossier.get("top_links", [])
        if (link.get("url") or "").strip() in valid_urls
    ]
    if filtered_links:
        dossier["top_links"] = filtered_links[:10]

    logger.info(
        "Pass 1 complete: %d main_news, %d social_ads, %d ai_tools, %d software, %d motion, %d blender, %d verified images",
        len(dossier.get("main_news", [])),
        len(dossier.get("social_and_ads", [])),
        len(dossier.get("ai_tools", [])),
        len(dossier.get("adobe_figma_canva", [])),
        len(dossier.get("motion_and_video", [])),
        len(dossier.get("blender_and_3d", [])),
        len(dossier.get("verified_images", [])),
    )
    return dossier


def sanitize_article_images(article_md: str, valid_image_urls: set[str]) -> str:
    """Remove any Markdown image whose URL was not present in collected source data."""
    def _replace(match: re.Match[str]) -> str:
        img_url = match.group(2).strip()
        if img_url in valid_image_urls:
            return match.group(0)
        logger.warning("Stripped unverified image URL from generated article: %s", img_url)
        return ""

    return re.sub(r"!\[([^\]]*)\]\((https?://[^)\s]+)\)", _replace, article_md)


def trim_teaser(teaser: str, max_len: int = 900) -> str:
    text = teaser.strip()
    if len(text) <= max_len:
        return text
    cut = text[: max_len - 1]
    last_break = max(cut.rfind("\n"), cut.rfind(". "), cut.rfind("! "), cut.rfind("? "))
    if last_break > max_len * 0.6:
        return cut[: last_break + 1].strip()
    return cut.rsplit(" ", 1)[0].strip() + "…"


ARTICLE_LINK_SCAN_RE = re.compile(
    r"!\[[^\]]*\]\(https?://[^)\s]+\)"          # image -> skip
    r"|\[([^\]]+)\]\((https?://[^)\s]+)\)"       # [label](url)
    r"|(?<![(\[\"'])(https?://[^\s<>)\]]+)"      # bare url
)
YOUTUBE_URL_VID_RE = re.compile(
    r"(?:youtube\.com/(?:watch\?(?:[^)\s]*&)?v=|shorts/|live/|embed/)|youtu\.be/)([a-zA-Z0-9_-]{11})",
    re.I,
)


def _extract_youtube_video_id(url: str) -> str | None:
    if not url:
        return None
    match = YOUTUBE_URL_VID_RE.search(url)
    return match.group(1) if match else None


def _index_items_for_links(items: list[ContentItem]) -> tuple[dict[str, ContentItem], dict[str, ContentItem]]:
    by_url: dict[str, ContentItem] = {}
    by_yt_id: dict[str, ContentItem] = {}
    for item in items:
        if not item.url:
            continue
        url_key = item.url.strip()
        by_url.setdefault(url_key, item)
        by_url.setdefault(url_key.rstrip("/"), item)
        vid = str(item.extra.get("video_id") or "") or _extract_youtube_video_id(url_key)
        if vid:
            by_yt_id.setdefault(vid, item)
    return by_url, by_yt_id


def _format_item_source_label(item: ContentItem | None, url: str) -> str:
    if item is not None:
        if item.source_type == "google_news":
            pub = clean_whitespace(str(item.extra.get("publisher") or ""))
            if pub:
                return pub
        if item.source_type == "youtube_search":
            ch = clean_whitespace(str(item.extra.get("channel") or ""))
            if ch:
                return f"YouTube ({ch})"
        if item.source_name:
            return item.source_name
    host = (urlparse(url).netloc or "").lower().removeprefix("www.")
    return host or t("source")


def _escape_md_link_label(label: str) -> str:
    return clean_whitespace(label).replace("[", "(").replace("]", ")")


GENERIC_YT_LABELS = {
    "youtube",
    "video",
    "watch",
    "link",
    "видео",
    "ролик",
    "ссылка",
    "тут",
    "здесь",
    "смотреть",
    "посмотреть",
}


def _is_bare_or_generic_yt_label(label: str) -> bool:
    norm = clean_whitespace(label).lower().strip("«»\"'()[].,:;!?")
    if not norm:
        return True
    if norm in GENERIC_YT_LABELS:
        return True
    if norm.startswith(("http://", "https://", "www.youtube.", "youtube.com", "youtu.be", "m.youtube.")):
        return True
    if _extract_youtube_video_id(norm):
        return True
    return False


def format_youtube_links(
    article_md: str,
    items: list[ContentItem],
    dossier: dict[str, Any] | None = None,
) -> str:
    """Ensure YouTube links in the article use the video title instead of bare URLs or generic labels."""
    by_url, by_yt_id = _index_items_for_links(items)

    # Secondary title map from thumbnail_analysis in dossier
    extra_titles_by_yt_id: dict[str, str] = {}
    if isinstance(dossier, dict):
        thumb_block = dossier.get("thumbnail_analysis") or {}
        if isinstance(thumb_block, dict):
            for entry in thumb_block.get("thumbnails") or []:
                if not isinstance(entry, dict):
                    continue
                v_url = str(entry.get("video_url") or "").strip()
                v_title = clean_whitespace(str(entry.get("video_title") or ""))
                vid = _extract_youtube_video_id(v_url)
                if vid and v_title:
                    extra_titles_by_yt_id.setdefault(vid, v_title)

    def _resolve_yt_title(url: str) -> str | None:
        yt_id = _extract_youtube_video_id(url)
        matched = by_url.get(url) or by_url.get(url.rstrip("/"))
        if matched is None and yt_id:
            matched = by_yt_id.get(yt_id)
        if matched and matched.title:
            return matched.title
        if yt_id and yt_id in extra_titles_by_yt_id:
            return extra_titles_by_yt_id[yt_id]
        return None

    def _replace(match: re.Match[str]) -> str:
        md_label, md_url, bare_url = match.group(1), match.group(2), match.group(3)
        if md_url:
            clean_url = md_url.strip()
            if not _extract_youtube_video_id(clean_url):
                return match.group(0)
            if not _is_bare_or_generic_yt_label(md_label or ""):
                return match.group(0)
            yt_title = _resolve_yt_title(clean_url)
            if not yt_title:
                return match.group(0)
            return f"[{_escape_md_link_label(yt_title)}]({clean_url})"

        if bare_url:
            stripped = bare_url.rstrip(".,;:!?")
            trailing = bare_url[len(stripped):]
            if not _extract_youtube_video_id(stripped):
                return match.group(0)
            yt_title = _resolve_yt_title(stripped)
            label = _escape_md_link_label(yt_title) if yt_title else "YouTube"
            return f"[{label}]({stripped}){trailing}"

        return match.group(0)

    return ARTICLE_LINK_SCAN_RE.sub(_replace, article_md)


def strip_generated_links_section(article_md: str) -> str:
    """Remove any trailing '### Ссылки' section if the LLM included one despite instructions."""
    heading = re.escape(t("links"))
    pattern = re.compile(rf"(?:\n+---\s*)?\n+#{{2,4}}\s+{heading}\b[\s\S]*$", flags=re.I)
    return pattern.sub("", article_md).rstrip()


def append_links_section(article_md: str, items: list[ContentItem]) -> str:
    """Collect all unique links from article text in order of appearance and append '### Ссылки'."""
    body = strip_generated_links_section(article_md)
    by_url, by_yt_id = _index_items_for_links(items)

    seen_keys: set[str] = set()
    link_lines: list[str] = []

    for match in ARTICLE_LINK_SCAN_RE.finditer(body):
        md_label, md_url, bare_url = match.group(1), match.group(2), match.group(3)
        if md_url:
            raw_url = md_url.strip()
            fallback_label = clean_whitespace(md_label or "")
        elif bare_url:
            raw_url = bare_url.strip().rstrip(".,;:!?")
            fallback_label = raw_url
        else:
            continue

        if not raw_url.startswith(("http://", "https://")):
            continue

        yt_id = _extract_youtube_video_id(raw_url)
        dedup_key = f"yt:{yt_id}" if yt_id else raw_url.rstrip("/")
        if dedup_key in seen_keys:
            continue
        seen_keys.add(dedup_key)

        matched = by_url.get(raw_url) or by_url.get(raw_url.rstrip("/"))
        if matched is None and yt_id:
            matched = by_yt_id.get(yt_id)

        title = matched.title if (matched and matched.title) else (fallback_label or raw_url)
        safe_title = _escape_md_link_label(title)
        source_label = _format_item_source_label(matched, raw_url)
        link_lines.append(f"- [{safe_title}]({raw_url}) — {source_label}")

    if not link_lines:
        return body

    return f"{body}\n\n---\n\n### {t('links')}\n\n" + "\n".join(link_lines)


def run_pass2_article(
    client: genai.Client,
    model: str,
    dossier: dict[str, Any],
    valid_image_urls: set[str],
    week_label: str,
    stats: CollectionStats,
    items: list[ContentItem] | None = None,
) -> dict[str, str]:
    logger.info("Running Gemini Pass 2 (longform issue generation) with model %s...", model)

    dossier_json = json.dumps(dossier, ensure_ascii=False, indent=2)

    prompt = f"""Ты — главный редактор и арт-директор рассылки «Design Trends Radar».

ЦЕЛЬ ПРОЕКТА И ПРОФИЛЬ ЧИТАТЕЛЯ:
{PROJECT_GOAL}
Профиль нужен только для отбора и подачи. Выпуск публичный: не пересказывай профиль и не упоминай город, опыт, уровень языков или личные планы читателя.

На основе проверенного исследовательского досье за неделю {week_label} (обработано источников: {stats.sources_ok}, собрано материалов: {stats.items_count}) напиши практичный, живой воскресный выпуск на русском языке.

ТРЕБОВАНИЯ К ФОРМАТУ И ОБЪЁМУ:
Верни строго валидный JSON с тремя полями:
1. `title` — короткий сильный заголовок выпуска (до 85 символов, без кавычек-ёлочек по краям и без лишних эмодзи).
2. `telegram_teaser` — концентрированный тизер для Telegram (СТРОГО до 850–900 символов!): 3–4 инсайта недели на РАЗНЫЕ темы (не больше одного про ИИ и одного про превью) в формате коротких буллитов с пользой, чтобы захотелось сразу открыть полную статью. Темы из `past_updates` сюда не бери. Без HTML-тегов и без ссылок (ссылку добавит скрипт).
3. `article_markdown` — полная глубокая статья на русском языке объёмом **10 000–16 000 знаков** (если свежих материалов на этой неделе немного — пиши короче, 5 000–8 000 знаков тоже нормально; не добирай объём повторами и водой).

СТРУКТУРА СТАТЬИ `article_markdown` (используй заголовки `###` и при необходимости подзаголовки `####`):
1. `### Главное за неделю` — 3–4 самые важные новости на разные темы и почему они влияют на работу дизайнера. Если `main_news` пуст, выбери сильнейшие темы из других разделов. Темы из `past_updates` сюда не бери.
2. `### Графический дизайн` — логотипы и айдентика, типографика и шрифты, цвет, плакаты, упаковка, тренды: что сделали, почему это работает и какой приём можно взять себе. Самый подробный раздел.
3. `### Соцсети и реклама` — графика для соцсетей, баннеры, рекламные креативы, форматы и новые функции платформ; если есть изменения размеров или безопасных зон из CropDen — обязательно разбери их отдельно.
4. `### Превью и YouTube` — коротко: 3–4 общие закономерности по превью недели из `thumbnail_analysis.overall_patterns` и `thumbnail_analysis.patterns_summary` (обязательно с количеством из N), затем **1–2 конкретных примера** из `thumbnail_analysis.thumbnails` (вставь их картинки на отдельных строках в формате `![Короткая осмысленная подпись](THUMBNAIL_URL)`) и новости из `youtube_and_thumbnails`.
5. `### Adobe, Figma, Canva` — что обновилось в Photoshop, Illustrator, InDesign, Figma, Canva, Affinity и как это ускоряет повседневную работу.
6. `### ИИ для дизайнера` — что вышло, что умеет, бесплатно ли / условия доступа (только если указано в досье, иначе честно скажи, что условия не уточняются), стоит ли пробовать.
7. `### Motion и видео` — After Effects, Premiere, анимация для соцсетей и рекламных креативов.
8. `### 3D и Blender` — релизы Blender, приёмы, 3D в баннерах и плакатах.
9. `### Бесплатное и полезное` — список находок из `free_finds`: шрифты, мокапы, плагины, проекты с GitHub, конкурсы. По одной-две строки на находку: что это, зачем нужно, условия, ссылка. Если лицензия не указана, скажи проверить её перед коммерческой работой.
10. `### Что нового в прошлых темах` — темы из `past_updates`, по ОДНОЙ строке на каждую: только что изменилось, без пересказа старого. Если `past_updates` пуст — раздела нет.
11. `### Для собеседования` — один кейс или спор недели: суть, аргументы «за» и «против», и как коротко, уверенно высказать своё мнение на интервью. Если `interview_case` пуст — раздела нет.
12. `### Попробуй на этой неделе` — 2–3 конкретных упражнения по темам недели, результат которых можно положить в портфолио.
Одну тему раскрывай только в одном разделе. Если она есть в «Главное за неделю», дальше не пересказывай её, а добавь только новые детали.

КРИТИЧЕСКИЕ ПРАВИЛА:
- **Не пиши раздел `### Ссылки`** — скрипт автоматически соберёт его в конце статьи из всех ссылок, которые ты вставишь в текст.
- **Нет материала для раздела — пропусти раздел, не выдумывай.** Не создавай пустые разделы и не натягивай сторонние темы ради галочки.
- Объясняй механику и практическую пользу: зачем это нужно бизнесу/клиенту и как конкретно применить в постах, баннерах, логотипах, плакатах, обложках или портфолио.
- Обязательно используй:
  - Заголовки `###` и `####` (не используй `#` или `##`, чтобы идеально рендерилось в Telegraph Instant View).
  - Редакционные цитаты и ключевые выводы в формате `> вывод`.
  - Живые ссылки `[текст](https://...)` строго из досье.
  - Ссылки на YouTube в статье всегда оформляй с названием видео в тексте ссылки (например, `в ролике [Название видео](https://www.youtube.com/watch?v=...)`), никогда не вставляй голый URL YouTube или пустые подписи вроде `[видео]` / `[ссылка]`.
  - Картинки из `thumbnail_analysis.thumbnails[].thumbnail_url` (1–2 в разделе «Превью и YouTube») и `verified_images` на отдельных строках в формате `![Короткая осмысленная подпись](IMAGE_URL)`. НЕ выдумывай другие Image URL!
  - Списки (`- `), жирные акценты (`**...**`), разделители (`---`).
- Тон: умный, ясный, практический, без воды, канцелярита и ИИ-клише («в современном быстро меняющемся мире» и т.п.).
- Пиши простым разговорным языком, как опытный коллега. Запрещены слова: тектонический, эпоха, революция, похоронил, бунт, отрезвление, нанёс удар.
- Пиши как коллега в чате: 'На этой неделе YouTube выкатил динамические превью — теперь у одного видео может быть до трёх обложек для разных зрителей. Что это значит для нас: …'. Без вступлений про индустрию в целом, сразу к сути.
- Различай новости/факты и авторские колонки/мнения. Мнение одного автора подавай как мнение с указанием издания ('по мнению колумниста Creative Bloq…'), а не как тренд индустрии. Трендом называй только то, что подтверждают минимум 2 разных источника.
- Каждый конкретный факт (название и версия модели, новая функция, цифра, решение компании, утверждение о рынке) должен иметь ссылку на источник из досье прямо в тексте. Если источника нет — не пиши этот факт. Не делай общих утверждений о рынке без источника.

ИССЛЕДОВАТЕЛЬСКОЕ ДОСЬЕ (ПРОХОД 1 + АНАЛИЗ ПРЕВЬЮ):
{dossier_json}
"""

    article_schema = types.Schema(
        type=types.Type.OBJECT,
        required=["title", "telegram_teaser", "article_markdown"],
        properties={
            "title": types.Schema(type=types.Type.STRING),
            "telegram_teaser": types.Schema(type=types.Type.STRING),
            "article_markdown": types.Schema(type=types.Type.STRING),
        },
    )

    result = generate_json_with_retry(
        client=client,
        model=model,
        contents=localize_prompt(prompt),
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=article_schema,
            temperature=0.6,
            max_output_tokens=48000,
        ),
        json_retries=2,
    )
    title = clean_whitespace(result.get("title", f"Design Trends Radar — {week_label}"))
    teaser = trim_teaser(result.get("telegram_teaser", ""), max_len=900)
    article_md = sanitize_article_images(result.get("article_markdown", "").strip(), valid_image_urls)
    article_md = format_youtube_links(article_md, items or [], dossier=dossier)
    article_md = append_links_section(article_md, items or [])

    logger.info(
        "Pass 2 complete: title='%s', teaser=%d chars, article=%d chars",
        title,
        len(teaser),
        len(article_md),
    )
    return {
        "title": title,
        "telegram_teaser": teaser,
        "article_markdown": article_md,
    }


# ---------------------------------------------------------------------------
# Markdown -> Telegraph Nodes Converter & Telegraph API
# ---------------------------------------------------------------------------

INLINE_TOKEN_RE = re.compile(
    r"(\[[^\]]+\]\(https?://[^)\s]+\)"  # [text](url)
    r"|`[^`\n]+`"                         # `code`
    r"|\*\*[^*\n]+?\*\*"                  # **strong**
    r"|__[^_\n]+?__"                      # __strong__
    r"|\*[^*\n]+?\*"                      # *em*
    r"|_[^_\n]+?_)"                       # _em_
)


def parse_inline_markdown(text: str) -> list[Any]:
    """Convert inline Markdown into Telegraph Node children."""
    nodes: list[Any] = []
    pos = 0

    for match in INLINE_TOKEN_RE.finditer(text):
        start, end = match.span()
        if start > pos:
            nodes.append(text[pos:start])

        token = match.group(0)
        if token.startswith("["):
            link_match = re.match(r"^\[([^\]]+)\]\((https?://[^)\s]+)\)$", token)
            if link_match:
                label, href = link_match.group(1), link_match.group(2)
                children = parse_inline_markdown(label)
                nodes.append({"tag": "a", "attrs": {"href": href}, "children": children or [label]})
            else:
                nodes.append(token)
        elif token.startswith("`") and token.endswith("`"):
            inner = token[1:-1]
            if inner:
                nodes.append({"tag": "code", "children": [inner]})
        elif (token.startswith("**") and token.endswith("**")) or (
            token.startswith("__") and token.endswith("__")
        ):
            inner = token[2:-2]
            children = parse_inline_markdown(inner)
            nodes.append({"tag": "strong", "children": children or [inner]})
        elif (token.startswith("*") and token.endswith("*")) or (
            token.startswith("_") and token.endswith("_")
        ):
            inner = token[1:-1]
            children = parse_inline_markdown(inner)
            nodes.append({"tag": "em", "children": children or [inner]})
        else:
            nodes.append(token)

        pos = end

    if pos < len(text):
        nodes.append(text[pos:])

    return [n for n in nodes if n != ""]


def markdown_to_telegraph_nodes(md_text: str) -> list[dict[str, Any]]:
    """Convert Markdown into valid Telegraph Node objects for Instant View."""
    nodes: list[dict[str, Any]] = []
    lines = md_text.replace("\r\n", "\n").split("\n")
    i = 0
    total_lines = len(lines)

    while i < total_lines:
        raw_line = lines[i]
        stripped = raw_line.strip()

        # Blank line
        if not stripped:
            i += 1
            continue

        # Fenced code block
        if stripped.startswith("```"):
            code_lines: list[str] = []
            i += 1
            while i < total_lines and not lines[i].strip().startswith("```"):
                code_lines.append(lines[i])
                i += 1
            i += 1  # skip closing ```
            code_content = "\n".join(code_lines).strip("\n")
            if code_content:
                nodes.append({"tag": "pre", "children": [{"tag": "code", "children": [code_content]}]})
            continue

        # Horizontal rule
        if re.match(r"^(?:[-*_]\s*){3,}$", stripped):
            nodes.append({"tag": "hr"})
            i += 1
            continue

        # Standalone image: ![caption](url)
        img_match = re.match(r"^!\[([^\]]*)\]\((https?://[^)\s]+)\)$", stripped)
        if img_match:
            caption = img_match.group(1).strip()
            img_url = img_match.group(2).strip()
            fig_children: list[dict[str, Any]] = [{"tag": "img", "attrs": {"src": img_url}}]
            if caption:
                fig_children.append({"tag": "figcaption", "children": [caption]})
            nodes.append({"tag": "figure", "children": fig_children})
            i += 1
            continue

        # Headings (# / ## / ### -> h3; ####+ -> h4, since Telegraph supports only h3/h4)
        heading_match = re.match(r"^(#{1,6})\s+(.+)$", stripped)
        if heading_match:
            level = len(heading_match.group(1))
            heading_text = heading_match.group(2).strip()
            tag = "h3" if level <= 3 else "h4"
            children = parse_inline_markdown(heading_text)
            if children:
                nodes.append({"tag": tag, "children": children})
            i += 1
            continue

        # Blockquote (> ...)
        if stripped.startswith(">"):
            quote_lines: list[str] = []
            while i < total_lines and lines[i].strip().startswith(">"):
                q_line = re.sub(r"^>\s?", "", lines[i].strip())
                if q_line:
                    quote_lines.append(q_line)
                i += 1
            if quote_lines:
                q_children: list[Any] = []
                for idx_q, ql in enumerate(quote_lines):
                    if idx_q > 0:
                        q_children.append({"tag": "br"})
                    q_children.extend(parse_inline_markdown(ql))
                nodes.append({"tag": "blockquote", "children": q_children})
            continue

        # Unordered list (- / * / +)
        if re.match(r"^[-*+]\s+", stripped):
            li_nodes: list[dict[str, Any]] = []
            while i < total_lines and re.match(r"^[-*+]\s+", lines[i].strip()):
                item_text = re.sub(r"^[-*+]\s+", "", lines[i].strip())
                children = parse_inline_markdown(item_text)
                if children:
                    li_nodes.append({"tag": "li", "children": children})
                i += 1
            if li_nodes:
                nodes.append({"tag": "ul", "children": li_nodes})
            continue

        # Ordered list (1. ...)
        if re.match(r"^\d+\.\s+", stripped):
            li_nodes = []
            while i < total_lines and re.match(r"^\d+\.\s+", lines[i].strip()):
                item_text = re.sub(r"^\d+\.\s+", "", lines[i].strip())
                children = parse_inline_markdown(item_text)
                if children:
                    li_nodes.append({"tag": "li", "children": children})
                i += 1
            if li_nodes:
                nodes.append({"tag": "ol", "children": li_nodes})
            continue

        # Paragraph (collect consecutive plain lines)
        para_lines: list[str] = []
        while i < total_lines:
            cur = lines[i].strip()
            if (
                not cur
                or cur.startswith("```")
                or cur.startswith(">")
                or re.match(r"^(#{1,6})\s+", cur)
                or re.match(r"^(?:[-*_]\s*){3,}$", cur)
                or re.match(r"^!\[([^\]]*)\]\((https?://[^)\s]+)\)$", cur)
                or re.match(r"^[-*+]\s+", cur)
                or re.match(r"^\d+\.\s+", cur)
            ):
                break
            para_lines.append(cur)
            i += 1

        if para_lines:
            paragraph_text = " ".join(para_lines)
            children = parse_inline_markdown(paragraph_text)
            if children:
                nodes.append({"tag": "p", "children": children})

    return nodes


def telegraph_post_with_retry(endpoint: str, payload: dict[str, Any]) -> dict[str, Any]:
    """POST to api.telegra.ph with up to 4 attempts (pauses 10, 30, 60s) on timeouts, connection errors, and 5xx."""
    url = f"https://api.telegra.ph/{endpoint.lstrip('/')}"
    max_attempts = 1 + len(TELEGRAPH_RETRY_DELAYS)
    last_exc: Exception | None = None

    for attempt in range(1, max_attempts + 1):
        try:
            resp = requests.post(url, data=payload, timeout=TELEGRAPH_TIMEOUT)
            if 500 <= resp.status_code < 600:
                raise requests.exceptions.HTTPError(
                    f"HTTP {resp.status_code} from Telegraph {endpoint}",
                    response=resp,
                )
            resp.raise_for_status()
            data = resp.json()
            if not data.get("ok"):
                raise RuntimeError(f"Telegraph {endpoint} failed: {data.get('error')}")
            return data
        except (requests.exceptions.Timeout, requests.exceptions.ConnectionError, requests.exceptions.HTTPError) as exc:
            last_exc = exc
            is_retryable = isinstance(exc, (requests.exceptions.Timeout, requests.exceptions.ConnectionError)) or (
                isinstance(exc, requests.exceptions.HTTPError)
                and exc.response is not None
                and 500 <= exc.response.status_code < 600
            )
            if not is_retryable or attempt >= max_attempts:
                raise
            wait_sec = TELEGRAPH_RETRY_DELAYS[attempt - 1]
            logger.warning(
                "Telegraph %s failed on attempt %d/%d (%s). Retrying in %ds...",
                endpoint,
                attempt,
                max_attempts,
                exc,
                wait_sec,
            )
            time.sleep(wait_sec)

    raise last_exc  # pragma: no cover


def ensure_telegraph_token(existing_token: str) -> str:
    token = existing_token.strip()
    if token:
        return token

    logger.info("TELEGRAPH_ACCESS_TOKEN is empty; creating a new Telegraph account...")
    data = telegraph_post_with_retry(
        "createAccount",
        {
            "short_name": "DesignTrendsRadar",
            "author_name": "Design Trends Radar",
        },
    )

    new_token = data["result"]["access_token"]
    logger.info(
        "Created new Telegraph account. Optionally save TELEGRAPH_ACCESS_TOKEN in .env / GitHub Secrets to reuse it."
    )
    return new_token


def publish_to_telegraph(title: str, article_markdown: str, access_token: str) -> str:
    token = ensure_telegraph_token(access_token)
    nodes = markdown_to_telegraph_nodes(article_markdown)
    content_json = json.dumps(nodes, ensure_ascii=False)

    # Telegraph enforces ~64KB content limit; gracefully trim trailing nodes only if needed
    max_bytes = 62_000
    while len(content_json.encode("utf-8")) > max_bytes and len(nodes) > 5:
        nodes.pop()
        content_json = json.dumps(nodes, ensure_ascii=False)

    data = telegraph_post_with_retry(
        "createPage",
        {
            "access_token": token,
            "title": title[:256],
            "author_name": "Design Trends Radar",
            "content": content_json,
            "return_content": "false",
        },
    )

    page_url = data["result"]["url"]
    logger.info("Published to Telegraph: %s", page_url)
    return page_url


# ---------------------------------------------------------------------------
# Telegram Bot API Notification
# ---------------------------------------------------------------------------

def format_teaser_for_telegram_html(teaser: str) -> str:
    """Safely HTML-escape teaser while preserving simple **bold** emphasis."""
    escaped = html.escape(teaser.strip())
    escaped = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", escaped)
    return escaped


def send_telegram_digest(
    bot_token: str,
    chat_id: str,
    week_label: str,
    title: str,
    teaser: str,
    stats: CollectionStats,
    telegraph_url: str | None = None,
    fallback_url: str | None = None,
) -> None:
    safe_title = html.escape(title)
    safe_teaser = format_teaser_for_telegram_html(teaser)

    if telegraph_url:
        safe_url = html.escape(telegraph_url, quote=True)
        link_line = f'📖 <a href="{safe_url}">' + t("read_telegraph") + "</a>"
    elif fallback_url:
        safe_url = html.escape(fallback_url, quote=True)
        link_line = f'📖 <a href="{safe_url}">' + t("read_github") + "</a>"
    else:
        raise ValueError("Either telegraph_url or fallback_url must be provided for Telegram digest.")

    breakdown = stats.format_breakdown()
    breakdown_str = f" ({breakdown})" if breakdown else ""

    message = (
        f"🧭 <b>Design Trends Radar · {html.escape(week_label)}</b>\n"
        f"<b>{safe_title}</b>\n\n"
        f"{safe_teaser}\n\n"
        f"📊 {t('sources_checked')}: <b>{stats.sources_ok}/{stats.sources_total}</b>"
        f"{breakdown_str} · "
        f"{t('items')}: <b>{stats.items_count}</b>\n"
        f"{link_line}"
    )

    api_url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    # The address contains the bot token, so errors never include it: Actions logs are public.
    payload = {"chat_id": chat_id, "text": message, "parse_mode": "HTML", "disable_web_page_preview": False}
    for delay in (*TELEGRAM_RETRY_DELAYS, None):
        try:
            status = requests.post(api_url, json=payload, timeout=HTTP_TIMEOUT).status_code
            problem = f"Telegram sendMessage failed with HTTP {status}"
        except requests.RequestException as exc:
            status = 0
            problem = f"Telegram request failed ({type(exc).__name__})"
        if status == 200:
            logger.info("Sent Telegram digest.")
            return
        # A temporary failure must not cost a whole issue. A wrong chat or token won't fix itself.
        temporary = status in (0, 429) or status >= 500
        if not temporary or delay is None:
            raise RuntimeError(problem)
        logger.warning("%s; trying again in %d s.", problem, delay)
        time.sleep(delay)


# ---------------------------------------------------------------------------
# Archive (issue files + archive/README.md list)
# ---------------------------------------------------------------------------

def save_archive_and_update_index(
    week_label: str,
    title: str,
    teaser: str,
    article_markdown: str,
    stats: CollectionStats,
    telegraph_url: str | None = None,
) -> Path:
    ARCHIVE_DIR.mkdir(parents=True, exist_ok=True)
    now_utc = datetime.now(timezone.utc)
    today_str = now_utc.strftime("%Y-%m-%d")

    archive_stem = week_label
    archive_file = ARCHIVE_DIR / f"{archive_stem}.md"
    if archive_file.exists():
        archive_stem = f"{week_label}-{now_utc.strftime('%m-%d')}"
        archive_file = ARCHIVE_DIR / f"{archive_stem}.md"

    breakdown = stats.format_breakdown()
    breakdown_str = f" ({breakdown})" if breakdown else ""
    telegraph_meta_line = f"- **Telegraph:** {telegraph_url}\n" if telegraph_url else ""

    archive_content = (
        f"# {title}\n\n"
        f"- **{t('issue')}:** {archive_stem}\n"
        f"- **{t('published')}:** {today_str} (UTC)\n"
        f"{telegraph_meta_line}"
        f"- **{t('sources_checked')}:** {stats.sources_ok}/{stats.sources_total}"
        f"{breakdown_str}, "
        f"{t('items')}: {stats.items_count}\n\n"
        f"## {t('teaser')}\n\n"
        f"{teaser}\n\n"
        f"---\n\n"
        f"{article_markdown}\n"
    )
    archive_file.write_text(archive_content, encoding="utf-8")
    logger.info("Saved archive issue to %s", archive_file)

    if telegraph_url:
        entry_line = (
            f"- **[{archive_stem} — {title}]({archive_stem}.md)** "
            f"· [Telegraph]({telegraph_url}) · {today_str}"
        )
    else:
        entry_line = f"- **[{archive_stem} — {title}]({archive_stem}.md)** · {today_str}"

    index_text = ARCHIVE_INDEX_PATH.read_text(encoding="utf-8") if ARCHIVE_INDEX_PATH.exists() else ""
    if ARCHIVE_START_MARKER not in index_text or ARCHIVE_END_MARKER not in index_text:
        index_text = f"# {t('archive_title')}\n\n{ARCHIVE_START_MARKER}\n{ARCHIVE_END_MARKER}\n"

    before, rest = index_text.split(ARCHIVE_START_MARKER, 1)
    middle, after = rest.split(ARCHIVE_END_MARKER, 1)
    entries = [entry_line] + [line for line in middle.strip().splitlines() if line.strip()]
    ARCHIVE_INDEX_PATH.write_text(
        f"{before}{ARCHIVE_START_MARKER}\n" + "\n".join(entries) + f"\n{ARCHIVE_END_MARKER}{after}",
        encoding="utf-8",
    )
    logger.info("Added archive/%s.md to archive/README.md", archive_stem)
    return archive_file


def attach_telegraph_url_to_archive(archive_file: Path, telegraph_url: str) -> None:
    """Add the Telegraph URL into the already-saved archive file and its archive/README.md entry."""
    if not telegraph_url:
        return

    if archive_file.exists():
        content = archive_file.read_text(encoding="utf-8")
        if "- **Telegraph:**" not in content:
            updated_content = re.sub(
                rf"(- \*\*{re.escape(t('published'))}:\*\*[^\n]+\n)",
                rf"\1- **Telegraph:** {telegraph_url}\n",
                content,
                count=1,
            )
            archive_file.write_text(updated_content, encoding="utf-8")

    if ARCHIVE_INDEX_PATH.exists():
        index_text = ARCHIVE_INDEX_PATH.read_text(encoding="utf-8")
        target_ref = f"]({archive_file.name})**"
        updated_lines: list[str] = []
        changed = False
        for line in index_text.splitlines():
            if target_ref in line and "[Telegraph](" not in line:
                parts = line.rsplit(" · ", 1)
                if len(parts) == 2:
                    line = f"{parts[0]} · [Telegraph]({telegraph_url}) · {parts[1]}"
                    changed = True
            updated_lines.append(line)
        if changed:
            trailing_nl = "\n" if index_text.endswith("\n") else ""
            ARCHIVE_INDEX_PATH.write_text("\n".join(updated_lines) + trailing_nl, encoding="utf-8")
            logger.info("Attached Telegraph link to archive/%s and archive/README.md", archive_file.name)


# ---------------------------------------------------------------------------
# Main Pipeline
# ---------------------------------------------------------------------------

def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Design Trends Radar — Weekly Deep Research Bot")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Run collection and relevance filtering only (skip Pass 1/2, thumbnail analysis, Telegraph, Telegram, and archive).",
    )
    return parser.parse_args(argv)


def print_dry_run_report(
    sources: dict[str, Any],
    items: list[ContentItem],
    filtered_items: list[ContentItem],
    filter_report: dict[str, Any],
    stats: CollectionStats,
    youtube_api_key: str,
    producthunt_token: str,
) -> None:
    collected_by_bucket = Counter(_item_bucket(i) for i in items)
    kept_by_bucket = Counter(_item_bucket(i) for i in filtered_items)
    collected_by_type = Counter(i.source_type for i in items)
    kept_by_type = Counter(i.source_type for i in filtered_items)

    lines: list[str] = []
    lines.append("\n" + "=" * 72)
    lines.append("DRY-RUN SUMMARY (Collection + Relevance Filter)")
    lines.append("=" * 72)

    lines.append("\n[RSS Feeds]")
    for src in sources.get("rss", []):
        name = src.get("name", "Unknown RSS")
        c = collected_by_bucket.get(name, 0)
        k = kept_by_bucket.get(name, 0)
        lines.append(f"  - {name}: collected={c}, kept={k}")

    lines.append("\n[Google News Queries]")
    for q in sources.get("news_queries", []):
        bucket = f"Google News [{q}]"
        c = collected_by_bucket.get(bucket, 0)
        k = kept_by_bucket.get(bucket, 0)
        lines.append(f"  - {q}: collected={c}, kept={k}")

    lines.append("\n[YouTube Channels]")
    for entry in sources.get("youtube", []):
        handle = entry if isinstance(entry, str) else entry.get("handle") or str(entry.get("channel_id", ""))
        bucket = f"YouTube {handle}"
        c = collected_by_bucket.get(bucket, 0)
        k = kept_by_bucket.get(bucket, 0)
        lines.append(f"  - {handle}: collected={c}, kept={k}")

    lines.append("\n[YouTube Search (Data API v3)]")
    if not youtube_api_key:
        lines.append("  (skipped: YOUTUBE_API_KEY is not set)")
    else:
        for q in sources.get("youtube_search", [])[:MAX_YT_SEARCH_CALLS]:
            bucket = f"YouTube Search [{q}]"
            c = collected_by_bucket.get(bucket, 0)
            k = kept_by_bucket.get(bucket, 0)
            lines.append(f"  - {q}: collected={c}, kept={k}")

    lines.append("\n[CropDen Social Sizes]")
    c_sizes = collected_by_type.get("social_sizes", 0)
    k_sizes = kept_by_type.get("social_sizes", 0)
    lines.append(f"  - CropDen Social Sizes: collected={c_sizes}, kept={k_sizes}")

    lines.append("\n[Product Hunt]")
    if not producthunt_token:
        lines.append("  (skipped: PRODUCTHUNT_TOKEN is not set)")
    else:
        c_ph = collected_by_type.get("product_hunt", 0)
        k_ph = kept_by_type.get("product_hunt", 0)
        lines.append(f"  - Product Hunt (graphics/video/3D): collected={c_ph}, kept={k_ph}")

    lines.append("\n[GitHub]")
    lines.append(f"  - New projects for designers: collected={collected_by_type.get('github', 0)}, kept={kept_by_type.get('github', 0)}")

    lines.append("\n[Totals by Source Type]")
    for stype in ("rss", "google_news", "youtube", "youtube_search", "social_sizes", "product_hunt", "github", "reddit"):
        c = collected_by_type.get(stype, 0)
        k = kept_by_type.get(stype, 0)
        if c > 0 or stype in ("rss", "google_news", "youtube", "youtube_search", "social_sizes", "product_hunt", "github"):
            lines.append(f"  - {stype}: collected={c}, kept={k}")

    lines.append("\n[Overall]")
    lines.append(f"  Sources OK:         {stats.sources_ok}/{stats.sources_total} ({stats.format_breakdown() or 'none'})")
    lines.append(f"  Total collected:    {filter_report['total']}")
    lines.append(f"  Dropped sponsored:  {filter_report['sponsored_dropped']}")
    lines.append(f"  Dropped score < {RELEVANCE_MIN_SCORE}:  {filter_report['low_score_dropped']}")
    lines.append(f"  Trimmed (> {MAX_ITEMS_PER_SOURCE_AFTER_FILTER}/src):  {filter_report.get('capped_dropped', 0)}")
    lines.append(f"  Topics from past issues: {filter_report.get('covered', 0)}")
    lines.append(f"  Kept (final):       {filter_report['kept']}")
    lines.append("=" * 72 + "\n")

    print("\n".join(lines), flush=True)


def get_recent_run_timestamp(now_utc: datetime, force_run: bool) -> str | None:
    """Return last run ISO timestamp if published less than MIN_HOURS_BETWEEN_RUNS hours ago and not forced."""
    if force_run or not LAST_RUN_PATH.exists():
        return None
    try:
        raw = LAST_RUN_PATH.read_text(encoding="utf-8").strip()
    except OSError as exc:
        logger.warning("Could not read %s: %s", LAST_RUN_PATH, exc)
        return None
    if not raw:
        return None
    try:
        last_dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if last_dt.tzinfo is None:
            last_dt = last_dt.replace(tzinfo=timezone.utc)
    except ValueError as exc:
        logger.warning("Invalid ISO timestamp in %s (%r): %s", LAST_RUN_PATH, raw, exc)
        return None

    if now_utc - last_dt < timedelta(hours=MIN_HOURS_BETWEEN_RUNS):
        return raw
    return None


def record_last_run(published_at: datetime | None = None) -> None:
    """Persist the timestamp of the last successful Telegram publication in ISO format."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    ts = (published_at or datetime.now(timezone.utc)).isoformat(timespec="seconds")
    LAST_RUN_PATH.write_text(ts + "\n", encoding="utf-8")
    logger.info("Recorded last successful run timestamp in %s: %s", LAST_RUN_PATH, ts)


def forget_previous_owner(repository: str) -> bool:
    """Forget the last run and the past issues if the project was copied to another repository (see data/owner.txt).

    Without this, a fresh copy could skip its first issue because the original published one recently.
    """
    repo = (repository or "").strip()
    if not repo:
        return False
    lines = OWNER_PATH.read_text(encoding="utf-8").split() if OWNER_PATH.exists() else []
    previous = lines[0] if lines else ""
    if previous.lower() == repo.lower():
        return False
    if previous:
        LAST_RUN_PATH.unlink(missing_ok=True)
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    # The date tells load_past_issues() to ignore the issues of the previous owner.
    started = f"{datetime.now(timezone.utc):%Y-%m-%d}\n" if previous else ""
    OWNER_PATH.write_text(f"{repo}\n{started}", encoding="utf-8")
    return bool(previous)


def main(argv: list[str] | None = None) -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    args = parse_args(argv)
    load_dotenv(BASE_DIR / ".env")

    global PROJECT_GOAL
    try:
        settings = load_active_settings()
    except SettingsError as exc:
        logger.error("%s", exc)
        sys.exit(1)
    set_language(settings["language"])
    PROJECT_GOAL = build_project_goal(settings)

    if forget_previous_owner(os.getenv("GITHUB_REPOSITORY", "")):
        logger.info("This is a fresh copy of the project: ignoring the previous owner's last run and issues.")

    now_utc = datetime.now(timezone.utc)
    force_run = os.getenv("FORCE_RUN", "").strip() == "1"
    if not args.dry_run:
        recent_ts = get_recent_run_timestamp(now_utc, force_run=force_run)
        if recent_ts is not None:
            logger.info("An issue was already published at %s; skipping this run.", recent_ts)
            return

    gemini_api_key = os.getenv("GEMINI_API_KEY", "").strip()
    gemini_model = os.getenv("GEMINI_MODEL", "gemini-3.8-flash").strip() or "gemini-3.8-flash"
    telegram_bot_token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    telegram_chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    telegraph_access_token = os.getenv("TELEGRAPH_ACCESS_TOKEN", "").strip()
    youtube_api_key = os.getenv("YOUTUBE_API_KEY", "").strip()
    producthunt_token = os.getenv("PRODUCTHUNT_TOKEN", "").strip()
    days_back = int(os.getenv("DAYS_BACK", "7").strip() or "7")

    required_vars = [("GEMINI_API_KEY", gemini_api_key)]
    if not args.dry_run:
        required_vars.extend(
            [
                ("TELEGRAM_BOT_TOKEN", telegram_bot_token),
                ("TELEGRAM_CHAT_ID", telegram_chat_id),
            ]
        )

    missing = [name for name, val in required_vars if not val]
    if missing:
        logger.error("Missing required environment variables: %s", ", ".join(missing))
        sys.exit(1)

    if not SOURCES_PATH.exists():
        logger.error("Sources config not found: %s", SOURCES_PATH)
        sys.exit(1)

    sources = json.loads(SOURCES_PATH.read_text(encoding="utf-8"))
    cutoff_dt = now_utc - timedelta(days=days_back)
    iso_year, iso_week, _ = now_utc.isocalendar()
    week_label = f"{iso_year}-W{iso_week:02d}"

    logger.info(
        "Starting Design Trends Radar%s for %s (looking back %d days since %s)",
        " [DRY-RUN]" if args.dry_run else "",
        week_label,
        days_back,
        cutoff_dt.strftime("%Y-%m-%d"),
    )

    stats = CollectionStats()
    items: list[ContentItem] = []

    items.extend(collect_rss(sources.get("rss", []), cutoff_dt, stats))
    items.extend(collect_google_news(sources.get("news_queries", []), cutoff_dt, days_back, stats))
    items.extend(collect_youtube(sources.get("youtube", []), cutoff_dt, stats))
    items.extend(collect_youtube_search(sources.get("youtube_search", []), cutoff_dt, youtube_api_key, stats))
    items.extend(collect_social_sizes(stats, save_snapshot=not args.dry_run))
    items.extend(collect_product_hunt(cutoff_dt, producthunt_token, stats))
    items.extend(collect_github(sources.get("github_topics", []), now_utc, os.getenv("GITHUB_TOKEN", "").strip(), stats))
    items.extend(collect_reddit(sources.get("reddit", []), cutoff_dt, stats))

    stats.items_count = len(items)
    logger.info(
        "Collection finished: %d items from %d/%d sources (%s)",
        stats.items_count,
        stats.sources_ok,
        stats.sources_total,
        stats.format_breakdown() or "no sources",
    )

    if not items:
        logger.error("No items were collected from any source. Aborting.")
        sys.exit(1)

    past_issues, published_links = load_past_issues()
    items = drop_published_links(items, published_links)

    client = genai.Client(api_key=gemini_api_key)

    # Relevance Filter (drop sponsored + keep Gemini score >= 6)
    filtered_items, filter_report = filter_relevant_items(
        client=client,
        model=gemini_model,
        items=items,
        min_score=RELEVANCE_MIN_SCORE,
        past_issues=past_issues,
    )

    if args.dry_run:
        print_dry_run_report(
            sources=sources,
            items=items,
            filtered_items=filtered_items,
            filter_report=filter_report,
            stats=stats,
            youtube_api_key=youtube_api_key,
            producthunt_token=producthunt_token,
        )
        logger.info("Dry-run finished successfully.")
        return

    if not filtered_items:
        logger.error("No items passed the relevance filter (score >= %d). Aborting.", RELEVANCE_MIN_SCORE)
        sys.exit(1)

    corpus_text, valid_urls, valid_image_urls = build_corpus_prompt(filtered_items)

    # Pass 1: Analytical Dossier
    dossier = run_pass1_dossier(
        client=client,
        model=gemini_model,
        corpus_text=corpus_text,
        valid_urls=valid_urls,
        valid_image_urls=valid_image_urls,
        week_label=week_label,
        days_back=days_back,
        past_issues=past_issues,
    )
    keep_only_fresh_topics(dossier, {item.url for item in filtered_items if item.extra.get("covered")})

    # Multimodal Thumbnail Analysis (top 15-20 YouTube videos)
    thumbnail_analysis = analyze_youtube_thumbnails(
        client=client,
        model=gemini_model,
        items=items,
        week_label=week_label,
    )
    if thumbnail_analysis:
        dossier["thumbnail_analysis"] = thumbnail_analysis
        for thumb_entry in thumbnail_analysis.get("thumbnails", []):
            t_url = (thumb_entry.get("thumbnail_url") or "").strip()
            if t_url:
                valid_image_urls.add(t_url)

    # Pass 2: Full Issue + Teaser + Short Title
    issue = run_pass2_article(
        client=client,
        model=gemini_model,
        dossier=dossier,
        valid_image_urls=valid_image_urls,
        week_label=week_label,
        stats=stats,
        items=items,
    )

    # Archive BEFORE Telegraph so the issue is never lost
    archive_file = save_archive_and_update_index(
        week_label=week_label,
        title=issue["title"],
        teaser=issue["telegram_teaser"],
        article_markdown=issue["article_markdown"],
        stats=stats,
    )
    repository = os.getenv("GITHUB_REPOSITORY", "").strip() or DEFAULT_REPOSITORY
    github_archive_url = f"https://github.com/{repository}/blob/main/archive/{archive_file.name}"

    # Publish to Telegraph (Instant View) with graceful fallback to GitHub archive
    telegraph_url: str | None = None
    try:
        telegraph_url = publish_to_telegraph(
            title=issue["title"],
            article_markdown=issue["article_markdown"],
            access_token=telegraph_access_token,
        )
        attach_telegraph_url_to_archive(archive_file, telegraph_url)
    except Exception as exc:
        logger.warning(
            "Telegraph publication failed (%s); sending Telegram digest with GitHub archive link (%s) instead.",
            exc,
            github_archive_url,
        )

    # Send Telegram Digest
    send_telegram_digest(
        bot_token=telegram_bot_token,
        chat_id=telegram_chat_id,
        week_label=week_label,
        title=issue["title"],
        teaser=issue["telegram_teaser"],
        stats=stats,
        telegraph_url=telegraph_url,
        fallback_url=github_archive_url,
    )

    # Record successful publication timestamp for duplicate-run protection
    record_last_run()

    logger.info("Design Trends Radar finished successfully for %s!", week_label)


if __name__ == "__main__":
    main()
