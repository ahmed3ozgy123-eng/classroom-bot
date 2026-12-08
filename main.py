import json, os, re, urllib.parse, urllib.request, urllib.error
import datetime as dt
from zoneinfo import ZoneInfo
from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request
from googleapiclient.discovery import build
import functions_framework
try:
    from dotenv import load_dotenv
    load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"), override=False)
except ImportError:
    pass
import ai_resilience

os.environ["OAUTHLIB_RELAX_TOKEN_SCOPE"] = "1"
TOKEN = (os.getenv("TELEGRAM_BOT_TOKEN") or os.getenv("BOT_TOKEN") or "").strip()
CHAT_ID = str(os.getenv("CHAT_ID", "")).strip()

try:
    CAIRO = ZoneInfo("Africa/Cairo")
except Exception:
    CAIRO = dt.timezone(dt.timedelta(hours=3))

QUIZ_WORDS = re.compile(r"quiz|exam|test|midterm|final|periodical|practical|oral\s*exam|assessment|mcq|كويز|امتحان|اختبار|شفوي|دوري|ميدترم", re.I)
TG = f"https://api.telegram.org/bot{TOKEN}"


def send(text):
    for i in range(0, len(text), 4000):
        data = urllib.parse.urlencode({"chat_id": CHAT_ID, "text": text[i:i + 4000]}).encode()
        urllib.request.urlopen(f"{TG}/sendMessage", data)


def load_classroom(service):
    data = []
    courses = service.courses().list(courseStates=["ACTIVE"]).execute().get("courses", [])
    for c in courses:
        works, anns = [], []
        try:
            works = service.courses().courseWork().list(courseId=c["id"]).execute().get("courseWork", [])
        except Exception as e:
            print("coursework error", c["name"], e)
        try:
            anns = service.courses().announcements().list(courseId=c["id"]).execute().get("announcements", [])
        except Exception as e:
            print("announcement error", c["name"], e)
        data.append((c, works, anns))
    return data


def due_of(w):
    if "dueDate" not in w:
        return None
    d, t = w["dueDate"], w.get("dueTime", {})
    return dt.datetime(d["year"], d["month"], d["day"], t.get("hours", 0), t.get("minutes", 0),
                       tzinfo=dt.timezone.utc)


def fmt_due(when):
    return when.astimezone(CAIRO).strftime("%A %d %B %Y, %I:%M %p")


def w_text(w):
    return f"{w.get('title', '')} {w.get('description', '')}"


def materials_of(w):
    out = []
    for m in w.get("materials", []):
        for kind in ("driveFile", "link", "youtubeVideo", "form"):
            if kind in m:
                obj = m[kind].get("driveFile", m[kind])
                out.append(obj.get("title") or obj.get("url") or kind)
    return out


def ask_ai(prompt, json_mode=False):
    try:
        return ai_resilience.get_ai_manager().ask_ai(prompt, json_mode=json_mode)
    except Exception as e:
        print(f"Groq AI error: {e}")
        return None


DATE_RE = re.compile(r"\b(\d{1,2})[/\-.](\d{1,2})(?:[/\-.](\d{2,4}))?\b")


def posted_of(a):
    t = a.get("updateTime") or a.get("creationTime")
    return dt.datetime.fromisoformat(t.replace("Z", "+00:00")) if t else None


def from_assignments(data, now):
    out = []
    for c, works, _ in data:
        for w in works:
            when = due_of(w)
            if when and when > now and QUIZ_WORDS.search(w_text(w)):
                out.append({"when": when, "source": "Classroom assignment", "title": w.get("title", ""),
                            "course": c, "link": w.get("alternateLink", ""),
                            "details": w.get("description", ""), "materials": materials_of(w)})
    return out


