import os
import sys
import re
import html
import unicodedata

PDF_RENDERER_VERSION = "v3_simplistic_clean"
_SUPPORTED_GLYPH_CODES = set()
_CANONICAL_TOUNICODE_INSTALLED = False

from reportlab.lib.pagesizes import A4
from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.platypus import (
    Flowable, SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, PageBreak, KeepTogether, HRFlowable
)
from reportlab.pdfgen import canvas

_OriginalParagraph = Paragraph

# Map Arabic Presentation Forms (B + common Ligatures) back to canonical U+0621-064A for ToUnicode CMaps.
_PRES_TO_CANON_ARABIC = {
    0xFE80: "\u0621", 0xFE81: "\u0622", 0xFE82: "\u0622",
    0xFE83: "\u0623", 0xFE84: "\u0623", 0xFE85: "\u0624", 0xFE86: "\u0624",
    0xFE87: "\u0625", 0xFE88: "\u0625", 0xFE89: "\u0626", 0xFE8A: "\u0626",
    0xFE8B: "\u0626", 0xFE8C: "\u0626", 0xFE8D: "\u0627", 0xFE8E: "\u0627",
    0xFE8F: "\u0628", 0xFE90: "\u0628", 0xFE91: "\u0628", 0xFE92: "\u0628",
    0xFE93: "\u0629", 0xFE94: "\u0629", 0xFE95: "\u062A", 0xFE96: "\u062A",
    0xFE97: "\u062A", 0xFE98: "\u062A", 0xFE99: "\u062B", 0xFE9A: "\u062B",
    0xFE9B: "\u062B", 0xFE9C: "\u062B", 0xFE9D: "\u062C", 0xFE9E: "\u062C",
    0xFE9F: "\u062C", 0xFEA0: "\u062C", 0xFEA1: "\u062D", 0xFEA2: "\u062D",
    0xFEA3: "\u062D", 0xFEA4: "\u062D", 0xFEA5: "\u062E", 0xFEA6: "\u062E",
    0xFEA7: "\u062E", 0xFEA8: "\u062E", 0xFEA9: "\u062F", 0xFEAA: "\u062F",
    0xFEAB: "\u0630", 0xFEAC: "\u0630", 0xFEAD: "\u0631", 0xFEAE: "\u0631",
    0xFEAF: "\u0632", 0xFEB0: "\u0632", 0xFEB1: "\u0633", 0xFEB2: "\u0633",
    0xFEB3: "\u0633", 0xFEB4: "\u0633", 0xFEB5: "\u0634", 0xFEB6: "\u0634",
    0xFEB7: "\u0634", 0xFEB8: "\u0634", 0xFEB9: "\u0635", 0xFEBA: "\u0635",
    0xFEBB: "\u0635", 0xFEBC: "\u0635", 0xFEBD: "\u0636", 0xFEBE: "\u0636",
    0xFEBF: "\u0636", 0xFEC0: "\u0636", 0xFEC1: "\u0637", 0xFEC2: "\u0637",
    0xFEC3: "\u0637", 0xFEC4: "\u0637", 0xFEC5: "\u0638", 0xFEC6: "\u0638",
    0xFEC7: "\u0638", 0xFEC8: "\u0638", 0xFEC9: "\u0639", 0xFECA: "\u0639",
    0xFECB: "\u0639", 0xFECC: "\u0639", 0xFECD: "\u063A", 0xFECE: "\u063A",
    0xFECF: "\u063A", 0xFED0: "\u063A", 0xFED1: "\u0641", 0xFED2: "\u0641",
    0xFED3: "\u0641", 0xFED4: "\u0641", 0xFED5: "\u0642", 0xFED6: "\u0642",
    0xFED7: "\u0642", 0xFED8: "\u0642", 0xFED9: "\u0643", 0xFEDA: "\u0643",
    0xFEDB: "\u0643", 0xFEDC: "\u0643", 0xFEDD: "\u0644", 0xFEDE: "\u0644",
    0xFEDF: "\u0644", 0xFEE0: "\u0644", 0xFEE1: "\u0645", 0xFEE2: "\u0645",
    0xFEE3: "\u0645", 0xFEE4: "\u0645", 0xFEE5: "\u0646", 0xFEE6: "\u0646",
    0xFEE7: "\u0646", 0xFEE8: "\u0646", 0xFEE9: "\u0647", 0xFEEA: "\u0647",
    0xFEEB: "\u0647", 0xFEEC: "\u0647", 0xFEED: "\u0648", 0xFEEE: "\u0648",
    0xFEEF: "\u0649", 0xFEF0: "\u0649", 0xFEF1: "\u064A", 0xFEF2: "\u064A",
    0xFEF3: "\u064A", 0xFEF4: "\u064A",
    0xFEF5: "\u0644\u0622", 0xFEF6: "\u0644\u0622",
    0xFEF7: "\u0644\u0623", 0xFEF8: "\u0644\u0623",
    0xFEF9: "\u0644\u0625", 0xFEFA: "\u0644\u0625",
    0xFEFB: "\u0644\u0627", 0xFEFC: "\u0644\u0627",
}


def _install_canonical_tounicode():
    """Patch ReportLab ToUnicode CMap generation once so copied Arabic is canonical U+0621-064A."""
    global _CANONICAL_TOUNICODE_INSTALLED
    if _CANONICAL_TOUNICODE_INSTALLED:
        return
    try:
        import reportlab.pdfbase.ttfonts as rl_tt

        def _canonical_tounicode_cmap(fontname, subset):
            bf = []
            for i, v in enumerate(subset):
                canon = _PRES_TO_CANON_ARABIC.get(v)
                hex_dst = "".join(f"{ord(c):04X}" for c in canon) if canon else f"{v:04X}"
                bf.append(f"<{i:02X}> <{hex_dst}>")
            cmap = [
                "/CIDInit /ProcSet findresource begin",
                "12 dict begin",
                "begincmap",
                "/CIDSystemInfo",
                f"<< /Registry ({fontname})",
                f"/Ordering ({fontname})",
                "/Supplement 0",
                ">> def",
                f"/CMapName /{fontname} def",
                "/CMapType 2 def",
                "1 begincodespacerange",
                "<00> <%02X>" % (len(subset) - 1),
                "endcodespacerange",
                "%d beginbfchar" % len(bf),
            ] + bf + [
                "endbfchar",
                "endcmap",
                "CMapName currentdict /CMap defineresource pop",
                "end",
                "end",
            ]
            return "\n".join(cmap)

        rl_tt.makeToUnicodeCMap = _canonical_tounicode_cmap
        _CANONICAL_TOUNICODE_INSTALLED = True
    except Exception:
        pass


_RTL_RUN_SPLIT_RE = re.compile(
    r"([\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFE70-\uFEFF]+(?:\s+[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFE70-\uFEFF]+)*)"
)
_INLINE_TAG_RE = re.compile(r"(<br\s*/?>|</?[biu]>|<font\b[^>]*>|</font>|<a\b[^>]*>|</a>|<[^>]+>)", re.IGNORECASE)


def _has_logical_arabic(text_str):
    return any(
        ("\u0600" <= ch <= "\u06FF") or ("\u0750" <= ch <= "\u077F") or ("\u08A0" <= ch <= "\u08FF")
        for ch in (text_str or "")
    )


def _has_any_arabic(text_str):
    return any(
        ("\u0600" <= ch <= "\u06FF")
        or ("\u0750" <= ch <= "\u077F")
        or ("\u08A0" <= ch <= "\u08FF")
        or ("\uFE70" <= ch <= "\uFEFF")
        for ch in (text_str or "")
    )


def _is_rtl_char(ch):
    return (
        ("\u0600" <= ch <= "\u06FF")
        or ("\u0750" <= ch <= "\u077F")
        or ("\u08A0" <= ch <= "\u08FF")
        or ("\u0590" <= ch <= "\u05FF")
        or ("\uFE70" <= ch <= "\uFEFF")
    )


def _detect_base_dir(text_str):
    for ch in (text_str or ""):
        if _is_rtl_char(ch):
            return "R"
        if ("A" <= ch <= "Z") or ("a" <= ch <= "z"):
            return "L"
    return "L"


def _has_latin_or_digits(text_str):
    return any(("A" <= ch <= "Z") or ("a" <= ch <= "z") or ("0" <= ch <= "9") for ch in (text_str or ""))


def _parse_rich_spans(markup_text, base_bold=False, base_color=None):
    """Parse lightweight ReportLab inline XML into paragraphs -> styled segments [(text, is_bold, color)]."""
    if base_color is None:
        base_color = colors.HexColor("#1A202C")
    paragraphs = [[]]
    bold_depth = 1 if base_bold else 0
    color_stack = [base_color]

    for tok in _INLINE_TAG_RE.split(str(markup_text or "")):
        if not tok:
            continue
        low = tok.lower()
        if low.startswith("<br"):
            paragraphs.append([])
        elif low == "<b>":
            bold_depth += 1
        elif low == "</b>":
            bold_depth = max(0, bold_depth - 1)
        elif low.startswith("<font"):
            m = re.search(r"color\s*=\s*['\"]([^'\"]+)['\"]", tok, re.IGNORECASE)
            if m:
                try:
                    color_stack.append(colors.HexColor(m.group(1)))
                except Exception:
                    color_stack.append(color_stack[-1])
            else:
                color_stack.append(color_stack[-1])
        elif low == "</font>":
            if len(color_stack) > 1:
                color_stack.pop()
        elif tok.startswith("<") and tok.endswith(">"):
            continue
        else:
            decoded = html.unescape(tok).replace("\u00a0", " ")
            parts = decoded.split("\n")
            for p_idx, part in enumerate(parts):
                if p_idx > 0:
                    paragraphs.append([])
                if part:
                    paragraphs[-1].append((part, bold_depth > 0, color_stack[-1]))
    return paragraphs


