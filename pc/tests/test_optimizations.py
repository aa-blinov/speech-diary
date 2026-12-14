"""Tests for the optimisation batch: vector cache, FTS5 search, compaction, LLM chain."""
import atexit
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

import config
import insights
import pipeline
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


class WorkerCountTest(unittest.TestCase):
    def test_live_chunk_stays_single(self):
        self.assertEqual(pipeline.worker_count(1), 1)
        self.assertEqual(pipeline.worker_count(pipeline.PARALLEL_MIN - 1), 1)

    def test_backlog_fans_out_and_respects_config(self):
        self.assertGreaterEqual(pipeline.worker_count(20), 1)
        self.assertLessEqual(pipeline.worker_count(20), 3)
        self.assertEqual(pipeline.worker_count(20, configured=4), 4)
        self.assertEqual(pipeline.worker_count(2, configured=4), 2)


if __name__ == "__main__":
    unittest.main()
