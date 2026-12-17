"""Tests for the optimisation batch: vector cache, FTS5 search, compaction, LLM chain."""
import atexit
import hashlib
import json
import os
import shutil
import tempfile
import time
import unittest
from unittest import mock

ROOT = tempfile.mkdtemp(prefix="diary-test-")
# config.py reads paths at import time: point every module at the temp root
os.environ["ASR_ROOT"] = ROOT
os.environ["ASR_CONFIG"] = os.path.join(ROOT, "no-config.json")
atexit.register(shutil.rmtree, ROOT, ignore_errors=True)

import numpy as np

import backup
import config
import export as export_mod
import insights
import junk
import pipeline
import s3backup
import searchindex
import speaker
import store
import voicecache
import web


def _write_day(date, rows):
    config.TRANS.mkdir(parents=True, exist_ok=True)
    path = config.TRANS / (date + ".jsonl")
    with open(path, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    return path


def _row(file, start, end, text, **extra):
    return {"file": file, "start": start, "end": end, "text": text, **extra}


class VoiceCacheTest(unittest.TestCase):
    def test_offsets_are_stable_for_timestamp_spellings(self):
        a = voicecache.offsets("2026-12-14T15:54:04.274", "2026-12-14T15:54:05.000",
                               "20261214-155350.opus")
        b = voicecache.offsets("2026-12-14T15:54:04.274000", "2026-12-14T15:54:05",
                               "20261214-155350.opus")
        self.assertEqual(a, ("20261214-155350.opus", 14274, 15000))
        self.assertEqual(a, b)
        self.assertEqual(voicecache.key_for_seconds("20261214-155350.opus", 14.274, 15.0), a)
        self.assertIsNone(voicecache.offsets("bad", "bad", "nope.opus"))

    def test_save_and_load_round_trip(self):
        vec = np.array([0.6, 0.8, 0.0], dtype=np.float32)
        key = ("20261214-155350.opus", 1000, 2000)
        voicecache.save_arrays([(key, vec)])
        loaded = voicecache.load([key])
        self.assertIn(key, loaded)
        self.assertEqual(loaded[key].dtype, np.float32)
        np.testing.assert_allclose(loaded[key], vec)
        self.assertEqual(voicecache.load([("missing.opus", 1, 2)]), {})

        key2 = ("20261214-155350.opus", 3000, 4000)
        voicecache.save_bytes([(key2, vec.tobytes())])
        np.testing.assert_allclose(voicecache.load([key2])[key2], vec)

        # a cached miss must be distinguishable from "not cached"
        key3 = ("20261214-155350.opus", 5000, 6000)
        voicecache.save_arrays([(key3, None)])
        got = voicecache.load([key3])
        self.assertIn(key3, got)
        self.assertIsNone(got[key3])

        profile = np.array([1.0, 0.0, 0.0], dtype=np.float32)
        self.assertAlmostEqual(speaker.similarity_to(profile, loaded[key]), 0.6, places=6)
        self.assertIsNone(speaker.similarity_to(None, loaded[key]))
        self.assertIsNone(speaker.similarity_to(profile, None))


class JunkFilterTest(unittest.TestCase):
    DAY = "2026-11-30"

    def setUp(self):
        self.path = _write_day(self.DAY, [
            _row("20261130-100000.opus", "2026-11-30T10:00:01.000", "2026-11-30T10:00:02.000", "Ок."),
            _row("20261130-100000.opus", "2026-11-30T10:00:03.000", "2026-11-30T10:00:04.000", "Ту."),
            _row("20261130-100000.opus", "2026-11-30T10:00:05.000", "2026-11-30T10:00:06.000", "Тут."),
            _row("20261130-100000.opus", "2026-11-30T10:00:07.000", "2026-11-30T10:00:08.000", "Ну ладно."),
            _row("20261130-100000.opus", "2026-11-30T10:00:09.000", "2026-11-30T10:00:10.000", "Хорошо."),
            _row("20261130-100000.opus", "2026-11-30T10:00:11.000", "2026-11-30T10:00:12.000", "Хорошо."),
            _row("20261130-100000.opus", "2026-11-30T10:00:13.000", "2026-11-30T10:00:14.000", "Хорошо."),
            _row("20261130-100000.opus", "2026-11-30T10:00:15.000", "2026-11-30T10:00:16.000",
                 "Купи хлеб и молоко по дороге домой вечером."),
            _row("20261130-100000.opus", "2026-11-30T10:00:17.000", "2026-11-30T10:00:18.000",
                 "Позвони маме."),
            _row("20261130-100000.opus", "2026-11-30T10:00:19.000", "2026-11-30T10:00:20.000",
                 "Скрытая пользователем строка.", hidden=True),
        ])

    def tearDown(self):
        try:
            self.path.unlink()
        except OSError:
            pass

    def test_learn_and_is_junk(self):
        data = junk.learn(min_count=3, save=True)
        learned = set(data["learned"])
        self.assertIn("хорошо", learned)
        self.assertNotIn("позвони маме", learned)
        for text in ("Ок.", "Ту.", "Тут.", "Ну ладно.", "Хорошо.", "Угу.", "Да."):
            self.assertTrue(junk.is_junk(text, learned), text)
        for text in ("Позвони маме.", "Купи хлеб и молоко.", "Купи хлеб"):
            self.assertFalse(junk.is_junk(text, learned), text)

    def test_apply_and_restore_are_non_destructive(self):
        def read_rows():
            with open(self.path, encoding="utf-8") as f:
                return [json.loads(l) for l in f if l.strip()]

        res = junk.apply_history()
        self.assertEqual(res["marked"], 7)  # Ок, Ту, Тут, Ну ладно + 3×Хорошо
        rows = read_rows()
        marked = [r for r in rows if r.get("junk")]
        self.assertEqual(len(marked), 7)
        self.assertTrue(all(r.get("hidden") and r["junk"] == "short" for r in marked))
        self.assertEqual([r["text"] for r in rows if not r.get("hidden")],
                         ["Купи хлеб и молоко по дороге домой вечером.", "Позвони маме."])
        # user-hidden row stays hidden but is not tagged as junk
        user_hidden = [r for r in rows if r["text"] == "Скрытая пользователем строка."][0]
        self.assertTrue(user_hidden.get("hidden"))
        self.assertNotIn("junk", user_hidden)

        # second apply is idempotent
        self.assertEqual(junk.apply_history()["marked"], 0)

        # restore returns junk rows only, leaving the user-hidden row alone
        r2 = junk.apply_history(restore=True)
        self.assertEqual(r2["restored"], 7)
        rows2 = read_rows()
        self.assertEqual(sum(1 for r in rows2 if not r.get("hidden")), 9)
        self.assertEqual(sum(1 for r in rows2 if r.get("hidden")), 1)
        self.assertFalse(any("junk" in r for r in rows2))


class LlmSettingsTest(unittest.TestCase):
    def setUp(self):
        store.delete_setting("llm_key")
        store.delete_setting("llm_model")
        store.delete_setting("llm_ranking")

    def tearDown(self):
        self.setUp()

    def test_token_and_model_settings(self):
        with mock.patch.object(config, "LLM_KEY", "cfg-key"), \
             mock.patch.object(config, "LLM_MODELS", ["a", "b", "c"]):
            self.assertEqual(insights.api_key(), "cfg-key")
            self.assertEqual(insights.llm_models(), ["a", "b", "c"])
            st = insights.set_llm_settings(key="saved-key", model="b")
            self.assertEqual(insights.api_key(), "saved-key")
            self.assertEqual(st["key_source"], "settings")
            self.assertTrue(st["key_set"])
            self.assertEqual(insights.llm_models(), ["b", "a", "c"])
            self.assertNotIn("saved-key", json.dumps(st))
            self.assertEqual(insights.ordered_models(["a", "b", "c"])[0], "b")
            # clearing falls back to config key and default chain
            st = insights.set_llm_settings(key="", model="")
            self.assertEqual(insights.api_key(), "cfg-key")
            self.assertEqual(insights.llm_models(), ["a", "b", "c"])
            self.assertEqual(st["key_source"], "config")
            with self.assertRaises(ValueError):
                insights.set_llm_settings(model="bad model name!")

    def test_check_llm_uses_selected_model_and_validates_json(self):
        calls = []

        def fake_request(model, *args, **kwargs):
            calls.append(model)
            if model == "broken":
                return {"choices": [{"message": {"content": "not json"}}]}
            return {"choices": [{"message": {"content": "{\"ok\": true}"}}]}

        with mock.patch.object(insights, "api_key", return_value="tok"), \
             mock.patch.object(insights, "request", side_effect=fake_request), \
             mock.patch.object(insights.time, "sleep"):
            with self.assertRaises(insights.LlmError):
                insights.check_llm(model="broken")
            res = insights.check_llm(model="good")
        self.assertEqual(res["model"], "good")
        self.assertTrue(res["ok_json"])
        self.assertEqual(calls, ["broken", "good"])

    def test_fetch_models_parses_and_reports_errors(self):
        class Resp:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self):
                return json.dumps({"data": [{"id": "m1"}, {"id": "m2"}, {"id": "m1"}]}).encode()

        with mock.patch.object(insights, "api_key", return_value="tok"), \
             mock.patch.object(insights.urllib.request, "urlopen", return_value=Resp()):
            self.assertEqual(insights.fetch_models(), ["m1", "m2"])

        class Err(insights.urllib.error.HTTPError):
            def __init__(self):
                super().__init__("http://x", 401, "Unauthorized", {}, None)

            def read(self):
                return b"bad token"

        with mock.patch.object(insights, "api_key", return_value="tok"), \
             mock.patch.object(insights.urllib.request, "urlopen", side_effect=Err()):
            with self.assertRaises(insights.LlmError) as ctx:
                insights.fetch_models()
            self.assertEqual(ctx.exception.status, 401)


