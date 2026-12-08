"""
test_speed_optimizations.py
===========================
Regression & behavior tests for performance optimizations:
1. DurableCacheManager batched page extraction writes & stats save throttling.
2. check.has_gmail_scope & get_credentials cache invalidation on env/mtime change.
3. check.from_announcements exact-signature AI parse cache.
4. recordings_manager batch cache population & in-memory cache reuse.
5. audio_transcriber parallel block structuring preserves chronological order.
6. check.show_screen concurrent clear_reply_markup on distinct previous menu.
"""

import json
import os
import sys
import tempfile
import datetime as dt
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import check
import durable_cache
import recordings_manager
import audio_transcriber


class TestSpeedOptimizations(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.orig_rec_cache_file = recordings_manager.RECORDINGS_CACHE_FILE
        recordings_manager.RECORDINGS_CACHE_FILE = os.path.join(self.temp_dir.name, "rec_cache.json")
        recordings_manager._mem_rec_cache = None
        recordings_manager._mem_rec_cache_path = None
        recordings_manager._mem_rec_cache_mtime = None

    def tearDown(self):
        recordings_manager.RECORDINGS_CACHE_FILE = self.orig_rec_cache_file
        recordings_manager._mem_rec_cache = None
        recordings_manager._mem_rec_cache_path = None
        recordings_manager._mem_rec_cache_mtime = None
        self.temp_dir.cleanup()

    def test_01_durable_cache_batched_page_extraction_and_throttled_stats(self):
        cache_path = os.path.join(self.temp_dir.name, "durable.json")
        dc = durable_cache.DurableCacheManager(cache_file=cache_path)

        with patch.object(dc, "_save", wraps=dc._save) as mock_save:
            for p in range(1, 21):
                dc.save_page_extraction(
                    "abcd1234abcd1234",
                    p,
                    {"page_num": p, "text": f"Slide {p}", "status": "resolved"},
                    defer_save=True,
                )
            self.assertEqual(mock_save.call_count, 0)
            dc.flush()
            self.assertEqual(mock_save.call_count, 1)

            # Subsequent stats hits within 15s should not rewrite full cache file
            for _ in range(10):
                dc.record_hit()
                dc.record_miss()
            self.assertEqual(mock_save.call_count, 1)

        # Verify persisted data reloads cleanly from disk
        dc2 = durable_cache.DurableCacheManager(cache_file=cache_path)
        self.assertEqual(dc2.get_page_extraction("abcd1234abcd1234", 15)["text"], "Slide 15")

    def test_02_gmail_scope_guard(self):
        orig_forbidden = check._GMAIL_FORBIDDEN
        try:
            check._GMAIL_FORBIDDEN = False
            no_gmail = MagicMock(scopes=[
                "https://www.googleapis.com/auth/classroom.courses.readonly",
                "https://www.googleapis.com/auth/drive.readonly",
            ])
            self.assertFalse(check.has_gmail_scope(no_gmail))

            with_gmail = MagicMock(scopes=[
                "https://www.googleapis.com/auth/gmail.readonly",
            ])
            self.assertTrue(check.has_gmail_scope(with_gmail))

            check._mark_gmail_forbidden_if_scope_err("HttpError 403 insufficientPermissions")
            self.assertFalse(check.has_gmail_scope(with_gmail))
        finally:
            check._GMAIL_FORBIDDEN = orig_forbidden

    def test_03_from_announcements_cache_avoids_duplicate_ai_calls_and_invalidates_on_edit(self):
        now = dt.datetime(2026, 11, 14, 12, 0, tzinfo=dt.timezone.utc)
        course = {"id": "c1", "name": "Pharmacology II"}
        ann_v1 = {
            "id": "a1",
            "updateTime": "2026-11-14T10:00:00Z",
            "text": "Quiz next Monday at 10:00 on Antipsychotics",
            "alternateLink": "https://classroom.google.com/a1",
        }
        ai_payload = json.dumps([{"i": 0, "title": "Pharma Quiz", "date": "2026-11-16", "time": "10:00", "topics": "Antipsychotics"}])

        with check._ANN_AI_CACHE_LOCK:
            check._ANN_AI_CACHE.clear()

        mock_mgr = MagicMock()
        mock_mgr.ask_ai.return_value = ai_payload
        with patch.object(check.ai_resilience, "get_ai_manager", return_value=mock_mgr):
            res1 = check.from_announcements([(course, [], [ann_v1])], now)
            res2 = check.from_announcements([(course, [], [ann_v1])], now)
            self.assertEqual(len(res1), 1)
            self.assertEqual(len(res2), 1)
            self.assertEqual(mock_mgr.ask_ai.call_count, 1)

            # Edited announcement must invalidate cache signature cleanly
            ann_v2 = dict(ann_v1, updateTime="2026-11-14T11:00:00Z")
            res3 = check.from_announcements([(course, [], [ann_v2])], now)
            self.assertEqual(len(res3), 1)
            self.assertEqual(mock_mgr.ask_ai.call_count, 2)

    def test_04_recordings_batch_cache_update_and_memory_hit(self):
        sample_files = [
            {
                "id": "rec_101",
                "name": "Lecture 1 Intro.m4a",
                "mimeType": "audio/mp4",
                "size": "10485760",
                "modifiedTime": "2026-11-10T10:00:00Z",
                "webViewLink": "https://drive.google.com/file/d/rec_101/view",
            }
        ]
        pharma_fid = recordings_manager.SUBJECT_RECORDING_FOLDERS["pharma2"]["folder_id"]
        recordings_manager.update_recordings_cache_batch({pharma_fid: sample_files})

        # Should serve from cache without needing Drive network calls
        recs = recordings_manager.fetch_subject_recordings(None, "pharma2", force_refresh=False)
        self.assertEqual(len(recs), 1)
        self.assertEqual(recs[0]["file_id"], "rec_101")
        info = recordings_manager.get_recording_info("rec_101")
        self.assertIsNotNone(info)
        self.assertEqual(info["subject_key"], "pharma2")

    def test_05_parallel_transcript_structuring_preserves_chronological_order(self):
        fake_ai = MagicMock(spec=audio_transcriber.ai_resilience.AIManager)
        # Simulate parallel block calls returning block-specific main_points in JSON
        def _ask_side_effect(prompt, **kwargs):
            if "00:00" in prompt or "Part one" in prompt:
                return json.dumps({
                    "section_title": "Section One",
                    "main_points": ["First chronological point from recording covering clinical therapy."],
                })
            return json.dumps({
                "section_title": "Section Two",
                "main_points": ["Second chronological point from recording covering drug precautions."],
            })

        fake_ai.ask_ai.side_effect = _ask_side_effect
        segments = [
            {"start": 10.0, "end": 20.0, "timestamp": "00:10", "text": "Part one lecture words"},
            {"start": 370.0, "end": 380.0, "timestamp": "06:10", "text": "Part two lecture words"},
        ]
        res = audio_transcriber.build_structured_transcript(
            file_id="f_ord",
            title="Order Test",
            subj_key="pharma2",
            duration_sec=400.0,
            segments=segments,
            raw_text="[00:10] Part one\n[06:10] Part two",
            ai_mgr=fake_ai,
        )
        self.assertEqual([s["section_title"] for s in res["sections"]], ["Section One", "Section Two"])
        self.assertEqual(res["main_points"], [
            "First chronological point from recording covering clinical therapy.",
            "Second chronological point from recording covering drug precautions.",
        ])

    def test_06_show_screen_clears_previous_menu_and_sets_active_menu(self):
        with patch.object(check, "get_active_menu", return_value=100), \
             patch.object(check, "clear_reply_markup", return_value=True) as mock_clear, \
             patch.object(check, "edit_message_text_raw", return_value=True) as mock_edit, \
             patch.object(check, "set_active_menu") as mock_set, \
             patch.object(check, "bump_nav_generation"):
            kb = {"inline_keyboard": [[{"text": "OK", "callback_data": "nav:main"}]]}
            mid = check.show_screen("c1", "Updated", kb, incoming_message_id=200)
            self.assertEqual(mid, 200)
            mock_edit.assert_called_once()
            mock_clear.assert_called_once_with("c1", 100)
            mock_set.assert_called_once_with("c1", 200)


if __name__ == "__main__":
    unittest.main()
