"""Простые настройки из settings.json: язык выпуска и для кого он пишется.

Источники новостей лежат отдельно, в sources.json.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from i18n import DEFAULT_LANGUAGE, LANGUAGES

SETTINGS_PATH = Path(__file__).resolve().parent / "settings.json"
DEFAULT_READER = "junior graphic designer: YouTube thumbnails, social media covers and banners, ad creatives."


class SettingsError(ValueError):
    """Понятная человеку ошибка в settings.json."""


def load_settings(path: Path = SETTINGS_PATH) -> dict[str, Any]:
    """Читает settings.json и проверяет язык. Если файла нет — берёт значения по умолчанию."""
    if not path.exists():
        return {"language": DEFAULT_LANGUAGE}
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as exc:
        raise SettingsError(
            f"settings.json has a typo near line {exc.lineno}: check commas and quotes ({exc.msg})."
        ) from exc
    if not isinstance(data, dict):
        raise SettingsError("settings.json must start with { and end with }.")
    language = str(data.get("language") or DEFAULT_LANGUAGE).strip().lower()
    if language not in LANGUAGES:
        raise SettingsError(f'settings.json: "language" must be one of: {", ".join(LANGUAGES)}.')
    data["language"] = language
    return data


def build_project_goal(settings: dict[str, Any]) -> str:
    """Собирает описание читателя, по которому Gemini отбирает новости и пишет выпуск."""
    goal = f"Читатель — {str(settings.get('reader') or DEFAULT_READER).strip()}"
    not_interested = str(settings.get("not_interested") or "").strip()
    return f"{goal}\nНЕ интересно: {not_interested}" if not_interested else goal
