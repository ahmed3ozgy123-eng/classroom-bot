import http.server
import json
import os
import threading
import urllib.parse
import urllib.request
from googleapiclient.discovery import build
try:
    from dotenv import load_dotenv
    load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"), override=False)
except ImportError:
    pass
import check

PORT = int(os.getenv("PORT", 10000))
TOKEN = (os.getenv("TELEGRAM_BOT_TOKEN") or os.getenv("BOT_TOKEN") or "").strip()
CHAT_ID = str(os.getenv("CHAT_ID", "")).strip()


class TelegramHandler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.end_headers()
        self.wfile.write(b"Classroom Telegram Bot is running live!")

    def do_POST(self):
        content_length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(content_length)

        # Immediately reply 200 OK so Telegram knows the message was received
        self.send_response(200)
        self.end_headers()

        try:
            update = json.loads(body.decode("utf-8"))
        except Exception as e:
            print("JSON parse error:", e)
            return

        # Process update in background thread for ultra-fast response
        threading.Thread(target=process_update, args=(update,)).start()

    def log_message(self, format, *args):
        print(f"[{self.log_date_time_string()}] {format % args}")


def process_update(update):
    cb = update.get("callback_query")
    if cb:
        cb_id = cb.get("id")
        msg_obj = cb.get("message") or {}
        chat_id = str(msg_obj.get("chat", {}).get("id", "")).strip()
        msg_id = msg_obj.get("message_id")
        from_user = cb.get("from") or {}
        user_id = str(from_user.get("id", chat_id)).strip()
        check.answer_callback_query(cb_id)
        cb_data = cb.get("data", "")
        check.dispatch_callback(cb_data, message_id=msg_id, chat_id=chat_id, user_id=user_id)
        return

    msg = update.get("message") or {}
    chat_id = str(msg.get("chat", {}).get("id", "")).strip()
    from_user = msg.get("from") or {}
    user_id = str(from_user.get("id", chat_id)).strip()
    text = (msg.get("text") or "").strip()
    if text:
        check.dispatch_command(text, chat_id=chat_id, user_id=user_id)
    elif any(k in msg for k in ("photo", "document", "voice", "audio", "video", "sticker")):
        import feedback_manager, i18n
        if feedback_manager.is_in_feedback_session(user_id):
            lang = i18n.get_user_lang(user_id)
            check.send(i18n.t("fb_text_only", lang), chat_id=chat_id)


def run():
    server = http.server.HTTPServer(("0.0.0.0", PORT), TelegramHandler)
    print(f"Bot Webhook Server running on port {PORT}...")
    server.serve_forever()


if __name__ == "__main__":
    run()
