"""
humanizer_engine.py
===================
Deterministic anti-AI-slop filter, prompt ruleset, and AI-tell scorer implementing
the 55-pattern Humanizer specification across all bot-generated text.

Guardrails:
- Preserves scientific accuracy, drug/organism/receptor names, numerical dosages, and units.
- Preserves inline HTML formatting tags (<b>...</b>, <i>...</i>, <code>...</code>).
- Preserves standard hyphens in scientific compounds (5-HT2A, beta-1, Gram-negative).
- Never alters option letter prefixes ("A. ", "B. ", "C. ", "D. ") or answer keys.
"""

import re
import math
from typing import Dict, List, Any, Tuple


# Compact Always-On instruction block injected into every AI generation prompt
ALWAYS_ON_PROMPT_RULES = """
HUMANIZER WRITING STYLE (MANDATORY — NO AI SLOP):
- Write like a sharp, experienced clinical instructor speaking directly to students.
- Vary sentence length naturally (burstiness): mix short, punchy 5-10 word takeaways with detailed 18-26 word mechanistic explanations. Never write 3 sentences of the same length in a row.
- Use active voice and direct verbs ("is", "are", "has", "blocks", "inhibits", "causes"). Never use copula-avoidance phrases ("serves as", "stands as", "boasts", "features", "functions as a pivotal").
- BANNED AI WORDS: Never use delve, tapestry, testament, underscore, multifaceted, realm, seamless, seamlessly, robust, pivotal, crucial, paramount, leverage, utilize, notably, furthermore, moreover, "it is worth noting", "it is important to note", "in conclusion", "to sum up", or "let's dive in".
- NO EM DASHES IN PROSE: Do not use em dashes (—) in explanations or body sentences; use commas, colons, periods, or parentheses instead.
- NO THROAT-CLEARING: Never start with "This section explores...", "This study companion explains...", or "In this overview...". Start directly with the scientific fact, mechanism, or clinical rule.
"""


# Blacklisted AI vocabulary (P7) for scoring and replacement
AI_VOCAB_BLACKLIST = {
    "delve", "delves", "delving", "tapestry", "testament", "underscore",
    "underscores", "underscoring", "multifaceted", "realm", "seamless",
    "seamlessly", "robust", "pivotal", "crucial", "paramount", "leverage",
    "leverages", "leveraging", "utilize", "utilizes", "utilizing",
    "utilization", "notably", "furthermore", "moreover", "holistic",
    "synergy", "synergistic", "paradigm", "groundbreaking", "beacon",
    "intricate", "intricacies", "meticulous", "meticulously", "embark",
    "foster", "fostering", "bolster", "bolsters", "spearhead", "cornerstone",
}

# Invisible Unicode watermarks / obfuscation characters (P52)
_RE_INVISIBLE_UNICODE = re.compile(r"[\u200b\u200c\u200d\u2060\u00ad\ufeff]")

# Broken citation / reference leaks (P34)
_RE_CITATION_LEAKS = re.compile(
    r"(?:citeturn\d+[a-z]+\d+|oai_citation:\d+[^\s\]]*|\[cite:\s*[^\]]+\]|\[span_\d+\]\([^\)]*\)|【\d+†[^】]+】)",
    re.IGNORECASE,
)

# Chatbot artifact openers & sign-offs (P29, P30, P19, P32)
_RE_CHATBOT_OPENERS = [
    re.compile(r"^(?:Sure!|Certainly!|Of course!|Here is|Here's)\s+[^:\.\n]+[:\.]\s*", re.IGNORECASE),
    re.compile(
        r"^(?:In this (?:section|topic|module|chapter|overview|lecture),?\s+we\s+(?:will\s+)?(?:explore|examine|discuss|cover|look at)\s+)",
        re.IGNORECASE,
    ),
    re.compile(
        r"^(?:Let's|Let us)\s+(?:dive into|delve into|explore|take a closer look at)\s+",
        re.IGNORECASE,
    ),
    re.compile(
        r"^(?:It is|It's)\s+(?:worth noting|important to note|important to remember|crucial to note|essential to note|interesting to note)\s+that\s+",
        re.IGNORECASE,
    ),
    re.compile(
        r"^(?:Notably|Furthermore|Moreover|Additionally|Importantly|Crucially|Significantly),\s+",
        re.IGNORECASE,
    ),
    re.compile(
        r"^(?:In conclusion|To sum up|In summary|To summarize|All in all|Ultimately),\s+",
        re.IGNORECASE,
    ),
]

