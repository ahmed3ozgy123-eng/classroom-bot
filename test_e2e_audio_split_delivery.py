"""
test_e2e_audio_split_delivery.py
================================
End-to-end integration test for audio splitting and parts delivery.
Creates real synthetic audio via FFmpeg, splits it using audio_splitter,
and simulates sequential delivery, retry resumption, and cleanup.
"""

import os
import sys
import shutil
import tempfile
import subprocess
import unittest
from unittest.mock import patch, MagicMock

import audio_splitter
import check
import recordings_manager


class TestE2EAudioSplitDelivery(unittest.TestCase):

    def setUp(self):
        self.test_dir = tempfile.mkdtemp(prefix="test_audio_e2e_")
        self.orig_nav_state = check.NAV_STATE_FILE
        self.orig_rem_file = check.REMINDERS_FILE
        check.NAV_STATE_FILE = os.path.join(self.test_dir, "test_state.json")
        check.REMINDERS_FILE = os.path.join(self.test_dir, "test_reminders.json")
        self.ffmpeg = audio_splitter.get_ffmpeg_exe()
        self.assertIsNotNone(self.ffmpeg, "FFmpeg binary must be available for e2e tests")

        # Generate a real 10-second AAC audio file (sine wave)
        self.sample_audio = os.path.join(self.test_dir, "sample_lecture.m4a")
        cmd = [
            self.ffmpeg, "-y",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=10",
            "-c:a", "aac", "-b:a", "128k",
            self.sample_audio
        ]
        res = subprocess.run(cmd, capture_output=True)
        self.assertEqual(res.returncode, 0, f"Failed to generate test audio: {res.stderr}")
        self.assertTrue(os.path.exists(self.sample_audio))

        with open(self.sample_audio, "rb") as f:
            self.sample_audio_bytes = f.read()

    def tearDown(self):
        check.NAV_STATE_FILE = self.orig_nav_state
        check.REMINDERS_FILE = self.orig_rem_file
        shutil.rmtree(self.test_dir, ignore_errors=True)

    def test_probe_and_split_real_audio(self):
        """Probe real synthetic audio and split it with small target byte size."""
        # Probe
        probe = audio_splitter.probe_audio(self.sample_audio, self.ffmpeg)
        self.assertTrue(probe["valid"])
        self.assertAlmostEqual(probe["duration"], 10.0, delta=1.0)
        self.assertEqual(probe["codec"], "aac")

        # Split into 3 parts by setting a small target_part_bytes
        file_sz = os.path.getsize(self.sample_audio)
        small_target = file_sz // 3 + 100

        parts = audio_splitter.split_audio_into_parts(
            self.sample_audio,
            base_title="Pharmacology Lec 3",
            output_dir=self.test_dir,
            target_part_bytes=small_target
        )

        self.assertGreaterEqual(len(parts), 2)
        total_parts = len(parts)

        for i, p in enumerate(parts, start=1):
            self.assertTrue(os.path.exists(p["path"]))
            self.assertGreater(p["size_bytes"], 0)
            self.assertLess(p["size_bytes"], audio_splitter.MAX_SAFE_PART_BYTES)
            expected_name = f"Pharmacology Lec 3 — Part {i} of {total_parts}.m4a"
            self.assertEqual(p["filename"], expected_name)
            self.assertIn(f"Part {i} of {total_parts}", p["title"])

            # Verify each part is independently playable with valid duration
            part_probe = audio_splitter.probe_audio(p["path"], self.ffmpeg)
            self.assertTrue(part_probe["valid"])
            self.assertGreater(part_probe["duration"], 0.0)

        # Cleanup parts
        audio_splitter.cleanup_audio_parts(parts)
        for p in parts:
            self.assertFalse(os.path.exists(p["path"]))

    def test_simulated_delivery_and_resumption(self):
        """Simulate sequential delivery with failure at part 1, followed by retry resumption."""
        chat_id = "test_chat_resumption"
        file_id = "drive_audio_file_99"

        # Clear state
        check.clear_delivered_audio_parts(chat_id, file_id)

        # Mock rec_info
        rec_info = {
            "file_id": file_id,
            "filename": "Pharma 2 L3.m4a",
            "title": "Lecture 3",
            "size_bytes": len(self.sample_audio_bytes),
            "size_mb": 1.0,
            "is_large": True,
            "webViewLink": "https://drive.google.com/file/d/drive_audio_file_99/view",
            "subject_key": "pharma2",
            "subject_name": "Pharma II"
        }

        def create_mock_parts(input_path, base_title, output_dir=None, target_part_bytes=None):
            p1_path = os.path.join(tempfile.gettempdir(), f"mock_part_1_{os.getpid()}.m4a")
            p2_path = os.path.join(tempfile.gettempdir(), f"mock_part_2_{os.getpid()}.m4a")
            with open(p1_path, "wb") as f1:
                f1.write(self.sample_audio_bytes)
            with open(p2_path, "wb") as f2:
                f2.write(self.sample_audio_bytes)
            return [
                {
                    "part_num": 1,
                    "total_parts": 2,
                    "title": "Lecture 3 — Part 1 of 2",
                    "filename": "Lecture 3 — Part 1 of 2.m4a",
                    "path": p1_path,
                    "size_bytes": 50000,
                    "size_mb": 0.05,
                    "duration": 5.0
                },
                {
                    "part_num": 2,
                    "total_parts": 2,
                    "title": "Lecture 3 — Part 2 of 2",
                    "filename": "Lecture 3 — Part 2 of 2.m4a",
                    "path": p2_path,
                    "size_bytes": 50000,
                    "size_mb": 0.05,
                    "duration": 5.0
                }
            ]

        # First run: send_audio succeeds for Part 1, but raises on Part 2
        sent_audios = []
        def mock_send_audio_fail_on_2(file_path, caption=None, title=None, performer=None, duration=None, reply_markup=None, chat_id=None):
            if "Part 2" in title:
                raise ConnectionResetError("Simulated Telegram timeout on part 2")
            sent_audios.append((title, reply_markup))
            return 1001

        # Mock download by creating a mock MediaIoBaseDownload that copies bytes into target stream
        def mock_downloader_init(file_obj, request, chunksize=None):
            m = MagicMock()
            def do_chunk():
                file_obj.write(self.sample_audio_bytes)
                return None, True
            m.next_chunk.side_effect = do_chunk
            return m

        with patch.dict(os.environ, {"VERCEL": ""}, clear=False), \
             patch("recordings_manager.get_recording_info", return_value=rec_info), \
             patch("googleapiclient.http.MediaIoBaseDownload", side_effect=mock_downloader_init), \
             patch("googleapiclient.discovery.build"), \
             patch("check.get_credentials", return_value=MagicMock()), \
             patch("audio_splitter.split_audio_into_parts", side_effect=create_mock_parts), \
             patch("check.send_audio", side_effect=mock_send_audio_fail_on_2), \
             patch("check.send", return_value=999), \
             patch("check.delete_message"):

            # Run 1: will fail on Part 2
            check.handle_recording_split_delivery(file_id, chat_id=chat_id)

        # Verify Part 1 was sent and recorded
        self.assertEqual(len(sent_audios), 1)
        self.assertIn("Part 1 of 2", sent_audios[0][0])
        delivered = check.get_delivered_audio_parts(chat_id, file_id)
        self.assertEqual(delivered, {"1"})

        # Run 2 (Retry): Part 1 must be skipped, only Part 2 sent!
        sent_audios.clear()
        def mock_send_audio_success(file_path, caption=None, title=None, performer=None, duration=None, reply_markup=None, chat_id=None):
            sent_audios.append((title, reply_markup))
            return 1002

        with patch.dict(os.environ, {"VERCEL": ""}, clear=False), \
             patch("recordings_manager.get_recording_info", return_value=rec_info), \
             patch("googleapiclient.http.MediaIoBaseDownload", side_effect=mock_downloader_init), \
             patch("googleapiclient.discovery.build"), \
             patch("check.get_credentials", return_value=MagicMock()), \
             patch("audio_splitter.split_audio_into_parts", side_effect=create_mock_parts), \
             patch("check.send_audio", side_effect=mock_send_audio_success), \
             patch("check.send", return_value=999), \
             patch("check.delete_message"):

            check.handle_recording_split_delivery(file_id, chat_id=chat_id)

        # Verify only Part 2 was sent!
        self.assertEqual(len(sent_audios), 1)
        self.assertIn("Part 2 of 2", sent_audios[0][0])
        # And Part 2 was the final part, so it has navigation reply_markup!
        self.assertIsNotNone(sent_audios[0][1])
        self.assertIn("inline_keyboard", sent_audios[0][1])

        # Both parts now delivered
        delivered_all = check.get_delivered_audio_parts(chat_id, file_id)
        self.assertEqual(delivered_all, {"1", "2"})

        # Clean up
        check.clear_delivered_audio_parts(chat_id, file_id)


if __name__ == "__main__":
    unittest.main()
