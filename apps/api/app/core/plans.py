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
# Recurring requests a firm may have running (abuse cap: they email clients unattended): about
# three for each active client of the plan.
ACTIVE_SERIES_LIMITS: dict[str, int] = {
    "trial": 30,
    "solo": 75,
    "practice": 300,
    "firm": 900,
    "demo": 20,
}
MAX_SERIES_PER_CLIENT = 10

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
# Emails carrying a portal link, fail-closed: anyone can sign up and type any address as a
# client's, so cap what one inbox receives (across firms), what one firm sends and what all
# firms send together: Resend's free tier is 100 a day, shared with sign-up and reset emails.
LINK_EMAIL_PER_ADDRESS_RATE = "10/d"
LINK_EMAIL_PER_FIRM_RATE = "30/d"
LINK_EMAIL_TOTAL_RATE = "60/d"
# Automatic ones (reminders, recurring requests) also count here, so they always leave room for
# what staff send by hand (owner 2026-12-19).
AUTOMATIC_EMAIL_PER_FIRM_RATE = "20/d"
AUTOMATIC_EMAIL_TOTAL_RATE = "40/d"
# Staff downloads: each one is audited (a row per call), so cap them per firm.
DOWNLOAD_RATE = "120/m"
# AI checks queued per firm (owner 2026-12-19): all firms share one provider quota. Over it, files
# are not checked and staff review them as usual.
AI_CHECKS_PER_FIRM_HOURLY_RATE = "60/h"
AI_CHECKS_PER_FIRM_DAILY_RATE = "200/d"
AI_RECHECK_PER_UPLOAD_RATE = "1/m"  # asked for by staff: repeats would only use up the limits

# Uploads (docs/api.md §6, FR-UPL-02, FR-DEMO-02). Storage counts every file that passed
# `/complete` while it is stored (`scanning`, `clean`: an infected file is deleted and taken
# off); presigns also reserve the declared size of recent uncounted uploads.
GIB = 1024**3
STORAGE_LIMITS: dict[str, int] = {
    "trial": 1 * GIB,
    "solo": 10 * GIB,
    "practice": 50 * GIB,
    "firm": 150 * GIB,
    "demo": 100 * 1024**2,
}
DEMO_MAX_UPLOAD_BYTES = 5 * 1024**2  # per file; others: uploads.models.MAX_UPLOAD_BYTES
DEMO_MAX_UPLOADS = 20  # per demo firm, every upload started
DEMO_MAX_AI_CHECKS = 10  # per demo firm (FR-DEMO-02)
MAX_UPLOADS_PER_ITEM = 20  # abuse cap (not deleted ones), any plan
# Per portal link (docs/api.md §5), failing closed. Each upload may complete twice: the page
# retries once when it got no answer.
UPLOAD_PRESIGN_RATE = "30/h"
UPLOAD_COMPLETE_RATE = "60/h"
