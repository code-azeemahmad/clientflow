"""Opaque cursors (docs/api.md §1)."""

import pytest

from app.core.errors import ValidationFailedError
from app.core.pagination import MAX_CURSOR_LENGTH, decode_cursor, encode_cursor


def test_a_cursor_round_trips_its_sort_key() -> None:
    key = ['Zoë O\'Brien, "Ltd"', "0d6f3b8e-8a43-4bd4-9d1c-0b6f0f0e2b11"]

    assert decode_cursor(encode_cursor(key), 2) == key


@pytest.mark.parametrize("letter", ["é", "ж", "名", "😀"])
def test_the_longest_name_in_any_script_fits_in_a_cursor(letter: str) -> None:
    key = [letter * 200, "0d6f3b8e-8a43-4bd4-9d1c-0b6f0f0e2b11"]

    cursor = encode_cursor(key)

    assert len(cursor) <= MAX_CURSOR_LENGTH
    assert decode_cursor(cursor, 2) == key


def test_a_cursor_is_url_safe_without_padding() -> None:
    cursor = encode_cursor(["???>>>", "x"])

    assert set(cursor) <= set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_")


@pytest.mark.parametrize(
    "cursor",
    [
        "",
        "!!!",
        encode_cursor(["only-one"]),
        "eyJhIjoxfQ",  # {"a":1}
        "WzEsMl0",  # [1,2]
    ],
)
def test_a_malformed_cursor_is_a_field_error(cursor: str) -> None:
    with pytest.raises(ValidationFailedError) as raised:
        decode_cursor(cursor, 2)

    assert [(e.field, e.code) for e in raised.value.errors] == [("cursor", "invalid_cursor")]