# Mid-sentence filler and throat-clearing phrases (P8, P19, P21, P22, P32)
_PHRASE_REPLACEMENTS: List[Tuple[re.Pattern, str]] = [
    (re.compile(r"\b[Ii]t is worth noting that\s+"), ""),
    (re.compile(r"\b[Ii]t's worth noting that\s+"), ""),
    (re.compile(r"\b[Ii]t is important to note that\s+"), ""),
    (re.compile(r"\b[Ii]t is crucial to note that\s+"), ""),
    (re.compile(r"\b[Ii]t should be noted that\s+"), ""),
    (re.compile(r"\b[Nn]eedless to say,\s*"), ""),
    (re.compile(r"\bdue to the fact that\b", re.IGNORECASE), "because"),
    (re.compile(r"\bin order to\b", re.IGNORECASE), "to"),
    (re.compile(r"\bat this point in time\b", re.IGNORECASE), "now"),
    (re.compile(r"\bhas the ability to\b", re.IGNORECASE), "can"),
    (re.compile(r"\bhave the ability to\b", re.IGNORECASE), "can"),
    (re.compile(r"\bin the realm of\b", re.IGNORECASE), "in"),
    (re.compile(r"\ba testament to\b", re.IGNORECASE), "proof of"),
    (re.compile(r"\bserves as a\b", re.IGNORECASE), "is a"),
    (re.compile(r"\bserves as an\b", re.IGNORECASE), "is an"),
    (re.compile(r"\bserve as a\b", re.IGNORECASE), "are a"),
    (re.compile(r"\bstands as a\b", re.IGNORECASE), "is a"),
    (re.compile(r"\bstand as a\b", re.IGNORECASE), "are a"),
    (re.compile(r"\bboasts a\b", re.IGNORECASE), "has a"),
    (re.compile(r"\bboasts an\b", re.IGNORECASE), "has an"),
    (re.compile(r"\bplays a pivotal role in\b", re.IGNORECASE), "drives"),
    (re.compile(r"\bplays a crucial role in\b", re.IGNORECASE), "drives"),
    (re.compile(r"\bplay a pivotal role in\b", re.IGNORECASE), "drive"),
    (re.compile(r"\bplay a crucial role in\b", re.IGNORECASE), "drive"),
    (re.compile(r"\bdelves into\b", re.IGNORECASE), "examines"),
    (re.compile(r"\bdelve into\b", re.IGNORECASE), "examine"),
    (re.compile(r"\bdelving into\b", re.IGNORECASE), "examining"),
]

# Word-level replacements (case-preserving via helper)
_WORD_REPLACEMENTS: List[Tuple[re.Pattern, str]] = [
    (re.compile(r"\butilization\b", re.IGNORECASE), "use"),
    (re.compile(r"\butilizes\b", re.IGNORECASE), "uses"),
    (re.compile(r"\butilizing\b", re.IGNORECASE), "using"),
    (re.compile(r"\butilize\b", re.IGNORECASE), "use"),
    (re.compile(r"\bleverages\b", re.IGNORECASE), "uses"),
    (re.compile(r"\bleveraging\b", re.IGNORECASE), "using"),
    (re.compile(r"\bleverage\b", re.IGNORECASE), "use"),
    (re.compile(r"\bunderscores\b", re.IGNORECASE), "shows"),
    (re.compile(r"\bunderscoring\b", re.IGNORECASE), "showing"),
    (re.compile(r"\bunderscore\b", re.IGNORECASE), "show"),
    (re.compile(r"\bpivotal\b", re.IGNORECASE), "key"),
    (re.compile(r"\bcrucial\b", re.IGNORECASE), "key"),
    (re.compile(r"\bparamount\b", re.IGNORECASE), "essential"),
    (re.compile(r"\bmultifaceted\b", re.IGNORECASE), "complex"),
    (re.compile(r"\bseamlessly\b", re.IGNORECASE), "smoothly"),
    (re.compile(r"\bseamless\b", re.IGNORECASE), "smooth"),
    (re.compile(r"\brobust\b", re.IGNORECASE), "strong"),
    (re.compile(r"\bmeticulously\b", re.IGNORECASE), "carefully"),
    (re.compile(r"\bmeticulous\b", re.IGNORECASE), "careful"),
    (re.compile(r"\bgroundbreaking\b", re.IGNORECASE), "major"),
    (re.compile(r"\bfostering\b", re.IGNORECASE), "building"),
    (re.compile(r"\bfosters\b", re.IGNORECASE), "builds"),
    (re.compile(r"\bfoster\b", re.IGNORECASE), "build"),
    (re.compile(r"\bbolstering\b", re.IGNORECASE), "supporting"),
    (re.compile(r"\bbolsters\b", re.IGNORECASE), "supports"),
    (re.compile(r"\bbolster\b", re.IGNORECASE), "support"),
    (re.compile(r"\brealm\b", re.IGNORECASE), "field"),
    (re.compile(r"\btestament\b", re.IGNORECASE), "proof"),
    (re.compile(r"\btapestry\b", re.IGNORECASE), "mix"),
]


