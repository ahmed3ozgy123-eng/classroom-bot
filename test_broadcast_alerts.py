"""
test_broadcast_alerts.py
========================
Regression tests ensuring Classroom/Drive/Calendar/Gmail alerts in run_auto_refresh()
broadcast to ALL active subscribers (not only owner or /refresh caller), and that
Vercel serverless subscriber sync & webhook owner-isolation behave safely.
"""

import io
import json
import os
import tempfile
import time
import unittest
from unittest.mock import MagicMock, patch

import api.index as webhook_index
import check


class _DummyResp:
    def __init__(self, status=204):
        self.status = status

    def getcode(self):
        return self.status

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def _mock_google_services(
    courses=None,
    anns=None,
    works=None,
    mats=None,
    cal_items=None,
    drive_files=None,
    gmail_msgs=None,
):
    courses = courses if courses is not None else [{"id": "c1", "name": "Community Pharmacy (PPC 501)"}]
    anns = anns if anns is not None else []
    works = works if works is not None else []
    mats = mats if mats is not None else []
    cal_items = cal_items if cal_items is not None else []
    drive_files = drive_files if drive_files is not None else []
    gmail_msgs = gmail_msgs if gmail_msgs is not None else []

    def _build(svc, ver, credentials=None):
        m = MagicMock()
        if svc == "classroom":
            m.courses.return_value.list.return_value.execute.return_value = {"courses": courses}
            m.courses.return_value.announcements.return_value.list.return_value.execute.return_value = {"announcements": anns}
            m.courses.return_value.courseWork.return_value.list.return_value.execute.return_value = {"courseWork": works}
            m.courses.return_value.courseWorkMaterials.return_value.list.return_value.execute.return_value = {"courseWorkMaterial": mats}
        elif svc == "calendar":
            m.events.return_value.list.return_value.execute.return_value = {"items": cal_items}
        elif svc == "drive":
            m.files.return_value.list.return_value.execute.return_value = {"files": drive_files}
        elif svc == "gmail":
            m.users.return_value.messages.return_value.list.return_value.execute.return_value = {
                "messages": [{"id": g["id"]} for g in gmail_msgs]
            }
            def _get_msg(userId="me", id="", format="full"):
                gm = MagicMock()
                match = next((x for x in gmail_msgs if x["id"] == id), {})
                gm.execute.return_value = match
                return gm
            m.users.return_value.messages.return_value.get.side_effect = _get_msg
        return m

    return _build


