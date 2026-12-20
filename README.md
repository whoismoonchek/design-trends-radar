# Design Trends Radar

An automated weekly Deep Research bot in Python built for junior graphic & digital designers preparing for the job market — focused on YouTube thumbnails, social media covers and banners, ad creatives, e-commerce graphics, Adobe (Photoshop, Illustrator, InDesign, After Effects, Premiere), Figma, Canva, AI design tools (Midjourney, Firefly, Nano Banana), and 3D (Blender).

## What It Does

Every Sunday (or on manual trigger), **Design Trends Radar**:
1. **Collects fresh materials** from the last `DAYS_BACK` days:
   - **RSS feeds** (`sources.json` → `rss`): full-text extraction via `trafilatura` with RSS summary fallback and automatic sponsored/advertorial filtering.
   - **Google News RSS** (`sources.json` → `news_queries`): up to 5 items per query, redirect URL decoding via `googlenewsdecoder` (with RSS metadata fallback), and title deduplication.
   - **YouTube channels** (`sources.json` → `youtube`): `@handle` resolution, Atom RSS feeds, view stats, and video transcripts via `youtube-transcript-api`.
   - **YouTube Data API v3 Search** (`sources.json` → `youtube_search`, optional via `YOUTUBE_API_KEY`): top weekly videos by view count (up to 5 search calls), pulling metadata, view counts, and `maxres`/`high` thumbnails.
   - **Social Media Image Sizes Diff** (CropDen JSON over HTTP): saves a snapshot to `data/social_sizes.json` and adds a corpus alert whenever platform dimensions or safe zones change.
   - **Product Hunt API v2** (optional via `PRODUCTHUNT_TOKEN`): top weekly launches across `design`, `artificial-intelligence`, and `productivity`, filtered to graphics, video, and 3D tools.
2. **Filters relevance with Gemini**: drops sponsored content immediately, then scores every item from 1 to 10 against the junior graphic designer reader profile, passing only `6+` items to Pass 1.
3. **Runs multimodal & two-pass Gemini synthesis** (`google-genai`):
   - **Pass 1 (Research Dossier):** Synthesizes news, platform/tool updates, AI tools, motion & 3D insights, an interview discussion case, portfolio exercises, verified URLs, and images — distinguishing single-author opinions from multi-source trends.
   - **Thumbnail Vision Analysis:** Downloads the 15–20 most-viewed YouTube thumbnails and sends them to Gemini as images (`types.Part.from_bytes`) to break down composition, faces/emotions, text styling, color, background, and feed standout factors.
   - **Pass 2 (Sunday Issue):** Writes a practical Russian issue structured into up to 10 focused sections (omitting any section with no real data), embeds 2–3 analyzed thumbnails, and generates a short title and Telegram teaser (`<= 900` chars).
4. **Archives & Publishes Safely**: saves the full issue to `archive/YYYY-WXX.md` and updates `README.md` *before* calling Telegraph so an issue is never lost. Publishes Markdown to **Telegraph** (retried up to 4 times with 10/30/60s pauses and a 30s timeout) and sends the teaser, stats, and Instant View link to **Telegram**. If Telegraph fails, the bot does not abort — it still sends the teaser to Telegram with a direct link to the archive file on GitHub. After delivery, records the timestamp in `data/last_run.txt` to prevent duplicate runs within 72 hours.

## Pipeline Architecture

```mermaid
flowchart TD
    A["sources.json + CropDen + Product Hunt"] --> B["Collectors<br/>RSS + Google News + YouTube + YouTube API + Social Sizes + PH"]
    B --> C["Relevance Filter<br/>Drop sponsored + Gemini 1-10 score (keep 6+)"]
    C --> D["Gemini Pass 1<br/>Structured Research Dossier"]
    B --> E["Gemini Thumbnail Vision<br/>15-20 top-viewed thumbnails via Part.from_bytes"]
    D --> F["Gemini Pass 2<br/>10-Section Issue + Title + Telegram Teaser"]
    E --> F
    F --> H["Archive & README First<br/>archive/YYYY-WXX.md + README.md"]
    H --> G["Telegraph API (4 retries, 30s timeout)<br/>Instant View or GitHub Archive Fallback"]
    G --> I["Telegram Bot API<br/>Teaser + Stats + Telegraph / GitHub Link"]
    I --> J["GitHub Actions (cron-job.org primary, GH cron backup)<br/>Commit archive/, data/last_run.txt & README.md"]
```

## Tech Stack

