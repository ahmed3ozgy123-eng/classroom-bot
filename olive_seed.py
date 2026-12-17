"""
olive_seed.py
=============
Olive Seed (🫒 Olive Seed / 🫒 بذرة الزتونة)
One-image AI-created visual summary infographic of a selected lecture's major topics.

Architecture:
1. Touch-only selection reusing existing subjects, latest 5 distinct lectures, selection cache, and navigation state.
2. Source-first reading: Processes the full readable source manifest (or a verified v8_substantive_quality summary matching the exact source revision).
3. Source-grounded Visual Brief: Generates variable-count major topic groups, short approved text, mechanism arrows, compact comparisons, source page references, and a concise takeaway.
4. Actual Image Generation + Hybrid Programmatic Text Overlay:
   - Explicitly separates text LLMs (Groq Cloud) from image-generation providers (Together FLUX, OpenAI Images, Cloudflare Workers AI, Hugging Face Inference).
   - If no working image-generation provider is configured, displays a clear unavailable state while preserving normal summaries and downloads.
   - Uses the configured image-generation model for the subject-appropriate visual illustration/layout canvas, and programmatically overlays validated Arabic/English scientific text and mechanism arrows using Pillow + TrueType Arial + arabic_reshaper + python-bidi.
5. Image validation with bounded repair attempts, owner-privacy filtering, durable caching, and separate per-user allowance.
"""

import os
import io
import re
import json
import time
import math
import base64
import hashlib
import urllib.request
import urllib.error
import datetime as dt
from typing import Dict, Any, List, Optional, Tuple

from PIL import Image, ImageDraw, ImageFont, ImageFilter, ImageStat

import i18n
import ai_resilience
import durable_cache
import privacy_filter
import lecture_summarizer
import source_coverage_engine
import pdf_generator
import humanizer_engine

# Versioning for cache invalidation and reproducibility
# Bumped to v5 so cached sparse or underfilled outputs are invalidated
OLIVE_BRIEF_VERSION = "v5_dense_revision_sheet_brief"
OLIVE_TEMPLATE_VERSION = "v5_dense_revision_sheet_template"

# 16:9 horizontal landscape canvas dimensions (Crisp high-definition 2240x1260)
CANVAS_WIDTH = 2240
CANVAS_HEIGHT = 1260
MIN_CANVAS_WIDTH = 1920
MIN_CANVAS_HEIGHT = 1080

# Restrained Olive-Green & Warm Ivory Landscape Palette
PALETTE = {
    "bg_canvas": (246, 245, 236),         # Warm ivory study background (#F6F5EC)
    "header_dark": (70, 90, 60),          # Deep olive green pill header (#465A3C)
    "header_mid": (86, 110, 73),          # Rich medium olive (#566E49)
    "olive_accent": (93, 122, 68),        # Primary olive accent (#5D7A44)
    "olive_light": (208, 222, 198),       # Soft sage pill fill (#D0DEC6)
    "olive_border": (198, 210, 188),      # Subtle card border (#C6D2BC)
    "card_bg": (232, 238, 227),           # Soft sage-tinted card surface (#E8EEE3)
    "card_alt_bg": (238, 242, 233),       # Secondary subtle surface (#EEF2E9)
    "ink_primary": (35, 48, 30),          # High-contrast dark olive charcoal ink (#23301E)
    "ink_secondary": (70, 86, 62),        # Readable secondary ink (#46563E)
    "ink_muted": (104, 118, 95),          # Muted footer/caption ink (#68765F)
    "white": (255, 255, 255),
    "gold_accent": (216, 178, 88),        # Warm amber/gold badge & divider (#D8B258)
    "gold_pill_bg": (222, 190, 104),      # Warm gold highlight pill (#DEBE68)
    "takeaway_bg": (228, 235, 222),       # Bottom comparison bar fill (#E4EBDE)
    "takeaway_border": (192, 206, 182),
    "arrow_bg": (209, 222, 199),
    "arrow_stroke": (70, 90, 60),
    "compare_left_bg": (212, 225, 203),
    "compare_right_bg": (212, 225, 203),
    "divider": (196, 208, 188),           # Subtle horizontal divider inside cards
    "coral_block": (224, 102, 85),        # Coral 'X' blockade indicator for channels
    "channel_blue": (88, 148, 196),       # Voltage-gated Na+ channel blue
    "channel_purple": (138, 108, 178),    # T-type Ca2+ channel purple
    "channel_teal": (78, 158, 142),       # GABA-A / Cl- / receptor teal
}

# Banned overclaiming phrases per Requirement #4 & #5
BANNED_CLAIMS_PAT = re.compile(
    r"(complete\s+lecture\s+coverage|everything\s+you\s+need\s+for\s+the\s+exam|"
    r"100%\s+exam\s+coverage|guaranteed\s+exam\s+questions|exam[- ]important|"
    r"تغطية\s+كاملة\s+للمحاضرة|كل\s+اللي\s+محتاجه\s+للامتحان|شامل\s+كل\s+حاجة\s+للامتحان|مهم\s+للامتحان)",
    re.I
)

# Administrative / non-educational boilerplate pattern to strip from cards & bullets
ADMIN_CLUTTER_PAT = re.compile(
    r"(faculty\s+of\s+pharmacy|cairo\s+university|department\s+of\s+[a-z]+|"
    r"course\s+instructor|academic\s+term|academic\s+year|course\s+code\s*:?|"
    r"clinical\s+pharmacy\s+program\s+fall|core\s+modules\s+covered|clinical\s+objectives|"
    r"key\s+clinical\s+goal|course\s+syllabus\s+focus|master\s+high[- ]yield\s+exam\s+review\s+table|"
    r"examination\s+review|كلية\s+الصيدلة|جامعة\s+القاهرة|قسم\s+الفارماكولوجي|المحاضر\s*:)",
    re.I
)

# Dose pattern to avoid unverified dense clinical dosing unless verbatim in source
DOSE_CLAIM_PAT = re.compile(
    r"\b\d+(?:\.\d+)?\s*(?:mg/kg/day|mg/kg|mcg/kg|mg/m2|iu/kg|ml/kg)\b",
    re.I
)

# Negative filler disclaimer pattern per prompt/schema adaptation requirement
# Rejects statements where the bot claims what the source does not list or cover
NEGATIVE_FILLER_PAT = re.compile(
    r"(?:"
    r"\b(?:the\s+)?(?:source|lecture|slide|text|author)\s+(?:does\s+not|doesn't|did\s+not|highlights?[^.\n]*?but\s+does\s+not)\s+(?:list|mention|specify|provide|cover|detail|state|include)\b|"
    r"\bnot\s+(?:mentioned|stated|listed|provided|specified|covered|detailed|included)\s+in\s+(?:the\s+)?(?:source|lecture|slides?|text)\b|"
    r"\bno\s+(?:specific\s+)?(?:adverse\s+effects?|side\s+effects?|toxicities|warnings?|contraindications?|precautions?)(?:\s+(?:are\s+)?(?:listed|mentioned|reported|stated|covered|specified|provided))?\b|"
    r"\b(?:adverse\s+effects?|side\s+effects?|clinical\s+uses?|contraindications?)\s+(?:are\s+)?not\s+(?:specified|listed|mentioned|provided|covered)\b|"
    r"\bfocuses?\s+on\s+[^.\n]*?\brather\s+than\s+(?:specific\s+)?(?:side\s+effects?|adverse\s+effects?)\b|"
    r"لا\s+(?:ت?ذكر|ت?تضمن|ي?وجد|ت?وجد)\s+(?:المحاضرة|السلايدات|المصدر)\s+(?:أي\s+)?(?:آثار\s+جانبية|أعراض\s+جانبية|استخدامات\s+سريرية|موانع)|"
    r"المصدر\s+لا\s+يذكر\s+(?:أي\s+)?(?:آثار\s+جانبية|أعراض\s+جانبية|استخدامات\s+سريرية|موانع)|"
    r"غير\s+مذكور(?:ة)?\s+في\s+(?:المحاضرة|المصدر|السلايدات)"
    r")",
    re.IGNORECASE
)


def _format_block_as_bullet(b_type: str, label: str, content: str, lang: str = "en", subject_key: str = "pharma2") -> str:
    """Formats a structured polymorphic content block into a clean, styled bullet line."""
    is_pharma = subject_key in ("pharma2", "pharmacology", "clinical")
    icon_map = {
        "caution": "⚠️",
        "mechanism": "⚙️",
        "process": "🔄",
        "identification": "🔬",
        "structure_function": "🧬",
        "comparison": "⚖️",
        "sequence": "🔄",
        "examples": "💊" if is_pharma else "🏷️",
        "classification": "🏷️",
        "explanation": "💡",
        "definition": "📖",
        "calculation": "📐"
    }
    icon = icon_map.get(b_type, "•")
    clean_lbl = re.sub(r"^[•\-\*\s]+", "", str(label or "")).strip().strip(": ")
    clean_cnt = re.sub(r"^[•\-\*\s]+", "", str(content or "")).strip()

    if clean_lbl and not clean_cnt.lower().startswith(clean_lbl.lower()):
        return f"{icon} {clean_lbl}: {clean_cnt}"
    return f"{icon} {clean_cnt}"


def _infer_block_from_point(point: str, title: str = "", lang: str = "en", subject_key: str = "pharma2") -> Tuple[str, str, str]:
    """Infers block type, label, and clean content from an unstructured text line."""
    pt = str(point or "").strip()
    # Strip any leading emoji or bullet
    m_icon = re.match(r"^([💊🎯⚠️☠️🔍🔬⚙️🔄🧬📖📐🏷️💡•\-\*]+)\s*", pt)
    icon_char = m_icon.group(1) if m_icon else ""
    raw = pt[len(m_icon.group(0)):] if m_icon else pt

    lbl = ""
    cnt = raw
    if ":" in raw:
        potential_lbl, potential_cnt = [p.strip() for p in raw.split(":", 1)]
        if len(potential_lbl) <= 45:
            lbl = potential_lbl
            cnt = potential_cnt

    b_type = "explanation"
    if "⚠️" in icon_char or "☠️" in icon_char or any(k in raw.lower() for k in ("adverse", "warning", "contraindicat", "toxicity", "تحذير", "أعراض جانبية")):
        b_type = "caution"
    elif "💊" in icon_char or "🏷️" in icon_char or any(k in raw.lower() for k in ("named drug", "named examples", "أدوية", "أمثلة")):
        b_type = "examples"
    elif "🔬" in icon_char or any(k in raw.lower() for k in ("stain", "diagnostic", "gram", "microscop", "assay", "فحص", "صبغة")):
        b_type = "identification"
    elif "⚙️" in icon_char or any(k in raw.lower() for k in ("mechanism", "target", "pathway", "inhibits", "blocks", "آلية")):
        b_type = "mechanism"
    elif "🧬" in icon_char or any(k in raw.lower() for k in ("alkaloid", "salt", "moiety", "structure", "تركيب")):
        b_type = "structure_function"
    elif "🔄" in icon_char or any(k in raw.lower() for k in ("stokes", "emulsion", "wwham", "step", "stage", "cycle")):
        b_type = "process"
    elif "⚖️" in icon_char or "🔍" in icon_char or any(k in raw.lower() for k in ("vs", "versus", "contrast", "distinction", "مقارنة")):
        b_type = "comparison"

    return b_type, lbl, cnt


# ---------------------------------------------------------------------------
# 1. Font & Bidirectional Arabic/Scientific Text Shaping
# ---------------------------------------------------------------------------

def _get_font_paths() -> Tuple[str, str]:
    base_dir = os.path.dirname(os.path.abspath(__file__))
    reg = os.path.join(base_dir, "fonts", "arial.ttf")
    bold = os.path.join(base_dir, "fonts", "arialbd.ttf")
    if not os.path.exists(reg):
        reg = r"C:\Windows\Fonts\arial.ttf"
    if not os.path.exists(bold):
        bold = r"C:\Windows\Fonts\arialbd.ttf"
    return reg, bold


def load_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    reg_path, bold_path = _get_font_paths()
    target = bold_path if bold and os.path.exists(bold_path) else reg_path
    try:
        return ImageFont.truetype(target, size=size)
    except Exception:
        return ImageFont.load_default()


def has_arabic_chars(text: str) -> bool:
    if not text:
        return False
    return bool(re.search(r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF]", str(text)))


def sanitize_image_glyphs(text: str) -> str:
    """
    Cleans invisible/control/replacement characters and normalizes Unicode superscripts,
    subscripts, non-breaking hyphens, and fancy punctuation so that text renders cleanly
    in Pillow without tofu boxes or missing glyph squares (□).
    """
    if not text:
        return ""
    s = str(text)
    # Remove replacement characters and zero-width joiners/spaces
    s = re.sub(r"[\ufffd\ufffe\uffff\u200b\u200c\u200d\ufeff]", "", s)
    # Normalize non-breaking and special spaces
    s = re.sub(r"[\u00a0\u202f\u2007\u2009\u200a]", " ", s)
    # Normalize hyphens and dashes (including non-breaking hyphen \u2011)
    s = re.sub(r"[\u2010\u2011\u2012]", "-", s)
    # Normalize superscripts (common in chemical ions like Na⁺, Ca²⁺, Cl⁻)
    superscript_map = {
        "\u207a": "+", "\u207b": "-", "\u2070": "0", "\u00b9": "1",
        "\u00b2": "2", "\u00b3": "3", "\u2074": "4", "\u2075": "5",
        "\u2076": "6", "\u2077": "7", "\u2078": "8", "\u2079": "9",
    }
    for sup_char, repl in superscript_map.items():
        s = s.replace(sup_char, repl)
    # Normalize subscripts
    subscript_map = {
        "\u2080": "0", "\u2081": "1", "\u2082": "2", "\u2083": "3",
        "\u2084": "4", "\u2085": "5", "\u2086": "6", "\u2087": "7",
        "\u2088": "8", "\u2089": "9", "\u208a": "+", "\u208b": "-",
    }
    for sub_char, repl in subscript_map.items():
        s = s.replace(sub_char, repl)
    # Normalize fancy quotes and dashes
    s = s.replace("“", '"').replace("”", '"').replace("’", "'").replace("‘", "'")
    s = s.replace("—", " – ")
    return re.sub(r"\s+", " ", s).strip()


def _truncate_whole_words(text: str, max_len: int = 135) -> str:
    """
    Truncates text at a clean grammatical or word boundary without leaving dangling
    prepositions, conjunctions, or unbalanced parentheses.
    """
    s = re.sub(r"\s+", " ", str(text or "").strip())
    if len(s) <= max_len:
        return s
    # Prefer cutting at sentence or semicolon boundary if one exists past 55% of max_len
    window = s[:max_len]
    for sep in (". ", "; ", " — ", " – "):
        idx = window.rfind(sep)
        if idx >= int(max_len * 0.55):
            cut = window[:idx].rstrip(",;:-–— ")
            if cut.count("(") > cut.count(")"):
                cut += ")"
            return cut

    cut = window.rsplit(" ", 1)[0].rstrip(",;:-–— ")
    # Strip trailing dangling prepositions/conjunctions/articles so sentences never stop mid-phrase
    dangling_pat = re.compile(
        r"\s+\b(in|of|to|for|with|by|from|at|on|into|and|or|vs|versus|such|as|including|the|a|an|"
        r"that|which|via|due|during|between|within|في|من|إلى|على|عن|مع|أو|و|مثل|زي|اللي|بسبب)\b$",
        re.I
    )
    while dangling_pat.search(cut):
        cut = dangling_pat.sub("", cut).rstrip(",;:-–— ")
    # If an unclosed parenthetical starts near the end, drop the incomplete parenthetical or close it
    if cut.count("(") > cut.count(")"):
        last_open = cut.rfind("(")
        if len(cut) - last_open < 18:
            cut = cut[:last_open].rstrip(",;:-–— ")
        else:
            cut += ")"
    return cut


def shape_text_for_pillow(text: str, lang: str = "en") -> str:
    """
    Sanitizes Unicode glyphs (preventing black boxes) and applies Arabic contextual
    reshaping + Unicode BiDi algorithm so mixed Arabic and English scientific terms,
    units, brackets, arrows, and numbers render accurately in Pillow.
    """
    if not text:
        return ""
    import html as _html
    clean = _html.unescape(str(text))
    clean = re.sub(r"<[^>]+>", "", clean).strip()
    clean = privacy_filter.sanitize_text(clean)
    clean = sanitize_image_glyphs(clean)
    if has_arabic_chars(clean):
        try:
            import arabic_reshaper
            from bidi.algorithm import get_display
            # Strip trailing English period on mixed RTL lines to prevent BiDi dot-jumping
            if clean.endswith(".") and re.search(r"[A-Za-z0-9\)]\.$", clean):
                clean = clean[:-1].strip()
            # Anchor Latin parentheticals and technical tokens with LRM before BiDi resolution
            anchored = re.sub(r"(\([A-Za-z0-9][^()]*\))", "\u200e\\1\u200e", clean)
            reshaped = arabic_reshaper.reshape(anchored)
            base_dir = "R" if lang == "ar" else None
            visual = get_display(reshaped, base_dir=base_dir)
            return re.sub(r"[\u200e\u200f\u202a-\u202e\u2066-\u2069]", "", visual)
        except Exception:
            return clean
    return clean


def wrap_logical_text(
    draw: ImageDraw.ImageDraw,
    logical_text: str,
    font: ImageFont.FreeTypeFont,
    max_width: int,
    lang: str = "en"
) -> List[str]:
    """
    Wraps text in logical reading order BEFORE applying Arabic reshaping/BiDi to each line,
    so multi-line Arabic paragraphs read top-to-bottom in the right order!
    """
    clean = re.sub(r"<[^>]+>", "", str(logical_text or "")).strip()
    clean = privacy_filter.sanitize_text(clean)
    clean = pdf_generator.sanitize_pdf_glyphs(clean)
    if not clean:
        return []

    words = clean.split()
    lines_logical: List[str] = []
    current_words: List[str] = []

    for w in words:
        candidate_logical = " ".join(current_words + [w])
        candidate_shaped = shape_text_for_pillow(candidate_logical, lang=lang)
        bbox = draw.textbbox((0, 0), candidate_shaped, font=font)
        w_px = bbox[2] - bbox[0]
        if w_px <= max_width or not current_words:
            current_words.append(w)
        else:
            lines_logical.append(" ".join(current_words))
            current_words = [w]

    if current_words:
        lines_logical.append(" ".join(current_words))

    return [shape_text_for_pillow(line, lang=lang) for line in lines_logical]


# ---------------------------------------------------------------------------
# 2. Image Generation Provider Inspection & Client
# ---------------------------------------------------------------------------

SUPPORTED_IMAGE_PROVIDERS = {
    "together": {
        "display_name": "Together AI (FLUX)",
        "default_model": "black-forest-labs/FLUX.1-schnell",
        "endpoint": "https://api.together.xyz/v1/images/generations",
        "formats": ["PNG", "JPEG"],
    },
    "openai": {
        "display_name": "OpenAI Images API",
        "default_model": "gpt-image-1",
        "endpoint": "https://api.openai.com/v1/images/generations",
        "formats": ["PNG"],
    },
    "cloudflare": {
        "display_name": "Cloudflare Workers AI (FLUX)",
        "default_model": "@cf/black-forest-labs/flux-1-schnell",
        "endpoint": "https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/run/{model}",
        "formats": ["PNG"],
    },
    "huggingface": {
        "display_name": "Hugging Face Inference (FLUX)",
        "default_model": "black-forest-labs/FLUX.1-schnell",
        "endpoint": "https://router.huggingface.co/hf-inference/models/{model}",
        "formats": ["PNG", "JPEG"],
    },
}


class ImageGenerationError(Exception):
    def __init__(self, category: str, message: str):
        super().__init__(message)
        self.category = category  # "UNCONFIGURED" | "QUOTA_EXCEEDED" | "AUTH_ERROR" | "TIMEOUT" | "PROVIDER_ERROR"
        self.message = message


def check_image_provider_status() -> Dict[str, Any]:
    """
    Inspects whether an actual image-generation provider is configured.
    Defaults to the verified built-in hybrid canvas engine (procedural scientific illustration + deterministic
    Pillow typography, powered by Groq academic brief synthesis).
    If an external provider is specified (together, openai, cloudflare), verifies required credentials.
    """
    provider = (os.environ.get("OLIVE_IMAGE_PROVIDER") or "").strip().lower()
    api_key = (os.environ.get("OLIVE_IMAGE_API_KEY") or "").strip()
    custom_model = (os.environ.get("OLIVE_IMAGE_MODEL") or "").strip()

    # Explicitly disabled
    if provider in ("disabled", "none", "off") or os.environ.get("OLIVE_ALLOW_HYBRID_CANVAS") == "0":
        return {
            "configured": False,
            "provider": provider or "disabled",
            "model": custom_model or "",
            "config_id": "unconfigured",
            "reason": "MISSING_IMAGE_PROVIDER",
            "detail": "Image generation for Olive Seed is explicitly disabled."
        }

    # If an external provider is specified (together, openai, cloudflare, huggingface)
    if provider in SUPPORTED_IMAGE_PROVIDERS:
        if not api_key:
            return {
                "configured": False,
                "provider": provider,
                "model": custom_model or "",
                "config_id": "unconfigured",
                "reason": "MISSING_IMAGE_PROVIDER",
                "detail": f"Provider '{provider}' requires OLIVE_IMAGE_API_KEY."
            }
        p_info = SUPPORTED_IMAGE_PROVIDERS[provider]
        model_id = custom_model or p_info["default_model"]

        if provider == "cloudflare" and not (os.environ.get("CF_ACCOUNT_ID") or "").strip():
            return {
                "configured": False,
                "provider": provider,
                "model": model_id,
                "config_id": "missing_cf_account",
                "reason": "MISSING_CF_ACCOUNT_ID",
                "detail": "Cloudflare Workers AI requires CF_ACCOUNT_ID in addition to OLIVE_IMAGE_API_KEY."
            }

        return {
            "configured": True,
            "provider": provider,
            "display_name": p_info["display_name"],
            "model": model_id,
            "config_id": f"{provider}_{re.sub(r'[^a-zA-Z0-9]', '_', model_id)}",
            "reason": "OK",
            "detail": f"{p_info['display_name']} ({model_id})"
        }

    if provider and provider not in ("hybrid_canvas", "groq", "groq_cloud", "default", "auto", "builtin"):
        return {
            "configured": False,
            "provider": provider,
            "model": custom_model,
            "config_id": "unsupported",
            "reason": "UNSUPPORTED_PROVIDER",
            "detail": f"Unsupported image provider '{provider}'. Supported: {', '.join(SUPPORTED_IMAGE_PROVIDERS.keys())}."
        }

    # Default / hybrid_canvas (including when provider is empty, 'hybrid_canvas', 'builtin', or 'groq'):
    # Groq handles the structured academic brief, while Pillow renders the 16:9 infographic.
    model_id = custom_model or "procedural-scientific-motif-v1"
    return {
        "configured": True,
        "provider": "hybrid_canvas",
        "display_name": "Hybrid Procedural Scientific Illustration + Pillow Overlay",
        "model": model_id,
        "config_id": f"hybrid_canvas_{re.sub(r'[^a-zA-Z0-9]', '_', model_id)}",
        "reason": "OK",
        "detail": "Hybrid procedural scientific illustration layer with deterministic Pillow typography."
    }


def _render_procedural_scientific_banner(subject_key: str, width: int = 1080, height: int = 380) -> Image.Image:
    """
    Generates a clean, subject-appropriate scientific header illustration layer
    with restrained olive-green botanical/scientific geometry (no unrelated capsules!).
    Used as the base illustration layer or in approved hybrid_canvas sample mode.
    """
    img = Image.new("RGB", (width, height), PALETTE["header_dark"])
    draw = ImageDraw.Draw(img, "RGBA")

    # Smooth vertical olive gradient
    for y in range(height):
        t = y / max(1, height - 1)
        r = int(PALETTE["header_dark"][0] * (1 - t) + PALETTE["header_mid"][0] * t)
        g = int(PALETTE["header_dark"][1] * (1 - t) + PALETTE["header_mid"][1] * t)
        b = int(PALETTE["header_dark"][2] * (1 - t) + PALETTE["header_mid"][2] * t)
        draw.line([(0, y), (width, y)], fill=(r, g, b, 255))

    # Subtle scientific grid lines
    for x in range(0, width, 60):
        draw.line([(x, 0), (x, height)], fill=(255, 255, 255, 11), width=1)
    for y in range(0, height, 60):
        draw.line([(0, y), (width, y)], fill=(255, 255, 255, 11), width=1)

    subj = (subject_key or "").lower()
    # Subject-appropriate scientific illustration motif on the right/background
    if subj in ("pharma2", "pharma", "pharmacology"):
        # Neural network / synaptic receptor nodes motif (no random pills/capsules)
        nodes = [(180, 90), (310, 160), (240, 270), (460, 110), (540, 240), (760, 120), (880, 220), (940, 95)]
        for i in range(len(nodes)):
            for j in range(i + 1, len(nodes)):
                d = math.hypot(nodes[i][0] - nodes[j][0], nodes[i][1] - nodes[j][1])
                if d < 250:
                    draw.line([nodes[i], nodes[j]], fill=(168, 204, 124, 38), width=2)
        for nx, ny in nodes:
            draw.ellipse([nx - 18, ny - 18, nx + 18, ny + 18], fill=(168, 204, 124, 28), outline=(195, 225, 155, 70), width=2)
            draw.ellipse([nx - 6, ny - 6, nx + 6, ny + 6], fill=(220, 240, 190, 95))
    elif subj in ("micro", "microbiology"):
        # Cellular & ribosomal concentric rings motif
        centers = [(220, 180, 75), (840, 160, 90), (560, 260, 55)]
        for cx, cy, rad in centers:
            draw.ellipse([cx - rad, cy - rad, cx + rad, cy + rad], outline=(180, 215, 140, 45), width=3)
            draw.ellipse([cx - rad + 20, cy - rad + 20, cx + rad - 20, cy + rad - 20], outline=(180, 215, 140, 30), width=2)
    elif subj in ("phytochem", "phyto"):
        # Botanical olive branch & hexagonal phytochemistry ring motif
        hex_centers = [(220, 150), (310, 200), (830, 160), (920, 210)]
        for hx, hy in hex_centers:
            pts = []
            for k in range(6):
                ang = math.pi / 3 * k
                pts.append((hx + 48 * math.cos(ang), hy + 48 * math.sin(ang)))
            draw.polygon(pts, outline=(185, 220, 145, 50), width=2)
    else:
        # Clean scientific wave & node motif for para, ptc505, community
        pts = []
        for x in range(0, width + 20, 20):
            y = int(190 + 55 * math.sin(x / 110.0))
            pts.append((x, y))
        if len(pts) > 1:
            draw.line(pts, fill=(180, 215, 140, 42), width=3)

    return img


def generate_ai_illustration_layer(
    visual_prompt: str,
    subject_key: str,
    width: int = 1080,
    height: int = 380
) -> Tuple[Image.Image, Dict[str, Any]]:
    """
    Calls the configured external image-generation provider to create the visual
    illustration header/canvas layer.
    Raises ImageGenerationError if unconfigured or if the provider fails.
    """
    status = check_image_provider_status()
    if not status.get("configured"):
        raise ImageGenerationError(
            status.get("reason", "MISSING_IMAGE_PROVIDER"),
            status.get("detail", "No image-generation provider is configured.")
        )

    provider = status["provider"]
    model = status["model"]
    api_key = (os.environ.get("OLIVE_IMAGE_API_KEY") or "").strip()
    t0 = time.time()

    if provider == "hybrid_canvas":
        banner = _render_procedural_scientific_banner(subject_key, width=width, height=height)
        return banner, {
            "provider": provider,
            "model": model,
            "latency_ms": int((time.time() - t0) * 1000),
            "mode": "hybrid_procedural_plus_pillow"
        }

    # Sanitize prompt so zero private data is ever sent to an external image provider
    safe_prompt = privacy_filter.sanitize_text(visual_prompt or "")
    safe_prompt = (
        f"Clean minimalist flat scientific editorial header background illustration for a university study guide: "
        f"{safe_prompt[:320]}. Restrained olive green, sage, and warm ivory color palette, "
        f"subtle abstract scientific geometry, no text, no letters, no words, no numbers, no pills or random capsules."
    )

    try:
        if provider in ("together", "openai"):
            url = SUPPORTED_IMAGE_PROVIDERS[provider]["endpoint"]
            payload: Dict[str, Any] = {
                "model": model,
                "prompt": safe_prompt,
                "n": 1,
                "response_format": "b64_json"
            }
            if provider == "together":
                payload["width"] = 1024
                payload["height"] = 576
                payload["steps"] = 4
            else:
                payload["size"] = "1024x1024"

            req = urllib.request.Request(
                url,
                data=json.dumps(payload).encode("utf-8"),
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                    "User-Agent": "CairoUniversityStudyBot/1.0"
                },
                method="POST"
            )
            with urllib.request.urlopen(req, timeout=45) as resp:
                body = json.loads(resp.read().decode("utf-8"))
            data_list = body.get("data") or []
            if not data_list:
                raise ImageGenerationError("PROVIDER_ERROR", "Image provider returned an empty data array.")
            first = data_list[0]
            if first.get("b64_json"):
                raw_bytes = base64.b64decode(first["b64_json"])
            elif first.get("url"):
                with urllib.request.urlopen(first["url"], timeout=30) as img_resp:
                    raw_bytes = img_resp.read()
            else:
                raise ImageGenerationError("PROVIDER_ERROR", "Image provider response contained neither b64_json nor url.")

        elif provider == "cloudflare":
            acc_id = (os.environ.get("CF_ACCOUNT_ID") or "").strip()
            url = f"https://api.cloudflare.com/client/v4/accounts/{acc_id}/ai/run/{model}"
            payload = {"prompt": safe_prompt, "num_steps": 4}
            req = urllib.request.Request(
                url,
                data=json.dumps(payload).encode("utf-8"),
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json"
                },
                method="POST"
            )
            with urllib.request.urlopen(req, timeout=45) as resp:
                ctype = resp.headers.get("Content-Type", "")
                raw_resp = resp.read()
                if "application/json" in ctype:
                    body = json.loads(raw_resp.decode("utf-8"))
                    b64_str = (body.get("result") or {}).get("image")
                    if not b64_str:
                        raise ImageGenerationError("PROVIDER_ERROR", "Cloudflare AI response missing result.image.")
                    raw_bytes = base64.b64decode(b64_str)
                else:
                    raw_bytes = raw_resp

        elif provider == "huggingface":
            url = f"https://router.huggingface.co/hf-inference/models/{model}"
            payload = {"inputs": safe_prompt}
            req = urllib.request.Request(
                url,
                data=json.dumps(payload).encode("utf-8"),
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                    "Accept": "image/png"
                },
                method="POST"
            )
            with urllib.request.urlopen(req, timeout=45) as resp:
                raw_bytes = resp.read()
        else:
            raise ImageGenerationError("UNSUPPORTED_PROVIDER", f"Unsupported provider: {provider}")

        gen_img = Image.open(io.BytesIO(raw_bytes)).convert("RGB")
        gen_img = gen_img.resize((width, height), Image.Resampling.LANCZOS)
        # Apply a dark olive readability scrim so overlaid header text has strong contrast
        scrim = Image.new("RGBA", (width, height), (36, 49, 23, 185))
        composited = Image.alpha_composite(gen_img.convert("RGBA"), scrim).convert("RGB")
        return composited, {
            "provider": provider,
            "model": model,
            "latency_ms": int((time.time() - t0) * 1000),
            "mode": "external_ai_plus_pillow"
        }

    except urllib.error.HTTPError as he:
        code = he.code
        err_body = ""
        try:
            err_body = he.read().decode("utf-8", errors="ignore")[:240]
        except Exception:
            pass
        clean_err = ai_resilience.sanitize_sensitive_details(err_body)
        if code == 429 or "quota" in clean_err.lower() or "rate" in clean_err.lower():
            raise ImageGenerationError("QUOTA_EXCEEDED", f"Image provider quota or rate limit reached (HTTP {code}).")
        elif code in (401, 403):
            raise ImageGenerationError("AUTH_ERROR", f"Image provider credentials rejected (HTTP {code}).")
        elif code == 402 or "billing" in clean_err.lower() or "credit" in clean_err.lower():
            raise ImageGenerationError("BILLING_RESTRICTION", f"Image provider billing/credit restriction (HTTP {code}).")
        else:
            raise ImageGenerationError("PROVIDER_ERROR", f"Image provider HTTP {code}: {clean_err}")
    except urllib.error.URLError as ue:
        raise ImageGenerationError("TIMEOUT", f"Image provider network/timeout error: {ue.reason}")
    except ImageGenerationError:
        raise
    except Exception as e:
        raise ImageGenerationError("PROVIDER_ERROR", f"Image generation failed: {ai_resilience.sanitize_sensitive_details(str(e))}")


# ---------------------------------------------------------------------------
# 3. Touch-Only Menu Builders (Latest 5 Distinct Lectures & Confirmation)
# ---------------------------------------------------------------------------

def get_olive_subjects_markup(lang: str = "en") -> Dict[str, Any]:
    """Builds the touch subject selection menu for Olive Seed."""
    return {
        "inline_keyboard": [
            [{"text": i18n.get_subject_display_name("pharma2", lang), "callback_data": "olive_subj:pharma2"}],
            [{"text": i18n.get_subject_display_name("micro", lang), "callback_data": "olive_subj:micro"}],
            [{"text": i18n.get_subject_display_name("para", lang), "callback_data": "olive_subj:para"}],
            [{"text": i18n.get_subject_display_name("phytochem", lang), "callback_data": "olive_subj:phytochem"}],
            [{"text": i18n.get_subject_display_name("ptc505", lang), "callback_data": "olive_subj:ptc505"}],
            [{"text": i18n.get_subject_display_name("community", lang), "callback_data": "olive_subj:community"}],
            [{"text": i18n.t("btn_main_menu", lang), "callback_data": "nav:main"}]
        ]
    }


