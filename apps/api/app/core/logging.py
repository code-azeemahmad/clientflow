"""Structured JSON logging (structlog) with secret scrubbing.

Usage: `log = structlog.get_logger()`, then `log.info("upload_scanned", upload_id=..., ...)`
(key/values only, never positional `%s` arguments). Every line is one JSON object on stdout
with `request_id` (bound by the request middleware). Standard-library loggers (uvicorn,
SQLAlchemy, httpx, ...) go through the same processors, so they are JSON and scrubbed too.
Tracebacks are plain text without local variables.

`scrub_sensitive` is a safety net, not a licence (docs/security.md §9). It:
- redacts values whose key names a secret (`password`, `api_key`, `X-Api-Key`, `mfa_code`, ...);
- in every string (event, exception text, values, keys): strips URL query strings
  (presigned signatures), single-use tokens, Bearer tokens, `secret=value` pairs, DSN
  passwords and Pydantic `input` echoes, and masks email addresses (`j***@example.com`);
- scrubs Pydantic models and dataclasses field by field; other objects become scrubbed text.
Still never pass tokens, presigned URLs or document contents to a logger.
"""

import dataclasses
import itertools
import logging
import re
import sys
from collections.abc import Callable, Mapping, MutableMapping
from typing import Any

import structlog
from pydantic import BaseModel

REDACTED = "[redacted]"
_MAX_SCRUB_DEPTH = 5
LOG_LEVEL = logging.INFO  # TODO(T8.5): make configurable if debugging in production needs it
_NOISY_LIBRARIES = (
    "httpx", "httpcore", "httpx2", "httpcore2", "google_genai", "botocore", "boto3", "urllib3",
)  # fmt: skip

# --- key-based redaction ----------------------------------------------------------------------

# A key is sensitive if one of its segments (split on _ - . space) is in this set...
_SENSITIVE_SEGMENTS = frozenset(
    {
        "password", "passwd", "pwd", "passphrase", "secret", "secrets", "token", "authorization",
        "auth", "cookie", "cookies", "csrf", "session", "apikey", "dsn", "presigned",
        "signature", "otp", "totp", "mfa", "pin", "credential", "credentials", "bearer", "jwt",
        "refresh", "recovery",
    }
)  # fmt: skip
# ... or two adjacent segments spell one of these.
_SENSITIVE_PAIRS = frozenset(
    {
        ("api", "key"), ("private", "key"), ("access", "key"), ("signing", "key"),
        ("encryption", "key"), ("database", "url"), ("set", "cookie"),
    }
)  # fmt: skip
_KEY_SEPARATORS = re.compile(r"[_\-.\s]+")
_CAMEL_BOUNDARY = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")


def is_sensitive_key(key: str, ignore: frozenset[str] = frozenset()) -> bool:
    """True if `key` names a secret. `ignore` drops segments a caller knows are harmless."""
    words = _CAMEL_BOUNDARY.sub("_", key).lower()  # `accessToken` -> `access_token`
    segments = [segment for segment in _KEY_SEPARATORS.split(words) if segment]
    if any(segment in _SENSITIVE_SEGMENTS - ignore for segment in segments):
        return True
    return any(pair in _SENSITIVE_PAIRS for pair in itertools.pairwise(segments))


# --- free-text redaction ----------------------------------------------------------------------

_TEXT_RULES: tuple[tuple[re.Pattern[str], str | Callable[[re.Match[str]], str]], ...] = (
    # credentials inside a DSN/URL: scheme://user:password@host
    (re.compile(r"([a-z][a-z0-9+.-]*://[^\s:/@]+:)[^\s@/]+@", re.IGNORECASE), rf"\1{REDACTED}@"),
    # query strings carry presigned signatures and tokens
    (re.compile(r"(https?://[^\s?#'\"<>]+)\?[^\s'\"<>]*", re.IGNORECASE), rf"\1?{REDACTED}"),
    (re.compile(r"\b(bearer|basic)\s+[A-Za-z0-9._~+/=-]+", re.IGNORECASE), rf"\1 {REDACTED}"),
    (
        re.compile(
            r"\b(password|passwd|pwd|secret|token|api[_-]?key|access[_-]?key|signature|"
            r"session|csrf|otp)(\s*[=:]\s*)(?!\[redacted\])[^\s&'\",;)\]}>]+",
            re.IGNORECASE,
        ),
        rf"\1\2{REDACTED}",
    ),
    # A `new_token()` in a URL path (/p/{token}), where the query rule cannot reach it:
    # exactly 43 URL-safe characters in mixed case.
    (
        re.compile(
            r"(?<![A-Za-z0-9_-])(?=[A-Za-z0-9_-]{0,42}[A-Z])(?=[A-Za-z0-9_-]{0,42}[a-z])"
            r"[A-Za-z0-9_-]{43}(?![A-Za-z0-9_-])"
        ),
        REDACTED,
    ),
    # Pydantic error text echoes the offending value
    (re.compile(r"(['\"]input['\"]\s*:\s*)('[^']*'|\"[^\"]*\"|[^,}]+)"), rf"\1'{REDACTED}'"),
    (re.compile(r"(input_value=)('[^']*'|\"[^\"]*\"|[^,\]]+)"), rf"\1'{REDACTED}'"),
)
_EMAIL = re.compile(r"(?<![\w.%+'-])([\w])[\w.%+'-]*(@|%40)([\w-]+(?:\.[\w-]+)*\.[A-Za-z]{2,})")


