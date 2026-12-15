"""Sign-up field rules that don't need the API."""

from zoneinfo import available_timezones

import pytest
from pydantic import ValidationError

from app.modules.auth.schemas import LEGACY_TIMEZONES, SignupRequest

BODY = {
    "firm_name": "Smith & Co",
    "full_name": "Sarah Smith",
    "email": "sarah@example.com",
    "password": "correct horse battery staple",
    "country": "GB",
}


@pytest.mark.parametrize(
    ("sent", "stored"),
    [
        ("Asia/Calcutta", "Asia/Kolkata"),
        ("Europe/Kiev", "Europe/Kyiv"),
        ("Asia/Saigon", "Asia/Ho_Chi_Minh"),
        ("America/Buenos_Aires", "America/Argentina/Buenos_Aires"),
        ("Europe/London", "Europe/London"),
    ],
)
def test_old_browser_time_zone_names_are_stored_under_the_current_name(
    sent: str, stored: str
) -> None:
    assert SignupRequest.model_validate(BODY | {"timezone": sent}).timezone == stored


@pytest.mark.parametrize("name", ["localtime", "Factory", "posixrules", "Europe/Nowhere"])
def test_placeholder_and_unknown_time_zones_are_refused(name: str) -> None:
    with pytest.raises(ValidationError):
        SignupRequest.model_validate(BODY | {"timezone": name})


def test_every_replacement_is_a_real_time_zone() -> None:
    assert set(LEGACY_TIMEZONES.values()) <= available_timezones()