class MyVoiceFilterTest(unittest.TestCase):
    DAY = "2026-11-29"
    FILE = "20261129-100000.opus"

    def setUp(self):
        np.save(speaker.PROFILE, np.ones(192, dtype=np.float32))
        store.clear_marks()
        self.rows = [
            _row(self.FILE, "2026-11-29T10:00:01.000", "2026-11-29T10:00:02.000", "me low sim", sim=0.1),
            _row(self.FILE, "2026-11-29T10:00:05.000", "2026-11-29T10:00:06.000", "neg high sim", sim=0.99),
            _row(self.FILE, "2026-11-29T10:00:09.000", "2026-11-29T10:00:10.000", "other low sim", sim=0.2),
            _row(self.FILE, "2026-11-29T10:00:12.000", "2026-11-29T10:00:13.000", "my ok", sim=0.6),
            _row(self.FILE, "2026-11-29T10:00:15.000", "2026-11-29T10:00:16.000", "no sim"),
            _row(self.FILE, "2026-11-29T10:00:18.000", "2026-11-29T10:00:19.000", "hidden row", sim=0.9, hidden=True),
        ]
        store.set_mark(self.FILE, 1.0, "me", 0)
        store.set_mark(self.FILE, 5.0, "neg", 0)
        self.path = _write_day(self.DAY, self.rows)

    def tearDown(self):
        try:
            os.remove(speaker.PROFILE)
        except OSError:
            pass
        store.clear_marks()
        try:
            self.path.unlink()
        except OSError:
            pass

    def test_only_my_voice_rows_pass(self):
        profile = np.ones(192, dtype=np.float32)
        with mock.patch.multiple(config, LLM_ONLY_MY=True, LLM_VOICE_THRESHOLD=0.45):
            rows = insights.my_voice_only(self.rows, profile=profile)
        self.assertEqual([r["text"] for r in rows], ["me low sim", "my ok", "no sim"])
        with mock.patch.object(config, "LLM_ONLY_MY", False):
            rows = insights.my_voice_only(self.rows, profile=profile)
        self.assertEqual(len(rows), 5)  # hidden still skipped

    def test_day_lines_is_filtered(self):
        with mock.patch.multiple(config, LLM_ONLY_MY=True, LLM_VOICE_THRESHOLD=0.45):
            lines = insights.day_lines(self.DAY)
        self.assertEqual(lines, ["10:00 me low sim", "10:00 my ok", "10:00 no sim"])
        with mock.patch.object(config, "LLM_ONLY_MY", False):
            lines = insights.day_lines(self.DAY)
        self.assertEqual(len(lines), 5)