- **Language:** Python 3.11+
- **LLM & Vision:** `google-genai` (Gemini `gemini-3.8-flash` / configurable via `GEMINI_MODEL`)
- **Content Collection:** `feedparser`, `trafilatura`, `googlenewsdecoder`, `youtube-transcript-api`, `requests`
- **Data & APIs:** YouTube Data API v3, CropDen Social Media Image Sizes JSON, Product Hunt GraphQL API v2
- **Publishing & Delivery:** Telegraph API (`api.telegra.ph`), Telegram Bot API (`parse_mode="HTML"`)
- **Automation:** `python-dotenv`, GitHub Actions (`.github/workflows/weekly_digest.yml`)

## How to Run

### Local Run

1. Clone the repository and create a virtual environment:
   ```bash
   git clone https://github.com/whoismoonchek/design-trends-radar.git
   cd design-trends-radar
   python -m venv .venv
   ```
2. Activate the virtual environment and install pinned dependencies:
   ```powershell
   # Windows PowerShell
   .\.venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   ```
   ```bash
   # macOS / Linux
   source .venv/bin/activate
   pip install -r requirements.txt
   ```
3. Copy `.env.example` to `.env` and fill in your credentials:
   - `GEMINI_API_KEY` — Google Gemini API key (required)
   - `GEMINI_MODEL` — Gemini model name (e.g. `gemini-3.8-flash`)
   - `TELEGRAM_BOT_TOKEN` — Telegram bot token from `@BotFather` (required for full run)
   - `TELEGRAM_CHAT_ID` — Target chat or channel ID (required for full run)
   - `TELEGRAPH_ACCESS_TOKEN` — Optional (auto-created if left empty)
   - `YOUTUBE_API_KEY` — Optional YouTube Data API v3 key (skips `youtube_search` if omitted)
   - `PRODUCTHUNT_TOKEN` — Optional Product Hunt API v2 bearer token (skips Product Hunt if omitted)
   - `DAYS_BACK` — Lookback window in days (default: `7`)
4. Run the full pipeline or test collection + relevance filtering with `--dry-run`:
   ```bash
   # Full run (collect -> filter -> Pass 1 & Vision -> Pass 2 -> Telegraph/Telegram/Archive)
   python digest.py

   # Dry run (collect + relevance filter report only; no Pass 1/2, Telegraph, Telegram, or archive writes)
   python digest.py --dry-run
   ```

### GitHub Actions Automation

- **Primary trigger:** **cron-job.org** calling GitHub's `workflow_dispatch` endpoint on schedule.
- **Backup trigger:** GitHub Actions `schedule` (`cron: '37 17 * * 0'`, Sundays at `17:37 UTC`), kept as a fallback in case the external trigger is missed.
- **Duplicate-run protection:** Before running collectors or Gemini, `digest.py` checks `data/last_run.txt`. If an issue was published less than 72 hours ago, the run exits cleanly (`0`) without duplicate sends — unless triggered manually with `force: true` (`FORCE_RUN=1`). A `concurrency` group (`weekly-digest`) prevents overlapping runs.
- **Telegraph fallback:** `archive/YYYY-WXX.md` and `README.md` are written *before* publishing to Telegraph. If Telegraph fails after 4 retries, the Telegram digest is still delivered with a link to the archive file on GitHub, and the workflow commits `archive/`, `data/`, and `README.md`.

Add these repository secrets under **Settings → Secrets and variables → Actions**:
- `GEMINI_API_KEY`
- `TELEGRAM_BOT_TOKEN`
- `TELEGRAM_CHAT_ID`
- `TELEGRAPH_ACCESS_TOKEN` *(optional)*
- `YOUTUBE_API_KEY` *(optional)*
- `PRODUCTHUNT_TOKEN` *(optional)*
- `GIT_AUTHOR_NAME`
- `GIT_AUTHOR_EMAIL`

---

## О проекте (RU)

Автоматический еженедельный Deep Research бот на Python для начинающего графического дизайнера (junior graphic designer): фокус на YouTube-превью, обложках и баннерах для соцсетей, рекламных креативах, e-commerce графике, пакете Adobe (Photoshop, Illustrator, InDesign, After Effects, Premiere), Figma, Canva, ИИ-инструментах (Midjourney, Firefly, Nano Banana), 3D/Blender и подготовке к собеседованиям.

### Как это работает

