"""Setup check: tells in plain words whether the bot is ready to run.

GitHub: Actions → "Check my setup" → Run workflow.   Computer: python check.py
It sends one hello message to Telegram and never spends the daily AI limit.
This file is the same in every Design Radar project, only the constants on top differ.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import requests
from dotenv import load_dotenv

from settings import SettingsError, find_settings, load_active_settings

PROJECT = "Design Trends Radar"
# Optional keys: the bot works without them, just with fewer sources.
OPTIONAL_KEYS: dict[str, str] = {
    "YOUTUBE_API_KEY": "adds the week's most watched videos and their thumbnails",
    "PRODUCTHUNT_TOKEN": "adds new design tools from Product Hunt",
    "TELEGRAPH_ACCESS_TOKEN": "keeps all issues under one Telegraph account",
}
# The bot needs at least one key from this group (leave it empty if there is no such rule).
SOURCE_KEYS: tuple[str, ...] = ()

TIMEOUT = 20
HELLO = {
    "en": "👋 Hi! {project} is connected. The next message will be a real one.",
    "ru": "👋 Привет! {project} подключён. Следующее сообщение будет уже настоящим.",
    "uk": "👋 Привіт! {project} підключено. Наступне повідомлення буде вже справжнім.",
    "pl": "👋 Cześć! {project} jest połączony. Następna wiadomość będzie już prawdziwa.",
}

# Problems are described without the raw error text: it may contain your secret token.
Result = tuple[str, str, str]  # (icon, what, comment)


def _get_json(method: str, url: str, **kwargs) -> tuple[int, dict]:
    try:
        resp = requests.request(method, url, timeout=TIMEOUT, **kwargs)
    except requests.RequestException:
        return 0, {}
    try:
        data = resp.json()
    except ValueError:
        data = {}
    return resp.status_code, data if isinstance(data, dict) else {}


def check_gemini(key: str) -> Result:
    if not key:
        return "❌", "GEMINI_API_KEY", "missing. Get one at aistudio.google.com/apikey and add it to Secrets."
    # The list of models is free: it doesn't count towards the daily limit.
    status, _ = _get_json(
        "GET", "https://generativelanguage.googleapis.com/v1beta/models?pageSize=1", headers={"x-goog-api-key": key}
    )
    if status == 200:
        return "✅", "GEMINI_API_KEY", "works"
    if status in (400, 401, 403):
        return "❌", "GEMINI_API_KEY", "Google doesn't accept this key. Copy it again, without spaces."
    return "⚠️", "GEMINI_API_KEY", "Google didn't answer. Try the check again in a few minutes."


def check_telegram(token: str, chat_id: str, language: str) -> list[Result]:
    if not token:
        return [("❌", "TELEGRAM_BOT_TOKEN", "missing. Create a bot with @BotFather and copy its token.")]
    api = f"https://api.telegram.org/bot{token}"
    status, _ = _get_json("GET", f"{api}/getMe")
    if status in (401, 404):
        return [("❌", "TELEGRAM_BOT_TOKEN", "Telegram doesn't know this token. Copy it again from @BotFather.")]
    if status != 200:
        return [("⚠️", "TELEGRAM_BOT_TOKEN", "Telegram didn't answer. Try the check again in a few minutes.")]
    results: list[Result] = [("✅", "TELEGRAM_BOT_TOKEN", "works")]

    if not chat_id:
        return [*results, ("❌", "TELEGRAM_CHAT_ID", "missing. The README shows how to find it.")]
    text = HELLO.get(language, HELLO["en"]).format(project=PROJECT)
    status, _ = _get_json("POST", f"{api}/sendMessage", json={"chat_id": chat_id, "text": text})
    if status == 200:
        comment = "works, check Telegram: there is a hello message"
        return [*results, ("✅", "TELEGRAM_CHAT_ID", comment)]
    if status == 403:
        return [*results, ("❌", "TELEGRAM_CHAT_ID", "the bot can't write to you. Open your bot and press Start.")]
    if status == 400:
        comment = "chat not found. Open your bot, press Start, then check that the number is right."
        return [*results, ("❌", "TELEGRAM_CHAT_ID", comment)]
    return [*results, ("⚠️", "TELEGRAM_CHAT_ID", "Telegram didn't answer. Try the check again in a few minutes.")]


def run_checks() -> list[Result]:
    def env(name: str) -> str:
        return os.getenv(name, "").strip()

    language = "en"
    results: list[Result] = []
    try:
        language = load_active_settings().get("language", "en")
        results.append(("✅", "Your settings", f"look good ({find_settings()[1]})"))
    except SettingsError as exc:
        results.append(("❌", "Your settings", str(exc)))

    results.append(check_gemini(env("GEMINI_API_KEY")))
    results.extend(check_telegram(env("TELEGRAM_BOT_TOKEN"), env("TELEGRAM_CHAT_ID"), language))
    for key, purpose in OPTIONAL_KEYS.items():
        if env(key):
            results.append(("✅", key, "added"))
        else:
            results.append(("➖", key, f"not added, that's fine. It {purpose}."))
    if SOURCE_KEYS and not any(env(key) for key in SOURCE_KEYS):
        results.append(("❌", "Sources", f"none added, so there is nowhere to search. Start with {SOURCE_KEYS[0]}."))
    return results


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    load_dotenv(Path(__file__).resolve().parent / ".env")

    results = run_checks()
    ready = all(icon in ("✅", "➖") for icon, _, _ in results)
    verdict = f"🎉 {PROJECT} is ready to run." if ready else "Almost there: fix the lines marked ❌ or ⚠️ and run the check again."

    for icon, what, comment in results:
        print(f"{icon} {what}: {comment}")
    print(f"\n{verdict}")

    summary_path = os.getenv("GITHUB_STEP_SUMMARY")
    if summary_path:
        rows = "\n".join(f"| {icon} | `{what}` | {comment} |" for icon, what, comment in results)
        with open(summary_path, "a", encoding="utf-8") as fh:
            fh.write(f"## {verdict}\n\n| | What | Result |\n|---|---|---|\n{rows}\n")
    return 0 if ready else 1


if __name__ == "__main__":
    sys.exit(main())