class SearchIndexTest(unittest.TestCase):
    def setUp(self):
        _write_day("2026-12-14", [
            _row("20261214-100000.opus", "2026-12-14T10:00:01.000", "2026-12-14T10:00:03.000",
                 "В Караганде был отель рядом с парком."),
            _row("20261214-100000.opus", "2026-12-14T10:00:05.000", "2026-12-14T10:00:07.000",
                 "Скрытая Караганда не должна находиться.", hidden=True),
            _row("20261214-100000.opus", "2026-12-14T10:00:09.000", "2026-12-14T10:00:10.000",
                 "Просто болтовня без ключевых слов."),
        ])
        _write_day("2026-12-15", [
            _row("20261215-090000.opus", "2026-12-15T09:00:01.000", "2026-12-15T09:00:02.000",
                 "Караганду утром вспоминал."),
        ])
        searchindex.sync()

    def test_morphology_and_order(self):
        rows, total = searchindex.search("Караганда")
        self.assertEqual(total, 2)  # hidden row excluded
        self.assertEqual([r[0] for r in rows], ["2026-12-15", "2026-12-14"])

    def test_and_semantics_and_cutoff(self):
        rows, total = searchindex.search("Караганда отель")
        self.assertEqual(total, 1)
        self.assertEqual(rows[0][0], "2026-12-14")
        rows, total = searchindex.search("Караганда", cutoff="2026-12-15")
        self.assertEqual(total, 1)
        self.assertEqual(rows[0][0], "2026-12-15")

    def test_pagination(self):
        rows, total = searchindex.search("Караганда", offset=1, limit=1)
        self.assertEqual(total, 2)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][0], "2026-12-14")

    def test_matches_linear_scanner(self):
        for term in ("Караганда", "Караганду", "Караганда отель", "отель", "болтовня", "нет такого"):
            fts = searchindex.search(term, limit=100)
            scan = web._scan_search(term, 0, 100)
            self.assertIsNotNone(fts, term)
            self.assertEqual(fts[1], scan[1], term)
            self.assertEqual(sorted((d, t) for d, _s, t in fts[0]),
                             sorted((h["date"], h["text"]) for h in scan[0]), term)

    def test_file_change_refreshes_index(self):
        path = _write_day("2026-12-15", [
            _row("20261215-090000.opus", "2026-12-15T09:00:01.000", "2026-12-15T09:00:02.000",
                 "Караганду утром вспоминал, теперь про Самару."),
        ])
        rows, total = searchindex.search("Самара")
        self.assertEqual(total, 1)
        self.assertEqual(rows[0][0], "2026-12-15")

        _write_day("2026-12-15", [
            _row("20261215-090000.opus", "2026-12-15T09:00:01.000", "2026-12-15T09:00:02.000",
                 "Караганду утром вспоминал, теперь про Самару.", hidden=True),
        ])
        rows, total = searchindex.search("Самара")
        self.assertEqual(total, 0)
        self.assertTrue(path.exists())

    def test_web_search_shift_and_hidden(self):
        hits, total = web.search_transcripts("отель", shift=60)
        self.assertEqual(total, 1)
        self.assertEqual(hits[0]["t"], "11:00:01")


