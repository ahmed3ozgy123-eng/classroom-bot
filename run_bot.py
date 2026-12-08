import json, os, sys, time, urllib.parse, urllib.request, threading
from dotenv import load_dotenv

# Load local environment
load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"))
from googleapiclient.discovery import build
import check
import lecture_summarizer

TOKEN = (os.getenv("TELEGRAM_BOT_TOKEN") or os.getenv("BOT_TOKEN") or "").strip()
CHAT_ID = str(os.getenv("CHAT_ID", "")).strip()
TG = f"https://api.telegram.org/bot{TOKEN}"

print("=" * 55)
print(" 🤖 Classroom Telegram Bot — Fast Laptop Runner")
print(" ⚡ Responds to /quiz, lecture summaries, recordings & reminders!")
print(" 🔄 Auto-refreshing every 5 minutes: Classrooms, Gmail, Calendar, Drive")
print(" Press Ctrl+C in this window anytime to stop.")
print("=" * 55)

# Reset any webhook so long polling receives messages immediately
try:
    urllib.request.urlopen(f"{TG}/deleteWebhook")
except Exception:
    pass

# Ensure Telegram menu has commands
try:
    cmds = json.dumps([
        {"command": "quiz", "description": "Nearest quiz and schedule"},
        {"command": "recordings", "description": "Downloadable lecture recordings"},
        {"command": "refresh", "description": "Auto-refresh Classroom, Gmail, Calendar & Drive"},
        {"command": "pharma2", "description": "Pharma II lecture summary & PDF"},
        {"command": "micro", "description": "Microbiology lecture summary & PDF"},
        {"command": "para", "description": "Parasitology lecture summary & PDF"},
        {"command": "community", "description": "Community Pharmacy summary & PDF"},
        {"command": "phytochem", "description": "Phytochemistry summary & PDF"},
        {"command": "ptc505", "description": "Dosage Forms 3 summary & PDF"},
        {"command": "reminders", "description": "Manage deadline reminders"},
        {"command": "feedback", "description": "Share feedback or report an issue"},
        {"command": "help", "description": "Show available commands"}
    ])
    urllib.request.urlopen(f"{TG}/setMyCommands", urllib.parse.urlencode({"commands": cmds, "scope": json.dumps({"type": "default"})}).encode())
    urllib.request.urlopen(f"{TG}/setMyCommands", urllib.parse.urlencode({"commands": cmds, "scope": json.dumps({"type": "all_private_chats"})}).encode())
    urllib.request.urlopen(f"{TG}/setChatMenuButton", urllib.parse.urlencode({"menu_button": json.dumps({"type": "commands"})}).encode())
except Exception:
    pass

print("Connecting to Google Services (Classroom, Calendar, Drive, Gmail)...")
creds = check.get_credentials()
service = build("classroom", "v1", credentials=creds)

# Background 5-minute Auto-Refresher Thread
def auto_refresh_worker():
    print("🔄 Auto-refresher background thread active (checks every 5 minutes).")
    while True:
        try:
            res = check.run_auto_refresh()
            print(f"[{time.strftime('%H:%M:%S')}] 🔄 5-min auto-refresh: status={res.get('status')}, alerts_sent={res.get('alerts_count', 0)}")
        except Exception as e:
            print(f"[{time.strftime('%H:%M:%S')}] Auto-refresh cycle notice:", e)
        time.sleep(300)

ref_thread = threading.Thread(target=auto_refresh_worker, daemon=True)
ref_thread.start()

print("Ready! Listening for Telegram commands...")

offset = 0
offset_file = os.path.join(os.path.dirname(os.path.abspath(__file__)), "offset.json")
if os.path.exists(offset_file):
    try:
        with open(offset_file) as f:
            offset = json.load(f)
    except Exception:
        offset = 0

while True:
    try:
        url = f"{TG}/getUpdates?timeout=25&offset={offset}"
        req = urllib.request.urlopen(url, timeout=35)
        updates = json.load(req).get("result", [])

        for u in updates:
            offset = u["update_id"] + 1
            with open(offset_file, "w") as f:
                json.dump(offset, f)

            cb = u.get("callback_query")
            if cb:
                cb_id = cb.get("id")
                msg_obj = cb.get("message") or {}
                cid = str(msg_obj.get("chat", {}).get("id", "")).strip()
                msg_id = msg_obj.get("message_id")
                from_user = cb.get("from") or {}
                uid = str(from_user.get("id", cid)).strip()
                check.answer_callback_query(cb_id)
                cb_data = cb.get("data", "")
                print(f"[{time.strftime('%H:%M:%S')}] Button tapped: {cb_data}")
                check.dispatch_callback(cb_data, message_id=msg_id, chat_id=cid, creds=creds, user_id=uid)
                continue

            msg = u.get("message") or {}
            cid = str(msg.get("chat", {}).get("id", "")).strip()
            from_user = msg.get("from") or {}
            uid = str(from_user.get("id", cid)).strip()

            text = (msg.get("text") or "").strip()
            if text:
                print(f"[{time.strftime('%H:%M:%S')}] Received text: {text}")
                check.dispatch_command(text, creds=creds, chat_id=cid, user_id=uid)
            elif any(k in msg for k in ("photo", "document", "voice", "audio", "video", "sticker")):
                import feedback_manager, i18n
                if feedback_manager.is_in_feedback_session(uid):
                    lang = i18n.get_user_lang(uid)
                    check.send(i18n.t("fb_text_only", lang), chat_id=cid)
    except KeyboardInterrupt:
        print("\nBot stopped.")
        break
    except Exception as e:
        print("Polling error:", e)
        time.sleep(2)
