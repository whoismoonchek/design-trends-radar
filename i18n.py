"""Тексты бота на четырёх языках. Язык выбирается в личных настройках, поле "language".

Инструкции для Gemini в digest.py написаны по-русски. Для других языков localize_prompt()
подставляет названия разделов и просит писать весь выпуск на выбранном языке.
"""

from __future__ import annotations

DEFAULT_LANGUAGE = "ru"

# код -> название языка для Gemini
LANGUAGES: dict[str, str] = {"en": "English", "ru": "Russian", "uk": "Ukrainian", "pl": "Polish"}

# Разделы выпуска: русское название стоит в инструкциях для Gemini, остальные подставляются вместо него.
SECTIONS: list[dict[str, str]] = [
    {"ru": "Главное за неделю", "en": "This week's highlights", "uk": "Головне за тиждень", "pl": "Najważniejsze w tym tygodniu"},
    {"ru": "Графический дизайн", "en": "Graphic design", "uk": "Графічний дизайн", "pl": "Projektowanie graficzne"},
    {"ru": "Превью и YouTube", "en": "Thumbnails and YouTube", "uk": "Прев'ю та YouTube", "pl": "Miniatury i YouTube"},
    {"ru": "Соцсети и реклама", "en": "Social media and ads", "uk": "Соцмережі та реклама", "pl": "Social media i reklama"},
    {"ru": "ИИ для дизайнера", "en": "AI for designers", "uk": "ШІ для дизайнера", "pl": "AI dla projektanta"},
    {"ru": "Adobe, Figma, Canva", "en": "Adobe, Figma, Canva", "uk": "Adobe, Figma, Canva", "pl": "Adobe, Figma, Canva"},
    {"ru": "Motion и видео", "en": "Motion and video", "uk": "Motion і відео", "pl": "Motion i wideo"},
    {"ru": "3D и Blender", "en": "3D and Blender", "uk": "3D і Blender", "pl": "3D i Blender"},
    {"ru": "Бесплатное и полезное", "en": "Free and useful", "uk": "Безкоштовне та корисне", "pl": "Darmowe i przydatne"},
    {"ru": "Что нового в прошлых темах", "en": "Updates on past stories", "uk": "Що нового в минулих темах", "pl": "Co nowego w poprzednich tematach"},
    {"ru": "Для собеседования", "en": "For your next interview", "uk": "Для співбесіди", "pl": "Na rozmowę o pracę"},
    {"ru": "Попробуй на этой неделе", "en": "Try this week", "uk": "Спробуй цього тижня", "pl": "Wypróbuj w tym tygodniu"},
    {"ru": "Ссылки", "en": "Links", "uk": "Посилання", "pl": "Linki"},
]

TEXTS: dict[str, dict[str, str]] = {
    "links": SECTIONS[-1],
    "source": {"en": "source", "ru": "источник", "uk": "джерело", "pl": "źródło"},
    "read_telegraph": {
        "en": "Read the full issue on Telegraph (Instant View)",
        "ru": "Читать полный выпуск в Telegraph (Instant View)",
        "uk": "Читати повний випуск у Telegraph (Instant View)",
        "pl": "Czytaj cały numer w Telegraph (Instant View)",
    },
    "read_github": {
        "en": "Read the full issue in the GitHub archive",
        "ru": "Читать полный выпуск в архиве на GitHub",
        "uk": "Читати повний випуск в архіві на GitHub",
        "pl": "Czytaj cały numer w archiwum na GitHubie",
    },
    "sources_checked": {
        "en": "Sources checked",
        "ru": "Обработано источников",
        "uk": "Опрацьовано джерел",
        "pl": "Sprawdzone źródła",
    },
    "items": {"en": "items", "ru": "материалов", "uk": "матеріалів", "pl": "materiały"},
    "issue": {"en": "Issue", "ru": "Выпуск", "uk": "Випуск", "pl": "Numer"},
    "published": {"en": "Published", "ru": "Дата публикации", "uk": "Дата публікації", "pl": "Data publikacji"},
    "teaser": {"en": "In short", "ru": "Короткий тизер", "uk": "Коротко", "pl": "W skrócie"},
    "archive_title": {
        "en": "All issues",
        "ru": "Архив выпусков",
        "uk": "Архів випусків",
        "pl": "Archiwum numerów",
    },
}

_current_language = DEFAULT_LANGUAGE


def set_language(code: str | None) -> None:
    """Включает язык выпуска (en, ru, uk, pl)."""
    global _current_language
    _current_language = code if code in LANGUAGES else DEFAULT_LANGUAGE


def t(key: str) -> str:
    """Возвращает текст на выбранном языке."""
    return TEXTS[key][_current_language]


def localize_prompt(prompt: str) -> str:
    """Приспосабливает русскую инструкцию для Gemini к выбранному языку. Для русского ничего не меняет."""
    if _current_language == DEFAULT_LANGUAGE:
        return prompt
    for section in SECTIONS:
        prompt = prompt.replace(f"### {section['ru']}`", f"### {section[_current_language]}`")
        prompt = prompt.replace(f"«{section['ru']}»", f"«{section[_current_language]}»")
    name = LANGUAGES[_current_language]
    prompt = prompt.replace("на русском языке", f"на языке: {name}")
    return (
        f"{prompt}\n\nOUTPUT LANGUAGE: {name}. The instructions above are in Russian, but every human-readable "
        f"value you return (titles, summaries, captions, the article itself) must be written in natural {name}. "
        "Copy URLs and JSON field names exactly as given.\n"
    )
