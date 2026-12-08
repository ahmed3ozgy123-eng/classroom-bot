"""
privacy_filter.py
=================
Owner-Privacy Protection Layer for Cairo University Pharmacy Bot.
Guarantees that the identity of the connected Google Account, Calendar,
Drive, and Classroom owner is never revealed through bot-generated
messages, links, alerts, PDFs, practice questions, or caches.

Deterministic filtering rules:
1. Strips connected account owner email addresses and personal identity strings.
2. Sanitizes Calendar event links (e.g. decoding eid base64 to detect and omit owner-leaking event links).
3. Replaces legacy alert templates with clean, mobile-optimized format:
   📅 New exam
   💊 [Subject]
   📝 [Assessment]
   🗓 [Date]
   ⏰ [Time] · Cairo
4. Ensures PDF metadata (Author, Creator, Title, Subject) is neutral institutional metadata.
5. Protects AI input/output pipelines by scrubbing owner identity before sending to and after receiving from LLM.
6. Preserves scientific content, clinical drug names, syndromes, and approved faculty attributions (e.g. Dr. Nada Sallam).
7. Distinguishes generated content from original uploaded files with explicit disclaimers.
"""

import os
import re
import json
import html
import base64
import urllib.parse
from typing import Optional, Tuple, Dict, Any

# Connected account owner identity patterns
# Discovered from primary Google Calendar ID and environment
OWNER_PRIMARY_EMAIL = os.environ.get("OWNER_EMAIL", "ahmed.mah.esam@std.pharma.cu.edu.eg").strip().lower()
OWNER_USERNAME = OWNER_PRIMARY_EMAIL.split("@")[0] if "@" in OWNER_PRIMARY_EMAIL else "ahmed.mah.esam"

# Known variations of owner identity to scrub
KNOWN_OWNER_VARIANTS = {
    OWNER_PRIMARY_EMAIL,
    OWNER_USERNAME,
    "ahmed.mah.esam",
    "ahmed.mah.esam@std.pharma.cu.edu.eg",
    "ahmed3ozgy123-eng",
    "ahmed mahmoud esam",
    "ahmed mahmoud",
    "ahmed esam",
    "احمد محمود عصام",
    "أحمد محمود عصام",
    "أحمد عصام",
    "احمد عصام"
}

# Regex matching any email address matching the connected student email pattern
OWNER_EMAIL_REGEX = re.compile(
    r"\b[a-zA-Z0-9_\.\+-]*ahmed[\._]mah[\._]esam[a-zA-Z0-9_\.\+-]*@(?:std\.)?pharma\.cu\.edu\.eg\b",
    re.IGNORECASE
)

# Generic student/personal email regex where personal emails should not appear
PERSONAL_STUDENT_EMAIL_REGEX = re.compile(
    r"\b[A-Za-z0-9._%+-]+@std\.pharma\.cu\.edu\.eg\b",
    re.IGNORECASE
)

# Generic email regex for free text where emails should not appear
ANY_EMAIL_REGEX = re.compile(
    r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}\b"
)

# Academic / Faculty approved emails to strictly preserve (professors, departments)
APPROVED_ACADEMIC_EMAILS = {
    "nada.sallam@pharma.cu.edu.eg",
    "pharmacology@pharma.cu.edu.eg",
    "microbiology@pharma.cu.edu.eg",
    "parasitology@pharma.cu.edu.eg",
    "phytochemistry@pharma.cu.edu.eg",
    "pharmaceutics@pharma.cu.edu.eg"
}


def is_owner_identity_string(val: Any) -> bool:
    """Checks if a string directly contains or represents the connected account owner."""
    if not val:
        return False
    v_clean = str(val).strip().lower()
    if v_clean in KNOWN_OWNER_VARIANTS:
        return True
    if OWNER_EMAIL_REGEX.search(v_clean):
        return True
    if OWNER_PRIMARY_EMAIL in v_clean or OWNER_USERNAME in v_clean:
        return True
    return False


