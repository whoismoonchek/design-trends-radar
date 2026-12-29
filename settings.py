"""Личные настройки: язык выпуска и для кого он пишется.

Где их искать, решает find_settings(): секрет SETTINGS_JSON, settings.local.json или settings.json.
Источники новостей лежат отдельно, в sources.json.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from i18n import DEFAULT_LANGUAGE, LANGUAGES

BASE_DIR = Path(__file__).resolve().parent
SETTINGS_PATH = BASE_DIR / "settings.json"
LOCAL_SETTINGS_PATH = BASE_DIR / "settings.local.json"
SECRET_NAME = "SETTINGS_JSON"
DEFAULT_READER = "junior graphic designer: YouTube thumbnails, social media covers and banners, ad creatives."


class SettingsError(ValueError):
    """Понятная человеку ошибка в настройках. Сами настройки в текст ошибки не попадают: логи видны всем."""


def load_settings(path: Path = SETTINGS_PATH) -> dict[str, Any]:
    """Читает settings.json и проверяет язык. Если файла нет — берёт значения по умолчанию."""
    if not path.exists():
        return {"language": DEFAULT_LANGUAGE}
    return parse_settings(path.read_text(encoding="utf-8-sig"), path.name)


def parse_settings(text: str, name: str) -> dict[str, Any]:
    """Разбирает и проверяет текст настроек. name — откуда они взяты, для сообщений об ошибках."""
    try:
        data = json.loads(text.strip().lstrip("\ufeff"))
    except json.JSONDecodeError as exc:
        raise SettingsError(
            f"{name} has a typo near line {exc.lineno}: check commas and quotes ({exc.msg})."
        ) from exc
    if not isinstance(data, dict):
        raise SettingsError(f"{name} must start with {{ and end with }}.")
    language = str(data.get("language") or DEFAULT_LANGUAGE).strip().lower()
    if language not in LANGUAGES:
        raise SettingsError(f'{name}: "language" must be one of: {", ".join(LANGUAGES)}.')
    data["language"] = language
    for key in ("reader", "not_interested"):
        if key in data and not isinstance(data[key], str):
            raise SettingsError(f'{name}: "{key}" must be text in "quotes".')
    return data


def find_settings() -> tuple[Path | None, str]:
    """Находит личные настройки. Возвращает (файл или None, понятное название места).

    1. Секрет SETTINGS_JSON на GitHub: его не видит никто, даже в открытом репозитории.
    2. settings.local.json на своём компьютере: в Git он не попадает.
    3. settings.json: подходит для закрытой (Private) копии. В исходном проекте там лежит пример.
    """
    if os.getenv(SECRET_NAME, "").strip():
        return None, f"secret {SECRET_NAME}"
    if LOCAL_SETTINGS_PATH.exists():
        return LOCAL_SETTINGS_PATH, LOCAL_SETTINGS_PATH.name
    return SETTINGS_PATH, SETTINGS_PATH.name


def load_active_settings() -> dict[str, Any]:
    """Читает личные настройки и не даёт запустить бота с нетронутым примером."""
    path, name = find_settings()
    data = parse_settings(os.environ[SECRET_NAME], name) if path is None else load_settings(path)
    if data.get("example"):
        raise SettingsError(
            f"{name} still holds the example. Put your own settings there or into the {SECRET_NAME} secret (step 6 in the README)."
        )
    return data


def build_project_goal(settings: dict[str, Any]) -> str:
    """Собирает описание читателя, по которому Gemini отбирает новости и пишет выпуск."""
    goal = f"Читатель — {str(settings.get('reader') or DEFAULT_READER).strip()}"
    not_interested = str(settings.get("not_interested") or "").strip()
    return f"{goal}\nНЕ интересно: {not_interested}" if not_interested else goal