class CompactionTest(unittest.TestCase):
    def test_fillers_dropped_and_short_replies_glued(self):
        lines = [
            "10:00:00 Да.",
            "10:00:05 Ок.",
            "10:00:10 Давай.",
            "10:00:15 Поедем в Караганду завтра утром на поезде.",
            "10:05:00 Поедем в Караганду завтра утром на поезде.",
            "10:05:02 Сейчас.",
            "10:05:20 Ага.",
            "10:05:40 Длинная самостоятельная фраза про работу и планы на неделю.",
        ]
        out = insights.compact_lines(lines)
        self.assertEqual(out, [
            "10:00:10 Давай. Поедем в Караганду завтра утром на поезде.",
            "10:05:00 Поедем в Караганду завтра утром на поезде. Сейчас.",
            "10:05:40 Длинная самостоятельная фраза про работу и планы на неделю.",
        ])

    def test_long_lines_are_not_merged_and_unparsed_skipped(self):
        lines = [
            "11:00:00 Первая достаточно длинная фраза для проверки склейки.",
            "11:00:10 Вторая достаточно длинная фраза для проверки склейки.",
            "мусор без времени",
            "11:01:00 Ммм",
            "11:01:05 Угу.",
        ]
        out = insights.compact_lines(lines)
        self.assertEqual(len(out), 2)
        self.assertTrue(out[0].startswith("11:00:00 "))
        self.assertTrue(out[1].startswith("11:00:10 "))

    def test_gap_prevents_merging(self):
        lines = ["12:00:00 Давай.", "12:10:00 Пойдём гулять в парк сегодня вечером."]
        out = insights.compact_lines(lines, merge_gap=60)
        self.assertEqual(len(out), 2)


