import pytest

from app.core.request_context import accept_request_id, new_request_id


def test_new_request_ids_are_unique_and_time_ordered() -> None:
    ids = [new_request_id() for _ in range(50)]

    assert len(set(ids)) == len(ids)
    assert ids == sorted(ids)


@pytest.mark.parametrize("incoming", ["nginx-0123abcd", "a1b2c3d4", "trace:01.02-03_x"])
def test_well_formed_ids_are_accepted(incoming: str) -> None:
    assert accept_request_id(incoming) == incoming


@pytest.mark.parametrize("incoming", [None, "", "short", "x" * 129, "a b c d e f", "id\nINFO x"])
def test_malformed_ids_are_replaced(incoming: str | None) -> None:
    assert accept_request_id(incoming).startswith("req_")