def _wrap_logical_lines(plain_text, font_name, font_size, max_width):
    """Wrap logical words into visual top-to-bottom lines measuring shaped Arabic widths."""
    import arabic_reshaper
    from bidi.algorithm import get_display
    from reportlab.pdfbase import pdfmetrics

    out = []
    for para in (plain_text or "").splitlines() or [""]:
        words = para.split(" ")
        cur = ""
        for w in words:
            cand = w if not cur else f"{cur} {w}"
            vis = get_display(arabic_reshaper.reshape(cand)) if _has_any_arabic(cand) else cand
            if pdfmetrics.stringWidth(vis, font_name, font_size) <= max_width or not cur:
                cur = cand
            else:
                out.append(cur)
                cur = w
        if cur or not words:
            out.append(cur)
    return out


class BidiParagraph(Flowable):
    """
    ReportLab Flowable that preserves exact top-to-bottom line wrapping, connected
    Arabic shaping, /ActualText + /ReversedChars tagged spans, and readable logical
    copy-paste order for both standalone RTL paragraphs and mixed English+Arabic text.
    """

    def __init__(self, markup_text, style, bulletText=None, _prewrapped=None):
        super().__init__()
        ensure_arabic_font()
        self.style = style
        self.markup_text = str(markup_text or "")
        self.bulletText = bulletText
        self.font_size = float(getattr(style, "fontSize", 10.5) or 10.5)
        self.leading = float(getattr(style, "leading", self.font_size * 1.45) or (self.font_size * 1.45))
        self.text_color = getattr(style, "textColor", None) or colors.HexColor("#1A202C")
        self.left_indent = float(getattr(style, "leftIndent", 0.0) or 0.0)
        self.right_indent = float(getattr(style, "rightIndent", 0.0) or 0.0)
        self.first_line_indent = float(getattr(style, "firstLineIndent", 0.0) or 0.0)
        self.spaceBefore = float(getattr(style, "spaceBefore", 0.0) or 0.0)
        self.spaceAfter = float(getattr(style, "spaceAfter", 0.0) or 0.0)
        self.alignment = getattr(style, "alignment", 0)

        raw_fname = getattr(style, "fontName", "ArabicFont") or "ArabicFont"
        if "Bold" in raw_fname:
            self.font_reg = "ArabicFont-Bold"
            self.font_bold = "ArabicFont-Bold"
            base_bold = True
        else:
            self.font_reg = "ArabicFont"
            self.font_bold = "ArabicFont-Bold"
            base_bold = False

        if _prewrapped is not None:
            self.prefix_spans = []
            self.body_paragraphs = []
            self.all_body_bold = _prewrapped["all_body_bold"]
            self.base_dir = _prewrapped["base_dir"]
            self.lines = _prewrapped["lines"]
            self.availWidth = _prewrapped.get("availWidth", 400.0)
            self.prefix_width = 0.0
            self.has_prefix = False
            return

        paragraphs = _parse_rich_spans(self.markup_text, base_bold=base_bold, base_color=self.text_color)
        # Peel leading pure-LTR styled prefix spans (e.g. "<b>1-</b> ", "<b>Term:</b> ", bullet)
        self.prefix_spans = []
        self.body_paragraphs = []
        if paragraphs:
            first_para = list(paragraphs[0])
            idx = 0
            while idx < len(first_para) and not _has_any_arabic(first_para[idx][0]):
                txt_s, b_s, col_s = first_para[idx]
                if idx == 0 and (b_s or col_s != self.text_color or txt_s.strip() in ("•", "-", "*")):
                    self.prefix_spans.append((txt_s, b_s, col_s))
                    idx += 1
                    continue
                break
            if self.prefix_spans and idx < len(first_para) and first_para[idx][0].startswith(" "):
                # Attach single separating space to prefix cleanly only if prefix doesn't already end with space
                if not self.prefix_spans[-1][0].endswith(" "):
                    pt, pb, pc = self.prefix_spans[-1]
                    self.prefix_spans[-1] = (pt + " ", pb, pc)
                    first_para[idx] = (first_para[idx][0][1:], first_para[idx][1], first_para[idx][2])
            rest_first = [(t, b, c) for (t, b, c) in first_para[idx:] if t]
            if not rest_first and not paragraphs[1:] and self.prefix_spans:
                # Whole text was styled prefix -> treat as body
                self.body_paragraphs = [self.prefix_spans]
                self.prefix_spans = []
            else:
                self.body_paragraphs = [rest_first] + paragraphs[1:]

        self.has_prefix = bool(self.prefix_spans)
        all_body_spans = [sp for p in self.body_paragraphs for sp in p]
        self.all_body_bold = bool(all_body_spans) and all(b for (_t, b, _c) in all_body_spans)
        if self.all_body_bold and all_body_spans:
            self.body_color = all_body_spans[0][2]
        else:
            self.body_color = self.text_color

        plain_body = "\n".join("".join(t for t, _, _ in p) for p in self.body_paragraphs)
        if self.alignment == 2:
            self.base_dir = "R"
        else:
            self.base_dir = _detect_base_dir(plain_body)

        self.lines = []
        self.availWidth = 400.0
        self.prefix_width = 0.0

    def wrap(self, availWidth, availHeight):
        from reportlab.pdfbase import pdfmetrics

        self.availWidth = float(availWidth or 400.0)
        if not self.lines:
            self.prefix_width = sum(
                pdfmetrics.stringWidth(t, self.font_bold if b else self.font_reg, self.font_size)
                for (t, b, _c) in self.prefix_spans
            )
            body_left = max(
                self.left_indent,
                (self.left_indent + self.first_line_indent + self.prefix_width) if self.has_prefix else self.left_indent,
            )
            max_w = max(40.0, self.availWidth - body_left - self.right_indent)
            body_font = self.font_bold if self.all_body_bold else self.font_reg
            plain_para_texts = ["".join(t for (t, _b, _c) in p) for p in self.body_paragraphs]
            wrapped = []
            for p_text in plain_para_texts:
                wrapped.extend(_wrap_logical_lines(p_text, body_font, self.font_size, max_w))
            self.lines = wrapped or [""]
        return self.availWidth, max(1, len(self.lines)) * self.leading

    def split(self, availWidth, availHeight):
        self.wrap(availWidth, availHeight)
        fit = int(float(availHeight) // self.leading)
        if fit <= 0:
            return []
        if fit >= len(self.lines):
            return [self]
        head_lines = self.lines[:fit]
        tail_lines = self.lines[fit:]
        head = BidiParagraph(self.markup_text, self.style, _prewrapped=None)
        head.prefix_spans = self.prefix_spans
        head.has_prefix = self.has_prefix
        head.prefix_width = self.prefix_width
        head.all_body_bold = self.all_body_bold
        head.body_color = getattr(self, "body_color", self.text_color)
        head.base_dir = self.base_dir
        head.availWidth = self.availWidth
        head.lines = head_lines
        head.spaceAfter = 0.0

        tail = BidiParagraph(
            "",
            self.style,
            _prewrapped={
                "all_body_bold": self.all_body_bold,
                "base_dir": self.base_dir,
                "lines": tail_lines,
                "availWidth": self.availWidth,
            },
        )
        tail.body_color = getattr(self, "body_color", self.text_color)
        tail.spaceBefore = 0.0
        return [head, tail]

    def draw(self):
        import arabic_reshaper
        from bidi.algorithm import get_display
        from reportlab.pdfbase import pdfmetrics

        c = self.canv
        c.saveState()
        t = c.beginText()
        body_font = self.font_bold if self.all_body_bold else self.font_reg
        body_col = getattr(self, "body_color", self.text_color)
        total_h = max(1, len(self.lines)) * self.leading

        x_prefix = max(0.0, self.left_indent + self.first_line_indent)
        body_x_left = max(self.left_indent, x_prefix + self.prefix_width) if self.has_prefix else self.left_indent
        right_edge = max(body_x_left + 20.0, self.availWidth - self.right_indent)

        for idx, line in enumerate(self.lines):
            y = total_h - (idx + 1) * self.leading + (self.leading - self.font_size) * 0.35

            if idx == 0 and self.has_prefix:
                cx = x_prefix
                for pt, pb, pcol in self.prefix_spans:
                    pfont = self.font_bold if pb else self.font_reg
                    t.setFont(pfont, self.font_size)
                    t.setFillColor(pcol)
                    t.setTextTransform(1, 0, 0, 1, cx, y)
                    t.textOut(pt)
                    cx += pdfmetrics.stringWidth(pt, pfont, self.font_size)

            t.setFont(body_font, self.font_size)
            t.setFillColor(body_col)

            if not line:
                continue

            if not _has_any_arabic(line):
                w = pdfmetrics.stringWidth(line, body_font, self.font_size)
                if self.alignment == 1:
                    lx = body_x_left + max(0.0, (right_edge - body_x_left - w) / 2.0)
                elif self.base_dir == "R":
                    lx = max(body_x_left, right_edge - w)
                else:
                    lx = body_x_left
                t.setTextTransform(1, 0, 0, 1, lx, y)
                t.textOut(line)
                continue

            shaped = arabic_reshaper.reshape(line)
            vis = get_display(shaped, base_dir=self.base_dir)
            w_vis = pdfmetrics.stringWidth(vis, body_font, self.font_size)
            if self.base_dir == "R":
                x0 = max(body_x_left, right_edge - w_vis)
            elif self.alignment == 1:
                x0 = body_x_left + max(0.0, (right_edge - body_x_left - w_vis) / 2.0)
            else:
                x0 = body_x_left

            # Pure RTL Arabic line without Latin/digits: emit single tagged span so punctuation + pypdf + copy match 100%
            if self.base_dir == "R" and not _has_latin_or_digits(line):
                utf16_hex = "FEFF" + line.encode("utf-16-be").hex().upper()
                t.setTextTransform(1, 0, 0, 1, x0, y)
                t._code.append(f"/Span <</ActualText <{utf16_hex}>>> BDC /ReversedChars BMC")
                t.textOut(vis)
                t._code.append("EMC EMC")
                continue

            # Mixed line: split visual runs so Arabic runs get canonical /ActualText + /ReversedChars
            runs = []
            pos = 0
            for m in _RTL_RUN_SPLIT_RE.finditer(vis):
                if m.start() > pos:
                    runs.append(("LTR", vis[pos:m.start()]))
                runs.append(("RTL", m.group(1)))
                pos = m.end()
            if pos < len(vis):
                runs.append(("LTR", vis[pos:]))

            positioned = []
            cur_x = x0
            for kind, seg in runs:
                sw = pdfmetrics.stringWidth(seg, body_font, self.font_size)
                positioned.append((kind, seg, cur_x))
                cur_x += sw

            emit_seq = list(reversed(positioned)) if self.base_dir == "R" else positioned
            for kind, seg, rx in emit_seq:
                t.setTextTransform(1, 0, 0, 1, rx, y)
                if kind == "RTL":
                    canon_log = "".join(_PRES_TO_CANON_ARABIC.get(ord(ch), ch) for ch in seg[::-1])
                    utf16_hex = "FEFF" + canon_log.encode("utf-16-be").hex().upper()
                    t._code.append(f"/Span <</ActualText <{utf16_hex}>>> BDC /ReversedChars BMC")
                    t.textOut(seg)
                    t._code.append("EMC EMC")
                else:
                    t.textOut(seg)

        c.drawText(t)
        c.restoreState()


def SafeParagraph(text, style, bulletText=None):
    txt_s = str(text or "")
    if _has_logical_arabic(txt_s):
        try:
            return BidiParagraph(txt_s, style, bulletText=bulletText)
        except Exception:
            pass
    try:
        return _OriginalParagraph(txt_s, style, bulletText=bulletText)
    except Exception:
        plain = re.sub(r"<[^>]+>", "", txt_s)
        return _OriginalParagraph(plain, style, bulletText=bulletText)


Paragraph = SafeParagraph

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


FONTS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fonts")
ARABIC_FONT_REGULAR = os.path.join(FONTS_DIR, "arial.ttf")
ARABIC_FONT_BOLD = os.path.join(FONTS_DIR, "arialbd.ttf")

_arabic_font_registered = False


def ensure_arabic_font():
    """Registers Unicode TrueType fonts (Arial) supporting Latin, Greek, math, and connected Arabic glyphs."""
    global _arabic_font_registered, _SUPPORTED_GLYPH_CODES
    _install_canonical_tounicode()
    if not _arabic_font_registered:
        try:
            from reportlab.pdfbase import pdfmetrics
            from reportlab.pdfbase.ttfonts import TTFont

            reg_path = ARABIC_FONT_REGULAR if os.path.exists(ARABIC_FONT_REGULAR) else "C:\\Windows\\Fonts\\arial.ttf"
            bold_path = ARABIC_FONT_BOLD if os.path.exists(ARABIC_FONT_BOLD) else "C:\\Windows\\Fonts\\arialbd.ttf"

            if os.path.exists(reg_path):
                reg_tt = TTFont("ArabicFont", reg_path)
                pdfmetrics.registerFont(reg_tt)
                if os.path.exists(bold_path):
                    bold_tt = TTFont("ArabicFont-Bold", bold_path)
                    pdfmetrics.registerFont(bold_tt)
                    _SUPPORTED_GLYPH_CODES = set(reg_tt.face.charToGlyph.keys()) & set(bold_tt.face.charToGlyph.keys())
                else:
                    pdfmetrics.registerFont(TTFont("ArabicFont-Bold", reg_path))
                    _SUPPORTED_GLYPH_CODES = set(reg_tt.face.charToGlyph.keys())
                pdfmetrics.registerFontFamily(
                    "ArabicFont",
                    normal="ArabicFont",
                    bold="ArabicFont-Bold",
                    italic="ArabicFont",
                    boldItalic="ArabicFont-Bold"
                )
                _arabic_font_registered = True
        except Exception as e:
            print("Notice: registering Unicode font:", e)


def format_arabic_bidi(text_str):
    """
    Applies arabic_reshaper for connecting Arabic letters and python-bidi for
    bidirectional ordering, while strictly protecting HTML tags (<b>, <i>, <br/>).
    """
    if not text_str:
        return ""
    text_str = str(text_str)
    # Check if Arabic characters are present
    if not any('\u0600' <= c <= '\u06FF' or '\u0750' <= c <= '\u077F' or '\uFB50' <= c <= '\uFDFF' or '\uFE70' <= c <= '\uFEFF' for c in text_str):
        return text_str

    try:
        import arabic_reshaper
        from bidi.algorithm import get_display

        tag_map = {}
        tag_counter = 0

        def repl(m):
            nonlocal tag_counter
            tag = m.group(0)
            token = f"QQTAG{tag_counter}QQ"
            tag_map[token] = tag
            tag_counter += 1
            return token

        tokenized = re.sub(r'<[^>]+>', repl, text_str)
        reshaped = arabic_reshaper.reshape(tokenized)
        bidi_str = get_display(reshaped)
        for token, tag in tag_map.items():
            bidi_str = bidi_str.replace(token, tag)
        bidi_str = re.sub(r'<\s*([a-zA-Z0-9]+)\s*>', r'<\1>', bidi_str)
        bidi_str = re.sub(r'<\s*/\s*([a-zA-Z0-9]+)\s*>', r'</\1>', bidi_str)
        return bidi_str
    except Exception as e:
        print("Arabic bidi notice:", e)
        return text_str


def make_numbered_canvas(header_label, lang="en", header_suffix="LECTURE STUDY COMPANION"):
    class NumberedCanvas(canvas.Canvas):
        """Two-pass canvas to dynamically compute and display 'Page X of Y' in footer."""
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self._saved_page_states = []

        def showPage(self):
            self._saved_page_states.append(dict(self.__dict__))
            self._startPage()

        def save(self):
            num_pages = len(self._saved_page_states)
            for state in self._saved_page_states:
                self.__dict__.update(state)
                self.draw_page_decorations(num_pages)
                super().showPage()
            super().save()

        def draw_page_decorations(self, page_count):
            self.saveState()
            is_ar = (lang == "ar")
            ensure_arabic_font()
            if _arabic_font_registered:
                f_reg = "ArabicFont"
                f_bold = "ArabicFont-Bold"
            else:
                f_reg = "Helvetica"
                f_bold = "Helvetica-Bold"

            # Header (pages > 1)
            if self._pageNumber > 1:
                self.setFont(f_bold, 8)
                self.setFillColor(colors.HexColor("#718096"))
                if is_ar:
                    h_text = format_arabic_bidi(f"{header_label} • ملخص دراسي شامل")
                    self.drawRightString(A4[0] - 40, A4[1] - 30, h_text)
                else:
                    self.drawString(40, A4[1] - 30, f"{header_label.upper()} • {header_suffix}")
                self.setStrokeColor(colors.HexColor("#E2E8F0"))
                self.setLineWidth(0.5)
                self.line(40, A4[1] - 35, A4[0] - 40, A4[1] - 35)

            # Footer (all pages)
            self.setFont(f_reg, 9)
            self.setFillColor(colors.HexColor("#718096"))
            if is_ar:
                footer_brand = format_arabic_bidi("جامعة القاهرة • كلية الصيدلة • مخصص للمذاكرة الشخصية")
                page_text = format_arabic_bidi(f"صفحة {self._pageNumber} من {page_count}")
                self.drawRightString(A4[0] - 40, 25, footer_brand)
                self.drawString(40, 25, page_text)
            else:
                self.drawString(40, 25, "Cairo University Faculty of Pharmacy • Personal Study Aid")
                page_text = f"Page {self._pageNumber} of {page_count}"
                self.drawRightString(A4[0] - 40, 25, page_text)
            self.setStrokeColor(colors.HexColor("#E2E8F0"))
            self.setLineWidth(0.5)
            self.line(40, 38, A4[0] - 40, 38)
            self.restoreState()
    return NumberedCanvas


_SUB_SUPER_TRANS = str.maketrans(
    "₀₁₂₃₄₅₆₇₈₉₊₋₌₍₎⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾",
    "0123456789+-=()0123456789+-=()"
)

_UNICODE_PUNCT_MAP = {
    "\u2010": "-",   # Hyphen
    "\u2011": "-",   # Non-breaking hyphen (fixes 5-HT2A, alpha-1, half-life)
    "\u2012": "-",   # Figure dash
    "\u2013": "-",   # En dash
    "\u2014": " - ", # Em dash
    "\u2015": " - ", # Horizontal bar
    "\u2212": "-",   # Mathematical minus sign
    "\ufe58": "-",
    "\ufe63": "-",
    "\uff0d": "-",
    "\u00ad": "",    # Soft hyphen
    "\u2018": "'",
    "\u2019": "'",
    "\u201a": "'",
    "\u201b": "'",
    "\u2032": "'",
    "\u02bc": "'",
    "\u201c": '"',
    "\u201d": '"',
    "\u201e": '"',
    "\u201f": '"',
    "\u2033": '"',
    "\u00a0": " ",
    "\u202f": " ",
    "\u2007": " ",
    "\u2008": " ",
    "\u2009": " ",
    "\u200a": " ",
    "\u200b": "",
    "\u200c": "",
    "\u200d": "",
    "\u2060": "",
    "\ufeff": "",
    "\ufffd": "",
    "\u2260": "!=",
    "\u2248": "~",
    "\u223c": "~",
    "\u2194": "<->",
    "\u21d2": "=>",
    "\u2713": "• ",
    "\u2714": "• ",
    "\u2717": "x",
    "\u2718": "x",
    "\u25aa": "• ",
    "\u25ab": "• ",
    "\u25cf": "• ",
    "\u25cb": "o ",
    "\u25c6": "• ",
}


def sanitize_pdf_glyphs(text: str) -> str:
    """
    Normalizes all Unicode hyphens, subscripts, superscripts, Greek/math symbols,
    and strips any character missing from the embedded TrueType font glyph table
    so black boxes (■ / .notdef) can never appear in rendered PDFs.
    """
    if not text:
        return ""
    ensure_arabic_font()
    s = str(text)

    # Repair any pre-existing black box (U+25A0) used in place of a hyphen or receptor symbol
    s = re.sub(r"(?<=[A-Za-z0-9])\u25a0(?=[A-Za-z0-9])", "-", s)
    s = re.sub(r"(?<![A-Za-z0-9])\u25a0(?=[12]\b)", "\u03b1", s)

    # Translate subscripts and superscripts to standard ASCII
    s = s.translate(_SUB_SUPER_TRANS)

    # Replace exotic Unicode dashes, quotes, spaces, and math operators
    for k, v in _UNICODE_PUNCT_MAP.items():
        if k in s:
            s = s.replace(k, v)

    # Strip high-plane emojis after known symbol replacements are applied by caller
    if _SUPPORTED_GLYPH_CODES:
        out_chars = []
        for ch in s:
            code = ord(ch)
            if code in _SUPPORTED_GLYPH_CODES or ch in ("\n", "\r", "\t"):
                out_chars.append(ch)
            elif code >= 0x10000:
                continue
            else:
                decomposed = unicodedata.normalize("NFKD", ch)
                for dc in decomposed:
                    if ord(dc) in _SUPPORTED_GLYPH_CODES:
                        out_chars.append(dc)
        s = "".join(out_chars)
    return s


def format_pdf_text(text, lang="en"):
    """
    Cleans and converts markdown formatting to ReportLab HTML tags:
    - **bold** and __bold__ -> <b>bold</b>
    - *italic* and _italic_ -> <i>italic</i>
    - Escapes unescaped & to &amp;
    - Maps raw emojis and Unicode symbols to clean, font-verified glyphs
    - Applies Arabic bidi and letter reshaping when lang == 'ar'
    """
    if not text:
        return ""
    s = str(text)

    # 1. Escape unescaped ampersands
    s = re.sub(r"&(?!([a-zA-Z]+|#\d+|#x[0-9a-fA-F]+);)", "&amp;", s)

    # 2. Markdown bold: **text** or __text__
    s = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", s)
    s = re.sub(r"__(.+?)__", r"<b>\1</b>", s)

    # 3. Markdown italic: *text* (avoiding lone asterisks)
    s = re.sub(r"(?<!\*)\*([^*]+?)\*(?!\*)", r"<i>\1</i>", s)

    # 4. Symbol replacements (before glyph sanitization strips emojis)
    if lang == "ar":
        symbol_replacements = {
            "📌": "<b>[فكرة أساسية]</b> ",
            "💊": "<b>[معلومة دوائية]</b> ",
            "⚙️": "<b>[آلية العمل]</b> ",
            "⚙": "<b>[آلية العمل]</b> ",
            "⚖️": "<b>[مقارنة]</b> ",
            "⚖": "<b>[مقارنة]</b> ",
            "⚠️": "<b>[تحذير سريري]</b> ",
            "⚠": "<b>[تحذير سريري]</b> ",
            "💡": "<b>[مثال للتقريب]</b> ",
            "✅": "<b>[خلاصة]</b> ",
            "🔑": "<b>[مصطلح أساسي]</b> ",
            "•": "&bull; ",
            "→": "&rarr;",
            "↓": "<br/>&nbsp;&nbsp;&nbsp;&nbsp;&darr;<br/>",
            "✓": "&bull; ",
            "☐": "&#9633;",
        }
    else:
        symbol_replacements = {
            "📌": "<b>[Main Idea]</b> ",
            "💊": "<b>[Drug Info]</b> ",
            "⚙️": "<b>[Mechanism]</b> ",
            "⚙": "<b>[Mechanism]</b> ",
            "⚖️": "<b>[Compare]</b> ",
            "⚖": "<b>[Compare]</b> ",
            "⚠️": "<b>[Caution]</b> ",
            "⚠": "<b>[Caution]</b> ",
            "💡": "<b>[Analogy]</b> ",
            "✅": "<b>[Recap]</b> ",
            "🔑": "<b>[Key Term]</b> ",
            "•": "&bull; ",
            "→": "&rarr;",
            "↓": "<br/>&nbsp;&nbsp;&nbsp;&nbsp;&darr;<br/>",
            "✓": "&bull; ",
            "☐": "&#9633;",
        }
    for sym, rep in symbol_replacements.items():
        s = s.replace(sym, rep)

    # 5. Sanitize all Unicode hyphens, subscripts, Greek letters, and unrenderable glyphs
    s = sanitize_pdf_glyphs(s)
    s = s.replace("■", "&bull; ")
    s = re.sub(r"[\U00010000-\U0010ffff]", "", s).strip()

    if lang == "ar":
        return format_arabic_bidi(s)
    return s


def build_lecture_pdf(output_path, meta, content, lang=None):
    """
    Builds an attractive, beginner-friendly study guide PDF optimized for mobile reading:
    - Supports English and Egyptian Arabic layouts.
    - Single-column layout with comfortable 36pt margins.
    - Large, legible body text (11.5pt with 16.5pt leading).
    - Modular topic cards: Main idea, Key terms, Mechanism flow, Comparisons, Cautions, Analogies, Quick recap.
    - High-yield Revision & Concept Mastery section.
    - Dynamic 'Page X of Y' two-pass canvas footer.
    """
    # Lecture summaries are strictly English-only, LTR format
    lang = "en"
    is_ar = False

    ensure_arabic_font()
    font_regular = "ArabicFont" if _arabic_font_registered else "Helvetica"
    font_bold = "ArabicFont-Bold" if _arabic_font_registered else "Helvetica-Bold"
    align = 2 if is_ar else 0

    import privacy_filter
    meta = privacy_filter.sanitize_pdf_metadata(meta, lang=lang)

    doc = SimpleDocTemplate(
        output_path,
        pagesize=A4,
        leftMargin=36,
        rightMargin=36,
        topMargin=40,
        bottomMargin=45,
        author=meta.get("author", "Cairo University Faculty of Pharmacy"),
        creator=meta.get("creator", "Faculty of Pharmacy Study Bot"),
        title=meta.get("title", "Lecture Study Guide"),
        subject=meta.get("subject", "Pharmacy Lecture Study Guide")
    )

    content_w = A4[0] - 72  # 523.27 pt usable width
    styles = getSampleStyleSheet()

    # Typography styles
    title_style = ParagraphStyle(
        "StudyDocTitle",
        parent=styles["Normal"],
        fontName=font_bold,
        fontSize=20,
        leading=24,
        alignment=align,
        textColor=colors.HexColor("#1A365D"),
        spaceAfter=4
    )
    subtitle_style = ParagraphStyle(
        "StudyDocSubtitle",
        parent=styles["Normal"],
        fontName=font_regular,
        fontSize=10.5,
        leading=15,
        alignment=align,
        textColor=colors.HexColor("#4A5568"),
        spaceAfter=10
    )
    h1_style = ParagraphStyle(
        "StudyH1",
        parent=styles["Heading1"],
        fontName=font_bold,
        fontSize=15,
        leading=19,
        alignment=align,
        textColor=colors.HexColor("#2B6CB0"),
        spaceBefore=14,
        spaceAfter=6,
        keepWithNext=True
    )
    h2_style = ParagraphStyle(
        "StudyH2",
        parent=styles["Heading2"],
        fontName=font_bold,
        fontSize=13,
        leading=17,
        alignment=align,
        textColor=colors.HexColor("#2D3748"),
        spaceBefore=10,
        spaceAfter=4,
        keepWithNext=True
    )
    body_style = ParagraphStyle(
        "StudyBody",
        parent=styles["BodyText"],
        fontName=font_regular,
        fontSize=11.5,
        leading=16.5,
        alignment=align,
        textColor=colors.HexColor("#2D3748"),
        spaceAfter=6
    )
    bullet_style = ParagraphStyle(
        "StudyBullet",
        parent=styles["Normal"],
        fontName=font_regular,
        fontSize=11.5,
        leading=16.5,
        alignment=align,
        textColor=colors.HexColor("#2D3748"),
        leftIndent=0 if is_ar else 15,
        rightIndent=15 if is_ar else 0,
        spaceAfter=4
    )
    mech_step_style = ParagraphStyle(
        "StudyMechStep",
        parent=styles["Normal"],
        fontName=font_regular,
        fontSize=11,
        leading=15.5,
        alignment=align,
        textColor=colors.HexColor("#1A202C"),
        leftIndent=0 if is_ar else 12,
        rightIndent=12 if is_ar else 0,
        spaceAfter=4
    )
    callout_header = ParagraphStyle(
        "CalloutHeader",
        parent=styles["Normal"],
        fontName=font_bold,
        fontSize=11,
        leading=15,
        alignment=align,
        textColor=colors.HexColor("#2C5282")
    )
    caution_header = ParagraphStyle(
        "CautionHeader",
        parent=styles["Normal"],
        fontName=font_bold,
        fontSize=11,
        leading=15,
        alignment=align,
        textColor=colors.HexColor("#9B2C2C")
    )
    analogy_header = ParagraphStyle(
        "AnalogyHeader",
        parent=styles["Normal"],
        fontName=font_bold,
        fontSize=11,
        leading=15,
        alignment=align,
        textColor=colors.HexColor("#22543D")
    )
    table_cell = ParagraphStyle(
        "StudyTableCell",
        parent=styles["Normal"],
        fontName=font_regular,
        fontSize=10,
        leading=14,
        alignment=align,
        textColor=colors.HexColor("#2D3748")
    )
    table_header = ParagraphStyle(
        "StudyTableHeader",
        parent=styles["Normal"],
        fontName=font_bold,
        fontSize=10.5,
        leading=14,
        alignment=align,
        textColor=colors.white
    )

    story = []

    # 1. Title Banner
    clean_title = format_pdf_text(meta.get("title") or "Lecture Study Guide", lang=lang)
    story.append(Paragraph(f"<b>{clean_title}</b>", title_style))

    if is_ar:
        lbl_subj = format_arabic_bidi("المادة:")
        lbl_course = format_arabic_bidi("المقرر:")
        lbl_date = format_arabic_bidi("التاريخ:")
        meta_parts = [
            f"<b>{lbl_subj}</b> {format_pdf_text(meta.get('subject', 'Pharmacy'), lang=lang)}",
            f"<b>{lbl_course}</b> {format_pdf_text(meta.get('course', 'POC502'), lang=lang)}",
            f"<b>{lbl_date}</b> {format_pdf_text(meta.get('date', 'Recent')[:10], lang=lang)}"
        ]
    else:
        meta_parts = [
            f"<b>Subject:</b> {format_pdf_text(meta.get('subject', 'Pharmacy'), lang=lang)}",
            f"<b>Course:</b> {format_pdf_text(meta.get('course', 'POC502'), lang=lang)}",
            f"<b>Date:</b> {format_pdf_text(meta.get('date', 'Recent')[:10], lang=lang)}"
        ]
    story.append(Paragraph(" &nbsp;|&nbsp; ".join(meta_parts), subtitle_style))

    if meta.get("link"):
        if is_ar:
            src_lbl = format_arabic_bidi("المصدر في الكلاس روم:")
            link_txt = format_arabic_bidi("فتح البوست والمرفقات الأصلية")
            link_line = f"<b>{src_lbl}</b> <a href='{meta['link']}' color='#3182CE'><u>{link_txt}</u></a>"
        else:
            link_line = f"<b>Classroom Source:</b> <a href='{meta['link']}' color='#3182CE'><u>Open Original Post &amp; Materials</u></a>"
        story.append(Paragraph(link_line, subtitle_style))

    story.append(HRFlowable(width="100%", thickness=1.5, color=colors.HexColor("#2B6CB0"), spaceAfter=10))

    # 1.5. Source Processing & Coverage Note Card
    cov_note = content.get("coverage_note") or meta.get("coverage_note")
    if cov_note and isinstance(cov_note, dict):
        import source_coverage_engine
        card_data = source_coverage_engine.build_pdf_coverage_note_card(cov_note, is_ar=is_ar)
        title_p = Paragraph(f"<b>{format_pdf_text(card_data['title'], lang=lang)}</b>", callout_header)
        card_paragraphs = [title_p]
        for line in card_data["lines"]:
            card_paragraphs.append(Paragraph(format_pdf_text(line, lang=lang), mech_step_style))
        cov_table = Table([[card_paragraphs]], colWidths=[content_w])
        cov_table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#F7FAFC")),
            ("BOX", (0, 0), (-1, -1), 1, colors.HexColor("#CBD5E0")),
            ("LEFTPADDING", (0, 0), (-1, -1), 10),
            ("RIGHTPADDING", (0, 0), (-1, -1), 10),
            ("TOPPADDING", (0, 0), (-1, -1), 7),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
        ]))
        story.append(cov_table)
        story.append(Spacer(1, 10))

    # 2. "What is this lecture about?"
    intro_text = content.get("what_is_this_about") or content.get("overview")
    if intro_text:
        formatted_intro = format_pdf_text(intro_text, lang=lang)
        intro_hdr = format_arabic_bidi("الملخص العام للمحاضرة") if is_ar else "WHAT IS THIS LECTURE ABOUT?"
        intro_card = Table(
            [
                [Paragraph(f"<b>{intro_hdr}</b>", callout_header)],
                [Paragraph(formatted_intro, body_style)]
            ],
            colWidths=[content_w]
        )
        intro_card.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#F0F7FF")),
            ("BOX", (0, 0), (-1, -1), 1, colors.HexColor("#BEE3F8")),
            ("LEFTPADDING", (0, 0), (-1, -1), 10),
            ("RIGHTPADDING", (0, 0), (-1, -1), 10),
            ("TOPPADDING", (0, 0), (-1, -1), 8),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
        ]))
        story.append(intro_card)
        story.append(Spacer(1, 12))

    # 3. Global Core Definitions
    if content.get("key_definitions"):
        def_hdr = format_arabic_bidi("المفاهيم والمصطلحات الأساسية") if is_ar else "Core Definitions &amp; Foundational Concepts"
        story.append(Paragraph(def_hdr, h1_style))
        for item in content["key_definitions"]:
            if isinstance(item, (list, tuple)) and len(item) == 2:
                term, definition = item
                clean_term = format_pdf_text(term, lang=lang)
                clean_def = format_pdf_text(definition, lang=lang)
                story.append(Paragraph(f"&bull; <b>{clean_term}:</b> {clean_def}", bullet_style))
            else:
                story.append(Paragraph(f"&bull; {format_pdf_text(str(item), lang=lang)}", bullet_style))
        story.append(Spacer(1, 10))

    # 4. Detailed Topic Blocks
    topics = content.get("topics")
    if not topics and content.get("sections"):
        topics = []
        for sec in content["sections"]:
            topics.append({
                "topic_title": sec.get("heading", "Topic"),
                "slide_ref": sec.get("slide_ref", ""),
                "main_idea": sec.get("body", ""),
                "analogy": sec.get("analogy")
            })

    if topics:
        sec_hdr = format_arabic_bidi("أقسام المحاضرة والشرح التفصيلي") if is_ar else "Detailed Topic Breakdown"
        story.append(Paragraph(sec_hdr, h1_style))
        for idx, top in enumerate(topics, 1):
            top_title = format_pdf_text(top.get("topic_title") or top.get("heading") or f"Topic {idx}", lang=lang)
            slide_ref = format_pdf_text(top.get("slide_ref") or "", lang=lang)
            slide_tag = f" <font size='9' color='#718096'>({slide_ref})</font>" if slide_ref else ""

            story.append(Paragraph(f"<b>{top_title}</b>{slide_tag}", h2_style))

            # Main Idea
            main_idea = top.get("main_idea") or top.get("body")
            if main_idea:
                story.append(Paragraph(format_pdf_text(main_idea, lang=lang), body_style))

            # Key Terms
            key_terms = top.get("key_terms")
            if key_terms:
                for kt in key_terms:
                    if isinstance(kt, (list, tuple)) and len(kt) == 2:
                        t_name, t_def = kt
                        story.append(Paragraph(f"&bull; <b>{format_pdf_text(t_name, lang=lang)}:</b> {format_pdf_text(t_def, lang=lang)}", bullet_style))
                    else:
                        story.append(Paragraph(f"&bull; {format_pdf_text(str(kt), lang=lang)}", bullet_style))

            # Mechanism / Key Points Flow (clean single numbering, zero nested <b><b> tags)
            mech = top.get("how_it_works") or top.get("mechanism")
            has_core_points = bool(key_terms) or bool(mech)
            if mech:
                mech_lbl = format_arabic_bidi("النقاط الأساسية وآلية العمل:") if is_ar else "Key Points &amp; Mechanism:"
                story.append(Paragraph(f"<b>{mech_lbl}</b>", callout_header))
                if isinstance(mech, list):
                    for step_idx, step in enumerate(mech, 1):
                        raw_step = re.sub(r"^\s*(?:\[\d+\]|\d+[\.\)])\s*", "", str(step or "").strip())
                        clean_step = format_pdf_text(raw_step, lang=lang)
                        if clean_step:
                            story.append(Paragraph(f"<b>{step_idx}.</b> {clean_step}", mech_step_style))
                else:
                    story.append(Paragraph(format_pdf_text(str(mech), lang=lang), body_style))

            # Polymorphic Content Blocks (only render non-duplicate blocks; skip redundant text when key_terms/how_it_works exist)
            blocks = top.get("blocks")
            if blocks and isinstance(blocks, list):
                for blk in blocks:
                    if not isinstance(blk, dict):
                        continue
                    b_type = str(blk.get("type") or "explanation").lower()
                    if has_core_points and b_type not in ("caution", "comparison"):
                        continue
                    b_lbl = format_pdf_text(blk.get("label") or "", lang=lang)
                    b_cnt = format_pdf_text(blk.get("content") or "", lang=lang)
                    if not b_cnt or NEGATIVE_FILLER_PAT.search(b_cnt):
                        continue

                    if b_type == "caution" and not (top.get("cautions") or top.get("warnings")):
                        c_hdr = format_arabic_bidi("⚠️ تحذيرات واحتياطات هامة") if is_ar else f"[!] {b_lbl.upper() or 'CAUTION &amp; WARNINGS'}"
                        c_table = Table(
                            [
                                [Paragraph(f"<b>{c_hdr}</b>", caution_header)],
                                [Paragraph(f"&bull; {b_cnt}", body_style)]
                            ],
                            colWidths=[content_w]
                        )
                        c_table.setStyle(TableStyle([
                            ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#FFF5F5")),
                            ("BOX", (0, 0), (-1, -1), 1, colors.HexColor("#FEB2B2")),
                            ("LEFTPADDING", (0, 0), (-1, -1), 10),
                            ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                            ("TOPPADDING", (0, 0), (-1, -1), 6),
                            ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                        ]))
                        story.append(c_table)
                        story.append(Spacer(1, 4))
                    elif b_type == "comparison":
                        prefix = f"<b>{b_lbl}:</b> " if b_lbl else ""
                        story.append(Paragraph(f"&bull; {prefix}{b_cnt}", bullet_style))
                    elif not has_core_points:
                        prefix = f"<b>{b_lbl}:</b> " if b_lbl else ""
                        story.append(Paragraph(f"&bull; {prefix}{b_cnt}", bullet_style))

            # Clinical Caution / Warnings (ONLY if non-empty and free of negative filler)
            cautions = top.get("cautions") or top.get("warnings")
            if cautions:
                caution_lines = []
                c_items = cautions if isinstance(cautions, list) else [cautions]
                for c in c_items:
                    c_str = str(c).strip()
                    if c_str and not NEGATIVE_FILLER_PAT.search(c_str):
                        caution_lines.append(f"&bull; {format_pdf_text(c_str, lang=lang)}")

                if caution_lines:
                    c_hdr = format_arabic_bidi("⚠️ تحذيرات سريرية واحتياطات هامة") if is_ar else "[!] CLINICAL CAUTION &amp; WARNINGS"
                    c_table = Table(
                        [
                            [Paragraph(f"<b>{c_hdr}</b>", caution_header)],
                            [Paragraph("<br/>".join(caution_lines), body_style)]
                        ],
                        colWidths=[content_w]
                    )
                    c_table.setStyle(TableStyle([
                        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#FFF5F5")),
                        ("BOX", (0, 0), (-1, -1), 1, colors.HexColor("#FEB2B2")),
                        ("LEFTPADDING", (0, 0), (-1, -1), 10),
                        ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                        ("TOPPADDING", (0, 0), (-1, -1), 6),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                    ]))
                    story.append(c_table)
                    story.append(Spacer(1, 4))

            # Analogy
            analogy = top.get("analogy")
            if analogy:
                a_hdr = format_arabic_bidi("💡 مثال للتقريب والفهم") if is_ar else "[+] MAKE IT INTUITIVE (CLINICAL ANALOGY)"
                a_table = Table(
                    [
                        [Paragraph(f"<b>{a_hdr}</b>", analogy_header)],
                        [Paragraph(format_pdf_text(analogy, lang=lang), body_style)]
                    ],
                    colWidths=[content_w]
                )
                a_table.setStyle(TableStyle([
                    ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#F0FFF4")),
                    ("BOX", (0, 0), (-1, -1), 1, colors.HexColor("#9AE6B4")),
                    ("LEFTPADDING", (0, 0), (-1, -1), 10),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                    ("TOPPADDING", (0, 0), (-1, -1), 6),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                ]))
                story.append(a_table)
                story.append(Spacer(1, 4))

            # Quick Recap (concise, non-repetitive max 2 bullets)
            quick_recap = top.get("quick_recap")
            if quick_recap:
                recap_items = quick_recap if isinstance(quick_recap, list) else [str(quick_recap)]
                t_lbl = format_arabic_bidi("الخلاصة:") if is_ar else "Takeaway:"
                main_plain = re.sub(r"<[^>]+>", "", str(main_idea or "")).lower()
                shown_recaps = 0
                for r in recap_items:
                    r_plain = re.sub(r"<[^>]+>", "", str(r or "")).strip()
                    if not r_plain or r_plain.lower() in main_plain:
                        continue
                    story.append(Paragraph(f"<b>&bull; {t_lbl}</b> {format_pdf_text(r, lang=lang)}", bullet_style))
                    shown_recaps += 1
                    if shown_recaps >= 2:
                        break

            story.append(Spacer(1, 8))

    # 5. Side-by-Side Comparison Table
    comp_data = content.get("comparisons") or content.get("comparison_table")
    if comp_data and isinstance(comp_data, dict) and "headers" in comp_data and "rows" in comp_data:
        t_default = "جدول المقارنة والخصائص الدوائية" if is_ar else "High-Yield Comparison"
        tbl_title = format_pdf_text(comp_data.get("title") or t_default, lang=lang)
        story.append(Paragraph(f"<b>{tbl_title}</b>", h1_style))

        headers = comp_data["headers"]
        col_count = len(headers)
        if col_count == 3:
            col_widths = [content_w * 0.32, content_w * 0.52, content_w * 0.16]
        else:
            col_widths = [content_w / max(1, col_count)] * col_count

        tbl_rows = []
        tbl_rows.append([Paragraph(format_pdf_text(h, lang=lang), table_header) for h in headers])
        for row in comp_data["rows"]:
            tbl_rows.append([Paragraph(format_pdf_text(str(cell), lang=lang), table_cell) for cell in row])

        comp_table = Table(tbl_rows, colWidths=col_widths)
        comp_table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#2B6CB0")),
            ("ALIGN", (0, 0), (-1, -1), "RIGHT" if is_ar else "LEFT"),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E0")),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F7FAFC")]),
            ("TOPPADDING", (0, 0), (-1, -1), 6),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ("LEFTPADDING", (0, 0), (-1, -1), 8),
            ("RIGHTPADDING", (0, 0), (-1, -1), 8),
        ]))
        story.append(comp_table)
        story.append(Spacer(1, 12))

    # 6. Final Revision & Concept Mastery Section
    revision = content.get("revision") or {}
    recap_list = revision.get("lecture_recap") or content.get("clinical_pearls")
    distinctions = revision.get("key_distinctions")
    checklist = revision.get("checklist") or content.get("checklist")

    if recap_list or distinctions or checklist:
        rev_hdr = format_arabic_bidi("المراجعة وتثبيت المفاهيم") if is_ar else "Revision &amp; Concept Mastery"
        story.append(Paragraph(rev_hdr, h1_style))

        if recap_list:
            lh = format_arabic_bidi("ملخص شامل للمحاضرة:") if is_ar else "Lecture-Wide Summary:"
            story.append(Paragraph(f"<b>{lh}</b>", h2_style))
            for item in recap_list:
                story.append(Paragraph(f"&bull; {format_pdf_text(item, lang=lang)}", bullet_style))
            story.append(Spacer(1, 6))

        if distinctions:
            dh = format_arabic_bidi("فروق جوهرية لازم تفتكرها:") if is_ar else "Key Distinctions to Remember:"
            d_lbl = format_arabic_bidi("فرق:") if is_ar else "Distinction:"
            story.append(Paragraph(f"<b>{dh}</b>", h2_style))
            for d in distinctions:
                story.append(Paragraph(f"&bull; <b>{d_lbl}</b> {format_pdf_text(d, lang=lang)}", bullet_style))
            story.append(Spacer(1, 6))

        if checklist:
            ch = format_arabic_bidi("قائمة مراجعة المفاهيم الأساسية:") if is_ar else "Core Concepts Revision Checklist:"
            story.append(Paragraph(f"<b>{ch}</b>", h2_style))
            for c in checklist:
                story.append(Paragraph(f"&#9633; {format_pdf_text(c, lang=lang)}", bullet_style))
            story.append(Spacer(1, 6))

    hdr_label = meta.get("course") or meta.get("subject") or "Pharmacy Lecture"
    doc.build(story, canvasmaker=make_numbered_canvas(hdr_label, lang=lang))
    return output_path


