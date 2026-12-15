"""
ai_resilience.py
================
Structured AI error handling, Groq provider abstraction, rate limiting,
exponential backoff with jitter, circuit breaker, and owner status reporting
for the Cairo University Pharmacy Telegram Bot.
"""

import os
import re
import json
import time
import threading
import random
import urllib.request
import urllib.error
from enum import Enum
from abc import ABC, abstractmethod
from typing import Optional, Dict, Any, Tuple, List

try:
    from dotenv import load_dotenv
except ImportError:
    load_dotenv = None

try:
    import requests as _requests
    from requests.adapters import HTTPAdapter as _HTTPAdapter
except Exception:
    _requests = None
    _HTTPAdapter = None

_ORIG_URLOPEN = urllib.request.urlopen
_HTTP_SESSION_LOCK = threading.Lock()
_HTTP_SESSION = None


def _get_http_session():
    """Return a thread-safe keep-alive requests Session for pooled Groq HTTPS calls."""
    global _HTTP_SESSION
    if _requests is None:
        return None
    sess = _HTTP_SESSION
    if sess is not None:
        return sess
    with _HTTP_SESSION_LOCK:
        if _HTTP_SESSION is None:
            s = _requests.Session()
            if _HTTPAdapter is not None:
                adapter = _HTTPAdapter(pool_connections=16, pool_maxsize=32)
                s.mount("https://", adapter)
                s.mount("http://", adapter)
            _HTTP_SESSION = s
        return _HTTP_SESSION

# Auto-load local .env if present
_env_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
if load_dotenv is not None:
    load_dotenv(_env_path, override=False)

# Sensitive token redaction regexes
_RE_KEY = re.compile(r"key=([A-Za-z0-9_\-]+)", re.I)
_RE_AIZA = re.compile(r"AIza[0-9A-Za-z-_]{35}")
_RE_AUTH_HDR = re.compile(r"Bearer\s+([A-Za-z0-9_\-\.]+)", re.I)
_RE_GSK = re.compile(r"gsk_[A-Za-z0-9_\-]{30,}")


def sanitize_sensitive_details(text: str) -> str:
    """Strip API keys, authorization tokens, and credentials from log strings."""
    if not text:
        return ""
    text = _RE_KEY.sub("key=[REDACTED]", text)
    text = _RE_AIZA.sub("[REDACTED_API_KEY]", text)
    text = _RE_AUTH_HDR.sub("Bearer [REDACTED_AUTH]", text)
    text = _RE_GSK.sub("gsk_[REDACTED_KEY]", text)
    return text


class AIErrorKind(Enum):
    RATE_LIMIT_TEMP = "rate_limit_temp"             # 429 burst / TPM limit, retry in seconds
    DAILY_QUOTA_EXHAUSTED = "daily_quota_exhausted" # 429 RPD / free tier daily quota exhausted
    BILLING_RESTRICTION = "billing_restriction"     # 403 project access denied / billing required
    INVALID_CREDENTIALS = "invalid_credentials"     # 400/401/403 invalid API key
    MODEL_UNAVAILABLE = "model_unavailable"         # 404 model deprecated or unavailable
    PROVIDER_OUTAGE = "provider_outage"             # 500/502/503/504 or network timeout
    REQUEST_MALFORMED = "request_malformed"         # 400 bad payload
    UNKNOWN = "unknown"