def _match_case(source_word: str, replacement: str) -> str:
    """Preserves leading capitalization when replacing a word or phrase."""
    if not source_word or not replacement:
        return replacement
    if source_word.isupper() and len(source_word) > 1:
        return replacement.upper()
    if source_word[0].isupper():
        return replacement[0].upper() + replacement[1:]
    return replacement


def _ensure_leading_capital(text: str) -> str:
    """If stripping an opener left a lowercase start at the beginning of a sentence, capitalize it."""
    if not text:
        return text
    # Skip leading HTML tag like <b> if present
    m = re.match(r"^(\s*(?:<[^>]+>\s*)*)([a-z])", text)
    if m:
        prefix, first_char = m.group(1), m.group(2)
        return prefix + first_char.upper() + text[m.end():]
    return text


def humanize_prose(text: str, strip_em_dashes: bool = True) -> str:
    """
    Cleans AI-tell patterns from a prose string while preserving HTML tags,
    scientific terminology, drug dosages, and verbatim accuracy.
    """
    if not text or not isinstance(text, str):
        return text

    out = text

    # 1. Strip P52 invisible Unicode obfuscation
    out = _RE_INVISIBLE_UNICODE.sub("", out)

    # 2. Strip P34 leaked reference / citation artifacts
    out = _RE_CITATION_LEAKS.sub("", out)

    # 3. Strip P29/P19/P32 throat-clearing openers
    changed_opener = False
    for pat in _RE_CHATBOT_OPENERS:
        new_out = pat.sub("", out)
        if new_out != out:
            out = new_out
            changed_opener = True

    # Also strip sentence-initial "Furthermore, " / "Moreover, " / "Notably, " after a period
    out = re.sub(
        r"([\.\!\?]\s+)(?:Furthermore|Moreover|Additionally|Notably|Importantly|Crucially),\s+([a-z])",
        lambda m: m.group(1) + m.group(2).upper(),
        out,
    )

    # 4. Phrase-level replacements
    for pat, repl in _PHRASE_REPLACEMENTS:
        if repl == "":
            def _strip_and_cap(m):
                return ""
            prev = out
            out = pat.sub(_strip_and_cap, out)
            if out != prev:
                changed_opener = True
        else:
            out = pat.sub(lambda m, r=repl: _match_case(m.group(0), r), out)

    # 5. Word-level AI vocabulary replacements
    for pat, repl in _WORD_REPLACEMENTS:
        out = pat.sub(lambda m, r=repl: _match_case(m.group(0), r), out)

    # 6. P13 Em-dash removal in prose
    if strip_em_dashes and "\u2014" in out:
        # Replace " — " or "—" between words/tags with ", " or " - "
        out = re.sub(r"\s*\u2014\s*", ", ", out)
        # Clean up any double punctuation like ", ," or ":," or ".,"
        out = re.sub(r",\s*,", ",", out)
        out = re.sub(r"([:;])\s*,", r"\1", out)
        out = re.sub(r",\s*([\.\!\?;:])", r"\1", out)

    if changed_opener:
        out = _ensure_leading_capital(out)

    # Normalize multiple spaces and stray spaces before punctuation
    out = re.sub(r"[ \t]{2,}", " ", out)
    out = re.sub(r"[ \t]+([\.\!\?,;:])", r"\1", out)
    return out.strip()


def humanize_summary_card(card: Dict[str, Any]) -> Dict[str, Any]:
    """Applies humanize_prose across all prose fields of a structured summary topic card."""
    if not card or not isinstance(card, dict):
        return card

    for str_key in ("main_idea", "analogy", "what_is_this_about", "overview"):
        if isinstance(card.get(str_key), str) and card[str_key]:
            card[str_key] = humanize_prose(card[str_key])

    for list_key in ("how_it_works", "cautions", "clinical_cautions", "quick_recap"):
        if isinstance(card.get(list_key), list):
            card[list_key] = [
                humanize_prose(item) if isinstance(item, str) else item
                for item in card[list_key]
            ]

    if isinstance(card.get("key_terms"), list):
        for kt in card["key_terms"]:
            if isinstance(kt, dict) and isinstance(kt.get("definition"), str):
                kt["definition"] = humanize_prose(kt["definition"])

    if isinstance(card.get("mechanism_flow"), list):
        for mf in card["mechanism_flow"]:
            if isinstance(mf, dict) and isinstance(mf.get("description"), str):
                mf["description"] = humanize_prose(mf["description"])

    if isinstance(card.get("blocks"), list):
        for blk in card["blocks"]:
            if not isinstance(blk, dict):
                continue
            b_type = blk.get("type", "")
            content = blk.get("content")
            if isinstance(content, str):
                blk["content"] = humanize_prose(content)
            elif isinstance(content, list):
                if b_type in ("bullet_list", "steps", "caution"):
                    blk["content"] = [
                        humanize_prose(x) if isinstance(x, str) else x
                        for x in content
                    ]
                elif b_type == "definitions":
                    for d in content:
                        if isinstance(d, dict) and isinstance(d.get("definition"), str):
                            d["definition"] = humanize_prose(d["definition"])

    return card


