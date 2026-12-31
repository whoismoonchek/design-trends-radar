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
        self.assertIn("«Miniatury i YouTube»", result)
        self.assertIn("OUTPUT LANGUAGE: Polish", result)

    def test_telegram_message_is_translated(self) -> None:
        set_language("en")
        with mock.patch.object(digest.requests, "post") as post:
            post.return_value.status_code = 200
            digest.send_telegram_digest("t", "1", "2026-W52", "Title", "Teaser", digest.CollectionStats(), "https://x.y")
        self.assertNotRegex(post.call_args.kwargs["json"]["text"], r"[А-Яа-я]")

    def test_telegram_errors_never_show_the_token(self) -> None:
        for outcome in ({"return_value": mock.Mock(status_code=400)}, {"side_effect": digest.requests.ConnectionError("bot123:SECRET")}):
            with mock.patch.object(digest.requests, "post", **outcome), mock.patch.object(digest.time, "sleep"):
                with self.assertRaises(RuntimeError) as ctx:
                    digest.send_telegram_digest("123:SECRET", "1", "W", "T", "T", digest.CollectionStats(), "https://x.y")
            self.assertNotIn("SECRET", str(ctx.exception))
            self.assertTrue(ctx.exception.__cause__ is None)

    def test_telegram_is_asked_again_after_a_temporary_failure(self) -> None:
        def send(*answers: object) -> int:
            with mock.patch.object(digest.requests, "post", side_effect=answers) as post, mock.patch.object(digest.time, "sleep"):
                digest.send_telegram_digest("t", "1", "W", "T", "T", digest.CollectionStats(), "https://x.y")
            return post.call_count

        ok, busy, wrong_chat = (mock.Mock(status_code=code) for code in (200, 502, 400))
        self.assertEqual(send(ok), 1)
        self.assertEqual(send(digest.requests.ConnectionError("x"), busy, ok), 3)
        with self.assertRaisesRegex(RuntimeError, "HTTP 400"):
            send(wrong_chat, ok)
        with self.assertRaisesRegex(RuntimeError, "HTTP 502"):
            send(*[busy] * 5, ok)

    def test_copy_forgets_previous_owner(self) -> None:
        digest.DATA_DIR.mkdir()
        digest.OWNER_PATH.write_text("someone/radar\n", encoding="utf-8")
        digest.LAST_RUN_PATH.write_text("2026-12-20T00:00:00+00:00\n", encoding="utf-8")
        self.assertFalse(digest.forget_previous_owner("someone/radar"))
        self.assertTrue(digest.LAST_RUN_PATH.exists())
        digest.ARCHIVE_DIR.mkdir()
        old = "# Old\n\n- **Issue:** W1\n- **Published:** 2026-12-20 (UTC)\n\n[a](https://a.com/1)"
        (digest.ARCHIVE_DIR / "2026-W51.md").write_text(old, encoding="utf-8")
        self.assertTrue(digest.load_past_issues()[1])
        self.assertTrue(digest.forget_previous_owner("newbie/radar"))
        self.assertFalse(digest.LAST_RUN_PATH.exists())
        self.assertEqual(digest.load_past_issues(), ("", set()))
        self.assertFalse(digest.forget_previous_owner("newbie/radar"))
        self._save("2026-W60")
        self.assertIn("Title 2026-W60", digest.load_past_issues()[0])

    @staticmethod
    def _item(url: str, title: str = "T", **extra: object) -> digest.ContentItem:
        return digest.ContentItem("rss", "Site", title, url, "2026-12-30", "text", extra=dict(extra))

    def test_past_issues_are_read_without_links_and_pictures(self) -> None:
        digest.ARCHIVE_DIR.mkdir()
        for day in range(20, 26):
            (digest.ARCHIVE_DIR / f"issue-{day}.md").write_text(
                f"# Title {day}\n\n- **Выпуск:** x\n- **Дата публикации:** 2026-12-{day} (UTC)\n\n"
                f"![pic](https://i.com/{day}.png)\nStory [site](https://www.s.com/{day}/?utm_source=x)\n\n### Ссылки\n\n- tail",
                encoding="utf-8",
            )
        text, links = digest.load_past_issues()
        self.assertEqual(text.count("ПРОШЛЫЙ ВЫПУСК ОТ"), digest.RECENT_ISSUES_LIMIT)
        self.assertLess(text.index("Title 22"), text.index("Title 25"))
        self.assertNotIn("Title 21", text)
        for rubbish in ("http", "tail", "pic", "Выпуск:**"):
            self.assertNotIn(rubbish, text)
        self.assertEqual(len(links), 6)
        items = [self._item("https://s.com/20"), self._item("https://s.com/new")]
        self.assertEqual([i.url for i in digest.drop_published_links(items, links)], ["https://s.com/new"])

    def test_same_video_is_recognised_by_any_link(self) -> None:
        links = {"https://youtu.be/1-XR9hAubyY", "https://www.youtube.com/watch?v=1-XR9hAubyY&t=5", "https://youtube.com/shorts/1-XR9hAubyY"}
        self.assertEqual(len({digest._link_key(x) for x in links}), 1)

    def test_repeats_do_not_take_the_place_of_fresh_topics(self) -> None:
        items = [self._item(f"https://s.com/{n}", f"T{n}") for n in range(1, 8)]
        ratings = [{"id": n, "score": 10 if n < 5 else 7, "covered": n < 5} for n in range(1, 8)]
        with mock.patch.object(digest, "generate_json_with_retry", return_value={"ratings": ratings}) as call:
            kept, report = digest.filter_relevant_items(mock.Mock(), "m", items, past_issues="OLD STORY")
        self.assertIn("OLD STORY", call.call_args.kwargs["contents"])
        self.assertEqual([i.title for i in kept[:3]], ["T5", "T6", "T7"])
        self.assertTrue(all(i.extra["covered"] for i in kept[3:]))
        self.assertEqual(report["covered"], 4)
        self.assertEqual(digest.build_corpus_prompt(kept)[0].count("Already covered: YES"), 4)

    def test_repeated_topics_leave_every_section_except_updates(self) -> None:
        old, new = "https://s.com/old", "https://s.com/new"
        dossier = {
            "main_news": [{"headline": "a", "urls": [old]}, {"headline": "b", "urls": [old, new]}],
            "ai_tools": [{"tool": "a", "url": old}, {"tool": "b", "url": new}],
            "interview_case": {"title": "x", "url": old},
            "verified_images": [{"image_url": "i", "source_url": old}],
            "past_updates": [{"topic": "a", "whats_new": "now free", "url": old}, {"topic": "b", "whats_new": "", "url": old}],
        }
        digest.keep_only_fresh_topics(dossier, {old})
        self.assertEqual([x["headline"] for x in dossier["main_news"]], ["b"])
        self.assertEqual([x["tool"] for x in dossier["ai_tools"]], ["b"])
        self.assertEqual((dossier["interview_case"], dossier["verified_images"]), ({}, []))
        self.assertEqual([x["topic"] for x in dossier["past_updates"]], ["a"])

    def test_github_projects(self) -> None:
        repo = {"html_url": "https://github.com/a/font", "name": "font", "description": "Free font", "stargazers_count": 40,
                "license": None, "topics": ["fonts"], "created_at": "2026-12-01T00:00:00Z", "homepage": ""}
        bigger = {**repo, "html_url": "https://github.com/a/icons", "stargazers_count": 90, "license": {"spdx_id": "MIT"}}
        stats, now = digest.CollectionStats(), digest.datetime.now(digest.timezone.utc)
        with mock.patch.object(digest.requests, "get") as get:
            get.return_value.status_code = 200
            get.return_value.json.return_value = {"items": [repo, bigger, {**repo, "description": None, "html_url": "https://github.com/a/x"}]}
            items = digest.collect_github(["fonts", "icons"], now, "", stats)
            self.assertNotIn("Authorization", get.call_args.kwargs["headers"])
            get.return_value.status_code = 403
            self.assertEqual(digest.collect_github(["fonts"], now, "t", digest.CollectionStats()), [])
        self.assertEqual([i.url[-5:] for i in items], ["icons", "/font"])
        self.assertIn("Лицензия: не указана", items[1].text)
        self.assertEqual((stats.github_ok, stats.github_total), (2, 2))

    def test_prompts_know_every_section(self) -> None:
        source = Path(digest.__file__).read_text(encoding="utf-8")
        for section in SECTIONS:
            self.assertIn(f"`### {section['ru']}`", source)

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