def from_announcements(data, now):
    cands = []
    for c, _, anns in data:
        for a in anns:
            p = posted_of(a)
            if QUIZ_WORDS.search(a.get("text", "")) and p and (now - p).days <= 45:
                cands.append((c, a, p))
    if not cands:
        return []
    out = []
    today = now.astimezone(CAIRO).strftime("%Y-%m-%d (%A)")
    listing = "\n\n".join(
        f"[{i}] Course: {c['name']}\nPosted: {p.astimezone(CAIRO):%Y-%m-%d %A}\nText: {a.get('text', '')[:1500]}"
        for i, (c, a, p) in enumerate(cands))
    prompt = f"""Today is {today}. Below are university course announcements (may be Arabic or English).
For every quiz, exam, test or midterm they announce, work out its date (use the posted date to resolve
words like "next Monday" or "tomorrow"; dates like 20/10 are day/month).
Return ONLY a JSON array of objects: {{"i": <announcement number>, "title": "<short name>",
"date": "YYYY-MM-DD", "time": "HH:MM" or null, "topics": "<topics/lectures mentioned or empty>"}}.
Skip quizzes whose date cannot be determined. Return [] if none.

{listing}"""
    raw = ask_ai(prompt, json_mode=True)
    found = None
    if raw:
        cleaned = raw.strip()
        if cleaned.startswith("```"):
            cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
            cleaned = re.sub(r"\s*```$", "", cleaned)
        try:
            found = json.loads(cleaned)
        except Exception:
            pass
    if found is not None:
        for q in found:
            try:
                c, a, p = cands[int(q["i"])]
                hh, mm = (q.get("time") or "09:00").split(":")[:2]
                y, mo, d = map(int, q["date"].split("-"))
                when = dt.datetime(y, mo, d, int(hh), int(mm), tzinfo=CAIRO)
                out.append({"when": when, "source": "Classroom announcement", "title": q.get("title") or "Quiz",
                            "course": c, "link": a.get("alternateLink", ""),
                            "details": (q.get("topics") or "") + "\n" + a.get("text", "")[:1500], "materials": []})
            except Exception:
                pass
    else:
        for c, a, p in cands:
            for m in DATE_RE.finditer(a.get("text", "")):
                d, mo = int(m.group(1)), int(m.group(2))
                y = int(m.group(3)) if m.group(3) else p.year
                if y < 100:
                    y += 2000
                try:
                    when = dt.datetime(y, mo, d, 9, 0, tzinfo=CAIRO)
                except ValueError:
                    continue
                if not m.group(3) and when < p - dt.timedelta(days=1):
                    when = when.replace(year=y + 1)
                out.append({"when": when, "source": "Classroom announcement", "title": "Quiz (from announcement)",
                            "course": c, "link": a.get("alternateLink", ""),
                            "details": a.get("text", "")[:1500], "materials": []})
    return [q for q in out if q["when"] > now]


def from_calendar(creds, now):
    out = []
    cal_error = None
    try:
        cal = build("calendar", "v3", credentials=creds)
        cals = cal.calendarList().list().execute().get("items", [])
    except Exception as e:
        return out, str(e)
    tmax = now + dt.timedelta(days=90)
    for ci in cals:
        try:
            evs = cal.events().list(calendarId=ci["id"], timeMin=now.isoformat(), timeMax=tmax.isoformat(),
                                    singleEvents=True, orderBy="startTime", maxResults=100).execute().get("items", [])
        except Exception:
            continue
        for ev in evs:
            text = f"{ev.get('summary', '')} {ev.get('description', '')}"
            if not QUIZ_WORDS.search(text):
                continue
            st = ev.get("start", {})
            if "dateTime" in st:
                when = dt.datetime.fromisoformat(st["dateTime"].replace("Z", "+00:00"))
            else:
                y, mo, d = map(int, st["date"].split("-"))
                when = dt.datetime(y, mo, d, 9, 0, tzinfo=CAIRO)
            if when.tzinfo is None:
                when = when.replace(tzinfo=CAIRO)
            if when <= now:
                continue
            out.append({"when": when, "source": f"Google Calendar ({ci.get('summary', '')})",
                        "title": ev.get("summary", "Quiz"), "course": None, "link": ev.get("htmlLink", ""),
                        "details": ev.get("description", "") or "", "materials": []})
    return out, None