def sanitize_text(text: str, preserve_faculty: bool = True) -> str:
    """
    Deterministically removes owner-identifying emails and names from text.
    Preserves academic content, syndromes, and approved faculty names.
    Handles HTML entities and plain text.
    """
    if not text:
        return ""

    sanitized = str(text)

    # 1. Unescape HTML to catch obfuscated/encoded emails (e.g. &#64; or %40)
    unescaped = html.unescape(sanitized)
    if unescaped != sanitized:
        # Check if owner email is hidden in HTML entities
        if OWNER_EMAIL_REGEX.search(unescaped) or OWNER_PRIMARY_EMAIL in unescaped.lower():
            sanitized = unescaped

    # 2. Replace specific owner email with empty string or neutral label
    sanitized = OWNER_EMAIL_REGEX.sub("", sanitized)
    sanitized = PERSONAL_STUDENT_EMAIL_REGEX.sub("", sanitized)

    # 3. Check for other emails: if email is NOT approved faculty, scrub it
    def email_replacer(match):
        em = match.group(0).lower()
        if preserve_faculty and em in APPROVED_ACADEMIC_EMAILS:
            return match.group(0)
        if "std.pharma.cu.edu.eg" in em or OWNER_USERNAME in em:
            return ""
        return ""

    sanitized = ANY_EMAIL_REGEX.sub(email_replacer, sanitized)

    # 4. Remove owner username / full name signatures if present
    for variant in [
        "Ahmed Mahmoud Esam", "Ahmed Mahmoud", "Ahmed Esam",
        "ahmed.mah.esam", "ahmed3ozgy123-eng",
        "احمد محمود عصام", "أحمد محمود عصام", "أحمد عصام", "احمد عصام"
    ]:
        pat = re.compile(rf"(?<![a-zA-Z0-9]){re.escape(variant)}(?![a-zA-Z0-9])", re.IGNORECASE)
        sanitized = pat.sub("", sanitized)

    # 5. Clean up residual prefixes/labels that may have attached to owner identity
    sanitized = re.sub(r"(?i)\b(?:created\s+by|uploaded\s+by|organizer|creator|owner|attendee)\s*:?\s*", "", sanitized)
    sanitized = re.sub(r"(?:المنظم|المسؤول|المنشئ|المنشأ بواسطة):\s*", "", sanitized)
    sanitized = re.sub(r"(?i)_(?:by|uploaded_by)_?", "_", sanitized)
    sanitized = re.sub(r"Google Calendar \(\s*\)", "Google Calendar", sanitized)
    sanitized = re.sub(r"\(\s*\)", "", sanitized)
    sanitized = re.sub(r"_{2,}", "_", sanitized)
    sanitized = re.sub(r"[ \t]+", " ", sanitized)
    sanitized = re.sub(r"\n{3,}", "\n\n", sanitized)
    return sanitized.strip()