def make_questions_numbered_canvas(header_label, lang="en"):
    class QuestionsNumberedCanvas(canvas.Canvas):
        """Two-pass canvas for Practice Question Bank footer."""
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self._saved_page_states = []

        def showPage(self):
            self._saved_page_states.append(dict(self.__dict__))
            self._startPage()

        def save(self):
            num_pages = len(self._saved_page_states)
            for state in self._saved_page_states:
                self.__dict__.update(state)
                self.draw_page_decorations(num_pages)
                super().showPage()
            super().save()

        def draw_page_decorations(self, page_count):
            self.saveState()
            is_ar = (lang == "ar")
            ensure_arabic_font()
            if _arabic_font_registered:
                f_reg = "ArabicFont"
                f_bold = "ArabicFont-Bold"
            else:
                f_reg = "Helvetica"
                f_bold = "Helvetica-Bold"

            # Header (pages > 1)
            if self._pageNumber > 1:
                self.setFont(f_bold, 8)
                self.setFillColor(colors.HexColor("#718096"))
                if is_ar:
                    h_text = format_arabic_bidi(f"{header_label} • بنك أسئلة تدريبية")
                    self.drawRightString(A4[0] - 40, A4[1] - 30, h_text)
                else:
                    self.drawString(40, A4[1] - 30, f"{header_label.upper()} • PRACTICE QUESTIONS")
                self.setStrokeColor(colors.HexColor("#E2E8F0"))
                self.setLineWidth(0.5)
                self.line(40, A4[1] - 35, A4[0] - 40, A4[1] - 35)

            # Footer (all pages)
            self.setFont(f_reg, 9)
            self.setFillColor(colors.HexColor("#718096"))
            if is_ar:
                footer_brand = format_arabic_bidi("جامعة القاهرة • كلية الصيدلة • بنك الأسئلة التدريبية")
                page_text = format_arabic_bidi(f"صفحة {self._pageNumber} من {page_count}")
                self.drawRightString(A4[0] - 40, 25, footer_brand)
                self.drawString(40, 25, page_text)
            else:
                self.drawString(40, 25, "Cairo University Faculty of Pharmacy • Practice Question Bank")
                page_text = f"Page {self._pageNumber} of {page_count}"
                self.drawRightString(A4[0] - 40, 25, page_text)
            self.setStrokeColor(colors.HexColor("#E2E8F0"))
            self.setLineWidth(0.5)
            self.line(40, 38, A4[0] - 40, 38)
            self.restoreState()
    return QuestionsNumberedCanvas


