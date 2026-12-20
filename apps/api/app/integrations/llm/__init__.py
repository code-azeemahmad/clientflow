"""AI document checks. `get_document_validator()` returns the adapter chosen by `LLM_PROVIDER`."""

from functools import cache

from app.core.config import get_settings
from app.integrations.llm.base import DocumentValidator
from app.integrations.llm.fake import FakeValidator
from app.integrations.llm.gemini import GeminiValidator


@cache
def get_document_validator() -> DocumentValidator:
    settings = get_settings()
    if settings.llm_provider == "fake":
        return FakeValidator()
    if settings.llm_provider == "gemini" and settings.gemini_api_key is not None:
        return GeminiValidator(settings.gemini_api_key.get_secret_value(), settings.gemini_model)
    # Never fall back to the fake. `anthropic` is an optional comparison, not built yet (Q-5).
    raise RuntimeError(f"LLM_PROVIDER={settings.llm_provider} has no adapter or no key")