class AskChainTest(unittest.TestCase):
    def test_fallback_to_next_model_without_sleeping(self):
        calls = []

        def fake_request(model, *args, **kwargs):
            calls.append(model)
            if model == "slow":
                raise insights.LlmError(429, "busy", retry_after=30)
            return {"choices": [{"message": {"content": "ok"}}]}

        log = []
        with mock.patch.object(insights, "request", side_effect=fake_request), \
             mock.patch.object(insights.time, "sleep") as slept:
            text, model = insights.ask([{"role": "user", "content": "hi"}], "key", "ses",
                                       ["slow", "fast"], log)
        self.assertEqual((text, model), ("ok", "fast"))
        self.assertEqual(calls, ["slow", "fast"])
        slept.assert_not_called()
        self.assertEqual(log[0]["status"], 429)
        self.assertEqual(log[0]["model"], "slow")

    def test_empty_answer_falls_through(self):
        def fake_request(model, *args, **kwargs):
            if model == "empty":
                return {"choices": [{"message": {"content": "   "}}]}
            return {"choices": [{"message": {"content": "yes"}}]}

        with mock.patch.object(insights, "request", side_effect=fake_request), \
             mock.patch.object(insights.time, "sleep"):
            text, model = insights.ask([], "key", "ses", ["empty", "good"], [])
        self.assertEqual((text, model), ("yes", "good"))

    def test_bad_answer_falls_through_in_same_round(self):
        calls = []

        def fake_request(model, *args, **kwargs):
            calls.append(model)
            if model == "broken":
                return {"choices": [{"message": {"content": "not json"}}]}
            return {"choices": [{"message": {"content": "{\"a\": 1}"}}]}

        log = []
        with mock.patch.object(insights, "request", side_effect=fake_request), \
             mock.patch.object(insights.time, "sleep") as slept:
            text, model = insights.ask([], "key", "ses", ["broken", "good"], log,
                                       validate=insights.parse_json)
        self.assertEqual(model, "good")
        self.assertEqual(insights.parse_json(text), {"a": 1})
        self.assertEqual(calls, ["broken", "good"])
        slept.assert_not_called()
        self.assertIn("bad answer", log[0]["body"])

    def test_between_rounds_wait_honours_retry_after(self):
        calls = []

        def fake_request(model, *args, **kwargs):
            calls.append(model)
            if len(calls) <= 2:
                raise insights.LlmError(429, "busy", retry_after=17)
            return {"choices": [{"message": {"content": "finally"}}]}

        waits = []
        with mock.patch.object(insights, "request", side_effect=fake_request), \
             mock.patch.object(insights.time, "sleep", side_effect=waits.append):
            text, model = insights.ask([], "key", "ses", ["a", "b"], [])
        self.assertEqual(text, "finally")
        self.assertEqual(len(calls), 3)
        self.assertEqual(len(waits), 1)
        self.assertGreaterEqual(waits[0], 17.0)
        self.assertLess(waits[0], 20.0)

    def test_successful_model_is_tried_first_next_time(self):
        calls = []

        def fake_request(model, *args, **kwargs):
            calls.append(model)
            if model == "bad":
                return {"choices": [{"message": {"content": "  "}}]}
            return {"choices": [{"message": {"content": "ok"}}]}

        with mock.patch.object(insights, "request", side_effect=fake_request), \
             mock.patch.object(insights.time, "sleep"):
            self.assertEqual(insights.ask([], "key", "ses", ["bad", "good"], [])[1], "good")
            calls.clear()
            self.assertEqual(insights.ask([], "key", "ses", ["bad", "good"], [])[1], "good")
        self.assertEqual(calls[0], "good")

    def test_deprecated_model_is_not_retried(self):
        calls = []

        def fake_request(model, *args, **kwargs):
            calls.append(model)
            if model == "old":
                raise insights.LlmError(410, "ModelDeprecated")
            return {"choices": [{"message": {"content": "ok"}}]}

        with mock.patch.object(insights, "request", side_effect=fake_request), \
             mock.patch.object(insights.time, "sleep"):
            text, model = insights.ask([], "key", "ses", ["old", "new"], [])
        self.assertEqual((text, model), ("ok", "new"))
        self.assertEqual(calls, ["old", "new"])

    def test_json_mode_rejected_retries_plain(self):
        calls = []

        def fake_request(model, messages, key, session, timeout, max_tokens=None, json_mode=True):
            calls.append((model, json_mode))
            if json_mode:
                raise insights.LlmError(400, "text.format.type 'json_object' is not supported")
            return {"choices": [{"message": {"content": "{\"ok\": true}"}}]}

        with mock.patch.object(insights, "request", side_effect=fake_request), \
             mock.patch.object(insights.time, "sleep"):
            text, model = insights.ask([], "key", "ses", ["plain"], [],
                                       validate=insights.parse_json)
        self.assertEqual(model, "plain")
        self.assertEqual(insights.parse_json(text), {"ok": True})
        self.assertEqual(calls, [("plain", True), ("plain", False)])

    def test_bad_key_stops_immediately(self):
        calls = []

        def fake_request(model, *args, **kwargs):
            calls.append(model)
            raise insights.LlmError(401, "expired")

        with mock.patch.object(insights, "request", side_effect=fake_request), \
             mock.patch.object(insights.time, "sleep") as slept:
            with self.assertRaises(insights.LlmError):
                insights.ask([], "key", "ses", ["a", "b", "c"], [])
        self.assertEqual(calls, ["a"])
        slept.assert_not_called()


