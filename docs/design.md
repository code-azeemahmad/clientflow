# ClientFlow — Design (UI/UX)

Two products in one app with different priorities:
- **Staff dashboard:** dense, fast to scan, keyboard-friendly, desktop-first (works on tablet).
- **Client portal:** calm, reassuring, one task per screen, **mobile-first**, minimal JavaScript.

## 1. Brand and tone

- Name: **ClientFlow**. Personality: trustworthy, quiet, efficient. No playful illustrations in the portal.
- Voice: plain English, second person, short sentences. Portal copy speaks for the firm ("Sarah at Brightline Accounts needs a few documents").
- Never blame the client ("We couldn't read this file" not "You uploaded an invalid file").

## 2. Design tokens (Tailwind CSS v4 `@theme` in `apps/web/src/app/globals.css`)

| Token | Value | Use |
|---|---|---|
| `--color-ink` | `#0f172a` (slate-900) | Primary text |
| `--color-muted` | `#475569` (slate-600) | Secondary text |
| `--color-surface` | `#ffffff` | Cards |
| `--color-canvas` | `#f8fafc` (slate-50) | App background |
| `--color-border` | `#e2e8f0` (slate-200) | Dividers, inputs |
| `--color-brand` | `#0f766e` (teal-700) | Primary buttons, links, focus ring |
| `--color-brand-soft` | `#ccfbf1` (teal-100) | Selected rows, badges |
| `--color-success` | `#15803d` | Accepted / looks good |
| `--color-warning` | `#b45309` | Mismatch, due soon |
| `--color-danger` | `#b91c1c` | Rejected, overdue, infected |
| `--color-info` | `#1d4ed8` | Checking / scanning |
| Radius | `--radius-control: 0.5rem` (inputs/buttons), `--radius-card: 0.75rem` (cards) | Tailwind: `rounded-control`, `rounded-card` |
| Shadow | one level `--shadow-card`: `0 1px 2px rgb(15 23 42 / 0.06)` | Cards only (`shadow-card`) |

All text/background pairs must reach WCAG AA (4.5:1 body, 3:1 large text/icons). Status is never conveyed by colour alone (icon + label).

## 3. Typography

- Font: `Inter` via `next/font` (self-hosted, `display: swap`); monospace `JetBrains Mono` for ids only.
- Scale: 12 / 14 (staff body) / 16 (portal body, inputs on mobile to avoid iOS zoom) / 18 / 20 / 24 / 30.
- Line height 1.5 body, 1.25 headings. Max line length ~70ch in the portal.

## 4. Layout and spacing

- 4 px base grid; common spacings 8, 12, 16, 24, 32.
- **Staff shell:** left sidebar 240 px (collapsible to icons < 1024 px), top bar with search, notifications bell (unread count), user menu; content max width 1280 px.
- **Portal:** single column, max width 560 px, sticky bottom action bar on mobile, generous 16–24 px padding.
- Breakpoints: Tailwind defaults (`sm 640`, `md 768`, `lg 1024`, `xl 1280`).

## 5. Components (local primitives in `src/components/ui/`, shadcn-style, no runtime UI kit)

Button (primary/secondary/ghost/danger, loading state), Input, Textarea, Select, Checkbox, Switch, DatePicker (native `<input type="date">` in MVP), Badge (status), Card, Table (sortable header, sticky header, empty state), Dialog (confirmations), Toast, Tabs, Progress (bar + "3 of 7"), Skeleton, EmptyState, FileDropzone (portal + staff), StatusPill, Banner (demo / preview / synthetic-data notice), Pagination ("Load more" cursor button).

Status mapping (one source: `src/lib/status.ts`):

| Entity | Status | Label | Colour/Icon |
|---|---|---|---|
| Item | missing | Waiting | muted / clock |
| Item | received | To review | info / inbox |
| Item | accepted | Accepted | success / check |
| Item | rejected | Needs replacing | danger / x |
| Item | na_proposed / not_applicable | Client doesn't have it / Not needed | warning / minus |
| Request | overdue (derived) | Overdue | danger / alert |
| Upload | scanning/validating | Checking… | info / spinner |
| Upload (staff) | pending / clean / infected / rejected_type | Not finished / Safe to open / Blocked: malware / Not a valid file | muted / success / danger / danger |
| Item (portal) | missing / received / rejected | Needed / Sent / Please replace | muted / info / danger |
| AI (staff) | verified / mismatch / needs_review / unreadable | Verified / Check this / Needs review / Unreadable | success / warning / info / warning |
| AI (staff) | error, or no result on a clean file | Not checked | muted / dashed circle |
| Upload (portal) | warning | Check this | warning / alert-triangle |