def quiz_reply(data, creds):
    now = dt.datetime.now(dt.timezone.utc)
    cal_items, cal_err = from_calendar(creds, now)
    quizzes = from_assignments(data, now) + from_announcements(data, now) + cal_items
    quizzes.sort(key=lambda q: q["when"])
    uniq = []
    for q in quizzes:
        if not any(abs((q["when"] - u["when"]).total_seconds()) < 86400 and
                   (q["title"].lower()[:12] in u["title"].lower() or u["title"].lower()[:12] in q["title"].lower())
                   for u in uniq):
            uniq.append(q)
    quizzes = uniq

    if not quizzes:
        upcoming = sorted(((due_of(w), c, w) for c, ws, _ in data for w in ws
                           if due_of(w) and due_of(w) > now), key=lambda x: x[0])
        if not upcoming:
            msg = "No upcoming quizzes found in Classroom assignments, announcements, or Google Calendar."
        else:
            when, c, w = upcoming[0]
            msg = (f"No upcoming quiz found in Classroom or Calendar.\nYour nearest deadline is:\n"
                   f"{w.get('title', '')} ({c['name']})\nDue: {fmt_due(when)}\n{w.get('alternateLink', '')}")
        if cal_err:
            msg += f"\n\n⚠️ Note: Google Calendar unavailable ({cal_err[:60]})"
        return msg

    q = quizzes[0]
    c = q["course"]
    days = (q["when"] - now).total_seconds() / 86400

    course_name = c["name"] if c else ""
    if not c and data:
        t_low = (q["title"] + " " + q["details"]).lower()
        for cc, _, _ in data:
            c_n = cc.get("name", "")
            words = [w.lower() for w in re.findall(r"[A-Za-z\u0600-\u06FF]{4,}", c_n)
                     if w.lower() not in {"fall", "spring", "code"}]
            if words and any(w in t_low for w in words):
                c = cc
                course_name = c["name"]
                break
            codes = re.findall(r"[A-Za-z]{3}\s*\d{3}", c_n)
            if any(re.sub(r"\s+", "", cd).lower() in re.sub(r"\s+", "", t_low) for cd in codes):
                c = cc
                course_name = c["name"]
                break

    if not course_name:
        course_name = (q["source"].replace("Google Calendar (", "").rstrip(")")
                       if "Google Calendar" in q["source"] else "(from calendar)")

    ann_text = ""
    if c:
        course_anns = next((a for cc, _, a in data if cc["id"] == c["id"]), [])
        ann_text = "\n---\n".join(a.get("text", "")[:800] for a in course_anns[:5])

    header = (f"Nearest quiz: {q['title']}\nCourse: {course_name}\nWhen: {fmt_due(q['when'])} "
              f"(in {days:.1f} days)\nFound in: {q['source']}\n{q['link']}")
    if q["materials"]:
        header += "\nMaterials: " + ", ".join(q["materials"])
    if len(quizzes) > 1:
        header += "\n\nOther upcoming quizzes:\n" + "\n".join(
            f"- {o['title']} ({o['course']['name'] if o['course'] else 'Calendar'}): {fmt_due(o['when'])}"
            for o in quizzes[1:4])
    if cal_err:
        header += f"\n\n⚠️ Note: Google Calendar unavailable ({cal_err[:60]})"

    prompt = f"""I am a pharmacy student at Cairo University. I have a quiz coming up.
Course: {course_name}
Quiz: {q['title']}
Details: {q['details'][:2000] or '(none)'}
Attached materials: {', '.join(q['materials']) or '(none)'}
Time left: {days:.1f} days
Recent announcements from this course:
{ann_text or '(none)'}

Write a short, practical study plan for this quiz in plain text (no markdown symbols).
Include: which topics to focus on (based on the info above), a day-by-day schedule fitting the time left,
active-recall and practice techniques suited to this subject, and a quick checklist for the night before.
If the topic is unclear, say what I should check with the instructor. Keep it under 350 words."""
    plan = ask_ai(prompt)
    if plan:
        return header + "\n\nHow to study:\n" + plan
    return header + "\n\n(Study plan unavailable: check GROQ_API_KEY.)"


@functions_framework.http
def telegram_webhook(request):
    if request.method != "POST":
        return ("OK", 200)

    try:
        update = request.get_json(silent=True) or {}
    except Exception:
        return ("OK", 200)

    msg = update.get("message") or {}
    chat_id = str(msg.get("chat", {}).get("id", "")).strip()

    # Security check: only respond to your own chat ID
    if chat_id != CHAT_ID:
        return ("OK", 200)

    text = (msg.get("text") or "").strip().lower()

    if text.startswith("/quiz"):
        send("Looking for your nearest quiz...")
        creds = Credentials.from_authorized_user_info(json.loads(os.environ["GOOGLE_TOKEN_JSON"]))
        if not creds.valid:
            creds.refresh(Request())
        service = build("classroom", "v1", credentials=creds)
        data = load_classroom(service)
        send(quiz_reply(data, creds))
    elif text.startswith("/help") or text.startswith("/start"):
        send("Commands:\n/quiz - nearest quiz and how to study for it")

    return ("OK", 200)
