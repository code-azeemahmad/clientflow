"""Resend (https://resend.com/docs/api-reference/emails/send-email), over the standard library.

One POST to a fixed host, so no HTTP client dependency. Resend rejects requests without a
`User-Agent`, and `Idempotency-Key` stops a retried task from sending the same email twice
(kept for 24 h).
"""

import http.client
import json
import re

from app.integrations.email.base import (
    EmailError,
    EmailMessage,
    EmailQuotaError,
    EmailRejectedError,
)

API_HOST = "api.resend.com"
TIMEOUT_SECONDS = 10.0
USER_AGENT = "clientflow-api"
_MAX_ERROR_BODY = 4096
_ERROR_NAME = re.compile(r"[a-z_]{1,64}")
# A 409 is only worth retrying for these (a reused idempotency key with another payload is
# not), and a 408 or 429 unless a daily or monthly quota is used up.
_TRANSIENT_CONFLICTS = frozenset({"concurrent_idempotent_requests", "resource_locked"})
_DAILY_QUOTA = "daily_quota_exceeded"
_EXHAUSTED_QUOTAS = frozenset({_DAILY_QUOTA, "monthly_quota_exceeded"})
_THROTTLED = frozenset({408, 429})  # also sent by proxies, with any body
_CONFLICT = 409
_SERVER_ERROR = 500
_SUCCESS = range(200, 300)


class ResendEmailSender:
    def __init__(self, api_key: str) -> None:
        self._api_key = api_key

    def send(self, message: EmailMessage) -> None:
        status, body = self._post(message)
        if status in _SUCCESS:
            return
        name = _error_name(body)
        raise _error_type(status, name)(f"resend returned {status} ({name})")

    def _post(self, message: EmailMessage) -> tuple[int, bytes]:
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
            "User-Agent": USER_AGENT,
        }
        if message.idempotency_key is not None:
            headers["Idempotency-Key"] = message.idempotency_key
        payload: dict[str, object] = {
            "from": message.sender,
            "to": [message.to],
            "subject": message.subject,
            "text": message.text,
            "html": message.html,
        }
        if message.reply_to is not None:
            payload["reply_to"] = message.reply_to
        if message.unsubscribe is not None:
            payload["headers"] = {"List-Unsubscribe": message.unsubscribe}
        connection = http.client.HTTPSConnection(API_HOST, timeout=TIMEOUT_SECONDS)
        try:
            connection.request("POST", "/emails", json.dumps(payload).encode(), headers)
            response = connection.getresponse()
            return response.status, response.read(_MAX_ERROR_BODY)
        except (OSError, http.client.HTTPException) as exc:
            raise EmailError(f"resend request failed ({type(exc).__name__})") from None
        except ValueError:  # http.client quotes the header value, i.e. a malformed API key
            raise EmailRejectedError("resend request is invalid (check the API key)") from None
        finally:
            connection.close()


def _error_type(status: int, name: str) -> type[EmailError]:
    if _is_transient(status, name):
        return EmailError
    return EmailQuotaError if name == _DAILY_QUOTA else EmailRejectedError


def _is_transient(status: int, name: str) -> bool:
    if status in _THROTTLED:
        return name not in _EXHAUSTED_QUOTAS
    return status >= _SERVER_ERROR or (status == _CONFLICT and name in _TRANSIENT_CONFLICTS)


def _error_name(body: bytes) -> str:
    """Resend's machine-readable error name. Its `message` may quote addresses: never used."""
    try:
        name = json.loads(body).get("name")
    except ValueError, AttributeError:
        return "unknown"
    return name if isinstance(name, str) and _ERROR_NAME.fullmatch(name) else "unknown"
