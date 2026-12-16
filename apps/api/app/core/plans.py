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

# Active clients per plan (docs/api.md §6): clients with a request `sent` or `in_progress`.
# Counted as of now until billing periods exist (P7).
ACTIVE_CLIENT_LIMITS: dict[str, int | None] = {
    "trial": 10,
    "solo": 25,
    "practice": 100,
    "firm": 300,
    "demo": 10,
}

# Requests a firm may create in any 24 hours (abuse cap: drafts don't count as active
# clients, so without it a script could fill the disk). Not a plan feature: same for paid plans.
DAILY_REQUEST_LIMIT = 500
DEMO_DAILY_REQUEST_LIMIT = 50

# Rows a firm may keep (archived ones included: they stay on disk). Abuse caps, not plan
# features (owner 2026-12-15): demo firms are anonymous, so they get far less.
MAX_CLIENTS = 5000
DEMO_MAX_CLIENTS = 50
MAX_TEMPLATES = 200
DEMO_MAX_TEMPLATES = 20

# Per-firm write rates (Valkey, fail-open like the session limit).
TEMPLATE_WRITE_RATE = "60/m"
CLIENT_WRITE_RATE = "60/m"
ITEM_WRITE_RATE = "120/m"
# Send, rotate and preview each create a token row; cleanup is hourly, so cap the churn.
LINK_WRITE_RATE = "30/m"
