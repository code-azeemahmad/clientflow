"""`looks_like_link`: names that a mail client would turn into a link."""

import pytest

from app.core.validation import looks_like_link


@pytest.mark.parametrize(
    "text",
    ["https://evil.example", "www.evil", "pay-secure.com", "Smith.CO.uk Ltd", "a.bc"],
)
def test_links_and_bare_domains_are_caught(text: str) -> None:
    assert looks_like_link(text)


@pytest.mark.parametrize(
    "text", ["Smith & Co", "J. Smith", "St. Albans Accountants", "A.B. Jones", "Co. Ltd", "v1.2"]
)
def test_ordinary_names_pass(text: str) -> None:
    assert not looks_like_link(text)