def humanize_question_item(q: Dict[str, Any]) -> Dict[str, Any]:
    """
    Applies humanize_prose to a question item while keeping option prefixes ('A. ', etc.),
    answer key letter, and correct_text 100% synchronized.
    """
    if not q or not isinstance(q, dict):
        return q

    if isinstance(q.get("q"), str):
        q["q"] = humanize_prose(q["q"])

    if isinstance(q.get("explanation"), str):
        q["explanation"] = humanize_prose(q["explanation"])

    opts = q.get("options")
    if isinstance(opts, list) and len(opts) == 4:
        new_opts = []
        clean_bodies = []
        for i, opt in enumerate(opts):
            s_opt = str(opt)
            m = re.match(r"^([A-D][\.\)]\s*)(.*)$", s_opt)
            if m:
                prefix, body = m.group(1), m.group(2)
            else:
                prefix, body = f"{chr(65 + i)}. ", s_opt
            h_body = humanize_prose(body.strip())
            clean_bodies.append(h_body)
            new_opts.append(f"{prefix}{h_body}")
        q["options"] = new_opts

        ans = str(q.get("answer", "")).strip().upper()
        m_ans = re.search(r"\b([A-D])\b", ans)
        if m_ans and "correct_text" in q:
            ans_idx = ord(m_ans.group(1)) - ord("A")
            if 0 <= ans_idx < 4:
                q["correct_text"] = clean_bodies[ans_idx]

    return q


def score_ai_tells(text: str) -> Dict[str, Any]:
    """
    Computes the 0-100 AI-Tell Score defined in the Humanizer specification:
      raw = 4 * patterns_hit + 25 * (1 - burstiness_normalized) + 15 * vocab_blacklist_ratio
      score = clamp(round(raw), 0, 100)
    Returns a dict with score, grade, patterns_hit, vocab_hits, and burstiness.
    """
    if not text or not isinstance(text, str) or not text.strip():
        return {"score": 0, "grade": "Pristine", "patterns_hit": 0, "vocab_hits": []}

    clean = re.sub(r"<[^>]+>", "", text)
    words = re.findall(r"[A-Za-z']+", clean.lower())
    word_count = max(1, len(words))

    # 1. Count blacklisted AI vocabulary hits
    vocab_hits = [w for w in words if w in AI_VOCAB_BLACKLIST]
    # Normalize ratio so 5% blacklisted words = 1.0
    vocab_ratio = min(1.0, (len(vocab_hits) / word_count) * 20.0)

    # 2. Detect structural / phrase patterns hit
    patterns_hit = 0
    if vocab_hits:
        patterns_hit += min(5, len(set(vocab_hits)))
    if "\u2014" in clean:
        patterns_hit += 1
    if _RE_INVISIBLE_UNICODE.search(text):
        patterns_hit += 1
    if _RE_CITATION_LEAKS.search(text):
        patterns_hit += 1
    for pat in _RE_CHATBOT_OPENERS:
        if pat.search(clean):
            patterns_hit += 1
    for pat, _ in _PHRASE_REPLACEMENTS:
        if pat.search(clean):
            patterns_hit += 1

    # 3. Sentence length burstiness (std_dev / mean of sentence word counts)
    sentences = [s.strip() for s in re.split(r"[\.\!\?]+", clean) if len(s.strip().split()) >= 2]
    if len(sentences) >= 2:
        lengths = [len(s.split()) for s in sentences]
        mean_len = sum(lengths) / len(lengths)
        variance = sum((L - mean_len) ** 2 for L in lengths) / len(lengths)
        std_dev = math.sqrt(variance)
        cv = std_dev / max(1.0, mean_len)
        # Human prose typically has CV >= 0.35; normalize to [0, 1]
        burstiness_normalized = min(1.0, cv / 0.35)
    else:
        # Single sentence cannot exhibit multi-sentence monotony
        burstiness_normalized = 0.85

    raw = (4.0 * patterns_hit) + (25.0 * (1.0 - burstiness_normalized)) + (15.0 * vocab_ratio)
    score = max(0, min(100, int(round(raw))))

    if score <= 20:
        grade = "Pristine"
    elif score <= 40:
        grade = "Mostly human"
    elif score <= 60:
        grade = "Mixed"
    elif score <= 80:
        grade = "Heavy AI"
    else:
        grade = "Pure slop"

    return {
        "score": score,
        "grade": grade,
        "patterns_hit": patterns_hit,
        "vocab_hits": sorted(set(vocab_hits)),
        "burstiness_normalized": round(burstiness_normalized, 2),
    }
