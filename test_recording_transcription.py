import json
import math
import os
import struct
import tempfile
import unittest
import wave
from unittest.mock import MagicMock, patch

os.environ.setdefault("TELEGRAM_BOT_TOKEN", "test_tg_token_000")
os.environ.setdefault("CHAT_ID", "1859351476")
os.environ.setdefault("GROQ_API_KEY", "gsk_test_fake_key_value_1234567890")

import audio_splitter
import audio_transcriber
import check
import i18n
import pdf_generator
import recordings_manager


def _write_test_wav(path, duration_sec=6.0, freq_hz=440.0, amplitude=0.35, sample_rate=16000):
    """Creates a clean PCM mono WAV file (audible tone if amplitude > 0, dead air if 0)."""
    n_samples = int(duration_sec * sample_rate)
    amp = int(32767 * amplitude)
    with wave.open(path, "w") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        frames = bytearray()
        for i in range(n_samples):
            val = int(amp * math.sin(2.0 * math.pi * freq_hz * (i / sample_rate))) if amp > 0 else 0
            frames += struct.pack("<h", val)
        wf.writeframes(bytes(frames))


class TestRecordingTranscriptionEngine(unittest.TestCase):
    def test_compress_decompress_roundtrip_utf8(self):
        sample = "[00:05] دكتور اتكلم عن antifungal counseling للبيشنت."
        b64 = audio_transcriber.compress_text_b64(sample)
        self.assertTrue(b64)
        self.assertEqual(audio_transcriber.decompress_text_b64(b64), sample)

    def test_clean_whisper_segments_filters_noise_and_prompt_bleed(self):
        prompt = audio_transcriber.get_subject_whisper_prompt("community")
        raw_segs = [
            {"start": 0.0, "end": 1.0, "text": "...", "no_speech_prob": 0.9, "compression_ratio": 1.0},
            {"start": 1.0, "end": 3.0, "text": prompt, "no_speech_prob": 0.1, "compression_ratio": 1.0},
            {"start": 3.0, "end": 6.0, "text": "شكراً لكم شكراً لكم شكراً لكم شكراً لكم", "no_speech_prob": 0.1, "compression_ratio": 3.4},
            {"start": 6.0, "end": 12.0, "text": "Antifungal cream لازم يتدهن مرتين في اليوم.", "no_speech_prob": 0.05, "compression_ratio": 1.2},
            {"start": 12.0, "end": 14.0, "text": "كلام قصير", "no_speech_prob": 0.95, "compression_ratio": 1.1},
        ]
        cleaned = audio_transcriber.clean_whisper_segments(raw_segs, offset_sec=600.0, prompt_text=prompt)
        self.assertEqual(len(cleaned), 1)
        self.assertEqual(cleaned[0]["start"], 606.0)
        self.assertEqual(cleaned[0]["timestamp"], "10:06")
        self.assertIn("Antifungal cream", cleaned[0]["text"])

    def test_prepare_speech_chunks_real_ffmpeg_audio_and_silence(self):
        ffmpeg_exe = audio_splitter.get_ffmpeg_exe()
        self.assertTrue(ffmpeg_exe, "FFmpeg executable must be available in environment")

        with tempfile.TemporaryDirectory() as tmpdir:
            audible_wav = os.path.join(tmpdir, "audible.wav")
            silent_wav = os.path.join(tmpdir, "silent.wav")
            _write_test_wav(audible_wav, duration_sec=4.0, freq_hz=440.0, amplitude=0.35)
            _write_test_wav(silent_wav, duration_sec=4.0, freq_hz=440.0, amplitude=0.0)

            chunks, total_dur = audio_transcriber.prepare_speech_chunks(
                audible_wav, output_dir=os.path.join(tmpdir, "out1"), ffmpeg_exe=ffmpeg_exe
            )
            try:
                self.assertGreaterEqual(total_dur, 3.8)
                self.assertEqual(len(chunks), 1)
                self.assertTrue(os.path.exists(chunks[0]["path"]))
                self.assertFalse(chunks[0]["is_silent"])
                self.assertGreater(chunks[0]["max_db"], -40.0)
            finally:
                audio_transcriber.cleanup_transcription_chunks(chunks)

            silent_chunks, _ = audio_transcriber.prepare_speech_chunks(
                silent_wav, output_dir=os.path.join(tmpdir, "out2"), ffmpeg_exe=ffmpeg_exe
            )
            try:
                self.assertEqual(len(silent_chunks), 1)
                self.assertTrue(silent_chunks[0]["is_silent"])
            finally:
                audio_transcriber.cleanup_transcription_chunks(silent_chunks)

    def test_transcribe_chunk_retry_and_model_failover(self):
        with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as tf:
            tf.write(b"ID3testaudio")
            tmp_mp3 = tf.name

        try:
            resp_429 = MagicMock(status_code=429, text="rate limit exceeded", headers={"retry-after": "0.01"})
            resp_503 = MagicMock(status_code=503, text="model overloaded", headers={})
            resp_200 = MagicMock(status_code=200, headers={})
            resp_200.json.return_value = {
                "duration": 12.0,
                "language": "ar",
                "text": "Clotrimazole topical ointment explanation",
                "segments": [{"start": 1.0, "end": 5.0, "text": "Clotrimazole topical ointment explanation"}],
            }

            with patch("audio_transcriber.requests.post", side_effect=[resp_429, resp_503, resp_503, resp_200]) as mock_post, \
                 patch("audio_transcriber.time.sleep"):
                res = audio_transcriber.transcribe_chunk_with_groq(
                    tmp_mp3,
                    start_sec=120.0,
                    subj_key="community",
                    api_key="gsk_dummy_12345",
                    max_retries=1,
                )

            self.assertEqual(res["model"], "whisper-large-v3-turbo")
            self.assertEqual(mock_post.call_count, 4)
            self.assertEqual(res["segments"][0]["timestamp"], "02:01")
        finally:
            if os.path.exists(tmp_mp3):
                os.unlink(tmp_mp3)

    def test_transcribe_chunk_invalid_credentials_sanitizes_secret(self):
        with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as tf:
            tf.write(b"ID3testaudio")
            tmp_mp3 = tf.name

        secret = "gsk_super_secret_should_never_leak_999"
        try:
            resp_401 = MagicMock(status_code=401, text=f"Invalid token {secret}", headers={})
            with patch("audio_transcriber.requests.post", return_value=resp_401):
                with self.assertRaises(audio_transcriber.TranscriptionError) as ctx:
                    audio_transcriber.transcribe_chunk_with_groq(tmp_mp3, api_key=secret, max_retries=0)
            self.assertEqual(ctx.exception.category, "invalid_credentials")
            self.assertNotIn(secret, str(ctx.exception.message))
        finally:
            if os.path.exists(tmp_mp3):
                os.unlink(tmp_mp3)

    def test_build_structured_transcript_and_pdf_fallback_on_llm_failure(self):
        fake_ai = MagicMock()
        fake_ai.ask_ai.side_effect = RuntimeError("quota unavailable")

        segs = [
            {"start": 5.0, "end": 18.0, "timestamp": "00:05", "text": "Today we discuss topical antifungal counseling for fungal skin infections."},
            {"start": 620.0, "end": 640.0, "timestamp": "10:20", "text": "Remind patients to continue terbinafine for one week after symptoms resolve."},
        ]
        raw_text = "\n".join(f"[{s['timestamp']}] {s['text']}" for s in segs)

        data = audio_transcriber.build_structured_transcript(
            file_id="mock_rec_tr_1",
            title="Lecture 6 (Part 2)",
            subj_key="community",
            duration_sec=720.0,
            segments=segs,
            raw_text=raw_text,
            ai_mgr=fake_ai,
        )

        self.assertEqual(data["version"], audio_transcriber.TRANSCRIPT_VERSION)
        self.assertEqual(data["version"], "v3_en_enhanced")
        self.assertNotIn(data["version"], ("v1_whisper_clinical", "v2_simple_points"))
        self.assertEqual(data["duration_str"], "12:00")
        self.assertEqual(len(data["sections"]), 2)
        self.assertEqual(len(data["main_points"]), 2)
        self.assertEqual(data["preview_en"], "")
        self.assertEqual(data["preview_ar"], "")
        self.assertEqual(audio_transcriber.format_telegram_preview(data), "")

        with tempfile.TemporaryDirectory() as tmpdir:
            from pypdf import PdfReader
            pdf_out = os.path.join(tmpdir, "transcript.pdf")
            built = pdf_generator.build_transcript_pdf(
                pdf_out,
                {"title": "Lecture 6 (Part 2)", "subject": "Community Pharmacy", "size_mb": 9.8},
                data,
            )
            self.assertEqual(built, pdf_out)
            self.assertTrue(os.path.exists(pdf_out))
            self.assertGreater(os.path.getsize(pdf_out), 1500)
            extracted = "\n".join((p.extract_text() or "") for p in PdfReader(pdf_out).pages)
            self.assertIn("1-", extracted)
            self.assertIn("2-", extracted)
            self.assertNotIn("WHAT WAS COVERED", extracted)
            self.assertNotIn("INSTRUCTOR EMPHASIS", extracted)
            self.assertNotIn("Recording Timeline", extracted)
            self.assertNotIn("ASR Engine", extracted)
            self.assertNotIn("[Raw ASR]", extracted)

    def test_simple_numbered_points_and_arabic_reading_order_in_pdf(self):
        from pypdf import PdfReader
        mixed_point = (
            'Doctor explains Amoxicillin (أموكسيسيلين) dosing and tells students '
            '"خلي بالك من الحساسية قبل ما تكتب الدواء للمريض لأن ده مهم جداً في الامتحان والعملي" '
            'before finalizing therapy.'
        )
        rtl_mixed_point = (
            "العلاج الأول لحالات التهاب الحلق البكتيري الحاد هو Amoxicillin 500 mg "
            "كل 8 ساعات لمدة 7 أيام كاملة لأن المريض قد يعاني من مضاعفات خطيرة مثل الحمى الروماتيزمية."
        )
        pure_arabic_point = (
            "أول خطوة أساسية ومهمة داخل الصيدلية هي سؤال المريض بدقة عن وجود أي حساسية سابقة "
            "للأدوية مثل البنسلين أو السلفا، والتأكد من العمر والوزن والحالة الكلوية قبل صرف أي مضاد حيوي."
        )
        data = {
            "title": "Community Lecture 1",
            "subject_name": "Community Pharmacy",
            "duration_str": "15:00",
            "main_points": [mixed_point, rtl_mixed_point, pure_arabic_point],
        }
        with tempfile.TemporaryDirectory() as tmpdir:
            pdf_out = os.path.join(tmpdir, "arabic_order.pdf")
            pdf_generator.build_transcript_pdf(
                pdf_out,
                {"title": "Community Lecture 1", "subject": "Community Pharmacy"},
                data,
            )
            reader = PdfReader(pdf_out)
            extracted = "\n".join((p.extract_text() or "") for p in reader.pages)
            raw_stream = reader.pages[0].get_contents().get_data().decode("latin1", errors="replace")

        # 1. Zero Arabic Presentation Forms (must map cleanly to standard U+0621-064A in ToUnicode)
        self.assertFalse(any("\uFE70" <= ch <= "\uFEFF" for ch in extracted), f"Presentation forms leaked: {extracted}")
        # 2. Proper ActualText & ReversedChars PDF structure for copy-paste in compliant viewers
        self.assertIn("/ActualText", raw_stream)
        self.assertIn("/ReversedChars", raw_stream)
        # 3. Clean simple 1- / 2- / 3- numbering present without old cards
        self.assertIn("1-", extracted)
        self.assertIn("2-", extracted)
        self.assertIn("3-", extracted)
        # 4. Multi-line visual -> logical reading order preserved top-to-bottom (no upside-down lines!)
        self.assertIn("أموكسيسيلين", extracted)
        self.assertLess(extracted.index("خلي بالك"), extracted.index("الامتحان"))
        self.assertLess(extracted.index("العلاج الأول"), extracted.index("الروماتيزمية"))
        self.assertLess(extracted.index("أول خطوة"), extracted.index("مضاد حيوي"))
        # Period on pure Arabic sentence stays cleanly at end rather than prepending line 1
        self.assertTrue("أو مسكن." in extracted or "مضاد حيوي." in extracted)

    def test_split_retry_recovers_dense_block_without_raw_asr_tag(self):
        segs = [
            {"start": 0.0, "end": 10.0, "timestamp": "00:00", "text": f"Segment part {i} explaining cefuroxime."}
            for i in range(6)
        ]
        block = {
            "block_idx": 1,
            "start_sec": 0.0,
            "end_sec": 60.0,
            "time_range": "00:00 - 01:00",
            "segments": segs,
        }
        fake_ai = MagicMock()
        # First call fails (simulating dense block truncation), split halves succeed
        fake_ai.ask_ai.side_effect = [
            RuntimeError("truncated"),
            json.dumps({"section_title": "Part A", "main_points": ["Cefuroxime covers respiratory pathogens."]}),
            json.dumps({"section_title": "Part B", "main_points": ["Counsel patients to take cefuroxime with food."]}),
        ]
        res = audio_transcriber._repair_and_structure_block(block, "Pharmacy", "Lec 1", ai_mgr=fake_ai)
        self.assertTrue(res["ai_repaired"])
        self.assertNotIn("Raw ASR", res["section_title"])
        self.assertEqual(len(res["points"]), 2)
        self.assertEqual(res["points"][0]["text"], "Cefuroxime covers respiratory pathogens.")
        self.assertEqual(res["points"][1]["text"], "Counsel patients to take cefuroxime with food.")