def classify_groq_error(
    http_code: int,
    response_body: str,
    headers: Optional[Dict[str, str]] = None
) -> Tuple[AIErrorKind, Optional[float], str]:
    """
    Parses structured error details from Groq API response.
    Returns: (error_kind, retry_delay_seconds, clean_sanitized_message)
    """
    clean_body = sanitize_sensitive_details(response_body or "")
    parsed_json: Dict[str, Any] = {}
    try:
        parsed_json = json.loads(response_body)
    except Exception:
        pass

    err_data = parsed_json.get("error", {}) if isinstance(parsed_json, dict) else {}
    err_msg = err_data.get("message") or clean_body or f"HTTP {http_code}"
    err_code = str(err_data.get("code", "")).lower()
    status_str = str(err_data.get("status", "")).upper()
    details = err_data.get("details", []) if isinstance(err_data.get("details"), list) else []

    retry_delay: Optional[float] = None
    for d in details:
        if isinstance(d, dict) and "RetryInfo" in d.get("@type", ""):
            delay_str = str(d.get("retryDelay", ""))
            m = re.match(r"^([\d\.]+)\s*s?", delay_str)
            if m:
                try:
                    retry_delay = float(m.group(1))
                except ValueError:
                    pass

    if headers and "Retry-After" in headers:
        hdr_val = headers["Retry-After"]
        try:
            retry_delay = float(hdr_val)
        except ValueError:
            pass

    if retry_delay is None:
        m_time = re.search(r"(?:try again in|retry after)\s+([\d\.]+)\s*s?", err_msg, re.I)
        if m_time:
            try:
                retry_delay = float(m_time.group(1))
            except ValueError:
                pass

    if retry_delay is None:
        m_hms = re.search(r"retry\s+in\s+(?:(\d+)h)?(?:(\d+)m)?(?:([\d\.]+)s)?", err_msg, re.I)
        if m_hms:
            hours = float(m_hms.group(1) or 0)
            minutes = float(m_hms.group(2) or 0)
            seconds = float(m_hms.group(3) or 0)
            total_sec = hours * 3600 + minutes * 60 + seconds
            if total_sec > 0:
                retry_delay = total_sec

    msg_l = err_msg.lower()

    # 1. Rate limit (HTTP 429)
    if http_code == 429 or "rate_limit" in err_code or "rate limit" in msg_l or status_str == "RESOURCE_EXHAUSTED":
        daily_indicators = [
            "per day",
            "daily",
            "free_tier_requests",
            "free_tier_input_token_count",
            "quota exceeded for metric",
            "limit: 10",
            "limit: 0"
        ]
        is_daily = any(ind in msg_l for ind in daily_indicators) or (retry_delay is not None and retry_delay > 120)
        if is_daily:
            return (
                AIErrorKind.DAILY_QUOTA_EXHAUSTED,
                retry_delay or 3600.0,
                f"Groq daily free-tier quota exhausted: {sanitize_sensitive_details(err_msg)[:120]}"
            )
        return (
            AIErrorKind.RATE_LIMIT_TEMP,
            retry_delay or 4.0,
            f"Groq temporary rate limit: {sanitize_sensitive_details(err_msg)[:120]}"
        )

    # 2. Auth / Billing / Invalid credentials (HTTP 401 or 403)
    if http_code in (401, 403) or "invalid_api_key" in err_code or "authentication" in msg_l or "unauthorized" in msg_l or status_str == "PERMISSION_DENIED":
        if http_code == 403 and "api_key_invalid" not in msg_l and "key not valid" not in msg_l and "invalid_api_key" not in err_code:
            return (
                AIErrorKind.BILLING_RESTRICTION,
                None,
                "AI project access restricted or billing required (403 PERMISSION_DENIED)."
            )
        return (
            AIErrorKind.INVALID_CREDENTIALS,
            None,
            "Groq API key is invalid or unauthorized."
        )

    # 3. Model not found (HTTP 404)
    if http_code == 404 or "model_not_found" in err_code or "does not exist" in msg_l or status_str == "NOT_FOUND":
        return (
            AIErrorKind.MODEL_UNAVAILABLE,
            None,
            f"Groq model unavailable (HTTP 404): {sanitize_sensitive_details(err_msg)[:100]}"
        )

    # 4. Bad request (HTTP 400)
    if http_code == 400:
        if "api_key_invalid" in msg_l or "key not valid" in msg_l or "invalid api key" in msg_l:
            return (
                AIErrorKind.INVALID_CREDENTIALS,
                None,
                "Groq API key is invalid."
            )
        return (
            AIErrorKind.REQUEST_MALFORMED,
            None,
            f"Malformed Groq request (HTTP 400): {sanitize_sensitive_details(err_msg)[:100]}"
        )

    # 5. Outage / Server error (HTTP 500, 502, 503, 504)
    if http_code in (500, 502, 503, 504) or status_str == "UNAVAILABLE":
        return (
            AIErrorKind.PROVIDER_OUTAGE,
            retry_delay or 5.0,
            f"Groq service temporarily unavailable (HTTP {http_code})."
        )

    return (
        AIErrorKind.UNKNOWN,
        retry_delay,
        f"Groq API HTTP {http_code}: {sanitize_sensitive_details(err_msg)[:100]}"
    )