class AnswerFallbackTest(unittest.TestCase):
    def test_extractive_fallback_uses_index(self):
        _write_day("2026-12-14", [
            _row("20261214-100000.opus", "2026-12-14T10:00:01.000", "2026-12-14T10:00:03.000",
                 "В Караганде был отель рядом с парком."),
        ])
        with mock.patch.object(insights, "api_key", return_value=""):
            res = insights.answer_question("Где я был в Караганде?")
        self.assertFalse(res["usedLlm"])
        self.assertIn("Караганде", res["answer"])
        self.assertEqual(res["sources"][0]["date"], "2026-12-14")


class AudioAccessTest(unittest.TestCase):
    def test_audio_only_for_today(self):
        with mock.patch.object(web, "phone_today", return_value="2026-12-15"):
            self.assertTrue(web.audio_is_today("20261215-090000.opus"))
            self.assertFalse(web.audio_is_today("20261214-235959.opus"))
            self.assertFalse(web.audio_is_today("bad.opus"))
            self.assertFalse(web.audio_is_today(""))


class DenoisePlanTest(unittest.TestCase):
    def test_modes_and_missing_model(self):
        with mock.patch.object(config, "DENOISE", "off"):
            self.assertIsNone(pipeline.denoise_plan())
        with mock.patch.object(config, "DENOISE", "gentle"):
            self.assertEqual(pipeline.denoise_plan(),
                             ("highpass=f=80,afftdn=nr=8:nf=-48:tn=1", None))
        model = config.ROOT / "models" / "sh.rnnn"
        model.parent.mkdir(parents=True, exist_ok=True)
        model.write_bytes(b"model")
        with mock.patch.multiple(config, DENOISE="rnnoise", DENOISE_MODEL=model, DENOISE_MIX=0.8):
            af, cwd = pipeline.denoise_plan()
            self.assertEqual(af, "aresample=48000,arnndn=m=sh.rnnn:mix=0.8,aresample=16000")
            self.assertEqual(cwd, str(model.parent))
        with mock.patch.multiple(config, DENOISE="rnnoise",
                                 DENOISE_MODEL=config.ROOT / "models" / "missing.rnnn"):
            self.assertIsNone(pipeline.denoise_plan())


