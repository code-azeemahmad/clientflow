"""Plan rules in `app/core/plans.py`."""

from app.core.plans import STAFF_USER_LIMITS
from app.modules.firms.models import PLAN_CODES


def test_every_plan_has_a_staff_limit() -> None:
    assert set(STAFF_USER_LIMITS) == set(PLAN_CODES)