class StructuredAIError(Exception):
    """Exception with classified error kind and safe sanitized message."""
    def __init__(self, kind: AIErrorKind, message: str, retry_delay: Optional[float] = None):
        super().__init__(message)
        self.kind = kind
        self.message = message
        self.retry_delay = retry_delay


# ============================================================================
# PROVIDER INTERFACE
# ============================================================================

class BaseAIProvider(ABC):
    """Abstract interface for AI generation providers."""

    @property
    @abstractmethod
    def name(self) -> str:
        pass

    @abstractmethod
    def is_available(self) -> bool:
        pass

    @abstractmethod
    def supports_multimodal(self) -> bool:
        pass

    @abstractmethod
    def ask_ai(self, prompt: str, json_mode: bool = False, model: Optional[str] = None) -> str:
        """Generates text from prompt. Raises StructuredAIError on failure."""
        pass

    @abstractmethod
    def ask_ai_multimodal(self, parts: list, json_mode: bool = False, model: Optional[str] = None) -> str:
        """Generates text from multimodal parts. Raises StructuredAIError on failure."""
        pass


class GroqProvider(BaseAIProvider):
    """Primary Groq Cloud AI Provider using ultra-fast cloud LPU inference."""

    _VALID_MODELS = {"qwen/qwen3.8-27b", "openai/gpt-oss-120b", "openai/gpt-oss-20b"}

    def __init__(self, api_key: Optional[str] = None, configured_model: Optional[str] = None):
        if api_key is not None:
            key = str(api_key).strip()
        else:
            key = (os.getenv("GROQ_API_KEY") or "").strip()
        self._api_key = key

        raw_model = (configured_model or os.environ.get("GROQ_MODEL") or "").strip()
        if raw_model and (raw_model in self._VALID_MODELS or raw_model.startswith(("qwen/", "openai/", "llama"))):
            self._configured_model = raw_model
        else:
            self._configured_model = "openai/gpt-oss-120b"

        self._preferred_defaults = ["openai/gpt-oss-120b", "qwen/qwen3.8-27b", "openai/gpt-oss-20b"]
        self._call_counter = 0
        self._tls = threading.local()

    def get_last_call_info(self) -> dict:
        """Thread-local metadata of the most recent successful call on this thread."""
        return {
            "finish_reason": getattr(self._tls, "finish_reason", None),
            "model": getattr(self._tls, "model", "") or "",
        }

    @property
    def name(self) -> str:
        return "Groq Cloud"

    def is_available(self) -> bool:
        return bool(self._api_key)

    def supports_multimodal(self) -> bool:
        return False

    def get_candidate_models(self) -> List[str]:
        models = []
        if self._configured_model:
            models.append(self._configured_model)
        for m in self._preferred_defaults:
            if m not in models:
                models.append(m)
        return models[:3]

    def ocr_slide_images(self, slide_images: List[Tuple[int, bytes]], timeout: int = 25) -> Dict[int, str]:
        """
        Extracts visible slide text from up to 3 slide image thumbnails in a single
        Groq qwen/qwen3.8-27b multimodal call (respecting Groq's 3-image & 1000-OTPM caps).
        """
        if not self._api_key or not slide_images:
            return {}
        import io as _io
        import base64 as _b64
        from PIL import Image as _PILImage

        batch = list(slide_images)[:3]
        content: List[Dict[str, Any]] = [{
            "type": "text",
            "text": (
                "Transcribe all visible text, headings, table rows, and labels from each slide image accurately. "
                'Return ONLY valid JSON: {"slides": [{"slide": 1, "text": "..."}]}'
            )
        }]
        for slide_num, img_bytes in batch:
            im = _PILImage.open(_io.BytesIO(img_bytes)).convert("RGB")
            im.thumbnail((1080, 1080))
            buf = _io.BytesIO()
            im.save(buf, format="JPEG", quality=72)
            b64_str = _b64.b64encode(buf.getvalue()).decode("ascii")
            content.append({"type": "text", "text": f"Slide {slide_num}:"})
            content.append({"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64_str}"}})

        payload = {
            "model": "qwen/qwen3.8-27b",
            "messages": [{"role": "user", "content": content}],
            "response_format": {"type": "json_object"},
            "temperature": 0.0,
            "max_tokens": 850,
        }
        body = json.dumps(payload).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self._api_key}",
            "User-Agent": "ClassroomBot/1.0",
        }
        url = "https://api.groq.com/openai/v1/chat/completions"
        sess = _get_http_session() if urllib.request.urlopen is _ORIG_URLOPEN else None
        if sess is not None:
            resp = sess.post(url, data=body, headers=headers, timeout=timeout)
            if resp.status_code >= 400:
                headers_dict = dict(resp.headers.items()) if resp.headers else {}
                kind, delay, clean_msg = classify_groq_error(resp.status_code, resp.text or "", headers_dict)
                raise StructuredAIError(kind, clean_msg, retry_delay=delay)
            data = resp.json()
        else:
            req = urllib.request.Request(url, data=body, headers=headers, method="POST")
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))

        raw_txt = (data.get("choices") or [{}])[0].get("message", {}).get("content", "")
        parsed = json.loads(raw_txt) if raw_txt else {}
        out: Dict[int, str] = {}
        for item in (parsed.get("slides") or []):
            if isinstance(item, dict) and item.get("slide") is not None:
                try:
                    s_no = int(item["slide"])
                except (ValueError, TypeError):
                    continue
                txt = str(item.get("text") or "").strip()
                if txt:
                    out[s_no] = txt
        return out

    def _execute_http(self, model: str, prompt: str, json_mode: bool = False, timeout: int = 20, max_tokens: Optional[int] = None) -> str:
        if not self._api_key:
            raise StructuredAIError(
                AIErrorKind.INVALID_CREDENTIALS,
                "GROQ_API_KEY is not configured in environment variables."
            )

        url = "https://api.groq.com/openai/v1/chat/completions"
        effective_prompt = prompt
        if json_mode and "valid json" not in effective_prompt.lower():
            effective_prompt = effective_prompt + "\n\nRespond in valid JSON format."

        eff_max_tokens = int(max_tokens) if max_tokens else (2200 if ("gpt-oss" in model or json_mode) else 1500)
        if "qwen/" in model:
            eff_max_tokens = min(eff_max_tokens, 920)

        payload = {
            "model": model,
            "messages": [
                {"role": "user", "content": effective_prompt}
            ],
            "temperature": 0.1,
            "max_tokens": eff_max_tokens
        }
        if "gpt-oss" in model:
            payload["reasoning_effort"] = "low"
        if json_mode:
            payload["response_format"] = {"type": "json_object"}

        body = json.dumps(payload).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self._api_key}",
            "User-Agent": "ClassroomBot/1.0"
        }

        try:
            sess = _get_http_session() if urllib.request.urlopen is _ORIG_URLOPEN else None
            if sess is not None:
                resp = sess.post(url, data=body, headers=headers, timeout=timeout)
                if resp.status_code >= 400:
                    raw_err = resp.text or ""
                    if resp.status_code == 400 and "failed_generation" in raw_err:
                        try:
                            err_json = json.loads(raw_err)
                            fg = err_json.get("error", {}).get("failed_generation", "")
                            if fg and "{" in fg and "}" in fg:
                                return fg.strip()
                        except Exception:
                            pass
                    headers_dict = dict(resp.headers.items()) if resp.headers else {}
                    kind, delay, clean_msg = classify_groq_error(resp.status_code, raw_err, headers_dict)
                    raise StructuredAIError(kind, clean_msg, retry_delay=delay)
                data = resp.json()
            else:
                req = urllib.request.Request(url, data=body, headers=headers, method="POST")
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    data = json.loads(resp.read().decode("utf-8"))

            choices = data.get("choices", [])
            if not choices:
                raise StructuredAIError(AIErrorKind.REQUEST_MALFORMED, f"{model}: no choices returned by Groq")

            content = choices[0].get("message", {}).get("content", "")
            if not content:
                raise StructuredAIError(AIErrorKind.REQUEST_MALFORMED, f"{model}: empty text response from Groq")

            self.last_used_model = model
            # Per-thread finish reason ("stop" / "length") so callers can detect truncated output
            self._tls.finish_reason = choices[0].get("finish_reason")
            self._tls.model = model
            return content.strip()

        except urllib.error.HTTPError as e:
            raw_err = e.read().decode("utf-8", errors="ignore")
            if e.code == 400 and "failed_generation" in raw_err:
                try:
                    err_json = json.loads(raw_err)
                    fg = err_json.get("error", {}).get("failed_generation", "")
                    if fg and "{" in fg and "}" in fg:
                        return fg.strip()
                except Exception:
                    pass
            headers_dict = dict(e.headers.items()) if e.headers else {}
            kind, delay, clean_msg = classify_groq_error(e.code, raw_err, headers_dict)
            raise StructuredAIError(kind, clean_msg, retry_delay=delay)
        except urllib.error.URLError as e:
            raise StructuredAIError(AIErrorKind.PROVIDER_OUTAGE, f"Groq connection failed: {e.reason}", retry_delay=2.0)
        except TimeoutError:
            raise StructuredAIError(AIErrorKind.PROVIDER_OUTAGE, "Groq request timed out", retry_delay=2.0)
        except Exception as e:
            if _requests is not None and isinstance(e, _requests.Timeout):
                raise StructuredAIError(AIErrorKind.PROVIDER_OUTAGE, "Groq request timed out", retry_delay=2.0)
            if _requests is not None and isinstance(e, _requests.RequestException):
                raise StructuredAIError(AIErrorKind.PROVIDER_OUTAGE, f"Groq connection failed: {e}", retry_delay=2.0)
            raise

    def ask_ai(self, prompt: str, json_mode: bool = False, model: Optional[str] = None, timeout: Optional[float] = None, max_tokens: Optional[int] = None) -> str:
        self._tls.finish_reason = None
        if model:
            models = [model]
        else:
            base_models = self.get_candidate_models()
            idx = self._call_counter
            self._call_counter += 1
            # Alternate primary text calls across gpt-oss-120b and gpt-oss-20b first to preserve
            # qwen/qwen3.8-27b's strict 1000-OTPM budget as a final fallback.
            gpt_models = [m for m in base_models if "gpt-oss" in m]
            other_models = [m for m in base_models if "gpt-oss" not in m]
            if len(gpt_models) >= 2:
                if idx % 2 == 1:
                    models = [gpt_models[1], gpt_models[0]] + other_models
                else:
                    models = [gpt_models[0], gpt_models[1]] + other_models
            elif len(base_models) >= 2 and idx % 2 == 1:
                models = [base_models[1], base_models[0]] + base_models[2:]
            else:
                models = list(base_models)

        last_err = None
        # When the caller supplies a timeout it is a TOTAL wall-clock budget for this call across
        # all fallback models (not per model), so one call can never exceed it.
        budget_end = (time.monotonic() + float(timeout)) if timeout else None
        for m in models:
            if budget_end is not None:
                left = budget_end - time.monotonic()
                if left < 1.5:
                    if last_err:
                        raise last_err
                    raise StructuredAIError(AIErrorKind.PROVIDER_OUTAGE, "Groq call time budget exhausted", retry_delay=2.0)
                per_model_timeout = min(20.0, left)
            else:
                per_model_timeout = 20
            try:
                return self._execute_http(m, prompt, json_mode=json_mode, timeout=per_model_timeout, max_tokens=max_tokens)
            except StructuredAIError as se:
                last_err = se
                if se.kind in (
                    AIErrorKind.MODEL_UNAVAILABLE,
                    AIErrorKind.RATE_LIMIT_TEMP,
                    AIErrorKind.REQUEST_MALFORMED,
                    AIErrorKind.DAILY_QUOTA_EXHAUSTED,
                    AIErrorKind.PROVIDER_OUTAGE
                ):
                    continue
                raise se

        if last_err:
            if last_err.kind == AIErrorKind.DAILY_QUOTA_EXHAUSTED:
                raise StructuredAIError(AIErrorKind.RATE_LIMIT_TEMP, last_err.message, retry_delay=2.0)
            raise last_err
        raise StructuredAIError(AIErrorKind.UNKNOWN, "Failed to get response from Groq.")

    def ask_ai_multimodal(self, parts: list, json_mode: bool = False, model: Optional[str] = None) -> str:
        raise StructuredAIError(
            AIErrorKind.MODEL_UNAVAILABLE,
            "Groq models currently do not support binary PDF multimodal analysis."
        )


