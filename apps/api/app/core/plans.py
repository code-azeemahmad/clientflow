"""Plan rules (docs/api.md §6). Limits are added with the features that enforce them."""

from datetime import timedelta

TRIAL_PLAN = "trial"
TRIAL_LENGTH = timedelta(days=14)

# Staff users per plan; None means unlimited. Pending invites count toward the limit.
STAFF_USER_LIMITS: dict[str, int | None] = {
    "trial": 2,
    "solo": 1,
    "practice": 5,
    "firm": None,
    "demo": 1,
}