def _safe_xml(txt, lang="en"):
    if not txt:
        return ""
    txt = sanitize_pdf_glyphs(str(txt))
    cleaned = (
        html.escape(txt)
        .replace("&lt;b&gt;", "<b>")
        .replace("&lt;/b&gt;", "</b>")
        .replace("&lt;i&gt;", "<i>")
        .replace("&lt;/i&gt;", "</i>")
        .replace("&lt;br/&gt;", "<br/>")
        .replace("&lt;br&gt;", "<br/>")
    )
    if lang == "ar":
        return format_arabic_bidi(cleaned)
    return cleaned


def build_practice_questions_pdf(output_path, meta, questions, label_disclaimer=None, lang=None):
    """
    Builds a standalone, publication-quality practice questions PDF:
    - Section 1: Questions (Single-best-answer MCQs with options A, B, C, D only, NO answers displayed beside them).
    - Section 2: Answer Key & Comprehensive Explanations located on separate pages at the end.
    - Full English and Egyptian Arabic support.
    """
    # Lecture summaries are strictly English-only, LTR format
    lang = "en"
    is_ar = False

    if label_disclaimer is None:
        label_disclaimer = "أسئلة تدريبية بالذكاء الاصطناعي — وليست أسئلة امتحان رسمي." if is_ar else "AI-generated practice questions — not official exam questions."

    ensure_arabic_font()
    font_regular = "ArabicFont" if _arabic_font_registered else "Helvetica"
    font_bold = "ArabicFont-Bold" if _arabic_font_registered else "Helvetica-Bold"
    font_oblique = "ArabicFont" if _arabic_font_registered else "Helvetica-Oblique"
    align = 2 if is_ar else 0

    import privacy_filter
    meta = privacy_filter.sanitize_pdf_metadata(meta, lang=lang)

    doc = SimpleDocTemplate(
        output_path,
        pagesize=A4,
        leftMargin=40,
        rightMargin=40,
        topMargin=45,
        bottomMargin=50,
        author=meta.get("author", "Cairo University Faculty of Pharmacy"),
        creator=meta.get("creator", "Faculty of Pharmacy Study Bot"),
        title=meta.get("title", "Practice Questions"),
        subject=meta.get("subject", "Pharmacy Lecture Practice Questions")
    )

    styles = getSampleStyleSheet()

    title_style = ParagraphStyle(
        "PQTitle",
        parent=styles["Normal"],
        fontName=font_bold,
        fontSize=18,
        leading=22,
        alignment=align,
        textColor=colors.HexColor("#1A365D"),
        spaceAfter=4
    )
    subtitle_style = ParagraphStyle(
        "PQSubtitle",
        parent=styles["Normal"],
        fontName=font_regular,
        fontSize=10,
        leading=14,
        alignment=align,
        textColor=colors.HexColor("#4A5568"),
        spaceAfter=6
    )
    callout_style = ParagraphStyle(
        "PQCallout",
        parent=styles["Normal"],
        fontName=font_oblique,
        fontSize=9,
        leading=13,
        alignment=align,
        textColor=colors.HexColor("#742A2A")
    )
    h1_style = ParagraphStyle(
        "PQH1",
        parent=styles["Heading1"],
        fontName=font_bold,
        fontSize=13,
        leading=17,
        alignment=align,
        textColor=colors.HexColor("#2B6CB0"),
        spaceBefore=14,
        spaceAfter=8,
        keepWithNext=True
    )
    q_title_style = ParagraphStyle(
        "PQQTitle",
        parent=styles["Normal"],
        fontName=font_bold,
        fontSize=9.5,
        leading=14,
        alignment=align,
        textColor=colors.HexColor("#1A202C"),
        spaceAfter=4
    )
    opt_style = ParagraphStyle(
        "PQOption",
        parent=styles["Normal"],
        fontName=font_regular,
        fontSize=9,
        leading=13.5,
        alignment=align,
        textColor=colors.HexColor("#2D3748"),
        leftIndent=0 if is_ar else 12,
        rightIndent=12 if is_ar else 0,
        spaceAfter=2
    )
    ans_style = ParagraphStyle(
        "PQAnswer",
        parent=styles["Normal"],
        fontName=font_regular,
        fontSize=9,
        leading=13.5,
        alignment=align,
        textColor=colors.HexColor("#1A202C")
    )

    story = []

    clean_title = meta.get("title") or meta.get("source_file") or "Lecture"
    clean_title = re.sub(r"\.pdf$", "", clean_title, flags=re.I).strip()
    q_count = len(questions)

    if is_ar:
        main_h = format_arabic_bidi(f"أسئلة تدريبية ({q_count} سؤال MCQ)")
        sub_line1 = f"<b>{_safe_xml(meta.get('subject', 'Pharmacy'), lang=lang)}</b> • {_safe_xml(meta.get('course', 'Pharmacy'), lang=lang)} • {_safe_xml(meta.get('date', 'Recent'), lang=lang)}"
        lbl_source = format_arabic_bidi("المحاضرة المصدر:")
        lbl_format = format_arabic_bidi("نمط التقييم: أسئلة اختيار من متعدد (Single Best Answer)")
        sub_line2 = f"<b>{lbl_source}</b> {_safe_xml(meta.get('source_file', clean_title), lang=lang)} • {lbl_format}"
    else:
        main_h = f"Practice Questions ({q_count} MCQs)"
        sub_line1 = f"<b>{_safe_xml(meta.get('subject', 'Pharmacy'))}</b> • {_safe_xml(meta.get('course', 'Pharmacy'))} • {_safe_xml(meta.get('date', 'Recent'))}"
        sub_line2 = f"Source Lecture: <b>{_safe_xml(meta.get('source_file', clean_title))}</b> • Evaluation Format: Single Best Answer MCQs"

    story.append(Paragraph(main_h, title_style))
    story.append(Paragraph(sub_line1, subtitle_style))
    story.append(Paragraph(sub_line2, subtitle_style))

    # Notice Box
    if is_ar:
        notice_txt = format_arabic_bidi(
            "⚠️ تنبيه: هذه الأسئلة تدريبية مخصصة للمذاكرة الشخصية والتقييم الذاتي لطلاب كلية الصيدلة — جامعة القاهرة، وليست امتحاناً رسمياً."
        )
    else:
        notice_txt = (
            f"⚠️ <b>Notice:</b> {_safe_xml(label_disclaimer)} "
            "Intended strictly as a formative study aid and self-assessment companion for students "
            "at Cairo University Faculty of Pharmacy. Do not share as official examination material."
        )
    notice_table = Table([[Paragraph(notice_txt, callout_style)]], colWidths=[A4[0] - 80])
    notice_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#FFF5F5")),
        ("BOX", (0, 0), (-1, -1), 1, colors.HexColor("#FEB2B2")),
        ("LEFTPADDING", (0, 0), (-1, -1), 8),
        ("RIGHTPADDING", (0, 0), (-1, -1), 8),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
    ]))
    story.append(notice_table)
    story.append(Spacer(1, 8))

    # Question Coverage Note Card
    q_cov = meta.get("coverage_note") or meta.get("question_coverage_note")
    if q_cov and isinstance(q_cov, dict) and "lines" in q_cov:
        title_p = Paragraph(f"<b>{format_pdf_text(q_cov['title'], lang=lang)}</b>", h1_style)
        cov_paragraphs = [title_p]
        for line in q_cov["lines"]:
            cov_paragraphs.append(Paragraph(format_pdf_text(line, lang=lang), subtitle_style))
        q_cov_table = Table([[cov_paragraphs]], colWidths=[A4[0] - 80])
        q_cov_table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#F7FAFC")),
            ("BOX", (0, 0), (-1, -1), 1, colors.HexColor("#CBD5E0")),
            ("LEFTPADDING", (0, 0), (-1, -1), 8),
            ("RIGHTPADDING", (0, 0), (-1, -1), 8),
            ("TOPPADDING", (0, 0), (-1, -1), 6),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ]))
        story.append(q_cov_table)
        story.append(Spacer(1, 10))

    # Integrity Verification
    for idx, item in enumerate(questions, 1):
        ans = str(item.get("answer", "")).strip().upper()
        if ans not in ("A", "B", "C", "D"):
            raise ValueError(f"Question {idx} has invalid answer label: '{ans}'")
        opts = item.get("options", [])
        if len(opts) != 4:
            raise ValueError(f"Question {idx} does not have exactly 4 options.")
        ans_idx = ord(ans) - ord("A")
        if not str(opts[ans_idx]).strip().startswith(f"{ans}.") and not str(opts[ans_idx]).strip().startswith(f"{ans})"):
            raise ValueError(f"Question {idx} correct answer [{ans}] does not match option prefix: '{opts[ans_idx]}'")

    # SECTION 1: QUESTIONS
    if is_ar:
        sec1_h = format_arabic_bidi(f"الجزء الأول: أسئلة الاختيار من متعدد (الأسئلة ١–{q_count})")
        sec1_inst = format_arabic_bidi("تعليمات: اقرأ كل سؤال بعناية واختار الإجابة الصحيحة. مفتاح الإجابات مع الشرح التفصيلي موجود في الجزء الثاني بنهاية الملف.")
    else:
        sec1_h = f"Section 1: Practice Questions (Questions 1–{q_count})"
        sec1_inst = (
            "<i>Instructions: Read each question carefully and select the single best answer. "
            "Answers and comprehensive rationales are provided in Section 2 at the end of this document.</i>"
        )
    story.append(Paragraph(sec1_h, h1_style))
    story.append(Paragraph(sec1_inst, subtitle_style))
    story.append(Spacer(1, 6))

    for idx, item in enumerate(questions, 1):
        q_elements = []
        q_num = item.get("number") or idx
        q_text = _safe_xml(item.get("q", "").strip(), lang=lang)
        q_label = f"س{q_num}." if is_ar else f"Q{q_num}."
        q_elements.append(Paragraph(f"<b>{q_label} {q_text}</b>", q_title_style))

        options = item.get("options", [])
        for opt in options:
            q_elements.append(Paragraph(_safe_xml(str(opt), lang=lang), opt_style))
        q_elements.append(Spacer(1, 6))
        story.append(KeepTogether(q_elements))

    # PAGE BREAK before Answer Key
    story.append(PageBreak())

    # SECTION 2: ANSWER KEY & DETAILED EXPLANATIONS
    if is_ar:
        sec2_h = format_arabic_bidi("الجزء الثاني: مفتاح الإجابات والشرح التفصيلي")
        sec2_inst = format_arabic_bidi("راجع إجاباتك مع الحلول النموذجية ومراجع السلايدات المعتمدة أدناه:")
    else:
        sec2_h = "Section 2: Answer Key &amp; Comprehensive Explanations"
        sec2_inst = "<i>Compare your answers with the verified solutions and source slide citations below:</i>"

    story.append(Paragraph(sec2_h, h1_style))
    story.append(Paragraph(sec2_inst, subtitle_style))
    story.append(Spacer(1, 8))

    for idx, item in enumerate(questions, 1):
        q_num = item.get("number") or idx
        ans = _safe_xml(item.get("answer", "").strip(), lang=lang)
        expl = _safe_xml(item.get("explanation", "").strip(), lang=lang)
        ref = _safe_xml(item.get("source_ref") or item.get("slide_ref") or "", lang=lang)

        if is_ar:
            ref_html = f"<br/><font color='#2B6CB0'><b>مرجع السلايد:</b> {ref}</font>" if ref else ""
            ans_card = (
                f"<b>سؤال {q_num}: الإجابة الصحيحة هي: <font color='#276749'>[{ans}]</font></b><br/>"
                f"<b>الشرح والتوضيح:</b> {expl}{ref_html}"
            )
        else:
            ref_html = f"<br/><font color='#2B6CB0'><b>Source Reference:</b> {ref}</font>" if ref else ""
            ans_card = (
                f"<b>Question {q_num}: Correct Answer: <font color='#276749'>[{ans}]</font></b><br/>"
                f"<b>Rationale:</b> {expl}{ref_html}"
            )

        ans_table = Table([[Paragraph(ans_card, ans_style)]], colWidths=[A4[0] - 80])
        ans_table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#F0FFF4")),
            ("BOX", (0, 0), (-1, -1), 0.75, colors.HexColor("#9AE6B4")),
            ("LEFTPADDING", (0, 0), (-1, -1), 8),
            ("RIGHTPADDING", (0, 0), (-1, -1), 8),
            ("TOPPADDING", (0, 0), (-1, -1), 6),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ]))
        story.append(KeepTogether([ans_table, Spacer(1, 6)]))

    hdr_label = meta.get("course") or meta.get("subject") or "Pharmacy Lecture"
    doc.build(story, canvasmaker=make_questions_numbered_canvas(hdr_label, lang=lang))
    return output_path


