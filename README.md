# Design Trends Radar

An automated weekly Deep Research bot in Python built for graphic and digital designers — focused on YouTube thumbnails, covers, banners, social media creatives, visual trends & anti-trends, and updates across Photoshop, Figma, 3D, and AI tools.

## What It Does

Every Sunday (or on manual trigger), **Design Trends Radar**:
1. Collects fresh materials from the last `DAYS_BACK` days defined in `sources.json` (design media RSS feeds with full-text extraction via `trafilatura`, plus YouTube channels resolved by `@handle` with Atom feeds and full video transcripts; a Reddit collector is also built into `digest.py`).
2. Runs a **two-pass Gemini analysis** (`google-genai`):
   - **Pass 1 (Research Dossier):** Synthesizes the week's main shift, 3–5 recurring visual trends, 2–4 anti-trends / audience fatigue signals, practical tool/platform updates, 1–2 LinkedIn discussion cases, 6–10 top links, and up to 4 strictly verified image URLs from the collected sources.
   - **Pass 2 (Deep Sunday Issue):** Writes a 10,000–16,000 character longform Russian issue breaking down visual mechanics and practical application, plus a short title and a <= 900-char Telegram teaser.
3. Converts Markdown to valid **Telegraph** Node objects and publishes the full issue to `telegra.ph` for native Telegram **Instant View**.
4. Sends the teaser, source statistics, and Instant View link to **Telegram**.
5. Archives the full issue to `archive/YYYY-WXX.md` (or `archive/YYYY-WXX-MM-DD.md` if an issue for that week already exists) and prepends a link to the archive list in `README.md`.

## Pipeline Architecture

```mermaid
flowchart TD
    A["sources.json<br/>RSS Feeds + YouTube Channels"] --> B["Collectors<br/>feedparser + trafilatura + youtube-transcript-api"]
    B --> C["Gemini Pass 1<br/>Structured Research Dossier + Verified URLs & Images"]
    C --> D["Gemini Pass 2<br/>Longform Issue + Short Title + Telegram Teaser"]
    D --> E["Telegraph API<br/>Markdown -> Telegraph Nodes (Instant View)"]
    D --> F["Archive & README<br/>archive/YYYY-WXX.md"]
    E --> G["Telegram Bot API<br/>Teaser + Stats + Instant View Link"]
    F --> H["GitHub Actions<br/>Auto-commit & push (Sundays 18:00 UTC)"]
```

## Tech Stack

- **Language:** Python 3.11+
- **LLM & Structured Output:** `google-genai` (Gemini `gemini-3.8-flash` / configurable via `GEMINI_MODEL`)
- **Content Collection:** `feedparser`, `trafilatura`, `youtube-transcript-api`, `requests`
- **Publishing & Delivery:** Telegraph API (`api.telegra.ph`), Telegram Bot API (`parse_mode="HTML"`)
- **Configuration & Automation:** `python-dotenv`, GitHub Actions (`.github/workflows/weekly_digest.yml`)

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
   - `GEMINI_API_KEY` — Google Gemini API key
   - `GEMINI_MODEL` — Gemini model name (e.g. `gemini-3.8-flash`)
   - `TELEGRAM_BOT_TOKEN` — Telegram bot token from `@BotFather`
   - `TELEGRAM_CHAT_ID` — Target chat or channel ID
   - `TELEGRAPH_ACCESS_TOKEN` — Optional (auto-created if left empty)
   - `DAYS_BACK` — Lookback window in days (default: `7`)
4. Run the pipeline:
   ```bash
   python digest.py
   ```

### GitHub Actions Automation

The workflow in `.github/workflows/weekly_digest.yml` runs automatically every Sunday at `18:00 UTC` (`cron: '0 18 * * 0'`) and also supports manual runs via **Actions → Run workflow**.

Add these repository secrets under **Settings → Secrets and variables → Actions**:
- `GEMINI_API_KEY`
- `TELEGRAM_BOT_TOKEN`
- `TELEGRAM_CHAT_ID`
- `TELEGRAPH_ACCESS_TOKEN` *(optional)*
- `GIT_AUTHOR_NAME`
- `GIT_AUTHOR_EMAIL`

---

## О проекте (RU)

Автоматический еженедельный Deep Research бот на Python для графического и digital-дизайнера (фокус: YouTube-превью, обложки, баннеры, соцсети, тренды/антитренды, обновления Photoshop, Figma, 3D и ИИ).

### Как это работает

1. Собирает материалы за последние `DAYS_BACK` дней из `sources.json`:
   - **RSS-медиа** (полный текст через `trafilatura` с фоллбэком на `summary` + картинка).
   - **YouTube-каналы** (резолв `channel_id` по `@handle`, Atom RSS + субтитры через `youtube-transcript-api`).
   - *(Сборщик Reddit сохранён в `digest.py` и при необходимости подключается через `sources.json`.)*
2. Проводит **двухэтапный анализ** через Gemini (`google-genai`):
   - **Проход 1:** составляет исследовательское досье (главный сдвиг недели, 3–5 визуальных трендов, 2–4 антитренда, обновления софта/ИИ/платформ, 1–2 кейса для LinkedIn, 6–10 лучших ссылок и до 4 проверенных Image URL).
   - **Проход 2:** пишет глубокий воскресный выпуск на 10 000–16 000 знаков с разбором механики, тизер для Telegram (до 900 знаков) и заголовок.
3. Публикует выпуск в **Telegraph** (`api.telegra.ph`) в валидных Node-объектах для Instant View.
4. Отправляет тизер, статистику обработанных источников и ссылку в **Telegram**.
5. Сохраняет выпуск в `archive/YYYY-WXX.md` (или `archive/YYYY-WXX-MM-DD.md`, если выпуск за эту неделю уже есть) и добавляет ссылку в список ниже.

### Быстрый старт

1. Заполните ключи в `.env` (по образцу `.env.example`).
2. Активируйте виртуальное окружение и запустите скрипт:
   ```powershell
   .\.venv\Scripts\Activate.ps1
   python digest.py
   ```

## Архив выпусков

<!-- ARCHIVE_LIST_START -->
- **[2026-W50-12-13 — Headless-дизайн, возвращение тактильного крафта и мультикогортные превью](archive/2026-W50-12-13.md)** · [Telegraph](https://telegra.ph/Headless-dizajn-vozvrashchenie-taktilnogo-krafta-i-multikogortnye-prevyu-12-13) · 2026-12-13
- **[2026-W50 — Конец эпохи одной обложки: динамический YouTube, анти-AI крафт и тактильный дизайн](archive/2026-W50.md)** · [Telegraph](https://telegra.ph/Konec-ehpohi-odnoj-oblozhki-dinamicheskij-YouTube-anti-AI-kraft-i-taktilnyj-dizajn-12-11) · 2026-12-11
<!-- ARCHIVE_LIST_END -->