class WorkerCountTest(unittest.TestCase):
    def test_live_chunk_stays_single(self):
        self.assertEqual(pipeline.worker_count(1), 1)
        self.assertEqual(pipeline.worker_count(pipeline.PARALLEL_MIN - 1), 1)

    def test_backlog_fans_out_and_respects_config(self):
        self.assertGreaterEqual(pipeline.worker_count(20), 1)
        self.assertLessEqual(pipeline.worker_count(20), 3)
        self.assertEqual(pipeline.worker_count(20, configured=4), 4)
        self.assertEqual(pipeline.worker_count(2, configured=4), 2)


class _Fake404(Exception):
    response = {"Error": {"Code": "404"}}


class FakeS3:
    """In-memory S3 stub: put/head/list/delete mirror what s3backup uses."""

    def __init__(self):
        self.objects = {}
        self.puts = []
        self.deletes = []

    def head_object(self, Bucket, Key):
        if Key not in self.objects:
            raise _Fake404()
        data = self.objects[Key]
        return {"ETag": '"%s"' % hashlib.md5(data).hexdigest(), "ContentLength": len(data)}

    def put_object(self, Bucket, Key, Body, ContentType=None):
        data = Body.read() if hasattr(Body, "read") else Body
        if isinstance(data, str):
            data = data.encode("utf-8")
        self.objects[Key] = bytes(data)
        self.puts.append(Key)

    def list_objects_v2(self, Bucket, Prefix="", ContinuationToken=None):
        items = [{"Key": k, "Size": len(v)} for k, v in sorted(self.objects.items())
                 if k.startswith(Prefix)]
        return {"Contents": items, "IsTruncated": False}

    def delete_object(self, Bucket, Key):
        self.objects.pop(Key, None)
        self.deletes.append(Key)