def inspect_and_sanitize_link(url: str) -> Optional[str]:
    """
    Inspects outgoing links to ensure no owner-identifying information is leaked:
    - Checks URL path and query parameters for owner email/username.
    - Decodes Google Calendar 'eid' base64 parameter: if it contains owner email, OMITS the link (returns None).
    - Blocks personal Google Calendar event links (/event) as they expose organizer email in the UI.
    - Strips 'authuser' and personal query parameters from shareable URLs.
    Returns cleaned URL, or None if the link cannot be shared safely.
    """
    if not url or not isinstance(url, str):
        return None

    url_str = url.strip()
    if not url_str.startswith("http://") and not url_str.startswith("https://"):
        return None

    # Check unquoted and lowercase URL for direct plain email or username
    unquoted = urllib.parse.unquote(url_str).lower()
    if OWNER_PRIMARY_EMAIL in unquoted or OWNER_USERNAME in unquoted:
        return None

    try:
        parsed = urllib.parse.urlparse(url_str)
    except Exception:
        return None

    netloc_lower = parsed.netloc.lower()
    path_lower = parsed.path.lower()
    query_params = urllib.parse.parse_qs(parsed.query)

    # 1. Base64 'eid' parameter check across ANY URL query
    # Google Calendar encodes `event_id space calendar_id` in eid base64
    for eid_val in query_params.get("eid", []):
        try:
            padded = eid_val + "=" * (-len(eid_val) % 4)
            for dec_fn in (base64.urlsafe_b64decode, base64.b64decode):
                try:
                    dec = dec_fn(padded.encode("ascii")).decode("utf-8", errors="ignore").lower()
                    if (
                        OWNER_PRIMARY_EMAIL in dec
                        or OWNER_USERNAME in dec
                        or "@std.pharma" in dec
                        or "ahmed" in dec
                    ):
                        return None
                except Exception:
                    pass
        except Exception:
            pass

    # 2. Inspect Google Calendar links
    is_calendar = ("calendar.google.com" in netloc_lower) or ("google." in netloc_lower and "/calendar" in path_lower)
    if is_calendar:
        # Check calendarId, src, authuser, user, cid parameters
        for p_name in ("src", "calendarid", "calendarId", "authuser", "user", "cid"):
            for p_val in query_params.get(p_name, []):
                p_unq = urllib.parse.unquote(p_val).lower()
                if OWNER_PRIMARY_EMAIL in p_unq or OWNER_USERNAME in p_unq or "@" in p_unq:
                    return None

        # All Google Calendar personal event view links (/event, /calendar/event) leak organizer/attendee email in Google Calendar UI
        if "/event" in path_lower:
            return None

    # 3. Sanitize general query parameters (e.g. remove authuser if present without breaking link)
    clean_query = []
    if parsed.query:
        params = urllib.parse.parse_qsl(parsed.query)
        for k, v in params:
            k_lower = k.lower()
            v_lower = urllib.parse.unquote(v).lower()
            if k_lower == "authuser":
                continue
            if OWNER_PRIMARY_EMAIL in v_lower or OWNER_USERNAME in v_lower:
                return None
            clean_query.append((k, v))

    rebuilt = urllib.parse.urlunparse((
        parsed.scheme,
        parsed.netloc,
        parsed.path,
        parsed.params,
        urllib.parse.urlencode(clean_query),
        parsed.fragment
    ))
    return rebuilt


def format_safe_event_alert(event_dict: dict, lang: str = "en") -> Tuple[str, Optional[dict]]:
    """
    Formats Calendar / Exam alerts in the privacy-compliant style:
    📅 New exam
    💊 [Subject]
    📝 [Assessment]
    🗓 [Date]
    ⏰ [Time] · Cairo

    Only includes fields supported by the source.
    Includes source button ONLY if its link passes privacy verification.
    """
    raw_title = event_dict.get("title", "Exam / Quiz")
    course_cand = event_dict.get("course") or event_dict.get("subject") or ""

    # Split title if possible
    # e.g. "Pharma II: Midterm Exam" -> Subject: "Pharma II", Assessment: "Midterm Exam"
    subject = ""
    assessment = raw_title
    for delim in [":", " — ", " – ", " - ", " | "]:
        if delim in raw_title:
            parts = [p.strip() for p in raw_title.split(delim, 1)]
            if len(parts) == 2 and parts[0] and parts[1]:
                subject = sanitize_text(parts[0])
                assessment = sanitize_text(parts[1])
                break

    if not subject and course_cand:
        if not is_owner_identity_string(course_cand) and "@" not in course_cand:
            subject = sanitize_text(course_cand)

    assessment = sanitize_text(assessment)

    # If subject looks like an email or owner identity, clear it
    if is_owner_identity_string(subject) or "@" in subject:
        subject = ""

    when = event_dict.get("when")
    date_str = ""
    time_str = ""
    if when:
        try:
            from zoneinfo import ZoneInfo
            cairo_tz = ZoneInfo("Africa/Cairo")
        except Exception:
            import datetime as dt
            cairo_tz = dt.timezone(dt.timedelta(hours=3))

        when_c = when.astimezone(cairo_tz) if hasattr(when, "astimezone") else when
        date_str = when_c.strftime("%a, %d %b %Y") if hasattr(when_c, "strftime") else str(when)[:10]

        is_all_day = event_dict.get("all_day", False)
        if is_all_day:
            time_str = "طوال اليوم" if lang == "ar" else "All day"
        elif hasattr(when_c, "strftime"):
            time_str = f"{when_c.strftime('%I:%M %p')} · " + ("بتوقيت القاهرة" if lang == "ar" else "Cairo")

    # Build concise mobile-friendly lines
    lines = []
    if lang == "ar":
        lines.append("📅 <b>امتحان جديد</b>")
        if subject:
            lines.append(f"💊 {subject}")
        if assessment:
            lines.append(f"📝 {assessment}")
        if date_str:
            lines.append(f"🗓 {date_str}")
        if time_str:
            lines.append(f"⏰ {time_str}")
    else:
        lines.append("📅 <b>New exam</b>")
        if subject:
            lines.append(f"💊 {subject}")
        if assessment:
            lines.append(f"📝 {assessment}")
        if date_str:
            lines.append(f"🗓 {date_str}")
        if time_str:
            lines.append(f"⏰ {time_str}")

    # Inspect and sanitize link
    raw_link = event_dict.get("link", "")
    safe_link = inspect_and_sanitize_link(raw_link)
    markup = None
    if safe_link:
        btn_text = "📅 فتح الموعد" if lang == "ar" else "📅 Open event"
        markup = {"inline_keyboard": [[{"text": btn_text, "url": safe_link}]]}

    return "\n".join(lines), markup