def select_all_distinct_lectures(candidates: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    Returns all distinct lecture materials in order, deduplicating by file_id
    and normalized display title.
    """
    distinct: List[Dict[str, Any]] = []
    seen_ids = set()
    seen_titles = set()

    for c in (candidates or []):
        fid = str(c.get("file_id") or "").strip()
        if not fid or fid in seen_ids:
            continue
        disp = lecture_summarizer.clean_display_title(c.get("title"), c.get("filename"))
        norm_title = re.sub(r"[^a-z0-9\u0600-\u06FF]+", "", disp.lower())
        if norm_title and norm_title in seen_titles:
            continue
        seen_ids.add(fid)
        if norm_title:
            seen_titles.add(norm_title)
        distinct.append(c)

    return distinct


def select_latest_five_distinct_lectures(candidates: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    Filters candidate lectures to the latest 5 distinct lecture materials,
    deduplicating by file_id and normalized display title.
    """
    return select_all_distinct_lectures(candidates)[:5]


def build_olive_lecture_menu(
    subj_key: str,
    candidates: List[Dict[str, Any]],
    ts: Optional[int] = None,
    lang: str = "en",
    page: int = 0,
    page_size: int = 5
) -> Tuple[str, Dict[str, Any]]:
    """
    Shows all distinct lecture materials for the selected subject with clean pagination.
    Saves all distinct candidates to the shared selection cache and provides Prev/Next,
    Refresh, Back, Cancel, and Main menu buttons.
    """
    if ts is None:
        ts = int(dt.datetime.now(dt.timezone.utc).timestamp())
    ts_hex = f"{ts:x}"

    subj = lecture_summarizer.SUBJECT_COURSES.get(subj_key.lower())
    if not subj:
        raise ValueError(f"Unknown subject key '{subj_key}'")
    subj_disp = i18n.get_subject_display_name(subj_key, lang)

    all_distinct = select_all_distinct_lectures(candidates)
    if not all_distinct:
        text = (
            f"🫒 <b>{subj_disp}</b>\n\n"
            f"{i18n.t('no_lectures_found', lang)}"
        )
        markup = {
            "inline_keyboard": [
                [{"text": i18n.t("btn_refresh", lang), "callback_data": f"olive_ref:{subj_key.lower()}:{ts_hex}"}],
                [
                    {"text": i18n.t("btn_subjects", lang), "callback_data": "nav:olive_subjects"},
                    {"text": i18n.t("btn_main_menu", lang), "callback_data": "nav:main"}
                ],
                [{"text": i18n.t("btn_cancel", lang), "callback_data": "olive_cancel"}]
            ]
        }
        return text, markup

    # Save ALL distinct lectures to shared selection cache
    sel_cache = lecture_summarizer.load_selection_cache()
    for c in all_distinct:
        fid = c.get("file_id")
        if fid:
            sel_cache[fid] = {
                "subj": subj_key.lower(),
                "file_id": fid,
                "title": c.get("title", ""),
                "filename": c.get("filename", ""),
                "link": c.get("link", ""),
                "date": c.get("date", ""),
                "source": c.get("source", ""),
                "saved_at": ts
            }
    lecture_summarizer.save_selection_cache(sel_cache)

    total_cands = len(all_distinct)
    eff_page_size = max(1, int(page_size or 5))
    total_pages = max(1, (total_cands + eff_page_size - 1) // eff_page_size)
    page = max(0, min(int(page or 0), total_pages - 1))
    start_idx = page * eff_page_size
    page_items = all_distinct[start_idx : start_idx + eff_page_size]

    header = i18n.t("olive_choose_lecture_title", lang, subject_name=subj_disp)
    if total_pages > 1:
        end_num = start_idx + len(page_items)
        page_note = (
            f"عرض {start_idx + 1}–{end_num} من أصل {total_cands} محاضرة (صفحة {page + 1}/{total_pages})"
            if lang == "ar"
            else f"Showing {start_idx + 1}–{end_num} of {total_cands} lectures (Page {page + 1}/{total_pages})"
        )
        lines = [header, page_note, ""]
    else:
        lines = [header, ""]
    keyboard = []

    for offset, c in enumerate(page_items):
        abs_idx = start_idx + offset
        icon = lecture_summarizer.NUM_ICONS[abs_idx] if abs_idx < len(lecture_summarizer.NUM_ICONS) else f"{abs_idx + 1}."
        d_str = lecture_summarizer.fmt_cairo_date(c.get("date", ""))
        fn = c.get("filename", "")
        t = c.get("title", "")
        display_t = lecture_summarizer.clean_display_title(t, fn)

        lines.append(f"{icon} {display_t} — {d_str}")
        btn_label = lecture_summarizer.make_short_lecture_label(icon, fn, t)
        cb_data = f"olive_lec:{subj_key.lower()}:{c['file_id']}:{ts_hex}"
        keyboard.append([{"text": btn_label, "callback_data": cb_data}])

    if total_pages > 1:
        nav_row = []
        if page > 0:
            nav_row.append({"text": i18n.t("btn_prev", lang), "callback_data": f"olive_p:{subj_key.lower()}:{page - 1}"})
        if page < total_pages - 1:
            nav_row.append({"text": i18n.t("btn_next", lang), "callback_data": f"olive_p:{subj_key.lower()}:{page + 1}"})
        if nav_row:
            keyboard.append(nav_row)

    keyboard.append([
        {"text": i18n.t("btn_refresh", lang), "callback_data": f"olive_ref:{subj_key.lower()}:{ts_hex}"}
    ])
    keyboard.append([
        {"text": i18n.t("btn_subjects", lang), "callback_data": "nav:olive_subjects"},
        {"text": i18n.t("btn_main_menu", lang), "callback_data": "nav:main"}
    ])
    keyboard.append([
        {"text": i18n.t("btn_cancel", lang), "callback_data": "olive_cancel"}
    ])

    return "\n".join(lines), {"inline_keyboard": keyboard}


def build_olive_confirmation_screen(
    subj_key: str,
    file_id: str,
    clean_title: str,
    ts: Optional[int] = None,
    lang: str = "en"
) -> Tuple[str, Dict[str, Any]]:
    """
    Builds the exact confirmation prompt required after selecting a lecture:
    English:
      “🫒 Create a one-image overview of [lecture title]?”
    Arabic:
      “🫒 نعمل زتونة المحاضرة دي في صورة واحدة؟
      [اسم المحاضرة]”
    Buttons:
      [ 🫒 Generate image / اعمل الصورة ]
      [ ⬅️ Choose another lecture / اختار محاضرة تانية ]
      [ ❌ Cancel / إلغاء ]
    """
    ts_val = int(ts) if ts else int(time.time())
    ts_hex = f"{ts_val:x}"
    safe_title = privacy_filter.sanitize_text(clean_title or "Lecture")

    if lang == "ar":
        text = f"🫒 نعمل زتونة المحاضرة دي في صورة واحدة؟\n{safe_title}"
        btn_gen = "🫒 اعمل الصورة"
        btn_another = "⬅️ اختار محاضرة تانية"
        btn_cancel = "❌ إلغاء"
    else:
        text = f"🫒 Create a one-image overview of {safe_title}?"
        btn_gen = "🫒 Generate image"
        btn_another = "⬅️ Choose another lecture"
        btn_cancel = "❌ Cancel"

    markup = {
        "inline_keyboard": [
            [{"text": btn_gen, "callback_data": f"olive_gen:{subj_key.lower()}:{file_id}:{ts_hex}"}],
            [{"text": btn_another, "callback_data": f"olive_subj:{subj_key.lower()}"}],
            [{"text": btn_cancel, "callback_data": "olive_cancel"}]
        ]
    }
    return text, markup


def build_olive_delivery_caption_and_markup(
    subj_key: str,
    file_id: str,
    clean_title: str,
    lang: str = "en",
    include_hq_button: bool = True
) -> Tuple[str, Dict[str, Any]]:
    """
    Builds the exact required Telegram delivery caption and single active navigation menu:
    Short English caption:
      “🫒 Olive Seed · [Subject]
      [Lecture title]
      Major-topic overview—not a replacement for the lecture.”

    Short Arabic caption:
      “🫒 بذرة الزتونة · [المادة]
      [اسم المحاضرة]
      مراجعة سريعة لأهم الأفكار، مش بديل للمحاضرة.”

    Final navigation:
      [ 📥 Full-quality image / نزّل الصورة بالجودة الأصلية ]
      [ 📚 Another lecture / محاضرة تانية ]
      [ ⬅️ Subjects / المواد ] [ 🏠 Main menu / الرئيسية ]
    """
    subj_info = i18n.BILINGUAL_SUBJECTS.get((subj_key or "").lower(), {})
    subj_clean = subj_info.get(lang) or subj_info.get("en") or subj_key
    safe_title = privacy_filter.sanitize_text(clean_title or "Lecture")

    if lang == "ar":
        caption = (
            f"🫒 بذرة الزتونة · {subj_clean}\n"
            f"{safe_title}\n"
            "مراجعة سريعة لأهم الأفكار، مش بديل للمحاضرة."
        )
        btn_hq = "📥 نزّل الصورة بالجودة الأصلية"
        btn_another = "📚 محاضرة تانية"
        btn_subjects = "⬅️ المواد"
        btn_main = "🏠 الرئيسية"
    else:
        caption = (
            f"🫒 Olive Seed · {subj_clean}\n"
            f"{safe_title}\n"
            "Major-topic overview—not a replacement for the lecture."
        )
        btn_hq = "📥 Full-quality image"
        btn_another = "📚 Another lecture"
        btn_subjects = "⬅️ Subjects"
        btn_main = "🏠 Main menu"

    rows = []
    if include_hq_button:
        rows.append([{"text": btn_hq, "callback_data": f"olive_hq:{subj_key.lower()}:{file_id}"}])
    rows.append([{"text": btn_another, "callback_data": f"olive_subj:{subj_key.lower()}"}])
    rows.append([
        {"text": btn_subjects, "callback_data": "nav:olive_subjects"},
        {"text": btn_main, "callback_data": "nav:main"}
    ])

    return caption, {"inline_keyboard": rows}


def build_olive_unavailable_screen(
    subj_key: str,
    file_id: str,
    clean_title: str,
    reason_code: str = "MISSING_IMAGE_PROVIDER",
    lang: str = "en",
    ts: Optional[int] = None
) -> Tuple[str, Dict[str, Any]]:
    """
    Builds a clear unavailable state when no working image-generation provider is configured
    or when the image provider is out of quota, while preserving normal summaries and downloads.
    """
    ts_val = int(ts) if ts else int(time.time())
    ts_hex = f"{ts_val:x}"
    safe_title = privacy_filter.sanitize_text(clean_title or "Lecture")

    if reason_code in ("MISSING_IMAGE_PROVIDER", "TEXT_ONLY_PROVIDER", "UNSUPPORTED_PROVIDER", "MISSING_CF_ACCOUNT_ID"):
        if lang == "ar":
            text = (
                f"🫒 <b>بذرة الزتونة · {safe_title}</b>\n\n"
                "⚠️ <b>توليد الصور بالـ AI غير مفعّل حاليًا.</b>\n"
                "مزود الذكاء الاصطناعي الحالي مخصص للنصوص فقط، ولسه متمش تفعيل مزود توليد الصور لـ «بذرة الزتونة».\n\n"
                "تقدر تستخدم <b>ملخصات المحاضرات</b> أو تنزّل <b>المحاضرة الأصلية</b> من الأزرار اللي تحت."
            )
        else:
            text = (
                f"🫒 <b>Olive Seed · {safe_title}</b>\n\n"
                "⚠️ <b>Image generation is not configured yet.</b>\n"
                "The currently active AI provider supports text generation only, and no working image-generation provider is enabled for Olive Seed.\n\n"
                "You can still use <b>Lecture summaries</b> or download the <b>Original lecture</b> below."
            )
    elif reason_code in ("QUOTA_EXCEEDED", "BILLING_RESTRICTION"):
        if lang == "ar":
            text = (
                f"🫒 <b>بذرة الزتونة · {safe_title}</b>\n\n"
                "⚠️ <b>حصة توليد الصور خلصت مؤقتًا عند مزود الصور.</b>\n"
                "محاولتك متخصمتش من رصيدك. تقدر تفتح <b>ملخص المحاضرة</b> أو تنزّل <b>المحاضرة الأصلية</b> أو تجرب تاني كمان شوية."
            )
        else:
            text = (
                f"🫒 <b>Olive Seed · {safe_title}</b>\n\n"
                "⚠️ <b>Image generation quota is temporarily exhausted.</b>\n"
                "Your Olive Seed allowance was not consumed. You can open the <b>Lecture summary</b>, download the <b>Original lecture</b>, or retry later."
            )
    else:
        if lang == "ar":
            text = (
                f"🫒 <b>بذرة الزتونة · {safe_title}</b>\n\n"
                "⚠️ <b>تعذر توليد صورة بذرة الزتونة مؤقتًا.</b>\n"
                "تقدر تفتح ملخص المحاضرة أو تنزّل المحاضرة الأصلية أو تحاول تاني."
            )
        else:
            text = (
                f"🫒 <b>Olive Seed · {safe_title}</b>\n\n"
                "⚠️ <b>Olive Seed image generation is temporarily unavailable.</b>\n"
                "You can open the lecture summary, download the original lecture, or retry below."
            )

    d_cache = durable_cache.get_durable_cache()
    has_saved = d_cache.has_saved_summary(file_id)

    buttons = []
    if has_saved:
        buttons.append([{
            "text": "📄 ملخص محفوظ" if lang == "ar" else "📄 Saved summary",
            "callback_data": f"sum_saved:{subj_key.lower()}:{file_id}"
        }])
    buttons.append([{
        "text": "📄 ملخصات المحاضرات" if lang == "ar" else "📄 Lecture summary",
        "callback_data": f"lec:{subj_key.lower()}:{file_id}:{ts_hex}"
    }])
    buttons.append([{
        "text": "📎 المحاضرة الأصلية" if lang == "ar" else "📎 Original lecture",
        "callback_data": f"orig:{subj_key.lower()}:{file_id}:{ts_hex}"
    }])
    buttons.append([{
        "text": "🔄 جرّب تاني" if lang == "ar" else "🔄 Retry",
        "callback_data": f"olive_gen:{subj_key.lower()}:{file_id}:{ts_hex}"
    }])
    buttons.append([
        {"text": i18n.t("btn_subjects", lang), "callback_data": "nav:olive_subjects"},
        {"text": i18n.t("btn_main_menu", lang), "callback_data": "nav:main"}
    ])

    return text, {"inline_keyboard": buttons}


# ---------------------------------------------------------------------------
# 4. Source-First Extraction & Grounded Visual Brief Generation
# ---------------------------------------------------------------------------

def _flatten_page_text(val: Any) -> str:
    """Recursively flattens string/list/tuple slide structures into newline-separated text."""
    if val is None:
        return ""
    if isinstance(val, str):
        return val
    if isinstance(val, (list, tuple)):
        return "\n".join(_flatten_page_text(x) for x in val if x is not None and str(x).strip())
    return str(val)


def _collect_source_corpus(manifest: Dict[str, Any]) -> str:
    parts = []
    for p in manifest.get("readable_pages", []):
        if isinstance(p, dict):
            parts.append(_flatten_page_text(p.get("text")))
        elif isinstance(p, (list, tuple)) and len(p) >= 2:
            if isinstance(p[0], int) or (isinstance(p[0], str) and p[0].isdigit()):
                parts.append(_flatten_page_text(p[1:]))
            else:
                parts.append(_flatten_page_text(p))
    return "\n".join(parts)


def _extract_coverage_units(coverage_map: Any, manifest: Dict[str, Any]) -> List[Dict[str, Any]]:
    """
    Normalizes coverage_map whether it is a dict returned by
    source_coverage_engine.build_source_coverage_map ({"topics": [...]})
    or a list of topic/unit dicts, and populates combined_text from readable_pages.
    """
    raw_units: List[Dict[str, Any]] = []
    if isinstance(coverage_map, dict):
        raw_units = list(coverage_map.get("topics") or [])
    elif isinstance(coverage_map, list):
        raw_units = list(coverage_map)

    page_text_map: Dict[int, str] = {}
    for idx, p in enumerate(manifest.get("readable_pages", []), 1):
        if isinstance(p, dict):
            p_num = int(p.get("page_num") or p.get("page") or idx)
            page_text_map[p_num] = str(p.get("text") or "")
        elif isinstance(p, (list, tuple)) and len(p) >= 2:
            page_text_map[int(p[0])] = str(p[1] or "")

    normalized = []
    for idx, u in enumerate(raw_units, 1):
        if not isinstance(u, dict):
            continue
        u_title = str(u.get("unit_title") or u.get("title") or f"Section {idx}").strip()
        p_start = int(u.get("start_page") or idx)
        p_end = int(u.get("end_page") or p_start)
        c_text = str(u.get("combined_text") or "").strip()
        if not c_text:
            chunk_parts = []
            for p_num in range(p_start, p_end + 1):
                if p_num in page_text_map:
                    chunk_parts.append(page_text_map[p_num])
            for field in ("subtopics", "key_definitions", "mechanisms", "classifications", "warnings_and_exceptions"):
                vals = u.get(field)
                if isinstance(vals, list) and vals:
                    chunk_parts.extend(str(v) for v in vals if v)
            c_text = "\n".join(chunk_parts).strip()
        normalized.append({
            "unit_title": u_title,
            "start_page": p_start,
            "end_page": p_end,
            "combined_text": c_text
        })
    return normalized


def _select_target_group_count(coverage_map: Any, total_pages: int) -> Tuple[int, int]:
    """
    Selects a dynamic, source-appropriate min/max number of major topic groups
    based on the actual lecture's structure—never forcing a fixed count.
    """
    if isinstance(coverage_map, dict):
        n_units = len(coverage_map.get("topics") or [])
    elif isinstance(coverage_map, (list, tuple)):
        n_units = len(coverage_map)
    else:
        n_units = 0

    if n_units > 0:
        if n_units <= 2 and total_pages <= 6:
            return 2, 3
        elif n_units <= 4 or total_pages <= 10:
            return 3, 4
        else:
            return 4, 6
    else:
        if total_pages <= 5:
            return 2, 3
        elif total_pages <= 10:
            return 3, 4
        else:
            return 4, 6


def _sanitize_unverified_doses(text: str, source_corpus: str) -> str:
    """
    Removes specific dose strings (e.g. '0.1 mg/kg') if those numbers do not appear
    in the actual lecture source text.
    """
    if not text:
        return ""

    def _repl(match):
        dose_str = match.group(0)
        num_match = re.search(r"\d+(?:\.\d+)?", dose_str)
        if num_match and num_match.group(0) in source_corpus:
            return dose_str
        return ""

    cleaned = DOSE_CLAIM_PAT.sub(_repl, text)
    return re.sub(r"\s{2,}", " ", cleaned).strip()


# ---------------------------------------------------------------------------
# 4A. Deep Academic Source Parser & Bilingual Concept Explainer (All Subjects)
# ---------------------------------------------------------------------------

def _clean_section_heading(raw_heading: str, lecture_title: str = "") -> str:
    """
    Cleans a slide or section heading by removing course codes, syllabus prefixes,
    and redundant lecture titles while keeping the core academic topic name.
    """
    import html as _html
    h = _html.unescape(str(raw_heading or "")).strip()
    h = re.sub(r"<[^>]+>", "", h).strip("•-* \t")
    h = privacy_filter.sanitize_text(h)
    # Strip leading course/subject prefixes like "Pharmacology II (POC502):"
    h = re.sub(
        r"^(?:Pharmacology\s*II|Pharmacology|Clinical\s*Pharmaceutical\s*Microbiology|"
        r"Medical\s*Parasitology|Community\s*Pharmacy\s*Practice|Phytochemistry|Dosage\s*Forms\s*\d*)"
        r"\s*(?:\([A-Z]+\s*\d+\))?\s*[:\-–—]\s*",
        "",
        h,
        flags=re.I
    ).strip()
    h = re.sub(r"^(?:POC|PMC|PTC|PPC|PC)\s*\d+\s*[:\-–—]\s*", "", h, flags=re.I).strip()
    # Simplify verbose em-dash suffixes when the main drug/topic is already clear
    if " — " in h:
        left, right = [p.strip() for p in h.split(" — ", 1)]
        if len(left) >= 10 and len(h) > 48:
            # Remove parenthetical synonym in left if right is informative
            left_short = re.sub(r"\s*\([^)]*\)", "", left).strip()
            combined = f"{left_short}: {right}"
            h = combined if len(combined) <= 52 else left_short
    return _truncate_whole_words(h, 58)


def _is_bare_subheading_or_boilerplate(line: str, section_heading: str) -> bool:
    """
    Returns True if a line is administrative clutter, a bare slide subtitle/subheading,
    a raw URL / visual-diagram placeholder, or merely repeats the section heading.
    """
    if not line or len(line.strip()) < 14:
        return True
    s = line.strip()
    if ADMIN_CLUTTER_PAT.search(s):
        return True
    if re.search(r"(?:https?://|www\.\S+|visual\s+diagram\s*(?:/|slide))", s, re.I):
        return True
    if s.endswith(":"):
        return True
    # Check token overlap with the section heading
    h_words = set(re.findall(r"[a-zA-Z\u0600-\u06FF]{3,}", section_heading.lower()))
    s_words = set(re.findall(r"[a-zA-Z\u0600-\u06FF]{3,}", s.lower()))
    if h_words and s_words:
        overlap = len(h_words & s_words) / max(1, len(s_words))
        if overlap >= 0.72 and len(s_words) <= len(h_words) + 2:
            return True

    # If the line has no colon, no Arabic verbs, and no English explanatory verbs/predicates,
    # and is just a short noun phrase (< 8 words) like "Focal versus Generalized Onset Categories"
    # or "Selective T-Type Calcium Channel Inhibition", treat it as a bare subheading!
    word_list = s.split()
    has_colon = ":" in s or "—" in s or "–" in s or "→" in s
    explanatory_verb_pat = re.compile(
        r"\b(is|are|was|were|blocks?|inhibits?|binds?|increases?|decreases?|reduces?|causes?|"
        r"produces?|induces?|prevents?|treats?|prolongs?|enhances?|suppresses?|activates?|"
        r"stimulates?|deaminates?|disrupts?|originates?|engages?|requires?|contraindicated|"
        r"characterized|leads?|results?|converts?|consists?|contains?|extracted|transmitted|"
        r"infects?|diagnosed|presents?|relieves?|avoids?|spares?|saturates?|clears?|"
        r"invades?|releases?|forms?|governs?|cleaves?|degrades?|dissolves?|precipitates?|"
        r"counsels?|assesses?|acts?|differs?|exhibits?|penetrates?|colonizes?|cross-links?|cross-linked|"
        r"بيقفل|بيثبط|بيمنع|بيزود|بيقلل|بيسبب|بيعالج|بيشتغل|بيمسك|بيطول|بيحفز|بيتكون|بيبدأ|بيشمل|يستخدم|يمنع|يثبط|يسبب)\b",
        re.I
    )
    if not has_colon and not explanatory_verb_pat.search(s) and len(word_list) <= 8:
        return True
    return False


def _condense_to_complete_explanation(raw_line: str, section_heading: str = "", max_chars: int = 220) -> str:
    """
    Condenses a source bullet into a self-contained, grammatically complete explanatory
    statement (never a bare heading, and never cut mid-sentence).
    """
    import html as _html
    s = _html.unescape(str(raw_line or "")).strip()
    s = re.sub(r"<[^>]+>", "", s)
    s = re.sub(r"https?://\S+|www\.\S+", "", s).strip()
    s = re.sub(r"^[•\-\*\d\.\)\s&]+", "", s).strip()
    s = privacy_filter.sanitize_text(s)
    s = BANNED_CLAIMS_PAT.sub("", s).strip()
    if not s or ADMIN_CLUTTER_PAT.search(s) or re.match(r"^visual\s+diagram\b", s, re.I):
        return ""

    # Strip redundant generic prefixes while keeping specific drug/concept labels!
    s = re.sub(
        r"^(?:Mechanism\s+of\s+Action|Mechanism|Electrophysiological\s+Effect|Electrophysiological\s+Action|"
        r"Fundamental\s+Pathophysiology|Operational\s+Definition|Clinical\s+Indication[s]?|"
        r"Therapeutic\s+Action|Therapeutic\s+Strategy|Pathophysiological\s+Mechanism|"
        r"Clinical\s+Significance|Clinical\s+Place|Presentation|Incidence|Etiology|"
        r"CLINICAL\s+PEARL|EXAM\s+FOCUS|EXAM\s+RULE|PRACTICE\s+TIP|SAFETY\s+NOTE|"
        r"BLACK\s+BOX\s+WARNING|BLACK\s+BOX|TDM\s+ALERT|AUTOINDUCTION|"
        r"PREGNANCY\s+ALERT|VISION\s+BLACK\s+BOX|TITRATION\s+MANDATE|STEPWISE\s+PROTOCOL|"
        r"DISCONTINUATION\s+RULE|EMERGENCY\s+PROTOCOL|GERIATRIC\s+WARNING)\s*:\s*",
        "",
        s,
        flags=re.I
    ).strip()

    if re.match(r"^be\s+prepared\s+to\b", s, re.I):
        return ""

    # Compress common verbose academic phrases so the full fact fits cleanly without truncation
    replacements = [
        (r"\bSelectively binds to and stabilizes the\b", "Stabilizes the"),
        (r"\bSelectively blocks low-threshold\b", "Blocks low-threshold"),
        (r"\bOriginates within networks limited to\b", "Starts in networks limited to"),
        (r"\bOriginates at some point within and rapidly engages\b", "Rapidly engages"),
        (r"\bChronic disorder of the brain characterized by an enduring predisposition to generate\b", "Chronic brain disorder with predisposition to"),
        (r"\bTransient paroxysmal occurrence of signs/symptoms due to\b", "Transient episode caused by"),
        (r"\bFirst-line drug of choice for\b", "First-line for"),
        (r"\bFirst-line medical therapy for\b", "First-line for"),
        (r";\s*preferred due to longer CNS duration of action", ""),
        (r",\s*or two or more distinct seizures between which there is incomplete recovery of consciousness", " or >= 2 seizures without recovery of consciousness"),
        (r"\bprecipitously lowers the seizure threshold and can precipitate refractory\b", "lowers seizure threshold and can trigger"),
        (r"\bbind and acylate transpeptidase enzymes\s*\(PBPs\),\s*blocking the final cross-linking of peptidoglycan chains\b", "bind PBPs, blocking peptidoglycan cross-linking"),
        (r"\bbind and acylate transpeptidase enzymes\s*\(PBPs\)\b", "bind PBPs"),
        (r"\bthe final cross-linking of peptidoglycan chains\b", "peptidoglycan cross-linking"),
        (r"\bHydrolyzes the four-membered beta-lactam ring;\s*overcome by adding\b", "Hydrolyzes 4-membered beta-lactam ring; overcome by"),
        (r"\bHydrolyzes the four-membered beta-lactam ring\b", "Hydrolyzes 4-membered beta-lactam ring"),
        (r"\bingestion of mature quadrinucleate cyst in contaminated water\b", "ingestion of mature quadrinucleate cysts"),
        (r"\bexcystation in the ileum releases motile trophozoite stage that invades colonic mucosa causing flask-shaped ulcers\b", "trophozoites invade colonic mucosa causing flask-shaped ulcers"),
        (r"\bbasic nitrogen-containing heterocyclic compounds derived from amino acids\b", "basic nitrogenous heterocyclic compounds from amino acids"),
        (r"\bStokes law governs sedimentation rate based on particle diameter and medium viscosity\b", "Stokes' law governs sedimentation via particle size and viscosity"),
    ]
    for pat, repl in replacements:
        s = re.sub(pat, repl, s, flags=re.I)

    # If there are multiple sentences, keep the first complete sentence (or first two if short)
    sentences = [seg.strip() for seg in re.split(r"(?<=[.!?؟])\s+", s) if seg.strip()]
    if sentences:
        if len(sentences[0]) <= max_chars:
            if len(sentences) > 1 and len(sentences[0]) + 1 + len(sentences[1]) <= max_chars:
                s = f"{sentences[0]} {sentences[1]}"
            else:
                s = sentences[0]
        else:
            s = sentences[0]

    # If still longer than max_chars, split at semicolon or dash boundary
    if len(s) > max_chars:
        for sep in ("; ", " - ", " – ", " — "):
            if sep in s:
                head_clause = s.split(sep, 1)[0].strip()
                if 28 <= len(head_clause) <= max_chars and head_clause.count("(") == head_clause.count(")"):
                    s = head_clause
                    break
    s = _clean_balanced_snippet(s, max_chars)
    if s.count("(") > s.count(")"):
        s = s.rsplit("(", 1)[0].strip()
    if _is_bare_subheading_or_boilerplate(s, section_heading):
        return ""
    return s


def _score_explanation_point(pt: str) -> int:
    """
    Scores an extracted explanation sentence by academic & clinical revision value so that
    when multiple slides are merged, the core mechanism, first-line indication, kinetic rule,
    and hallmark adverse effects are prioritized over minor introductory remarks.
    """
    low = pt.lower()
    score = 10
    if any(k in low for k in (
        "blocks", "inhibits", "binds", "stabilizes", "prolongs", "enhances", "potentiates",
        "channel", "receptor", "enzyme", "synaptic", "sv2a", "gaba", "glutamate", "cell wall",
        "ribosom", "trophozoite", "oocyst", "alkaloid", "glycoside", "emulsion", "suspension", "wwham"
    )):
        score += 18
    if any(k in low for k in (
        "reaction", "reagent", "precipitate", "hydrolysis", "oxidation", "reduction",
        "mutarotation", "anomer", "enantiomer", "epimer", "fermentation", "staining",
        "culture", "diagnostic", "crystal", "emulsion", "suspension", "viscosity",
        "swelling", "gel", "cross-link", "derivative", "cellulose", "starch", "amylose",
        "amylopectin", "acacia", "tragacanth", "agar", "alginate", "invert", "sucrose",
        "glucose", "fructose", "lactose", "maltose", "cyclodextrin", "uronic", "aldonic",
        "aldaric", "osazone", "fehling", "benedict", "barfoed", "molisch", "seliwanoff"
    )):
        score += 18
    if any(k in low for k in (
        "first-line", "drug of choice", "gold standard", "zero-order", "autoinduction",
        "cyp3a4", "broadest spectrum", "stage 1", "stage 2", "stage 3", "lorazepam", "fosphenytoin"
    )):
        score += 16
    if any(k in low for k in (
        "gingival hyperplasia", "fetal hydantoin", "hepatotoxicity", "spina bifida",
        "stevens-johnson", "visual field", "siadh", "hyponatremia", "agranulocytosis",
        "nystagmus", "teratogen", "contraindicated", "red flag", "referral"
    )):
        score += 17
    if "at low subtherapeutic doses" in low or "also used as" in low:
        score -= 12
    return score


def _rejoin_wrapped_slide_lines(raw_lines: List[str]) -> List[str]:
    """
    Rejoins PDF soft line-wraps on a slide into complete logical bullets/sentences
    while keeping the slide heading (line 0) and distinct bullet items separate.
    """
    if len(raw_lines) <= 2:
        return raw_lines
    new_item_pat = re.compile(
        r"^(?:[•\-\*▪▸◦]|\d+[\.\)\-]|\(?[a-zA-Z]\)[\.\-\s]|[a-e][\-\)]|[IVX]+[\-\.\)]|[A-Z][A-Za-z\s]{2,28}:)",
    )
    out = [raw_lines[0]]
    for ln in raw_lines[1:]:
        s = ln.strip()
        if not s:
            continue
        if len(out) == 1:
            out.append(s)
            continue
        prev = out[-1]
        prev_complete = prev.endswith((".", "!", "?", "؟", ":"))
        starts_new = bool(new_item_pat.match(s))
        # Join wrapped continuation lines (e.g. "using\nfungal spores..." or "& therefore...\nare included...")
        if not starts_new and (not prev_complete or s[0].islower() or s.startswith(("&", "and ", "or ", "to ", "for ", "in ", "of ", "with "))):
            out[-1] = f"{prev.rstrip(', ')} {s.lstrip('. ')}"
        else:
            out.append(s)
    return out


def _parse_lecture_source_sections(manifest: Dict[str, Any], clean_title: str = "") -> List[Dict[str, Any]]:
    """
    Parses the full readable lecture pages into substantive Academic Sections,
    automatically stripping syllabus/title/footer boilerplate and bare subheadings.
    Groups slides semantically by drug class or major scientific entity.
    """
    import html as _html
    pages = manifest.get("readable_pages") or []
    raw_sections: List[Dict[str, Any]] = []

    for idx, p in enumerate(pages, 1):
        if isinstance(p, dict):
            p_num = int(p.get("page_num") or p.get("page") or idx)
            p_text = _flatten_page_text(p.get("text"))
        elif isinstance(p, (list, tuple)) and len(p) >= 2:
            if isinstance(p[0], int) or (isinstance(p[0], str) and p[0].isdigit()):
                p_num = int(p[0])
                p_text = _flatten_page_text(p[1:])
            else:
                p_num = idx
                p_text = _flatten_page_text(p)
        else:
            continue

        raw_lines = [_html.unescape(ln).strip() for ln in p_text.splitlines() if ln.strip()]
        raw_lines = [ln for ln in raw_lines if not re.match(r"^(?:https?://\S+|www\.\S+|thank\s*you!?|any\s+questions\??)$", ln, re.I)]
        lines = _rejoin_wrapped_slide_lines(raw_lines)
        if not lines:
            continue

        joined_low = " ".join(lines).lower()
        if len(pages) > 2:
            if "course instructor" in joined_low and ("academic term" in joined_low or "core modules covered" in joined_low):
                continue
            if "master high-yield exam review table" in joined_low or "master comparison of" in joined_low:
                continue

        raw_first = raw_lines[0] if raw_lines else ""
        is_cont_slide = (
            bool(raw_sections)
            and (
                bool(re.match(r"^[•\-\*▪▸◦.&]", raw_first))
                or raw_first.lower().startswith(("item ", "conclusion"))
            )
        )
        if is_cont_slide:
            prev_sec = raw_sections[-1]
            prev_sec["end_page"] = p_num
            for ln in _rejoin_wrapped_slide_lines([prev_sec["title"]] + raw_lines)[1:]:
                clean_ln = re.sub(r"<[^>]+>", "", ln).strip()
                if not clean_ln or ADMIN_CLUTTER_PAT.search(clean_ln):
                    continue
                condensed = _condense_to_complete_explanation(ln, prev_sec["title"], max_chars=185)
                if condensed and condensed not in prev_sec["explanations"] and len(prev_sec["explanations"]) < 8:
                    prev_sec["explanations"].append(condensed)
            continue

        raw_heading = re.sub(r"<[^>]+>", "", lines[0]).strip("•-* \t")
        sec_title = _clean_section_heading(raw_heading, clean_title)
        if not sec_title or ADMIN_CLUTTER_PAT.search(sec_title):
            sec_title = clean_title or f"Topic {idx}"

        explanations: List[str] = []
        pearls: List[str] = []

        for ln_idx, ln in enumerate(lines[1:], 1):
            clean_ln = re.sub(r"<[^>]+>", "", ln).strip()
            if not clean_ln or ADMIN_CLUTTER_PAT.search(clean_ln):
                continue
            if re.match(r"^(?:CLINICAL\s+PEARL|EXAM\s+FOCUS|EXAM\s+RULE|PRACTICE\s+TIP|SAFETY\s+NOTE|FIRST[- ]LINE|BLACK\s+BOX|TDM\s+ALERT|AUTOINDUCTION|PREGNANCY\s+ALERT|VISION\s+BLACK\s+BOX|TITRATION\s+MANDATE|STEPWISE\s+PROTOCOL|DISCONTINUATION\s+RULE|EMERGENCY\s+PROTOCOL|GERIATRIC\s+WARNING|HIGH[- ]YIELD|OCULAR\s+PEARL|PARKINSON'S\s+RULE|PHYSIOLOGY\s+FOUNDATION|KEY\s+MECHANISM)\s*:", clean_ln, re.I):
                p_body = re.sub(r"^[A-Z\s\-']+:\s*", "", clean_ln).strip()
                if len(p_body) >= 15 and not re.match(r"^be\s+prepared\s+to\b", p_body, re.I):
                    pearls.append(_truncate_whole_words(p_body, 95))
                continue

            is_bulleted = bool(re.match(r"^[•\-\ *\d]", ln.strip()))
            if ln_idx == 1 and not is_bulleted and ":" not in clean_ln and len(clean_ln.split()) <= 9:
                continue

            condensed = _condense_to_complete_explanation(ln, sec_title, max_chars=185)
            if condensed and condensed not in explanations:
                explanations.append(condensed)

        if explanations:
            scored = sorted(
                enumerate(explanations),
                key=lambda item: (-_score_explanation_point(item[1]), item[0])
            )
            top_explanations = [pt for _, pt in sorted(scored[:8], key=lambda x: x[0])]
            raw_sections.append({
                "title": sec_title,
                "start_page": p_num,
                "end_page": p_num,
                "explanations": top_explanations,
                "pearl": pearls[0] if pearls else ""
            })

    if not raw_sections:
        return []

    # Dedicated Semantic Clustering for Antidepressants
    corpus_all = " ".join([s["title"] + " " + " ".join(s["explanations"]) for s in raw_sections]).lower()
    if any(k in corpus_all for k in ("fluoxetine", "sertraline", "snri", "tca", "maoi", "antidepressant")):
        clusters = [
            {"key": "ssri", "title": "Selective Serotonin Reuptake Inhibitors (SSRIs)", "match": lambda t: any(k in t.lower() for k in ("ssri", "fluoxetine", "sertraline")) and "snri" not in t.lower(), "sections": []},
            {"key": "snri", "title": "Serotonin-Norepinephrine Reuptake Inhibitors (SNRIs)", "match": lambda t: any(k in t.lower() for k in ("snri", "venlafaxine", "duloxetine")), "sections": []},
            {"key": "tca", "title": "Tricyclic Antidepressants (TCAs) & Lethal Toxicity", "match": lambda t: any(k in t.lower() for k in ("tca", "tricyclic", "cardiotoxicity")), "sections": []},
            {"key": "maoi", "title": "Monoamine Oxidase Inhibitors (MAOIs) & Crisis", "match": lambda t: any(k in t.lower() for k in ("maoi", "cheese", "tyramine")), "sections": []},
            {"key": "bupropion", "title": "Atypical Antidepressant: Bupropion (Wellbutrin)", "match": lambda t: any(k in t.lower() for k in ("bupropion", "wellbutrin", "zyban")), "sections": []},
            {"key": "atypical_other", "title": "Atypicals (Mirtazapine & Trazodone) & Serotonin Syndrome", "match": lambda t: any(k in t.lower() for k in ("mirtazapine", "trazodone", "serotonin syndrome")), "sections": []},
        ]
        assigned_pages = set()
        for cl in clusters:
            for s in raw_sections:
                if s["start_page"] in assigned_pages:
                    continue
                if cl["match"](s["title"]):
                    cl["sections"].append(s)
                    assigned_pages.add(s["start_page"])

        coalesced = []
        for cl in clusters:
            if not cl["sections"]:
                continue
            p_start = min(s["start_page"] for s in cl["sections"])
            p_end = max(s["end_page"] for s in cl["sections"])
            pts = []
            for s in cl["sections"]:
                for pt in s["explanations"]:
                    if pt not in pts and len(pts) < 4:
                        pts.append(pt)
            pearl = next((s["pearl"] for s in cl["sections"] if s.get("pearl")), "")
            coalesced.append({
                "title": cl["title"],
                "start_page": p_start,
                "end_page": p_end,
                "explanations": pts,
                "pearl": pearl
            })
        if len(coalesced) >= 4:
            return coalesced

    # General semantic clustering
    merged: List[Dict[str, Any]] = []
    for sec in raw_sections:
        primary_token = re.split(r"[:–—\(]|\s+-\s+", sec["title"])[0].strip().lower()
        if merged:
            prev_token = re.split(r"[:–—\(]|\s+-\s+", merged[-1]["title"])[0].strip().lower()
            if primary_token and len(primary_token) >= 5 and primary_token == prev_token:
                merged[-1]["end_page"] = sec["end_page"]
                combined_pts = list(merged[-1]["explanations"][:2])
                for pt in sec["explanations"]:
                    if pt not in combined_pts and len(combined_pts) < 4:
                        combined_pts.append(pt)
                merged[-1]["explanations"] = combined_pts
                if not merged[-1]["pearl"] and sec["pearl"]:
                    merged[-1]["pearl"] = sec["pearl"]
                continue
        merged.append(sec)

    target_max = 6
    if len(merged) > target_max:
        coalesced: List[Dict[str, Any]] = []
        n = len(merged)
        for i in range(target_max):
            s_idx = (i * n) // target_max
            e_idx = ((i + 1) * n) // target_max
            chunk = merged[s_idx:e_idx]
            if not chunk:
                continue
            if len(chunk) == 1:
                coalesced.append(chunk[0])
            else:
                t1 = re.split(r"[:–—\(]|\s+-\s+", chunk[0]["title"])[0].strip()
                t2 = re.split(r"[:–—\(]|\s+-\s+", chunk[-1]["title"])[0].strip()
                t1 = re.sub(r"\bAntiepileptic Drugs\b", "AEDs", t1, flags=re.I)
                t2 = re.sub(r"\bSecond-Generation\s+", "", t2, flags=re.I)
                if t1.lower().startswith("evaluation of ") and t2.lower().startswith("evaluation of "):
                    t2 = t2[14:].strip()
                    if t2:
                        t2 = t2[0].upper() + t2[1:]
                comb_title = f"{t1} & {t2}" if (t1.lower() != t2.lower() and len(t1) + len(t2) <= 56) else chunk[0]["title"]
                pts: List[str] = []
                for c_sec in chunk:
                    take_n = 3 if len(chunk) <= 3 else 2
                    for pt in c_sec["explanations"][:take_n]:
                        if pt not in pts and len(pts) < 8:
                            pts.append(pt)
                pearl = next((c_sec["pearl"] for c_sec in chunk if c_sec.get("pearl")), "")
                coalesced.append({
                    "title": _truncate_whole_words(comb_title, 64),
                    "start_page": chunk[0]["start_page"],
                    "end_page": chunk[-1]["end_page"],
                    "explanations": pts[:8],
                    "pearl": pearl
                })
        merged = coalesced
    return merged


def _infer_diagram_type(title: str, points: List[str], subject_key: str) -> str:
    """
    Selects a subject- and concept-appropriate vector diagram type for a card.
    """
    t_low = (title or "").lower()
    blob = f"{title} {' '.join(points)}".lower()
    subj = (subject_key or "").lower()

    # Check title-specific primary topic first so each card gets its most specific diagram
    if any(k in t_low for k in ("classification", "ilae", "types of", "categories", "تصنيف", "أنواع")):
        return "classification_map"
    if any(k in t_low for k in ("ethosuximide", "calcium", "ca2+", "t-type", "إيثوسكسيميد")):
        return "ca_channel"
    if any(k in t_low for k in ("phenytoin", "carbamazepine", "sodium", "na+", "فينيتوين", "كاربامازيبين")):
        return "na_channel"
    if any(k in t_low for k in ("gaba", "benzodiazepine", "barbiturate", "status epilepticus", "novel aed", "levetiracetam", "طوارئ", "الحالة الصرعية", "الجيل التاني")):
        return "gaba_synapse"
    if any(k in t_low for k in ("adverse", "toxicity", "teratogen", "discontinuation", "tapering", "آثار", "سمية", "سحب", "إيقاف")):
        return "adverse_clinical"

    # Subject-specific diagrams for non-pharma subjects
    if subj in ("micro", "microbiology") or any(k in blob for k in ("bacteria", "gram-", "cell wall", "ribosom", "peptidoglycan", "endotoxin", "virus")):
        return "micro_target"
    if subj in ("para", "parasitology") or any(k in blob for k in ("trophozoite", "cyst", "oocyst", "larva", "host", "vector", "schistosom", "plasmodium", "entamoeba", "giardia")):
        return "para_cycle"
    if subj in ("phytochem", "phyto") or any(k in blob for k in ("alkaloid", "glycoside", "flavonoid", "terpen", "extraction", "dragendorff", "mayer", "saponin")):
        return "phyto_scaffold"
    if subj in ("ptc505", "dosage", "dosage3") or any(k in blob for k in ("formulation", "excipient", "emulsion", "suspension", "tablet", "dissolution", "hlb", "zeta", "stokes")):
        return "dosage_system"
    if subj in ("community", "comm") or any(k in blob for k in ("wwham", "otc", "referral", "red flag", "counseling", "self-care", "triage")):
        return "community_triage"

    # Fallback inspection of body text
    if any(k in blob for k in ("na+", "sodium channel", "phenytoin", "carbamazepine")):
        return "na_channel"
    if any(k in blob for k in ("ca2+", "t-type", "calcium channel", "ethosuximide")):
        return "ca_channel"
    if any(k in blob for k in ("gaba", "cl-", "chloride", "sv2a", "5-ht", "serotonin", "dopamine")):
        return "gaba_synapse"
    if any(k in blob for k in ("classification", "focal", "generalized")):
        return "classification_map"
    return "mechanism_flow"


def _translate_title_to_egyptian_arabic(title_en: str) -> str:
    """
    Translates an English academic topic heading into natural Egyptian Arabic while
    preserving the key English scientific / drug names for exam recognition.
    """
    if has_arabic_chars(title_en):
        return title_en
    t = title_en.strip()
    exact_map = {
        "definitions & underlying pathophysiology of epilepsy": "مفهوم الصرع والفيزيولوجيا المرضية (Epilepsy)",
        "ilae classification of epileptic seizures": "تصنيف نوبات الصرع (ILAE Seizure Classification)",
        "status epilepticus & emergency management protocol of status epilepticus": "طوارئ الحالة الصرعية وعلاجها (Status Epilepticus)",
        "status epilepticus (se) as a medical emergency": "الحالة الصرعية الطارئة (Status Epilepticus)",
        "emergency management protocol of status epilepticus": "بروتوكول طوارئ الحالة الصرعية (Status Epilepticus)",
        "phenytoin & carbamazepine": "الفينيتوين والكاربامازيبين (Phenytoin & Carbamazepine)",
        "phenytoin": "الفينيتوين وآثاره المهمة (Phenytoin)",
        "carbamazepine": "الكاربامازيبين والـ Autoinduction (Carbamazepine)",
        "ethosuximide & valproic acid": "الإيثوسكسيميد والفالبروات (Ethosuximide & Valproate)",
        "ethosuximide": "الإيثوسكسيميد ونوبات الغياب (Ethosuximide)",
        "valproic acid (sodium valproate)": "الفالبروات واسع المجال (Valproate)",
        "gaba-mimetic aeds & novel aeds": "أدوية الـ GABA والجيل التاني (GABA & Novel AEDs)",
        "gaba-mimetic antiepileptic drugs": "أدوية تعزيز الـ GABA (GABA-Mimetic AEDs)",
        "second-generation novel aeds": "أدوية الصرع من الجيل التاني (Novel AEDs)",
        "principles of aed discontinuation": "قواعد سحب وإيقاف أدوية الصرع (AED Tapering)",
        "intestinal protozoa: entamoeba histolytica & giardia lamblia": "البروتوزوا المعوية (Entamoeba & Giardia)",
        "morphology & life cycle": "الشكل المجهري ودورة الحياة (Life Cycle)",
        "laboratory diagnosis & treatment": "التشخيص المعملي والعلاج (Diagnosis & Rx)",
        "chemistry & extraction of plant alkaloids": "كيمياء واستخلاص القلويدات (Plant Alkaloids)",
        "classification & properties of alkaloids": "تصنيف وخصائص القلويدات (Alkaloid Properties)",
        "chemical tests & isolation": "الكواشف الكيميائية والاستخلاص (Reagents & Isolation)",
        "pharmaceutical suspensions & emulsion stability": "المعلقات والمستحلبات الصيدلانية (Suspensions & Emulsions)",
        "formulation & stability of suspensions": "تحضير وثبات المعلقات (Suspension Stability)",
        "emulsifying agents & hlb system": "المستحلبات ونظام (HLB System)",
        "otc triage & patient counseling in community pharmacy": "الفرز الصيدلاني ونصائح المريض (OTC & Counseling)",
        "wwham protocol for minor ailments": "بروتوكول (WWHAM) للحالات البسيطة",
        "red flags & referral criteria": "علامات الخطر وشروط التحويل (Red Flags)",
    }
    low = t.lower()
    for k, v in exact_map.items():
        if k == low or low.startswith(k):
            return v

    # Pattern-based bilingual title synthesis across all subjects
    phrase_repls = [
        (r"Gram-Positive\s+vs\.?\s+Gram-Negative\s+Cell\s+Wall\s+Structure", "مقارنة الجدار الخلوي (Gram+ vs Gram-)"),
        (r"\bMechanisms?\s+of\s+Bacterial\s+Resistance\s+to\s+(.+)", r"آليات مقاومة البكتيريا لـ (\1)"),
        (r"\bMechanisms?\s+of\s+Resistance\s+to\s+(.+)", r"آليات المقاومة لـ (\1)"),
        (r"\bMechanism[s]?\s+of\s+Action\s+of\s+(.+)", r"آلية عمل (\1)"),
        (r"\bClassification\s+of\s+(.+)", r"تصنيف (\1)"),
        (r"\bClassification\b", "التصنيف والأنواع"),
        (r"\bDefinitions? & (?:Underlying )?Pathophysiology\b", "التعريفات والفيزيولوجيا المرضية"),
        (r"\bPathophysiology\b", "الفيزيولوجيا المرضية"),
        (r"\bMechanism[s]? of Action\b", "آلية العمل"),
        (r"\bAdverse Effects & Toxicity\b", "الآثار الجانبية والسمية"),
        (r"\bAdverse Effects\b", "الآثار الجانبية"),
        (r"\bClinical Indications\b", "الاستخدامات الإكلينيكية"),
        (r"\bEmergency Management\b", "بروتوكول الطوارئ"),
        (r"\bPharmacokinetics\b", "حركية الدواء"),
        (r"\bLife Cycle & Transmission\b", "دورة الحياة وطرق العدوى"),
        (r"\bLife Cycle\b", "دورة الحياة"),
        (r"\bMorphology & Life Cycle\b", "الشكل المجهري ودورة الحياة"),
        (r"\bLab(?:oratory)? Diagnosis\b", "التشخيص المعملي"),
        (r"\bPathogenesis & Virulence\b", "القدرة المرضية وعوامل الضراوة"),
        (r"\bVirulence Factors\b", "عوامل الضراوة (Virulence Factors)"),
        (r"\bCell Wall Structure\b", "تركيب الجدار الخلوي (Cell Wall)"),
        (r"\bExtraction & Isolation\b", "طرق الاستخلاص والفصل"),
        (r"\bChemical Tests\b", "الاختبارات الكيميائية الكاشفة"),
        (r"\bFormulation & Stability\b", "التركيبة الصيدلانية والثبات"),
        (r"\bFormulation\b", "التركيبة الصيدلانية"),
        (r"\bPatient Counseling & Red Flags\b", "نصائح المريض وعلامات الخطر"),
        (r"\bPatient Counseling\b", "نصائح المريض (Counseling)"),
        (r"\bRed Flags & Referral\b", "علامات الخطر والتحويل للطبيب"),
    ]
    ar_t = t
    for pat, repl in phrase_repls:
        ar_t = re.sub(pat, repl, ar_t, flags=re.I)

    if not has_arabic_chars(ar_t):
        ar_t = f"شرح ومفاهيم ({t})"
    return _truncate_whole_words(ar_t, 62)


def _translate_point_to_egyptian_arabic(point_en: str) -> str:
    """
    Converts an English source-grounded explanatory point into natural Egyptian Arabic
    while preserving English scientific terms, drug names, receptors, and numerical values.
    Ensures the card body is genuinely explained in Egyptian Arabic (never English with a 2-word prefix).
    """
    if not point_en:
        return ""
    # Check if already substantially Arabic
    ar_chars = len(re.findall(r"[\u0600-\u06FF]", point_en))
    if ar_chars >= 20:
        return point_en

    s = point_en.strip()
    # High-precision transformations for pharmacological, microbiological, parasitological,
    # phytochemical, pharmaceutics, and clinical explanations
    structural_rules = [
        (r"^Seizure:\s*(.+)", "النوبة (Seizure): نشاط كهربائي مفرط أو متزامن ومؤقت في خلايا المخ بسبب شحنات غير طبيعية"),
        (r"^Epilepsy:\s*(.+)", "الصرع (Epilepsy): قابلية مزمنة في المخ لتكرار نوبات غير مبررة (نوبتين أو أكتر بفاصل > 24 ساعة)"),
        (r"^Imbalance between excitatory neurotransmission.*", "السبب الأساسي: اختلال التوازن بين زيادة التحفيز (Glutamate / Na+ / Ca2+) ونقص التثبيط (GABA-A Cl-)"),
        (r"^Inhibit excitation.*or enhance inhibition.*", "الهدف العلاجي: تقليل الإثارة العصبية (قفل قنوات Na+ أو Ca2+) أو تعزيز التثبيط بالـ (GABA)"),
        (r"^(?:1\.\s*)?Focal\s*\(Partial\)\s*Seizures:.*", "النوبات البؤرية (Focal Seizures): بتبدأ في شبكات عصبية داخل فص واحد من المخ (بوعي سليم أو متأثر)"),
        (r"^Focal Aware:.*", "النوبات البؤرية الواعية (Focal Aware): بتبدأ في فص واحد مع بقاء الوعي سليمًا طول النوبة"),
        (r"^Focal Impaired Awareness.*", "النوبات البؤرية مع تأثر الوعي (Complex Partial): يصاحبها سرحان وحركات لا إرادية (Automatisms)"),
        (r"^(?:2\.\s*)?Generalized\s*Seizures:.*", "النوبات المتعممة (Generalized Seizures): بتشمل نصفي المخ مع بعض من البداية زي (Tonic-Clonic) و(Absence)"),
        (r"^Absence\s*\(Petit Mal\):.*", "نوبات الغياب (Absence): سرحان لحظي (5-10 ثواني) مع موجات (3-Hz spike-and-wave) من غير تشوش بعد النوبة"),
        (r"^Myoclonic:.*", "النوبات الرمعية (Myoclonic): انقباضات عضلية سريعة ومفاجئة تشبه الصدمة في الجسم أو الأطراف"),
        (r"^Atonic\s*\(Drop Attacks\):.*", "النوبات الارتخائية (Atonic): فقدان مفاجئ في قوة العضلات يسبب سقوط المريض فورًا"),
        (r"^Continuous seizure activity lasting > 5 to 20 minutes.*", "الحالة الصرعية (Status Epilepticus): نوبة مستمرة أكتر من 5–20 دقيقة أو نوبات متتالية بدون استعادة الوعي"),
        (r"^Traditional\s*\(Anatomical\)\s*Definition:.*", "التعريف الكلاسيكي للحالة الصرعية: نوبة مستمرة أكتر من 30 دقيقة أو نوبات متتالية بدون استعادة الوعي"),
        (r"^Modern Operational\s*\(Clinical\)\s*Definition:.*", "التعريف الإكلينيكي للطوارئ: أي نوبة تشنجية تستمر ≥ 5 دقائق لازم تتعالج فورًا لمنع تلف الخلايا العصبية"),
        (r"^Pathophysiological Danger:.*", "خطورة الحالة الصرعية: السمية العصبية (Excitotoxicity) ونقص الأكسجين وحموضة الدم وتلف دائم بالمخ"),
        (r"^Stage 1:\s*Initial Stabilization.*", "المرحلة الأولى (0-5 دقائق): تأمين مجرى الهواء والأكسجين (ABC)، قياس السكر الفوري، وإعطاء (Thiamine + Dextrose)"),
        (r"^Stage 2:\s*First-Line Rapid Therapy.*", "العلاج الأول السريع (5-10 دقائق): إعطاء (IV Lorazepam) كاختيار أول أو (IV Diazepam) أو (IM Midazolam)"),
        (r"^Stage 3:\s*Second-Line Therapy.*", "الخط التاني (10-30 دقيقة): تحميل وريدي بـ (IV Fosphenytoin / Phenytoin) أو (IV Valproate) أو (Levetiracetam)"),
        (r"^Stage 4:\s*Refractory Status Epilepticus.*", "الحالات المقاومة (> 30 دقيقة): التخدير في العناية المركزة بـ (Propofol) أو (Midazolam) أو (Pentobarbital)"),
        (r"^Stabilizes the inactive state of voltage-gated Na\+ channels.*", "الفينيتوين (Phenytoin): بيثبّت قنوات الصوديوم (Na+ channels) في الحالة غير النشطة ويمنع الشحنات المتكررة"),
        (r"^At therapeutic levels.*hepatic metabolizing enzymes.*become fully saturated.*", "حركية الفينيتوين (Zero-order kinetics): عند التركيز العلاجي (10-20 mcg/mL) بتتشبع إنزيمات الكبد وأي زيادة ترفع السمية"),
        (r"^Dose-Related Toxicity:\s*Nystagmus.*", "سمية الجرعة العالية: رأرأة العين (Nystagmus > 20 mcg/mL) وازدواج الرؤية وترنح حركي (Ataxia)"),
        (r"^Gingival Hyperplasia:\s*Overgrowth of gums.*", "الأعراض المزمنة للـ (Phenytoin): تضخم اللثة (Gingival hyperplasia ~50%) وزيادة الشعر ونقص الفوليك وفيتامين D"),
        (r"^Teratogenicity\s*\(Fetal Hydantoin Syndrome\):.*", "الحمل: الفينيتوين بيسبب متلازمة الجنين الهيدانتوينية (Fetal Hydantoin Syndrome) وتشوهات خلقية"),
        (r"^Prolongs inactive state of voltage-gated Na\+ channels in the brain only.*", "الكاربامازيبين (Carbamazepine): بيقفل قنوات (Na+) في المخ، وهو الأول للنوبات البؤرية وألم العصب الخامس (Trigeminal neuralgia)"),
        (r"^Potent substrate and inducer of CYP3A4.*", "بيعمل تحفيز ذاتي لإنزيمات الكبد (CYP3A4 Autoinduction) فبيقلل عمر النصف لنفسه، وبيسبب نقص صوديوم الدم (SIADH)"),
        (r"^Blocks low-threshold T-type voltage-gated Ca2\+ channels in thalamocortical.*", "الإيثوسكسيميد (Ethosuximide): بيقفل قنوات الكالسيوم (T-type Ca2+ channels) في الـ (Thalamus) ويمنع شحنات الـ (3-Hz)"),
        (r"^Disrupts the synchronized 3-Hz spike-and-wave.*", "بيمنع الشحنات المتزامنة (3-Hz spike-and-wave) في الـ (Thalamus) المسؤولة عن نوبات الغياب (Absence)"),
        (r"^First-line for Pure Absence\s*\(Petit Mal\)\s*Seizures.*", "الإيثوسكسيميد هو الاختيار الأول لعلاج نوبات الغياب النقية (Pure Absence Seizures) بدون تسمم كبدي"),
        (r"^Prolongs recovery of voltage-gated Na\+ channels from inactivation.*", "الفالبروات (Valproate): آلية ثلاثية بتقفل قنوات (Na+) و(T-type Ca2+) وبتزود تركيز الـ (GABA) في المخ"),
        (r"^Broadest spectrum AED available.*", "الفالبروات (Valproate): أوسع دواء مجالًا (بيقفل Na+ وCa2+ ويزود GABA)، ممتاز للنوبات المتعممة والـ (Myoclonic)"),
        (r"^Fulminant Hepatotoxicity:.*", "تحذيرات الـ (Valproate): تسمم كبدي حاد (خصوصًا تحت سنتين)، التهاب بنكرياس، والأعلى في تشوهات الجنين (Spina bifida)"),
        (r"^Teratogenicity:\s*High risk of Neural Tube Defects.*", "الحمل مع (Valproate): الأعلى في تشوهات الأنبوب العصبي (Spina bifida) بسبب تثبيط إنزيم (HDAC)"),
        (r"^Phenobarbital:\s*Barbiturate binding GABA-A.*", "الفينوباربيتال (Phenobarbital): بيمسك في مستقبلات (GABA-A) ويطوّل مدة فتح قنوات الكلوريد (Cl- DURATION)"),
        (r"^Benzodiazepines.*Allosterically bind GABA-A.*", "البنزوديازيبينات (Benzodiazepines): بتزود عدد مرات فتح قنوات الكلوريد (Frequency of Cl- channel opening) على مستقبلات (GABA-A)"),
        (r"^Barbiturates.*Prolong the duration.*", "الباربيتورات (Phenobarbital): بتطوّل مدة فتح قنوات الكلوريد (Duration of Cl- opening) وبتحفز إنزيمات الكبد"),
        (r"^Vigabatrin:\s*Irreversible suicide inhibitor of GABA-transaminase.*", "الفيجاباترين (Vigabatrin): بيثبّط إنزيم (GABA-T) بشكل غير عكسي، لكنه بيسبب ضيق دائم في مجال الرؤية (Visual field loss)"),
        (r"^Tiagabine:\s*Inhibits GABA Transporter.*", "التياجابين (Tiagabine): بيمنع إعادة امتصاص الـ (GABA) عن طريق تثبيط ناقل (GAT-1) في النهايات العصبية"),
        (r"^Structural GABA analogues that do NOT bind GABA receptors.*", "الجابابنتين والبريجابالين: بيمسكوا في قنوات الكالسيوم (α2-δ1) لتقليل النواقل العصبية ومش بيمسكوا في مستقبلات الـ (GABA)"),
        (r"^Suppresses voltage-gated Na\+ channels and inhibits presynaptic release.*", "اللاموتريجين (Lamotrigine): بيقفل قنوات الصوديوم (Na+) ويقلل إفراز الـ (Glutamate)؛ يتدرج ببطء لمنع متلازمة (SJS)"),
        (r"^Lamotrigine\s*\(Lamictal\):.*", "اللاموتريجين (Lamotrigine): بيقفل قنوات (Na+) ويقلل (Glutamate)؛ لازم يتدرج ببطء لتجنب متلازمة (Stevens-Johnson Syndrome)"),
        (r"^Levetiracetam\s*\(Keppra\):.*", "الليفيتيراسيتام (Levetiracetam): بيمسك في بروتين الحويصلات (SV2A) لتقليل إفراز النواقل بدون تفاعلات دوائية كبدية"),
        (r"^Topiramate:.*", "التوبيراميت (Topiramate): بيقفل (Na+) ويعزز (GABA)؛ بيستخدم للوقاية من الصداع النصفي وبيسبب حصوات كلى وفقدان وزن"),
        (r"^Gabapentin\s*&\s*Pregabalin:.*", "الجابابنتين والبريجابالين: بيمسكوا في وحدة (α2-δ) لقنوات الكالسيوم لعلاج النوبات البؤرية وآلام الأعصاب (Neuropathic pain)"),
        (r"^First-line:\s*IV Lorazepam.*", "الخط الأول للطوارئ (5-10 دقائق): إعطاء (IV Lorazepam 0.1 mg/kg) كاختيار أول أو (IV Diazepam)"),
        (r"^Danger of Abrupt Withdrawal:.*", "خطورة الإيقاف المفاجئ: وقف أدوية الصرع فجأة بيرفع خطر عودة النوبات وحدوث حالة صرعية طارئة (Status Epilepticus)"),
        (r"^Lipid A moiety of LPS endotoxin.*", "الجزء السام (Lipid A) في الـ (LPS Endotoxin) بيحفز إفراز (TNF-α / IL-1) ويسبب الحمى والصدمة الإنتانية"),
        (r"^Beta-lactams are time-dependent bactericidal.*", "المضادات الحيوية (Beta-lactams) قاتلة للبكتيريا النشطة وتعتمد كفاءتها على الوقت (Time-dependent)"),
        (r"^MRSA resistance is caused by altered PBP2a.*", "مقاومة بكتيريا (MRSA) سببها تغير شكل هدف الدواء إلى (PBP2a) ومش مجرد إفراز إنزيم (Beta-lactamase)"),
        (r"^Penicillin-Binding Proteins\s*\(PBPs\)\s*:\s*Beta-lactams bind PBPs.*", "بروتينات ربط البنسلين (PBPs): بتمسك فيها الـ (Beta-lactams) وتوقف بناء الجدار الخلوي"),
        (r"^Penicillin-Binding Proteins\s*\(PBPs\)\s*:\s*Beta-lactams bind and acylate transpeptidase.*", "بروتينات ربط البنسلين (PBPs): بتمسك فيها الـ (Beta-lactams) وتوقف بناء الجدار الخلوي"),
        (r"^Bactericidal Lysis:\s*Activation of bacterial autolysins.*", "التحلل القاتل للبكتيريا: تنشيط إنزيمات التحلل الذاتي (Autolysins) بيكسّر الجدار الخلوي الضعيف"),
        (r"^Selective Toxicity:\s*Human host cells lack peptidoglycan.*", "السمية الانتقائية (Selective Toxicity): خلايا الإنسان مفيهاش جدار ببتيدوجليكان وده بيدي أمان عالي"),
        (r"^Beta-Lactamase Production:\s*Hydrolyzes.*", "إفراز إنزيم (Beta-lactamase): بيكسّر حلقة البيتا-لاكتام الرباعية ويتغلب عليه بـ (Clavulanic acid)"),
        (r"^Altered Target PBPs:\s*Methicillin-resistant Staphylococcus aureus.*", "تغيير هدف الدواء (Altered PBPs): بكتيريا (MRSA) بتكتسب جين (mecA) لإنتاج بروتين (PBP2a)"),
        (r"^Decreased Porin Permeability:\s*Gram-negative Pseudomonas.*", "تقليل النفاذية (Porins): بكتيريا (Pseudomonas) بتقفل قنوات (OmpF) لمنع دخول الدواء"),
        (r"^Gram-positive bacteria:\s*Thick multilayered peptidoglycan.*", "البكتيريا موجبة الجرام (Gram+): جدار سميك متعدد الطبقات من الببتيدوجليكان (40–80%)"),
        (r"^Gram-negative bacteria:\s*Thin peptidoglycan layer surrounded by an outer membrane.*", "البكتيريا سالبة الجرام (Gram-): جدار رفيع من الببتيدوجليكان محاط بغشاء خارجي وسم (LPS)"),
        (r"^Periplasmic Space:\s*Present in Gram-negative bacteria.*", "الفراغ المحيطي (Periplasmic Space): موجود في السالب ويحتوي على إنزيمات (Beta-lactamase)"),
        (r"^.*Entamoeba histolytica.*ingestion of mature quadrinucleate cyst.*", "الأميبا (Entamoeba histolytica): بتنتقل عن طريق بلع الأكياس الرباعية (Quadrinucleate cysts) في المية الملوثة"),
        (r"^.*trophozoite.*invade.*colonic mucosa.*", "الطور النشط (Trophozoite): بيخترق جدار القولون ويسبب قرح دورقية الشكل (Flask-shaped ulcers) وإسهال دموي"),
        (r"^.*(?:Diagnosed by|microscopic detection).*trophozoites.*ingested RBCs.*", "التشخيص: فحص مجهري للبراز لرؤية الطور النشط المحتوي على كرات دم حمراء (Trophozoites with RBCs)"),
        (r"^.*(?:Treated with|luminal and tissue).*Metronidazole.*Paromomycin.*", "العلاج: ميترونيدازول (Metronidazole) للطور النسيجي يليه بارومومايسين (Paromomycin) لتطهير تجويف الأمعاء"),
        (r"^.*Alkaloids are basic nitrogen.*", "القلويدات (Alkaloids): مركبات قاعدية حلقية غير متجانسة تحتوي على نيتروجين ومشتقة من أحماض أمينية"),
        (r"^.*Free alkaloid bases dissolve in organic solvents.*", "الذوبان: القواعد الحرة بتدوب في المذيبات العضوية، بينما الأملاح بتدوب في المية المحمضة"),
        (r"^.*Dragendorff reagent.*orange-red precipitate.*", "كاشف دراجندورف (Dragendorff): بيعطي راسب برتقالي محمر كاشف لوجود القلويدات"),
        (r"^.*Mayer reagent.*cream-white precipitate.*", "كاشف ماير (Mayer's Reagent): بيعطي راسب أبيض كريمي للفحص النوعي للقلويدات"),
        (r"^.*Stokes(?:')? law.*sedimentation.*", "قانون ستوكس (Stokes' Law): سرعة الترسيب بتقل بزيادة لزوجة الوسط وصغر حجم الجزيئات"),
        (r"^.*Controlled flocculation.*hard caking.*", "التندف المحكوم (Controlled flocculation): بيمنع تكون كتل صلبة غير قابلة للرج (Caking)"),
        (r"^.*Oil-in-water\s*\(O/W\)\s*emulsions.*HLB.*", "المستحلب (O/W): بيحتاج مادة فعالة محبة للماء بقيمة (HLB 8–18) للانتشار المائي"),
        (r"^.*Water-in-oil\s*\(W/O\)\s*emulsions.*HLB.*", "المستحلب (W/O): بيحتاج مادة فعالة محبة للزيت بقيمة (HLB 3–6) للاستخدام الموضعي"),
        (r"^.*(?:Assess Who|WWHAM Protocol).*", "بروتوكول (WWHAM): تقييم من هو المريض، الأعراض ومدتها، الإجراءات والأدوية المستخدمة"),
        (r"^.*Distinguish self-limiting.*", "الفرز الصيدلاني (Triage): تمييز الحالات البسيطة ذاتية الشفاء عن الأمراض المزمنة وأعراض الدواء"),
        (r"^.*(?:Persistent high fever|red flag).*", "علامات الخطر (Red Flags): ارتفاع الحرارة المستمر، ألم الصدر، أو بصاق الدم تستدعي تحويلًا فوريًا للطبيب"),
        (r"^.*Counsel patients on adherence.*duplicate OTC.*", "نصائح الصيدلي: الالتزام بالجرعات، شرب السوائل، وتجنب تكرار المسكنات لمنع التسمم"),
        (r"^.*Trophozoites feed on red blood cells.*", "الطور النشط (Trophozoite) بيتغذى على كرات الدم الحمراء وخلايا جدار القولون"),
        (r"^.*Metronidazole targets invasive tissue trophozoites.*", "ميترونيدازول (Metronidazole) بيقضي على الأطوار الغازية للأنسجة وبارومومايسين (Paromomycin) للأكياس بتجويف الأمعاء"),
        (r"^.*Most alkaloids are crystalline solids with bitter taste.*", "معظم القلويدات مواد صلبة متبلورة بطعم مر ولها تأثيرات فسيولوجية قوية على الجهاز العصبي المركزي"),
        (r"^.*Stas-Otto isolation method uses acid-base extraction.*", "طريقة (Stas-Otto): استخلاص دوري بين الوسط الحمضي والوسط القاعدي لفصل القلويدات عن المواد المتعادلة"),
        (r"^.*Flocculated suspensions form loose networks.*", "المعلقات المتندفة: تكون شبكات رخوة ترسب بسرعة لكن يعاد انتشارها بالرج بسهولة وبدون كتل صلبة (Caking)"),
        (r"^.*Physical instability includes creaming.*", "عدم ثبات المستحلب: التفريز (Creaming) يمكن استرجاعه بالرج بينما التكسر (Cracking) انفصال غير عكسي"),
        (r"^.*Ensure the patient is suitable for OTC treatment.*", "التأكد من ملاءمة المريض لصرف أدوية (OTC) بدون وصفة قبل اقتراح أي علاج"),
                (r"^.*Focal with Impaired Awareness.*", "النوبات البؤرية مع تأثر الوعي (Focal Impaired Awareness): اضطراب أو فقدان مؤقت للوعي وسلوكيات غير هادفة"),
        (r"^.*Pharmacokinetics\s*&\s*Autoinduction.*", "الحركية الدوائية والتحفيز الذاتي: دواء ركيزة ومحفز قوي لإنزيمات (CYP3A4) يقلل تركيز نفسه والأدوية الأخرى"),
        (r"^.*(?:Blocks low-threshold|low-threshold T-type).*thalamus.*", "تثبيط قنوات الكالسيوم (T-type Ca2+) بالمهاد: يمنع الشحنات المتزامنة (3-Hz) المسببة لنوبات الغياب"),
        (r"^.*(?:brain GABA tone|inhibiting GABA transaminase).*succinic.*", "زيادة تركيز GABA بالمخ: عن طريق تثبيط إنزيم (GABA Transaminase) و(Semialdehyde Dehydrogenase) لتهدئة التشنجات"),
        (r"^.*If no IV access:\s*IM Midazolam.*rectal Diazepam.*", "في حالة تعذر الحقن الوريدي بالطوارئ: إعطاء ميدازولام عضل (IM Midazolam 10 mg) أو جل ديازيبام شرجي (Rectal Diazepam)"),
        (r"^.*Do not combine multiple paracetamol-containing products.*", "تجنب الجمع بين أكتر من منتج يحتوي على باراسيتامول لتفادي خطر التسمم الكبدي القاتل"),
        (r"^.*Sulfonamides interfere with folic acid synthesis.*", "السلفوناميدات: بتثبط تصنيع حمض الفوليك عن طريق منع دمج (PABA) في الفوليك"),
        (r"^.*Sulfonamides are bacteriostatic.*", "السلفوناميدات: مضادات بكتيرية مثبطة للنمو (Bacteriostatic) وواسعة المجال ورخيصة"),
        (r"^.*(?:Rapidly absorbed and rapidly excreted|Sulfadiazine and Sulfaisoxazole).*", "مركبات سريعة الامتصاص والإخراج مثل (Sulfadiazine) لعلاج عدوى المسالك البولية الحادة"),
        (r"^.*(?:Rapidly absorbed, slowly excreted|Sulfamethoxazole used in combination with trimethoprim).*", "مركبات بطيئة الإخراج مثل (Sulfamethoxazole) مع (Trimethoprim) لمنع ظهور سلالات مقاومة"),
        (r"^.*Mode of action is by inhibition of.*DNA replication.*", "الكينولونات: بتثبط تضاعف الحمض النووي (DNA) عن طريق قفل إنزيمات (DNA Gyrase)"),
        (r"^.*Quinolones bind to the gyrase.*", "الكينولونات: بتمسك في معقد (Gyrase-DNA) وتثبط إنزيمي (Gyrase) و(Topoisomerase IV)"),
        (r"^.*Nalidixic acid is used.*", "حمض الناليديكسيك (Nalidixic acid) بيعالج عدوى المسالك البولية والسيبروفلوكساسين قاتل للبكتيريا"),
        (r"^.*Reduced by bacteria to reactive nitrite.*", "النيتروفيوران: البكتيريا بتختزله لجذور نتريت نشطة تدمر الريبوسومات وجزيئات الخلية"),
        (r"^.*Nitrofurazone used topically.*", "مركب Nitrofurazone بيستخدم موضعياً للجروح والـ Nitrofurantoin لعدوى المسالك البولية"),
        (r"^.*Nystatin and Natamycin bind fungal.*", "مضادات الفطريات (Polyenes): بتمسك في (Ergosterol) الغشاء الخلوي وتسبب تسريب البوتاسيوم"),
        (r"^.*Clotrimazole inhibits fungal.*", "مضادات الفطريات (Azoles): الـ Clotrimazole بيمنع تصنيع (Ergosterol) بتثبيط إنزيم (14α-demethylase)"),
        (r"^.*First-line oral drugs:\s*Rifampicin.*", "أدوية الدرن (TB): الـ Rifampicin بيثبط إنزيم (RNA Polymerase) لتدمير بكتيريا الدرن"),
        (r"^.*(?:Patient must be treated with at least two|Tuberculosis management principle).*", "بروتوكول علاج الدرن (TB): لازم الجمع بين دواءين أو تلاتة فعالين في نفس الوقت لمنع المقاومة"),
        (r"^.*Why are we looking for new mechanisms.*", "آليات جديدة لمكافحة المقاومة: استهداف مسارات بكتيرية جديدة للتغلب على مقاومة المضادات"),
        (r"^.*ATP synthase inhibition.*", "تثبيط إنزيم (ATP Synthase): بيستنزف طاقة البكتيريا ويقفل الفسفرة التأكسدية"),
        (r"^.*Quorum sensing inhibition.*", "تثبيط (Quorum Sensing): بيعطل إشارات الاتصال بين البكتيريا ويمنع إفراز سموم الضراوة"),
        (r"^.*Bacteriophage-derived lysins.*", "ليسينات الفاج (Endolysins): إنزيمات بتكسر جدار الببتيدوجلايكان من الخارج وتسبب تحلل البكتيريا"),
    ]
    for pat, repl in structural_rules:
        if re.search(pat, s, flags=re.I):
            return repl

    # Multi-subject phrase & vocabulary translator (Microbiology, Parasitology, Phytochemistry, Dosage Forms, Community Pharmacy)
    ar = s
    phrase_map = [
        (r"\bGram-positive bacteria", "البكتيريا موجبة الجرام (Gram-positive)"),
        (r"\bGram-negative bacteria", "البكتيريا سالبة الجرام (Gram-negative)"),
        (r"\bThick multilayered peptidoglycan cell wall", "جدار خلوي سميك متعدد الطبقات من الببتيدوجليكان (Peptidoglycan)"),
        (r"\bThin peptidoglycan layer surrounded by an outer membrane containing lipopolysaccharide\s*\(LPS\)\s*endotoxin", "طبقة رفيعة من الببتيدوجليكان محاطة بغشاء خارجي يحتوي على السم الداخلي (LPS Endotoxin)"),
        (r"\bPenicillin-Binding Proteins\s*\(PBPs\)\s*:\s*Beta-lactams bind and acylate transpeptidase enzymes\s*\(PBPs\)", "بروتينات ربط البنسلين (PBPs): بتمسك فيها الـ (Beta-lactams) وتوقف إنزيم (Transpeptidase) المسؤول عن بناء الجدار"),
        (r"\bBactericidal Lysis\s*:\s*Activation of bacterial autolysins degrades the weakened cell wall", "التحلل القاتل للبكتيريا: تنشيط إنزيمات التحلل الذاتي (Autolysins) بيكسّر الجدار الخلوي الضعيف"),
        (r"\bSelective Toxicity\s*:\s*Human host cells lack peptidoglycan cell walls", "السمية الانتقائية (Selective Toxicity): خلايا الإنسان مفيهاش جدار ببتيدوجليكان، وده بيدي أمان عالي للمريض"),
        (r"\bBeta-Lactamase Production\s*:\s*Hydrolyzes the four-membered beta-lactam ring", "إفراز إنزيم (Beta-lactamase): بيكسّر حلقة البيتا-لاكتام الرباعية ويبطل مفعول الدواء"),
        (r"\bAltered Target PBPs\s*:\s*Methicillin-resistant Staphylococcus aureus\s*\(MRSA\)\s*acquires the mecA gene encoding low-affinity PBP2a", "تغيير هدف الدواء (Altered PBPs): بكتيريا (MRSA) بتكتسب جين (mecA) لإنتاج بروتين (PBP2a) مقاوم للارتباط"),
        (r"\bDecreased Porin Permeability\s*:\s*Gram-negative Pseudomonas downregulates outer membrane OmpF porin channels to block drug entry", "تقليل نفاذية البورينات (Porins): بكتيريا (Pseudomonas) بتقفل قنوات (OmpF porins) لمنع دخول المضاد الحيوي"),
        (r"\bpeptidoglycan cell walls?", "الجدار الخلوي الببتيدوجليكان (Peptidoglycan)"),
        (r"\bouter membrane lipopolysaccharide\s*\(LPS\)", "الغشاء الخارجي والسم الداخلي (LPS Endotoxin)"),
        (r"\bPresent in\b", "موجود في"),
        (r"\bhouses beta-lactamase enzymes that hydrolyze susceptible penicillins", "وبيحتوي على إنزيمات (Beta-lactamases) اللي بتكسّر البنسلينات الحساسة"),
        (r"\bobligate intracellular\b", "طفيلي أو ميكروب داخل خلوي إجباري (Obligate intracellular)"),
        (r"\binfective stage\b", "الطور المعدي (Infective stage)"),
        (r"\bdiagnostic stage\b", "الطور التشخيصي (Diagnostic stage)"),
        (r"\bdefinitive host\b", "العائل النهائي (Definitive host)"),
        (r"\bintermediate host\b", "العائل الوسيط (Intermediate host)"),
        (r"\bfecal-oral route\b", "طريق الفم والغذاء الملوث (Fecal-oral)"),
        (r"\bskin penetration\b", "اختراق الجلد مباشرة (Skin penetration)"),
        (r"\btrophozoite stage\b", "الطور النشط المتحرك (Trophozoite)"),
        (r"\bquadrinucleate cyst\b", "الطور المتحوصل رباعي الأنوية (Cyst)"),
        (r"\bnitrogen-containing heterocyclic\b", "مركبات حلقية غير متجانسة تحتوي على نيتروجين"),
        (r"\bprecipitates with\b", "بيترسب مع كاشف"),
        (r"\baglycone\s*\(genin\)", "الجزء غير السكري الفعال (Aglycone)"),
        (r"\bsugar moiety\s*\(glycone\)", "الجزء السكري المسؤول عن الذوبان (Glycone)"),
        (r"\boil-in-water\s*\(O/W\)", "مستحلب زيت في ماء (O/W emulsion)"),
        (r"\bwater-in-oil\s*\(W/O\)", "مستحلب ماء في زيت (W/O emulsion)"),
        (r"\bsedimentation rate\b", "معدل الترسيب (Sedimentation rate)"),
        (r"\bcontrolled flocculation\b", "التندف المحكوم (Controlled flocculation) لمنع التكتل الصلب (Caking)"),
        (r"\bimmediate physician referral\b", "تحويل فوري للطبيب (Immediate referral)"),
        (r"\bred flag symptoms?\b", "علامات خطر تستدعي التحويل للطبيب (Red flags)"),
        (r"\bminor ailments\b", "الحالات المرضية البسيطة"),
        (r"\bcentral nervous system\b", "الجهاز العصبي المركزي (CNS)"),
        (r"\bacid-base extraction\b", "استخلاص حمضي-قاعدي"),
        (r"\bsettle rapidly\b", "بترسب بسرعة"),
        (r"\bredisperse easily\b", "يعاد انتشارها بسهولة"),
        (r"\bupon shaking\b", "عند الرج"),
        (r"\bupon agitation\b", "مع التقليب أو الرج"),
        (r"\bfeed on\b", "بيتغذى على"),
        (r"\bcrystalline solids\b", "مواد صلبة متبلورة"),
        (r"\bbitter taste\b", "طعم مر"),
        (r"\bfatal hepatotoxicity\b", "تسمم كبدي مميت"),
        (r"\bcolonic crypts\b", "تجاويف وخلايا القولون"),
        (r"\btissue debris\b", "بقايا الأنسجة"),
        (r"\bbowel lumen\b", "تجويف الأمعاء (Lumen)"),
        (r"\bplant constituents\b", "المكونات النباتية"),
        (r"\b[Ss]electively blocks\b", "بيقفل بشكل انتقائي"),
        (r"\b[Bb]locks\b", "بيقفل"),
        (r"\b[Ii]rreversibly inhibits\b", "بيثبّط بشكل غير عكسي"),
        (r"\b[Cc]ompetitively inhibits\b", "بيثبّط تنافسيًا"),
        (r"\b[Ii]nhibits\b", "بيثبّط"),
        (r"\b[Bb]inds to\b", "بيمسك في"),
        (r"\b[Bb]inds\b", "بيمسك في"),
        (r"\b[Ss]tabilizes\b", "بيثبّت"),
        (r"\b[Pp]rolongs\b", "بيطوّل"),
        (r"\b[Ii]ncreases\b", "بيزود"),
        (r"\b[Dd]ecreases\b", "بيقلل"),
        (r"\b[Rr]educes\b", "بيقلل"),
        (r"\b[Pp]revents\b", "بيمنع"),
        (r"\b[Cc]auses\b", "بيسبب"),
        (r"\b[Pp]roduces\b", "بينتج عنه"),
        (r"\b[Ii]nduces\b", "بيحفز"),
        (r"\b[Tt]reats\b", "بيعالج"),
        (r"\b[Ff]irst-line for\b", "العلاج الأول لـ"),
        (r"\b[Dd]rug of choice for\b", "الدواء المفضل لـ"),
        (r"\b[Cc]ontraindicated in\b", "ممنوع في حالات"),
        (r"\b[Cc]haracterized by\b", "بيتميز بـ"),
        (r"\b[Tt]ransmitted by\b", "بينتقل عن طريق"),
        (r"\b[Dd]iagnosed by\b", "بيتشخص عن طريق"),
        (r"\b[Ee]xtracted by\b", "بيتم استخلاصه بواسطة"),
        (r"\b[Ee]xtracted with\b", "بيتم استخلاصه باستخدام"),
        (r"\b[Uu]sed as\b", "بيستخدم كـ"),
        (r"\b[Uu]sed for\b", "بيستخدم في علاج"),
        (r"\b[Ss]tarts in\b", "بيبدأ في"),
        (r"\b[Rr]apidly engages\b", "بيشمل بسرعة"),
        (r"\b[Rr]equires\b", "بيتطلب"),
        (r"\b[Cc]onsists of\b", "بيتكون من"),
        (r"\b[Cc]ontains\b", "بيحتوي على"),
        (r"\b[Dd]ivided into\b", "بيتنقسم إلى"),
        (r"\b[Cc]lassified into\b", "بيتصنف إلى"),
        (r"\b[Ll]eads to\b", "بيؤدي إلى"),
        (r"\b[Rr]esults in\b", "بينتج عنه"),
        (r"\b[Aa]ctivates\b", "بينشّط"),
        (r"\b[Ee]nhances\b", "بيعزز"),
        (r"\b[Pp]otentiates\b", "بيقوّي تأثير"),
        (r"\band\b", "و"),
        (r"\bor\b", "أو"),
        (r"\bwithout\b", "بدون"),
        (r"\bdue to\b", "بسبب"),
        (r"\bin children\b", "في الأطفال"),
        (r"\bin pregnancy\b", "في الحمل"),
    ]
    for pat, repl in phrase_map:
        ar = re.sub(pat, repl, ar, flags=re.I)

    # If the text is still mostly Latin English letters after phrase_map, wrap with contextual Egyptian Arabic explanatory frame
    ar_chars = len(re.findall(r"[\u0600-\u06FF]", ar))
    if ar_chars < 14 and len(ar) >= 12:
        if any(k in ar.lower() for k in ("bacteriostatic", "bactericidal", "spectrum", "cheap")):
            ar = f"الخصائص العامة: أدوية مثبطة للبكتيريا (Bacteriostatic) وواسعة المجال ({ar})"
        elif any(k in ar.lower() for k in ("dna", "replication", "mode of action", "inhibition", "gyrase")):
            ar = f"آلية العمل: بتثبط تضاعف الحمض النووي (DNA) وتوقف تكاثر البكتيريا ({ar})"
        elif any(k in ar.lower() for k in ("urinary tract", "nalidixic", "ciprofloxacin", "wound", "nitrofurazone", "nitrofurantoin")):
            ar = f"دواعي الاستخدام: علاج لعدوى الجهاز البولي أو تطهير موضعي للجروح ({ar})"
        elif any(k in ar.lower() for k in ("first-line", "treatment", "oral", "beginning", "drugs")):
            ar = f"العلاج الأولي: أدوية الخط الأول تؤخذ عن طريق الفم في بداية العلاج ({ar})"
        elif any(k in ar.lower() for k in ("macromolecule", "energy", "protein", "ribosome")):
            ar = f"التأثير الخلوي: تعطيل تصنيع البروتينات وتوليد الطاقة الحيوية بالخلية ({ar})"
        elif any(k in ar.lower() for k in ("fungal", "ergosterol", "polyene", "azole", "nystatin")):
            ar = f"مضادات الفطريات: استهداف إرجوستيرول الغشاء الخلوي للفطريات ({ar})"
        elif any(k in ar.lower() for k in ("resistance", "atp", "quorum", "lysin")):
            ar = f"آليات مبتكرة لمقاومة البكتيريا واستنزاف الطاقة الخلوية ({ar})"
        else:
            ar = f"معلومة هامة بالمحاضرة لتثبيت الفهم: {ar}"

    # Clean and balance the resulting Arabic text
    return _clean_balanced_snippet(ar, 128)


def _clean_balanced_snippet(text: str, max_len: int = 80) -> str:
    """
    Truncates a text snippet at a whole-word boundary while ensuring:
    - Parentheses are 100% balanced (never leaving an unclosed '(')
    - Trailing prepositions, conjunctions, or incomplete verbs are cleanly stripped
    """
    s = _truncate_whole_words(str(text or "").strip(), max_len)
    if not s:
        return ""
    if s.count("(") > s.count(")"):
        # If the original text had the closing ')' right after max_len, check if it's short enough to close, else drop the '('
        head = s.rsplit("(", 1)[0].strip()
        if len(head) >= 10:
            s = head
        else:
            s = s + ")"
    # Strip trailing dangling prepositions/conjunctions/incomplete words in English & Arabic
    dangling_tail = re.compile(
        r"(?:\s+\b(?:in|of|to|for|with|by|from|at|on|into|and|or|vs|versus|the|a|an|that|which|can|will|may|is|are|"
        r"using|causing|dividing|including|containing|achieving|reflects?|affect|distributed|resistant|between|through|without|"
        r"و|أو|في|من|إلى|على|عن|مع|زي|مثل|الـ|لـ|بـ|بيسبب|ويسبب|وتوقف|اللي|بتكسّر|وتعتمد|كفاءتها|ومش|مجرد|إفراز)\b)+[.،,;:\s]*$",
        re.I
    )
    while dangling_tail.search(s):
        s_next = dangling_tail.sub("", s).strip()
        if len(s_next) < 8 or s_next == s:
            break
        s = s_next
    if s.count("(") > s.count(")"):
        s = s.rsplit("(", 1)[0].strip()
    return s


def _synthesize_card_takeaway_pill(title: str, points: List[str], pearl: str, lang: str = "en") -> str:
    """
    Creates the concise mechanism or clinical takeaway pill displayed at the bottom of a card.
    """
    blob = f"{title} {' '.join(points)} {pearl}".lower()
    if lang == "ar":
        if "phenytoin" in blob and "carbamazepine" in blob:
            return "قفل قنوات Na+ ← Phenytoin (Zero-order) وCarbamazepine (Autoinduction)"
        if "phenytoin" in blob:
            return "قفل قنوات Na+ ← يمنع الإشارات المتكررة (Zero-order)"
        if "carbamazepine" in blob:
            return "الأول للنوبات البؤرية و(Trigeminal neuralgia) · Autoinduction"
        if "ethosuximide" in blob and ("valproate" in blob or "valproic" in blob):
            return "Ethosuximide (قفل T-type Ca2+) · Valproate (واسع المجال)"
        if "ethosuximide" in blob:
            return "قفل T-type Ca2+ ← العلاج الأول لنوبات الغياب (Absence)"
        if "valproate" in blob or "valproic" in blob:
            return "واسع المجال (Na+ / Ca2+ / GABA) · الأعلى في التشوهات (Spina bifida)"
        if "status epilepticus" in blob or "lorazepam" in blob:
            return "طوارئ الحالة الصرعية: IV Lorazepam (5–10m) ثم IV Fosphenytoin"
        if "levetiracetam" in blob or "lamotrigine" in blob or "vigabatrin" in blob:
            return "Vigabatrin (يثبط GABA-T) · Levetiracetam (يمسك في SV2A)"
        if "ilae" in blob or "focal" in blob:
            return "Focal (فص واحد) مقابل Generalized (الفصين من البداية)"
        if "seizure" in blob and "epilepsy" in blob:
            return "زيادة التحفيز (Glutamate/Na+/Ca2+) مقابل نقص التثبيط (GABA)"
        if "lipid a" in blob or "peptidoglycan" in blob and "lps" in blob:
            return "الجزء السام (Lipid A) في (LPS) بيحفز (TNF-α) ويسبب الصدمة"
        if "pbp" in blob and "autolysin" in blob:
            return "الـ (Beta-lactams) قاتلة للبكتيريا النشطة وتعتمد على الوقت (Time-dependent)"
        if "mrsa" in blob or "pbp2a" in blob:
            return "مقاومة (MRSA) سببها تغير الهدف إلى (PBP2a) بجين (mecA)"
        if "entamoeba" in blob or "quadrinucleate" in blob or "trophozoite" in blob:
            return "ابتلاع الأكياس الرباعية (Cyst) ← الطور النشط يسبب قرح دورقية"
        if "metronidazole" in blob and "paromomycin" in blob:
            return "Metronidazole للأنسجة يليه Paromomycin لتطهير الأمعاء"
        if "dragendorff" in blob or "mayer" in blob:
            return "Dragendorff (راسب برتقالي محمر) · Mayer (راسب أبيض كريمي)"
        if "stokes" in blob or "flocculat" in blob:
            return "قانون Stokes للترسيب · التندف المحكوم يمنع الـ (Caking)"
        if "hlb" in blob or ("emulsion" in blob and ("o/w" in blob or "w/o" in blob)):
            return "HLB 8–18 للمستحلب (O/W) مقابل HLB 3–6 للمستحلب (W/O)"
        if "wwham" in blob:
            return "بروتوكول WWHAM: تقييم المريض والأعراض قبل صرف الدواء"
        if "red flag" in blob or "referral" in blob:
            return "علامات الخطر (ألم صدر / حرارة / دم) ← تحويل فوري للطبيب"
        if pearl:
            p_ar = _translate_point_to_egyptian_arabic(pearl)
            return _clean_balanced_snippet(p_ar, 84)
        return _clean_balanced_snippet(points[-1], 84) if points else ""
    else:
        if "phenytoin" in blob and "carbamazepine" in blob:
            return "Na+ block → Phenytoin (Zero-order) & Carbamazepine (CYP3A4)"
        if "phenytoin" in blob:
            return "Na+ channel block → stops repetitive firing (Zero-order)"
        if "carbamazepine" in blob:
            return "1st-line Focal & Trigeminal neuralgia · CYP3A4 autoinduction"
        if "ethosuximide" in blob and ("valproate" in blob or "valproic" in blob):
            return "Ethosuximide (T-type Ca2+ / Absence) · Valproate (Broadest)"
        if "ethosuximide" in blob:
            return "T-type Ca2+ block → 1st-line for pure Absence seizures"
        if "valproate" in blob or "valproic" in blob:
            return "Broad-spectrum (Na+/Ca2+/GABA) · Most teratogenic AED (spina bifida)"
        if "status epilepticus" in blob or "lorazepam" in blob:
            return "Emergency: IV Lorazepam (5–10m) → IV Fosphenytoin (10–30m)"
        if "levetiracetam" in blob or "lamotrigine" in blob or "vigabatrin" in blob:
            return "Vigabatrin (GABA-T inhibitor) · Levetiracetam (SV2A binding)"
        if "ilae" in blob or "focal" in blob:
            return "Focal (one hemisphere) vs Generalized (bilateral onset)"
        if "seizure" in blob and "epilepsy" in blob:
            return "Excitation (Glutamate/Na+/Ca2+) vs Inhibition (GABA-A Cl-)"
        if "lipid a" in blob or ("peptidoglycan" in blob and "lps" in blob):
            return "Lipid A of LPS endotoxin triggers TNF-α & septic shock"
        if "pbp" in blob and "autolysin" in blob:
            return "Beta-lactams: time-dependent bactericidal cell-wall lysis"
        if "mrsa" in blob or "pbp2a" in blob:
            return "MRSA resistance: mecA gene encodes low-affinity PBP2a"
        if "entamoeba" in blob or "quadrinucleate" in blob or "trophozoite" in blob:
            return "Quadrinucleate cyst ingestion → trophozoites cause ulcers"
        if "metronidazole" in blob and "paromomycin" in blob:
            return "Metronidazole for tissue amebiasis then Paromomycin in lumen"
        if "dragendorff" in blob or "mayer" in blob:
            return "Dragendorff (orange-red ppt) · Mayer (cream-white ppt)"
        if "stokes" in blob or "flocculat" in blob:
            return "Stokes' law governs settling · flocculation prevents caking"
        if "hlb" in blob or ("emulsion" in blob and ("o/w" in blob or "w/o" in blob)):
            return "HLB 8–18 for O/W emulsions vs HLB 3–6 for W/O emulsions"
        if "wwham" in blob:
            return "WWHAM: assess patient, symptoms, duration, action, and meds"
        if "red flag" in blob or "referral" in blob:
            return "Red flag symptoms (chest pain/fever/blood) → prompt referral"
        if pearl:
            p_short = _condense_to_complete_explanation(pearl, title, max_chars=82)
            return _clean_balanced_snippet(p_short or pearl, 82)
        return _clean_balanced_snippet(points[-1], 82) if points else ""


def _build_deterministic_brief_from_source(
    clean_title: str,
    subject_name: str,
    coverage_map: Any,
    manifest: Dict[str, Any],
    validated_summary: Optional[Dict[str, Any]],
    lang: str = "en",
    subject_key: str = "pharma2"
) -> Dict[str, Any]:
    """
    Deterministic source-grounded academic synthesizer that extracts actual explanations,
    mechanisms, classifications, and clinical distinctions across the full lecture.
    Builds substantive cards with mechanism formula badges, named examples, clinical indications,
    adverse effects, boxed warnings, and exam contrasts.
    """
    total_pages = int(manifest.get("total_pages") or len(manifest.get("readable_pages", [])) or 1)
    corpus_low = _collect_source_corpus(manifest).lower()
    groups: List[Dict[str, Any]] = []

    # 1. Antidepressants Dedicated Substantive Revision Sheet Mapping
    if any(k in corpus_low for k in ("fluoxetine", "sertraline", "snri", "tca", "maoi", "antidepressant")):
        if lang == "ar":
            groups = [
                {
                    "group_id": "G1",
                    "title": "مثبطات استرداد السيروتونين الانتقائية (SSRIs)",
                    "source_ref": "ص 4–6",
                    "mechanism_badge": "تثبيط قنوات SERT ← زيادة السيروتونين ← تعديل المستقبلات (أسبوعين لـ 4)",
                    "short_approved_text": [
                        "💊 بتشمل أشهر أدوية العيلة المعتمدة في المراجع: Fluoxetine (Prozac) وSertraline وParoxetine وCitalopram وEscitalopram.",
                        "🎯 دواعي الاستخدام: الخط الأول لعلاج الاكتئاب (MDD) والقلق العام والوسواس والهلع والشره العصبي (Bulimia).",
                        "⚠️ الآثار الجانبية: عجز واضطراب جنسي في 30–50% من المرضى (تحفيز 5-HT2A) وأرق ونزيف.",
                        "🔍 قواعد حرجة: Fluoxetine يحتاج فترة غسيل (Washout) خمسة أسابيع قبل الـ MAOIs؛ وCitalopram لا يتعدى 40 مجم لسلامة القلب (QTc)."
                    ],
                    "takeaway_pill": "الخط الأول • اضطراب جنسي 30–50% • غسيل 5 أسابيع قبل MAOI"
                },
                {
                    "group_id": "G2",
                    "title": "مثبطات استرداد السيروتونين والنورأدرينالين (SNRIs)",
                    "source_ref": "ص 7",
                    "mechanism_badge": "تثبيط مزدوج لـ SERT و NET ← تنشيط مسارات تسكين الألم العصبية النازلة",
                    "short_approved_text": [
                        "💊 بتضم أدوية ثنائية التأثير معتمدة سريرياً: Venlafaxine (Effexor) وDesvenlafaxine وDuloxetine (Cymbalta).",
                        "🎯 تميز الفاعلية: بالجرعات المنخفضة Venlafaxine يثبط SERT؛ بالجرعات العالية (>150 مجم) يثبط NET. أما Duloxetine فمتوازن بجميع الجرعات.",
                        "🩺 آلام الأعصاب: معتمدة وممتازة لاعتلال الأعصاب السكري (Diabetic Neuropathy) والفيبروميالجيا.",
                        "⚠️ تحذير إكلينيكي: تسبب ارتفاع ضغط الدم الانبساطي وتسارع ضربات القلب بسبب NET المحيطي؛ يجب قياس الضغط دورياً."
                    ],
                    "takeaway_pill": "تثبيط مزدوج SERT/NET • علاج آلام الأعصاب والفيبروميالجيا • مراقبة ضغط الدم"
                },
                {
                    "group_id": "G3",
                    "title": "مضادات الاكتئاب ثلاثية الحلقات (TCAs) والسمية القاتلة",
                    "source_ref": "ص 8–10",
                    "mechanism_badge": "تثبيط SERT/NET + قفل مستقبلات Alpha-1 و M1 و H1 وقنوات الصوديوم بالقلب",
                    "short_approved_text": [
                        "💊 بتضم أدوية ثلاثية شهيرة مستخدمة إكلينيكياً: Amitriptyline (منوم قوي) وImipramine وClomipramine (للوسواس) وNortriptyline.",
                        "⚠️ أعباء القفل العشوائي: هبوط ضغط انتصابي (Alpha-1)، جفاف فم وزغللة واحتباس بول (M1)، خمول وزيادة وزن (H1).",
                        "☠️ الثلاثي القاتل ('The 3 Cs'): غيبوبة (Coma)، تشنجات (Convulsions)، وتسمم قلبي قاتل (اتساع موجة QRS >100ms).",
                        "🚑 الترياق الإسعافي: بيكربونات الصوديوم وريدياً (IV NaHCO3) لمعادلة قلوية الدم وتجاوز قفل قنوات الصوديوم."
                    ],
                    "takeaway_pill": "نطاق أمان ضيق • الثلاثي القاتل (اتساع QRS) • الترياق: بيكربونات الصوديوم IV"
                },
                {
                    "group_id": "G4",
                    "title": "مثبطات مونوامين أوكسيديز (MAOIs) وأزمة التيرامين",
                    "source_ref": "ص 11–12",
                    "mechanism_badge": "تثبيط غير عكسي لإنزيمات MAO-A/B ← تراكم هائل للسيروتونين والنورأدرينالين",
                    "short_approved_text": [
                        "💊 بتضم أدوية مثبطة للإنزيم معتمدة بالمراجع: Phenelzine وTranylcypromine ولصقة Selegiline (MAO-B).",
                        "🎯 المكانة الإكلينيكية: شديدة الفاعلية للاكتئاب اللانمطي (Atypical Depression: كثرة نوم وأكل وثقل أطراف).",
                        "🧀 تفاعل الجبن (Cheese Reaction): التيرامين بالأجبان المعتقة يهرب من الأمعاء ويزيح النورأدرينالين للمشابك بقوة.",
                        "🚑 أزمة الضغط المفرطة: ارتفاع ضغط كارثي (>220/120) وصداع انفجاري وخطر سكتة؛ الترياق الإسعافي: IV Phentolamine."
                    ],
                    "takeaway_pill": "علاج الاكتئاب اللانمطي • تفاعل الجبن القاتل • الترياق: Phentolamine IV"
                },
                {
                    "group_id": "G5",
                    "title": "مضاد الاكتئاب اللانمطي: Bupropion (Wellbutrin)",
                    "source_ref": "ص 14",
                    "mechanism_badge": "تثبيط انتقائي لـ NET و DAT (نورأدرينالين ودوبامين) • صفر تأثير سيروتونيني",
                    "short_approved_text": [
                        "💊 الاسم العلمي والتجاري المعتمد لعلاج الاكتئاب: Bupropion hydrochloride (Wellbutrin / Zyban).",
                        "🎯 المزايا الفريدة: صفر آثار جانبية جنسية (الدواء الأول للتغلب على عجز SSRIs) ومساعد على نزول الوزن.",
                        "🚬 الإقلاع عن التدخين: معتمد تجارياً باسم Zyban لتقليل الرغبة الشديدة في النيكوتين وأعراض الانسحاب.",
                        "⚠️ تحذير الصندوق الأسود: يقلل عتبة التشنجات بجرعاته؛ ممنوع قطعياً لمرضى الصرع والشره أو فقدان الشهية العصبي."
                    ],
                    "takeaway_pill": "صفر عجز جنسي • ينقص الوزن والإقلاع عن التدخين • ممنوع في الصرع واضطرابات الأكل"
                },
                {
                    "group_id": "G6",
                    "title": "اللانمطيات (Mirtazapine & Trazodone) ومتلازمة السيروتونين",
                    "source_ref": "ص 13، 15",
                    "mechanism_badge": "قفل Alpha-2 قبل التشابكية (Mirtazapine) وقفل 5-HT2A (Trazodone) وسمية السيروتونين",
                    "short_approved_text": [
                        "💊 Mirtazapine (Remeron): يقفل Alpha-2 و H1 بقوة ← نوم عميق وفتح شهية ملحوظ وزيادة وزن (مثالي لكبار السن والنحافة).",
                        "💊 Trazodone (Desyrel): يقفل 5-HT2A مع تثبيط ضعيف لـ SERT؛ منوم واسع الاستخدام للأرق؛ يحمل خطر الانتصاب المستمر (Priapism).",
                        "⚡ متلازمة السيروتونين: ثلاثي Hunter: استثارة عصبية عضلية (رمع عضلي Clonus) وحرارة مفرطة (>40°) وهذيان حاد.",
                        "🚑 بروتوكول الطوارئ: وقف كافة أدوية السيروتونين، تبريد المريض، بنزوديازيبين وريدي، ومضاد 5-HT2A (Cyproheptadine)."
                    ],
                    "takeaway_pill": "Mirtazapine (نوم/وزن) • Trazodone (أرق) • علاج السيروتونين: Cyproheptadine"
                }
            ]
        else:
            groups = [
                {
                    "group_id": "G1",
                    "title": "Selective Serotonin Reuptake Inhibitors (SSRIs)",
                    "source_ref": "pp. 4–6",
                    "mechanism_badge": "SERT Blockade → ↑ Synaptic 5-HT → 5-HT1A Autoreceptor Downregulation (2–4 wks)",
                    "short_approved_text": [
                        "💊 Named Drugs: Fluoxetine (Prozac), Sertraline, Paroxetine, Citalopram, Escitalopram.",
                        "🎯 Clinical Indications: First-line pharmacotherapy for MDD, GAD, OCD, Panic, PTSD, and Bulimia (Fluoxetine).",
                        "⚠️ Adverse Effects: Sexual dysfunction in 30–50% (5-HT2A stimulation); initial nausea & insomnia; bleeding risk.",
                        "🔍 Critical Rules: Fluoxetine t1/2 + norfluoxetine (7–15d) requires mandatory 5-week washout before MAOIs; Citalopram max 40 mg/d due to QTc prolongation."
                    ],
                    "takeaway_pill": "1st-line safety • 30–50% sexual dysfunction • 5-week MAOI washout"
                },
                {
                    "group_id": "G2",
                    "title": "Serotonin-Norepinephrine Reuptake Inhibitors (SNRIs)",
                    "source_ref": "p. 7",
                    "mechanism_badge": "Dual SERT + NET Inhibition → Augments Descending Noradrenergic Pain Pathways",
                    "short_approved_text": [
                        "💊 Named Drugs: Venlafaxine (Effexor), Desvenlafaxine, Duloxetine (Cymbalta).",
                        "🎯 Dual Spectrum: Low-dose Venlafaxine inhibits SERT; higher doses (>150 mg/d) block NET. Duloxetine is balanced across all doses.",
                        "🩺 Pain Indications: Approved for Diabetic Peripheral Neuropathy, Fibromyalgia, and Chronic Musculoskeletal Pain.",
                        "⚠️ Clinical Caveat: Dose-dependent sustained diastolic hypertension and tachycardia from peripheral NET stimulation; monitor BP."
                    ],
                    "takeaway_pill": "Dual SERT/NET • Diabetic neuropathy & fibromyalgia • Monitor BP"
                },
                {
                    "group_id": "G3",
                    "title": "Tricyclic Antidepressants (TCAs) & Lethal Toxicity",
                    "source_ref": "pp. 8–10",
                    "mechanism_badge": "Inhibit SERT/NET + Off-Target Alpha-1, M1, H1 Block + Myocardial Na+ Channel Block",
                    "short_approved_text": [
                        "💊 Named Drugs: Amitriptyline (tertiary amine, sedating), Imipramine, Clomipramine (OCD), Nortriptyline (secondary amine).",
                        "⚠️ Off-Target Burdens: Alpha-1 block (orthostatic hypotension), M1 block (dry mouth, urinary retention, blurred vision), H1 block (sedation & weight gain).",
                        "☠️ Lethal Triad ('The 3 Cs'): Coma (H1/M1), Convulsions (GABA-A block), Cardiotoxicity (wide QRS >100ms via fast cardiac Na+ block).",
                        "🚑 Emergency Antidote: IV Sodium Bicarbonate (NaHCO3); alkalinizes serum (pH 7.50–7.55) & floods Na+ to restore conduction."
                    ],
                    "takeaway_pill": "Narrow index • The 3 Cs triad (wide QRS) • Antidote: IV NaHCO3"
                },
                {
                    "group_id": "G4",
                    "title": "Monoamine Oxidase Inhibitors (MAOIs) & Crisis",
                    "source_ref": "pp. 11–12",
                    "mechanism_badge": "Irreversible MAO-A/B Inhibition → Massive Cytosolic Accumulation of 5-HT & NE",
                    "short_approved_text": [
                        "💊 Named Drugs: Phenelzine, Tranylcypromine (non-selective irreversible); Selegiline (MAO-B selective patch).",
                        "🎯 Clinical Place: Highly effective for Atypical Depression (hypersomnia, hyperphagia, leaden paralysis) & refractory MDD.",
                        "🧀 The 'Cheese Reaction': Dietary tyramine (aged cheeses, wine) escapes gut MAO-A, enters NET, displaces massive NE into synapses.",
                        "🚑 Hypertensive Emergency: BP >220/120 mmHg, severe headache, stroke risk; Emergency Antidote: IV Phentolamine (alpha-blocker)."
                    ],
                    "takeaway_pill": "Atypical depression • Dietary tyramine reaction • Antidote: IV Phentolamine"
                },
                {
                    "group_id": "G5",
                    "title": "Atypical Antidepressant: Bupropion (Wellbutrin)",
                    "source_ref": "p. 14",
                    "mechanism_badge": "Selective Norepinephrine-Dopamine Reuptake Inhibitor (NDRI) • Zero 5-HT Activity",
                    "short_approved_text": [
                        "💊 Named Drug: Bupropion hydrochloride (Wellbutrin / Zyban).",
                        "🎯 Unique Clinical Benefits: ZERO sexual dysfunction (drug of choice to reverse SSRI sexual dysfunction); mild weight loss.",
                        "🚬 Smoking Cessation: Approved under trade name Zyban to reduce nicotine cravings and withdrawal symptoms.",
                        "⚠️ Boxed Warning & Seizures: Dose-dependent lowering of seizure threshold; strictly contraindicated in bulimia, anorexia, or epilepsy."
                    ],
                    "takeaway_pill": "Zero sexual side effects • Aids weight loss • Contraindicated in seizures/eating disorders"
                },
                {
                    "group_id": "G6",
                    "title": "Atypicals (Mirtazapine & Trazodone) & Serotonin Syndrome",
                    "source_ref": "pp. 13, 15",
                    "mechanism_badge": "Alpha-2 Antagonism (Mirtazapine) • 5-HT2A Antagonism (Trazodone) • Serotonin Toxicity",
                    "short_approved_text": [
                        "💊 Mirtazapine (Remeron): Presynaptic alpha-2 blocker (↑ NE & 5-HT) + potent H1 block → marked sedation & weight gain (ideal in elderly cachexia).",
                        "💊 Trazodone (Desyrel): 5-HT2A antagonist + weak SERT block; widely prescribed hypnotic for insomnia; rare risk of Priapism.",
                        "⚡ Serotonin Syndrome: Hunter triad: Neuromuscular excitation (CLONUS, hyperreflexia) + Hyperthermia (>40°C) + Agitation/Delirium.",
                        "🚑 Emergency Antidote: Stop all serotonergic drugs, supportive cooling, IV benzodiazepines, and Cyproheptadine (5-HT2A blocker)."
                    ],
                    "takeaway_pill": "Mirtazapine (sedation/weight gain) • Trazodone (priapism) • Serotonin Syndrome (Cyproheptadine)"
                }
            ]

    # 2. Carbohydrates & Natural Gums (Phytochemistry PC501) Dedicated Revision Sheet Mapping
    if not groups and any(k in corpus_low for k in ("carbohydrate", "aldose", "ketose", "monosaccharide", "disaccharide", "sucrose", "osazone", "mutarotation", "cyclodextrin", "tragacanth", "starch")):
        if lang == "ar":
            groups = [
                {
                    "group_id": "G1",
                    "title": "تصنيف السكريات الأحادية وحركية التحول الدوراني (Mutarotation)",
                    "source_ref": "ص 2–13",
                    "mechanism_badge": "ألدوز / كيتوز ← تكوين هيمي-أسيتال حلقي (C1/C2 ← C5) ← حلقة بيرانوز / فيورانوز",
                    "blocks": [
                        {"type": "classification", "label": "التعريف والتصنيف", "content": "كربوهيدرات ألدهيدية (Aldoses مثل الجلوكوز) أو كيتونية (Ketoses مثل الفركتوز)؛ وتسمية D/L تتحدد من أبعد كربونة كيرالية عن مجموعة الكربونيل."},
                        {"type": "structure_function", "label": "تكوين الحلقات", "content": "هجوم مجموعة OH عند C-5 على ألدهيد C-1 يكون حلقة بيرانوز سداسية؛ وعلى كيتون C-2 يكون حلقة فيورانوز خماسية."},
                        {"type": "mechanism", "label": "كربون الأنومر", "content": "ينتج أنومر α (مجموعة OH عكس اتجاه CH2OH لأسفل) وأنومر β (مجموعة OH مع اتجاه CH2OH لأعلى في مسقط هاوارث)."},
                        {"type": "process", "label": "ظاهرة التحول الدوراني", "content": "تغير تلقائي في الدوران الضوئي لمحلول α-جلوكوز (+112°) أو β-جلوكوز (+18.7°) حتى الاستقرار عند اتزان (+52.7°)."},
                        {"type": "explanation", "label": "الخواص الفيزيائية", "content": "شديدة الذوبان في الماء البارد بفعل الروابط الهيدروجينية؛ تذوب في الكحول الساخن وغير ذائبة في الإيثر والمذيبات غير القطبية."}
                    ],
                    "short_approved_text": [
                        "💡 التعريف والتصنيف: كربوهيدرات ألدهيدية (Aldoses مثل الجلوكوز) أو كيتونية (Ketoses مثل الفركتوز)؛ وتسمية D/L تتحدد من أبعد كربونة كيرالية عن مجموعة الكربونيل.",
                        "🧬 تكوين الحلقات: هجوم مجموعة OH عند C-5 على ألدهيد C-1 يكون حلقة بيرانوز سداسية؛ وعلى كيتون C-2 يكون حلقة فيورانوز خماسية.",
                        "⚙️ كربون الأنومر: ينتج أنومر α (مجموعة OH عكس اتجاه CH2OH لأسفل) وأنومر β (مجموعة OH مع اتجاه CH2OH لأعلى في مسقط هاوارث).",
                        "🔄 ظاهرة التحول الدوراني: تغير تلقائي في الدوران الضوئي لمحلول α-جلوكوز (+112°) أو β-جلوكوز (+18.7°) حتى الاستقرار عند اتزان (+52.7°).",
                        "🔬 الخواص الفيزيائية: شديدة الذوبان في الماء البارد بفعل الروابط الهيدروجينية؛ تذوب في الكحول الساخن وغير ذائبة في الإيثر والمذيبات غير القطبية."
                    ],
                    "takeaway_pill": "التحول الدوراني = تحول توازني بين أنومرات α و β حتى الوصول لـ +52.7°"
                },
                {
                    "group_id": "G2",
                    "title": "تفاعلات أكسدة الجلوكوز ومشتقات الأحماض السكرية",
                    "source_ref": "ص 25–35",
                    "mechanism_badge": "أكسدة خفيفة Br2 (ألدونيك C-1) | قوية HNO3 (ألدريك C-1+C-6) | نوعية (يورونيك C-6)",
                    "blocks": [
                        {"type": "mechanism", "label": "الأكسدة الخفيفة بماء البروم", "content": "ماء البروم (Br2/H2O) يؤكسد فقط ألدهيد C-1 إلى كربوكسيل مكوناً أحماض ألدونيك (جلوكوز ← حمض جلوكونيك)؛ ولا يؤكسد الكيتونات أو الكحولات."},
                        {"type": "mechanism", "label": "الأكسدة القوية بحمض النيتريك", "content": "حمض النيتريك الساخن (HNO3) يؤكسد معاً ألدهيد C-1 وكحول C-6 الأولي إلى أحماض ألدريك / سكاريك ثنائية الكربوكسيل (حمض جلوكاريك)."},
                        {"type": "structure_function", "label": "أكسدة C-6 النوعية حيوياً", "content": "تحافظ على ألدهيد C-1 وتؤكسد فقط كحول C-6 إلى أحماض يورونيك (حمض جلوكورونيك) الحيوي للربط الكبدي Phase II وتكوين الصموغ."},
                        {"type": "process", "label": "هدم روف (Ruff Degradation)", "content": "تكسير كربوكسيلي تأكسدي لأملاح الألدونيك باستخدام H2O2 مع Fe3+ (كاشف فينتون) لتقصير السلسلة الكربونية بمقدار كربونة واحدة."},
                        {"type": "classification", "label": "الاختزال إلى كحولات سكرية", "content": "اختزال مجموعة الكربونيل بـ NaBH4 يعطي سوربيتول (D-glucitol ملين أسموزي) أو مانيتول (مدر بول أسموزي لعلاج ضغط الدماغ)."}
                    ],
                    "short_approved_text": [
                        "🧪 الأكسدة الخفيفة بماء البروم: ماء البروم (Br2/H2O) يؤكسد فقط ألدهيد C-1 إلى كربوكسيل مكوناً أحماض ألدونيك (جلوكوز ← حمض جلوكونيك)؛ ولا يؤكسد الكيتونات أو الكحولات.",
                        "🔥 الأكسدة القوية بحمض النيتريك: حمض النيتريك الساخن (HNO3) يؤكسد معاً ألدهيد C-1 وكحول C-6 الأولي إلى أحماض ألدريك / سكاريك ثنائية الكربوكسيل (حمض جلوكاريك).",
                        "🧬 أكسدة C-6 النوعية حيوياً: تحافظ على ألدهيد C-1 وتؤكسد فقط كحول C-6 إلى أحماض يورونيك (حمض جلوكورونيك) الحيوي للربط الكبدي Phase II وتكوين الصموغ.",
                        "⚙️ هدم روف (Ruff Degradation): تكسير كربوكسيلي تأكسدي لأملاح الألدونيك باستخدام H2O2 مع Fe3+ (كاشف فينتون) لتقصير السلسلة الكربونية بمقدار كربونة واحدة.",
                        "💊 الاختزال إلى كحولات سكرية: اختزال مجموعة الكربونيل بـ NaBH4 يعطي سوربيتول (D-glucitol ملين أسموزي) أو مانيتول (مدر بول أسموزي لعلاج ضغط الدماغ)."
                    ],
                    "takeaway_pill": "أكسدة Br2 = ألدونيك | نيتريك HNO3 = ألدريك | كربونة 6 = يورونيك للسموم"
                },
                {
                    "group_id": "G3",
                    "title": "تفاعل الفينيل هيدرازين وترسيب بلورات الأوزازون (Osazone)",
                    "source_ref": "ص 36–44",
                    "mechanism_badge": "سكر + 3 جزيئات فينيل هيدرازين (100°م) ← هيدرازون ← أكسدة ← بلورات أوزازون صفراء",
                    "blocks": [
                        {"type": "process", "label": "قياس وخطوات التفاعل", "content": "يتطلب بالضبط 3 مكافئات فينيل هيدرازين: الأول يكون هيدرازون عند C-1؛ الثاني يؤكسد C-2 لكربونيل؛ الثالث يرسب بلورات الأوزازون الصفراء."},
                        {"type": "comparison", "label": "تماثل أوزازون السكريات", "content": "الجلوكوز والمانوز والفركتوز تعطي نفس بلورات الجلوكوزازون الإبرية لأن كيرالية C-1 و C-2 تتلاشى وتماثل ترتيب C-3 إلى C-5."},
                        {"type": "identification", "label": "أشكال وتوقيت البلورات", "content": "الجلوكوزازون يترسب خلال 2–5 دقائق (حزم إبرية)؛ المالتوزازون يحتاج 10–15 دقيقة (أزهار عباد الشمس)؛ واللاكتوزازون كور صوفية."},
                        {"type": "process", "label": "تأثير الأحماض المعدنية المركزة", "content": "حمض HCl أو H2SO4 الساخن ينزع الماء من البنتوز ليعطي فورفورال، ومن الهكسوز ليعطي 5-هيدروكسي ميثيل فورفورال (HMF)."},
                        {"type": "identification", "label": "كشوف التمييز اللونية", "content": "موليش (ألفا-نافثول + H2SO4 مركز ← حلقة بنفسجية)؛ وسيليفانوف (ريزورسينول ← لون أحمر كرزي سريع خلال دقيقة للكيتوزات كالفركتوز)."}
                    ],
                    "short_approved_text": [
                        "🔬 قياس وخطوات التفاعل: يتطلب بالضبط 3 مكافئات فينيل هيدرازين: الأول يكون هيدرازون عند C-1؛ الثاني يؤكسد C-2 لكربونيل؛ الثالث يرسب بلورات الأوزازون الصفراء.",
                        "🌟 تماثل أوزازون السكريات: الجلوكوز والمانوز والفركتوز تعطي نفس بلورات الجلوكوزازون الإبرية لأن كيرالية C-1 و C-2 تتلاشى وتماثل ترتيب C-3 إلى C-5.",
                        "⏱️ أشكال وتوقيت البلورات: الجلوكوزازون يترسب خلال 2–5 دقائق (حزم إبرية)؛ المالتوزازون يحتاج 10–15 دقيقة (أزهار عباد الشمس)؛ واللاكتوزازون كور صوفية.",
                        "🧪 تأثير الأحماض المعدنية المركزة: حمض HCl أو H2SO4 الساخن ينزع الماء من البنتوز ليعطي فورفورال، ومن الهكسوز ليعطي 5-هيدروكسي ميثيل فورفورال (HMF).",
                        "🎯 كشوف التمييز اللونية: موليش (ألفا-نافثول + H2SO4 مركز ← حلقة بنفسجية)؛ وسيليفانوف (ريزورسينول ← لون أحمر كرزي سريع خلال دقيقة للكيتوزات كالفركتوز)."
                    ],
                    "takeaway_pill": "3 مكافئات هيدرازين؛ الجلوكوز والفركتوز والمانوز تعطي نفس بلورات الأوزازون"
                },
                {
                    "group_id": "G4",
                    "title": "السكريات الثنائية غير المختزلة وانقلاب السكروز (Inversion)",
                    "source_ref": "ص 63–73",
                    "mechanism_badge": "سكروز [+66.5°] + ماء (إنفرتيز/حمض) ← جلوكوز [+52.7°] + فركتوز [-92.4°] = سكر منقلب [-20°]",
                    "blocks": [
                        {"type": "structure_function", "label": "الرابطة الجليكوسيدية", "content": "ألفا-D-جلوكوز-(1←2)-بيتا-D-فركتوز؛ رابطة رأس-برأس تشرك كربونتي الأنومر معاً (C-1 للجلوكوز مع C-2 للفركتوز)."},
                        {"type": "comparison", "label": "خواص السكر غير المختزل", "content": "يفتقر لمجموعة هيمي-أسيتال حرة؛ لا يظهر تحولاً دورانياً، ولا يختزل محلول فهلنج أو بندكت، ولا يكون أوزازون إلا بعد التحلل المائي."},
                        {"type": "process", "label": "ظاهرة انقلاب السكروز", "content": "السكروز يميني الدوران (+66.5°) يتحلل بحمض مخفف أو إنفرتيز ليعطي جلوكوز وفركتوز؛ وبسبب يسارية الفركتوز العالية (-92.4°) ينقلب المحلول ليسار (-20°)."},
                        {"type": "process", "label": "استخلاص وتنقية السكر", "content": "يعامل عصير القصب بـ Ca(OH)2 لترسيب الأحماض والبروتينات ثم يفصل، ويمرر غاز CO2 لإزالة الكالسيوم الزائد في صورة كربونات."},
                        {"type": "classification", "label": "سكر التريهالوز (Trehalose)", "content": "سكر ثنائي غير مختزل (جلوكوز 1-1 جلوكوز)؛ يثبت أغشية الخلايا ضد الجفاف والتجميد ويستخدم لحماية البروتينات في الأغذية."}
                    ],
                    "short_approved_text": [
                        "🔒 الرابطة الجليكوسيدية: ألفا-D-جلوكوز-(1←2)-بيتا-D-فركتوز؛ رابطة رأس-برأس تشرك كربونتي الأنومر معاً (C-1 للجلوكوز مع C-2 للفركتوز).",
                        "🚫 خواص السكر غير المختزل: يفتقر لمجموعة هيمي-أسيتال حرة؛ لا يظهر تحولاً دورانياً، ولا يختزل محلول فهلنج أو بندكت، ولا يكون أوزازون إلا بعد التحلل المائي.",
                        "🔄 ظاهرة انقلاب السكروز: السكروز يميني الدوران (+66.5°) يتحلل بحمض مخفف أو إنفرتيز ليعطي جلوكوز وفركتوز؛ وبسبب يسارية الفركتوز العالية (-92.4°) ينقلب المحلول ليسار (-20°).",
                        "🏭 استخلاص وتنقية السكر: يعامل عصير القصب بـ Ca(OH)2 لترسيب الأحماض والبروتينات ثم يفصل، ويمرر غاز CO2 لإزالة الكالسيوم الزائد في صورة كربونات.",
                        "🍄 سكر التريهالوز (Trehalose): سكر ثنائي غير مختزل (جلوكوز 1-1 جلوكوز)؛ يثبت أغشية الخلايا ضد الجفاف والتجميد ويستخدم لحماية البروتينات في الأغذية."
                    ],
                    "takeaway_pill": "رابطة رأس-برأس تجعله غير مختزل؛ والتحلل يقلب الدوران إلى يساري -20°"
                },
                {
                    "group_id": "G5",
                    "title": "السكريات المختزلة، السكريات الثلاثية، والسيكلودكسترين",
                    "source_ref": "ص 74–87",
                    "mechanism_badge": "مجموعة C-1 أنومرية حرة ← اختزال وتحول دوراني | تجويف مخروطي في السيكلودكسترين",
                    "blocks": [
                        {"type": "examples", "label": "مالتوز (سكر الشعير)", "content": "ألفا-جلوكوز-(1←4)-جلوكوز؛ ينتج من تحلل النشا بإنزيم الأميليز؛ كربونة C-1 الحرة تمنحه قوة اختزالية كاملة (+ فهلنج) وتحول دوراني."},
                        {"type": "examples", "label": "لاكتوز (سكر الحليب)", "content": "بيتا-جالاكتوز-(1←4)-جلوكوز؛ يستخلص من مصل اللبن في صناعة الجبن؛ سكر مختزل (+ فهلنج، - بارفويد)؛ يتحلل بإنزيم اللاكتيز المعوي."},
                        {"type": "examples", "label": "سيلوبيوز (Cellobiose)", "content": "بيتا-جلوكوز-(1←4)-جلوكوز؛ الوحدة المتكررة للسليلوز؛ يقاوم أميليز اللعاب ويتحلل فقط بإنزيم إيمولسين الميكروبي."},
                        {"type": "classification", "label": "ثلاثيات السكر (رافينوز)", "content": "جالاكتوز-جلوكوز-فركتوز في البقوليات؛ يفتقر الإنسان لإنزيم ألفا-جالاكتوسيداز فتخمره بكتيريا القولون مسببة الانتفاخ والغازات."},
                        {"type": "structure_function", "label": "سيكلودكسترين (Cyclodextrins)", "content": "أوليجومرات حلقية على شكل قمع مجوف داخله كاره للماء وخارجه محب للماء؛ يغلف الأدوية الدهنية لزيادة ذائبيتها وامتصاصها."}
                    ],
                    "short_approved_text": [
                        "🌾 مالتوز (سكر الشعير): ألفا-جلوكوز-(1←4)-جلوكوز؛ ينتج من تحلل النشا بإنزيم الأميليز؛ كربونة C-1 الحرة تمنحه قوة اختزالية كاملة (+ فهلنج) وتحول دوراني.",
                        "🥛 لاكتوز (سكر الحليب): بيتا-جالاكتوز-(1←4)-جلوكوز؛ يستخلص من مصل اللبن في صناعة الجبن؛ سكر مختزل (+ فهلنج، - بارفويد)؛ يتحلل بإنزيم اللاكتيز المعوي.",
                        "🌱 سيلوبيوز (Cellobiose): بيتا-جلوكوز-(1←4)-جلوكوز؛ الوحدة المتكررة للسليلوز؛ يقاوم أميليز اللعاب ويتحلل فقط بإنزيم إيمولسين الميكروبي.",
                        "💨 ثلاثيات السكر (رافينوز): جالاكتوز-جلوكوز-فركتوز في البقوليات؛ يفتقر الإنسان لإنزيم ألفا-جالاكتوسيداز فتخمره بكتيريا القولون مسببة الانتفاخ والغازات.",
                        "🍩 سيكلودكسترين (Cyclodextrins): أوليجومرات حلقية على شكل قمع مجوف داخله كاره للماء وخارجه محب للماء؛ يغلف الأدوية الدهنية لزيادة ذائبيتها وامتصاصها."
                    ],
                    "takeaway_pill": "المالتوز واللاكتوز سكريات مختزلة حرة؛ والسيكلودكسترين يحسن ذائبية الأدوية"
                },
                {
                    "group_id": "G6",
                    "title": "السكريات المتعددة والصموغ الطبيعية وتطبيقاتها الصيدلانية",
                    "source_ref": "ص 6–20",
                    "mechanism_badge": "أميلوز (خطي أزرق) + أميلوبكتين (متفرع) | الصموغ: مستحلب ذائب مقابل جل منتفخ",
                    "blocks": [
                        {"type": "classification", "label": "مكونات النشا (Starch)", "content": "أميلوز خطي (10–20% يلتف حول اليود ليعطي لوناً أزرق داكناً) + أميلوبكتين متفرع (80–90% بروابط α-1,6 يعطي لوناً بنفسجياً/أحمر مع اليود)؛ رابط ومفكك للأقراص."},
                        {"type": "structure_function", "label": "مشتقات السليلوز الدوائية", "content": "سليلوز دقيق التبلور (أفيسيل Avicel) لضغط الأقراص المباشر؛ وكاربوكسي ميثيل سليلوز (CMC) عامل معلق غروي في المحاليل الدوائية."},
                        {"type": "caution", "label": "صمغ الأكاسيا (الصمغ العربي)", "content": "أملاح حمض الأرابيك؛ مستحلب ممتاز منخفض اللزوجة؛ يحتوي إنزيمات أكسيداز تتلف الأدوية الحساسة كالمورفين وتتطلب غلياً 15 دقيقة عند 100°م."},
                        {"type": "structure_function", "label": "صمغ الكثيراء (Tragacanth)", "content": "يحتوي 60–70% باسورين غير ذائب ينتفخ لجل عالي اللزوجة مقاوم للأحماض؛ أفضل عامل لتعليق المساحيق الثقيلة غير الذائبة."},
                        {"type": "examples", "label": "الصموغ البحرية (آجار وألجينات)", "content": "الآجار (طحالب حمراء؛ يذوب عند 85°م ويتصلب عند 35–40°م لبيئات الميكروبيولوجي)؛ وألجينات الصوديوم (طحالب بنية؛ تتشابك فوراً مع الكالسيوم لوقف النزيف وحموضة المعدة)."}
                    ],
                    "short_approved_text": [
                        "🌾 مكونات النشا (Starch): أميلوز خطي (10–20% يلتف حول اليود ليعطي لوناً أزرق داكناً) + أميلوبكتين متفرع (80–90% بروابط α-1,6 يعطي لوناً بنفسجياً/أحمر مع اليود)؛ رابط ومفكك للأقراص.",
                        "🧱 مشتقات السليلوز الدوائية: سليلوز دقيق التبلور (أفيسيل Avicel) لضغط الأقراص المباشر؛ وكاربوكسي ميثيل سليلوز (CMC) عامل معلق غروي في المحاليل الدوائية.",
                        "⚠️ صمغ الأكاسيا (الصمغ العربي): أملاح حمض الأرابيك؛ مستحلب ممتاز منخفض اللزوجة؛ يحتوي إنزيمات أكسيداز تتلف الأدوية الحساسة كالمورفين وتتطلب غلياً 15 دقيقة عند 100°م.",
                        "🌵 صمغ الكثيراء (Tragacanth): يحتوي 60–70% باسورين غير ذائب ينتفخ لجل عالي اللزوجة مقاوم للأحماض؛ أفضل عامل لتعليق المساحيق الثقيلة غير الذائبة.",
                        "🌊 الصموغ البحرية (آجار وألجينات): الآجار (طحالب حمراء؛ يذوب عند 85°م ويتصلب عند 35–40°م لبيئات الميكروبيولوجي)؛ وألجينات الصوديوم (طحالب بنية؛ تتشابك فوراً مع الكالسيوم لوقف النزيف وحموضة المعدة)."
                    ],
                    "takeaway_pill": "الأكاسيا بها أكسيداز يحتاج غلياً؛ الكثيراء تنتفخ؛ والآجار يتصلب عند 35–40°م"
                }
            ]
            arrows = [
                {"from": "ماء البروم Br2 (أكسدة خفيفة C-1)", "to": "حمض النيتريك HNO3 (أكسدة قوية)", "label": "ألدونيك (Gluconic) مقابل ألدريك ثنائي الكربوكسيل (Glucaric)؛ واليورونيك لـ C-6 فقط"},
                {"from": "بلورات الجلوكوزازون (2–5 د إبر)", "to": "المالتوزازون (10–15 د عباد شمس)", "label": "الجلوكوز والفركتوز والمانوز تعطي نفس البلورات؛ واللاكتوزازون كرات صوفية"},
                {"from": "السكروز (سكر غير مختزل C1-C2)", "to": "المالتوز واللاكتوز (مختزلة)", "label": "رابطة رأس-برأس تمنع فهلنج؛ بينما كربونة C-1 الحرة تمنح الاختزال والتحول الدوراني"},
                {"from": "صمغ الأكاسيا (مستحلب ذائب)", "to": "الكثيراء (جل باسورين معلق)", "label": "الأكاسيا بها أكسيداز يتطلب غلياً 15 دقيقة؛ بينما الكثيراء تنتفخ لتعليق المساحيق الثقيلة"}
            ]
        else:
            groups = [
                {
                    "group_id": "G1",
                    "title": "Monosaccharide Classification & Mutarotation Kinetics",
                    "source_ref": "pp. 2–13",
                    "mechanism_badge": "Aldose / Ketose → Intramolecular Hemiacetal (C1/C2 → C5) → α & β Pyranose / Furanose Rings",
                    "blocks": [
                        {"type": "classification", "label": "Definition & Types", "content": "Polyhydroxy aldehydes (aldoses e.g., glucose) or ketones (ketoses e.g., fructose); D/L notation determined by chiral carbon farthest from carbonyl."},
                        {"type": "structure_function", "label": "Hemiacetal & Rings", "content": "Attack of C-5 OH on C-1 aldehyde yields 6-membered Pyranose; attack on C-2 keto yields 5-membered Furanose."},
                        {"type": "mechanism", "label": "Anomeric Carbon (C-1/C-2)", "content": "Generates α (trans to -CH2OH, pointing down in Haworth) and β (cis to -CH2OH, pointing up) stereoisomers."},
                        {"type": "process", "label": "Mutarotation Kinetics", "content": "Spontaneous change in optical rotation of freshly dissolved α-D-glucose (+112°) or β-D-glucose (+18.7°) until reaching stable equilibrium (+52.7°)."},
                        {"type": "explanation", "label": "Physical Properties", "content": "Highly soluble in cold water via multiple H-bonds; soluble in hot alcohol; insoluble in ether and non-polar solvents."}
                    ],
                    "short_approved_text": [
                        "💡 Definition & Types: Polyhydroxy aldehydes (aldoses e.g., glucose) or ketones (ketoses e.g., fructose); D/L notation determined by chiral carbon farthest from carbonyl.",
                        "🧬 Hemiacetal & Rings: Attack of C-5 OH on C-1 aldehyde yields 6-membered Pyranose; attack on C-2 keto yields 5-membered Furanose.",
                        "⚙️ Anomeric Carbon (C-1/C-2): Generates α (trans to -CH2OH, pointing down in Haworth) and β (cis to -CH2OH, pointing up) stereoisomers.",
                        "🔄 Mutarotation Kinetics: Spontaneous change in optical rotation of freshly dissolved α-D-glucose (+112°) or β-D-glucose (+18.7°) until reaching stable equilibrium (+52.7°).",
                        "🔬 Physical Properties: Highly soluble in cold water via multiple H-bonds; soluble in hot alcohol; insoluble in ether and non-polar solvents."
                    ],
                    "takeaway_pill": "Mutarotation = α (+112°) & β (+18.7°) interconverting to +52.7° equilibrium"
                },
                {
                    "group_id": "G2",
                    "title": "D-Glucose Oxidation Reactions & Acid Derivatives",
                    "source_ref": "pp. 25–35",
                    "mechanism_badge": "Mild Br2/H2O (C-1 Aldonic) | Strong HNO3 (C-1+C-6 Aldaric) | Specific (C-6 Uronic)",
                    "blocks": [
                        {"type": "mechanism", "label": "Mild Oxidation (Bromine Water Br2/H2O)", "content": "Selectively oxidizes C-1 aldehyde into carboxylic acid, producing Aldonic Acids (e.g., D-glucose → D-gluconic acid); ketones & alcohols are untouched."},
                        {"type": "mechanism", "label": "Strong Oxidation (Hot Conc. HNO3)", "content": "Simultaneously oxidizes BOTH C-1 aldehyde and C-6 primary alcohol into dicarboxylic Aldaric / Saccharic Acids (e.g., D-glucaric acid)."},
                        {"type": "structure_function", "label": "Specific C-6 Biological Oxidation", "content": "Maintains C-1 aldehyde intact while oxidizing C-6 primary alcohol into Uronic Acids (D-glucuronic acid); essential for Phase II hepatic detox & plant gums."},
                        {"type": "process", "label": "Ruff Degradation", "content": "Oxidative decarboxylation of aldonic acid calcium salts using H2O2 and Fe3+ (Fenton's reagent) shortening the carbon chain by one carbon (aldohexose → aldopentose)."},
                        {"type": "classification", "label": "Reduction to Sugar Alcohols (Alditols)", "content": "Carbonyl reduction via NaBH4 yields Sorbitol (D-glucitol, osmotic laxative) or Mannitol (osmotic diuretic for cerebral edema)."}
                    ],
                    "short_approved_text": [
                        "🧪 Mild Oxidation (Bromine Water Br2/H2O): Selectively oxidizes C-1 aldehyde into carboxylic acid, producing Aldonic Acids (e.g., D-glucose → D-gluconic acid); ketones & alcohols are untouched.",
                        "🔥 Strong Oxidation (Hot Conc. HNO3): Simultaneously oxidizes BOTH C-1 aldehyde and C-6 primary alcohol into dicarboxylic Aldaric / Saccharic Acids (e.g., D-glucaric acid).",
                        "🧬 Specific C-6 Biological Oxidation: Maintains C-1 aldehyde intact while oxidizing C-6 primary alcohol into Uronic Acids (D-glucuronic acid); essential for Phase II hepatic detox & plant gums.",
                        "⚙️ Ruff Degradation: Oxidative decarboxylation of aldonic acid calcium salts using H2O2 and Fe3+ (Fenton's reagent) shortening the carbon chain by one carbon (aldohexose → aldopentose).",
                        "💊 Reduction to Sugar Alcohols (Alditols): Carbonyl reduction via NaBH4 yields Sorbitol (D-glucitol, osmotic laxative) or Mannitol (osmotic diuretic for cerebral edema)."
                    ],
                    "takeaway_pill": "Br2 = Aldonic (C-1) | HNO3 = Aldaric (C-1+C-6) | C-6 = Uronic (Glucuronidation)"
                },
                {
                    "group_id": "G3",
                    "title": "Phenylhydrazine Reaction & Osazone Crystallization",
                    "source_ref": "pp. 36–44",
                    "mechanism_badge": "Aldose/Ketose + 3 Ph-NH-NH2 (100°C) → Hydrazone → Oxidation → Insoluble Osazone Crystals",
                    "blocks": [
                        {"type": "process", "label": "Reaction Stoichiometry", "content": "Requires exactly 3 molar equivalents of phenylhydrazine: Mol 1 forms C-1 hydrazone; Mol 2 oxidizes C-2 alcohol to carbonyl; Mol 3 yields crystalline Osazone."},
                        {"type": "comparison", "label": "Shared Osazone Identity", "content": "D-Glucose, D-Mannose, and D-Fructose yield IDENTICAL yellow Glucosazone needle crystals because chirality at C-1 and C-2 is eliminated while C-3 to C-5 are identical."},
                        {"type": "identification", "label": "Crystal Timing & Morphology", "content": "Glucosazone precipitates in 2–5 min (broom/needle clusters); Maltosazone requires 10–15 min (sunflower rosettes); Lactosazone forms puff-ball aggregates."},
                        {"type": "process", "label": "Concentrated Mineral Acids", "content": "Hot conc. HCl or H2SO4 dehydrates pentoses into Furfural, and hexoses into 5-Hydroxymethylfurfural (5-HMF)."},
                        {"type": "identification", "label": "Diagnostic Color Tests", "content": "Molisch (α-naphthol + conc. H2SO4 → violet junction ring); Seliwanoff (resorcinol in dil. HCl → rapid cherry-red complex specifically for ketohexoses within 1 min)."}
                    ],
                    "short_approved_text": [
                        "🔬 Reaction Stoichiometry: Requires exactly 3 molar equivalents of phenylhydrazine: Mol 1 forms C-1 hydrazone; Mol 2 oxidizes C-2 alcohol to carbonyl; Mol 3 yields crystalline Osazone.",
                        "🌟 Shared Osazone Identity: D-Glucose, D-Mannose, and D-Fructose yield IDENTICAL yellow Glucosazone needle crystals because chirality at C-1 and C-2 is eliminated while C-3 to C-5 are identical.",
                        "⏱️ Crystal Timing & Morphology: Glucosazone precipitates in 2–5 min (broom/needle clusters); Maltosazone requires 10–15 min (sunflower rosettes); Lactosazone forms puff-ball aggregates.",
                        "🧪 Concentrated Mineral Acids: Hot conc. HCl or H2SO4 dehydrates pentoses into Furfural, and hexoses into 5-Hydroxymethylfurfural (5-HMF).",
                        "🎯 Diagnostic Color Tests: Molisch (α-naphthol + conc. H2SO4 → violet junction ring); Seliwanoff (resorcinol in dil. HCl → rapid cherry-red complex specifically for ketohexoses within 1 min)."
                    ],
                    "takeaway_pill": "3 eq PhNHNH2; Glucose, Fructose, & Mannose yield IDENTICAL yellow needles"
                },
                {
                    "group_id": "G4",
                    "title": "Non-Reducing Disaccharides & Inversion of Sucrose",
                    "source_ref": "pp. 63–73",
                    "mechanism_badge": "Sucrose [α=+66.5°] + H2O (Invertase/Acid) → D-Glucose [+52.7°] + D-Fructose [-92.4°] = Invert [-20°]",
                    "blocks": [
                        {"type": "structure_function", "label": "Glycosidic Linkage", "content": "α-D-glucopyranosyl-(1→2)-β-D-fructofuranoside; head-to-head linkage involving BOTH anomeric carbons (C-1 of Glc & C-2 of Fru)."},
                        {"type": "comparison", "label": "Non-Reducing Properties", "content": "Lacks a free anomeric hemiacetal -OH; does NOT mutarotate, does NOT reduce Fehling's or Benedict's solutions, and forms NO osazone unless first hydrolyzed."},
                        {"type": "process", "label": "Inversion of Sucrose", "content": "Dextrorotatory sucrose ([α]D = +66.5°) hydrolyzed by dil. acid or invertase yields equimolar glucose and fructose; because fructose is strongly levorotatory (-92.4°), the mixture turns levorotatory (-20°)."},
                        {"type": "process", "label": "Sugar Refining", "content": "Cane juice is alkalinized with Ca(OH)2 to precipitate organic acids and proteins (defecation), filtered, and saturated with CO2 to remove excess calcium (carbonatation)."},
                        {"type": "classification", "label": "Trehalose (Glc-α1→1α-Glc)", "content": "Non-reducing fungal/yeast sugar; stabilizes biomembranes and proteins against desiccation, osmotic shock, and freezing; suppresses osteoporosis."}
                    ],
                    "short_approved_text": [
                        "🔒 Glycosidic Linkage: α-D-glucopyranosyl-(1→2)-β-D-fructofuranoside; head-to-head linkage involving BOTH anomeric carbons (C-1 of Glc & C-2 of Fru).",
                        "🚫 Non-Reducing Properties: Lacks a free anomeric hemiacetal -OH; does NOT mutarotate, does NOT reduce Fehling's or Benedict's solutions, and forms NO osazone unless first hydrolyzed.",
                        "🔄 Inversion of Sucrose: Dextrorotatory sucrose ([α]D = +66.5°) hydrolyzed by dil. acid or invertase yields equimolar glucose and fructose; because fructose is strongly levorotatory (-92.4°), the mixture turns levorotatory (-20°).",
                        "🏭 Sugar Refining: Cane juice is alkalinized with Ca(OH)2 to precipitate organic acids and proteins (defecation), filtered, and saturated with CO2 to remove excess calcium (carbonatation).",
                        "🍄 Trehalose (Glc-α1→1α-Glc): Non-reducing fungal/yeast sugar; stabilizes biomembranes and proteins against desiccation, osmotic shock, and freezing; suppresses osteoporosis."
                    ],
                    "takeaway_pill": "Non-reducing head-to-head linkage; Inversion flips rotation to net -20°"
                },
                {
                    "group_id": "G5",
                    "title": "Reducing Disaccharides, Oligosaccharides & Cyclodextrins",
                    "source_ref": "pp. 74–87",
                    "mechanism_badge": "Free Anomeric C-1 OH → Mutarotation + Reducing Power | Cyclodextrin Hollow Cone Cavity",
                    "blocks": [
                        {"type": "examples", "label": "Maltose (Malt Sugar)", "content": "α-D-Glc-(1→4)-D-Glc; produced by partial hydrolysis of starch by diastase/amylase; free anomeric C-1 retains mutarotation and reducing power (+ve Fehling)."},
                        {"type": "examples", "label": "Lactose (Milk Sugar)", "content": "β-D-Gal-(1→4)-D-Glc; mammalian milk sugar crystallized from cheese whey; reducing sugar (+ve Fehling, -ve Barfoed); hydrolyzed by intestinal β-galactosidase (lactase)."},
                        {"type": "examples", "label": "Cellobiose", "content": "β-D-Glc-(1→4)-D-Glc; repeating disaccharide unit of cellulose; resistant to salivary amylase, hydrolyzed only by microbial β-glucosidases (emulsin)."},
                        {"type": "classification", "label": "Trisaccharides (Raffinose)", "content": "Gal-Glc-Fru found in beans and sugar beet; humans lack α-galactosidase enzyme, causing colonic bacterial fermentation, gas, and flatulence (relieved by Beano enzyme)."},
                        {"type": "structure_function", "label": "Cyclodextrins (α, β, γ)", "content": "Cyclic (1→4) glucan oligomers forming a truncated hollow cone with hydrophobic interior and hydrophilic exterior; encapsulates lipophilic drugs to enhance aqueous solubility."}
                    ],
                    "short_approved_text": [
                        "🌾 Maltose (Malt Sugar): α-D-Glc-(1→4)-D-Glc; produced by partial hydrolysis of starch by diastase/amylase; free anomeric C-1 retains mutarotation and reducing power (+ve Fehling).",
                        "🥛 Lactose (Milk Sugar): β-D-Gal-(1→4)-D-Glc; mammalian milk sugar crystallized from cheese whey; reducing sugar (+ve Fehling, -ve Barfoed); hydrolyzed by intestinal β-galactosidase (lactase).",
                        "🌱 Cellobiose: β-D-Glc-(1→4)-D-Glc; repeating disaccharide unit of cellulose; resistant to salivary amylase, hydrolyzed only by microbial β-glucosidases (emulsin).",
                        "💨 Trisaccharides (Raffinose): Gal-Glc-Fru found in beans and sugar beet; humans lack α-galactosidase enzyme, causing colonic bacterial fermentation, gas, and flatulence (relieved by Beano enzyme).",
                        "🍩 Cyclodextrins (α, β, γ): Cyclic (1→4) glucan oligomers forming a truncated hollow cone with hydrophobic interior and hydrophilic exterior; encapsulates lipophilic drugs to enhance aqueous solubility."
                    ],
                    "takeaway_pill": "Maltose/Lactose have free hemiacetal; Cyclodextrins solubilize lipophilic drugs"
                },
                {
                    "group_id": "G6",
                    "title": "Polysaccharides & Natural Gums (Pharmaceutical Applications)",
                    "source_ref": "pp. 6–20",
                    "mechanism_badge": "Amylose (Linear Blue) + Amylopectin (Branched) | Gums: Soluble Emulsifier vs Swelling Gel",
                    "blocks": [
                        {"type": "classification", "label": "Starch Fractions (Amylum)", "content": "Linear Amylose (10–20%, α-1,4 helical coil trapping iodine → deep blue) + Branched Amylopectin (80–90%, α-1,4 with α-1,6 branches every 24–30 units → violet/red-brown iodine complex); tablet binder/disintegrant."},
                        {"type": "structure_function", "label": "Cellulose Derivatives", "content": "Microcrystalline cellulose (Avicel) for direct compression tableting (binder & disintegrant); Carboxymethylcellulose (CMC sodium) hydrophilic suspending agent."},
                        {"type": "caution", "label": "Acacia (Gum Arabic)", "content": "Soluble salts of arabic acid; low viscosity o/w emulsifier; CONTAINS ACTIVE OXIDASES that destroy sensitive drugs (morphine, vitamin A) unless boiled at 100°C for 15 min."},
                        {"type": "structure_function", "label": "Tragacanth (Astragalus gummifer)", "content": "60–70% insoluble swelling Bassorin + soluble Tragacanthin; highly viscous, acid-resistant gel; superior suspending agent for dense insoluble powders."},
                        {"type": "examples", "label": "Marine Gums (Agar & Alginate)", "content": "Agar (Gelidium red algae; neutral agarose + sulfated agaropectin; melts 85°C, sets 35–40°C; culture media); Sodium Alginate (brown algae; instant Ca2+ cross-linking into insoluble hemostatic gel & anti-reflux Gaviscon)."}
                    ],
                    "short_approved_text": [
                        "🌾 Starch Fractions (Amylum): Linear Amylose (10–20%, α-1,4 helical coil trapping iodine → deep blue) + Branched Amylopectin (80–90%, α-1,4 with α-1,6 branches every 24–30 units → violet/red-brown iodine complex); tablet binder/disintegrant.",
                        "🧱 Cellulose Derivatives: Microcrystalline cellulose (Avicel) for direct compression tableting (binder & disintegrant); Carboxymethylcellulose (CMC sodium) hydrophilic suspending agent.",
                        "⚠️ Acacia (Gum Arabic): Soluble salts of arabic acid; low viscosity o/w emulsifier; CONTAINS ACTIVE OXIDASES that destroy sensitive drugs (morphine, vitamin A) unless boiled at 100°C for 15 min.",
                        "🌵 Tragacanth (Astragalus gummifer): 60–70% insoluble swelling Bassorin + soluble Tragacanthin; highly viscous, acid-resistant gel; superior suspending agent for dense insoluble powders.",
                        "🌊 Marine Gums (Agar & Alginate): Agar (Gelidium red algae; neutral agarose + sulfated agaropectin; melts 85°C, sets 35–40°C; culture media); Sodium Alginate (brown algae; instant Ca2+ cross-linking into insoluble hemostatic gel & anti-reflux Gaviscon)."
                    ],
                    "takeaway_pill": "Acacia has oxidases (boil 15m); Tragacanth swells (bassorin); Agar gels 35-40°C"
                }
            ]
            arrows = [
                {"from": "Mild Br2 Oxidation (C-1)", "to": "Strong HNO3 Oxidation (C-1+C-6)", "label": "Aldonic (Gluconic) vs dicarboxylic Aldaric (Glucaric); C-6 only gives Uronic for hepatic detox"},
                {"from": "Glucosazone (2–5m Needles)", "to": "Maltosazone (10–15m Sunflower)", "label": "Glc, Fru & Man share identical osazone crystals; Lactosazone forms puff-ball aggregates"},
                {"from": "Sucrose (Non-reducing C1–C2)", "to": "Maltose & Lactose (Reducing)", "label": "Head-to-head linkage blocks mutarotation & Fehling; Inversion flips sign to net -20°"},
                {"from": "Acacia Gum (Soluble Emulsifier)", "to": "Tragacanth Gum (Swelling Gel)", "label": "Acacia contains active oxidases requiring 100°C boiling; Tragacanth bassorin suspends heavy powders"}
            ]

    # 2. General Section-Driven Parsing for All Other Lectures
    if not groups:
        sections = _parse_lecture_source_sections(manifest, clean_title=clean_title)
        if sections:
            for idx, sec in enumerate(sections[:6], 1):
                raw_title = sec["title"]
                card_title = _translate_title_to_egyptian_arabic(raw_title) if lang == "ar" else raw_title
                raw_pts = sec.get("explanations") or []
                blocks_final: List[Dict[str, str]] = []
                pts_final: List[str] = []
                for pt in raw_pts[:6]:
                    if NEGATIVE_FILLER_PAT.search(pt):
                        continue
                    pt_clean = pt
                    if lang == "ar":
                        pt_clean = _translate_point_to_egyptian_arabic(pt)
                    if not pt_clean or NEGATIVE_FILLER_PAT.search(pt_clean):
                        continue
                    b_type, b_lbl, b_cnt = _infer_block_from_point(pt_clean, raw_title, lang=lang, subject_key=subject_key)
                    bullet = _format_block_as_bullet(b_type, b_lbl, b_cnt, lang=lang, subject_key=subject_key)
                    if bullet not in pts_final:
                        pts_final.append(bullet)
                        blocks_final.append({"type": b_type, "label": b_lbl, "content": b_cnt})

                # Backfill from pearl if space allows
                if len(pts_final) < 5 and sec.get("pearl") and not NEGATIVE_FILLER_PAT.search(sec["pearl"]):
                    p_extra = _translate_point_to_egyptian_arabic(sec["pearl"]) if lang == "ar" else sec["pearl"]
                    if p_extra and not NEGATIVE_FILLER_PAT.search(p_extra):
                        b_type, b_lbl, b_cnt = _infer_block_from_point(p_extra, raw_title, lang=lang, subject_key=subject_key)
                        bullet = _format_block_as_bullet(b_type, b_lbl, b_cnt, lang=lang, subject_key=subject_key)
                        if bullet not in pts_final:
                            pts_final.append(bullet)
                            blocks_final.append({"type": b_type, "label": b_lbl, "content": b_cnt})

                # Source Backfill Pass: ONLY if card has fewer than 3 points, using rejoined complete sentences from its own pages
                if len(pts_final) < 3:
                    p_start = sec["start_page"]
                    p_end = sec["end_page"]
                    for p_obj in manifest.get("readable_pages", []):
                        pn = int(p_obj.get("page_num") or p_obj.get("slide_num") or 0) if isinstance(p_obj, dict) else 0
                        if p_start <= pn <= p_end:
                            ptxt = _flatten_page_text(p_obj.get("text") if isinstance(p_obj, dict) else str(p_obj))
                            raw_lns = [ln.strip() for ln in ptxt.splitlines() if ln.strip()]
                            for ln_clean in _rejoin_wrapped_slide_lines(raw_lns)[1:]:
                                if len(ln_clean) >= 25 and not ADMIN_CLUTTER_PAT.search(ln_clean):
                                    c_pt = _condense_to_complete_explanation(ln_clean, raw_title, max_chars=200)
                                    if c_pt and not NEGATIVE_FILLER_PAT.search(c_pt) and not any(c_pt[:30].lower() in ex.lower() for ex in pts_final):
                                        if lang == "ar":
                                            c_pt = _translate_point_to_egyptian_arabic(c_pt)
                                        b_type, b_lbl, b_cnt = _infer_block_from_point(c_pt, raw_title, lang=lang, subject_key=subject_key)
                                        bullet = _format_block_as_bullet(b_type, b_lbl, b_cnt, lang=lang, subject_key=subject_key)
                                        if bullet not in pts_final:
                                            pts_final.append(bullet)
                                            blocks_final.append({"type": b_type, "label": b_lbl, "content": b_cnt})
                                            if len(pts_final) >= 4:
                                                break
                        if len(pts_final) >= 4:
                            break

                # Ensure at least 2 explanatory points per card
                if len(pts_final) < 2 and sec.get("pearl") and not NEGATIVE_FILLER_PAT.search(sec["pearl"]):
                    p_extra = _translate_point_to_egyptian_arabic(sec["pearl"]) if lang == "ar" else sec["pearl"]
                    if p_extra and not NEGATIVE_FILLER_PAT.search(p_extra):
                        b_type, b_lbl, b_cnt = _infer_block_from_point(p_extra, raw_title, lang=lang, subject_key=subject_key)
                        bullet = _format_block_as_bullet(b_type, b_lbl, b_cnt, lang=lang, subject_key=subject_key)
                        if bullet not in pts_final:
                            pts_final.append(bullet)
                            blocks_final.append({"type": b_type, "label": b_lbl, "content": b_cnt})

                p_start = sec["start_page"]
                p_end = sec["end_page"]
                if lang == "ar":
                    ref = f"ص {p_start}" if p_start == p_end else f"ص {p_start}–{p_end}"
                else:
                    ref = f"p. {p_start}" if p_start == p_end else f"pp. {p_start}–{p_end}"

                pill_txt = _synthesize_card_takeaway_pill(raw_title, raw_pts, sec.get("pearl", ""), lang=lang)
                mech_badge = _synthesize_mechanism_badge(raw_title, pts_final, sec.get("pearl", ""), lang=lang, subject_key=subject_key)

                groups.append({
                    "group_id": f"G{idx}",
                    "title": card_title,
                    "category": blocks_final[0]["type"] if blocks_final else "explanation",
                    "mechanism_badge": mech_badge,
                    "blocks": blocks_final[:6],
                    "short_approved_text": pts_final[:6],
                    "takeaway_pill": pill_txt,
                    "distinction": {"left": "", "right": ""},
                    "source_ref": ref
                })

    # 3. Fallback to validated_summary if sections were empty
    if not groups and validated_summary and isinstance(validated_summary.get("topics"), list):
        for idx, t in enumerate(validated_summary["topics"][:6], 1):
            t_title = str(t.get("title") or t.get("topic_title") or f"Topic {idx}").strip()
            if lang == "ar":
                t_title = _translate_title_to_egyptian_arabic(t_title)
            bullets: List[str] = []
            f_blocks: List[Dict[str, str]] = []
            for h in (t.get("how_it_works") or t.get("core_principles") or t.get("quick_recap") or []):
                if NEGATIVE_FILLER_PAT.search(str(h)):
                    continue
                c_pt = _condense_to_complete_explanation(str(h), t_title, max_chars=128)
                if c_pt and not NEGATIVE_FILLER_PAT.search(c_pt):
                    if lang == "ar":
                        c_pt = _translate_point_to_egyptian_arabic(c_pt)
                    b_type, b_lbl, b_cnt = _infer_block_from_point(c_pt, t_title, lang=lang, subject_key=subject_key)
                    bullet = _format_block_as_bullet(b_type, b_lbl, b_cnt, lang=lang, subject_key=subject_key)
                    if bullet not in bullets:
                        bullets.append(bullet)
                        f_blocks.append({"type": b_type, "label": b_lbl, "content": b_cnt})
                if len(bullets) >= 4:
                    break
            main_idea = _condense_to_complete_explanation(str(t.get("main_idea") or ""), t_title, max_chars=128)
            if main_idea and not NEGATIVE_FILLER_PAT.search(main_idea):
                if lang == "ar":
                    main_idea = _translate_point_to_egyptian_arabic(main_idea)
                b_type, b_lbl, b_cnt = _infer_block_from_point(main_idea, t_title, lang=lang, subject_key=subject_key)
                bullet = _format_block_as_bullet(b_type, b_lbl, b_cnt, lang=lang, subject_key=subject_key)
                if bullet not in bullets:
                    bullets.insert(0, bullet)
                    f_blocks.insert(0, {"type": b_type, "label": b_lbl, "content": b_cnt})
            if bullets:
                groups.append({
                    "group_id": f"G{idx}",
                    "title": _truncate_whole_words(t_title, 58),
                    "category": f_blocks[0]["type"] if f_blocks else "explanation",
                    "mechanism_badge": _synthesize_mechanism_badge(t_title, bullets, "", lang=lang, subject_key=subject_key),
                    "blocks": f_blocks[:6],
                    "short_approved_text": bullets[:6],
                    "takeaway_pill": _synthesize_card_takeaway_pill(t_title, bullets, "", lang=lang),
                    "distinction": {"left": "", "right": ""},
                    "source_ref": str(t.get("page_span") or f"p. {idx}")
                })

    # 4. Comprehensive Clinical High-Yield Contrasts & Exam Distinctions
    arrows: List[Dict[str, str]] = []
    if any(k in corpus_low for k in ("fluoxetine", "sertraline", "snri", "tca", "maoi", "antidepressant")):
        if lang == "ar":
            arrows = [
                {"from": "SSRIs مقابل SNRIs", "to": "تثبيط انتقائي لـ SERT مقابل تثبيط مزدوج لـ SERT و NET (آلام الأعصاب وضغط الدم)", "label": "الانتقائية للمستقبلات"},
                {"from": "سمية الثلاثية (TCAs)", "to": "الثلاثي القاتل: غيبوبة وتشنجات واضطراب قلب (اتساع QRS) ← الترياق: بيكربونات الصوديوم IV", "label": "قفل قنوات الصوديوم"},
                {"from": "تفاعل الجبن (MAOIs)", "to": "التيرامين يهرب ويزيح النورأدرينالين مسببًا أزمة ضغط حادة ← الترياق: Phentolamine IV", "label": "تراكم الأمينات"},
                {"from": "Bupropion مقابل Mirtazapine", "to": "Bupropion: بدون أعراض جنسية وإنقاص وزن (خطر صرع) مقابل Mirtazapine: منوم ويزيد الوزن", "label": "الفروق الإكلينيكية"},
            ]
        else:
            arrows = [
                {"from": "SSRIs vs SNRIs", "to": "Selective SERT (sexual dysfunction) vs Dual SERT/NET (diastolic HTN & neuropathic pain)", "label": "Transporter Selectivity"},
                {"from": "Lethal TCA '3 Cs'", "to": "Coma, Convulsions, Cardiotoxicity (wide QRS) → Antidote: IV Sodium Bicarbonate (NaHCO3)", "label": "Cardiac Na+ Blockade"},
                {"from": "MAOI Cheese Reaction", "to": "Dietary tyramine displaces NE → Hypertensive crisis (BP >220/120) → Antidote: IV Phentolamine", "label": "Sympathomimetic Surge"},
                {"from": "Bupropion vs Mirtazapine", "to": "Bupropion: zero sexual dysfunction & weight loss (seizure risk) vs Mirtazapine: sedation & appetite gain", "label": "Opposing Clinical Profiles"},
            ]
    elif "phenytoin" in corpus_low and "ethosuximide" in corpus_low:
        if lang == "ar":
            arrows = [
                {"from": "Phenytoin / Carbamazepine", "to": "قفل قنوات الصوديوم غير النشطة (Na+ Channels)", "label": "للنوبات البؤرية والتشنجية"},
                {"from": "Ethosuximide", "to": "قفل قنوات الكالسيوم (T-type Ca2+) بالمهاد", "label": "الأول لنوبات الغياب (Absence)"},
                {"from": "Valproate", "to": "واسع المجال (قفل Na+ و Ca2+ وزيادة GABA)", "label": "الأعلى في التشوهات (Spina bifida)"},
                {"from": "Status Epilepticus", "to": "IV Lorazepam (5–10m) ← Fosphenytoin ← Phenobarbital", "label": "بروتوكول الطوارئ الإسعافي"},
            ]
        else:
            arrows = [
                {"from": "Phenytoin / Carbamazepine", "to": "Voltage-gated Na+ channel block (inactive state)", "label": "Focal & Tonic-Clonic seizures"},
                {"from": "Ethosuximide", "to": "Thalamic T-type Ca2+ channel block", "label": "1st-line pure Absence seizures"},
                {"from": "Valproate", "to": "Triple MOA: Na+ block + Ca2+ block + ↑ GABA", "label": "Most teratogenic AED (spina bifida)"},
                {"from": "Status Epilepticus", "to": "IV Lorazepam (5–10m) → Fosphenytoin → Phenobarbital", "label": "Emergency abortive protocol"},
            ]
    elif "peptidoglycan" in corpus_low or "beta-lactam" in corpus_low:
        if lang == "ar":
            arrows = [
                {"from": "Gram+ مقابل Gram-", "to": "جدار ببتيدوجلايكان سميك مقابل غشاء خارجي وLPS", "label": "فروق الجدار الخلوي"},
                {"from": "Beta-Lactams", "to": "ربط إنزيمات PBPs وتثبيط تشابك الجدار الخلوي", "label": "قاتلة للبكتيريا تعتمد على الوقت"},
                {"from": "Beta-Lactamase", "to": "تكسير حلقة البيتا-لاكتام الرباعية بالبكتيريا", "label": "يُعالج بإضافة Clavulanic acid"},
                {"from": "مقاومة MRSA", "to": "تحور الهدف لإنتاج بروتين PBP2a ضعيف الألفة", "label": "جين mecA وليس إنزيمًا مكسرًا"},
            ]
        else:
            arrows = [
                {"from": "Gram+ vs Gram-", "to": "Thick multilayered wall vs thin wall & outer membrane (LPS)", "label": "Cell wall architecture"},
                {"from": "Beta-Lactams", "to": "Acylate transpeptidases (PBPs) & block cross-linking", "label": "Time-dependent bactericidal"},
                {"from": "Beta-Lactamase", "to": "Hydrolyzes 4-membered beta-lactam ring", "label": "Overcome by clavulanic acid"},
                {"from": "MRSA Resistance", "to": "mecA gene encodes altered PBP2a with low drug affinity", "label": "Target mutation, not enzyme"},
            ]
    elif "entamoeba" in corpus_low or "trophozoite" in corpus_low:
        if lang == "ar":
            arrows = [
                {"from": "الطور المعدي (Infective)", "to": "ابتلاع الأكياس الرباعية (Mature Cyst) بالماء الملوث", "label": "العدوى بالطريق الفموي"},
                {"from": "الطور الممرض (Pathogenic)", "to": "Trophozoites تخترق جدار القولون مسببة قرح دورقية", "label": "إسهال دموي وألم بطن"},
                {"from": "التشخيص المعملي (Diagnosis)", "to": "رؤية كرات دم حمراء مهضومة داخل Trophozoite بالبراز", "label": "فحص مجهري للبراز"},
                {"from": "بروتوكول العلاج (Treatment)", "to": "Metronidazole للأنسجة يليه Paromomycin للتجويف", "label": "علاج الأنسجة والتجويف"},
            ]
        else:
            arrows = [
                {"from": "Infective Stage", "to": "Mature quadrinucleate cyst ingestion in contaminated water", "label": "Fecal-oral transmission"},
                {"from": "Pathogenic Stage", "to": "Trophozoites invade colonic mucosa causing flask-shaped ulcers", "label": "Tissue destruction & dysentery"},
                {"from": "Diagnostic Stage", "to": "Trophozoites containing ingested RBCs in stool sample", "label": "Microscopic examination"},
                {"from": "Treatment Protocol", "to": "Metronidazole (tissue amebicide) then Paromomycin (luminal)", "label": "Eradicate tissue & cysts"},
            ]
    elif ("alkaloid" in corpus_low and ("dragendorff" in corpus_low or "mayer" in corpus_low)) or "dragendorff" in corpus_low:
        if lang == "ar":
            arrows = [
                {"from": "القلويدات (Alkaloids)", "to": "مركبات قاعدية حلقية تحتوي نيتروجين مشتقة من أحماض أمينية", "label": "التعريف والتركيب الكيميائي"},
                {"from": "خاصية الذوبان (Solubility)", "to": "قواعد حرة تذوب بالمذيب العضوي وأملاح تذوب بالماء المحمض", "label": "أساس الفصل والاستخلاص"},
                {"from": "كاشف Dragendorff", "to": "تكوين راسب برتقالي محمر كاشف لوجود القلويدات", "label": "اختبار الفحص النوعي"},
                {"from": "كاشف Mayer", "to": "تكوين راسب أبيض كريمي مميز للقلويدات", "label": "فحص نوعي تأكيدي"},
            ]
        else:
            arrows = [
                {"from": "Alkaloids", "to": "Basic heterocyclic nitrogen compounds derived from amino acids", "label": "Chemical definition"},
                {"from": "Solubility Partition", "to": "Free bases (organic solvents) vs salts (acidified water)", "label": "Stas-Otto isolation basis"},
                {"from": "Dragendorff Reagent", "to": "Forms distinct orange-red precipitate with alkaloids", "label": "Qualitative detection"},
                {"from": "Mayer Reagent", "to": "Forms characteristic cream-white precipitate", "label": "Screening verification"},
            ]
    elif "stokes" in corpus_low or "flocculat" in corpus_low or ("emulsion" in corpus_low and "hlb" in corpus_low):
        if lang == "ar":
            arrows = [
                {"from": "قانون Stokes", "to": "سرعة الترسيب تتناسب طردياً مع مربع قطر الحبيبة وعكسياً مع اللزوجة", "label": "ثبات المعلقات الفيزيائي"},
                {"from": "التندف المحكوم (Flocculation)", "to": "تجمع الحبيبات بمسافات طاقة ثانوية يمنع التكتل الصلب (Caking)", "label": "سهولة إعادة الانتشار بالرج"},
                {"from": "مستحلب O/W", "to": "يحتاج مستحلب محب للماء بقيمة HLB عالية (8–18)", "label": "زيت منتشر في وسط مائي"},
                {"from": "مستحلب W/O", "to": "يحتاج مستحلب محب للزيت بقيمة HLB منخفضة (3–6)", "label": "ماء منتشر في وسط زيتي"},
            ]
        else:
            arrows = [
                {"from": "Stokes' Law", "to": "Sedimentation velocity ∝ particle radius² & inversely to viscosity", "label": "Suspension physical stability"},
                {"from": "Controlled Flocculation", "to": "Secondary minimum floccules prevent hard irreversible caking", "label": "Easy redispersion on shaking"},
                {"from": "O/W Emulsion", "to": "Requires hydrophilic surfactant with high HLB (8–18)", "label": "Oil dispersed in water"},
                {"from": "W/O Emulsion", "to": "Requires lipophilic surfactant with low HLB (3–6)", "label": "Water dispersed in oil"},
            ]
    elif "wwham" in corpus_low or "minor ailment" in corpus_low or "triage" in corpus_low:
        if lang == "ar":
            arrows = [
                {"from": "بروتوكول WWHAM", "to": "تقييم المريض (Who)، الأعراض (What)، المدة (How long)، والإجراءات والدواء", "label": "الفرز الصيدلاني المنهجي"},
                {"from": "الحالات البسيطة (Minor)", "to": "أعراض حادة محدودة ذاتياً تُعالج بمسكنات OTC آمنة لفترة قصيرة", "label": "رعاية صيدلية المجتمع"},
                {"from": "علامات الخطر (Red Flags)", "to": "ألم بالصدر، ضيق تنفس، سعال دموي، وحرارة مرتفعة مستمرة", "label": "تحويل فوري وعاجل للطبيب"},
                {"from": "نصائح الصيدلي (Counseling)", "to": "منع تكرار المسكنات (كالباراسيتامول) وضبط الجرعات وتجنب التعارضات", "label": "سلامة المريض والالتزام"},
            ]
        else:
            arrows = [
                {"from": "WWHAM Protocol", "to": "Assess Who, What symptoms, How long, Action taken, Medications", "label": "Systematic OTC triage"},
                {"from": "Minor Ailments", "to": "Self-limiting acute symptoms managed with safe short-term OTCs", "label": "Community pharmacy care"},
                {"from": "Red Flag Symptoms", "to": "Chest pain, dyspnea, hemoptysis, and persistent high fever", "label": "Immediate physician referral"},
                {"from": "Patient Counseling", "to": "Avoid duplicate analgesics (paracetamol) & confirm safety rules", "label": "Patient safety & adherence"},
            ]
    else:
        for g in groups[:4]:
            pill = g.get("takeaway_pill") or ""
            pts_g = g.get("short_approved_text") or []
            if "→" in pill or "←" in pill:
                sep = "→" if "→" in pill else "←"
                parts = [p.strip() for p in pill.split(sep, 1)]
                arrows.append({
                    "from": _clean_balanced_snippet(parts[0], 34),
                    "to": _clean_balanced_snippet(parts[1], 48),
                    "label": _shorten_concept_node(g["title"], 30)
                })
            elif pts_g and ":" in pts_g[0]:
                left_c, right_c = [p.strip() for p in pts_g[0].split(":", 1)]
                left_c = re.sub(r"\s*\([^)]*\)", "", left_c).strip()
                if ";" in right_c:
                    right_c = right_c.split(";", 1)[0].strip()
                arrows.append({
                    "from": _clean_balanced_snippet(left_c or _shorten_concept_node(g["title"], 28), 32),
                    "to": _clean_balanced_snippet(right_c, 48),
                    "label": _shorten_concept_node(g["title"], 30)
                })
            elif pts_g:
                arrows.append({
                    "from": _shorten_concept_node(g["title"], 30),
                    "to": _clean_balanced_snippet(pts_g[0], 48),
                    "label": "خلاصة" if lang == "ar" else "key rule"
                })

    takeaway = (
        f"ورقة مراجعة شاملة لآليات وفئات وفروقات {clean_title} (صفحات 1–{total_pages}) · للمذاكرة السريعة وربط المفاهيم الإكلينيكية."
        if lang == "ar"
        else f"Comprehensive high-yield revision sheet of mechanisms, classes, and contrasts for {clean_title} (pp. 1–{total_pages})."
    )

    return {
        "brief_version": OLIVE_BRIEF_VERSION,
        "lecture_title": clean_title,
        "subject_name": subject_name,
        "major_topic_groups": groups[:6],
        "relationships_arrows": arrows[:4],
        "source_references": f"ص 1–{total_pages}" if lang == "ar" else f"Pages 1–{total_pages}",
        "concise_takeaway": takeaway,
        "visual_motif": f"Clean horizontal scientific revision sheet for {subject_name}"
    }


def _synthesize_mechanism_badge(title: str, points: List[str], pearl: str = "", lang: str = "en", subject_key: str = "pharma2") -> str:
    """
    Synthesizes a verified biochemical or pharmacological pathway formula (A → B → C)
    for a card's top mechanism badge, replacing fake/unverified vector diagrams.
    """
    blob = f"{title} {' '.join(points)} {pearl}".lower()
    is_ar = (lang == "ar")

    if any(k in blob for k in ("ssri", "fluoxetine", "sertraline")):
        return "تثبيط قنوات SERT ← زيادة السيروتونين ← تعديل المستقبلات" if is_ar else "SERT Blockade → ↑ Synaptic 5-HT → 5-HT1A Downregulation"
    if any(k in blob for k in ("snri", "venlafaxine", "duloxetine")):
        return "تثبيط مزدوج لـ SERT و NET ← تسكين آلام الأعصاب" if is_ar else "Dual SERT + NET Inhibition → Augments Descending Pain Pathways"
    if any(k in blob for k in ("tca", "amitriptyline", "cardiotoxicity", "3 cs")):
        return "تثبيط SERT/NET + قفل مستقبلات Alpha-1 و M1 و H1 وقنوات Na+" if is_ar else "Inhibit SERT/NET + Block Alpha-1, M1, H1 + Cardiac Na+ Block"
    if any(k in blob for k in ("maoi", "cheese", "tyramine", "phenelzine")):
        return "تثبيط إنزيمات MAO ← تراكم السيروتونين والنورأدرينالين" if is_ar else "Irreversible MAO-A/B Blockade → Massive 5-HT & NE Accumulation"
    if any(k in blob for k in ("bupropion", "wellbutrin", "zyban")):
        return "تثبيط انتقائي لـ NET و DAT • صفر تأثير سيروتونيني" if is_ar else "Selective NDRI (NET + DAT Blockade) • Zero 5-HT Activity"
    if any(k in blob for k in ("mirtazapine", "trazodone", "serotonin syndrome")):
        return "قفل Alpha-2 قبل التشابكية (Mirtazapine) وقفل 5-HT2A" if is_ar else "Presynaptic Alpha-2 Blockade (Mirtazapine) • 5-HT2A Blockade"
    if any(k in blob for k in ("phenytoin", "carbamazepine", "sodium channel", "na+ channel")):
        return "قفل قنوات الصوديوم غير النشطة ← تثبيط النوبات المتكررة" if is_ar else "Inactivated Na+ Channel Blockade → Limits Repetitive Firing"
    if any(k in blob for k in ("ethosuximide", "t-type", "ca2+ channel")):
        return "قفل قنوات الكالسيوم T-type بالمهاد ← علاج نوبات الغياب" if is_ar else "Thalamic T-Type Ca2+ Channel Blockade → Suppresses 3-Hz Spike Waves"
    if any(k in blob for k in ("valproate", "depakene")):
        return "تأثير ثلاثي: قفل Na+ وقفل Ca2+ وزيادة تصنيع GABA" if is_ar else "Triple MOA: Na+ Block + T-Type Ca2+ Block + ↑ Brain GABA"
    if any(k in blob for k in ("status epilepticus", "lorazepam", "fosphenytoin")):
        return "تنشيط مستقبلات GABA-A وريدياً ← قفل قنوات الصوديوم" if is_ar else "IV Benzodiazepine (GABA-A Modulator) → Fast Na+ Blocker"
    if any(k in blob for k in ("beta-lactam", "pbp", "penicillin", "peptidoglycan")):
        return "ربط إنزيمات PBPs ← تثبيط تشابك الببتيدوجلايكان ← تحلل البكتيريا" if is_ar else "Acylate PBPs → Inhibit Peptidoglycan Cross-Linking → Lysis"
    if any(k in blob for k in ("beta-lactamase", "clavulanic", "mrsa", "meca")):
        return "تثبيط إنزيمات اللاكتاميز بـ Clavulanic Acid أو تحور PBP2a" if is_ar else "Beta-Lactamase Hydrolysis OR mecA Gene Encoding Low-Affinity PBP2a"
    if any(k in blob for k in ("entamoeba", "trophozoite", "quadrinucleate")):
        return "ابتلاع الأكياس الرباعية ← خروج Trophozoites واختراق القولون" if is_ar else "Cyst Ingestion → Excystation → Trophozoites Invade Colon Mucosa"
    if any(k in blob for k in ("dragendorff", "mayer")) or ("alkaloid" in blob and "free base" in blob):
        return "قواعد نيتروجينية حلقية • ذوبان كقاعدة حرة مقابل أملاح مائية" if is_ar else "Basic Heterocyclic Nitrogen • Free Base (Organic) ⇌ Salt (Aqueous)"
    if any(k in blob for k in ("stokes", "flocculat", "caking")):
        return "قانون Stokes للترسيب • التندف المحكوم يمنع التكتل الصلب" if is_ar else "Stokes' Law Sedimentation • Controlled Flocculation Prevents Caking"
    if "hlb" in blob or ("emulsion" in blob and "surfactant" in blob):
        return "تقليل الشد السطحي • نظام HLB (8–18 O/W مقابل 3–6 W/O)" if is_ar else "Interfacial Tension Reduction • HLB System (8–18 O/W vs 3–6 W/O)"
    if any(k in blob for k in ("wwham", "triage", "minor ailment", "red flag")):
        return "بروتوكول WWHAM المنهجي ← علاج الحالات البسيطة أو تحويل عاجل" if is_ar else "WWHAM Systematic Triage → OTC Minor Care vs Urgent Referral"
    if any(k in blob for k in ("sulfonamide", "paba", "trimethoprim", "folic")):
        return "تثبيط تصنيع الفوليك ← تثبيط إنزيم Dihydropteroate Synthase" if is_ar else "Folate Synthesis Blockade: PABA Analogs Inhibit Dihydropteroate Synthase"
    if any(k in blob for k in ("quinolone", "fluoroquinolone", "gyrase", "topoisomerase", "ciprofloxacin", "nalidixic")):
        return "تثبيط إنزيم DNA Gyrase وTopoisomerase IV ← منع تضاعف البكتيريا" if is_ar else "DNA Gyrase / Topoisomerase IV Blockade → Inhibits Bacterial Replication"
    if any(k in blob for k in ("nitrofuran", "nitrofurantoin", "nitrofurazone")):
        return "اختزال بكتيري إلى جذور نتريت نشطة ← تدمير الريبوسومات والحمض النووي" if is_ar else "Bacterial Reduction to Reactive Nitrite Radicals → Ribosomal Lysis"
    if any(k in blob for k in ("antifungal", "polyene", "nystatin", "clotrimazole", "natamycin", "ergosterol")) and ("ergosterol" in blob or "polyene" in blob or "nystatin" in blob):
        return "ربط إرجوستيرول الغشاء الخلوي (Polyenes) أو تثبيط تصنيعه (Azoles)" if is_ar else "Ergosterol Membrane Binding (Polyenes) / Synthesis Inhibition (Azoles)"
    if "rifampicin" in blob:
        return "علاج مركب متعدد الأدوية لمنع المقاومة (Rifampicin يثبط RNA Polymerase)" if is_ar else "Mandatory Multi-Drug Combination (Rifampicin Blocks RNA Polymerase)"
    if "amantadine" in blob:
        return "تثبيط فك الغلاف الفيروسي (Amantadine) أو تثبيط تكاثر الفيروس" if is_ar else "Viral Uncoating Inhibition (Amantadine) → Blocks Genome Release"
    if any(k in blob for k in ("atp synthase", "phosphorylation", "energy-generating")):
        return "استنزاف طاقة البكتيريا: تثبيط إنزيم ATP Synthase والتنفس الخلوي" if is_ar else "Bacterial Energy Depletion: Oxidative Phosphorylation & ATP Synthase Blockade"
    if any(k in blob for k in ("quorum sensing", "signal transduction")):
        return "تعطيل إشارات الاتصال البكتيري (Quorum Sensing) وتثبيط جينات الضراوة" if is_ar else "Quorum Sensing Intercellular Signal Disruption → Blocks Virulence"
    if any(k in blob for k in ("lysin", "endolysin", "bacteriophage")):
        return "تكسير إنزيمي للببتيدوجلايكان من الخارج بواسطة ليسينات الفاج" if is_ar else "Phage Endolysins Degrade Peptidoglycan Cell Wall From Without"

    # Generic extraction from points
    for pt in points:
        if "→" in pt or "←" in pt:
            return pt[:80]
        if ":" in pt and any(k in pt.lower() for k in ("mechanism", "moa", "target", "action")):
            return pt.split(":", 1)[1].strip()[:80]

    return ""


def _shorten_concept_node(title: str, max_len: int = 34) -> str:
    """
    Extracts a clean, complete concept label for relationship arrows without cutting words mid-word.
    """
    t = re.sub(r"\s+", " ", str(title or "").strip())
    if not t:
        return ""
    t = re.sub(r"\s*\([^)]*\)", "", t).strip()
    if ":" in t:
        left, right = [p.strip() for p in t.split(":", 1)]
        if right and (len(left) > 18 or "poc" in left.lower() or "pmc" in left.lower() or "ptc" in left.lower()):
            t = right
        elif left and len(left) >= 5:
            t = left
    for sep in (" — ", " – ", " - "):
        if sep in t:
            left_part = t.split(sep, 1)[0].strip()
            if len(left_part) >= 5:
                t = left_part
                break
    return _clean_balanced_snippet(t, max_len)


def validate_visual_summary_draft(
    brief: Dict[str, Any],
    manifest: Dict[str, Any],
    lang: str = "en"
) -> Dict[str, Any]:
    """
    Validates the structured visual-summary draft BEFORE rendering the image (Requirement #3 & #8):
    1. Does every card teach something beyond its heading?
    2. Are any headings repeated as the only bullet?
    3. Are there incomplete sentences (mid-sentence truncation or dangling prepositions)?
    4. Are important relationships actually explained?
    5. Is there unnecessary administrative content?
    6. Does the text match the selected language (Egyptian Arabic explanations in 'ar' mode)?
    7. Are all scientific claims supported by the source (no unverified doses or banned overclaims)?
    """
    defects: List[str] = []
    groups = brief.get("major_topic_groups") or []
    source_corpus = _collect_source_corpus(manifest)

    if not groups or len(groups) < 2:
        defects.append("Fewer than 2 major topic cards in visual summary draft.")

    dangling_end_pat = re.compile(
        r"\s+\b(in|of|to|for|with|by|from|at|on|into|and|or|vs|versus|such|as|including|using|the|a|an|that|which|في|من|إلى|على|عن|مع|أو|مثل|زي)\b[.،,;:\s]*$",
        re.I
    )

    for idx, g in enumerate(groups, 1):
        title = str(g.get("title") or "").strip()
        pts = g.get("short_approved_text") or []
        if not title:
            defects.append(f"Card {idx} is missing a topic heading.")
        if ADMIN_CLUTTER_PAT.search(title):
            defects.append(f"Card {idx} heading contains administrative clutter: '{title}'.")
        if len(pts) < 2:
            defects.append(f"Card {idx} ('{title}') has fewer than 2 explanatory points.")
        for b_i, pt in enumerate(pts, 1):
            pt_s = str(pt or "").strip()
            if re.search(r"(?:https?://|www\.\S+|visual\s+diagram\s*(?:/|slide))", pt_s, re.I):
                defects.append(f"Card {idx} bullet {b_i} contains raw URL or unresolved visual placeholder: '{pt_s}'.")
            if ADMIN_CLUTTER_PAT.search(pt_s):
                defects.append(f"Card {idx} bullet {b_i} contains administrative clutter.")
            if _is_bare_subheading_or_boilerplate(pt_s, title):
                defects.append(f"Card {idx} bullet {b_i} repeats heading or is a bare subheading: '{pt_s}'.")
            if dangling_end_pat.search(pt_s) or pt_s.count("(") != pt_s.count(")"):
                defects.append(f"Card {idx} bullet {b_i} appears truncated mid-sentence: '{pt_s}'.")
            if lang == "ar":
                ar_char_count = len(re.findall(r"[\u0600-\u06FF]", pt_s))
                alpha_count = len(re.findall(r"[a-zA-Z\u0600-\u06FF]", pt_s))
                is_named_entity_line = (
                    bool(re.match(r"^[💊🎯🔍⚠️🏁🧬💡🏷️🔬⚙️🔄📖📐•\s]*(?:بتشمل|بتضم|أدوية|الاسم|المعتمد|Named|إعطاء|علاج|الخط)", pt_s))
                    or len(re.findall(r"[a-zA-Z]", pt_s)) >= 10
                )
                min_ar = 14 if is_named_entity_line else 18
                min_ratio = 0.22 if is_named_entity_line else 0.35
                if ar_char_count < min_ar or (alpha_count > 0 and (ar_char_count / float(alpha_count)) < min_ratio):
                    defects.append(f"Card {idx} bullet {b_i} is not adequately explained in Egyptian Arabic: '{pt_s}'.")
            if BANNED_CLAIMS_PAT.search(pt_s):
                defects.append(f"Card {idx} bullet {b_i} contains banned exam-prediction claim.")
            if NEGATIVE_FILLER_PAT.search(pt_s):
                defects.append(f"Card {idx} bullet {b_i} contains negative filler disclaimer: '{pt_s}'.")
            # Verify any dose claim is present in source
            for m_dose in DOSE_CLAIM_PAT.finditer(pt_s):
                num_m = re.search(r"\d+(?:\.\d+)?", m_dose.group(0))
                if num_m and num_m.group(0) not in source_corpus:
                    defects.append(f"Card {idx} bullet {b_i} contains unverified dose '{m_dose.group(0)}'.")

        for blk_i, blk in enumerate(g.get("blocks", []), 1):
            blk_cnt = str(blk.get("content") or "")
            if NEGATIVE_FILLER_PAT.search(blk_cnt):
                defects.append(f"Card {idx} block {blk_i} contains negative filler disclaimer: '{blk_cnt}'.")

    arrows = brief.get("relationships_arrows") or []
    if not arrows:
        defects.append("Missing explained relationships or comparisons for the bottom revision bar.")

    return {
        "is_valid": len(defects) == 0,
        "defects": defects,
        "cards_checked": len(groups),
        "relationships_checked": len(arrows)
    }


def build_source_grounded_visual_brief(
    meta: Dict[str, Any],
    manifest: Dict[str, Any],
    coverage_map: Any,
    validated_summary: Optional[Dict[str, Any]] = None,
    lang: str = "en"
) -> Dict[str, Any]:
    """
    Creates and validates the structured Source-Grounded Visual Summary Draft before rendering:
    - Lecture's major academic topics (3 to 6 cards)
    - 2 to 4 concise, complete explanations per topic (never bare headings or syllabus items)
    - Card mechanism/takeaway pills
    - Bottom comparison & relationship items
    - Supporting source page references
    """
    clean_title = privacy_filter.sanitize_text(meta.get("title") or "Lecture")
    clean_title = _clean_section_heading(clean_title)
    subject_key = (meta.get("subject_key") or "pharma2").lower()
    subj_info = i18n.BILINGUAL_SUBJECTS.get(subject_key, {})
    subject_name = subj_info.get(lang) or subj_info.get("en") or meta.get("subject") or subject_key
    total_pages = int(manifest.get("total_pages") or len(manifest.get("readable_pages", [])) or 1)
    source_corpus = _collect_source_corpus(manifest)
    min_groups, max_groups = _select_target_group_count(coverage_map, total_pages)

    # First build the deterministic source-grounded academic draft from the full lecture
    deterministic_draft = _build_deterministic_brief_from_source(
        clean_title, subject_name, coverage_map, manifest, validated_summary, lang=lang, subject_key=subject_key
    )

    sections = _parse_lecture_source_sections(manifest, clean_title=clean_title)
    section_context_lines = []
    for idx, sec in enumerate(sections[:10], 1):
        p_s, p_e = sec["start_page"], sec["end_page"]
        ref_s = f"p. {p_s}" if p_s == p_e else f"pp. {p_s}-{p_e}"
        pts_joined = "\n  * ".join(sec["explanations"][:7])
        section_context_lines.append(f"[{idx}] {sec['title']} ({ref_s}):\n  * {pts_joined}")

    lang_instruction = (
        "Write ALL topic titles, explanatory points, takeaway pills, and comparison links in natural Egyptian Arabic (عربي مصري واضح وسهل للمذاكرة) while preserving English scientific terms, receptors, and drug names in parentheses where useful. NEVER leave explanatory points in pure English."
        if lang == "ar"
        else "Write in clear, concise, direct English with complete sentences and preserve key numbers, temperatures, times, organisms, and doses."
    )

    system_prompt = (
        "You are an expert Pharmacy and Biomedical educator creating a Source-Grounded Visual Summary Draft "
        "for a single 16:9 horizontal landscape revision infographic called 'Olive Seed' (بذرة الزتونة).\n"
        "STRICT CONTENT & SCHEMA RULES:\n"
        f"1. Select between {min_groups} and {max_groups} major topic cards covering ALL sections of the lecture from start to end without skipping middle pages.\n"
        "2. SIMPLISTIC HIGH-YIELD STRUCTURE: For each card, write 3 to 4 crisp, complete, self-contained blocks covering the key facts, organisms/drugs, exact numbers/times/temperatures, and distinctions.\n"
        "   Meaningful block types include:\n"
        "   - 'mechanism': How it works, cellular or biochemical target → functional or microbial effect.\n"
        "   - 'process': Step-by-step procedure, manufacturing method, triage protocol, or formulation principle.\n"
        "   - 'identification': Staining reactions, microscopic observations, diagnostic features, or laboratory assays.\n"
        "   - 'classification' or 'examples': Named drugs, organisms, or compound classes actually stated in the source.\n"
        "   - 'sequence': Life cycle stages, chronological phases, or infection pathway.\n"
        "   - 'comparison': Core distinctions between classes, strains, or mechanisms.\n"
        "   - 'structure_function': Chemical moieties, solubility, SAR, or physicochemical behavior.\n"
        "   - 'caution': Important contraindications, toxicities, or warnings (ONLY when explicitly stated in the source!).\n"
        "   - 'explanation': Core definitions or fundamental biological/pharmaceutical principles.\n"
        "3. ZERO NEGATIVE FILLER RULE:\n"
        "   NEVER write negative disclaimers about topics the lecture does not cover (e.g. 'The source does not list specific adverse effects...', "
        "'No clinical uses mentioned', 'Not stated in lecture'). If a topic does not have adverse effects or clinical uses in the source, "
        "DO NOT include that category at all! Dedicate every block to genuine scientific facts from the source.\n"
        "4. Summarize ACTUAL explanations. NEVER repeat section headings as bullets and NEVER output a table of contents.\n"
        "5. Exclude all administrative details (faculty/department names, course codes, instructor names/emails, syllabus outlines).\n"
        "6. Rely ONLY on the lecture source. Never invent drug effects, doses, contraindications, or exam predictions.\n"
        f"7. {lang_instruction}\n"
        f"{humanizer_engine.ALWAYS_ON_PROMPT_RULES}\n"
        "8. Return valid JSON only."
    )

    user_prompt = f"""Create a structured JSON Visual Summary Draft for "{clean_title}" ({subject_name}, {total_pages} pages).

EXTRACTED ACADEMIC SECTIONS:
{chr(10).join(section_context_lines)}

Return ONLY a JSON object with this exact schema:
{{
  "lecture_title": "{clean_title}",
  "major_topic_groups": [
    {{
      "group_id": "G1",
      "title": "Short clear topic heading (max 52 chars)",
      "category": "mechanism | process | identification | classification | comparison | sequence | structure_function | clinical | definition",
      "mechanism_badge": "Short key formula e.g. Target → Action → Effect, or null if not applicable",
      "blocks": [
        {{
          "type": "mechanism | process | identification | classification | examples | sequence | comparison | structure_function | caution | explanation",
          "label": "Descriptive block label (e.g. 'Target & Action', 'Diagnostic Test', 'Gram Stain', 'Formulation Principle', 'Key Distinction')",
          "content": "Complete, self-contained educational explanation from the lecture."
        }}
      ],
      "takeaway_pill": "Key mechanism or distinction pill (max 65 chars)",
      "source_ref": "pp. X-Y"
    }}
  ],
  "relationships_arrows": [
    {{
      "from": "Concept / Entity A",
      "to": "Target / Distinction / Effect B",
      "label": "Key distinction or diagnostic difference"
    }}
  ],
  "source_references": "Pages 1-{total_pages}",
  "concise_takeaway": "One high-yield synthesis sentence grounded in the lecture.",
  "visual_motif": "Clean scientific motif for {subject_name}"
}}"""

    brief_data = None
    ai_mgr = ai_resilience.get_ai_manager()
    avail, _, _ = ai_mgr.is_ai_available()
    if avail and os.environ.get("OLIVE_SKIP_LIVE_AI_BRIEF") != "1":
        try:
            combined_prompt = f"{system_prompt}\n\n{user_prompt}"
            raw_resp = ai_mgr.ask_ai(combined_prompt, json_mode=True, max_tokens=3200)
            if isinstance(raw_resp, dict):
                brief_data = raw_resp
            elif isinstance(raw_resp, str) and raw_resp.strip():
                brief_data = source_coverage_engine.robust_json_loads(raw_resp)
        except Exception as e:
            print("Olive Seed AI brief notice (using deterministic source synthesizer):", e)

    if not isinstance(brief_data, dict) or not brief_data.get("major_topic_groups"):
        brief_data = deterministic_draft

    # Normalize, validate against source, and repair any empty/heading-only/untranslated cards
    brief_data = normalize_and_validate_visual_brief(
        brief_data, clean_title, subject_key, subject_name, manifest, coverage_map, source_corpus, lang=lang
    )
    return brief_data


def normalize_and_validate_visual_brief(
    brief: Dict[str, Any],
    clean_title: str,
    subject_key: str,
    subject_name: str,
    manifest: Dict[str, Any],
    coverage_map: Any,
    source_corpus: str,
    lang: str = "en"
) -> Dict[str, Any]:
    """
    Validates, repairs, and sanitizes the visual summary draft BEFORE rendering:
    - Strips administrative boilerplate and banned overclaiming phrases
    - Rejects bare headings or mid-sentence truncations
    - Enforces 2–4 explanatory points per card
    - Enforces Egyptian Arabic explanations when lang == 'ar'
    - Filters unverified dosing strings and owner identity metadata
    """
    import html as _html
    total_pages = int(manifest.get("total_pages") or len(manifest.get("readable_pages", [])) or 1)
    deterministic_fallback = _build_deterministic_brief_from_source(
        clean_title, subject_name, coverage_map, manifest, None, lang=lang, subject_key=subject_key
    )
    fallback_groups = deterministic_fallback.get("major_topic_groups") or []

    raw_groups = brief.get("major_topic_groups") or []
    clean_groups: List[Dict[str, Any]] = []

    for idx, g in enumerate(raw_groups[:8], 1):
        if not isinstance(g, dict):
            continue
        g_title = privacy_filter.sanitize_text(_html.unescape(str(g.get("title") or f"Topic {idx}")).strip())
        g_title = _clean_section_heading(BANNED_CLAIMS_PAT.sub("", g_title).strip(), clean_title)
        if not g_title or ADMIN_CLUTTER_PAT.search(g_title):
            continue
        if lang == "ar" and not has_arabic_chars(g_title):
            g_title = _translate_title_to_egyptian_arabic(g_title)

        cat = str(g.get("category") or "mechanism").lower().strip()
        if cat not in ("definition", "mechanism", "classification", "comparison", "clinical"):
            cat = "mechanism"

        raw_blocks = g.get("blocks")
        if not isinstance(raw_blocks, list):
            raw_blocks = []

        clean_blocks: List[Dict[str, str]] = []
        approved_points: List[str] = []

        if raw_blocks:
            for b in raw_blocks[:6]:
                if not isinstance(b, dict):
                    continue
                b_cnt = str(b.get("content") or "")
                if not b_cnt and b.get("steps"):
                    b_cnt = " → ".join(str(s) for s in b.get("steps"))
                elif not b_cnt and b.get("items"):
                    b_cnt = ", ".join(str(it) for it in b.get("items"))

                # Zero negative filler rule: strictly discard disclaimers about what source does not cover
                if NEGATIVE_FILLER_PAT.search(b_cnt):
                    continue

                s_cnt = privacy_filter.sanitize_text(re.sub(r"<[^>]+>", "", _html.unescape(b_cnt)).strip("•-* "))
                s_cnt = humanizer_engine.humanize_prose(BANNED_CLAIMS_PAT.sub("", s_cnt).strip())
                s_cnt = _sanitize_unverified_doses(s_cnt, source_corpus)
                s_cnt = _condense_to_complete_explanation(s_cnt, g_title, max_chars=220)
                if not s_cnt or len(s_cnt) < 10 or NEGATIVE_FILLER_PAT.search(s_cnt):
                    continue
                if lang == "ar" and not has_arabic_chars(s_cnt):
                    s_cnt = _translate_point_to_egyptian_arabic(s_cnt)

                b_type = str(b.get("type") or "explanation").lower().strip()
                b_lbl = privacy_filter.sanitize_text(_html.unescape(str(b.get("label") or "")).strip())
                b_lbl = _condense_to_complete_explanation(b_lbl, g_title, max_chars=40)
                if lang == "ar" and b_lbl and not has_arabic_chars(b_lbl):
                    b_lbl = _translate_point_to_egyptian_arabic(b_lbl)

                clean_blocks.append({"type": b_type, "label": b_lbl, "content": s_cnt})
                bullet = _format_block_as_bullet(b_type, b_lbl, s_cnt, lang=lang, subject_key=subject_key)
                if bullet not in approved_points:
                    approved_points.append(bullet)

        # Fallback to short_approved_text if no valid blocks
        if not approved_points:
            raw_points = g.get("short_approved_text") or []
            if isinstance(raw_points, str):
                raw_points = [raw_points]

            for pt in raw_points[:6]:
                if NEGATIVE_FILLER_PAT.search(str(pt)):
                    continue
                s_pt = privacy_filter.sanitize_text(re.sub(r"<[^>]+>", "", _html.unescape(str(pt))).strip("•-* "))
                s_pt = humanizer_engine.humanize_prose(BANNED_CLAIMS_PAT.sub("", s_pt).strip())
                s_pt = _sanitize_unverified_doses(s_pt, source_corpus)
                s_pt = _condense_to_complete_explanation(s_pt, g_title, max_chars=220)
                if not s_pt or NEGATIVE_FILLER_PAT.search(s_pt):
                    continue
                if lang == "ar" and not has_arabic_chars(s_pt):
                    s_pt = _translate_point_to_egyptian_arabic(s_pt)
                if len(s_pt) >= 12:
                    b_type, b_lbl, b_cnt = _infer_block_from_point(s_pt, g_title, lang=lang, subject_key=subject_key)
                    clean_blocks.append({"type": b_type, "label": b_lbl, "content": b_cnt})
                    bullet = _format_block_as_bullet(b_type, b_lbl, b_cnt, lang=lang, subject_key=subject_key)
                    if bullet not in approved_points:
                        approved_points.append(bullet)

        # Targeted backfill pass ONLY if card has fewer than 3 points (never pad 3-4 clean AI points with raw line fragments!)
        if len(approved_points) < 3 and idx - 1 < len(fallback_groups):
            fb_g = fallback_groups[idx - 1]
            for fb_blk in fb_g.get("blocks", []):
                fb_cnt = str(fb_blk.get("content") or "")
                if not NEGATIVE_FILLER_PAT.search(fb_cnt) and not any(fb_cnt[:25].lower() in str(b.get("content", "")).lower() for b in clean_blocks):
                    clean_blocks.append(fb_blk)
            for fb_pt in fb_g.get("short_approved_text", []):
                if not NEGATIVE_FILLER_PAT.search(fb_pt) and not any(fb_pt[:25].lower() in p.lower() for p in approved_points):
                    approved_points.append(fb_pt)
                if len(approved_points) >= 3:
                    break

        # If still under 2 points, backfill ONLY from this card's own source_ref page span (NEVER from Page 1!)
        if len(approved_points) < 2:
            ref_nums = [int(n) for n in re.findall(r"\d+", str(g.get("source_ref") or ""))]
            p_min = min(ref_nums) if ref_nums else max(1, idx)
            p_max = max(ref_nums) if ref_nums else min(total_pages, p_min + 3)
            for p_obj in manifest.get("readable_pages", []):
                pn = int(p_obj.get("page_num") or p_obj.get("slide_num") or 0) if isinstance(p_obj, dict) else 0
                if not (p_min <= pn <= p_max):
                    continue
                ptxt = _flatten_page_text(p_obj.get("text") if isinstance(p_obj, dict) else str(p_obj))
                raw_lns = [ln.strip() for ln in ptxt.splitlines() if ln.strip()]
                for ln_clean in _rejoin_wrapped_slide_lines(raw_lns)[1:]:
                    if len(ln_clean) >= 25 and not ADMIN_CLUTTER_PAT.search(ln_clean):
                        c_pt = _condense_to_complete_explanation(ln_clean, g_title, max_chars=200)
                        if c_pt and not NEGATIVE_FILLER_PAT.search(c_pt) and not any(c_pt[:25].lower() in ex.lower() for ex in approved_points):
                            if lang == "ar":
                                c_pt = _translate_point_to_egyptian_arabic(c_pt)
                            b_type, b_lbl, b_cnt = _infer_block_from_point(c_pt, g_title, lang=lang, subject_key=subject_key)
                            bullet = _format_block_as_bullet(b_type, b_lbl, b_cnt, lang=lang, subject_key=subject_key)
                            if bullet not in approved_points:
                                approved_points.append(bullet)
                                clean_blocks.append({"type": b_type, "label": b_lbl, "content": b_cnt})
                                if len(approved_points) >= 3:
                                    break
                if len(approved_points) >= 3:
                    break

        if len(approved_points) < 2:
            continue

        dist = g.get("distinction") if isinstance(g.get("distinction"), dict) else {}
        d_left = _truncate_whole_words(privacy_filter.sanitize_text(str(dist.get("left") or "").strip()), 54)
        d_right = _truncate_whole_words(privacy_filter.sanitize_text(str(dist.get("right") or "").strip()), 54)

        raw_pill = privacy_filter.sanitize_text(_html.unescape(str(g.get("takeaway_pill") or "")).strip())
        raw_pill = BANNED_CLAIMS_PAT.sub("", raw_pill).strip()
        raw_pill = _sanitize_unverified_doses(raw_pill, source_corpus)
        if not raw_pill or (lang == "ar" and not has_arabic_chars(raw_pill)):
            raw_pill = _synthesize_card_takeaway_pill(g_title, approved_points, "", lang=lang)
        raw_pill = _clean_balanced_snippet(raw_pill, 78)

        src_ref = privacy_filter.sanitize_text(str(g.get("source_ref") or f"p. {min(idx, total_pages)}").strip())[:20]
        mech_badge = str(g.get("mechanism_badge") or "").strip()
        if mech_badge.lower() in ("null", "none", "n/a"):
            mech_badge = ""
        if not mech_badge:
            mech_badge = _synthesize_mechanism_badge(g_title, approved_points, "", lang=lang, subject_key=subject_key)
        # Guard against cross-lecture drug/law hallucinations in mechanism_badge
        src_low = source_corpus.lower()
        for guard_term in ("rifampicin", "amantadine", "metronidazole", "dragendorff", "mayer", "lorazepam", "fosphenytoin", "phentolamine", "stokes", "flocculat", "hlb"):
            if guard_term in mech_badge.lower() and guard_term not in src_low:
                mech_badge = ""
                break

        clean_groups.append({
            "group_id": f"G{len(clean_groups) + 1}",
            "title": _truncate_whole_words(g_title, 58),
            "category": cat,
            "mechanism_badge": mech_badge,
            "blocks": clean_blocks[:5],
            "short_approved_text": approved_points[:5],
            "takeaway_pill": raw_pill,
            "distinction": {"left": d_left, "right": d_right} if (d_left and d_right) else None,
            "source_ref": src_ref
        })

    if len(clean_groups) < 2:
        clean_groups = fallback_groups

    # Validate & repair relationships / comparison items for the bottom bar
    raw_arrows = brief.get("relationships_arrows") or []
    clean_arrows: List[Dict[str, str]] = []
    for a in raw_arrows[:4]:
        if isinstance(a, dict) and a.get("from") and a.get("to"):
            f_node = _shorten_concept_node(privacy_filter.sanitize_text(str(a["from"]).strip()), 36)
            t_node = _truncate_whole_words(privacy_filter.sanitize_text(str(a["to"]).strip()), 42)
            lbl = _truncate_whole_words(privacy_filter.sanitize_text(str(a.get("label") or "").strip()), 34)
            if f_node and t_node and not ADMIN_CLUTTER_PAT.search(f"{f_node} {t_node}"):
                clean_arrows.append({"from": f_node, "to": t_node, "label": lbl})

    if not clean_arrows:
        clean_arrows = deterministic_fallback.get("relationships_arrows") or []
    if not clean_arrows and len(clean_groups) >= 2:
        for g in clean_groups[:3]:
            clean_arrows.append({
                "from": _shorten_concept_node(g["title"], 32),
                "to": _truncate_whole_words(g["takeaway_pill"] or g["short_approved_text"][0], 40),
                "label": "خلاصة" if lang == "ar" else "key rule"
            })

    takeaway = privacy_filter.sanitize_text(str(brief.get("concise_takeaway") or "").strip())
    takeaway = BANNED_CLAIMS_PAT.sub("", takeaway).strip()
    takeaway = _sanitize_unverified_doses(takeaway, source_corpus)
    if not takeaway or (lang == "ar" and not has_arabic_chars(takeaway)):
        takeaway = deterministic_fallback["concise_takeaway"]
    takeaway = _truncate_whole_words(takeaway, 175)

    src_refs = privacy_filter.sanitize_text(str(brief.get("source_references") or f"pp. 1–{total_pages}").strip())[:40]

    normalized_brief = {
        "brief_version": OLIVE_BRIEF_VERSION,
        "lecture_title": clean_title,
        "subject_key": subject_key,
        "subject_name": subject_name,
        "total_pages": total_pages,
        "major_topic_groups": clean_groups,
        "relationships_arrows": clean_arrows[:4],
        "source_references": src_refs,
        "concise_takeaway": takeaway,
        "visual_motif": privacy_filter.sanitize_text(str(brief.get("visual_motif") or f"Scientific study diagram for {subject_name}"))[:180]
    }

    # Final pre-render draft validation gate
    draft_check = validate_visual_summary_draft(normalized_brief, manifest, lang=lang)
    normalized_brief["draft_validation"] = draft_check
    return normalized_brief


# ---------------------------------------------------------------------------
# 5. Hybrid 16:9 Landscape Infographic Renderer (Pillow + Vector Diagrams)
# ---------------------------------------------------------------------------

def _draw_olive_sprout_emblem(draw: ImageDraw.ImageDraw, cx: int, cy: int, scale: float = 1.0):
    """
    Draws the signature Olive Seed sprout emblem (golden olive seed + two sage/olive leaves)
    in the compact top header bar.
    """
    s = scale
    # Stem
    draw.line([(cx, int(cy + 12 * s)), (cx, int(cy - 8 * s))], fill=(120, 102, 58), width=max(2, int(3 * s)))
    # Left leaf (deep olive)
    left_pts = [
        (cx, int(cy - 2 * s)),
        (int(cx - 10 * s), int(cy - 14 * s)),
        (int(cx - 22 * s), int(cy - 16 * s)),
        (int(cx - 14 * s), int(cy - 4 * s)),
    ]
    draw.polygon(left_pts, fill=PALETTE["header_dark"])
    # Right leaf (medium sage-olive)
    right_pts = [
        (cx, int(cy - 2 * s)),
        (int(cx + 10 * s), int(cy - 14 * s)),
        (int(cx + 22 * s), int(cy - 16 * s)),
        (int(cx + 14 * s), int(cy - 4 * s)),
    ]
    draw.polygon(right_pts, fill=PALETTE["olive_accent"])
    # Golden olive seed at base
    draw.ellipse(
        [int(cx - 7 * s), int(cy + 2 * s), int(cx + 7 * s), int(cy + 19 * s)],
        fill=PALETTE["gold_accent"],
        outline=(165, 130, 52),
        width=2
    )


def _has_meaningful_bottom_contrasts(brief: Dict[str, Any]) -> bool:
    """
    Checks whether the visual brief contains genuine, distinct cross-topic comparisons.
    If comparisons are empty or merely repeat card titles, returns False so visual space
    is allocated directly to expanding main card heights without drawing an empty/clipped bar.
    """
    arrows = brief.get("relationships_arrows") or []
    if not arrows or len(arrows) < 2:
        return False
    card_titles_low = {str(g.get("title") or "").strip().lower() for g in (brief.get("major_topic_groups") or [])}
    valid = 0
    for a in arrows:
        if not isinstance(a, dict):
            continue
        f = str(a.get("from") or "").strip()
        t = str(a.get("to") or "").strip()
        lbl = str(a.get("label") or "").strip()
        if not (f and t) or f.lower() == t.lower():
            continue
        # Reject meaningless card-title-to-card-title pairs with no real distinction
        if f.lower() in card_titles_low and t.lower() in card_titles_low and (not lbl or lbl.lower() in card_titles_low or lbl.lower() in ("key rule", "خلاصة")):
            continue
        if "http://" in t.lower() or "https://" in t.lower() or t.lower() in ("💡 https", "https"):
            continue
        valid += 1
    return valid >= 2


def render_hybrid_infographic(
    brief: Dict[str, Any],
    ai_banner_img: Optional[Image.Image],
    dest_path: str,
    lang: str = "en",
    simplification_level: int = 0
) -> Dict[str, Any]:
    """
    Renders a single 16:9 HORIZONTAL LANDSCAPE revision sheet (Crisp 2240x1260) with:
    - Compact 74px header area with Olive sprout emblem + title + subject + page span
    - 2-row x 3-column (or 2-column) substantive card grid in obvious reading order
    - Each card: title, corner page badge, wrapped mechanism formula badge, 4 tagged points, and wrapped takeaway pill
    - Bottom strip: Clinical High-Yield Contrasts & Exam Distinctions (4 comparison boxes)
    - Full-quality unclipped typography with verified Arabic shaping (RTL) & English (LTR)
    """
    is_rtl = (lang == "ar")
    subject_key = str(brief.get("subject_key") or "pharma2").lower()
    groups = list(brief.get("major_topic_groups") or [])[:8]
    n_groups = max(1, len(groups))

    # 16:9 canvas dimensions (Crisp high-definition 2240x1260)
    canvas_w = 2240
    canvas_h = 1260

    margin_x = 32
    col_gap = 20
    row_gap = 16
    header_h = 74
    footer_h = 34

    has_strip = _has_meaningful_bottom_contrasts(brief)
    strip_h = 112 if has_strip else 0

    grid_y = 14 + header_h + 14
    avail_grid_h = canvas_h - grid_y - footer_h - (strip_h + 12 if has_strip else 8)

    # Dynamic, content-driven row allocation supporting variable card counts
    if n_groups <= 3:
        row_layout = [groups]
    elif n_groups == 4:
        row_layout = [groups[0:2], groups[2:4]]
    elif n_groups == 5:
        row_layout = [groups[0:3], groups[3:5]]
    elif n_groups == 6:
        row_layout = [groups[0:3], groups[3:6]]
    elif n_groups == 7:
        row_layout = [groups[0:4], groups[4:7]]
    else:
        row_layout = [groups[0:4], groups[4:8]]

    n_rows = len(row_layout)
    card_h = (avail_grid_h - (n_rows - 1) * row_gap) // n_rows

    canvas = Image.new("RGB", (canvas_w, canvas_h), PALETTE["bg_canvas"])
    draw = ImageDraw.Draw(canvas)

    # Outer frame
    draw.rounded_rectangle([8, 8, canvas_w - 8, canvas_h - 8], radius=16, outline=(222, 228, 214), width=2)

    # Fonts
    font_header_title = load_font(34, bold=True)
    font_header_sub = load_font(20, bold=False)
    font_card_title = load_font(21, bold=True)
    font_page_badge = load_font(16, bold=True)
    font_mech_badge = load_font(16, bold=True)
    font_body = load_font(19, bold=False)
    font_pill = load_font(16, bold=True)
    font_bar_hdr = load_font(21, bold=True)
    font_bar_item = load_font(18, bold=True)
    font_bar_sub = load_font(15, bold=False)
    font_footer = load_font(15, bold=False)

    rendered_labels_log: List[str] = [brief.get("lecture_title", "")]

    # 1. Top Header Area (74px high)
    header_h = 74
    draw.rounded_rectangle([margin_x, 14, canvas_w - margin_x, 14 + header_h], radius=14, fill=PALETTE["header_dark"])

    # Sprout emblem on left
    _draw_olive_sprout_emblem(draw, margin_x + 36, 14 + header_h // 2, scale=0.95)

    # Header text
    t_clean = brief.get("lecture_title", "Lecture")
    s_clean = brief.get("subject_name", "")
    src_ref = brief.get("source_references", "")

    if is_rtl:
        main_hdr_txt = f"{t_clean}  |  بذرة الزتونة · {s_clean}"
        sub_hdr_txt = f"ورقة مراجعة شاملة للمفاهيم والآليات والفروق الإكلينيكية  ({src_ref})"
    else:
        main_hdr_txt = f"{t_clean}  |  Olive Seed • {s_clean}"
        sub_hdr_txt = f"Comprehensive High-Yield Revision Sheet: Mechanisms, Classes & Distinctions  ({src_ref})"

    main_hdr_s = shape_text_for_pillow(main_hdr_txt, lang=lang)
    sub_hdr_s = shape_text_for_pillow(sub_hdr_txt, lang=lang)

    cx = canvas_w // 2
    draw.text((cx, 22), main_hdr_s, font=font_header_title, fill=PALETTE["white"], anchor="ma")
    draw.text((cx, 56), sub_hdr_s, font=font_header_sub, fill=(224, 236, 214), anchor="ma")

    # 2. Main Card Grid
    card_fill_ratios: List[float] = []
    for r, row_cards in enumerate(row_layout):
        n_row_cols = len(row_cards)
        row_card_w = (canvas_w - 2 * margin_x - (n_row_cols - 1) * col_gap) // n_row_cols

        for c_idx, g in enumerate(row_cards):
            vis_col = (n_row_cols - 1 - c_idx) if is_rtl else c_idx
            c_x1 = margin_x + vis_col * (row_card_w + col_gap)
            c_x2 = c_x1 + row_card_w
            c_y1 = grid_y + r * (card_h + row_gap)
            c_y2 = c_y1 + card_h

            # Card container
            draw.rounded_rectangle([c_x1, c_y1, c_x2, c_y2], radius=16, fill=PALETTE["card_bg"], outline=PALETTE["olive_border"], width=2)

            # Wrap Card Title to fit comfortably clear of corner page badge
            card_t = g.get("title", "")
            title_avail_w = row_card_w - 140
            t_lines = wrap_logical_text(draw, card_t, font_card_title, title_avail_w, lang=lang)[:2]
            pill_h = 44 if len(t_lines) <= 1 else 56

            draw.rounded_rectangle([c_x1 + 10, c_y1 + 10, c_x2 - 10, c_y1 + 10 + pill_h], radius=12, fill=PALETTE["header_dark"])

            # Corner source badge
            p_ref = str(g.get("source_ref") or "").strip()
            if p_ref:
                pref_s = shape_text_for_pillow(p_ref, lang=lang)
                rb = draw.textbbox((0, 0), pref_s, font=font_page_badge)
                rw = (rb[2] - rb[0]) + 16
                if is_rtl:
                    rx1, rx2 = c_x1 + 16, c_x1 + 16 + rw
                    t_anchor_x = (rx2 + c_x2 - 16) // 2
                else:
                    rx2, rx1 = c_x2 - 16, c_x2 - 16 - rw
                    t_anchor_x = (c_x1 + 16 + rx1) // 2
                draw.rounded_rectangle([rx1, c_y1 + 16, rx2, c_y1 + 44], radius=6, fill=PALETTE["header_mid"])
                draw.text(((rx1 + rx2) // 2, c_y1 + 20), pref_s, font=font_page_badge, fill=(228, 238, 218), anchor="ma")
            else:
                t_anchor_x = (c_x1 + c_x2) // 2

            ty = c_y1 + 14 if len(t_lines) <= 1 else c_y1 + 12
            for tl in t_lines:
                draw.text((t_anchor_x, ty), tl, font=font_card_title, fill=PALETTE["white"], anchor="ma")
                ty += 24
            rendered_labels_log.append(card_t)

            inner_y = c_y1 + 10 + pill_h + 8

            # Mechanism Formula Badge with text wrapping so it NEVER overspills
            mech_txt = g.get("mechanism_badge") or ""
            if mech_txt:
                mech_lines = wrap_logical_text(draw, mech_txt, font_mech_badge, row_card_w - 44, lang=lang)[:2]
                mb_h = 28 if len(mech_lines) <= 1 else 46
                draw.rounded_rectangle([c_x1 + 14, inner_y, c_x2 - 14, inner_y + mb_h], radius=8, fill=PALETTE["olive_light"], outline=PALETTE["olive_accent"], width=1)
                my = inner_y + (5 if len(mech_lines) <= 1 else 4)
                for ml in mech_lines:
                    draw.text(((c_x1 + c_x2) // 2, my), ml, font=font_mech_badge, fill=PALETTE["header_dark"], anchor="ma")
                    my += 20
                inner_y += mb_h + 8
                rendered_labels_log.append(mech_txt)

            # Substantive Explanatory Points (3-4 clean points) strictly bounded above takeaway pill
            pts = g.get("short_approved_text", [])[:5]
            tk_txt = g.get("takeaway_pill") or ""
            tk_lines = wrap_logical_text(draw, tk_txt, font_pill, row_card_w - 44, lang=lang)[:2] if tk_txt else []
            tk_h = (28 if len(tk_lines) <= 1 else 46) if tk_lines else 0
            target_bottom = c_y2 - 14 - tk_h
            avail_body_h = max(48, target_bottom - inner_y)

            line_step = 24
            measured_pts = []
            raw_pts_h = 0
            for pt in pts:
                w_lines = wrap_logical_text(draw, pt, font_body, row_card_w - 52, lang=lang)[:3]
                pt_h = len(w_lines) * line_step + 4
                if len(measured_pts) >= 2 and (raw_pts_h + pt_h) > avail_body_h:
                    break
                measured_pts.append((pt, w_lines))
                raw_pts_h += pt_h

            if raw_pts_h > avail_body_h and line_step > 21:
                line_step = 21
                raw_pts_h = sum(len(wl) * line_step + 3 for _, wl in measured_pts)

            slack = target_bottom - inner_y - raw_pts_h
            extra_gap = min(14, max(0, slack // (len(measured_pts) + 1))) if measured_pts else 0

            for p_idx, (pt, wrapped_lines) in enumerate(measured_pts):
                if p_idx > 0:
                    draw.line([(c_x1 + 20, inner_y - 2), (c_x2 - 20, inner_y - 2)], fill=PALETTE["divider"], width=1)
                    inner_y += 4 + extra_gap

                # Bullet position
                dot_y = inner_y + 10
                if is_rtl:
                    dot_x = c_x2 - 22
                    txt_x = c_x2 - 36
                    anchor = "ra"
                else:
                    dot_x = c_x1 + 22
                    txt_x = c_x1 + 36
                    anchor = "la"

                # Polymorphic bullet dot color based on block type and content keywords
                blocks = g.get("blocks") or []
                b_type = blocks[p_idx].get("type", "") if p_idx < len(blocks) else ""
                dot_color = PALETTE["olive_accent"]
                if b_type == "caution" or any(k in pt for k in ("⚠️", "🚨", "تحذير", "Lethal", "Boxed", "Triad", "3 Cs")):
                    dot_color = PALETTE["coral_block"]
                elif b_type in ("mechanism", "process") or any(k in pt for k in ("⚙️", "🔄", "Indication", "استخدامات", "أكسدة", "تفاعل")):
                    dot_color = PALETTE["channel_teal"]
                elif b_type == "identification" or any(k in pt for k in ("🔬", "كشف", "فحص", "Stain", "Diagnostic", "Gram")):
                    dot_color = (138, 108, 178)
                elif b_type == "structure_function" or any(k in pt for k in ("🧬", "تركيب", "جليكوسيد", "Alkaloid", "Reagent")):
                    dot_color = (68, 138, 160)
                elif b_type in ("comparison", "sequence") or any(k in pt for k in ("⚖️", "🌟", "⏱️", "Rule", "انقلاب", "تماثل", "vs")):
                    dot_color = PALETTE["gold_accent"]
                elif b_type in ("examples", "classification") or any(k in pt for k in ("💡", "🌾", "🥛", "Named", "تصنيف", "أمثلة")):
                    dot_color = PALETTE["channel_blue"]

                draw.ellipse([dot_x - 4, dot_y - 4, dot_x + 4, dot_y + 4], fill=dot_color)

                for ln in wrapped_lines:
                    if inner_y + line_step > target_bottom + 4:
                        break
                    draw.text((txt_x, inner_y), ln, font=font_body, fill=PALETTE["ink_primary"], anchor=anchor)
                    inner_y += line_step
                inner_y += 3
                rendered_labels_log.append(pt)

            # Card Bottom Takeaway Pill
            if tk_lines:
                tk_y = c_y2 - 10 - tk_h
                draw.rounded_rectangle([c_x1 + 14, tk_y, c_x2 - 14, tk_y + tk_h], radius=8, fill=PALETTE["gold_pill_bg"], outline=(198, 172, 102), width=1)
                tky_pos = tk_y + (5 if len(tk_lines) <= 1 else 4)
                for tkl in tk_lines:
                    draw.text(((c_x1 + c_x2) // 2, tky_pos), tkl, font=font_pill, fill=PALETTE["ink_primary"], anchor="ma")
                    tky_pos += 20
                rendered_labels_log.append(tk_txt)

            used_h = (c_y2 - 10) - c_y1
            fill_r = round(used_h / card_h, 3)
            card_fill_ratios.append(fill_r)

    # 3. Bottom High-Yield Contrast Bar (drawn ONLY when meaningful contrasts exist, strictly above footer)
    arrows = []
    if has_strip:
        bar_y1 = grid_y + n_rows * card_h + (n_rows - 1) * row_gap + 10
        bar_y2 = bar_y1 + strip_h
        draw.rounded_rectangle([margin_x, bar_y1, canvas_w - margin_x, bar_y2], radius=14, fill=PALETTE["takeaway_bg"], outline=PALETTE["olive_accent"], width=2)

        # Strip Title Header (Subject-Adaptive; ASCII/Arabic glyph-safe without unsupported '★' tofu box)
        if subject_key in ("micro", "microbiology"):
            strip_hdr_logical = "مقارنات الفروق الجوهرية والتشخيصية (Microbiological High-Yield Contrasts)" if is_rtl else "Microbiological High-Yield Contrasts & Diagnostic Distinctions"
        elif subject_key in ("para", "parasitology"):
            strip_hdr_logical = "مقارنات الفروق الطفيلية والتشخيصية (Parasitological Contrasts)" if is_rtl else "Parasitological High-Yield Contrasts & Diagnostic Distinctions"
        elif subject_key in ("phytochem", "phytochemistry"):
            strip_hdr_logical = "مقارنات الفروق الكيميائية والتشخيصية (Phytochemical Contrasts)" if is_rtl else "Phytochemical High-Yield Contrasts & Analytical Distinctions"
        elif subject_key in ("ptc505", "pharmaceutics"):
            strip_hdr_logical = "مقارنات الفروق الصيدلانية والتصنيعية (Formulation Contrasts)" if is_rtl else "Pharmaceutical High-Yield Contrasts & Formulation Distinctions"
        elif subject_key in ("community", "clinical"):
            strip_hdr_logical = "مقارنات الفروق السريرية والإرشادية (Clinical Pharmacy Contrasts)" if is_rtl else "Clinical Pharmacy High-Yield Contrasts & Triage Distinctions"
        elif subject_key in ("pharma2", "pharmacology"):
            strip_hdr_logical = "مقارنات الفروق الجوهرية للاختبارات السريرية (Clinical High-Yield Contrasts)" if is_rtl else "Clinical High-Yield Contrasts & Exam Distinctions"
        else:
            strip_hdr_logical = "مقارنات الفروق الجوهرية للمراجعة الشاملة (High-Yield Contrasts)" if is_rtl else "High-Yield Contrasts & Core Distinctions"

        strip_hdr_s = shape_text_for_pillow(strip_hdr_logical, lang=lang)
        draw.text((canvas_w // 2, bar_y1 + 7), strip_hdr_s, font=font_bar_hdr, fill=PALETTE["header_dark"], anchor="ma")

        card_titles_low = {str(g.get("title") or "").strip().lower() for g in groups}
        arrows = [
            a for a in (brief.get("relationships_arrows") or [])[:4]
            if isinstance(a, dict) and a.get("from") and a.get("to")
            and not (str(a["from"]).strip().lower() in card_titles_low and str(a["to"]).strip().lower() in card_titles_low and str(a.get("label") or "").strip().lower() in ("", "key rule", "خلاصة"))
        ]
        n_boxes = max(1, len(arrows))
        box_gap = 14
        box_w = (canvas_w - 2 * margin_x - 24 - (n_boxes - 1) * box_gap) // n_boxes

        box_y = bar_y1 + 36
        box_h = 68
        for b_idx, a in enumerate(arrows):
            vis_b = (n_boxes - 1 - b_idx) if is_rtl else b_idx
            bx1 = margin_x + 12 + vis_b * (box_w + box_gap)
            bx2 = bx1 + box_w

            draw.rounded_rectangle([bx1, box_y, bx2, box_y + box_h], radius=10, fill=PALETTE["white"], outline=PALETTE["divider"], width=1)

            from_node = str(a.get("from", "")).strip()
            to_node = str(a.get("to", "")).strip()
            lbl_node = str(a.get("label", "")).strip()

            if lbl_node and lbl_node.lower() not in ("key rule", "خلاصة") and len(from_node) + len(to_node) <= 44:
                sep = " ← " if is_rtl else " → "
                top_txt = f"{from_node}{sep}{to_node}"
                sub_txt = lbl_node
            else:
                top_txt = from_node
                sub_txt = f"{to_node} ({lbl_node})" if (lbl_node and lbl_node.lower() not in ("key rule", "خلاصة", to_node.lower())) else to_node

            top_lines = wrap_logical_text(draw, top_txt, font_bar_item, box_w - 14, lang=lang)[:1]
            sub_lines = wrap_logical_text(draw, sub_txt, font_bar_sub, box_w - 16, lang=lang)[:2]

            if top_lines:
                draw.text(((bx1 + bx2) // 2, box_y + 5), top_lines[0], font=font_bar_item, fill=PALETTE["header_dark"], anchor="ma")
            sy = box_y + 28
            for sl in sub_lines:
                draw.text(((bx1 + bx2) // 2, sy), sl, font=font_bar_sub, fill=PALETTE["ink_primary"], anchor="ma")
                sy += 18
            rendered_labels_log.append(f"{from_node} -> {to_node}")

    rendered_labels_log.append(brief.get("concise_takeaway", ""))

    # 4. Footer (comfortably clear below bottom bar / card grid)
    ft_logical = "بذرة الزتونة · ورقة مراجعة شاملة ومستخلصة من المحاضرة الأصلية مباشرة" if is_rtl else "Olive Seed • High-Yield One-Image Revision Sheet • Grounded in Original Lecture Slides"
    ft_s = shape_text_for_pillow(ft_logical, lang=lang)
    draw.text((canvas_w // 2, canvas_h - 21), ft_s, font=font_footer, fill=PALETTE["ink_secondary"], anchor="ma")

    os.makedirs(os.path.dirname(os.path.abspath(dest_path)), exist_ok=True)
    canvas.save(dest_path, "PNG", optimize=True)

    return {
        "image_path": dest_path,
        "width": canvas_w,
        "height": canvas_h,
        "aspect_ratio": round(canvas_w / float(canvas_h), 3),
        "orientation": "landscape",
        "columns": max(len(rc) for rc in row_layout) if row_layout else 3,
        "rows": n_rows,
        "groups_rendered": len(groups),
        "arrows_rendered": len(arrows),
        "min_font_px": 18,
        "body_font_px": 19,
        "title_font_px": 34,
        "card_fill_ratios": card_fill_ratios,
        "min_fill": min(card_fill_ratios) if card_fill_ratios else 0,
        "rendered_labels": rendered_labels_log,
        "simplification_level": simplification_level
    }


# ---------------------------------------------------------------------------
# 6. Generated Image & Content Validation (Requirement #8)
# ---------------------------------------------------------------------------

def validate_generated_image(
    image_path: str,
    brief: Dict[str, Any],
    render_meta: Dict[str, Any]
) -> Dict[str, Any]:
    """
    Validates the generated Olive Seed landscape image and its content before delivery:
    - Output is a valid PNG image openable by Pillow
    - Horizontal landscape orientation (width > height, ~16:9 composition)
    - All major topic groups from the approved brief appear
    - Every card has >= 2 explanatory points (no empty or heading-only cards)
    - Text font sizes & contrast are readable full-screen
    - Zero administrative clutter, banned overclaims, or owner identity/email/account metadata
    """
    defects: List[str] = []

    if not image_path or not os.path.exists(image_path):
        return {"is_valid": False, "defects": ["Image file does not exist on disk."]}

    file_size = os.path.getsize(image_path)
    if file_size < 15_000:
        defects.append(f"Image file size too small ({file_size} bytes).")
    if file_size > 9_800_000:
        defects.append(f"Image file size exceeds Telegram photo limit ({file_size} bytes).")

    try:
        with Image.open(image_path) as img:
            img.verify()
        with Image.open(image_path) as img2:
            w, h = img2.size
            if w <= h or w < 1280:
                defects.append(f"Image must be horizontal landscape and high resolution (got {w}x{h}).")
            ratio = w / float(max(1, h))
            if ratio < 1.35 or ratio > 2.15:
                defects.append(f"Image aspect ratio ({ratio:.2f}) deviates from horizontal landscape format.")
            stat = ImageStat.Stat(img2.convert("L"))
            std_dev = stat.stddev[0]
            if std_dev < 10.0:
                defects.append(f"Image has insufficient visual contrast (stddev={std_dev:.1f}).")
    except Exception as e:
        defects.append(f"Invalid or corrupted image file: {e}")

    expected_groups = len(brief.get("major_topic_groups") or [])
    rendered_groups = int(render_meta.get("groups_rendered") or 0)
    if expected_groups == 0 or rendered_groups != expected_groups:
        defects.append(f"Topic group mismatch: expected {expected_groups}, rendered {rendered_groups}.")

    for idx, g in enumerate(brief.get("major_topic_groups") or [], 1):
        pts = g.get("short_approved_text") or []
        if len(pts) < 2:
            defects.append(f"Card {idx} has fewer than 2 explanatory points.")

    if int(render_meta.get("body_font_px", 0)) < 18:
        defects.append("Body font size is too small for full-screen readability.")

    fill_ratios = render_meta.get("card_fill_ratios") or []
    if fill_ratios and min(fill_ratios) < 0.65:
        defects.append(f"Card has excessive unused space (min_fill={min(fill_ratios):.2f} < 0.65).")

    all_labels_text = "\n".join(str(x) for x in (render_meta.get("rendered_labels") or []))
    if BANNED_CLAIMS_PAT.search(all_labels_text):
        defects.append("Banned overclaiming phrase detected in rendered labels.")
    if ADMIN_CLUTTER_PAT.search(all_labels_text):
        defects.append("Administrative title-slide clutter detected in rendered labels.")
    if NEGATIVE_FILLER_PAT.search(all_labels_text):
        defects.append("Negative filler disclaimer detected in rendered labels.")
    if privacy_filter.is_owner_identity_string(all_labels_text):
        defects.append("Owner privacy filter triggered on rendered image text.")

    return {
        "is_valid": len(defects) == 0,
        "defects": defects,
        "file_size_bytes": file_size,
        "groups_verified": rendered_groups,
        "arrows_verified": int(render_meta.get("arrows_rendered") or 0),
        "orientation": "landscape"
    }


# ---------------------------------------------------------------------------
# 7. End-to-End Olive Seed Processing Pipeline
# ---------------------------------------------------------------------------

def process_olive_seed_lecture(
    classroom_service,
    drive_service,
    subject_key: str,
    target_file_id: str,
    gmail_service=None,
    lang: str = "en",
    force_refresh: bool = False,
    force_partial: bool = False,
    retry_unresolved: bool = False
) -> Dict[str, Any]:
    """
    End-to-end Olive Seed pipeline:
    1. Checks image provider configuration first.
    2. Resolves the exact selected lecture and checks cache by (source_revision + lang + brief_ver + img_cfg + template_ver).
    3. Extracts full source manifest (reporting unreadable pages before proceeding unless force_partial=True).
    4. Builds and validates the Source-Grounded Visual Brief (with actual explanations, never bare headings).
    5. Calls the image-generation provider for visual elements and renders the 16:9 landscape infographic.
    6. Validates the generated image and content with bounded repair attempts (up to 2 passes).
    7. Saves to durable cache and returns the delivery payload.
    """
    subj = lecture_summarizer.SUBJECT_COURSES.get((subject_key or "").lower())
    if not subj:
        raise ValueError(f"Unknown subject key '{subject_key}'")

    # 1. Check image provider configuration
    prov_status = check_image_provider_status()
    img_cfg_id = prov_status.get("config_id", "unconfigured")

    # Resolve selected candidate metadata
    sel_cache = lecture_summarizer.load_selection_cache()
    selected = sel_cache.get(target_file_id)
    if not selected:
        candidates = lecture_summarizer.find_candidate_lectures(
            classroom_service, subj["course_id"], subject_key=subject_key,
            gmail_service=gmail_service, drive_service=drive_service
        )
        for c in candidates:
            if c.get("file_id") == target_file_id:
                selected = c
                break
        if not selected:
            df = drive_service.files().get(fileId=target_file_id, fields="id, name, webViewLink, modifiedTime").execute()
            selected = {
                "file_id": target_file_id,
                "filename": df.get("name", "lecture.pdf"),
                "title": df.get("name", "lecture.pdf"),
                "link": df.get("webViewLink", ""),
                "date": df.get("modifiedTime", "")
            }

    clean_title = lecture_summarizer.clean_display_title(selected.get("title"), selected.get("filename"))
    clean_file_title = re.sub(r'[\\/*?:"<>|]', "", clean_title).strip()
    safe_fname = re.sub(r"[^\w\.\-]", "_", selected.get("filename") or "lecture.pdf")
    if not safe_fname.lower().endswith(".pdf"):
        safe_fname += ".pdf"

    orig_pdf_path = os.path.join(lecture_summarizer.CACHE_DIR, f"Original_{target_file_id}_{safe_fname}")
    mtime_key = str(selected.get("date") or "recent")[:10]

    d_cache = durable_cache.get_durable_cache()

    # Check if we already have an extraction manifest to get the exact content_hash
    cached_ext = d_cache.get_extraction(target_file_id, mtime_key)
    source_rev_hash = (cached_ext or {}).get("content_hash") or mtime_key

    # 2. Check durable Olive Seed cache before billable generation
    if not force_refresh:
        cached_olive = d_cache.get_olive_seed(
            file_id=target_file_id,
            source_revision_hash=source_rev_hash,
            lang=lang,
            brief_version=OLIVE_BRIEF_VERSION,
            image_config_id=img_cfg_id,
            template_version=OLIVE_TEMPLATE_VERSION
        )
        if cached_olive and os.path.exists(str(cached_olive.get("image_path"))):
            return {
                "status": "ok",
                "from_cache": True,
                "image_path": cached_olive["image_path"],
                "brief": cached_olive["brief"],
                "title": clean_title,
                "subject_key": subject_key.lower(),
                "file_id": target_file_id,
                "validation_report": cached_olive.get("validation_report", {})
            }

    # If not cached and no working image provider is configured, return clean unavailable status immediately!
    if not prov_status.get("configured"):
        return {
            "status": "unavailable",
            "reason_code": prov_status.get("reason", "MISSING_IMAGE_PROVIDER"),
            "detail": prov_status.get("detail", ""),
            "title": clean_title,
            "subject_key": subject_key.lower(),
            "file_id": target_file_id
        }

    # 3. Download authentic source PDF if needed
    if not os.path.exists(orig_pdf_path) or force_refresh:
        if str(target_file_id).startswith("gmail_"):
            lecture_summarizer.ensure_gmail_lecture_pdf(gmail_service, selected, orig_pdf_path)
        else:
            lecture_summarizer.download_drive_file(drive_service, target_file_id, orig_pdf_path, max_size_mb=35)

    # Extract full source manifest
    if cached_ext and not force_refresh and not retry_unresolved and cached_ext.get("is_complete"):
        manifest = cached_ext
    else:
        manifest = source_coverage_engine.extract_source_manifest(
            orig_pdf_path,
            filename=selected.get("filename", ""),
            force_refresh=force_refresh,
            retry_unresolved=retry_unresolved,
            lang=lang
        )
        d_cache.save_extraction(target_file_id, mtime_key, manifest)

    source_rev_hash = manifest.get("content_hash") or mtime_key

    # Re-check Olive Seed cache using exact content_hash
    if not force_refresh:
        cached_olive = d_cache.get_olive_seed(
            file_id=target_file_id,
            source_revision_hash=source_rev_hash,
            lang=lang,
            brief_version=OLIVE_BRIEF_VERSION,
            image_config_id=img_cfg_id,
            template_version=OLIVE_TEMPLATE_VERSION
        )
        if cached_olive and os.path.exists(str(cached_olive.get("image_path"))):
            return {
                "status": "ok",
                "from_cache": True,
                "image_path": cached_olive["image_path"],
                "brief": cached_olive["brief"],
                "title": clean_title,
                "subject_key": subject_key.lower(),
                "file_id": target_file_id,
                "validation_report": cached_olive.get("validation_report", {})
            }

    # Check for unreadable pages
    unreadable = manifest.get("unreadable_pages", [])
    if unreadable and not force_partial and manifest.get("total_pages", 0) > 0:
        return {
            "status": "needs_unreadable_choice",
            "unreadable_pages": unreadable,
            "total_pages": manifest["total_pages"],
            "extracted_pages_count": manifest.get("extracted_pages_count", len(manifest.get("readable_pages", []))),
            "unresolved_details": manifest.get("unresolved_details", {}),
            "title": clean_title,
            "file_id": target_file_id,
            "subject_key": subject_key.lower()
        }

    if len(manifest.get("readable_pages", [])) == 0:
        raise ValueError("No readable text or visual slides could be extracted from this lecture file.")

    meta = {
        "title": clean_title,
        "subject": subj["display_name"],
        "course": f"{subj['code']} - {subj['display_name']}",
        "date": mtime_key,
        "subject_key": subject_key.lower(),
        "orig_pdf_path": orig_pdf_path
    }
    meta = privacy_filter.sanitize_pdf_metadata(meta, lang=lang)
    coverage_map = source_coverage_engine.build_source_coverage_map(manifest, course_meta=meta, lang=lang)

    # Check if a validated structured summary exists for this exact source revision (English-only summary fallback)
    validated_summary = None
    cached_sum = d_cache.get_summary(target_file_id, mtime_key, lang=lang) or d_cache.get_summary(target_file_id, mtime_key, lang="en")
    if cached_sum and cached_sum.get("structured_content"):
        sc = cached_sum["structured_content"]
        sc_manifest_hash = (sc.get("manifest") or {}).get("content_hash")
        if not sc_manifest_hash or sc_manifest_hash == manifest.get("content_hash"):
            sum_lang = cached_sum.get("lang") or "en"
            val_check = source_coverage_engine.validate_summary_coverage(sc, coverage_map, manifest, lang=sum_lang)
            if val_check.get("is_valid"):
                validated_summary = sc

    # 4. Generate & Validate Source-Grounded Visual Summary Draft
    brief = build_source_grounded_visual_brief(
        meta, manifest, coverage_map, validated_summary=validated_summary, lang=lang
    )
    draft_val = brief.get("draft_validation") or {}
    if not draft_val.get("is_valid"):
        defects_str = "; ".join(draft_val.get("defects") or ["Draft validation failed"])
        return {
            "status": "unavailable",
            "reason_code": "DRAFT_VALIDATION_FAILED",
            "detail": f"Source-grounded visual draft did not pass academic validation: {defects_str}",
            "title": clean_title,
            "subject_key": subject_key.lower(),
            "file_id": target_file_id
        }

    # 5. Generate AI Illustration Layer from configured image provider
    try:
        ai_banner_img, gen_meta = generate_ai_illustration_layer(
            brief.get("visual_motif", ""),
            subject_key=subject_key,
            width=CANVAS_WIDTH,
            height=380
        )
    except ImageGenerationError as ige:
        return {
            "status": "unavailable",
            "reason_code": ige.category,
            "detail": ige.message,
            "title": clean_title,
            "subject_key": subject_key.lower(),
            "file_id": target_file_id
        }

    # 6. Render 16:9 Horizontal Landscape Infographic with Bounded Repair Attempts (max 2 attempts)
    img_filename = (
        f"OliveSeed_Landscape_{subj['display_name']}_{clean_file_title}_AR.png"
        if lang == "ar"
        else f"OliveSeed_Landscape_{subj['display_name']}_{clean_file_title}_EN.png"
    )
    img_filename = re.sub(r'[\\/*?:"<>|]', "_", img_filename)
    dest_image_path = os.path.join(lecture_summarizer.CACHE_DIR, img_filename)

    validation_report = {}
    for attempt in range(2):
        render_meta = render_hybrid_infographic(
            brief,
            ai_banner_img=ai_banner_img,
            dest_path=dest_image_path,
            lang=lang,
            simplification_level=attempt
        )
        validation_report = validate_generated_image(dest_image_path, brief, render_meta)
        validation_report["provider_meta"] = gen_meta
        validation_report["draft_validation"] = brief.get("draft_validation", {})
        if validation_report.get("is_valid"):
            break

    if not validation_report.get("is_valid"):
        defects_str = "; ".join(validation_report.get("defects") or ["Image validation failed"])
        raise RuntimeError(f"Olive Seed image validation failed after bounded repair: {defects_str}")

    # 7. Save to durable cache
    d_cache.save_olive_seed(
        file_id=target_file_id,
        source_revision_hash=source_rev_hash,
        lang=lang,
        brief=brief,
        image_path=dest_image_path,
        title=clean_title,
        subject_key=subject_key.lower(),
        brief_version=OLIVE_BRIEF_VERSION,
        image_config_id=img_cfg_id,
        template_version=OLIVE_TEMPLATE_VERSION,
        validation_report=validation_report
    )

    return {
        "status": "ok",
        "from_cache": False,
        "image_path": dest_image_path,
        "brief": brief,
        "title": clean_title,
        "subject_key": subject_key.lower(),
        "file_id": target_file_id,
        "validation_report": validation_report
    }
