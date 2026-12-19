"""Getting a file ready for the model: password-protected PDFs are caught before a call is spent
on them, and long ones are cut (docs/ai-validation.md §2, step 3).

pypdf reads untrusted input here: the task's time limits bound it. The pages are counted by
walking the file, not with the scan's `page_count`: that is what the file says about itself, and
a false one would send thousands of pages at our cost.
"""

import io

import structlog
from celery.exceptions import SoftTimeLimitExceeded
from pypdf import PdfReader, PdfWriter

log = structlog.get_logger()

PDF = "application/pdf"
MAX_PAGES = 30


class PasswordProtectedError(Exception):
    """The PDF does not open without a password."""


class UnreadablePdfError(Exception):
    """pypdf cannot count or cut its pages, so its cost is unknown: it is not sent."""


def prepare(data: bytes, content_type: str) -> bytes:
    """The bytes to send."""
    if content_type != PDF:
        return data
    try:
        reader = PdfReader(io.BytesIO(data))
        # Many bank statements are encrypted only to forbid editing: an empty password opens them.
        locked = reader.is_encrypted and not reader.decrypt("")
        if not locked:
            return data if len(reader.pages) <= MAX_PAGES else _first_pages(reader)
    except SoftTimeLimitExceeded:  # an Exception too: the task must see it and stop
        raise
    except Exception as exc:  # pypdf raises many types on a malformed file
        log.warning("classification_pdf_unreadable", error=type(exc).__name__)
        raise UnreadablePdfError from None  # its text can quote the document
    raise PasswordProtectedError


def _first_pages(reader: PdfReader) -> bytes:
    writer = PdfWriter()
    writer.append(reader, pages=(0, MAX_PAGES), import_outline=False)
    cut = io.BytesIO()
    writer.write(cut)
    return cut.getvalue()
