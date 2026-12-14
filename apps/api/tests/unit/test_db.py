import pytest

from app.core.db import NAMING_CONVENTION, Base, DatabaseNotConfiguredError, get_engine


def test_get_engine_requires_database_url() -> None:
    with pytest.raises(DatabaseNotConfiguredError, match="DATABASE_URL"):
        get_engine()


def test_metadata_uses_project_naming_convention() -> None:
    assert Base.metadata.naming_convention == NAMING_CONVENTION
