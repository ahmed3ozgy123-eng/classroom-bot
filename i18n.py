"""
i18n.py
=======
Central Localization Layer for Cairo University Pharmacy Bot.
Provides persistent per-user language preferences (English and Egyptian Arabic),
translation dictionaries, reviewed bilingual course titles, and formatting helpers.
"""

import os
import json
import threading
import tempfile

DEFAULT_LANG = "en"
SUPPORTED_LANGUAGES = ["en", "ar"]

STATE_FILE = "state.json"
TMP_LANG_FILE = os.path.join(tempfile.gettempdir(), "classroom_bot_user_languages.json")

_lang_lock = threading.Lock()
_user_languages = {}  # {str(user_id): "en" | "ar"}


def load_user_languages():
    """Load persistent per-user language settings from state.json and /tmp."""
    global _user_languages
    with _lang_lock:
        loaded = {}
        # 1. state.json
        if os.path.exists(STATE_FILE):
            try:
                with open(STATE_FILE, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    if isinstance(data, dict) and "user_languages" in data and isinstance(data["user_languages"], dict):
                        loaded.update(data["user_languages"])
            except Exception:
                pass
        # 2. Fallback /tmp
        if os.path.exists(TMP_LANG_FILE):
            try:
                with open(TMP_LANG_FILE, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    if isinstance(data, dict):
                        loaded.update(data)
            except Exception:
                pass

        for k, v in loaded.items():
            if str(v).lower() in SUPPORTED_LANGUAGES:
                _user_languages[str(k).strip()] = str(v).lower()
        return dict(_user_languages)


def save_user_language(user_id, lang):
    """Persist language choice for a specific user."""
    s_uid = str(user_id).strip()
    s_lang = str(lang).lower().strip()
    if s_lang not in SUPPORTED_LANGUAGES:
        s_lang = DEFAULT_LANG

    with _lang_lock:
        _user_languages[s_uid] = s_lang

        # 1. Persist to state.json
        try:
            curr_data = {}
            if os.path.exists(STATE_FILE):
                try:
                    with open(STATE_FILE, "r", encoding="utf-8") as f:
                        curr_data = json.load(f)
                except Exception:
                    curr_data = {}
            if not isinstance(curr_data, dict):
                curr_data = {}
            if "user_languages" not in curr_data or not isinstance(curr_data["user_languages"], dict):
                curr_data["user_languages"] = {}
            curr_data["user_languages"][s_uid] = s_lang
            with open(STATE_FILE, "w", encoding="utf-8") as f:
                json.dump(curr_data, f, indent=2)
        except OSError:
            pass
        except Exception as e:
            print("save_user_language state.json notice:", e)

        # 2. Persist to /tmp
        try:
            with open(TMP_LANG_FILE, "w", encoding="utf-8") as f:
                json.dump(_user_languages, f)
        except Exception:
            pass


def get_user_lang(user_id) -> str:
    """Returns 'ar' or 'en' for the given user, defaulting to 'en'."""
    if not user_id:
        return DEFAULT_LANG
    s_uid = str(user_id).strip()
    load_user_languages()
    with _lang_lock:
        return _user_languages.get(s_uid, DEFAULT_LANG)


def has_user_set_lang(user_id) -> bool:
    """Checks whether the user has explicitly selected a language."""
    if not user_id:
        return False
    s_uid = str(user_id).strip()
    load_user_languages()
    with _lang_lock:
        return s_uid in _user_languages


# ---------------------------------------------------------------------------
# Reviewed Bilingual Subject Display Names
# ---------------------------------------------------------------------------
BILINGUAL_SUBJECTS = {
    "pharma2": {
        "emoji": "🐀",
        "en": "Pharma II",
        "ar": "فارما 2 (Pharma II)",
        "code": "POC502"
    },
    "micro": {
        "emoji": "🦠",
        "en": "Microbiology",
        "ar": "ميكروبيولوجي (Microbiology)",
        "code": "PMC502"
    },
    "para": {
        "emoji": "🪱",
        "en": "Parasitology",
        "ar": "باراسيتولوجي (Parasitology)",
        "code": "PMC503"
    },
    "community": {
        "emoji": "🏥",
        "en": "Community Pharmacy",
        "ar": "كوميونيتي (Community Pharmacy)",
        "code": "PPC501"
    },
    "phytochem": {
        "emoji": "🌿",
        "en": "Phytochemistry",
        "ar": "فيتوكيمستري (Phytochemistry)",
        "code": "PC501"
    },
    "ptc505": {
        "emoji": "💊",
        "en": "Dosage Forms 3",
        "ar": "دوزج 3 (Dosage Forms 3)",
        "code": "PTC505"
    }
}

# Aliases
for alias, target in [
    ("pharma", "pharma2"),
    ("pharmacology", "pharma2"),
    ("microbiology", "micro"),
    ("parasitology", "para"),
    ("comm", "community"),
    ("phyto", "phytochem"),
    ("dosage3", "ptc505"),
    ("dosage", "ptc505")
]:
    BILINGUAL_SUBJECTS[alias] = BILINGUAL_SUBJECTS[target]


def get_subject_display_name(subj_key: str, lang: str = "en") -> str:
    k = (subj_key or "").lower().strip()
    info = BILINGUAL_SUBJECTS.get(k)
    if not info:
        return subj_key
    emoji = info.get("emoji", "📚")
    name = info.get(lang) or info.get("en") or subj_key
    return f"{emoji} {name}"


# ---------------------------------------------------------------------------
# Central Translation Strings
# ---------------------------------------------------------------------------
STRINGS = {
    "en": {
        # Language picker
        "lang_picker_title": "🌐 <b>Choose your language | اختار اللغة</b>",
        "lang_btn_ar": "🇪🇬 عربي مصري",
        "lang_btn_en": "🇬🇧 English",

        # Start & Welcome
        "start_title": "📚 <b>Cairo University Faculty of Pharmacy Bot</b>",
        "start_welcome": (
            "📚 <b>Cairo University Faculty of Pharmacy Bot</b>\n\n"
            "Welcome! Touch navigation is enabled below.\n"
            "Tap <b>📄 Lecture summaries</b> at the bottom of your screen to browse lectures without typing."
        ),
        "start_choose_feature": "Choose a feature to get started 👇",

        # Main menu
        "main_menu_header": "👋 What would you like to start with?",
        "btn_lecture_summaries": "📄 Lecture summaries",
        "btn_olive_seed": "🫒 Olive Seed",
        "btn_lecture_recordings": "🎧 Lecture recordings",
        "btn_nearest_quiz": "🎯 Nearest Quiz & Schedule",
        "btn_reminders": "🔔 Deadline Reminders",
        "btn_feedback": "💬 Feedback",
        "btn_help": "❓ Help & Command Guide",
        "btn_language": "🌐 Language",

        # Persistent reply keyboard
        "rk_summaries": "📄 Lecture summaries",
        "rk_olive_seed": "🫒 Olive Seed",
        "rk_recordings": "🎧 Lecture recordings",
        "rk_help": "❓ Help",
        "rk_language": "🌐 Language",

        # Subject navigation
        "choose_subject_title": "📚 <b>Lecture summaries</b>\nChoose your subject 👇",
        "choose_olive_subject_title": "🫒 <b>Olive Seed</b>\nChoose your subject 👇",
        "choose_rec_subject_title": "🎧 <b>Lecture recordings</b>\nChoose your subject 👇",

        # Olive Seed UI strings
        "olive_choose_lecture_title": "🫒 <b>Olive Seed · {subject_name}</b>\nChoose a lecture for a one-image overview 👇",
        "olive_confirm_prompt": "🫒 Create a one-image overview of {lecture_title}?",
        "btn_olive_generate": "🫒 Generate image",
        "btn_olive_hq": "📥 Full-quality image",
        "olive_preparing": "⏳ Creating Olive Seed visual overview for {title}…",
        "olive_caption": "🫒 Olive Seed · {subject}\n{lecture_title}\nMajor-topic overview—not a replacement for the lecture.",
        "olive_cancelled": "❌ Olive Seed selection cancelled.",

        # Standard navigation buttons
        "btn_subjects": "⬅️ Subjects",
        "btn_main_menu": "🏠 Main menu",
        "btn_cancel": "❌ Cancel",
        "btn_refresh": "🔄 Refresh",
        "btn_prev": "◀️ Previous",
        "btn_next": "Next ▶️",
        "btn_retry": "🔄 Try again",
        "btn_choose_another_lecture": "⬅️ Choose another lecture",
        "btn_another_lecture": "📚 Another lecture",
        "btn_get_original_pdf": "📎 Get the original lecture",
        "btn_get_original_lecture": "📎 Get the original lecture",
        "btn_summary_options": "📄 Summary options",
        "btn_saved_summaries": "📄 Saved summaries",
        "btn_another_recording": "🎧 Another recording",
        "btn_open_in_drive": "🔗 Open in Drive",
        "btn_send_audio_parts": "✂️ Send in audio parts",
        "btn_send_audio_file": "🎧 Send audio file",
        "btn_transcribe_recording": "📝 Transcribe with AI",
        "btn_raw_transcript_txt": "📜 Raw Audio Text (.txt)",
        "btn_recordings": "⬅️ Recordings",
        "btn_resend_all": "🔄 Resend all parts",

        # Lecture menu
        "choose_lecture_title": "📖 <b>{subject_name}</b>\nChoose a lecture to summarize 👇",
        "no_lectures_found": "⚠️ No candidate lectures found for this course yet.",
        "refresh_scanning": "🔄 Re-scanning lectures for {subject_name}...",

        # Generation preference menu
        "generation_options_title": "📖 <b>{clean_title}</b>\nWhat would you like?",
        "btn_summary_only": "📄 Summary only",
        "btn_summary_and_questions": "📝 Summary + 30 questions",

        # Progress messages
        "preparing_summary": "⏳ Preparing your summary for {title}…",
        "preparing_recording": "⏳ Preparing {title}…",
        "rec_preparing_parts": "⏳ Preparing and splitting {title} into audio parts…",
        "rec_part_delivering": "⏳ Delivering {title} (Part {part} of {total})…",
        "rec_transcribe_preparing": "⏳ Preparing AI transcription for <b>{title}</b>…\nDownloading recording and converting speech to an organized transcript PDF.",
        "rec_transcribe_progress": "⏳ Transcribing <b>{title}</b> — {stage}…",
        "loading": "⏳ Loading…",

        # Delivery captions
        "summary_ready": "📄 Your summary is ready!",
        "summary_and_q_ready": "📄 Summary & 📝 Practice Questions ready!",
        "cached_badge": "⚡ Cached",
        "orig_pdf_ready": "📄 Original lecture PDF ready!",
        "orig_lecture_caption": "📎 {title} · Original lecture",
        "selection_cancelled": "❌ Lecture selection cancelled.",

        # Recordings menu
        "recordings_menu_title": "🎧 <b>{subject_name} Recordings</b>\nPage {page} of {total_pages} · {total_recs} available\n\nChoose a recording 👇",
        "no_recordings_found": "⚠️ No lecture recordings found in this subject's folder.\nTap <b>🔄 Refresh</b> to re-scan Google Drive.",
        "rec_large_prompt": (
            "This recording is too large to send as one file.\n"
            "How would you like to get it?"
        ),
        "rec_small_prompt": (
            "Would you like AI transcription (so you can read everything without listening) or the audio file?"
        ),
        "rec_transcribe_serverless_blocker": (
            "<b>AI Audio Transcription requires the background runner.</b>\n\n"
            "Transcribing the {size_mb} MB recording uses FFmpeg audio segmentation and Groq Whisper speech recognition, "
            "which exceeds Vercel Serverless's webhook limit when no cloud worker token is configured.\n\n"
            "💡 <b>Options:</b>\n"
            "1. 🔗 Open in Google Drive below.\n"
            "2. Or run the bot locally (<code>Start-Bot.bat</code>) to transcribe and receive the PDF directly."
        ),
        "rec_transcribe_fail_notice": "⚠️ <b>Transcription notice for {clean_title}:</b>\n\nCould not transcribe recording: {error}\nYou can still open or listen to it directly in Google Drive below:",
        "rec_transcribe_txt_missing": "⚠️ Raw verbatim text is not cached for this recording yet. Tap <b>📝 Transcribe with AI</b> first.",
        "rec_transcript_caption": "📝 <b>{title} — AI Lecture Transcript</b>\n🎓 {subject_name} · ⏱️ {duration}",
        "rec_raw_txt_caption": "📜 <b>{title} — Raw Spoken Transcript (.txt)</b>\n🎓 {subject_name} · ⏱️ {duration}",
        "rec_all_parts_delivered": "✅ All {total} parts of <b>{title}</b> have already been delivered above.",
        "rec_serverless_blocker": (
            "<b>File exceeds Telegram bot upload limit (50 MB).</b>\n\n"
            "Splitting this recording requires downloading the {size_mb} MB file and running FFmpeg. "
            "Because Vercel Serverless has a strict 10-second limit and cannot run persistent background workers, "
            "the audio splitter cannot run inside this cloud webhook.\n\n"
            "💡 <b>Options to listen:</b>\n"
            "1. 🔗 Open and listen directly in Google Drive below.\n"
            "2. Or start the bot runner on your laptop (<code>Start-Bot.bat</code>) which will download, split, and deliver the audio parts directly to Telegram."
        ),
        "recording_large_file": (
            "⚠️ <b>File too large for Telegram</b> ({size_str})\n"
            "Telegram restricts direct bot uploads to 50 MB.\n\n"
            "You can listen or download it directly from Google Drive:\n"
            "🔗 <a href=\"{link}\">{name}</a>\n\n"
            "<i>Note: Opening the link depends on your Google Drive account access permissions.</i>"
        ),
        "recording_audio_caption": "🎧 <b>{title}</b>\n📁 {fname} ({size_str})\nClinical Pharm D • Third Year (Semester 5)",
        "recording_doc_caption": "📁 <b>{title}</b>\n{fname} ({size_str})\nClinical Pharm D • Third Year (Semester 5)",

        # Quizzes
        "looking_for_quiz": "Looking for your nearest quiz...",

        # Auto refresh
        "refresh_scanning_all": "🔄 Checking for new content across Classrooms, Gmail, Calendar, and Drive…",
        "refresh_completed": "✅ <b>Auto-Refresh Completed!</b>\n\n• 📚 <b>Classrooms:</b> Scanned ({classroom} items indexed)\n• ✉️ <b>Gmail:</b> Checked\n• 📅 <b>Calendar:</b> Scanned ({calendar} events indexed)\n• 🎧 <b>Google Drive:</b> Scanned ({drive} files indexed)\n\n",
        "refresh_up_to_date": "✨ Everything is up to date! No new unnotified items.",
        "refresh_alerts_delivered": "📬 Delivered {cnt} new alert notification(s) above!",

        # Reminders
        "reminders_status": "🔔 <b>Reminder Settings:</b>\n• Status: {status}\n• Windows: ~24 hours and ~2 hours before items\n• Covers: Classroom assignments & quizzes/exams\n\nCommands:\n/reminders on — Turn reminders on\n/reminders off — Turn reminders off",
        "reminders_on": "🔔 Automatic deadline reminders are now ON.\n\nYou will receive reminders approximately 24 hours and 2 hours before upcoming Classroom deadlines and quizzes.",
        "reminders_off": "🔕 Automatic deadline reminders are now OFF.\n\nYou will not receive automated deadline notifications. You can turn them back on anytime with /reminders on.",
        "enabled": "Enabled ✅",
        "disabled": "Disabled ❌",

        # Help
        "help_title": "📚 <b>Faculty of Pharmacy Study Bot Guide</b>",
        "help_body": (
            "<b>How to use the bot:</b>\n\n"
            "• <b>📄 Lecture summaries:</b> Browse courses, select lectures, and get concise study summaries or summaries with 30 practice MCQs.\n"
            "• <b>🎧 Lecture recordings:</b> Browse and download authentic audio recordings directly in Telegram.\n"
            "• <b>🎯 /quiz:</b> View nearest upcoming quizzes, midterms, and exam dates from Google Classroom & Calendar.\n"
            "• <b>🔄 /refresh:</b> Re-scan Google Classroom, Gmail, Calendar, and Drive for new content.\n"
            "• <b>🌐 /language:</b> Change bot language (English / Egyptian Arabic).\n"
            "• <b>🔔 /reminders:</b> Manage automated 24h & 2h deadline reminders."
        ),

        # Command fallbacks
        "unknown_command": "❓ <b>Command not recognized.</b>\n\nChoose a feature below or tap <b>/help</b> for commands:",
        "did_you_mean": "<b>Did you mean:</b>\n<i>Tap a command below to open:</i>",
        "btn_summaries": "📚 Lecture Summaries",
        "btn_quiz": "📝 Nearest Quiz",
        "rec_not_found": "⚠️ <b>Recording not found.</b>\n\nThis recording could not be retrieved from Google Drive (it may have been moved or deleted).",
        "rec_fail_notice": "⚠️ <b>Delivery notice for {clean_title}:</b>\n\nCould not send the recording directly: {error}\nYou can listen or open it directly in Google Drive below:",

        # Feedback
        "feedback_menu_title": "💬 <b>Help improve the bot. What would you like to share?</b>",
        "btn_fb_suggest": "💡 Suggest a feature",
        "btn_fb_problem": "🐞 Report a problem",
        "btn_fb_rate": "⭐ Rate the bot",
        "fb_prompt_suggest": "💡 <b>Share your idea for a new feature or improvement:</b>\n\nType your suggestion as a message below 👇\n\n🔒 <i>Note: Feedback is reviewed by the bot administrator to improve your study experience.</i>",
        "fb_prompt_problem": "🐞 <b>Report a problem</b>\n\nDescribe what happened and what you expected. Please don’t include passwords, API keys, or private account information.\n\nType your message below 👇",
        "fb_rate_title": "⭐ <b>How would you rate the bot?</b>\nChoose a rating from 1 to 5 stars 👇",
        "fb_rate_chosen": "⭐ <b>You rated {stars} ⭐</b>\n\nWould you like to add an optional comment, or submit your rating now?",
        "btn_fb_add_comment": "💬 Add a comment",
        "btn_fb_submit_no_comment": "🚀 Submit without comment",
        "fb_rate_comment_prompt": "💬 <b>Add your optional comment below:</b>\n\nPlease don’t include private account information or passwords.\n\nType your comment below 👇",
        "fb_preview_title": "📝 <b>Feedback Preview</b>\n\n<b>Category:</b> {cat}\n{rating_line}<b>Your message:</b>\n<i>{text}</i>\n\n🔒 <i>Privacy Notice: Feedback is stored and reviewed by the bot administrator to improve the bot.</i>\n\nReady to send?",
        "btn_fb_send": "✅ Send feedback",
        "btn_fb_edit": "✏️ Edit",
        "fb_submitted_thanks": "✅ <b>Thanks! Your feedback has been received.</b>",
        "fb_cancelled": "❌ Feedback cancelled.",
        "fb_too_long": "⚠️ Your message is too long (limit is 1,000 characters). Please send a shorter message.",
        "fb_cooldown": "⏳ You recently submitted feedback. Please wait {sec} seconds before sending another.",
        "fb_text_only": "⚠️ Please send your feedback as a text message. Attachments and files are not accepted.",
        "fb_storage_error": "⚠️ Could not save your feedback due to a storage error. Please try again.",
        "btn_fb_back": "⬅️ Back",
        "fb_cat_suggestion": "💡 Feature Suggestion",
        "fb_cat_problem": "🐞 Problem Report",
        "fb_cat_rating": "⭐ Quick Rating",

        # Errors & Expired
        "menu_expired": "⚠️ This menu has expired. Please open a new menu below.",
        "error_generic": "⚠️ Something went wrong. Please try again.",
        "error_prefix": "⚠️ Error: {error}",
        "access_denied": "🚫 You are not authorized to access this bot."
    },
    "ar": {
        # Language picker
        "lang_picker_title": "🌐 <b>اختار لغة البوت | Choose your language</b>",
        "lang_btn_ar": "🇪🇬 عربي مصري",
        "lang_btn_en": "🇬🇧 English",

        # Start & Welcome
        "start_title": "📚 <b>بوت صيدلة القاهرة — Cairo University</b>",
        "start_welcome": (
            "📚 <b>بوت كلية الصيدلة — جامعة القاهرة</b>\n\n"
            "أهلاً بيك! تقدر تستخدم الأزرار دي وتتنقل بسهولة من غير ما تكتب حاجة.\n"
            "اضغط على <b>📄 ملخصات المحاضرات</b> تحت علشان تشوف المحاضرات وتلخصها."
        ),
        "start_choose_feature": "اختار تحب نبدأ بإيه من تحت 👇",

        # Main menu
        "main_menu_header": "👋 تحب نبدأ بإيه؟",
        "btn_lecture_summaries": "📄 ملخصات المحاضرات",
        "btn_olive_seed": "🫒 بذرة الزتونة",
        "btn_lecture_recordings": "🎧 تسجيلات المحاضرات",
        "btn_nearest_quiz": "🎯 أقرب كويز والجدول",
        "btn_reminders": "🔔 تنبيهات المواعيد",
        "btn_feedback": "💬 رأيك يهمنا",
        "btn_help": "❓ المساعدة ودليل الأوامر",
        "btn_language": "🌐 تغيير اللغة",

        # Persistent reply keyboard
        "rk_summaries": "📄 ملخصات المحاضرات",
        "rk_olive_seed": "🫒 بذرة الزتونة",
        "rk_recordings": "🎧 تسجيلات المحاضرات",
        "rk_help": "❓ المساعدة",
        "rk_language": "🌐 تغيير اللغة",

        # Subject navigation
        "choose_subject_title": "📚 <b>ملخصات المحاضرات</b>\nاختار المادة 👇",
        "choose_olive_subject_title": "🫒 <b>بذرة الزتونة</b>\nاختار المادة 👇",
        "choose_rec_subject_title": "🎧 <b>تسجيلات المحاضرات</b>\nاختار المادة 👇",

        # Olive Seed UI strings
        "olive_choose_lecture_title": "🫒 <b>بذرة الزتونة · {subject_name}</b>\nاختار المحاضرة علشان نعملها في صورة واحدة 👇",
        "olive_confirm_prompt": "🫒 نعمل زتونة المحاضرة دي في صورة واحدة؟\n{lecture_title}",
        "btn_olive_generate": "🫒 اعمل الصورة",
        "btn_olive_hq": "📥 نزّل الصورة بالجودة الأصلية",
        "olive_preparing": "⏳ بنجهزلك بذرة الزتونة لمحاضرة {title}…",
        "olive_caption": "🫒 بذرة الزتونة · {subject}\n{lecture_title}\nمراجعة سريعة لأهم الأفكار، مش بديل للمحاضرة.",
        "olive_cancelled": "❌ تم إلغاء اختيار بذرة الزتونة.",

        # Standard navigation buttons
        "btn_subjects": "⬅️ المواد",
        "btn_main_menu": "🏠 القائمة الرئيسية",
        "btn_cancel": "❌ إلغاء",
        "btn_refresh": "🔄 تحديث",
        "btn_prev": "◀️ السابق",
        "btn_next": "التالي ▶️",
        "btn_retry": "🔄 جرّب تاني",
        "btn_choose_another_lecture": "⬅️ اختار محاضرة تانية",
        "btn_another_lecture": "📚 محاضرة تانية",
        "btn_get_original_pdf": "📎 نزّل المحاضرة الأصلية",
        "btn_get_original_lecture": "📎 نزّل المحاضرة الأصلية",
        "btn_summary_options": "📄 اختيارات الملخص",
        "btn_saved_summaries": "📄 الملخصات المحفوظة (English)",
        "btn_another_recording": "🎧 تسجيل تاني",
        "btn_open_in_drive": "🔗 افتح في درايف",
        "btn_send_audio_parts": "✂️ ابعته على أجزاء",
        "btn_send_audio_file": "🎧 ابعت الملف الصوتي",
        "btn_transcribe_recording": "📝 تفريغ بالذكاء الاصطناعي (نص)",
        "btn_raw_transcript_txt": "📜 النص الخام للصوت (.txt)",
        "btn_recordings": "⬅️ التسجيلات",
        "btn_resend_all": "🔄 إعادة إرسال كل الأجزاء",

        # Lecture menu
        "choose_lecture_title": "📖 <b>{subject_name}</b>\nاختار المحاضرة اللي عايز تلخصها 👇",
        "no_lectures_found": "⚠️ مفيش محاضرات متاحة دلوقتي للمادة دي.",
        "refresh_scanning": "🔄 جاري فحص المحاضرات الجديدة لمادة {subject_name}...",

        # Generation preference menu
        "generation_options_title": "📖 <b>{clean_title}</b>\nتحب أجهزلك إيه؟\n<i>(الملخص وأسئلة التدريب باللغة الإنجليزية 🇬🇧)</i>",
        "btn_summary_only": "📄 الملخص فقط (English)",
        "btn_summary_and_questions": "📝 الملخص + ٣٠ سؤال (English)",

        # Progress messages
        "preparing_summary": "⏳ بجهزلك ملخص {title}…",
        "preparing_recording": "⏳ بجهزلك تسجيل {title}…",
        "rec_preparing_parts": "⏳ بجهز وأقسم تسجيل {title} لأجزاء صوتية…",
        "rec_part_delivering": "⏳ جاري إرسال {title} (جزء {part} من {total})…",
        "rec_transcribe_preparing": "⏳ بنجهز تفريغ تسجيل <b>{title}</b> بالذكاء الاصطناعي…\nجاري تنزيل الصوت وتحويله لنص منسق.",
        "rec_transcribe_progress": "⏳ جاري تفريغ <b>{title}</b> — {stage}…",
        "loading": "⏳ ثواني بجهزهالك…",

        # Delivery captions
        "summary_ready": "📄 ملخصك جاهز (English)!",
        "summary_and_q_ready": "📄 الملخص و 📝 أسئلة التدريب جاهزين (English)!",
        "cached_badge": "⚡ جاهز من الكاش",
        "orig_pdf_ready": "📄 المحاضرة الأصلية جاهزة!",
        "orig_lecture_caption": "📎 {title} · المحاضرة الأصلية",
        "selection_cancelled": "❌ تم إلغاء اختيار المحاضرة.",

        # Recordings menu
        "recordings_menu_title": "🎧 <b>تسجيلات {subject_name}</b>\nصفحة {page} من {total_pages} · متاح {total_recs} تسجيل\n\nاختار التسجيل اللي تحبه 👇",
        "no_recordings_found": "⚠️ مفيش تسجيلات متاحة دلوقتي للمادة دي.\nاضغط على <b>🔄 تحديث</b> علشان تفحص الدرايف تاني.",
        "rec_large_prompt": (
            "التسجيل ده حجمه كبير ومش هينفع يتبعت كملف واحد.\n"
            "تحب توصله إزاي؟"
        ),
        "rec_small_prompt": (
            "تحب تفرّغ التسجيل ده لنص مكتوب بالذكاء الاصطناعي ولا تنزّل الملف الصوتي؟"
        ),
        "rec_transcribe_serverless_blocker": (
            "<b>تفريغ الصوت بالذكاء الاصطناعي بيتطلب السيرفر الخلفي.</b>\n\n"
            "تفريغ تسجيل بحجم {size_mb} ميجا بيحتاج تشغيل FFmpeg وتحليل الصوت عبر Groq Whisper، "
            "وده بيتعدى حد استضافة Vercel السحابية لما يكون مفتاح العامل الخلفي مش متفعل.\n\n"
            "💡 <b>الحلول:</b>\n"
            "1. 🔗 افتح الملف في جوجل درايف من تحت.\n"
            "2. أو شغّل البوت على اللابتوب بملف (<code>Start-Bot.bat</code>) لتفريغ التسجيل وإرسال ملف الـ PDF فوراً."
        ),
        "rec_transcribe_fail_notice": "⚠️ <b>تنبيه بخصوص تفريغ تسجيل {clean_title}:</b>\n\nتعذر تفريغ التسجيل دلوقتي: {error}\nتقدر تفتحه أو تسمعه مباشرة من درايف من تحت:",
        "rec_transcribe_txt_missing": "⚠️ النص الخام مش محفوظ للتسجيل ده لسه. اضغط على <b>📝 تفريغ بالذكاء الاصطناعي (نص)</b> الأول.",
        "rec_transcript_caption": "📝 <b>{title} — تفريغ المحاضرة بالذكاء الاصطناعي</b>\n🎓 {subject_name} · ⏱️ {duration}",
        "rec_raw_txt_caption": "📜 <b>{title} — النص الخام للصوت (.txt)</b>\n🎓 {subject_name} · ⏱️ {duration}",
        "rec_all_parts_delivered": "✅ تم إرسال كل أجزاء تسجيل <b>{title}</b> ({total} أجزاء) بالأعلى.",
        "rec_serverless_blocker": (
            "<b>حجم التسجيل أكبر من حد تيليجرام (50 ميجا).</b>\n\n"
            "تقسيم التسجيل بيتطلب تنزيل الـ {size_mb} ميجا وتشغيل FFmpeg. "
            "وبما إن استضافة Vercel السحابية مدتها 10 ثواني فقط وبدون خادم خلفي دائم، فالتقسيم مش هيقدر يكمل هنا.\n\n"
            "💡 <b>طرق الاستماع:</b>\n"
            "1. 🔗 افتح واسمع مباشرة من جوجل درايف بالزرار اللي تحت.\n"
            "2. أو شغّل البوت على اللابتوب بملف (<code>Start-Bot.bat</code>) وهيبعتلك الأجزاء متقسمة فوراً على تيليجرام."
        ),
        "recording_large_file": (
            "⚠️ <b>حجم الملف كبير على تيليجرام</b> ({size_str})\n"
            "تيليجرام بيسمح بحد أقصى 50 ميجا للملفات المباشرة.\n\n"
            "تقدر تسمعه أو تنزله مباشرة من جوجل درايف:\n"
            "🔗 <a href=\"{link}\">{name}</a>\n\n"
            "<i>ملحوظة: فتح اللينك بيعتمد على صلاحيات حساب جوجل درايف بتاعك.</i>"
        ),
        "recording_audio_caption": "🎧 <b>{title}</b>\n📁 {fname} ({size_str})\nفارم دي كلينيكال • الفرقة الثالثة (سيمستر 5)",
        "recording_doc_caption": "📁 <b>{title}</b>\n{fname} ({size_str})\nفارم دي كلينيكال • الفرقة الثالثة (سيمستر 5)",

        # Quizzes
        "looking_for_quiz": "ثواني بشوفلك أقرب كويز...",

        # Auto refresh
        "refresh_scanning_all": "🔄 جاري فحص الكلاس روم والجيميل والتقويم ودرايف…",
        "refresh_completed": "✅ <b>تم التحديث التلقائي بنجاح!</b>\n\n• 📚 <b>الكلاس روم:</b> مفحوص ({classroom} عنصر)\n• ✉️ <b>الجيميل:</b> تم الفحص\n• 📅 <b>التقويم:</b> مفحوص ({calendar} ميعاد)\n• 🎧 <b>جوجل درايف:</b> مفحوص ({drive} ملف)\n\n",
        "refresh_up_to_date": "✨ كل حاجة متحدثة تمام! مفيش أي إشعارات جديدة.",
        "refresh_alerts_delivered": "📬 تم إرسال {cnt} إشعار جديد فوق!",

        # Reminders
        "reminders_status": "🔔 <b>إعدادات التنبيهات:</b>\n• الحالة: {status}\n• التوقيت: قبل الميعاد بـ 24 ساعة وساعتين\n• يشمل: تسليمات الكلاس روم والكويزات والامتحانات\n\nالأوامر:\n/reminders on — تشغيل التنبيهات\n/reminders off — إيقاف التنبيهات",
        "reminders_on": "🔔 تم تشغيل التنبيهات التلقائية للمواعيد.\n\nهيوصلك تنبيه قبل مواعيد التسليم والكويزات بـ 24 ساعة وبساعتين.",
        "reminders_off": "🔕 تم إيقاف التنبيهات التلقائية.\n\nتقدر تشغلها تاني في أي وقت بأمر /reminders on.",
        "enabled": "مفعلة ✅",
        "disabled": "معطلة ❌",

        # Help
        "help_title": "📚 <b>دليل بوت صيدلة القاهرة</b>",
        "help_body": (
            "<b>إزاي تستخدم البوت:</b>\n\n"
            "• <b>📄 ملخصات المحاضرات:</b> اختار المادة، واختار المحاضرة، وهينزلك ملخص شامل أو ملخص مع ٣٠ سؤال MCQ محلولين ومشروحين.\n"
            "• <b>🎧 تسجيلات المحاضرات:</b> اسمع ونزّل تسجيلات الدكاترة الأصلية مباشرة في تيليجرام.\n"
            "• <b>🎯 /quiz:</b> بيعرضلك أقرب كويز أو امتحان قادم من الكلاس روم والتقويم.\n"
            "• <b>🔄 /refresh:</b> بيفحص المحاضرات والتسجيلات والإيميلات الجديدة في كل المصادر.\n"
            "• <b>🌐 /language:</b> تغيير لغة البوت (عربي مصري / إنجليزي).\n"
            "• <b>🔔 /reminders:</b> التحكم في تنبيهات مواعيد التسليم والكويزات."
        ),

        # Command fallbacks
        "unknown_command": "❓ <b>الأمر مش معروف.</b>\n\nتقدر تختار حاجة من تحت أو تضغط على <b>/help</b> للمساعدة:",
        "did_you_mean": "<b>هل قصدك حاجة من دول:</b>\n<i>اضغط على أي زرار تحت لفتحه:</i>",
        "btn_summaries": "📚 ملخصات المحاضرات",
        "btn_quiz": "📝 أقرب كويز",
        "rec_not_found": "⚠️ <b>التسجيل غير موجود.</b>\n\nتعذر فتح التسجيل من جوجل درايف (ممكن يكون اتحذف أو اتنقل مكان تاني).",
        "rec_fail_notice": "⚠️ <b>تنبيه بخصوص تسجيل {clean_title}:</b>\n\nتعذر إرسال الملف مباشرة في تيليجرام: {error}\nتقدر تسمعه أو تفتحه مباشرة من درايف بالزرار ده:",

        # Feedback
        "feedback_menu_title": "💬 <b>عندك اقتراح أو قابلتك مشكلة؟ قولنا عشان نحسّن البوت.</b>",
        "btn_fb_suggest": "💡 اقترح فكرة",
        "btn_fb_problem": "🐞 بلّغ عن مشكلة",
        "btn_fb_rate": "⭐ قيّم البوت",
        "fb_prompt_suggest": "💡 <b>قولنا فكرتك لميزة جديدة أو تحسين تحب تشوفه في البوت:</b>\n\nاكتب فكرتك في رسالة تحت 👇\n\n🔒 <i>ملحوظة: ملاحظتك بيراجعها مسؤول البوت لتحسين الخدمة.</i>",
        "fb_prompt_problem": "🐞 <b>بلّغ عن مشكلة</b>\n\nقولنا إيه اللي حصل وإيه اللي كنت متوقعه. متبعتش باسوردات أو مفاتيح API أو بيانات حسابك الخاصة.\n\nاكتب رسالتك تحت 👇",
        "fb_rate_title": "⭐ <b>إيه تقييمك للبوت؟</b>\n\nاختار تقييمك من 1 لـ 5 نجوم 👇",
        "fb_rate_chosen": "⭐ <b>تقييمك: {stars} ⭐</b>\n\nتحب تضيف تعليق اختياري، ولا تبعت التقييم دلوقتي؟",
        "btn_fb_add_comment": "💬 إضافة تعليق",
        "btn_fb_submit_no_comment": "🚀 إرسال بدون تعليق",
        "fb_rate_comment_prompt": "💬 <b>اكتب تعليقك الاختياري تحت:</b>\n\nمتبعتش بيانات خاصة أو باسوردات.\n\nابعت رسالتك تحت 👇",
        "fb_preview_title": "📝 <b>معاينة ملاحظتك</b>\n\n<b>النوع:</b> {cat}\n{rating_line}<b>رسالتك:</b>\n<i>{text}</i>\n\n🔒 <i>تنويه الخصوصية: ملاحظتك هتتحفظ وهيراجعها مسؤول البوت لتحسين الخدمة.</i>\n\nتحب تبعتها دلوقتي؟",
        "btn_fb_send": "✅ إرسال الملاحظة",
        "btn_fb_edit": "✏️ تعديل",
        "fb_submitted_thanks": "✅ <b>شكرًا! ملاحظتك وصلت.</b>",
        "fb_cancelled": "❌ تم إلغاء كتابة الملاحظة.",
        "fb_too_long": "⚠️ الرسالة طويلة شوية (الحد الأقصى 1000 حرف). من فضلك اختصرها شوية.",
        "fb_cooldown": "⏳ انت لسه باعت ملاحظة من شوية. استنى {sec} ثانية قبل ما تبعت تاني.",
        "fb_text_only": "⚠️ من فضلك ابعت ملاحظتك كرسالة نصية. الصور والملفات غير مقبولة هنا.",
        "fb_storage_error": "⚠️ حصل خطأ أثناء حفظ ملاحظتك. من فضلك جرّب تاني.",
        "btn_fb_back": "⬅️ رجوع",
        "fb_cat_suggestion": "💡 اقتراح فكرة",
        "fb_cat_problem": "🐞 إبلاغ عن مشكلة",
        "fb_cat_rating": "⭐ تقييم سريع",

        # Errors & Expired
        "menu_expired": "⚠️ القائمة دي انتهت صلاحيتها، افتح قائمة جديدة من تحت.",
        "error_generic": "⚠️ حصلت مشكلة، معلش جرّب تاني.",
        "error_prefix": "⚠️ خطأ: {error}",
        "access_denied": "🚫 مش مسموحلك بالوصول للبوت ده."
    }
}


def t(key: str, lang: str = "en", **kwargs) -> str:
    """Translates a string key into the desired language, with parameter formatting."""
    l = lang if lang in STRINGS else DEFAULT_LANG
    s = STRINGS.get(l, {}).get(key)
    if s is None:
        s = STRINGS.get(DEFAULT_LANG, {}).get(key, key)
    if kwargs:
        try:
            return s.format(**kwargs)
        except Exception:
            return s
    return s