def _extract_simple_transcript_points(transcript_data):
    """Collect clean chronological lecture points from main_points, sections, or raw fallback text."""
    raw_items = []
    main_pts = (transcript_data or {}).get("main_points") or []
    if main_pts:
        for item in main_pts:
            if isinstance(item, dict):
                raw_items.append(item.get("text") or "")
            else:
                raw_items.append(str(item or ""))
    else:
        for sec in (transcript_data or {}).get("sections") or []:
            for pt in sec.get("points") or []:
                txt = pt.get("text") if isinstance(pt, dict) else str(pt or "")
                if txt:
                    raw_items.append(txt)
            for em in sec.get("doctor_emphasis") or []:
                if em:
                    raw_items.append(str(em))
        if not raw_items and (transcript_data or {}).get("raw_transcript"):
            for ln in str(transcript_data["raw_transcript"]).splitlines():
                if ln.strip():
                    raw_items.append(ln.strip())

    cleaned = []
    seen_norm = set()
    for item in raw_items:
        s = re.sub(r"^\s*\[\s*\d{1,2}:\d{2}(?::\d{2})?\s*\]\s*", "", str(item or "")).strip()
        s = re.sub(r"^\s*\[?\s*(?:Raw ASR|Exam Focus)\s*\]?\s*", "", s, flags=re.IGNORECASE).strip()
        s = re.sub(r"^\s*(?:\d+\s*[-.)]\s*|[-•*]\s+)", "", s).strip()
        if not s:
            continue
        norm = re.sub(r"\s+", " ", s.lower()).strip()
        if norm in seen_norm:
            continue
        seen_norm.add(norm)
        cleaned.append(s)
    return cleaned