## 6. Page inventory

| Route | Purpose | Key UI |
|---|---|---|
| `/` | Landing (portfolio-oriented) | Hero, "Try the demo" button, how it works (3 steps), architecture diagram image, tech badges, link to GitHub |
| `/login`, `/signup`, `/verify-email?token=`, `/mfa`, `/reset`, `/invite/[token]` | Auth | Single card, 400 px |
| `/dashboard` | Overview | 4 stat cards (overdue, due 7 d, awaiting review, completion %), "Needs attention" table, recent activity |
| `/clients`, `/clients/[id]` | Clients + workspace | Search table; workspace header + requests list + "New request" |
| `/requests/new` | Create request | Stepper: client → template/items → dates, recurrence & reminders → review; "Create and send" or "Save as draft" |
| `/recurring` | Requests that repeat | Every running series: latest request, client, how often, next send date, stop button |
| `/requests/[id]` | Request detail | Header (status, due, progress, actions: Send, Remind, Open as client, Rotate link, Report), items list with uploads, AI result chips, accept/reject inline, email timeline |
| `/review` | Review queue | Split view: list left (first 50, problems first), files with AI result + accept/reject right; keyboard `j/k`, `a` accept, `r` reject, with a switch to turn the keys off (WCAG 2.1.4). An item decided elsewhere stays in view with a notice, so a key never decides something not looked at. Photos open in a dialog, PDFs in their own tab (D-39). AI reasons are text, not a tooltip: touch and keyboard users need them too |
| `/templates`, `/templates/[id]` | Templates | Drag-to-reorder items (keyboard alternative: up/down buttons) |
| `/notifications` | All notifications | Newest first, "Unread only", "Mark all as read", "Load more"; opening one marks it read |
| `/outbox` | Emails to clients (demo: held back) | List with status filter and why an email was not sent; HTML preview in a sandboxed iframe, "Open as client" beside it |
| `/settings` | Practice (with AI and retention), members, reminder defaults | Tabs |
| `/billing` | Plan & usage (sandbox) | Usage meters, plan cards, Paddle checkout overlay, "Sandbox — no real payments" banner |
| `/audit` | Audit log (owner) | Filterable table |
| `/p/[token]` | Portal landing | Neutral text ("Your accountant needs some documents from you") and the "Open my request" button only: the firm name shows after it, since no API names the firm before a session exists |
| `/p/request` | Portal request | Firm name, due date, progress, outstanding items first (cards with dropzone/"Take a photo"), then sent ones, done items collapsed, "I don't have this" dialog, made-up-documents banner (every practice), "Sign out on this device" |
| `/p/preview` | "Open as client" | The same page read-only, with a preview banner and "Close preview" (back to the request) |

## 7. Portal UX rules

1. First screen answers: who is asking, what is missing, by when.
2. Each item card: title, help text, upload button (`accept="application/pdf,image/jpeg,image/png"`, `capture` hint on mobile), current files with state.
3. Upload feedback: progress bar → "Checking…" → "Looks good" / friendly warning with "Replace file" (an item that takes one file gives up the old one first; if the new one then fails, the page says so).
4. Nothing requires typing except the optional N/A note.
5. Works without login, cookie consent not needed (strictly necessary cookies only).
6. When everything is done: clear success state ("All done — Sarah has everything she needs").

## 8. Accessibility

WCAG 2.2 AA: visible focus ring (`--color-brand`, 2 px offset), all controls keyboard-operable, form errors linked via `aria-describedby`, live region for upload state changes, `prefers-reduced-motion` respected, touch targets ≥ 44 px in the portal. Playwright runs `@axe-core/playwright` on key pages.

**Email-link pages** (`/verify-email?token=`, later reset and invite; the verify page has a password field): POST only when the user presses a button, never on load (mail scanners run scripts); `Referrer-Policy: no-referrer` and `Cache-Control: no-store`; Nginx must not log query strings (T8).

## 9. Emails

Plain, text-first HTML (Jinja2 templates in `apps/api/app/integrations/email/templates/`), max width 600 px, one primary button, firm name in the header, plain-text alternative always included. Subject examples: "Documents needed by 7 Aug: Q1 records", "Reminder: 2 documents still needed", "Please replace: bank statement (March)".
