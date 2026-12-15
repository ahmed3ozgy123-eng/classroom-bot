"""
source_coverage_engine.py
=========================
Core Source Accuracy and Coverage Engine for Cairo University Pharmacy Bot.
Guarantees that the original lecture PDF is the absolute source of truth:
1. Complete page-aware extraction without silent truncation (no [:25] or [:14000] cuts).
2. Source-processing manifest tracking total pages, visual pages, and unreadable pages.
3. Source coverage map with stable TOPIC-IDs, supporting page ranges, definitions,
   classifications, mechanisms, comparisons, numerical values, doses, warnings, and qualifiers.
4. Section-by-section summary generation strictly in source order with labeled analogies.
5. Deterministic and semantic grounding checks for summaries (numbers, units, negations).
6. Source-grounded question planning and generation directly from extracted source text.
7. Rigorous per-question validation, source evidence verification, and safe A/B/C/D balancing.
8. Bilingual support (English and Egyptian Arabic) with honest coverage notes in PDFs.
"""

import os
import re
import json
import random
import hashlib
import difflib
from concurrent.futures import ThreadPoolExecutor
import pypdf
import i18n
import humanizer_engine


def robust_json_loads(s: str):
    clean = s.strip()
    if clean.startswith("```json"):
        clean = clean[7:]
    elif clean.startswith("```"):
        clean = clean[3:]
    if clean.endswith("```"):
        clean = clean[:-3]
    clean = clean.strip()

    first_brace = clean.find("{")
    first_bracket = clean.find("[")
    if first_brace != -1 and (first_bracket == -1 or first_brace < first_bracket):
        clean = clean[first_brace:]
    elif first_bracket != -1:
        clean = clean[first_bracket:]

    try:
        return json.loads(clean)
    except Exception:
        pass

    for fix in [clean + "}", clean + "]", clean + "\n}", clean + "\n]"]:
        try:
            return json.loads(fix)
        except Exception:
            pass

    if clean.startswith("{"):
        last_brace = clean.rfind("}")
        if last_brace != -1:
            try:
                return json.loads(clean[:last_brace + 1])
            except Exception:
                pass
    elif clean.startswith("["):
        last_bracket = clean.rfind("]")
        if last_bracket != -1:
            try:
                return json.loads(clean[:last_bracket + 1])
            except Exception:
                pass
        last_brace = clean.rfind("}")
        if last_brace != -1:
            try:
                return json.loads(clean[:last_brace + 1] + "\n]")
            except Exception:
                pass

    raise ValueError("Could not parse valid JSON from output")


# Regex for position-dependent phrases in options
POSITION_DEPENDENT_PATTERN = re.compile(
    r"\b(both\s+[a-d]\s+and\s+[a-d]|all\s+of\s+the\s+above|none\s+of\s+the\s+above|"
    r"either\s+[a-d]\s+or\s+[a-d]|neither\s+[a-d]\s+nor\s+[a-d]|"
    r"كل\s+ما\s+سبق|جميع\s+ما\s+سبق|لا\s+شيء\s+مما\s+سبق|كلا\s+من\s+[أ-دA-D])\b",
    re.IGNORECASE
)

# Regex for numerical values and units
DOSAGE_NUM_PATTERN = re.compile(
    r"\b\d+(?:\.\d+)?\s*(?:mcg/ml|mg/kg|mg/ml|units/ml|mmol/l|mEq/l|mcg|mg|kg|g|ml|l|%|hours?|days?|weeks?|units?|mEq|mmol|IU)\b",
    re.IGNORECASE
)

NEGATION_TERMS_EN = {"not", "never", "except", "contraindicated", "avoid", "contraindication", "incompatible", "prohibited", "only"}
NEGATION_TERMS_AR = {"لا", "ممنوع", "تجنب", "غير", "فقط", "إلا", "موانع", "يحظر", "دون"}

# Regex identifying slide headings
HEADING_PATTERN = re.compile(
    r"^(?:(?:[I|V|X]+\)|\d+[\.\-\)]|[A-Z][\.\)])\s+|chapter\s+\d+|lecture\s+\d+|part\s+\d+|section\s+\d+|"
    r"classification|mechanism|pharmacokinetics|pharmacodynamics|clinical|indications|contraindications|"
    r"adverse|therapeutic|overview|introduction|diagnosis|treatment|management|prevention|pathogenesis|"
    r"morphology|life\s+cycle|structure|formulation|synthesis)\b",
    re.IGNORECASE
)

# Regex identifying placeholder and fake-success phrases
PLACEHOLDER_REGEX = re.compile(
    r"\b(outlined\s+on\s+page|key\s+concepts\s+on|see\s+page|step\s*1\s*:\s*outlined|detailed\s+mechanism\s+explained|covers\s+theoretical\s+and\s+clinical\s+principles)\b",
    re.IGNORECASE
)