def sanitize_pdf_metadata(meta: dict, lang: str = "en") -> dict:
    """
    Sanitizes all metadata and text fields before ReportLab PDF rendering.
    Enforces neutral institutional author/creator fields.
    """
    clean_meta = dict(meta)

    # Institutional Author & Creator
    clean_meta["author"] = "كلية الصيدلة - جامعة القاهرة" if lang == "ar" else "Cairo University Faculty of Pharmacy"
    clean_meta["creator"] = "بوت كلية الصيدلة" if lang == "ar" else "Faculty of Pharmacy Study Bot"

    # Sanitize title, subject, course
    if "title" in clean_meta:
        clean_meta["title"] = sanitize_text(clean_meta["title"])
    if "subject" in clean_meta:
        clean_meta["subject"] = sanitize_text(clean_meta["subject"])
    if "course" in clean_meta:
        c_str = str(clean_meta["course"])
        if is_owner_identity_string(c_str) or "@" in c_str:
            clean_meta["course"] = "Faculty Course" if lang != "ar" else "مقرر دراسي"
        else:
            clean_meta["course"] = sanitize_text(c_str)

    # Inspect and sanitize source link
    if "link" in clean_meta:
        clean_meta["link"] = inspect_and_sanitize_link(clean_meta["link"]) or ""

    # Sanitize filename / source file
    if "source_file" in clean_meta:
        sf = os.path.basename(clean_meta["source_file"])
        clean_meta["source_file"] = sanitize_text(sf)

    return clean_meta


def sanitize_ai_prompt(prompt: str) -> str:
    """Strips connected account owner identity before sending text to Groq AI."""
    return sanitize_text(prompt)


def sanitize_ai_output(output_text: str) -> str:
    """Checks and scrubs AI output before final delivery or caching."""
    return sanitize_text(output_text)


def get_original_file_disclaimer(lang: str = "en") -> str:
    """Returns disclaimer distinguishing original source uploads from privacy-verified generated content."""
    if lang == "ar":
        return "\n⚠️ <i>ملاحظة: هذا هو الملف الأصلي المرفوع على المنصة دون تعديل، وليس ملخصًا مفحوصًا عبر طبقة الخصوصية.</i>"
    return "\n⚠️ <i>Note: This is the original uploaded document as-is; it is not AI-generated or privacy-filtered.</i>"


def get_privacy_verified_badge(lang: str = "en") -> str:
    """Returns indicator badge confirming generated content is privacy-verified."""
    if lang == "ar":
        return "🔒 معتمد الخصوصية"
    return "🔒 Privacy-Verified"
