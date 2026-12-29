"""Offline tests (no API calls): settings, languages, archive list and clean start for copies."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import digest
from i18n import DEFAULT_LANGUAGE, LANGUAGES, SECTIONS, TEXTS, localize_prompt, set_language, t
import settings as settings_module
from settings import SettingsError, build_project_goal, load_active_settings, load_settings


class OfflineTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(set_language, DEFAULT_LANGUAGE)
        self.dir = Path(tmp.name)
        for name, value in (
            ("ARCHIVE_DIR", self.dir / "archive"),
            ("ARCHIVE_INDEX_PATH", self.dir / "archive" / "README.md"),
            ("DATA_DIR", self.dir / "data"),
            ("OWNER_PATH", self.dir / "data" / "owner.txt"),
            ("LAST_RUN_PATH", self.dir / "data" / "last_run.txt"),
        ):
            patcher = mock.patch.object(digest, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def _save(self, week: str) -> Path:
        return digest.save_archive_and_update_index(week, f"Title {week}", "Teaser", "Text", digest.CollectionStats())

    def test_everything_is_translated(self) -> None:
        for entry in [*TEXTS.values(), *SECTIONS]:
            self.assertEqual(set(entry), set(LANGUAGES))

    def test_archive_list_newest_first_with_telegraph_link(self) -> None:
        for lang in LANGUAGES:
            set_language(lang)
            self._save(f"2026-W51-{lang}")
            newest = self._save(f"2026-W52-{lang}")
            digest.attach_telegraph_url_to_archive(newest, "https://telegra.ph/x")
            self.assertIn("**Telegraph:** https://telegra.ph/x", newest.read_text(encoding="utf-8"))
            lines = [x for x in digest.ARCHIVE_INDEX_PATH.read_text(encoding="utf-8").splitlines() if x.startswith("- ")]
            self.assertIn(f"({newest.name})", lines[0])
            self.assertIn("[Telegraph](https://telegra.ph/x)", lines[0])
            self.assertNotIn("Telegraph", lines[1])

    def test_links_section_follows_language(self) -> None:
        set_language("en")
        body = "Text [Figma](https://figma.com/a).\n\n### Links\n\n- old"
        result = digest.append_links_section(body, [])
        self.assertEqual(result.count("### Links"), 1)
        self.assertNotIn("- old", result)
        self.assertIn("figma.com/a) — figma.com", result)

    def test_prompt_localisation(self) -> None:
        prompt = "Пиши на русском языке. 1. `### Главное за неделю` — новости. Раздел «Превью и YouTube»."
        self.assertEqual(localize_prompt(prompt), prompt)
        set_language("pl")
        result = localize_prompt(prompt)
        self.assertIn(f"`### {SECTIONS[0]['pl']}`", result)
        self.assertIn(f"«{SECTIONS[1]['pl']}»", result)
        self.assertIn("OUTPUT LANGUAGE: Polish", result)

    def test_telegram_message_is_translated(self) -> None:
        set_language("en")
        with mock.patch.object(digest.requests, "post") as post:
            post.return_value.status_code = 200
            digest.send_telegram_digest("t", "1", "2026-W52", "Title", "Teaser", digest.CollectionStats(), "https://x.y")
        self.assertNotRegex(post.call_args.kwargs["json"]["text"], r"[А-Яа-я]")

    def test_telegram_errors_never_show_the_token(self) -> None:
        for outcome in ({"return_value": mock.Mock(status_code=400)}, {"side_effect": digest.requests.ConnectionError("bot123:SECRET")}):
            with mock.patch.object(digest.requests, "post", **outcome):
                with self.assertRaises(RuntimeError) as ctx:
                    digest.send_telegram_digest("123:SECRET", "1", "W", "T", "T", digest.CollectionStats(), "https://x.y")
            self.assertNotIn("SECRET", str(ctx.exception))
            self.assertTrue(ctx.exception.__cause__ is None)

    def test_copy_forgets_previous_owner(self) -> None:
        digest.DATA_DIR.mkdir()
        digest.OWNER_PATH.write_text("someone/radar\n", encoding="utf-8")
        digest.LAST_RUN_PATH.write_text("2026-12-20T00:00:00+00:00\n", encoding="utf-8")
        self.assertFalse(digest.forget_previous_owner("someone/radar"))
        self.assertTrue(digest.LAST_RUN_PATH.exists())
        self.assertTrue(digest.forget_previous_owner("newbie/radar"))
        self.assertFalse(digest.LAST_RUN_PATH.exists())

    def test_settings(self) -> None:
        settings = load_settings()
        self.assertIn(settings["language"], LANGUAGES)
        self.assertTrue(build_project_goal(settings))
        self.assertEqual(t("links"), "Ссылки")
        path = self.dir / "settings.json"
        path.write_text('{\n "language": "en"\n "reader": "x"\n}', encoding="utf-8")
        with self.assertRaisesRegex(SettingsError, "line 3"):
            load_settings(path)

    def test_private_settings_win_and_example_does_not_run(self) -> None:
        public, local = self.dir / "settings.json", self.dir / "settings.local.json"
        public.write_text('{"example": true, "language": "en"}', encoding="utf-8")
        with mock.patch.multiple(settings_module, SETTINGS_PATH=public, LOCAL_SETTINGS_PATH=local):
            with mock.patch.dict("os.environ", {"SETTINGS_JSON": ""}):
                with self.assertRaisesRegex(SettingsError, "still holds the example"):
                    load_active_settings()
                local.write_text('{"language": "uk"}', encoding="utf-8")
                self.assertEqual(load_active_settings()["language"], "uk")
            with mock.patch.dict("os.environ", {"SETTINGS_JSON": '{"language": "pl", "reader": "x"}'}):
                self.assertEqual(load_active_settings()["reader"], "x")
            with mock.patch.dict("os.environ", {"SETTINGS_JSON": '{"reader": "private" "a": 1}'}):
                with self.assertRaises(SettingsError) as ctx:
                    load_active_settings()
                self.assertNotIn("private", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