class TestRecordingTranscriptionBotIntegration(unittest.TestCase):
    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self.orig_nav = check.NAV_STATE_FILE
        self.orig_rem = check.REMINDERS_FILE
        self.orig_i18n = i18n.STATE_FILE
        self.orig_langs = dict(i18n._user_languages)
        check.NAV_STATE_FILE = os.path.join(self._tmpdir.name, "state.json")
        check.REMINDERS_FILE = os.path.join(self._tmpdir.name, "reminders.json")
        i18n.STATE_FILE = check.NAV_STATE_FILE
        self.idx_file = os.path.join(self._tmpdir.name, "transcripts_index.json")
        self.idx_tmp = os.path.join(self._tmpdir.name, "transcripts_index_tmp.json")
        self.parts_idx = os.path.join(self._tmpdir.name, "parts_index.json")
        self.delivered_file = os.path.join(self._tmpdir.name, "delivered.json")
        with open(self.idx_file, "w", encoding="utf-8") as f:
            json.dump({}, f)

    def tearDown(self):
        check.NAV_STATE_FILE = self.orig_nav
        check.REMINDERS_FILE = self.orig_rem
        i18n.STATE_FILE = self.orig_i18n
        with i18n._lang_lock:
            i18n._user_languages.clear()
            i18n._user_languages.update(self.orig_langs)
        self._tmpdir.cleanup()

    def test_small_recording_selection_offers_transcribe_and_audio_buttons(self):
        small_rec = {
            "file_id": "rec_small_1",
            "filename": "Lec 6 Part 2.m4a",
            "title": "Lecture 6 (Part 2)",
            "size_bytes": 10_276_044,
            "size_mb": 9.8,
            "is_large": False,
            "webViewLink": "https://drive.google.com/file/d/rec_small_1/view",
            "subject_key": "community",
            "subject_name": "Community Pharmacy",
        }
        for lang_code, exp_tr, exp_aud in (
            ("en", "📝 Transcribe with AI", "🎧 Send audio file"),
            ("ar", "📝 تفريغ بالذكاء الاصطناعي (نص)", "🎧 ابعت الملف الصوتي"),
        ):
            with patch("recordings_manager.get_recording_info", return_value=small_rec), \
                 patch("i18n.get_user_lang", return_value=lang_code), \
                 patch("check.show_screen") as mock_screen:
                check.handle_recording_selection("rec_small_1", message_id=11, chat_id="1859351476")
                mock_screen.assert_called_once()
                markup = mock_screen.call_args[0][2]["inline_keyboard"]
                self.assertEqual(markup[0][0]["text"], exp_tr)
                self.assertEqual(markup[0][0]["callback_data"], "rec_tr:rec_small_1")
                self.assertEqual(markup[1][0]["text"], exp_aud)
                self.assertEqual(markup[1][0]["callback_data"], "rec_dl:rec_small_1")
                self.assertEqual(markup[2][0]["url"], "https://drive.google.com/file/d/rec_small_1/view")
                self.assertEqual(markup[3][0]["callback_data"], "rec_subj:community")

    def test_recordings_menu_marks_cached_transcript_with_badge(self):
        sample_recs = [{
            "file_id": "cached_rec_9",
            "filename": "Lec 6 Part 2.m4a",
            "title": "Lecture 6 (Part 2)",
            "size_bytes": 10_276_044,
            "size_mb": 9.8,
            "is_large": False,
        }]
        with open(self.idx_file, "w", encoding="utf-8") as f:
            json.dump({"cached_rec_9": {"pdf_tg_file_id": "tg_doc_9"}}, f)

        with patch("recordings_manager.TRANSCRIPTS_INDEX_FILE", self.idx_file), \
             patch("recordings_manager.TRANSCRIPTS_INDEX_TMP", self.idx_tmp):
            text, markup = recordings_manager.build_recordings_menu("community", sample_recs, page=0, lang="en")
            self.assertIn("📝⚡", text)
            self.assertIn("📝⚡ = cached AI transcript", text)

    def test_callback_routing_covers_all_transcription_and_download_actions(self):
        with patch("check.handle_recording_transcription") as m_tr, \
             patch("check.handle_recording_raw_text") as m_txt, \
             patch("check.handle_recording_download") as m_dl, \
             patch("check.handle_recording_selection") as m_sel, \
             patch("check.get_user_lang", return_value="en", create=True), \
             patch("i18n.get_user_lang", return_value="en"):

            check.dispatch_callback("rec_tr:fileA", message_id=1, chat_id="100", user_id="100")
            m_tr.assert_called_once_with("fileA", message_id=1, chat_id="100", creds=None, user_id="100", force_regen=False)

            check.dispatch_callback("rec_tr_force:fileA", message_id=2, chat_id="100", user_id="100")
            self.assertTrue(m_tr.call_args.kwargs["force_regen"])

            check.dispatch_callback("rec_tr_txt:fileA", message_id=3, chat_id="100", user_id="100")
            m_txt.assert_called_once_with("fileA", message_id=3, chat_id="100", creds=None, user_id="100")

            check.dispatch_callback("rec_dl:fileA", message_id=4, chat_id="100", user_id="100")
            m_dl.assert_called_once_with("fileA", message_id=4, chat_id="100", creds=None, user_id="100")

            check.dispatch_callback("rec_retry:fileA", message_id=5, chat_id="100", user_id="100")
            self.assertEqual(m_dl.call_count, 2)

            check.dispatch_callback("rec:fileA", message_id=6, chat_id="100", user_id="100")
            m_sel.assert_called_once_with("fileA", message_id=6, chat_id="100", creds=None, user_id="100")

    def test_vercel_offloads_uncached_transcription_with_gh_token(self):
        rec = {
            "file_id": "rec_v_1",
            "filename": "Pharma 2 L5.m4a",
            "title": "Lecture 5",
            "size_bytes": 80_000_000,
            "size_mb": 76.3,
            "is_large": True,
            "webViewLink": "https://drive.google.com/file/d/rec_v_1/view",
            "subject_key": "pharma2",
        }
        with patch.dict(os.environ, {"VERCEL": "1", "GH_DISPATCH_TOKEN": "ghp_mock"}, clear=False), \
             patch("check.TRANSCRIPTS_INDEX_FILE", self.idx_file), \
             patch("check.TRANSCRIPTS_INDEX_TMP", self.idx_tmp), \
             patch("recordings_manager.get_recording_info", return_value=rec), \
             patch("check.clear_reply_markup"), \
             patch("check.clear_active_menu"), \
             patch("check.send", return_value=555), \
             patch("question_job.dispatch_worker", return_value=(True, "dispatched")) as mock_disp:
            ok = check.handle_recording_transcription("rec_v_1", message_id=10, chat_id="1859351476", user_id="1859351476")

        self.assertTrue(ok)
        mock_disp.assert_called_once()
        payload = mock_disp.call_args[0][0]
        self.assertEqual(payload["file_id"], "rec_v_1")
        self.assertEqual(payload["subj_key"], "rec_tr:pharma2")
        self.assertEqual(payload["target_questions"], "555")

    def test_vercel_instant_cache_hit_and_raw_txt_delivery(self):
        rec = {
            "file_id": "rec_cached_7",
            "filename": "Para L4.m4a",
            "title": "Lecture 4",
            "size_bytes": 12_000_000,
            "size_mb": 11.4,
            "is_large": False,
            "webViewLink": "https://drive.google.com/file/d/rec_cached_7/view",
            "subject_key": "para",
        }
        raw_sample = "[00:02] Schistosoma haematobium eggs have terminal spine."
        with open(self.idx_file, "w", encoding="utf-8") as f:
            json.dump({
                "rec_cached_7": {
                    "file_id": "rec_cached_7",
                    "title": "Lecture 4",
                    "subject_key": "para",
                    "duration_str": "45:10",
                    "model": "whisper-large-v3",
                    "version": audio_transcriber.TRANSCRIPT_VERSION,
                    "pdf_tg_file_id": "BQAC_cached_pdf_123",
                    "kind": "document",
                    "preview_en": "📝 <b>Lecture 4 — Preview</b>\n• Terminal spine eggs covered.",
                    "preview_ar": "📝 <b>ملخص سريع — Lecture 4</b>\n• Terminal spine eggs covered.",
                    "raw_text_b64": audio_transcriber.compress_text_b64(raw_sample),
                }
            }, f)

        with patch.dict(os.environ, {"VERCEL": "1", "GH_DISPATCH_TOKEN": ""}, clear=False), \
             patch("check.TRANSCRIPTS_INDEX_FILE", self.idx_file), \
             patch("check.TRANSCRIPTS_INDEX_TMP", self.idx_tmp), \
             patch("recordings_manager.get_recording_info", return_value=rec), \
             patch("i18n.get_user_lang", return_value="en"), \
             patch("check.clear_reply_markup"), \
             patch("check.clear_active_menu"), \
             patch("check.set_active_menu"), \
             patch("check.send_audio_by_file_id", return_value=777) as mock_fid, \
             patch("check.send", return_value=778) as mock_send:
            ok = check.handle_recording_transcription("rec_cached_7", message_id=9, chat_id="1859351476")

        self.assertTrue(ok)
        mock_fid.assert_called_once()
        self.assertEqual(mock_fid.call_args[0][0], "BQAC_cached_pdf_123")
        mock_send.assert_not_called()
        nav_rows = mock_fid.call_args.kwargs["reply_markup"]["inline_keyboard"]
        self.assertEqual(nav_rows[0][0]["callback_data"], "rec_tr_txt:rec_cached_7")
        self.assertEqual(nav_rows[1][0]["callback_data"], "rec_dl:rec_cached_7")

        # Now tap Raw Audio Text (.txt) on Vercel -> extracts UTF-8 .txt and sends via send_document
        def fake_send_doc(path, caption=None, reply_markup=None, chat_id=None):
            with open(path, "r", encoding="utf-8") as fh:
                content = fh.read()
            self.assertIn(raw_sample, content)
            check._last_upload_meta.file_id = "BQAC_raw_txt_999"
            check._last_upload_meta.kind = "document"
            return 888

        with patch.dict(os.environ, {"VERCEL": "1"}, clear=False), \
             patch("check.TRANSCRIPTS_INDEX_FILE", self.idx_file), \
             patch("check.TRANSCRIPTS_INDEX_TMP", self.idx_tmp), \
             patch("recordings_manager.get_recording_info", return_value=rec), \
             patch("i18n.get_user_lang", return_value="en"), \
             patch("check.send_document", side_effect=fake_send_doc) as mock_doc:
            ok_txt = check.handle_recording_raw_text("rec_cached_7", chat_id="1859351476")

        self.assertTrue(ok_txt)
        mock_doc.assert_called_once()
        with open(self.idx_file, "r", encoding="utf-8") as f:
            updated = json.load(f)
        self.assertEqual(updated["rec_cached_7"]["raw_txt_tg_file_id"], "BQAC_raw_txt_999")

    def test_worker_inline_transcription_end_to_end_caches_pdf_and_cleans_temp(self):
        rec = {
            "file_id": "rec_e2e_42",
            "filename": "Micro L7.m4a",
            "title": "Lecture 7",
            "size_bytes": 15,
            "size_mb": 0.1,
            "is_large": False,
            "webViewLink": "https://drive.google.com/file/d/rec_e2e_42/view",
            "subject_key": "micro",
        }
        fake_transcript = {
            "file_id": "rec_e2e_42",
            "title": "Lecture 7",
            "subject_key": "micro",
            "subject_name": "Microbiology",
            "duration_sec": 65.0,
            "duration_str": "01:05",
            "model": "whisper-large-v3",
            "version": audio_transcriber.TRANSCRIPT_VERSION,
            "partial": False,
            "stop_reason": None,
            "executive_overview": "Covers bacterial resistance mechanisms including beta-lactamase production.",
            "sections": [{
                "section_title": "Beta-Lactamase Resistance",
                "time_range": "00:00 - 01:05",
                "points": [
                    {"timestamp": "00:10", "text": "Extended-spectrum beta-lactamases hydrolyze oxyimino-cephalosporins."},
                ],
                "key_terms": ["ESBL", "Cephalosporins"],
                "doctor_emphasis": ["Know which drugs resist ESBL hydrolysis."],
            }],
            "all_key_terms": ["ESBL", "Cephalosporins"],
            "all_doctor_emphasis": ["Know which drugs resist ESBL hydrolysis."],
            "raw_transcript": "[00:10] ESBL hydrolyze cephalosporins.",
            "preview_en": "📝 <b>Lecture 7 — AI Transcript Preview</b>\n• Covers ESBL resistance.",
            "preview_ar": "📝 <b>معاينة التفريغ — Lecture 7</b>\n• يغطي مقاومة ESBL.",
        }

        def fake_dl(fid, dest_path, **kwargs):
            with open(dest_path, "wb") as fh:
                fh.write(b"fake_m4a_binary")
            return dest_path

        def fake_send_doc(path, caption=None, reply_markup=None, chat_id=None):
            from pypdf import PdfReader
            self.assertTrue(os.path.exists(path))
            self.assertGreater(os.path.getsize(path), 1000)
            extracted = "\n".join((p.extract_text() or "") for p in PdfReader(path).pages)
            self.assertIn("1-", extracted)
            self.assertIn("Extended-spectrum beta-lactamases", extracted)
            self.assertNotIn("[00:10]", extracted)
            self.assertNotIn("WHAT WAS COVERED", extracted)
            self.assertIsNotNone(reply_markup)
            self.assertEqual(reply_markup["inline_keyboard"][0][0]["callback_data"], "rec_tr_txt:rec_e2e_42")
            check._last_upload_meta.file_id = "BQAC_new_pdf_42"
            check._last_upload_meta.kind = "document"
            return 901

        with patch.dict(os.environ, {"VERCEL": "1", "REC_TRANSCRIBE_INLINE": "1"}, clear=False), \
             patch("check.TRANSCRIPTS_INDEX_FILE", self.idx_file), \
             patch("check.TRANSCRIPTS_INDEX_TMP", self.idx_tmp), \
             patch("recordings_manager.get_recording_info", return_value=rec), \
             patch("check._download_drive_file_to_path", side_effect=fake_dl), \
             patch("audio_transcriber.transcribe_recording_pipeline", return_value=fake_transcript), \
             patch("check.send", return_value=900) as mock_send, \
             patch("check.edit_message_text_raw"), \
             patch("check.delete_message"), \
             patch("check.send_chat_action"), \
             patch("check.set_active_menu"), \
             patch("check.send_document", side_effect=fake_send_doc):
            ok = check.handle_recording_transcription("rec_e2e_42", chat_id="1859351476", user_id="1859351476")

        self.assertTrue(ok)
        # Only called once for initial preparing message; ZERO accompanying preview message sent
        self.assertEqual(mock_send.call_count, 1)
        with open(self.idx_file, "r", encoding="utf-8") as f:
            cached = json.load(f)
        self.assertIn("rec_e2e_42", cached)
        self.assertEqual(cached["rec_e2e_42"]["pdf_tg_file_id"], "BQAC_new_pdf_42")
        self.assertEqual(cached["rec_e2e_42"]["preview_en"], "")
        self.assertEqual(cached["rec_e2e_42"]["preview_ar"], "")
        self.assertEqual(
            audio_transcriber.decompress_text_b64(cached["rec_e2e_42"]["raw_text_b64"]),
            "[00:10] ESBL hydrolyze cephalosporins.",
        )

    def test_no_preview_message_sent_across_all_six_subjects(self):
        for subj in ("pharma2", "community", "micro", "para", "biochem", "clin"):
            fid = f"rec_{subj}_99"
            rec = {
                "file_id": fid,
                "filename": f"{subj} Lec 1.m4a",
                "title": "Lecture 1",
                "size_bytes": 5_000_000,
                "size_mb": 4.8,
                "is_large": False,
                "webViewLink": f"https://drive.google.com/file/d/{fid}/view",
                "subject_key": subj,
            }
            with open(self.idx_file, "w", encoding="utf-8") as f:
                json.dump({
                    fid: {
                        "file_id": fid,
                        "title": "Lecture 1",
                        "subject_key": subj,
                        "duration_str": "20:00",
                        "version": audio_transcriber.TRANSCRIPT_VERSION,
                        "pdf_tg_file_id": f"BQAC_{subj}",
                        "preview_en": "stale preview should not be sent",
                        "preview_ar": "معاينة قديمة",
                    }
                }, f)

            for user_lang in ("en", "ar"):
                with patch.dict(os.environ, {"VERCEL": "1", "GH_DISPATCH_TOKEN": ""}, clear=False), \
                     patch("check.TRANSCRIPTS_INDEX_FILE", self.idx_file), \
                     patch("check.TRANSCRIPTS_INDEX_TMP", self.idx_tmp), \
                     patch("recordings_manager.get_recording_info", return_value=rec), \
                     patch("i18n.get_user_lang", return_value=user_lang), \
                     patch("check.clear_reply_markup"), \
                     patch("check.clear_active_menu"), \
                     patch("check.set_active_menu"), \
                     patch("check.send_audio_by_file_id", return_value=701) as mock_fid, \
                     patch("check.send") as mock_send:
                    ok = check.handle_recording_transcription(fid, chat_id="1859351476")
                self.assertTrue(ok, msg=f"Failed for {subj} ({user_lang})")
                mock_fid.assert_called_once()
                self.assertIsNotNone(mock_fid.call_args.kwargs.get("reply_markup"))
                mock_send.assert_not_called()

    def test_stale_v1_cached_transcript_is_invalidated(self):
        rec = {
            "file_id": "rec_v1_old",
            "filename": "Old.m4a",
            "title": "Lecture 1",
            "size_bytes": 5_000_000,
            "size_mb": 4.8,
            "is_large": False,
            "webViewLink": "https://drive.google.com/file/d/rec_v1_old/view",
            "subject_key": "community",
        }
        with open(self.idx_file, "w", encoding="utf-8") as f:
            json.dump({
                "rec_v1_old": {
                    "file_id": "rec_v1_old",
                    "version": "v1_whisper_clinical",
                    "pdf_tg_file_id": "BQAC_stale_v1",
                }
            }, f)

        with patch.dict(os.environ, {"VERCEL": "1", "GH_DISPATCH_TOKEN": "ghp_tok"}, clear=False), \
             patch("check.TRANSCRIPTS_INDEX_FILE", self.idx_file), \
             patch("check.TRANSCRIPTS_INDEX_TMP", self.idx_tmp), \
             patch("recordings_manager.get_recording_info", return_value=rec), \
             patch("check.send_audio_by_file_id") as mock_fid, \
             patch("check.send", return_value=505), \
             patch("question_job.dispatch_worker", return_value=(True, "ok")) as mock_disp:
            ok = check.handle_recording_transcription("rec_v1_old", chat_id="1859351476")

        self.assertTrue(ok)
        mock_fid.assert_not_called()
        mock_disp.assert_called_once()

    def test_worker_entrypoint_dispatches_rec_tr_force(self):
        saved_inline = os.environ.get("QUESTIONS_WORKER_INLINE")
        try:
            import run_questions_worker
            with patch("question_job.JobTrace"), \
                 patch("check.handle_recording_transcription", return_value=True) as mock_handler:
                rc = run_questions_worker.run_worker(
                    file_id="f123",
                    subj_key="rec_tr_force:pharma2",
                    chat_id="1859351476",
                    user_id="1859351476",
                    lang="en",
                    target_questions=321,
                    allow_broad=False,
                )
        finally:
            if saved_inline is None:
                os.environ.pop("QUESTIONS_WORKER_INLINE", None)
            else:
                os.environ["QUESTIONS_WORKER_INLINE"] = saved_inline
            os.environ.pop("REC_TRANSCRIBE_INLINE", None)
            os.environ.pop("RECORDINGS_WORKER_INLINE", None)

        self.assertEqual(rc, 0)
        mock_handler.assert_called_once_with(
            "f123",
            chat_id="1859351476",
            user_id="1859351476",
            force_regen=True,
            existing_status_msg_id=321,
        )

    def test_auto_refresh_attaches_transcribe_buttons_to_new_recording_alerts(self):
        fake_drive = MagicMock()
        mock_file = {
            "id": "new_rec_777",
            "name": "Lec 8 Counseling.m4a",
            "size": "15728640",
            "webViewLink": "https://drive.google.com/file/d/new_rec_777/view",
        }
        fake_drive.files.return_value.list.return_value.execute.return_value = {"files": [mock_file]}

        with patch("check.get_credentials", return_value=MagicMock()), \
             patch("check.load_seen", return_value=["already_initialized"]), \
             patch("check.save_seen"), \
             patch("check.build") as mock_build, \
             patch("check.premium_drive_manager.get_monitored_drive_folders", return_value=[]), \
             patch("recordings_manager.fetch_subject_recordings"), \
             patch("check.send") as mock_send:
            def _svc(name, ver, credentials=None):
                if name == "drive":
                    return fake_drive
                m = MagicMock()
                m.users.return_value.messages.return_value.list.return_value.execute.return_value = {"messages": []}
                m.courses.return_value.list.return_value.execute.return_value = {"courses": []}
                m.events.return_value.list.return_value.execute.return_value = {"items": []}
                return m
            mock_build.side_effect = _svc

            res = check.run_auto_refresh(chat_id="1859351476", force=False)

        self.assertEqual(res["status"], "ok")
        audio_calls = [
            c for c in mock_send.call_args_list
            if "New Lecture Recording Available" in (c[0][0] if c[0] else "")
        ]
        self.assertTrue(audio_calls)
        kb = audio_calls[0].kwargs["reply_markup"]["inline_keyboard"][0]
        self.assertEqual(kb[0]["callback_data"], "rec_tr:new_rec_777")
        self.assertEqual(kb[1]["callback_data"], "rec:new_rec_777")

    def test_clean_whisper_segments_drops_low_logprob_and_phantom_hallucinations(self):
        raw_segs = [
            {"start": 0.0, "end": 4.0, "text": "سوف نطلق لكم هذه الادم يساوادل", "no_speech_prob": 0.07, "avg_logprob": -1.58, "compression_ratio": 2.1},
            {"start": 4.0, "end": 8.0, "text": "Спасибо за просмотр", "no_speech_prob": 0.10, "avg_logprob": -0.45, "compression_ratio": 1.0},
            {"start": 8.0, "end": 12.0, "text": "Thank you for watching.", "no_speech_prob": 0.05, "avg_logprob": -0.50, "compression_ratio": 1.0},
            {"start": 10.0, "end": 12.0, "text": "ترجمة نانسي قنقر", "no_speech_prob": 0.05, "avg_logprob": -0.50, "compression_ratio": 1.0},
            {"start": 12.0, "end": 16.0, "text": "Unclear student whisper noise", "no_speech_prob": 0.78, "avg_logprob": -0.99, "compression_ratio": 1.1},
            {"start": 16.0, "end": 24.0, "text": "Never use hydrocortisone alone in fungal intertrigo.", "no_speech_prob": 0.05, "avg_logprob": -0.42, "compression_ratio": 1.2},
        ]
        cleaned = audio_transcriber.clean_whisper_segments(raw_segs, offset_sec=0.0)
        self.assertEqual(len(cleaned), 1)
        self.assertIn("Never use hydrocortisone alone", cleaned[0]["text"])

    def test_strict_english_enforcement_translates_leaked_arabic_and_builds_clean_pdf(self):
        from pypdf import PdfReader
        segs = [
            {"start": 0.0, "end": 10.0, "timestamp": "00:00", "text": "استخدم terbinafine مع hydrocortisone لو فيه التهاب."},
        ]
        fake_ai = MagicMock()
        # First call leaks Arabic in JSON; second batch translation call turns it into 100% English + drops garble ""
        fake_ai.ask_ai.side_effect = [
            json.dumps({
                "section_title": "علاج فطريات القدم (Tinea Pedis)",
                "main_points": [
                    "Combine hydrocortisone with an antifungal agent when severe inflammation is present (لو في التهاب).",
                    "Visual drug (الديجر الصوري) garble noise fragment.",
                    "يجب استخدام مضاد فطريات موضعي مع التينيا بديس لمدة سبعة أيام.",
                ],
            }),
            json.dumps({
                "translations": {
                    "0": "Tinea Pedis Management",
                    "1": "Combine hydrocortisone with an antifungal agent when severe inflammation is present.",
                    "2": "",
                    "3": "Apply a topical antifungal for tinea pedis for 7 days.",
                }
            }),
        ]

        data = audio_transcriber.build_structured_transcript(
            file_id="strict_en_1",
            title="Lecture 6 (Part 2)",
            subj_key="community",
            duration_sec=185.0,
            segments=segs,
            raw_text="raw",
            ai_mgr=fake_ai,
        )

        self.assertEqual(fake_ai.ask_ai.call_count, 2)
        self.assertEqual(len(data["main_points"]), 2)
        for pt in data["main_points"]:
            self.assertFalse(audio_transcriber._has_arabic_script(pt), f"Arabic leaked into point: {pt}")
        self.assertIn("Apply a topical antifungal for tinea pedis for 7 days.", data["main_points"])

        with tempfile.TemporaryDirectory() as tmpdir:
            pdf_out = os.path.join(tmpdir, "strict_en.pdf")
            pdf_generator.build_transcript_pdf(
                pdf_out,
                {"title": "Lecture 6 (Part 2)", "subject": "Community Pharmacy"},
                data,
            )
            extracted = "\n".join((p.extract_text() or "") for p in PdfReader(pdf_out).pages)
            self.assertFalse(audio_transcriber._has_arabic_script(extracted), f"Arabic leaked into PDF: {extracted}")
            self.assertIn("1-", extracted)
            self.assertIn("2-", extracted)
            self.assertNotIn("3-", extracted)

    def test_audio_enhancer_filter_and_64k_bitrate_used(self):
        fake_res = MagicMock(returncode=0)
        with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as tf:
            tf.write(b"ID3ok")
            out_path = tf.name
        try:
            with patch("audio_transcriber.subprocess.run", return_value=fake_res) as mock_run:
                ok = audio_transcriber._encode_speech_slice("ffmpeg", "in.m4a", out_path, 0.0, 10.0)
            self.assertTrue(ok)
            cmd = mock_run.call_args[0][0]
            self.assertIn(audio_transcriber.AUDIO_ENHANCE_FILTER, cmd)
            self.assertIn("64k", cmd)
        finally:
            if os.path.exists(out_path):
                os.unlink(out_path)

    def test_audit_and_refine_removes_defects_and_contradictions(self):
        fake_ai = MagicMock()
        fake_ai.ask_ai.return_value = json.dumps({
            "verified_points": [
                "Hydrocortisone decreases local inflammation but must never be used alone in tinea pedis.",
                "Zinc undecylenate is a second-line astringent option used for up to four weeks.",
            ]
        })
        draft = [
            "Hydrocortisone decreases local inflammation but must never be used alone in tinea pedis.",
            "Most hydrocortisone creams contain 80% active steroid.",
            "Pesticides quickly, just a change. Are you with me, kids?",
            "Zinc undecylenate is a second-line astringent option used for up to four weeks.",
        ]
        verified = audio_transcriber._audit_and_refine_transcript_points(
            draft, "Community Pharmacy", "Lecture 6 (Part 2)", ai_mgr=fake_ai
        )
        self.assertEqual(len(verified), 2)
        self.assertFalse(any("80%" in p or "Pesticides" in p for p in verified))


if __name__ == "__main__":
    unittest.main()