class ExportAndS3Test(unittest.TestCase):
    def setUp(self):
        audio = config.ROOT / "audio-test"
        if audio.exists():
            shutil.rmtree(audio)
        audio.mkdir(parents=True)
        self.audio = audio
        self.fake = FakeS3()
        patcher = mock.patch.multiple(
            config,
            S3_ENDPOINT="https://s3.example.test", S3_REGION="eu-central-003",
            S3_KEY_ID="key", S3_SECRET_KEY="secret", S3_BUCKET="bucket-test",
            S3_PREFIX="diary", S3_KEEP=2, S3_AUDIO=True, S3_AUDIO_KEEP_DAYS=0,
            S3_SYNC_HOURS=1, AUDIO=audio,
        )
        patcher.start()
        self.addCleanup(patcher.stop)
        cpatcher = mock.patch.object(s3backup, "client", return_value=self.fake)
        cpatcher.start()
        self.addCleanup(cpatcher.stop)
        _write_day("2026-12-14", [
            _row("20261214-100000.opus", "2026-12-14T10:00:01.000", "2026-12-14T10:00:03.000",
                 "В Караганде был отель рядом с парком."),
            _row("20261214-100000.opus", "2026-12-14T10:00:05.000", "2026-12-14T10:00:07.000",
                 "Скрытая строка не для экспорта.", hidden=True),
        ])
        store.put_insight("2026-12-14", "h", "ok", "test-model",
                          {"summary": "Тестовая сводка дня.", "mood": {"label": "спокойно", "energy": 4},
                           "topics": ["Караганда"], "tasks": ["Собрать вещи"]}, [])

    def test_text_export_readable_and_skips_hidden(self):
        info = export_mod.write_export()
        self.assertGreater(info["bytes"], 100)
        self.assertTrue(os.path.exists(info["dated"]))
        with open(info["latest"], encoding="utf-8") as f:
            text = f.read()
        self.assertIn("ТЕКСТОВАЯ ВЫЖИМКА", text)
        self.assertIn("Тестовая сводка дня.", text)
        self.assertIn("Настроение: спокойно, энергия 4", text)
        self.assertIn("[ ] Собрать вещи", text)
        self.assertIn("10:00:01  В Караганде был отель рядом с парком.", text)
        self.assertNotIn("Скрытая строка не для экспорта.", text)

    def test_s3_sync_zip_text_audio_and_incremental(self):
        for name in ("20261214-100000.opus", "20261214-100100.opus"):
            (self.audio / name).write_bytes(b"opus-" + name.encode())
        res = s3backup.run(quiet=True, audio=True)
        self.assertTrue(res["ok"], res)
        self.assertTrue(res["zip"]["key"].startswith("diary/backups/diary-"))
        self.assertTrue(res["text"]["datedKey"].startswith("diary/text/diary-text-"))
        self.assertIn("diary/text/latest.txt", self.fake.objects)
        self.assertIn("diary/audio/2026-12-14/20261214-100000.opus", self.fake.objects)
        self.assertEqual(res["audio"]["uploaded"], 2)
        puts_after_first = list(self.fake.puts)

        # second run: everything already there, nothing re-uploaded
        res2 = s3backup.run(quiet=True, audio=True)
        self.assertTrue(res2["ok"], res2)
        self.assertEqual(res2["audio"]["uploaded"], 0)
        self.assertEqual(res2["audio"]["skipped"], 2)
        new_puts = self.fake.puts[len(puts_after_first):]
        self.assertFalse(any("/audio/" in k for k in new_puts))

        # one new chunk: only that chunk is uploaded
        (self.audio / "20261214-100200.opus").write_bytes(b"opus-3")
        res3 = s3backup.run(quiet=True, audio=True)
        self.assertEqual(res3["audio"]["uploaded"], 1)
        self.assertEqual(res3["audio"]["skipped"], 2)
        self.assertIn("diary/audio/2026-12-14/20261214-100200.opus", self.fake.objects)

    def test_s3_no_audio_and_unconfigured(self):
        (self.audio / "20261214-100000.opus").write_bytes(b"opus")
        with mock.patch.object(config, "S3_AUDIO", False):
            res = s3backup.run(quiet=True)
            self.assertTrue(res["ok"])
            self.assertFalse(res["audio"]["enabled"])
            self.assertFalse(any("/audio/" in k for k in self.fake.objects))
        res = s3backup.run(quiet=True, audio=False)
        self.assertTrue(res["ok"])
        self.assertFalse(any("/audio/" in k for k in self.fake.objects))
        with mock.patch.object(config, "S3_BUCKET", ""):
            self.assertFalse(s3backup.configured())
            self.assertTrue(s3backup.run(quiet=True).get("skipped"))

    def test_s3_remote_zip_pruned_to_keep_days(self):
        # S3_KEEP=2 days: snapshots dated 3+ days ago are pruned, recent ones stay
        import datetime as _dt
        today = _dt.date.today()
        old = (today - _dt.timedelta(days=4)).strftime("%Y%m%d")
        old2 = (today - _dt.timedelta(days=3)).strftime("%Y%m%d")
        recent = (today - _dt.timedelta(days=1)).strftime("%Y%m%d")
        for stamp in (old + "-000000", old2 + "-000000", recent + "-000000"):
            self.fake.objects[f"diary/backups/diary-{stamp}.zip"] = b"z"
        res = s3backup.run(quiet=True, audio=False)
        self.assertTrue(res["ok"], res)
        keys = sorted(k for k in self.fake.objects if k.startswith("diary/backups/"))
        self.assertFalse(any(old in k or old2 in k for k in keys))
        self.assertTrue(any(recent + "-000000" in k for k in keys))
        self.assertTrue(any(os.path.basename(res["zip"]["key"]) in k for k in keys))


if __name__ == "__main__":
    unittest.main()
