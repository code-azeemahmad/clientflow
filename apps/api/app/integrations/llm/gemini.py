"""Gemini through the google-genai SDK: the file inline, JSON shaped by our schema.

The free tier may use inputs to improve Google's products: synthetic documents only
(docs/security.md §7). One `validate()` is one request: the SDK's retries and continuations are
off, so that the task's rate limit and backoff are the only ones. The address and the client mode
are fixed here because the SDK would otherwise take them from environment variables
(`GOOGLE_GEMINI_BASE_URL`, `GOOGLE_GENAI_CLIENT_MODE`), which could send documents and the key to
another host or record them on disk.
"""

import time

from celery.exceptions import SoftTimeLimitExceeded
from google import genai
from google.genai import errors, types
from google.genai.client import DebugConfig

from app.integrations.llm.base import (
    DocumentToCheck,
    InvalidOutputError,
    ValidatorError,
    ValidatorRefusedError,
    ValidatorResult,
    ValidatorUnavailableError,
    output_schema,
    parse_output,
)

BASE_URL = "https://generativelanguage.googleapis.com/"
API_VERSION = "v1beta"
TIMEOUT_MS = 45_000  # per network operation, not in total: the task has its own time limit
MAX_OUTPUT_TOKENS = 8_192  # thinking counts too; the answer itself is about 200
_RETRYABLE = frozenset({408, 429})
_SERVER_ERROR = 500
_CONTENT_TYPES = frozenset({"application/pdf", "image/jpeg", "image/png"})
_MAX_BYTES = 25 * 1024 * 1024  # the upload limit


class GeminiValidator:
    provider = "gemini"

    def __init__(
        self, api_key: str, model: str, *, base_url: str = BASE_URL, timeout_ms: int = TIMEOUT_MS
    ) -> None:
        self.model = model
        self._client = genai.Client(
            api_key=api_key,
            vertexai=False,  # never redirected by GOOGLE_GENAI_USE_VERTEXAI
            debug_config=DebugConfig(client_mode=None, replays_directory=None, replay_id=None),
            http_options=types.HttpOptions(
                base_url=base_url,
                api_version=API_VERSION,
                timeout=timeout_ms,
                retry_options=types.HttpRetryOptions(attempts=1),
                client_args={"follow_redirects": False},  # the key would follow them
            ),
        )

    def validate(self, document: DocumentToCheck) -> ValidatorResult:
        if document.content_type not in _CONTENT_TYPES or len(document.data) > _MAX_BYTES:
            raise ValidatorRefusedError("file type or size not supported")
        started = time.monotonic()
        response = self._generate(document)
        latency_ms = round((time.monotonic() - started) * 1000)
        usage = response.usage_metadata or types.GenerateContentResponseUsageMetadata()
        input_tokens = usage.prompt_token_count or 0
        output_tokens = (usage.candidates_token_count or 0) + (usage.thoughts_token_count or 0)
        # A blocked prompt or answer has no text: unusable, like any other empty answer.
        output = parse_output(response.text, input_tokens=input_tokens, output_tokens=output_tokens)
        return ValidatorResult(
            output=output,
            model=self.model,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            latency_ms=latency_ms,
        )

    def _generate(self, document: DocumentToCheck) -> types.GenerateContentResponse:
        failure: ValidatorError
        try:
            return self._client.models.generate_content(
                model=self.model,
                contents=types.Content(
                    role="user",
                    parts=[
                        types.Part.from_bytes(data=document.data, mime_type=document.content_type),
                        types.Part.from_text(text=document.user_prompt),
                    ],
                ),
                config=types.GenerateContentConfig(
                    system_instruction=document.system_prompt,
                    temperature=0,
                    max_output_tokens=MAX_OUTPUT_TOKENS,
                    automatic_continuation=False,
                    response_mime_type="application/json",
                    response_json_schema=output_schema(),
                ),
            )
        except SoftTimeLimitExceeded:  # an Exception too: the task must see it and stop
            raise
        except errors.APIError as exc:
            failure = _failure(exc.code)  # its message may quote the request: never kept
        except ValueError as exc:  # the reply is not the JSON the SDK expects
            failure = InvalidOutputError(f"unreadable reply ({type(exc).__name__})")
        except Exception as exc:  # network errors: their classes depend on the SDK's HTTP client
            failure = ValidatorUnavailableError(f"gemini unreachable ({type(exc).__name__})")
        # Outside the except blocks, so no SDK error (it can hold the reply) is chained.
        raise failure


def _failure(code: int) -> ValidatorError:
    if code in _RETRYABLE or code >= _SERVER_ERROR:
        return ValidatorUnavailableError(f"gemini returned {code}")
    return ValidatorRefusedError(f"gemini returned {code}")
