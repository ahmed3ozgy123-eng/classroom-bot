from http.server import BaseHTTPRequestHandler
import json
import os
import sys

# Ensure root directory is in sys.path so we can import check
_ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.append(_ROOT_DIR)
try:
    from dotenv import load_dotenv
    load_dotenv(os.path.join(_ROOT_DIR, ".env"), override=False)
except ImportError:
    pass
import check

TOKEN = (os.getenv("TELEGRAM_BOT_TOKEN") or os.getenv("BOT_TOKEN") or "").strip()
CHAT_ID = str(os.getenv("CHAT_ID", "")).strip()


def ensure_bot_menu(tg_url):
    try:
        import urllib.request, urllib.parse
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
        urllib.request.urlopen(f"{tg_url}/setMyCommands", urllib.parse.urlencode({"commands": cmds, "scope": json.dumps({"type": "default"})}).encode(), timeout=5)
        urllib.request.urlopen(f"{tg_url}/setMyCommands", urllib.parse.urlencode({"commands": cmds, "scope": json.dumps({"type": "all_private_chats"})}).encode(), timeout=5)
        urllib.request.urlopen(f"{tg_url}/setChatMenuButton", urllib.parse.urlencode({"menu_button": json.dumps({"type": "commands"})}).encode(), timeout=5)
    except Exception as e:
        print("ensure_bot_menu notice:", e)


def _process_webhook_update(update):
    """Routes a single parsed Telegram webhook update safely without corrupting globals on empty/meta updates."""
    if not isinstance(update, dict):
        return

    cb = update.get("callback_query")
    if cb:
        cb_id = cb.get("id")
        msg_obj = cb.get("message") or {}
        chat_id = str(msg_obj.get("chat", {}).get("id", "")).strip()
        if not chat_id:
            if cb_id:
                check.answer_callback_query(cb_id)
            return
        msg_id = msg_obj.get("message_id")
        from_user = cb.get("from") or {}
        user_id = str(from_user.get("id", chat_id)).strip()

        check.CHAT_ID = chat_id
        if TOKEN:
            check.TOKEN = TOKEN
            check.TG = f"https://api.telegram.org/bot{TOKEN}"

        check.register_reminder_subscriber(chat_id, user_id=user_id)
        check.answer_callback_query(cb_id)
        cb_data = cb.get("data", "")
        check.dispatch_callback(cb_data, message_id=msg_id, chat_id=chat_id, user_id=user_id)
        return

    msg = update.get("message") or {}
    if not msg:
        return
    chat_id = str(msg.get("chat", {}).get("id", "")).strip()
    if not chat_id:
        return
    from_user = msg.get("from") or {}
    user_id = str(from_user.get("id", chat_id)).strip()

    check.CHAT_ID = chat_id
    if TOKEN:
        check.TOKEN = TOKEN
        check.TG = f"https://api.telegram.org/bot{TOKEN}"

    check.register_reminder_subscriber(chat_id, user_id=user_id)
    text = (msg.get("text") or "").strip()
    if text:
        check.dispatch_command(text, chat_id=chat_id, user_id=user_id)
    elif any(k in msg for k in ("photo", "document", "voice", "audio", "video", "sticker")):
        import feedback_manager, i18n
        if feedback_manager.is_in_feedback_session(user_id):
            lang = i18n.get_user_lang(user_id)
            check.send(i18n.t("fb_text_only", lang), chat_id=chat_id)


class handler(BaseHTTPRequestHandler):
    def do_HEAD(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.end_headers()

    def do_GET(self):
        import urllib.parse
        parsed = urllib.parse.urlparse(self.path)
        matched_path = (self.headers.get("x-matched-path") or "").lower()
        if (
            parsed.path in ("/api/cron", "/cron")
            or "cron" in parsed.query.lower()
            or "cron" in matched_path
            or "cron" in self.path.lower()
        ):
            try:
                res = check.run_auto_refresh()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps({"status": "ok", "cron": res}).encode("utf-8"))
                return
            except Exception as e:
                self.send_response(500)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps({"status": "error", "message": str(e)}).encode("utf-8"))
                return

        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.end_headers()
        import olive_seed
        ost = olive_seed.check_image_provider_status()
        msg = f"Classroom Telegram Bot on Vercel is live! (v2.5 | ai={check.ai_resilience.get_ai_manager().primary_provider.name} | olive={ost.get('provider')} | olive_ok={ost.get('configured')} | olive_v={olive_seed.OLIVE_BRIEF_VERSION})"
        self.wfile.write(msg.encode("utf-8"))

    def do_POST(self):
        content_length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(content_length)

        self.send_response(200)
        self.end_headers()

        try:
            update = json.loads(body.decode("utf-8"))
        except Exception as e:
            print("JSON parse error:", e)
            return

        _process_webhook_update(update)

        # Trigger 5-minute auto-refresh only after interactive user request completes
        try:
            import time, threading
            if time.time() - check.get_last_auto_refresh_time() >= 300:
                threading.Thread(target=check.run_auto_refresh, daemon=True).start()
        except Exception as e:
            print("Auto-refresh trigger notice:", e)

