import pytest

from app.core.db import NAMING_CONVENTION, Base, DatabaseNotConfiguredError, check_in, get_engine


def test_get_engine_requires_database_url() -> None:
    with pytest.raises(DatabaseNotConfiguredError, match="DATABASE_URL"):
        get_engine()


def test_metadata_uses_project_naming_convention() -> None:
    assert Base.metadata.naming_convention == NAMING_CONVENTION


def test_check_in_renders_a_quoted_value_list() -> None:
    assert check_in("role", ("owner", "staff")) == "role IN ('owner', 'staff')"


def test_check_in_rejects_quotes() -> None:
    with pytest.raises(ValueError, match="snake_case"):
        check_in("role", ("own'er",))