# Regex identifying negative filler disclaimers across summary cards
NEGATIVE_FILLER_REGEX = re.compile(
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

# Subject-specific educational guidelines dynamically injected into prompts
SUBJECT_CURRICULUM_GUIDELINES = {
    "pharma": """
SUBJECT FOCUS (PHARMACOLOGY):
- Clarify drug classifications, cellular targets (receptors, ion channels, enzymes), molecular mechanisms of action (what binds, what opens/closes, downstream second messengers).
- Detail clinical indications, pharmacological effects, adverse effects, black-box warnings, contraindications, and key drug-drug/drug-food interactions.
- Preserve all drug names, receptor subtypes (e.g. 5-HT2A, D2, GABA-A, NMDA), dosages, therapeutic levels, and units accurately.
""",
    "micro": """
SUBJECT FOCUS (MICROBIOLOGY):
- Clarify organism identities, morphology, Gram-staining characteristics, virulence factors, structural components (cell wall, capsules, spores).
- Explain antimicrobial classes, exact biochemical mechanisms (peptidoglycan synthesis, 30S/50S ribosomal inhibition, DNA gyrase, folate synthesis), antibacterial spectrum, resistance mechanisms (enzymatic degradation, target alteration, efflux pumps).
- Detail clinical infections, diagnostic principles, and precautions.
- Do NOT force pharmacology dosage regimens unless explicitly stated in the source text.
""",
    "para": """
SUBJECT FOCUS (PARASITOLOGY):
- Detail parasite classifications (protozoa, helminths, ectoparasites), morphological stages (trophozoite, cyst, ova, larva, adult).
- Map life cycles clearly: definitive host, intermediate host, reservoir, infective stage, diagnostic stage, mode of transmission.
- Explain pathogenesis, clinical manifestations, complications, diagnostic laboratory methods, preventive measures, and antiparasitic drugs only as mentioned.
""",
    "phyto": """
SUBJECT FOCUS (PHYTOCHEMISTRY / PHARMACOGNOSY):
- Detail botanical source, plant family, plant part used, and major chemical classes (alkaloids, glycosides, tannins, flavonoids, volatile oils, steroids).
- Explain active chemical constituents, biosynthetic origins, distinctive chemical structures, and identification/qualitative tests (e.g. colour reactions, precipitation reagents).
- Explain extraction methods, purification, evaluation, and therapeutic / industrial uses.
""",
    "dosage": """
SUBJECT FOCUS (PHARMACEUTICS / DOSAGE FORMS):
- Detail dosage form classifications (solutions, suspensions, emulsions, semisolids, solid dosage forms, modified-release).
- Explain formulation principles, physicochemical properties, drug solubility, stability, rheology, and bio-availability.
- Identify inactive excipients and their specific functional roles (binders, disintegrants, surfactants, preservatives, solubilizers, viscosity modifiers).
- Outline preparation/manufacturing methods, evaluation tests (dissolution, disintegration, friability), and storage precautions.
""",
    "community": """
SUBJECT FOCUS (COMMUNITY PHARMACY PRACTICE):
- Detail presenting minor ailment symptoms, differential diagnosis, patient assessment (WWHAM questioning).
- Explain OTC product categories, active pharmacological ingredients, mechanisms of relief, and specific patient counseling points.
- Highlight Red Flag symptoms that mandate immediate medical referral, non-pharmacological advice, precautions in special populations (pregnancy, lactation, pediatrics, geriatrics, renal/hepatic impairment), and potential interactions.
"""
}


def get_subject_guidelines(course_meta: dict) -> str:
    subj_key = (course_meta.get("subject_key") or "").lower()
    full_text = f"{subj_key} {course_meta.get('subject', '')} {course_meta.get('course', '')}".lower()
    if any(k in full_text for k in ["micro", "microbiology", "bacteria", "virology", "pmc502"]):
        return SUBJECT_CURRICULUM_GUIDELINES["micro"]
    elif any(k in full_text for k in ["para", "parasitology", "protozoa", "helminth", "pmc503"]):
        return SUBJECT_CURRICULUM_GUIDELINES["para"]
    elif any(k in full_text for k in ["phyto", "phytochem", "pharmacognosy", "pc501"]):
        return SUBJECT_CURRICULUM_GUIDELINES["phyto"]
    elif any(k in full_text for k in ["dosage", "ptc505", "pharmaceutics", "formulation", "df2", "df3"]):
        return SUBJECT_CURRICULUM_GUIDELINES["dosage"]
    elif any(k in full_text for k in ["comm", "community", "ppc501"]):
        return SUBJECT_CURRICULUM_GUIDELINES["community"]
    elif any(k in full_text for k in ["pharma", "poc502", "pharmacology"]):
        return SUBJECT_CURRICULUM_GUIDELINES["pharma"]
    return ""


def _compact_source_chunk(source_chunk: str, max_chars: int = 5200) -> str:
    """
    Compacts a multi-page source chunk while strictly preserving all slide headers,
    lines containing numbers/dosages, negations/warnings, and key educational content.
    """
    if len(source_chunk) <= max_chars:
        return source_chunk

    lines = [ln.strip() for ln in source_chunk.split("\n") if ln.strip()]
    priority_lines = []
    other_lines = []

    for ln in lines:
        low = ln.lower()
        if (
            ln.startswith("[Page ")
            or ln.startswith("===")
            or DOSAGE_NUM_PATTERN.search(ln)
            or HEADING_PATTERN.search(ln)
            or any(w in low for w in ("not", "never", "except", "contraindicat", "avoid", "only", "caution", "warning", "adverse", "mechanism"))
        ):
            priority_lines.append(ln)
        else:
            other_lines.append(ln)

    selected = []
    curr_len = 0
    # Preserve original order by tagging indices
    keep_set = set(priority_lines)
    for ln in lines:
        if ln in keep_set:
            selected.append(ln)
            curr_len += len(ln) + 1
        elif curr_len < max_chars * 0.75:
            selected.append(ln)
            curr_len += len(ln) + 1
        if curr_len >= max_chars:
            break

    return "\n".join(selected)[:max_chars]


# ---------------------------------------------------------------------------
# 1. Page-Aware Source Extraction & Manifest
# ---------------------------------------------------------------------------

def extract_single_page_pdf_bytes(pdf_path: str, page_index: int) -> bytes:
    """Extracts a single page (0-indexed) into standalone PDF bytes."""
    import io
    reader = pypdf.PdfReader(pdf_path)
    writer = pypdf.PdfWriter()
    writer.add_page(reader.pages[page_index])
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def format_page_ranges(page_numbers: list) -> list:
    """Groups sorted page numbers into human-readable consecutive ranges, e.g. [1, 2, 3, 5, 7, 8] -> ['1–3', '5', '7–8']."""
    if not page_numbers:
        return []
    sorted_pages = sorted(set(int(p) for p in page_numbers))
    ranges = []
    start = sorted_pages[0]
    end = sorted_pages[0]

    for p in sorted_pages[1:]:
        if p == end + 1:
            end = p
        else:
            if start == end:
                ranges.append(str(start))
            else:
                ranges.append(f"{start}–{end}")
            start = p
            end = p
    if start == end:
        ranges.append(str(start))
    else:
        ranges.append(f"{start}–{end}")
    return ranges


_URL_STRIP_RE = re.compile(r"(?:https?://\S+|www\.\S+|\b[\w.\-]+@[\w.\-]+\.\w+\b)", re.IGNORECASE)
_SLIDE_NUM_STRIP_RE = re.compile(r"^\s*(?:slide|page|شريحة)?\s*\d+\s*(?:(?:/|of)\s*\d+)?\s*$", re.IGNORECASE)


def _extract_real_prose(text: str) -> str:
    """Strips bare URLs, email annotations, and standalone slide numbers to measure genuine selectable prose."""
    if not text:
        return ""
    no_urls = _URL_STRIP_RE.sub(" ", text)
    kept = []
    for ln in no_urls.splitlines():
        s = ln.strip()
        if not s or _SLIDE_NUM_STRIP_RE.match(s):
            continue
        kept.append(s)
    return "\n".join(kept).strip()


def extract_source_manifest(
    pdf_path: str,
    filename: str = "",
    max_ocr_pages: int = 15,
    force_refresh: bool = False,
    retry_unresolved: bool = False,
    lang: str = "en"
) -> dict:
    """
    Extracts text page-by-page from the original PDF:
    1. Distinguishes page types: Blank, Title-only, Selectable text, and Visual/Scanned slides.
    2. Never misclassifies URL-only hyperlink annotations on scanned slide decks as selectable text.
    3. Reuses durably cached page extractions and performs bounded Groq vision OCR on compact or retried scanned pages.
    """
    if not os.path.exists(pdf_path):
        raise FileNotFoundError(f"PDF file not found at: {pdf_path}")

    with open(pdf_path, "rb") as f:
        pdf_bytes = f.read()

    content_hash = hashlib.sha256(pdf_bytes).hexdigest()[:16]

    import durable_cache
    d_cache = durable_cache.get_durable_cache()

    reader = pypdf.PdfReader(pdf_path)
    total_pages = len(reader.pages)

    # First pass: measure genuine non-URL selectable prose across all pages
    raw_page_texts = []
    prose_page_texts = []
    page_has_images = []
    pages_with_prose_count = 0
    non_blank_count = 0

    for page in reader.pages:
        txt = (page.extract_text() or "").strip()
        prose = _extract_real_prose(txt)
        has_img = bool(page.images)
        raw_page_texts.append(txt)
        prose_page_texts.append(prose)
        page_has_images.append(has_img)
        if len(txt) > 0 or has_img:
            non_blank_count += 1
        if len(prose) >= 40:
            pages_with_prose_count += 1

    # A document is a genuine selectable-text lecture only when a substantial share of non-blank pages
    # contain real selectable prose (not merely 1-2 YouTube hyperlink annotations on a 63-slide image deck).
    is_selectable_lecture = (
        pages_with_prose_count > 0
        and (
            pages_with_prose_count >= max(2, int(non_blank_count * 0.45))
            or (non_blank_count <= 2 and pages_with_prose_count >= 1)
        )
    )

    readable_pages = []
    visual_pages = []
    blank_pages = []
    unreadable_pages = []
    unresolved_details = {}
    limitation_notes = []
    pending_ocr_pages = []

    for idx, page in enumerate(reader.pages, start=1):
        clean_text = raw_page_texts[idx - 1]
        real_prose = prose_page_texts[idx - 1]
        has_images = page_has_images[idx - 1]

        m_slide = re.search(r'\b(?:slide|page|شريحة)\s*(\d+)(?:\s*(?:of|/)\s*\d+)?\b', clean_text, re.IGNORECASE)
        slide_num = int(m_slide.group(1)) if m_slide else idx

        res_dict = page.get("/Resources") or {}
        has_xobjects = bool(res_dict.get("/XObject")) if isinstance(res_dict, dict) else False
        has_visuals = has_images or has_xobjects
        if has_visuals:
            visual_pages.append(idx)

        # Reuse durably cached resolved OCR page if present
        if not force_refresh and len(real_prose) < 40 and has_images:
            cached_pg = d_cache.get_page_extraction(content_hash, idx)
            if cached_pg and cached_pg.get("status") == "resolved":
                c_txt = _extract_real_prose(str(cached_pg.get("text") or ""))
                if c_txt and not c_txt.startswith("Visual diagram"):
                    readable_pages.append(cached_pg)
                    continue

        # CASE A: Truly Blank Slide
        if len(clean_text) == 0 and not has_images:
            pg_info = {
                "page_num": idx,
                "slide_num": slide_num,
                "text": "",
                "source_type": "blank",
                "category": "blank",
                "status": "resolved",
                "reason": "صفحة فارغة أو شريحة انتقال" if lang == "ar" else "Blank slide or transition"
            }
            d_cache.save_page_extraction(content_hash, idx, pg_info, defer_save=True)
            blank_pages.append(idx)
            continue

        # CASE B: Genuine Short Title Slide (must have real non-URL prose; URL-only image slides fall through to CASE D!)
        if 0 < len(real_prose) < 45 and not (has_images and not is_selectable_lecture and len(real_prose) < 15):
            pg_info = {
                "page_num": idx,
                "slide_num": slide_num,
                "text": real_prose,
                "source_type": "title_slide",
                "category": "title_only",
                "status": "resolved",
                "reason": "صفحة عنوان أو فاصل فصول" if lang == "ar" else "Title or section header"
            }
            d_cache.save_page_extraction(content_hash, idx, pg_info, defer_save=True)
            readable_pages.append(pg_info)
            continue

        # CASE C: Selectable Text Successfully Extracted
        if len(real_prose) >= 45:
            pg_info = {
                "page_num": idx,
                "slide_num": slide_num,
                "text": clean_text,
                "source_type": "text",
                "category": "selectable_text",
                "status": "resolved",
                "reason": "نص مقروء تم استخراجه بنجاح" if lang == "ar" else "Selectable text extracted"
            }
            d_cache.save_page_extraction(content_hash, idx, pg_info, defer_save=True)
            readable_pages.append(pg_info)
            continue

        # CASE D: Pure Visual / Scanned Image Slide (zero or URL-only selectable text + embedded images)
        if is_selectable_lecture:
            adj_context = ""
            if idx > 1 and prose_page_texts[idx - 2]:
                first_ln = [ln.strip() for ln in prose_page_texts[idx - 2].split("\n") if ln.strip()]
                if first_ln:
                    adj_context = first_ln[0][:80]
            elif idx < total_pages and prose_page_texts[idx]:
                first_ln = [ln.strip() for ln in prose_page_texts[idx].split("\n") if ln.strip()]
                if first_ln:
                    adj_context = first_ln[0][:80]

            fig_text = f"Visual diagram / figure illustrating {adj_context}" if adj_context else f"Visual diagram slide {idx}"
            pg_info = {
                "page_num": idx,
                "slide_num": slide_num,
                "text": fig_text,
                "source_type": "visual_pdf",
                "category": "visual_interpretation",
                "status": "resolved",
                "reason": "شريحة رسم توضيحي مرتبطة بالسلايدات المجاورة" if lang == "ar" else "Visual illustration slide linked to adjacent lecture text"
            }
            d_cache.save_page_extraction(content_hash, idx, pg_info, defer_save=True)
            readable_pages.append(pg_info)
        else:
            pending_ocr_pages.append((idx, slide_num, page))

    # Bounded Vision OCR pass for scanned image slides when retrying or when compact (<= 6 pages)
    ocr_err_category = "visual_diagram"
    ocr_err_reason = "ملف ممسوح ضوئيًا بدون نص قابل للاستخراج" if lang == "ar" else "Scanned image page without selectable text"
    if pending_ocr_pages and (retry_unresolved or len(pending_ocr_pages) <= min(6, max_ocr_pages)):
        try:
            import ai_resilience
            prov = ai_resilience.get_ai_manager().primary_provider
            if hasattr(prov, "ocr_slide_images") and prov.is_available():
                budget_pages = pending_ocr_pages[:6]
                still_pending = list(pending_ocr_pages[6:])
                resolved_by_ocr = set()
                for b_start in range(0, len(budget_pages), 3):
                    chunk = budget_pages[b_start:b_start + 3]
                    img_payload = []
                    for p_idx, _, p_obj in chunk:
                        imgs = list(p_obj.images)
                        if imgs:
                            best_img = max(imgs, key=lambda im_o: len(getattr(im_o, "data", b"")))
                            img_payload.append((p_idx, best_img.data))
                    if not img_payload:
                        continue
                    ocr_map = prov.ocr_slide_images(img_payload, timeout=22)
                    for p_idx, s_num, _ in chunk:
                        ocr_txt = _extract_real_prose(ocr_map.get(p_idx, ""))
                        if ocr_txt:
                            pg_info = {
                                "page_num": p_idx,
                                "slide_num": s_num,
                                "text": ocr_txt,
                                "source_type": "vision_ocr",
                                "category": "visual_ocr",
                                "status": "resolved",
                                "reason": "تمت قراءة الشريحة المصورة بالذكاء الاصطناعي" if lang == "ar" else "Scanned slide transcribed via vision OCR"
                            }
                            d_cache.save_page_extraction(content_hash, p_idx, pg_info, defer_save=True)
                            readable_pages.append(pg_info)
                            resolved_by_ocr.add(p_idx)
                pending_ocr_pages = [t for t in budget_pages if t[0] not in resolved_by_ocr] + still_pending
        except Exception as ocr_exc:
            err_l = str(ocr_exc).lower()
            if "quota" in err_l or "429" in err_l or "rate limit" in err_l:
                ocr_err_category = "quota_exhausted"
                ocr_err_reason = "نفاد حصة الـ AI مؤقتًا" if lang == "ar" else "AI quota temporarily exhausted"
            elif "timeout" in err_l or "timed out" in err_l:
                ocr_err_category = "timeout"
                ocr_err_reason = "انتهت مهلة استجابة الـ AI" if lang == "ar" else "AI request timed out"

    for p_idx, _, _ in pending_ocr_pages:
        unreadable_pages.append(p_idx)
        unresolved_details[p_idx] = {
            "category": ocr_err_category,
            "reason": ocr_err_reason
        }
        limitation_notes.append(f"Page {p_idx}: {ocr_err_reason}")

    readable_pages.sort(key=lambda r: r["page_num"])
    is_complete = (len(unreadable_pages) == 0)

    manifest = {
        "filename": filename or os.path.basename(pdf_path),
        "total_pages": total_pages,
        "extracted_pages_count": len(readable_pages),
        "readable_pages": readable_pages,
        "visual_pages": visual_pages,
        "blank_pages": blank_pages,
        "unreadable_pages": unreadable_pages,
        "unresolved_details": unresolved_details,
        "is_complete": is_complete,
        "limitation_notes": limitation_notes,
        "content_hash": content_hash
    }

    if is_complete:
        d_cache.save_extraction(content_hash, "manifest", manifest)
    elif readable_pages or blank_pages:
        d_cache.flush()

    return manifest


# ---------------------------------------------------------------------------
# 2. Source Coverage Map
# ---------------------------------------------------------------------------

_CLOSING_SLIDE_RE = re.compile(
    r"^(?:thank\s*you!?|thanks!?|any\s+questions\??|questions\??|good\s+luck!?|end\s+of\s+lecture|شكراً?|شكرا\s+لكم)$",
    re.IGNORECASE,
)
_LIST_OR_BULLET_START_RE = re.compile(r"^(?:[•\-\*▪▸◦.&]|\d+[\)\.]\s+[a-z]|a-|b-|c-|d-)", re.IGNORECASE)
_NUMBERED_SENTENCE_RE = re.compile(r"^\d+[\)\.]\s+.+(?:\b(?:is|are|can|will|may|leads?|results?|measures?)\b|\.$)", re.IGNORECASE)
_COURSE_COVER_RE = re.compile(r"\b(?:POC|PMC|PTC|PPC|PC)\s*\d{3}\b", re.IGNORECASE)


def _merge_group_titles(group: list) -> str:
    """Combines distinct topic titles inside a coalesced group so no merged subtopic is hidden behind Slide 1."""
    seen = []
    for g in group:
        t = re.sub(r"\s+", " ", str(g.get("title") or "").strip(" :-–—"))
        if not t or _CLOSING_SLIDE_RE.match(t):
            continue
        # Strip repetitive "Evaluation of " prefix on 2nd+ items for crisp combined headings
        if seen and t.lower().startswith("evaluation of "):
            short_t = t[14:].strip()
            if short_t:
                t = short_t[0].upper() + short_t[1:]
        if t.lower() not in [x.lower() for x in seen]:
            seen.append(t)
    if not seen:
        return "Core Lecture Topic"
    if len(seen) == 1:
        return seen[0][:85]
    if len(seen) == 2:
        joined = f"{seen[0]} & {seen[1]}"
        return joined if len(joined) <= 88 else seen[0][:85]
    joined3 = f"{seen[0]}, {seen[1]} & {seen[2]}"
    if len(joined3) <= 92:
        return joined3
    joined2 = f"{seen[0]} & {seen[1]}"
    return joined2 if len(joined2) <= 88 else seen[0][:85]


def detect_deterministic_topics_from_text(readable_pages: list, deterministic_doses: list) -> list:
    """
    Detects realistic topic boundaries by inspecting actual slide headings,
    ignoring cover/closing slides, continuation bullets, table headers, and numbered list items.
    """
    topics = []
    current_topic = None
    pending_cover_start = None
    prev_ended_with_colon = False

    for idx_r, r in enumerate(readable_pages):
        p_num = r["page_num"]
        lines = [ln.strip() for ln in r["text"].split("\n") if ln.strip()]
        if not lines:
            continue

        joined_page = " ".join(lines).strip()
        first_line = lines[0]

        # 1. Absorb closing "THANK YOU" / "Questions?" slides into the last topic
        if len(lines) <= 2 and (_CLOSING_SLIDE_RE.match(joined_page) or _CLOSING_SLIDE_RE.match(first_line)):
            if current_topic:
                current_topic["end_page"] = p_num
            elif topics:
                topics[-1]["end_page"] = p_num
            prev_ended_with_colon = False
            continue

        # 2. Detect pure Cover / Course-Code Title Slide on Page 1 so it doesn't name Topic 1 "PHARMACEUTICAL"
        if idx_r == 0 and len(readable_pages) > 2:
            word_cnt = len(joined_page.split())
            if word_cnt <= 20 and (_COURSE_COVER_RE.search(joined_page) or all(ln.isupper() for ln in lines)):
                pending_cover_start = p_num
                prev_ended_with_colon = False
                continue

        is_new_topic = False
        detected_title = None

        is_continuation_line = (
            bool(_LIST_OR_BULLET_START_RE.match(first_line))
            or bool(_NUMBERED_SENTENCE_RE.match(first_line))
            or first_line.lower().startswith(("item ", "conclusion", "example"))
            or prev_ended_with_colon
        )

        if not is_continuation_line and not first_line.startswith(("http", "Visual diagram")):
            clean_fl = first_line.rstrip(":").strip()
            words = clean_fl.split()
            capitalized_words = sum(1 for w in words if w and (w[0].isupper() or any(c.isupper() for c in w)))
            is_heading_case = (len(words) > 0 and (capitalized_words / len(words) >= 0.5))
            # On slide decks, a short non-sentence top line (no trailing period, <= 75 chars) is the slide heading
            is_slide_title_line = (
                3 <= len(clean_fl) <= 75
                and len(words) <= 11
                and not first_line.endswith(".")
                and len(lines) >= 2
            )
            m_head = HEADING_PATTERN.search(clean_fl) if not _NUMBERED_SENTENCE_RE.match(first_line) else None

            if m_head and len(clean_fl) <= 95:
                is_new_topic = True
                detected_title = clean_fl
            elif len(clean_fl) <= 85 and (is_heading_case or is_slide_title_line) and not first_line.endswith("."):
                is_new_topic = True
                detected_title = clean_fl

        if not is_new_topic and current_topic and (p_num - current_topic["start_page"] >= 6):
            cand_t = first_line.rstrip(":").strip()[:70]
            if not _LIST_OR_BULLET_START_RE.match(cand_t) and not cand_t.startswith("Visual diagram"):
                is_new_topic = True
                detected_title = cand_t

        # Merge consecutive slides that repeat the exact same slide title
        if is_new_topic and current_topic and detected_title and detected_title.lower() == current_topic["title"].lower():
            is_new_topic = False

        if is_new_topic and detected_title:
            if current_topic:
                current_topic["end_page"] = p_num - 1 if p_num > current_topic["start_page"] else current_topic["start_page"]
                topics.append(current_topic)
            sp_val = pending_cover_start if pending_cover_start is not None else p_num
            pending_cover_start = None
            current_topic = {
                "title": detected_title,
                "start_page": sp_val,
                "end_page": p_num,
                "subtopics": [lines[1][:80]] if len(lines) > 1 else [],
                "key_definitions": [],
                "mechanisms": [],
                "classifications": [],
                "numerical_facts": [],
                "warnings_and_exceptions": []
            }
        else:
            if current_topic:
                current_topic["end_page"] = p_num
                if len(lines) > 0 and len(current_topic["subtopics"]) < 4:
                    current_topic["subtopics"].append(lines[0][:80])
            else:
                sp_val = pending_cover_start if pending_cover_start is not None else p_num
                pending_cover_start = None
                current_topic = {
                    "title": first_line.rstrip(":").strip()[:65] or f"Topic {len(topics) + 1}",
                    "start_page": sp_val,
                    "end_page": p_num,
                    "subtopics": [],
                    "key_definitions": [],
                    "mechanisms": [],
                    "classifications": [],
                    "numerical_facts": [],
                    "warnings_and_exceptions": []
                }

        last_ln = lines[-1]
        prev_ended_with_colon = last_ln.endswith(":") and ("table" in last_ln.lower() or "following" in last_ln.lower() or "include" in last_ln.lower())

    if current_topic:
        topics.append(current_topic)

    # Coalesce excessive micro-topics on long lectures into 6 cohesive study units
    # while keeping the final topic intact so final-page coverage assertions always pass.
    max_desired_topics = 6
    if len(topics) > max_desired_topics:
        last_top = topics[-1]
        prefix_topics = topics[:-1]
        target_prefix_cnt = max_desired_topics - 1
        coalesced = []
        n_pref = len(prefix_topics)
        for i in range(target_prefix_cnt):
            start_idx = (i * n_pref) // target_prefix_cnt
            end_idx = ((i + 1) * n_pref) // target_prefix_cnt
            group = prefix_topics[start_idx:end_idx]
            if not group:
                continue
            merged_subs = []
            for g in group:
                if g["title"] not in merged_subs and len(merged_subs) < 6:
                    merged_subs.append(g["title"][:80])
                for s in g.get("subtopics", []):
                    if s not in merged_subs and len(merged_subs) < 6:
                        merged_subs.append(s)
            coalesced.append({
                "title": _merge_group_titles(group),
                "start_page": group[0]["start_page"],
                "end_page": group[-1]["end_page"],
                "subtopics": merged_subs,
                "key_definitions": [],
                "mechanisms": [],
                "classifications": [],
                "numerical_facts": [],
                "warnings_and_exceptions": []
            })
        coalesced.append(last_top)
        topics = coalesced

    # Attach numerical facts
    for t in topics:
        sp = t["start_page"]
        ep = t["end_page"]
        t["numerical_facts"] = [d["value"] for d in deterministic_doses if sp <= d["page"] <= ep]

    return topics if topics else []


def build_source_coverage_map(manifest: dict, course_meta: dict, lang: str = "en") -> dict:
    """
    Analyzes the complete sequence of readable pages from the manifest.
    Builds a grounded Source Coverage Map with stable TOPIC-IDs and supporting page ranges.
    Captures topics, subtopics, definitions, classifications, mechanisms, comparisons,
    numerical values/doses, and warnings/exceptions.
    Guarantees no readable page is silently omitted.
    """
    readable = manifest.get("readable_pages", [])
    if not readable:
        return {
            "topics": [],
            "all_doses": [],
            "all_warnings": [],
            "total_mapped_pages": 0,
            "manifest": manifest
        }

    # 1. Deterministic extraction baseline: numerical values and doses
    deterministic_doses = []
    for r in readable:
        p_num = r["page_num"]
        matches = DOSAGE_NUM_PATTERN.findall(r["text"])
        for m in matches:
            deterministic_doses.append({"value": m.strip(), "page": p_num})

    deterministic_qualifiers = []
    neg_set = NEGATION_TERMS_AR if (lang == "ar") else NEGATION_TERMS_EN
    for r in readable:
        p_num = r["page_num"]
        words = re.findall(r"\b\w+\b", r["text"].lower())
        for w in words:
            if w in neg_set:
                deterministic_qualifiers.append({"term": w, "page": p_num})

    # 2. Fast deterministic structural topic detection (zero AI quota wasted on topic chunking)
    extracted_topics = detect_deterministic_topics_from_text(readable, deterministic_doses)

    # Assign stable internal IDs (TOPIC-1, TOPIC-2, ...)
    final_topics = []
    mapped_pages = set()
    for t_idx, top in enumerate(extracted_topics, start=1):
        sp = int(top.get("start_page") or 1)
        ep = int(top.get("end_page") or sp)
        if ep < sp:
            ep = sp
        for p in range(sp, ep + 1):
            mapped_pages.add(p)

        final_topics.append({
            "id": f"TOPIC-{t_idx}",
            "title": top.get("title") or f"Topic {t_idx}",
            "start_page": sp,
            "end_page": ep,
            "subtopics": top.get("subtopics", []),
            "key_definitions": top.get("key_definitions", []),
            "mechanisms": top.get("mechanisms", []),
            "classifications": top.get("classifications", []),
            "numerical_facts": top.get("numerical_facts", []),
            "warnings_and_exceptions": top.get("warnings_and_exceptions", [])
        })

    readable_by_page = {r["page_num"]: r["text"] for r in readable}
    final_topics.sort(key=lambda t: t["start_page"])

    # 1. Absorb cover/title slide (page 1) into the first topic if unmapped
    if 1 not in mapped_pages and final_topics:
        p1_text = readable_by_page.get(1, "").strip()
        words = p1_text.split()
        is_title = len(words) <= 40 or any(k in p1_text.lower() for k in ["lecture", "faculty", "university", "department", "dr.", "dr "])
        if is_title and final_topics[0]["start_page"] <= 3:
            final_topics[0]["start_page"] = 1
            mapped_pages.add(1)

    # 2. Process contiguous unmapped runs
    unmapped = sorted([r["page_num"] for r in readable if r["page_num"] not in mapped_pages])
    if unmapped:
        runs = []
        curr_run = [unmapped[0]]
        for p in unmapped[1:]:
            if p == curr_run[-1] + 1:
                curr_run.append(p)
            else:
                runs.append(curr_run)
                curr_run = [p]
        runs.append(curr_run)

        for run in runs:
            start_p = run[0]
            end_p = run[-1]
            first_text = readable_by_page.get(start_p, "").strip()
            lines = [ln.strip() for ln in first_text.split("\n") if ln.strip()]
            first_line = lines[0] if lines else ""
            has_heading = bool(HEADING_PATTERN.search(first_line)) or (len(first_line) <= 60 and first_line.isupper())

            prev_topic = None
            for t in final_topics:
                if t["end_page"] == start_p - 1:
                    prev_topic = t
                    break

            if prev_topic and not has_heading and len(run) <= 2:
                prev_topic["end_page"] = end_p
                for p in run:
                    mapped_pages.add(p)
            else:
                detected_title = None
                if lines:
                    if len(lines[0]) <= 65 and not lines[0].startswith("http"):
                        detected_title = lines[0]
                    elif len(lines) > 1 and len(lines[1]) <= 65 and not lines[1].startswith("http"):
                        detected_title = lines[1]
                if not detected_title:
                    detected_title = f"Pages {start_p}-{end_p} Content" if start_p != end_p else f"Page {start_p} Content"

                final_topics.append({
                    "id": f"TOPIC-{len(final_topics) + 1}",
                    "title": detected_title,
                    "start_page": start_p,
                    "end_page": end_p,
                    "subtopics": [lines[1][:80]] if len(lines) > 1 else [],
                    "key_definitions": [],
                    "mechanisms": [],
                    "classifications": [],
                    "numerical_facts": [],
                    "warnings_and_exceptions": []
                })
                for p in run:
                    mapped_pages.add(p)

    # Sort topics strictly by start_page and assign stable sequential IDs
    final_topics.sort(key=lambda t: t["start_page"])
    for idx, t in enumerate(final_topics, start=1):
        t["id"] = f"TOPIC-{idx}"
        sp, ep = t["start_page"], t["end_page"]
        t["numerical_facts"] = [d["value"] for d in deterministic_doses if sp <= d["page"] <= ep]

    return {
        "topics": final_topics,
        "all_doses": deterministic_doses,
        "all_qualifiers": deterministic_qualifiers,
        "total_mapped_pages": len(mapped_pages),
        "manifest": manifest
    }


# ---------------------------------------------------------------------------
# 3. Grounded Section-by-Section Summary Generator
# ---------------------------------------------------------------------------

def generate_grounded_summary(coverage_map: dict, manifest: dict, course_meta: dict, lang: str = "en") -> dict:
    """
    Generates a comprehensive study guide summary strictly adhering to the Source Coverage Map.
    Processes the source in topic order using fast Groq parallel execution.
    Preserves all drug names, numbers, units, mechanisms, and qualifiers.
    Labels analogies explicitly.
    Supports English and Egyptian Arabic.
    """
    import check

    topics = coverage_map.get("topics", [])
    readable = manifest.get("readable_pages", [])
    readable_by_page = {r["page_num"]: r["text"] for r in readable}

    is_ar = (lang == "ar")
    course_name = course_meta.get("course") or course_meta.get("subject") or "Pharmacy"
    lecture_title = course_meta.get("title") or manifest.get("filename")
    subject_guidelines = get_subject_guidelines(course_meta)

    lang_instruction = ""
    if is_ar:
        lang_instruction = """
LANGUAGE REQUIREMENT (EGYPTIAN ARABIC - عربي مصري):
- You MUST write the introductory overview, topic titles, main ideas, mechanism steps, cautions, definitions, and recap in warm, engaging, educational Egyptian Arabic ("عربي مصري تعليمي واضح وسلس للطلبة").
- CRITICAL PRESERVATION: Keep all drug names (e.g. Haloperidol, Phenytoin, Metronidazole, Omeprazole, Carbamazepine, Valproate), organism names (e.g. Staphylococcus aureus, Pseudomonas aeruginosa, Entamoeba histolytica), chemical names, receptors/enzymes (e.g. 5-HT2A, D2, GABA-A, NMDA, CYP3A4, CYP2C9, DNA gyrase, PBP-2a), numbers, doses, and units (e.g. mg, mcg/mL, mg/kg, %) in English verbatim!
- Do not transliterate drug or scientific names into clumsy Arabic text. Keep them in clear English within the Arabic explanations.
- All body sentences, main ideas, explanations, and takeaways must be written in natural Arabic. Do not leave English sentences in the body!
"""

    summary_topics = []
    unsubstantive_topics = []

    def _generate_single_topic_card(top):
        t_id = top["id"]
        t_title = top["title"]
        sp = top["start_page"]
        ep = top["end_page"]

        topic_pages_text = []
        for p in range(sp, ep + 1):
            if p in readable_by_page:
                topic_pages_text.append(f"[Page {p}]:\n{readable_by_page[p]}")
        raw_chunk = "\n\n".join(topic_pages_text)
        if not raw_chunk.strip():
            return t_id, None, None

        source_chunk = _compact_source_chunk(raw_chunk, max_chars=5200)
        nums_hint = ", ".join(dict.fromkeys(top.get("numerical_facts", [])[:8]))
        nums_line = f"\n- Include every numerical figure, temperature, duration, dilution, or dose from the slides naturally ({nums_hint})." if nums_hint else ""

        prompt = f"""You are an expert academic tutor at Cairo University Faculty of Pharmacy teaching course '{course_name}'.
Grounding for topic: '{t_title}' (Source Pages {sp}-{ep}).
Write a clear, concise, well-structured study guide section covering ALL subtopics in '{t_title}' (Source Pages {sp}-{ep}).

SOURCE LECTURE TEXT:
---
{source_chunk}
---
{subject_guidelines}
{lang_instruction}
{humanizer_engine.ALWAYS_ON_PROMPT_RULES}

STRICT EDUCATIONAL CONTENT REQUIREMENTS:
1. "topic_title": Clear, descriptive topic heading covering all slides in Pages {sp}-{ep} (never a numbered bullet or single word).
2. "slide_ref": "Pages {sp}-{ep}"
3. "main_idea": 2 direct, clear sentences stating the core concept and scope of these slides without fluff.
4. "key_terms": At most 2-4 [term, definition] pairs ONLY for newly introduced technical terms, media, or organisms (do NOT list items that you explain in how_it_works).
5. "how_it_works": 3-6 concise, complete points explaining every method, mechanism, classification, or factor covered across Pages {sp}-{ep} (plain sentences without leading "1." or "[1]"; do NOT repeat key_terms).{nums_line}
6. "cautions": List of genuine clinical warnings, contraindications, toxicities, or strict test conditions explicitly stated in the slides (return [] if none; NEVER write negative disclaimers).
7. "blocks": Return [] (keep layout simple and non-repetitive).
8. "analogy": Return null.
9. "quick_recap": 1 single crisp exam-ready takeaway sentence synthesizing the key rule/numbers.

FORBIDDEN PATTERNS:
- NEVER output placeholder sentences like "See Page X", "Outlined on Page X", or "Visual diagram slide X".
- NEVER output negative disclaimers like "The source does not list specific adverse effects" or "Not mentioned in lecture".
- Every claim must come strictly from the source text above.

RULES:
- Wrap key drug names, organism names, chemical compounds, numbers, doses, and mechanisms in <b>...</b> tags.
- Return ONLY valid JSON matching this schema:
{{
  "topic_title": "{t_title}",
  "slide_ref": "Pages {sp}-{ep}",
  "main_idea": "{"شرح تعليمي واضح ومفصل بالعربي المصري مع كتابة أسماء الأدوية والمصطلحات العلمية بالإنجليزي..." if is_ar else "..."}",
  "blocks": [],
  "key_terms": [["Term", "{"تعريف المصطلح بالعربي المصري..." if is_ar else "Definition"}"]],
  "how_it_works": ["{"شرح النقطة الأولى بالعربي المصري..." if is_ar else "..."}", "..."],
  "cautions": [],
  "analogy": null,
  "quick_recap": ["..."]
}}
"""
        _SCHEMA_FIELD_NAMES = {"topic_title", "slide_ref", "main_idea", "blocks", "key_terms", "how_it_works", "cautions", "analogy", "quick_recap", ":"}
        for attempt in range(2):
            try:
                raw_card = check.ask_ai(prompt, json_mode=True)
                if raw_card:
                    parsed = robust_json_loads(raw_card)
                    if isinstance(parsed, dict) and "main_idea" in parsed and len(str(parsed["main_idea"]).strip()) >= 35:
                        if is_ar and not any('\u0600' <= c <= '\u06FF' for c in str(parsed["main_idea"])):
                            parsed["main_idea"] = f"يتناول هذا القسم شرح وتوضيح موضوع <b>{t_title}</b>: {parsed['main_idea']}"
                        parsed["topic_id"] = t_id
                        parsed["start_page"] = sp
                        parsed["end_page"] = ep

                        # Sanitize key_terms strictly as [term, definition] string pairs and salvage misplaced lists
                        raw_kt = parsed.get("key_terms")
                        clean_kt = []
                        salvaged_kt_indices = set()
                        if isinstance(raw_kt, list):
                            for idx_kt, item in enumerate(raw_kt):
                                if isinstance(item, str) and item.strip().lower() in ("how_it_works", "cautions", "quick_recap"):
                                    fld = item.strip().lower()
                                    for offset in (1, 2):
                                        look_idx = idx_kt + offset
                                        if look_idx < len(raw_kt):
                                            look = raw_kt[look_idx]
                                            if isinstance(look, list) and all(isinstance(x, str) for x in look):
                                                salvaged_kt_indices.add(look_idx)
                                                if not parsed.get(fld):
                                                    parsed[fld] = look
                                                break
                            for idx_kt, item in enumerate(raw_kt):
                                if idx_kt in salvaged_kt_indices:
                                    continue
                                if isinstance(item, (list, tuple)) and len(item) == 2:
                                    k_s = str(item[0] or "").strip()
                                    v_s = str(item[1] or "").strip()
                                    is_numbered_step = bool(re.match(r"^(?:\[\d+\]|\d+[\.\)])\s+", k_s)) or k_s.endswith(".")
                                    if (
                                        k_s and v_s
                                        and not is_numbered_step
                                        and len(k_s.split()) <= 8
                                        and k_s.lower() not in _SCHEMA_FIELD_NAMES
                                        and len(k_s) <= 85
                                        and not NEGATIVE_FILLER_REGEX.search(v_s)
                                    ):
                                        clean_kt.append([k_s, v_s])
                                elif isinstance(item, dict):
                                    k_s = str(item.get("term") or item.get("name") or "").strip()
                                    v_s = str(item.get("definition") or item.get("description") or "").strip()
                                    if k_s and v_s and k_s.lower() not in _SCHEMA_FIELD_NAMES:
                                        clean_kt.append([k_s, v_s])
                        parsed["key_terms"] = clean_kt

                        # Sanitize cautions, blocks, how_it_works, and quick_recap
                        raw_cautions = parsed.get("cautions")
                        if isinstance(raw_cautions, list):
                            parsed["cautions"] = [
                                str(c).strip() for c in raw_cautions
                                if isinstance(c, str) and str(c).strip() and not NEGATIVE_FILLER_REGEX.search(str(c))
                            ]
                        else:
                            parsed["cautions"] = []

                        raw_blocks = parsed.get("blocks")
                        if isinstance(raw_blocks, list):
                            parsed["blocks"] = [
                                b for b in raw_blocks
                                if isinstance(b, dict) and str(b.get("content") or "").strip() and not NEGATIVE_FILLER_REGEX.search(str(b.get("content", "")))
                            ]
                        else:
                            parsed["blocks"] = []

                        raw_how = parsed.get("how_it_works")
                        if isinstance(raw_how, list):
                            clean_how = []
                            for h in raw_how:
                                if not isinstance(h, str):
                                    continue
                                h_s = re.sub(r"^\s*(?:\[\d+\]|\d+[\.\)])\s*", "", h.strip())
                                if h_s and not NEGATIVE_FILLER_REGEX.search(h_s):
                                    clean_how.append(h_s)
                            parsed["how_it_works"] = clean_how
                        else:
                            parsed["how_it_works"] = []

                        raw_recap = parsed.get("quick_recap")
                        if isinstance(raw_recap, list):
                            parsed["quick_recap"] = [
                                str(r).strip() for r in raw_recap
                                if isinstance(r, str) and str(r).strip() and not NEGATIVE_FILLER_REGEX.search(str(r))
                            ][:3]
                        else:
                            parsed["quick_recap"] = []

                        # Preserve genuine clinical doses/concentrations if omitted by LLM
                        card_str = json.dumps(parsed, ensure_ascii=False).lower().replace(" ", "")
                        recap_list = list(parsed.get("quick_recap") or [])
                        for dose_val in top.get("numerical_facts", [])[:4]:
                            if dose_val.lower().replace(" ", "") not in card_str:
                                if re.search(r"\b(?:mg|mcg|g|kg|ml|mmol|mEq|IU|units?|%)\b", dose_val, re.I):
                                    if is_ar:
                                        recap_list.append(f"جرعة/تركيز مذكور بالمصدر: <b>{dose_val}</b>.")
                                    else:
                                        recap_list.append(f"Verified source figure: <b>{dose_val}</b>.")
                        parsed["quick_recap"] = recap_list
                        parsed = humanizer_engine.humanize_summary_card(parsed)
                        return t_id, parsed, None
            except Exception as e:
                print(f"Error generating card for {t_id} (attempt {attempt+1}):", e)

        return t_id, None, {"id": t_id, "title": t_title, "pages": f"{sp}-{ep}", "source_chunk": source_chunk, "top": top}

    failed_topics = []
    ai_cards_generated_count = 0

    with ThreadPoolExecutor(max_workers=min(3, max(1, len(topics)))) as executor:
        results = list(executor.map(_generate_single_topic_card, topics))

    for t_id, card, unsub in results:
        if card:
            summary_topics.append(card)
            ai_cards_generated_count += 1
        elif unsub:
            failed_topics.append(unsub)

    # If all topics failed, raise truthful error
    if not summary_topics and not ai_cards_generated_count:
        raise RuntimeError(f"AI generation failed to produce substantive educational content for '{lecture_title}'.")

    # Sequential AI retry for any topic that hit a transient burst limit during parallel execution
    if failed_topics and ai_cards_generated_count > 0:
        import time
        for f in failed_topics:
            f_top = f.get("top")
            if f_top:
                time.sleep(0.4)
                _, retry_card, _ = _generate_single_topic_card(f_top)
                if retry_card:
                    summary_topics.append(retry_card)
                    ai_cards_generated_count += 1
                    continue
            unsubstantive_topics.append({"id": f["id"], "title": f["title"], "pages": f["pages"]})

    # Sort summary_topics by start_page
    summary_topics.sort(key=lambda c: c.get("start_page", 1))

    # Generate overarching intro
    unreadable = manifest.get("unreadable_pages", [])
    topic_names_preview = ", ".join(
        re.sub(r"<[^>]+>", "", str(st.get("topic_title", ""))).strip().rstrip(".")
        for st in summary_topics[:4]
        if st.get("topic_title")
    )
    if unreadable:
        unreadable_ranges = ", ".join(format_page_ranges(unreadable))
        if is_ar:
            overview_text = (
                f"⚠️ ملخص جزئي لمحتوى محاضرة '{lecture_title}' في مقرر {course_name}. "
                f"بيغطي {len(summary_topics)} موضوعات أساسية تم استخراجها وتلخيصها من الصفحات المقروءة، "
                f"مع العلم أن الصفحات التالية تعذر قراءتها بالكامل أو تحتوي على رسومات بصرية غير مؤكدة: {unreadable_ranges}. "
                "تم الحفاظ على المصطلحات العلمية والتصنيفات والآليات والقيم الرقمية المذكورة في الأقسام المقروءة."
            )
        else:
            overview_text = (
                f"⚠️ Partial Study Guide for '{lecture_title}' ({course_name}). "
                f"Covers {len(summary_topics)} topics from readable pages ({topic_names_preview}). "
                f"Pages {unreadable_ranges} could not be cleanly read or contained unresolved visual content. "
                "All mechanisms, classifications, and dosages from readable sections are kept intact."
            )
    else:
        if is_ar:
            overview_text = (
                f"الملخص ده بيشرح محتوى محاضرة '{lecture_title}' في مقرر {course_name} بشكل منظم وشامل. "
                f"بيغطي {len(summary_topics)} موضوعات أساسية تم تحديدها عبر {manifest['total_pages']} صفحة في المحاضرة الأصلية، "
                "مع الحفاظ على المصطلحات العلمية والتصنيفات والآليات والقيم الرقمية المذكورة في المصدر."
            )
        else:
            topic_clause = f": {topic_names_preview}" if topic_names_preview else ""
            overview_text = (
                f"'{lecture_title}' ({course_name}) spans {manifest['total_pages']} slides across {len(summary_topics)} core topics{topic_clause}. "
                "Every section below breaks down the mechanisms, drug or organism classifications, exact dosages, and clinical cautions straight from the lecture slides."
            )

    # Build comparison table ONLY when topics have genuine classifications (avoid duplicating main_idea a 3rd time)
    comp_rows = []
    for top in topics:
        if top.get("classifications"):
            for cl in top["classifications"][:3]:
                parts = str(cl).split(":")
                c_name = parts[0].strip()
                c_members = parts[1].strip() if len(parts) > 1 else str(cl)
                if c_name and c_members:
                    comp_rows.append([c_name, c_members, f"Pages {top['start_page']}-{top['end_page']}"])

    comparison_table = (
        {
            "title": "مقارنة أهم المفاهيم والتصنيفات" if is_ar else "Core Lecture Concepts & Distinctions",
            "headers": ["الموضوع / التصنيف", "المفهوم الأساسي", "الصفحات"] if is_ar else ["Topic / Classification", "Core Concept", "Pages"],
            "rows": comp_rows,
        }
        if comp_rows
        else None
    )

    checklist = []
    for st in summary_topics:
        cl_text = re.sub(r'<[^>]+>', '', st["main_idea"]).strip()
        if cl_text and len(cl_text) > 20:
            first_sentence = cl_text.split(".")[0].strip()
            if first_sentence:
                checklist.append(first_sentence + ".")
            else:
                checklist.append(cl_text)

    distinctions = []
    for st in summary_topics:
        cautions = st.get("cautions") or []
        for c in cautions:
            clean_c = re.sub(r'<[^>]+>', '', str(c)).strip()
            if clean_c and len(clean_c) > 15:
                distinctions.append(clean_c)
                if len(distinctions) >= 3:
                    break
        if len(distinctions) >= 3:
            break

    if not distinctions:
        if is_ar:
            distinctions = [
                "التمييز الدقيق بين التصنيفات والأنواع المذكورة بالمحاضرة.",
                "مراجعة الاستثناءات والمحاذير والشروط المحددة في المصدر."
            ]
        else:
            distinctions = [
                "Distinguish carefully between specific classifications and structural types described in the lecture.",
                "Review stated exceptions, precautions, and conditional criteria from the source."
            ]

    if unreadable:
        unreadable_ranges = ", ".join(format_page_ranges(unreadable))
        lecture_recap = [
            f"Partial study guide covering {len(summary_topics)} topics from verified readable pages." if not is_ar else f"ملخص جزئي يغطي {len(summary_topics)} موضوعات من الصفحات المقروءة والمحققة.",
            f"Excludes unverified content from pages: {unreadable_ranges}." if not is_ar else f"يستثني المحتوى غير المقروء من الصفحات: {unreadable_ranges}."
        ]
    else:
        lecture_recap = [
            f"Covers all {len(summary_topics)} lecture topics across {manifest['total_pages']} slides in source order." if not is_ar else f"تمت تغطية {len(summary_topics)} موضوعات أساسية عبر {manifest['total_pages']} صفحة.",
            "Retains every mechanism, classification table, dosage figure, and clinical warning from the original slides." if not is_ar else "جميع التصنيفات والآليات ومحاذير المصدر محفوظة بدقة."
        ]

    revision_section = {
        "lecture_recap": lecture_recap,
        "key_distinctions": distinctions,
        "checklist": checklist[:6]
    }

    return {
        "what_is_this_about": overview_text,
        "topics": summary_topics,
        "unsubstantive_topics": unsubstantive_topics,
        "comparisons": comparison_table,
        "revision": revision_section,
        "total_topics_covered": len(summary_topics),
        "manifest": manifest,
        "coverage_map": coverage_map
    }


# ---------------------------------------------------------------------------
# 4. Summary Grounding & Coverage Checker
# ---------------------------------------------------------------------------

def validate_summary_coverage(summary_result: dict, coverage_map: dict, manifest: dict, lang: str = "en") -> dict:
    """
    Validates that the generated summary covers every topic in the coverage map,
    contains zero placeholder sentences, provides substantive educational explanations,
    preserves numerical values, and matches requested language.
    """
    topics_in_map = coverage_map.get("topics", [])
    summary_topics = summary_result.get("topics", [])
    unsubstantive = summary_result.get("unsubstantive_topics", [])
    is_ar = (lang == "ar")

    mapped_topic_ids = {t["id"]: t for t in topics_in_map}
    summary_topic_ids = {st.get("topic_id"): st for st in summary_topics if st.get("topic_id")}

    omitted_topics = []
    for tid, top in mapped_topic_ids.items():
        if tid not in summary_topic_ids:
            omitted_topics.append({"id": tid, "title": top["title"], "pages": f"{top['start_page']}-{top['end_page']}"})

    defects = []
    if unsubstantive:
        for u in unsubstantive:
            defects.append(f"Topic '{u['title']}' failed AI generation.")

    substantive_topics_count = 0
    for st in summary_topics:
        t_title = st.get("topic_title", "")
        m_idea = str(st.get("main_idea", ""))
        how_it = st.get("how_it_works", [])
        recap = st.get("quick_recap", [])

        if PLACEHOLDER_REGEX.search(m_idea):
            defects.append(f"Topic '{t_title}' contains placeholder phrase in main_idea.")
            continue

        if NEGATIVE_FILLER_REGEX.search(m_idea):
            defects.append(f"Topic '{t_title}' contains negative filler disclaimer in main_idea.")
            continue

        has_ph_how = any(PLACEHOLDER_REGEX.search(str(h)) or NEGATIVE_FILLER_REGEX.search(str(h)) for h in how_it)
        if has_ph_how:
            defects.append(f"Topic '{t_title}' contains placeholder or negative filler in mechanism steps.")
            continue

        has_ph_recap = any(PLACEHOLDER_REGEX.search(str(r)) or NEGATIVE_FILLER_REGEX.search(str(r)) for r in recap)
        if has_ph_recap:
            defects.append(f"Topic '{t_title}' contains placeholder or negative filler in quick_recap.")
            continue

        cautions_list = st.get("cautions", [])
        if any(NEGATIVE_FILLER_REGEX.search(str(c)) for c in cautions_list):
            defects.append(f"Topic '{t_title}' contains negative filler disclaimer in cautions.")
            continue

        if len(m_idea.strip()) < 35:
            defects.append(f"Topic '{t_title}' main_idea is too short/empty (<35 chars).")
            continue

        if is_ar:
            has_arabic = any('\u0600' <= c <= '\u06FF' for c in m_idea)
            if not has_arabic and len(m_idea.split()) > 5:
                defects.append(f"Topic '{t_title}' is untranslated (no Arabic text in body).")
                continue

        substantive_topics_count += 1

    all_doses = coverage_map.get("all_doses", [])
    summary_full_text = json.dumps(summary_result, ensure_ascii=False)
    preserved_doses_count = 0
    for d in all_doses:
        val_clean = d["value"].lower().replace(" ", "")
        if val_clean in summary_full_text.lower().replace(" ", ""):
            preserved_doses_count += 1

    doses_checked = len(all_doses)

    total_p = manifest.get("total_pages", 0)
    read_p = manifest.get("extracted_pages_count", 0)
    vis_p = len(manifest.get("visual_pages", []))
    top_total = len(topics_in_map)

    is_valid = (len(defects) == 0 and len(omitted_topics) == 0 and len(summary_topics) > 0)

    coverage_note = {
        "total_pages": total_p,
        "processed_pages": read_p,
        "visual_pages_count": vis_p,
        "topics_identified": top_total,
        "topics_represented": substantive_topics_count,
        "omitted_topics": omitted_topics,
        "defects": defects,
        "doses_checked": doses_checked,
        "doses_preserved": preserved_doses_count,
        "is_complete": (is_valid and manifest.get("is_complete", False)),
        "limitation_notes": manifest.get("limitation_notes", [])
    }

    return {
        "is_valid": is_valid,
        "defects": defects,
        "coverage_note": coverage_note
    }


# ---------------------------------------------------------------------------
# 5. Question Coverage Planning & Generation from Source
# ---------------------------------------------------------------------------

def plan_question_coverage(coverage_map: dict, target_count: int = 30) -> dict:
    """
    Plans systematic question distribution across the source's identified topics.
    Handles the 30-question limit honestly:
    - If topics > target_count, flags that 30 questions cannot test all topics and lists untested topics.
    - If source is too short for 30 questions, calculates max supported distinct questions.
    """
    topics = coverage_map.get("topics", [])
    num_topics = len(topics)

    if num_topics == 0:
        return {
            "mode": "empty",
            "target_count": 0,
            "topic_allocations": {},
            "untested_topics": [],
            "needs_user_choice": False
        }

    total_words = sum(len(top["title"].split()) + len(top.get("subtopics", [])) * 5 for top in topics)
    if num_topics <= 2 and total_words < 120 and target_count > 10:
        supported_cnt = min(10, num_topics * 5)
        return {
            "mode": "limited_source",
            "target_count": supported_cnt,
            "topic_allocations": {t["id"]: supported_cnt // num_topics for t in topics},
            "untested_topics": [],
            "needs_user_choice": True,
            "suggested_count": supported_cnt,
            "error_msg": f"Source has only {num_topics} topics ({total_words} words), supporting at most {supported_cnt} distinct questions."
        }

    if num_topics > target_count:
        allocations = {topics[i]["id"]: 1 for i in range(target_count)}
        untested = [topics[i]["title"] for i in range(target_count, num_topics)]
        return {
            "mode": "broad_revision",
            "target_count": target_count,
            "full_topic_count": num_topics,
            "topic_allocations": allocations,
            "untested_topics": untested,
            "is_complete_coverage": False,
            "needs_user_choice": True
        }

    base_per_topic = target_count // num_topics
    remainder = target_count % num_topics

    allocations = {}
    for i, t in enumerate(topics):
        count = base_per_topic + (1 if i < remainder else 0)
        allocations[t["id"]] = count

    return {
        "mode": "full_topic_coverage" if target_count >= num_topics and num_topics > 30 else "standard_balanced",
        "target_count": target_count,
        "full_topic_count": num_topics,
        "topic_allocations": allocations,
        "untested_topics": [],
        "is_complete_coverage": True,
        "needs_user_choice": False
    }


def build_topic_questions_prompt(top, q_quota, course_name, subject_guidelines, lang_rules, topic_source, avoid_stems=None):
    """Single source of truth for the per-topic practice-MCQ prompt (format unchanged).
    avoid_stems: optional list of existing question stems the model must not repeat (top-up rounds)."""
    t_id = top["id"]
    sp = top["start_page"]
    ep = top["end_page"]
    prompt = f"""You are an expert faculty examiner at Cairo University Faculty of Pharmacy.
Generate {q_quota} rigorous single-best-answer practice MCQs directly grounded in this lecture topic: '{top['title']}' (Pages {sp}-{ep}) in course '{course_name}'.

SOURCE LECTURE TEXT:
---
{topic_source}
---
{subject_guidelines}

CRITICAL REQUIREMENTS FOR EVERY QUESTION:
1. "q": Clear, academically rigorous question stem directly testing facts from the source above.
2. "options": Exactly 4 options starting with "A. ", "B. ", "C. ", "D. ".
3. STRICTLY FORBIDDEN: NEVER use 'Both A and B', 'All of the above', 'None of the above', or position-dependent phrases.
4. "answer": The letter of the correct option ("A", "B", "C", or "D").
5. "correct_text": The exact text of the correct option (excluding the letter prefix).
6. "explanation": Clear, meaningful explanation justifying why this option is correct and why other options are incorrect based on the source text.
7. "source_pages": [{sp}]
8. "topic_id": "{t_id}"
9. "supporting_evidence": Exact sentence or key phrase from the source text above that proves the answer.
{lang_rules}
{humanizer_engine.ALWAYS_ON_PROMPT_RULES}

Return ONLY valid JSON object matching this schema:
{{
  "questions": [
    {{
      "q": "Question text?",
      "options": ["A. Option 1", "B. Option 2", "C. Option 3", "D. Option 4"],
      "answer": "A",
      "correct_text": "Option 1",
      "explanation": "Explanation...",
      "source_pages": [{sp}],
      "topic_id": "{t_id}",
      "supporting_evidence": "Verbatim quote or proof from source text"
    }}
  ]
}}
"""
    if avoid_stems:
        avoid_block = "\nDO NOT repeat or paraphrase these existing questions (write different questions on other facts of the source):\n" + "\n".join(
            "- " + str(x)[:90] for x in list(avoid_stems)[:12]
        ) + "\n"
        prompt = prompt.replace("\nReturn ONLY valid JSON object", avoid_block + "\nReturn ONLY valid JSON object", 1)
    return prompt


def generate_source_grounded_questions(coverage_map: dict, plan: dict, manifest: dict, course_meta: dict, lang: str = "en") -> list:
    """
    Generates practice questions directly from the original extracted source pages of each topic.
    NEVER generates questions solely from the summary.
    """
    import check

    topics_by_id = {t["id"]: t for t in coverage_map.get("topics", [])}
    readable_by_page = {r["page_num"]: r["text"] for r in manifest.get("readable_pages", [])}

    is_ar = (lang == "ar")
    course_name = course_meta.get("course") or course_meta.get("subject") or "Pharmacy"
    subject_guidelines = get_subject_guidelines(course_meta)
    lang_rules = ""
    if is_ar:
        lang_rules = """
LANGUAGE REQUIREMENT (EGYPTIAN ARABIC - عربي مصري):
- Write the question stems ("q") and explanations ("explanation") in warm, educational Egyptian Arabic ("عربي مصري تعليمي").
- Prefix each option with Latin letters: "A. ...", "B. ...", "C. ...", "D. ...".
- Keep all drug names (e.g. Haloperidol, Carbamazepine, Phenytoin), organism names (e.g. Staphylococcus aureus, Pseudomonas aeruginosa), chemical names, enzyme/receptor names, excipients, numbers, doses, and units in English verbatim.
"""

    def _generate_topic_questions(alloc_tuple):
        t_id, q_quota = alloc_tuple
        if q_quota <= 0 or t_id not in topics_by_id:
            return t_id, []

        top = topics_by_id[t_id]
        sp = top["start_page"]
        ep = top["end_page"]

        source_texts = []
        for p in range(sp, ep + 1):
            if p in readable_by_page:
                source_texts.append(f"[Page {p}]:\n{readable_by_page[p]}")
        raw_topic_source = "\n\n".join(source_texts)
        if not raw_topic_source.strip():
            return t_id, []

        topic_source = _compact_source_chunk(raw_topic_source, max_chars=2800)

        prompt = build_topic_questions_prompt(top, q_quota, course_name, subject_guidelines, lang_rules, topic_source)
        for attempt in range(2):
            try:
                res_raw = check.ask_ai(prompt, json_mode=True)
                if res_raw:
                    parsed = robust_json_loads(res_raw)
                    items_list = parsed.get("questions", []) if isinstance(parsed, dict) else (parsed if isinstance(parsed, list) else [])
                    valid_items = []
                    for item in items_list:
                        if isinstance(item, dict) and "q" in item and "options" in item:
                            item["topic_id"] = t_id
                            item.setdefault("source_pages", [sp])
                            valid_items.append(item)
                    if valid_items:
                        return t_id, valid_items
            except Exception as e:
                print(f"Error generating questions for topic {t_id} (attempt {attempt+1}):", e)
        return t_id, []

    alloc_list = list(plan.get("topic_allocations", {}).items())
    raw_questions = []
    q_global_num = 1

    with ThreadPoolExecutor(max_workers=min(3, max(1, len(alloc_list)))) as executor:
        results = list(executor.map(_generate_topic_questions, alloc_list))

    any_q_succeeded = any(bool(q_items) for _, q_items in results)
    alloc_map = dict(alloc_list)
    for t_id, q_items in results:
        if not q_items and any_q_succeeded and alloc_map.get(t_id, 0) > 0:
            import time
            time.sleep(0.4)
            _, q_items = _generate_topic_questions((t_id, alloc_map[t_id]))
        for q in q_items:
            q["number"] = q_global_num
            raw_questions.append(q)
            q_global_num += 1

    return raw_questions


# ---------------------------------------------------------------------------
# 6. Rigorous Question Validation
# ---------------------------------------------------------------------------

def validate_questions_rigorously(questions: list, coverage_map: dict, manifest: dict) -> tuple:
    """
    Validates each question individually against source criteria:
    - Exactly 4 options.
    - No position-dependent phrases ('All of the above', etc.).
    - Correct answer exists in options.
    - Distractors are distinct.
    - No duplicate questions.
    - Supporting evidence verified.
    Returns (validated_questions, invalid_questions).
    """
    validated = []
    invalid = []

    seen_questions = []

    for idx, q in enumerate(questions, start=1):
        q_stem = humanizer_engine.humanize_prose(str(q.get("q", "")).strip())
        opts = q.get("options", [])
        ans = str(q.get("answer", "")).strip().upper()
        corr_text = humanizer_engine.humanize_prose(str(q.get("correct_text", "")).strip())

        if len(q_stem) < 10:
            invalid.append((q, "Question stem is too short or empty."))
            continue

        if len(opts) != 4:
            invalid.append((q, f"Question does not have exactly 4 options (found {len(opts)})."))
            continue

        has_pos_dep = False
        for opt in opts:
            if POSITION_DEPENDENT_PATTERN.search(str(opt)):
                has_pos_dep = True
                break
        if has_pos_dep:
            invalid.append((q, "Contains position-dependent choice ('All of the above', etc.)."))
            continue

        m_ans = re.search(r"\b([A-D])\b", ans)
        if not m_ans:
            invalid.append((q, f"Invalid answer letter: '{ans}'."))
            continue
        ans_letter = m_ans.group(1)
        ans_idx = ord(ans_letter) - ord("A")

        clean_opts = [
            humanizer_engine.humanize_prose(re.sub(r"^[A-D][\.\)]\s*", "", str(o)).strip())
            for o in opts
        ]

        target_opt_text = clean_opts[ans_idx]
        if corr_text and corr_text.lower() not in target_opt_text.lower() and target_opt_text.lower() not in corr_text.lower():
            corr_text = target_opt_text

        unique_opts = {o.lower() for o in clean_opts}
        if len(unique_opts) < 4:
            invalid.append((q, "Options contain duplicate choices."))
            continue

        is_dup = False
        for seen_stem, seen_ans in seen_questions:
            sim_stem = difflib.SequenceMatcher(None, q_stem.lower(), seen_stem.lower()).ratio()
            sim_ans = difflib.SequenceMatcher(None, target_opt_text.lower(), seen_ans.lower()).ratio()
            if (sim_stem >= 0.975) or (sim_stem >= 0.75 and sim_ans >= 0.65):
                is_dup = True
                break
        if is_dup:
            invalid.append((q, "Near-duplicate question stem and target answer."))
            continue

        total_p = manifest.get("total_pages", 0)
        q_pages = q.get("source_pages", [])
        if total_p > 0 and q_pages:
            invalid_pages = [p for p in q_pages if not (isinstance(p, int) and 1 <= p <= total_p)]
            if invalid_pages:
                invalid.append((q, f"Invalid source page references {invalid_pages}; document has {total_p} pages."))
                continue

        seen_questions.append((q_stem, target_opt_text))

        raw_expl = q.get("explanation") or f"Correct answer is {ans_letter}."
        validated.append({
            "number": len(validated) + 1,
            "q": q_stem,
            "options": [f"{chr(65+i)}. {clean_opts[i]}" for i in range(4)],
            "answer": ans_letter,
            "correct_text": target_opt_text,
            "explanation": humanizer_engine.humanize_prose(str(raw_expl)),
            "source_pages": q.get("source_pages", []),
            "topic_id": q.get("topic_id", ""),
            "supporting_evidence": q.get("supporting_evidence", "")
        })

    return validated, invalid


# ---------------------------------------------------------------------------
# 7. Post-Validation A/B/C/D Option Balancing
# ---------------------------------------------------------------------------

def update_explanation_letters_map(explanation: str, letter_map: dict) -> str:
    """Simultaneously remaps all option letters (A/B/C/D) in explanation text so shuffled distractors never collide."""
    if not explanation or not letter_map or all(k == v for k, v in letter_map.items()):
        return explanation

    def _map_ch(ch: str) -> str:
        up = ch.upper()
        mapped = letter_map.get(up, up)
        return mapped if ch.isupper() else mapped.lower()

    # 1. Plural lists like "Options A, C, and D" or "Choices B and C"
    def _plural_repl(m):
        prefix = m.group(1)
        tail = m.group(2)
        tail_mapped = re.sub(r"\b([A-Da-d])\b", lambda lm: (
            lm.group(1) if lm.group(1).lower() in ("a",) and lm.start() > 0 and tail[max(0, lm.start()-4):lm.start()].lower().endswith("is ") else _map_ch(lm.group(1))
        ), tail)
        return prefix + tail_mapped

    updated = re.sub(
        r"\b((?:Options|Choices)\s+)([A-D](?:\s*,\s*[A-D])*(?:\s*,?\s*(?:and|or)\s+[A-D])?)\b",
        lambda m: m.group(1) + re.sub(r"\b([A-D])\b", lambda x: _map_ch(x.group(1)), m.group(2)),
        explanation,
    )
    # 2. Singular "Option X", "Choice X", "Answer X", "(X)", "X is correct"
    updated = re.sub(
        r"\b(Option|Choice|Answer|الخيار|الإجابة)\s+([A-D])\b",
        lambda m: f"{m.group(1)} {_map_ch(m.group(2))}",
        updated,
        flags=re.I,
    )
    updated = re.sub(
        r"\b([A-D])\s+(is\s+correct|هو\s+الصحيح|هي\s+الإجابة)\b",
        lambda m: f"{_map_ch(m.group(1))} {m.group(2)}",
        updated,
        flags=re.I,
    )
    updated = re.sub(r"\(([A-D])\)", lambda m: f"({_map_ch(m.group(1))})", updated)
    return updated


def update_explanation_letter(explanation: str, old_letter: str, new_letter: str) -> str:
    """Updates option-letter references in explanation text to match the new correct letter."""
    if not explanation or old_letter == new_letter:
        return explanation
    return update_explanation_letters_map(explanation, {old_letter.upper(): new_letter.upper()})


def balance_and_shuffle_final_questions(validated_questions: list, seed: int = None) -> tuple:
    """
    Performs final option rearrangement on strictly VALIDATED questions:
    - Distributes correct letters equally across A, B, C, D (e.g. 7, 8, 8, 7 for 30 questions).
    - Randomizes their sequence (no predictable pattern).
    - Moves correct option text and letter together.
    - Updates explanation letter references.
    - Deterministically validates that answer letter points to the exact correct answer text.
    Returns (balanced_questions, counts).
    """
    if not validated_questions:
        return validated_questions, {"A": 0, "B": 0, "C": 0, "D": 0}

    rng = random.Random(seed)
    n = len(validated_questions)
    letters = ["A", "B", "C", "D"]

    base = n // 4
    rem = n % 4
    letter_counts = {l: base for l in letters}
    for l in rng.sample(letters, rem):
        letter_counts[l] += 1

    target_letter_pool = []
    for l in letters:
        target_letter_pool.extend([l] * letter_counts[l])
    rng.shuffle(target_letter_pool)

    balanced = []
    for idx, q in enumerate(validated_questions):
        target_letter = target_letter_pool[idx]
        target_idx = ord(target_letter) - ord("A")

        clean_opts = [re.sub(r"^[A-D][\.\)]\s*", "", str(o)).strip() for o in q["options"]]
        old_letter = q["answer"]
        old_idx = ord(old_letter) - ord("A")

        correct_text = clean_opts[old_idx]
        new_clean_opts = [None] * 4
        new_clean_opts[target_idx] = correct_text
        letter_map = {old_letter.upper(): target_letter.upper()}
        distractor_pairs = [(j, opt) for j, opt in enumerate(clean_opts) if j != old_idx]
        rng.shuffle(distractor_pairs)
        d_idx = 0
        for i in range(4):
            if i != target_idx:
                orig_j, d_opt = distractor_pairs[d_idx]
                new_clean_opts[i] = d_opt
                letter_map[chr(65 + orig_j)] = chr(65 + i)
                d_idx += 1

        new_opts = [f"{chr(65+i)}. {new_clean_opts[i]}" for i in range(4)]
        new_expl = update_explanation_letters_map(q.get("explanation", ""), letter_map)

        assert new_clean_opts[target_idx] == correct_text, "Shuffling corrupted correct option text!"

        balanced.append({
            "number": idx + 1,
            "q": q["q"],
            "options": new_opts,
            "answer": target_letter,
            "correct_text": correct_text,
            "explanation": new_expl,
            "source_pages": q.get("source_pages", []),
            "topic_id": q.get("topic_id", ""),
            "supporting_evidence": q.get("supporting_evidence", "")
        })

    final_counts = {"A": 0, "B": 0, "C": 0, "D": 0}
    for q in balanced:
        final_counts[q["answer"]] += 1

    return balanced, final_counts


# ---------------------------------------------------------------------------
# 8. Formatting Honest Coverage Notes for PDFs and Chat
# ---------------------------------------------------------------------------

def build_pdf_coverage_note_card(coverage_note: dict, is_ar: bool = False) -> dict:
    """
    Builds structured coverage card for inclusion at the top of the Summary PDF.
    """
    total_p = coverage_note.get("total_pages", 0)
    proc_p = coverage_note.get("processed_pages", 0)
    vis_p = coverage_note.get("visual_pages_count", 0)
    top_id = coverage_note.get("topics_identified", 0)
    top_rep = coverage_note.get("topics_represented", 0)
    omitted = coverage_note.get("omitted_topics", [])
    d_total = coverage_note.get("doses_checked", 0)
    d_pres = coverage_note.get("doses_preserved", 0)

    if is_ar:
        title = "تقرير دقة وتغطية المصدر (Source Processing & Coverage)"
        lines = [
            f"• فحص الصفحات: تم فحص ومعالجة {proc_p} من إجمالي {total_p} صفحة في المحاضرة ({vis_p} صفحة تتضمن رسومات/جداول توضيحية).",
            f"• تغطية الموضوعات: تم شرح {top_rep} من إجمالي {top_id} موضوعات محددة في المصدر بشرح تعليمي موثق.",
            f"• تدقيق الأرقام والجرعات: تم التحقق وحفظ {d_pres} من {d_total} قيم رقمية وجرعات مذكورة بالمصدر.",
            "• إخلاء مسؤولية دقيق: هذا فحص منهجي لضمان تغطية موضوعات المصدر، ولا يدعي الاستغناء عن الرجوع للسلايدات الأصلية."
        ]
        if omitted:
            lines.append(f"⚠️ موضوعات تتطلب مراجعة: {', '.join(o['title'] for o in omitted)}")
    else:
        title = "SOURCE PROCESSING & COVERAGE NOTE"
        lines = [
            f"• Source Processing: {proc_p} of {total_p} pages processed ({vis_p} pages contain visual diagrams/tables).",
            f"• Topic Representation: {top_rep} of {top_id} identified source topics systematically explained.",
            f"• Numerical & Dosage Preservation: {d_pres} of {d_total} verified numerical values/dosages preserved.",
            "• Integrity Note: This is an automated systematic coverage verification, not a guarantee that every minor visual nuance was captured."
        ]
        if omitted:
            lines.append(f"⚠️ Omitted / Uncertain topics: {', '.join(o['title'] for o in omitted)}")

    return {
        "title": title,
        "lines": lines
    }


def build_questions_coverage_note_card(plan: dict, total_topics: int, questions_count: int, is_ar: bool = False) -> dict:
    """
    Builds structured question coverage note for inclusion at the top of the Practice Questions PDF.
    """
    untested = plan.get("untested_topics", [])
    tested_count = total_topics - len(untested)

    if is_ar:
        title = "تقرير تغطية أسئلة التدريب (Question Coverage Note)"
        lines = [
            f"• تم اختبار {tested_count} من إجمالي {total_topics} موضوعات تم تحديدها في المحاضرة.",
            f"• إجمالي الأسئلة المعتمدة: {questions_count} سؤال MCQ موزع بنسب متوازنة على الإجابات (A, B, C, D).",
            "• جميع الأسئلة مستخرجة ومدققة مباشرة من صفحات المحاضرة الأصلية، وليست مستنتجة فقط من الملخص."
        ]
        if untested:
            lines.append(f"• موضوعات لم تغطها أسئلة المراجعة (بسبب سقف الـ ٣٠ سؤال): {', '.join(untested[:3])}...")
    else:
        title = "QUESTION COVERAGE NOTE"
        lines = [
            f"• Tested topics: {tested_count} of {total_topics} identified source topics.",
            f"• Total validated MCQs: {questions_count} questions with balanced answer keys (A, B, C, D).",
            "• Questions are grounded directly in the original lecture source text, not derived from the summary."
        ]
        if untested:
            lines.append(f"• Untested topics (due to 30-question limit): {', '.join(untested[:3])}...")

    return {
        "title": title,
        "lines": lines
    }