class TestBroadcastAlerts(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.rem_file = os.path.join(self.tmp.name, "reminders.json")
        self.rem_tmp_file = os.path.join(self.tmp.name, "reminders_tmp.json")
        self.state_file = os.path.join(self.tmp.name, "state.json")
        self.seen_file = os.path.join(self.tmp.name, "seen.json")
        self.sync_tmp_file = os.path.join(self.tmp.name, "synced_subs.json")

        self.orig_rem = check.REMINDERS_FILE
        self.orig_rem_tmp = check.REMINDERS_TMP_FILE
        self.orig_state = check.NAV_STATE_FILE
        self.orig_seen = check.SEEN_FILE
        self.orig_sync_tmp = check.SUBSCRIBER_SYNC_TMP_FILE
        self.orig_chat_id = check.CHAT_ID
        self.orig_last_refresh = check._last_auto_refresh_time

        check.REMINDERS_FILE = self.rem_file
        check.REMINDERS_TMP_FILE = self.rem_tmp_file
        check.NAV_STATE_FILE = self.state_file
        check.SEEN_FILE = self.seen_file
        check.SUBSCRIBER_SYNC_TMP_FILE = self.sync_tmp_file
        check.CHAT_ID = "100001"
        check._last_auto_refresh_time = 0

        with open(self.state_file, "w", encoding="utf-8") as f:
            json.dump({"user_languages": {}, "active_menus": {}}, f)
        with open(self.rem_file, "w", encoding="utf-8") as f:
            json.dump({
                "enabled": True,
                "subscribers": {
                    "100001": {"enabled": True},
                    "200002": {"enabled": True},
                    "300003": {"enabled": True},
                    "400004": {"enabled": False},
                },
                "sent": {},
            }, f)

    def tearDown(self):
        check.REMINDERS_FILE = self.orig_rem
        check.REMINDERS_TMP_FILE = self.orig_rem_tmp
        check.NAV_STATE_FILE = self.orig_state
        check.SEEN_FILE = self.orig_seen
        check.SUBSCRIBER_SYNC_TMP_FILE = self.orig_sync_tmp
        check.CHAT_ID = self.orig_chat_id
        check._last_auto_refresh_time = self.orig_last_refresh
        self.tmp.cleanup()

    def test_01_announcement_and_materials_broadcast_to_all_active_subscribers(self):
        anns = [{"id": "ann_1", "text": "Results are posted!", "alternateLink": "https://classroom.google.com/c/1/p/1"}]
        works = [{"id": "w_1", "title": "Lab Report", "alternateLink": "https://classroom.google.com/c/1/a/1"}]
        mats = [{"id": "m_1", "title": "Lecture 5 Slides", "alternateLink": "https://classroom.google.com/c/1/m/1"}]
        build_fn = _mock_google_services(anns=anns, works=works, mats=mats)

        with patch("check.get_credentials", return_value=MagicMock()), \
             patch("check.load_seen", return_value=["seeded"]), \
             patch("check.save_seen"), \
             patch("check.build", side_effect=build_fn), \
             patch("check.premium_drive_manager.get_monitored_drive_folders", return_value=[]), \
             patch("recordings_manager.fetch_subject_recordings", return_value=[]), \
             patch("check.from_calendar", return_value=([], None)), \
             patch("check.send", return_value=42) as mock_send:
            res = check.run_auto_refresh(force=True)

        self.assertEqual(res["status"], "ok")
        self.assertEqual(res["alerts_count"], 3)
        self.assertEqual(res["recipients_count"], 3)
        self.assertEqual(res["ok_sends"], 9)

        ann_targets = [c.kwargs.get("chat_id") for c in mock_send.call_args_list if "New Classroom Announcement" in c.args[0]]
        self.assertEqual(sorted(ann_targets), ["100001", "200002", "300003"])
        self.assertNotIn("400004", ann_targets)

    def test_02_fault_isolation_continues_past_blocked_or_raising_user(self):
        anns = [{"id": "ann_2", "text": "Urgent update", "alternateLink": "https://classroom.google.com/c/1/p/2"}]
        build_fn = _mock_google_services(anns=anns)
        delivered = []

        def fake_send(text, reply_markup=None, disable_web_page_preview=True, chat_id=None):
            if chat_id == "100001":
                raise RuntimeError("transient network failure")
            if chat_id == "200002":
                return None  # e.g., Telegram HTTP 403 bot blocked
            delivered.append(chat_id)
            return 99

        with patch("check.get_credentials", return_value=MagicMock()), \
             patch("check.load_seen", return_value=["seeded"]), \
             patch("check.save_seen"), \
             patch("check.build", side_effect=build_fn), \
             patch("check.premium_drive_manager.get_monitored_drive_folders", return_value=[]), \
             patch("recordings_manager.fetch_subject_recordings", return_value=[]), \
             patch("check.from_calendar", return_value=([], None)), \
             patch("check.send", side_effect=fake_send):
            res = check.run_auto_refresh(force=True)

        self.assertEqual(delivered, ["300003"])
        self.assertEqual(res["recipients_count"], 3)
        self.assertEqual(res["ok_sends"], 1)

    def test_03_refresh_by_single_user_still_broadcasts_to_everyone(self):
        anns = [{"id": "ann_3", "text": "Quiz moved to Sunday", "alternateLink": "https://classroom.google.com/c/1/p/3"}]
        build_fn = _mock_google_services(anns=anns)

        with patch("check.get_credentials", return_value=MagicMock()), \
             patch("check.load_seen", return_value=["seeded"]), \
             patch("check.save_seen"), \
             patch("check.build", side_effect=build_fn), \
             patch("check.premium_drive_manager.get_monitored_drive_folders", return_value=[]), \
             patch("recordings_manager.fetch_subject_recordings", return_value=[]), \
             patch("check.from_calendar", return_value=([], None)), \
             patch("check.send", return_value=55) as mock_send:
            res = check.run_auto_refresh(force=True, chat_id="200002")

        targets = sorted(c.kwargs.get("chat_id") for c in mock_send.call_args_list if "New Classroom Announcement" in c.args[0])
        self.assertEqual(targets, ["100001", "200002", "300003"])
        self.assertEqual(res["alerts_count"], 1)

    def test_04_empty_classroom_still_loads_reminders_and_broadcasts_drive_gmail(self):
        drive_files = [{"id": "df1", "name": "Lecture 9.pdf", "mimeType": "application/pdf", "size": "2048"}]
        gmail_msgs = [{
            "id": "gm1",
            "snippet": "Room changed to Hall B",
            "payload": {"headers": [{"name": "From", "value": "Dr. Ahmed"}, {"name": "Subject", "value": "Hall change"}]},
        }]
        build_fn = _mock_google_services(courses=[], drive_files=drive_files, gmail_msgs=gmail_msgs)

        with patch("check.get_credentials", return_value=MagicMock()), \
             patch("check.load_seen", return_value=["seeded"]), \
             patch("check.save_seen"), \
             patch("check.build", side_effect=build_fn), \
             patch("check.premium_drive_manager.get_monitored_drive_folders", return_value=[]), \
             patch("recordings_manager.fetch_subject_recordings", return_value=[]), \
             patch("check.from_calendar", return_value=([], None)), \
             patch("check.send", return_value=7) as mock_send:
            res = check.run_auto_refresh(force=True)

        self.assertEqual(res["status"], "ok")
        gmail_targets = sorted(c.kwargs.get("chat_id") for c in mock_send.call_args_list if "New Faculty Email" in c.args[0])
        drive_targets = sorted(set(c.kwargs.get("chat_id") for c in mock_send.call_args_list if "New Lecture File Uploaded" in c.args[0]))
        self.assertEqual(gmail_targets, ["100001", "200002", "300003"])
        self.assertEqual(drive_targets, ["100001", "200002", "300003"])

    def test_05_global_kill_switch_and_extra_broadcast_chat_id(self):
        with open(self.rem_file, "w", encoding="utf-8") as f:
            json.dump({"enabled": False, "subscribers": {"100001": {"enabled": True}}, "sent": {}}, f)
        self.assertEqual(check.get_alert_broadcast_recipients(fallback_chat="100001"), [])

        with open(self.rem_file, "w", encoding="utf-8") as f:
            json.dump({"enabled": True, "subscribers": {"100001": {"enabled": True}, "400004": {"enabled": False}}, "sent": {}}, f)
        with patch.dict(os.environ, {"BROADCAST_CHAT_ID": "-100999888777", "EXTRA_CHAT_IDS": "500005,400004,bad_id"}, clear=False):
            recs = check.get_alert_broadcast_recipients()
        self.assertEqual(recs, ["-100999888777", "100001", "500005"])

    def test_06_load_reminders_overlays_newer_tmp_file_for_vercel(self):
        time.sleep(0.02)
        with open(self.rem_tmp_file, "w", encoding="utf-8") as f:
            json.dump({
                "enabled": True,
                "subscribers": {
                    "200002": {"enabled": False},
                    "555555": {"enabled": True},
                },
                "sent": {},
            }, f)
        rem = check.load_reminders()
        subs = rem["subscribers"]
        self.assertTrue(subs["100001"]["enabled"])   # preserved from base REMINDERS_FILE
        self.assertFalse(subs["200002"]["enabled"])  # overlaid from newer /tmp file
        self.assertTrue(subs["555555"]["enabled"])   # newly registered on /tmp file

    def test_07_sync_subscriber_to_github_guards_and_deduplicates(self):
        calls = []

        def fake_urlopen(req, timeout=4):
            calls.append(json.loads(req.data.decode("utf-8")))
            return _DummyResp(204)

        # Invalid chat_id rejected
        self.assertEqual(check.sync_subscriber_to_github("abc", True, opener=fake_urlopen), (False, "invalid_chat_id"))
        # Skipped when non-serverless
        with patch.dict(os.environ, {"GH_DISPATCH_TOKEN": "tok", "VERCEL": "", "SUBSCRIBER_SYNC_FORCE": ""}, clear=False):
            self.assertEqual(check.sync_subscriber_to_github("777777", True, opener=fake_urlopen), (False, "skipped_non_serverless"))
        # Already persisted in REMINDERS_FILE -> no API call
        with patch.dict(os.environ, {"GH_DISPATCH_TOKEN": "tok", "VERCEL": "1"}, clear=False):
            self.assertEqual(check.sync_subscriber_to_github("200002", True, opener=fake_urlopen), (False, "already_persisted"))
            # New subscriber -> dispatches once
            self.assertEqual(check.sync_subscriber_to_github("777777", True, opener=fake_urlopen), (True, "ok"))
            # Repeat same state -> cached in /tmp, zero extra calls
            self.assertEqual(check.sync_subscriber_to_github("777777", True, opener=fake_urlopen), (False, "already_synced"))
            # Toggle off -> dispatches update
            self.assertEqual(check.sync_subscriber_to_github("777777", False, opener=fake_urlopen), (True, "ok"))

        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0]["inputs"], {"chat_id": "777777", "enabled": "true"})
        self.assertEqual(calls[1]["inputs"], {"chat_id": "777777", "enabled": "false"})

    def test_08_webhook_never_mutates_owner_chat_id_or_spawns_tmp_refresh(self):
        check.CHAT_ID = "100001"
        with patch.object(check, "register_reminder_subscriber") as mock_reg, \
             patch.object(check, "dispatch_command") as mock_cmd, \
             patch.object(check, "dispatch_callback") as mock_cb, \
             patch.object(check, "answer_callback_query"):
            webhook_index._process_webhook_update({
                "update_id": 10,
                "message": {"chat": {"id": 999888}, "from": {"id": 999888}, "text": "/start"},
            })
            webhook_index._process_webhook_update({
                "update_id": 11,
                "callback_query": {
                    "id": "cb9",
                    "data": "nav:main",
                    "from": {"id": 777666},
                    "message": {"chat": {"id": 777666}, "message_id": 5},
                },
            })
            self.assertEqual(check.CHAT_ID, "100001")
            mock_reg.assert_any_call("999888", user_id="999888")
            mock_reg.assert_any_call("777666", user_id="777666")
            mock_cmd.assert_called_once()
            mock_cb.assert_called_once()

        # Verify do_POST does not invoke check.run_auto_refresh
        h = webhook_index.handler.__new__(webhook_index.handler)
        payload = json.dumps({"update_id": 12, "message": {"chat": {"id": 999888}, "from": {"id": 999888}, "text": "/help"}}).encode("utf-8")
        h.headers = {"Content-Length": str(len(payload))}
        h.rfile = io.BytesIO(payload)
        h.wfile = io.BytesIO()
        h.send_response = MagicMock()
        h.end_headers = MagicMock()
        with patch.object(webhook_index, "_process_webhook_update"), \
             patch.object(check, "run_auto_refresh") as mock_refresh:
            h.do_POST()
            mock_refresh.assert_not_called()

    def test_09_owner_stats_command_counts_and_blocks_non_owner(self):
        now_ts = time.time()
        with open(self.rem_file, "w", encoding="utf-8") as f:
            json.dump({
                "enabled": True,
                "subscribers": {
                    "100001": {"enabled": True, "last_seen": now_ts - 600},
                    "200002": {"enabled": True, "last_seen": now_ts - 3 * 86400},
                    "300003": {"enabled": False, "updated_at": now_ts - 100},
                },
                "sent": {},
            }, f)

        # Non-owner is blocked
        with patch.object(check, "send") as mock_send:
            check.handle_owner_stats(chat_id="200002", user_id="200002")
            mock_send.assert_called_once()
            self.assertIn("Unauthorized", mock_send.call_args.args[0])

        # Empty CHAT_ID also denies (fail closed)
        check.CHAT_ID = ""
        with patch.object(check, "send") as mock_send:
            check.handle_owner_stats(chat_id="100001", user_id="100001")
            self.assertIn("Unauthorized", mock_send.call_args.args[0])

        # Owner gets accurate aggregate counts without leaking raw subscriber IDs
        check.CHAT_ID = "100001"
        with patch.object(check, "send") as mock_send, \
             patch.object(check.i18n, "has_user_set_lang", return_value=True), \
             patch.object(check.i18n, "get_user_lang", return_value="en"), \
             patch.object(check.user_allowance_manager, "get_premium_user_ids", return_value={"100001"}), \
             patch.dict(os.environ, {"BROADCAST_CHAT_ID": "-100999888777", "EXTRA_CHAT_IDS": ""}, clear=False):
            check.dispatch_command("/stats", chat_id="100001", user_id="100001")
            msg = mock_send.call_args.args[0]
            self.assertIn("Total recorded:</b> 3", msg)
            self.assertIn("Alerts enabled:</b> 2", msg)
            self.assertIn("Opted out (/reminders off):</b> 1", msg)
            self.assertIn("Active (last 24h):</b> 2", msg)
            self.assertIn("Active (last 7d):</b> 3", msg)
            self.assertIn("Premium users:</b> 1", msg)
            self.assertIn("Extra broadcast targets:</b> 1", msg)
            self.assertNotIn("200002", msg)
            self.assertNotIn("300003", msg)

        # Remote GitHub merge on Vercel picks up newly synced users not yet bundled
        remote_payload = {
            "enabled": True,
            "subscribers": {
                "100001": {"enabled": True, "last_seen": now_ts - 600},
                "200002": {"enabled": True, "last_seen": now_ts - 3 * 86400},
                "300003": {"enabled": False, "updated_at": now_ts - 100},
                "888888": {"enabled": True, "updated_at": now_ts - 30},
            },
        }
        with patch.object(check, "_fetch_remote_reminders_subscribers", return_value=remote_payload), \
             patch.object(check.i18n, "get_user_lang", return_value="ar"), \
             patch.object(check, "send") as mock_send:
            check.handle_owner_stats(chat_id="100001", user_id="100001")
            msg_ar = mock_send.call_args.args[0]
            self.assertIn("إجمالي المسجلين:</b> 4", msg_ar)
            self.assertIn("مفعّل لهم التنبيهات:</b> 3", msg_ar)
            self.assertIn("GitHub live + local", msg_ar)
            self.assertNotIn("888888", msg_ar)


if __name__ == "__main__":
    unittest.main()