def mask_email(text: str) -> str:
    """`jane.doe@example.com` -> `j***@example.com` (every address, also `%40`-encoded)."""
    return _EMAIL.sub(lambda m: f"{m.group(1)}***{m.group(2)}{m.group(3)}", text)


def redact_secrets_in_text(text: str) -> str:
    """Redact credentials, query strings, bearer tokens and `key=value` secrets; keep emails."""
    for pattern, replacement in _TEXT_RULES:
        text = pattern.sub(replacement, text)
    return text


def scrub_text(text: str) -> str:
    return mask_email(redact_secrets_in_text(text))


# --- structure walk ---------------------------------------------------------------------------


def _scrub_mapping(mapping: Mapping[Any, Any], depth: int) -> dict[str, Any]:
    return {
        scrub_text(str(key)): REDACTED if is_sensitive_key(str(key)) else _scrub(value, depth + 1)
        for key, value in mapping.items()
    }


def _as_mapping(value: Any) -> Mapping[Any, Any] | None:
    if isinstance(value, BaseModel):
        return value.model_dump()
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        # `repr=False` marks what must not be shown (file bytes, names): logs respect it too.
        return {f.name: getattr(value, f.name) for f in dataclasses.fields(value) if f.repr}
    if isinstance(value, Mapping):
        return value
    return None


def _scrub(value: Any, depth: int) -> Any:
    if depth > _MAX_SCRUB_DEPTH:
        return REDACTED
    if value is None or isinstance(value, bool | int | float):
        return value
    if isinstance(value, str):
        return scrub_text(value)
    mapping = _as_mapping(value)
    if mapping is not None:
        return _scrub_mapping(mapping, depth)
    if isinstance(value, list | tuple | set | frozenset):
        return [_scrub(item, depth + 1) for item in value]
    return scrub_text(str(value))  # UUIDs, datetimes, exceptions, unknown objects


def scrub_sensitive(
    _logger: Any, _method: str, event_dict: MutableMapping[str, Any]
) -> MutableMapping[str, Any]:
    """structlog processor: redact secret keys and secret-looking text, recursively."""
    return {
        key: value
        if key.startswith("_")  # ProcessorFormatter internals (`_record`, `_from_structlog`)
        else REDACTED
        if is_sensitive_key(key)
        else _scrub(value, depth=1)
        for key, value in event_dict.items()
    }


# --- configuration ----------------------------------------------------------------------------


class _ClientFlowHandler(logging.StreamHandler):  # type: ignore[type-arg]
    """Marker type so `configure_logging` replaces only its own root handler."""

    def emit(self, record: logging.LogRecord) -> None:
        self.stream = sys.stdout  # follow later redirections (pytest capture, test runners)
        super().emit(record)


def _shared_processors() -> list[Any]:
    return [
        structlog.contextvars.merge_contextvars,
        structlog.processors.add_log_level,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
    ]


def _configure_stdlib() -> None:
    formatter = structlog.stdlib.ProcessorFormatter(
        foreign_pre_chain=[*_shared_processors(), structlog.stdlib.add_logger_name],
        processors=[
            structlog.processors.format_exc_info,
            scrub_sensitive,
            structlog.stdlib.ProcessorFormatter.remove_processors_meta,
            structlog.processors.JSONRenderer(),
        ],
    )
    handler = _ClientFlowHandler(sys.stdout)
    handler.setFormatter(formatter)
    root = logging.getLogger()
    for existing in [h for h in root.handlers if isinstance(h, _ClientFlowHandler)]:
        root.removeHandler(existing)
    root.addHandler(handler)
    root.setLevel(LOG_LEVEL)
    # uvicorn installs its own plain-text handlers before importing the app: route them here.
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        uvicorn_logger = logging.getLogger(name)
        uvicorn_logger.handlers.clear()
        uvicorn_logger.propagate = True
    for name in _NOISY_LIBRARIES:
        logging.getLogger(name).setLevel(logging.WARNING)
    # Its warnings quote the document it is reading.
    logging.getLogger("pypdf").setLevel(logging.CRITICAL)
    # Its lines carry the query string (tokens); `request_finished` replaces it.
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)


def configure_logging() -> None:
    """Configure structlog and stdlib logging for the process (idempotent; `create_app`)."""
    structlog.configure(
        processors=[
            *_shared_processors(),
            structlog.processors.format_exc_info,
            scrub_sensitive,
            structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(LOG_LEVEL),
        logger_factory=structlog.PrintLoggerFactory(),
        cache_logger_on_first_use=False,
    )
    _configure_stdlib()