1. **Собирает материалы за последние `DAYS_BACK` дней:**
   - **RSS-медиа** из `sources.json` (`trafilatura` + фоллбэк на `summary`, отсев `sponsored`/`partner-content`/`advertorial`/`paid-post`).
   - **Google News RSS** по 17 тематическим запросам (до 5 материалов на запрос, декодирование редиректов через `googlenewsdecoder` с фоллбэком на метаданные RSS, дедупликация по заголовкам).
   - **YouTube-каналы** (Atom RSS + субтитры через `youtube-transcript-api` + просмотры).
   - **YouTube Data API v3** (`youtube_search`, опционально при наличии `YOUTUBE_API_KEY`): топ видео недели по просмотрам (до 5 вызовов `search.list` + `videos.list`).
   - **Размеры соцсетей (CropDen)**: сохраняет снимок в `data/social_sizes.json`, сравнивает с прошлым и при изменениях размеров или безопасных зон добавляет материал в корпус.
   - **Product Hunt API v2** (опционально при наличии `PRODUCTHUNT_TOKEN`): топ запусков недели по темам design / AI / productivity, связанных с графикой, видео и 3D.
2. **Фильтр релевантности (Gemini):** сразу отбрасывает рекламные/спонсорские материалы, затем оценивает оставшиеся от 1 до 10 под профиль junior graphic designer и пропускает в Pass 1 только материалы с оценкой **6+**.
3. **Анализ через Gemini (`google-genai`):**
   - **Проход 1 (досье):** структурирует новости, форматы соцсетей, ИИ-инструменты, обновления софта, motion/3D, кейс для собеседования и упражнения для портфолио; отличает факты и тренды от авторских мнений.
   - **Анализ превью (Vision):** скачивает 15–20 превью самых просматриваемых видео и отправляет в Gemini как изображения (`types.Part.from_bytes`) для разбора композиции, эмоций, текста, цветов и фона.
   - **Проход 2 (выпуск):** собирает воскресный выпуск с разделами (*Главное за неделю*, *Превью и YouTube* с 2–3 картинками, *Соцсети и реклама*, *ИИ для дизайнера*, *Adobe, Figma, Canva*, *Motion и видео*, *3D и Blender*, *Для собеседования*, *Попробуй на этой неделе*, *Ссылки*), пропуская пустые разделы без выдумывания.
4. **Архив и публикация без потерь:** сначала сохраняет выпуск в `archive/YYYY-WXX.md` и обновляет список в `README.md`, затем публикует в **Telegraph** (до 4 попыток с паузами 10/30/60 с и таймаутом 30 с) и отправляет тизер со статистикой в **Telegram**. При сбое Telegraph выпуск не пропадает — он всё равно приходит в Telegram со ссылкой на файл архива на GitHub. После успешной отправки записывает время публикации в `data/last_run.txt`.
5. **Расписание и защита от дублей:** основной запуск настроен через **cron-job.org** (`workflow_dispatch`), а встроенный `cron: '37 17 * * 0'` в GitHub Actions служит запасным. Если с момента последней публикации в `data/last_run.txt` прошло меньше 72 часов, повторный запуск пропускается без вызова сборщиков и Gemini (переопределяется параметром `force` в `workflow_dispatch` или `FORCE_RUN=1`).

### Быстрый старт

1. Скопируйте `.env.example` в `.env` и заполните ключи (`YOUTUBE_API_KEY`, `PRODUCTHUNT_TOKEN` и `TELEGRAPH_ACCESS_TOKEN` — опциональны).
2. Установите зависимости и запустите полный прогон или тестовый режим `--dry-run`:
   ```powershell
   .\.venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   python digest.py --dry-run
   python digest.py
   ```

## Архив выпусков

<!-- ARCHIVE_LIST_START -->
- **[2026-W51-12-20 — Radar W51: выключатель ИИ в Photoshop, Dynamic Thumbnails и Nano Banana 3](archive/2026-W51-12-20.md)** · [Telegraph](https://telegra.ph/Radar-W51-vyklyuchatel-II-v-Photoshop-Dynamic-Thumbnails-i-Nano-Banana-3-12-20) · 2026-12-20
- **[2026-W51 — Dynamic Thumbnails на YouTube, слои в Nano Banana 3 и цвет 2027](archive/2026-W51.md)** · [Telegraph](https://telegra.ph/Dynamic-Thumbnails-na-YouTube-sloi-v-Nano-Banana-3-i-cvet-2027-12-14) · 2026-12-14
- **[2026-W50-12-13 — Headless-дизайн, возвращение тактильного крафта и мультикогортные превью](archive/2026-W50-12-13.md)** · [Telegraph](https://telegra.ph/Headless-dizajn-vozvrashchenie-taktilnogo-krafta-i-multikogortnye-prevyu-12-13) · 2026-12-13
- **[2026-W50 — Конец эпохи одной обложки: динамический YouTube, анти-AI крафт и тактильный дизайн](archive/2026-W50.md)** · [Telegraph](https://telegra.ph/Konec-ehpohi-odnoj-oblozhki-dinamicheskij-YouTube-anti-AI-kraft-i-taktilnyj-dizajn-12-11) · 2026-12-11
<!-- ARCHIVE_LIST_END -->