class FallbackProvider(BaseAIProvider):
    """
    Placeholder/Interface for an approved optional secondary provider.
    STRICTLY DISABLED by default until explicitly approved and configured privately.
    """

    def __init__(self, provider_name: str = "Unconfigured Fallback"):
        self._provider_name = provider_name
        self._is_enabled = False

    @property
    def name(self) -> str:
        return f"{self._provider_name} (Disabled)"

    def is_available(self) -> bool:
        return self._is_enabled and bool(os.environ.get("AI_FALLBACK_API_KEY"))

    def supports_multimodal(self) -> bool:
        return False

    def ask_ai(self, prompt: str, json_mode: bool = False, model: Optional[str] = None) -> str:
        if not self.is_available():
            raise StructuredAIError(
                AIErrorKind.BILLING_RESTRICTION,
                "Secondary AI fallback provider is not configured or awaiting owner approval."
            )
        raise NotImplementedError("Fallback provider awaiting explicit user approval.")

    def ask_ai_multimodal(self, parts: list, json_mode: bool = False, model: Optional[str] = None) -> str:
        raise NotImplementedError("Multimodal task not supported by current text-only fallback.")


# ============================================================================
# AI MANAGER & CIRCUIT BREAKER
# ============================================================================

class AIManager:
    """
    Central controller managing Groq Cloud primary provider,
    circuit breaker, exponential backoff with jitter, and owner status reporting.
    """

    def __init__(self, state_file: str = "state.json"):
        self.state_file = state_file
        self.groq_provider = GroqProvider()
        self.fallback_provider = FallbackProvider()
        self.primary_provider = self.groq_provider

        # Circuit breaker state
        self.circuit_open: bool = False
        self.pause_reason: Optional[str] = None
        self.paused_until: Optional[float] = None
        self.last_error_kind: Optional[AIErrorKind] = None
        self.last_error_msg: str = ""
        self.last_error_time: float = 0.0
        self.last_owner_alert_time: float = 0.0

        # Success & pipeline diagnostic telemetry (owner-only, sanitized)
        self.last_success_time: float = 0.0
        self.last_used_model: str = ""
        self.last_pipeline_error: str = ""
        self.last_pipeline_error_time: float = 0.0
        self.last_pipeline_stage: str = ""

        # Load persisted circuit state
        self._load_persisted_state()

    def _load_persisted_state(self):
        """Loads circuit breaker state from state.json if present."""
        if not os.path.exists(self.state_file):
            return
        try:
            with open(self.state_file, "r", encoding="utf-8") as f:
                data = json.load(f)
            ai_state = data.get("ai_state", {})
            if isinstance(ai_state, dict):
                self.circuit_open = bool(ai_state.get("circuit_open", False))
                self.pause_reason = ai_state.get("pause_reason")
                self.paused_until = ai_state.get("paused_until")
                self.last_owner_alert_time = float(ai_state.get("last_owner_alert_time") or 0.0)
                self.last_error_msg = sanitize_sensitive_details(str(ai_state.get("last_error_msg") or ""))
                self.last_error_time = float(ai_state.get("last_error_time") or 0.0)
                self.last_success_time = float(ai_state.get("last_success_time") or 0.0)
                self.last_used_model = str(ai_state.get("last_used_model") or "")
                self.last_pipeline_error = sanitize_sensitive_details(str(ai_state.get("last_pipeline_error") or ""))
                self.last_pipeline_error_time = float(ai_state.get("last_pipeline_error_time") or 0.0)
                self.last_pipeline_stage = str(ai_state.get("last_pipeline_stage") or "")
                raw_kind = ai_state.get("last_error_kind")
                if raw_kind:
                    for k_enum in AIErrorKind:
                        if k_enum.value == raw_kind:
                            self.last_error_kind = k_enum
                            break
                # Clear stale circuit blocks so Groq generation is never locked out by old state
                if self.circuit_open:
                    if not self.paused_until or time.time() > self.paused_until or "gpt-oss-120b" in str(self.pause_reason):
                        self.circuit_open = False
                        self.pause_reason = None
                        self.paused_until = None
        except Exception as e:
            print("Notice: Error loading persisted AI state:", e)

    def _save_persisted_state(self):
        """Saves circuit breaker state to state.json safely."""
        try:
            curr_data = {}
            if os.path.exists(self.state_file):
                try:
                    with open(self.state_file, "r", encoding="utf-8") as f:
                        curr_data = json.load(f)
                except Exception:
                    curr_data = {}
            if not isinstance(curr_data, dict):
                curr_data = {}

            curr_data["ai_state"] = {
                "provider": self.primary_provider.name,
                "circuit_open": self.circuit_open,
                "pause_reason": sanitize_sensitive_details(self.pause_reason or "") if self.pause_reason else None,
                "paused_until": self.paused_until,
                "last_owner_alert_time": self.last_owner_alert_time,
                "last_error_kind": self.last_error_kind.value if self.last_error_kind else None,
                "last_error_msg": sanitize_sensitive_details(self.last_error_msg or "")[:300],
                "last_error_time": self.last_error_time,
                "last_success_time": self.last_success_time,
                "last_used_model": self.last_used_model,
                "last_pipeline_error": sanitize_sensitive_details(self.last_pipeline_error or "")[:300],
                "last_pipeline_error_time": self.last_pipeline_error_time,
                "last_pipeline_stage": self.last_pipeline_stage
            }
            with open(self.state_file, "w", encoding="utf-8") as f:
                json.dump(curr_data, f, indent=2)
        except OSError:
            pass
        except Exception as e:
            print("Notice: Error saving persisted AI state:", e)

    def is_ai_available(self) -> Tuple[bool, Optional[str], Optional[float]]:
        """
        Checks if AI generation is currently available.
        Returns: (is_available, non_sensitive_reason, retry_after_seconds)
        """
        now = time.time()
        if self.circuit_open:
            if self.paused_until and now >= self.paused_until:
                self.circuit_open = False
                self.pause_reason = None
                self.paused_until = None
                self._save_persisted_state()
                return (True, None, None)
            rem_sec = (self.paused_until - now) if self.paused_until else None
            return (False, self.pause_reason or "AI generation is temporarily paused", rem_sec)

        return (True, None, None)

    def trip_circuit_breaker(self, kind: AIErrorKind, reason: str, duration_sec: Optional[float] = None):
        """Opens circuit breaker, halting further calls without wasting quota."""
        self.circuit_open = True
        self.last_error_kind = kind
        self.last_error_msg = reason
        self.last_error_time = time.time()
        self.pause_reason = reason

        if duration_sec and duration_sec > 0:
            self.paused_until = time.time() + duration_sec
        else:
            if kind == AIErrorKind.DAILY_QUOTA_EXHAUSTED:
                self.paused_until = time.time() + 60.0
            elif kind == AIErrorKind.BILLING_RESTRICTION:
                self.paused_until = None
            else:
                self.paused_until = time.time() + 60.0

        self._save_persisted_state()

    def reset_circuit_breaker(self):
        """Manually resets circuit breaker."""
        self.circuit_open = False
        self.pause_reason = None
        self.paused_until = None
        self._save_persisted_state()

    def record_pipeline_error(self, stage: str, exc: Exception):
        """Records a sanitized pipeline exception for owner-only diagnostics."""
        clean_err = sanitize_sensitive_details(f"{type(exc).__name__}: {exc}")[:300]
        self.last_pipeline_stage = str(stage)[:80]
        self.last_pipeline_error = clean_err
        self.last_pipeline_error_time = time.time()
        self._save_persisted_state()

    def execute_with_resilience(
        self,
        func,
        *args,
        max_retries: int = 2,
        base_backoff: float = 1.5,
        **kwargs
    ) -> str:
        """
        Executes an AI function with:
        - Circuit breaker check.
        - Bounded exponential backoff with jitter for transient errors.
        """
        avail, reason, wait_sec = self.is_ai_available()
        if not avail:
            raise StructuredAIError(
                self.last_error_kind or AIErrorKind.DAILY_QUOTA_EXHAUSTED,
                reason or "AI generation is temporarily unavailable.",
                retry_delay=wait_sec
            )

        attempt = 0
        while True:
            try:
                res = func(*args, **kwargs)
                self.last_success_time = time.time()
                used_m = getattr(self.primary_provider, "last_used_model", "")
                if used_m:
                    self.last_used_model = used_m
                return res
            except StructuredAIError as se:
                attempt += 1
                self.last_error_kind = se.kind
                self.last_error_msg = se.message
                self.last_error_time = time.time()

                if se.kind in (AIErrorKind.BILLING_RESTRICTION, AIErrorKind.INVALID_CREDENTIALS):
                    self.trip_circuit_breaker(se.kind, se.message, duration_sec=se.retry_delay)
                    raise se

                if se.kind == AIErrorKind.DAILY_QUOTA_EXHAUSTED:
                    self.trip_circuit_breaker(se.kind, se.message, duration_sec=min(se.retry_delay or 60.0, 60.0))
                    raise se

                if se.kind in (AIErrorKind.RATE_LIMIT_TEMP, AIErrorKind.PROVIDER_OUTAGE):
                    if attempt > max_retries:
                        raise se

                    if se.retry_delay and 0 < se.retry_delay <= 10:
                        sleep_time = min(se.retry_delay, 4.0) + random.uniform(0.2, 0.6)
                    else:
                        sleep_time = (base_backoff * (1.5 ** (attempt - 1))) + random.uniform(0.2, 0.6)

                    time.sleep(sleep_time)
                    continue

                raise se

    def ask_ai(self, prompt: str, json_mode: bool = False, model: Optional[str] = None,
               timeout: Optional[float] = None, max_tokens: Optional[int] = None,
               max_retries: Optional[int] = None) -> str:
        """Entry point for text generation with Groq resilience.

        timeout / max_tokens / max_retries are optional per-call bounds (used by the bounded
        30-questions job). When omitted, behavior is identical to before.
        """
        extra = {}
        if timeout is not None:
            extra["timeout"] = timeout
        if max_tokens is not None:
            extra["max_tokens"] = max_tokens
        return self.execute_with_resilience(
            self.primary_provider.ask_ai,
            prompt,
            json_mode=json_mode,
            model=model,
            max_retries=(2 if max_retries is None else max_retries),
            **extra
        )

    def get_last_call_info(self) -> dict:
        """Thread-local finish_reason/model of the last successful call on this thread."""
        fn = getattr(self.primary_provider, "get_last_call_info", None)
        try:
            return fn() if fn else {"finish_reason": None, "model": ""}
        except Exception:
            return {"finish_reason": None, "model": ""}

    def ask_ai_multimodal(self, parts: list, json_mode: bool = False, model: Optional[str] = None) -> str:
        """Entry point for multimodal generation."""
        raise StructuredAIError(
            AIErrorKind.MODEL_UNAVAILABLE,
            "Multimodal analysis is unavailable on the active Groq provider."
        )

    def notify_owner_if_needed(self, error_kind: AIErrorKind = None, clean_message: str = "", chat_id: str = None, send_fn = None):
        """
        Owner alert messages have been removed. This is a no-op.
        """
        return


# Global singleton instance
_GLOBAL_AI_MANAGER: Optional[AIManager] = None

def get_ai_manager() -> AIManager:
    global _GLOBAL_AI_MANAGER
    if _GLOBAL_AI_MANAGER is None:
        _GLOBAL_AI_MANAGER = AIManager()
    return _GLOBAL_AI_MANAGER