def build_transcript_pdf(output_path, meta, transcript_data):
    """
    Builds a clean, ultra-simple Lecture Audio Transcript PDF organized chronologically
    in clear numbered main points (1- ..., 2- ..., 3- ...) with proper Arabic reading
    order in both visual rendering and copied text.
    """
    lang = "en"
    ensure_arabic_font()
    font_regular = "ArabicFont" if _arabic_font_registered else "Helvetica"
    font_bold = "ArabicFont-Bold" if _arabic_font_registered else "Helvetica-Bold"

    import privacy_filter
    meta = privacy_filter.sanitize_pdf_metadata(meta or {}, lang=lang)

    title_raw = transcript_data.get("title") or meta.get("title") or "Lecture Recording Transcript"
    subj_name = transcript_data.get("subject_name") or meta.get("subject") or "Pharmacy"
    dur_str = transcript_data.get("duration_str") or ""

    doc = SimpleDocTemplate(
        output_path,
        pagesize=A4,
        leftMargin=40,
        rightMargin=40,
        topMargin=44,
        bottomMargin=46,
        author=meta.get("author", "Cairo University Faculty of Pharmacy"),
        creator=meta.get("creator", "Faculty of Pharmacy Study Bot"),
        title=f"{title_raw} — Lecture Notes",
        subject=f"{subj_name} Lecture Transcript"
    )

    styles = getSampleStyleSheet()

    title_style = ParagraphStyle(
        "TrSimpleTitle",
        parent=styles["Normal"],
        fontName=font_bold,
        fontSize=18,
        leading=23,
        alignment=0,
        textColor=colors.HexColor("#1A365D"),
        spaceAfter=4,
    )
    subtitle_style = ParagraphStyle(
        "TrSimpleSub",
        parent=styles["Normal"],
        fontName=font_regular,
        fontSize=10,
        leading=14,
        alignment=0,
        textColor=colors.HexColor("#4A5568"),
        spaceAfter=8,
    )
    point_style = ParagraphStyle(
        "TrSimplePoint",
        parent=styles["Normal"],
        fontName=font_regular,
        fontSize=11,
        leading=16,
        alignment=0,
        textColor=colors.HexColor("#1A202C"),
        leftIndent=18,
        firstLineIndent=-18,
        spaceAfter=7,
    )
    notice_style = ParagraphStyle(
        "TrSimpleNotice",
        parent=styles["Normal"],
        fontName=font_regular,
        fontSize=9,
        leading=13,
        alignment=0,
        textColor=colors.HexColor("#718096"),
        spaceBefore=6,
    )

    story = []
    story.append(Paragraph(f"<b>{format_pdf_text(title_raw, lang='en')}</b>", title_style))

    sub_parts = [format_pdf_text(subj_name, lang="en")]
    if dur_str and dur_str.upper() != "N/A":
        sub_parts.append(format_pdf_text(dur_str, lang="en"))
    story.append(Paragraph(" &bull; ".join(sub_parts), subtitle_style))
    story.append(HRFlowable(width="100%", thickness=1.0, color=colors.HexColor("#CBD5E0"), spaceAfter=12))

    if transcript_data.get("partial") and transcript_data.get("stop_reason"):
        story.append(Paragraph(
            f"<i>Note: Partial transcript ({format_pdf_text(transcript_data['stop_reason'], lang='en')}).</i>",
            notice_style,
        ))
        story.append(Spacer(1, 6))

    points = _extract_simple_transcript_points(transcript_data)
    for idx, pt in enumerate(points, 1):
        formatted_pt = format_pdf_text(pt, lang="en")
        story.append(Paragraph(f"<b><font color='#1A365D'>{idx}-</font></b> {formatted_pt}", point_style))

    if not points:
        story.append(Paragraph("No spoken points could be extracted from this recording.", point_style))

    doc.build(story, canvasmaker=make_numbered_canvas(subj_name, lang="en", header_suffix="LECTURE NOTES"))
    return output_path

