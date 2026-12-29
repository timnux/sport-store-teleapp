# Skip / Keep in Mind — Quality Assessment

_Last updated: 2026-12-29_
_Project: AI Sales Assistant (`ai-sales-assistant`)_

## Re-analysis vs a "standard developer"

Reviewed the actual repo rather than only the feature list:

- **Backend:** ~2,858 lines across 13 Python modules, cleanly separated (`agent`, `tools`, `order_flow`, `sheets`, `telegram_bot`, `shop_api`, `web_orders`, `payments`, `alerts`)
- **Shop Mini App:** ~2,100 lines HTML/CSS/JS, no build step
- **Tests:** 29 test functions, ~2,064 lines of test code
- **Git history:** 26 commits, incremental feature-by-feature
- **Missing professional tooling:** no CI, no linter/formatter config, no type checker, no coverage report, dependencies unpinned in `requirements.txt`

### Score summary — where it stands

| Benchmark | Score | Verdict |
|---|---|---|
| Typical tutorial / hobby Telegram bot | **9.0 / 10** | Far above average |
| **Standard mid-level developer MVP** | **8.0 / 10 (80/100)** | Roughly equal; stronger in testing and flow safety, weaker in tooling/ops |
| Senior production-grade engineer | **6.0–6.5 / 10 (60–65/100)** | Good prototype, not yet production-hardened |

### Category-by-category comparison

| Category | Our project | Standard dev MVP | Senior/production | Notes |
|---|---:|---:|---:|---|
| Architecture & structure | 8.5 | 8 | 9 | Clear modules; still has a 909-line `telegram_bot.py`; shop JS split into `app.js` + pure `shop_core.js` (Session 3) |
| Business logic correctness | 8.5 | 8 | 9 | Code owns totals/stock, draft→confirm gate, idempotent confirm/reject, stock reservation |
| Security & access control | 7.5 | 7.5 | 9 | Good `initData` HMAC, 24h expiry, manager-chat checks, webhook secret. Missing rate limiting, cost controls, secret rotation |
| Reliability & error handling | 7.5 | 7.5 | 9 | Gemini retry + localized fallback added; still 37 broad `except Exception`, in-memory duplicate-update set, no Sheets/Telegram API retries |
| Testing & QA | 8.0 | 7 | 9.5 | Strong unit/live smoke coverage for a project this size; **no CI**, no coverage, no committed browser E2E, one stale live-sheet test (`test_tools`) |
| UX & localization | 8.0 | 7.5 | 9 | Bot is bilingual; **Shop Mini App UI is English-only by user request** with search/filter, placeholders, skeletons and empty/error/retry states (Session 3); live product images not set yet |
| Data & concurrency | 5.0 | 7 | 9.5 | Google Sheets + in-process `threading.Lock` only; no real transactions, multi-instance race risk, slow `get_all_values()` appends |
| Operations & docs | 7.0 | 7 | 9.5 | Railway + Procfile live, detailed README, env template; unpublished deps, no staging, no monitoring/Sentry, no DB backup automation |

### What a standard developer would rate highly

- **End-to-end working flow**, not just a demo: bot → AI tools → Sheets → manager confirm → customer notification.
- **Safety rails**: AI can't invent prices/stock/totals; confirmation only on the next customer turn; repeated button clicks are idempotent.
- **Real verification**: live signed `initData` order E2E, Khmer/English Gemini smoke, webhook health, automated tests with fake Sheets.
- **Good README** and incremental commits — easy to hand off.

### What a standard developer would flag immediately

1. **No CI pipeline** — tests aren't run automatically on push; deploys go straight to Railway.
2. **Unpinned dependencies** — `fastapi`, `gspread`, etc. have no versions; builds aren't reproducible.
3. **Google Sheets concurrency** — `LOCK` is process-local; two instances/restarts can double-reserve stock. Acceptable for learning, not for real traffic.
4. **In-memory state** — update dedupe (`_seen_update_ids`) and order drafts are lost on restart.
5. **No observability** — 53 `print()` calls, no structured logging, no error tracking, no alerting.
6. **No rate limiting / spend cap** — public web order endpoint and Gemini calls can be abused; important before real launch.
7. **Shop UI language** — user explicitly chose an English-only Mini App; the bot still replies in Khmer/English.
8. **Secrets rotation still pending** after earlier leakage.
9. **Messenger not actually live-tested** and real 5-person Telegram pilot still outstanding.

### Honest verdict

If a **standard professional developer** built this as a learning MVP / portfolio project, this is **a solid 8/10 delivery** — comparable to a capable mid-level developer's work, and stronger than most tutorial-level Telegram bots because of the order safety gates and real live testing.

As a **production-ready system** for paying customers, it's **around 6/10** today. Closing CI + pinned deps + structured logging + rate limiting + Supabase (real transactions) would move it toward **8.5–9/10 production quality**.

---

## Quick checklist: Skip vs Keep in mind

### Skip for now
- Local Docker setup — cloud-first (Telegram bot + Railway) is the active path.
- Supabase migration — defer until traffic/transactions justify it; Google Sheets remains the temporary learning DB.
- Messenger live testing — blocked on Meta App tokens/webhook setup.
- Admin Dashboard Mini App — removed completely by request; manage orders via Telegram manager buttons.
- Khmer localization of the Shop Mini App UI — user explicitly declined a Khmer Mini App; the UI is English-only while bot replies stay Khmer/English.

### Keep in mind
- Rotate leaked secrets (Telegram bot token, Gemini key, service-account key, webhook secret) and update `.env` + Railway Variables.
- Run a real 5-person Telegram pilot and test the Shop Mini App on actual mobile devices.
- Add product image URLs manually to `Products.image_url` (public HTTPS URLs) — live data has no images set yet.
- Move to real DB transactions (Supabase/Postgres) before scaling beyond a single instance.
- Fix the stale `tests/test_tools.py` assertion (live product `001` stock is 2, not 3).

---

## Session 1 — Senior quality foundation (completed 2026-12-28)

### Done
- **Reproducible builds:** pinned all runtime dependencies in `requirements.txt`; added `requirements-dev.txt` (`ruff==0.17.8`).
- **Lint gate:** added `pyproject.toml` with ruff rules (`E`, `F`, `W`, `I`, `B`), fixed existing issues; `ruff check app tests scripts` passes.
- **CI:** added GitHub Actions workflow `.github/workflows/ci.yml` (install pinned deps → ruff → offline tests on push/PR).
- **Deterministic offline tests:** added `scripts/run_tests.py` (12 test modules) that injects dummy env values and runs every test without live Sheets/Telegram/Gemini. Converted `tests/test_tools.py` and `tests/test_products.py` from live-Sheet scripts to mocked deterministic tests; removed accidental live image-lookup calls from bot tests.
- **Observability:** added `app/logging_config.py` (stdlib logging, `LOG_LEVEL`); replaced production `print()` calls with module loggers (agent, main, messenger, order_flow, payments, shop_api, telegram_bot). Only the terminal CLI in `app/agent.py` still prints to the console.
- **Docs:** README updated with test/lint commands, logging env, CI workflow and project tree.

### Still open for next sessions
- Rate limiting / Gemini spend protection; persistent update dedupe & order drafts.
- Secrets rotation; real Telegram 5-person pilot and mobile Shop testing.
- Shop Mini App Khmer localization; product image URLs; search/filter.
- Structured log shipping/error monitoring (e.g. Sentry); automated Sheet backups.
- Real DB transactions (Supabase/Postgres) before scaling beyond one instance.

---

## Session 2 — Abuse protection + durable state (completed 2026-12-28)

### Done
- **Rate limits (`app/rate_limit.py`):** thread-safe fixed-window limiter configurable by env.
  - `POST /api/orders`: per client IP (`X-Forwarded-For` first hop → `X-Real-IP` → socket peer), `429` + `Retry-After`.
  - `POST /api/shop/orders`: per verified Telegram user, `429` + `Retry-After` + localized Khmer/English detail.
  - Telegram per-chat throttle in `_process_user_text` (and before voice download/transcription): polite Khmer/English notice, no Gemini call; `/set_stock` and `/mark_paid` exempt.
  - Global daily Gemini cap (`GEMINI_DAILY_CALL_LIMIT`, default 500; `0` disables) consumed before every attempt including retries; `GeminiQuotaExceeded` is non-retryable and maps to the existing localized fallback/voice error.
- **Durable state (`app/state_store.py`):** auto-created `State` tab (`key, value, updated_at`, JSON) with in-memory cache and best-effort fallback (logs warning, 30s retry cooldown, never raises).
  - Telegram update dedupe persisted (newest 500 ids) with fast in-memory path; survives Railway restarts.
  - Order drafts persisted on `prepare_order`, `confirm_order`, `clear_draft`, `request_human_handoff`, `clear_drafts`; reload after restart; confirmation remains idempotent across restarts; `create_order` exception resets draft for retry.
- **Tests:** added `tests/test_rate_limits.py` (window/env, per-IP/user/chat, 429s, Khmer/English throttle, voice throttle, Gemini cap, fallback) and `tests/test_state_persistence.py` (State tab upsert/delete, offline fallback, dedupe across cache reset/prune, draft across restarts, idempotent confirm, clear/handoff). Offline suite now **14/14 modules**; `ruff check app tests scripts` clean.
- **Docs/config:** `.env.example` + README updated with limit/state env vars, behavior and `State` tab.

### Operational notes / limits
- Rate-limit buckets and the daily Gemini counter are per process (UTC day); fine for one Railway instance, needs shared storage when scaling out (Session 4).
- Sheets remains the temporary DB: process-local `LOCK` + read-modify-write; rare crash mid-confirm needs manual check until Postgres transactions.
- `State` persistence adds one small Sheets write per Telegram update; monitor Sheets API quotas during the pilot.

### Still open for next sessions
- **Session 3:** Shop Mini App UX polish (user chose English-only UI, superseding Khmer UI), product images, search/filter, empty/loading states, real mobile UX test.
- **Session 4:** Supabase/Postgres transactions, monitoring/error alerts (e.g. Sentry), automated Sheets backups, secrets rotation, real 5-person Telegram pilot, Messenger live testing.

---

## Session 3 — Shop Mini App UX polish, English-only (completed 2026-12-29)

### Done
- **Language decision:** user explicitly declined a Khmer Mini App UI; `/shop/` is **English-only** (no Khmer UI strings, no language toggle, no `language_code` auto-switch). Telegram bot Khmer/English replies are unchanged; backend still stores order `language` from Telegram `language_code` for bot notifications.
- **Pure helpers (`web/shop_core.js`):** UMD module (`window.ShopCore` in browser, `module.exports` in Node) with catalog filtering/categories, stock/status/payment labels, money/date/count formatting, phone validation mirroring `app/web_orders.py` (Khmer digits accepted), and English-only checkout-error mapping. Khmer server details (e.g. 429 detail for `km` Telegram users) are never shown; mapped to a generic English fallback.
- **English-only Shop UI (`web/index.html`, `web/app.js`, `web/styles.css`):**
  - Catalog: live search (id/name/category/description), clear-search button, Escape clears search, category chips + All, result counts, **No matching products** + **Clear filters**, image or **No image** placeholder (including failed-image fallback), loading skeleton cards, empty-catalog state, initial-load error card + Retry, inline background-refresh error + Retry.
  - My orders (Telegram Mini App only): loading skeletons, empty state, error + **Try again**, 401 auth message without retry, session banner + Retry, status/payment badges, item lines, totals/dates; status polling updates the order result and silently refreshes history.
  - Cart/checkout: modal dialog semantics (`role="dialog"`, `aria-modal="true"`, `aria-labelledby`), body scroll lock, focus move/trap/return, Escape to close, BackButton integration, client-side phone validation, English error mapping (401/403 session expired, 429 `Retry-After`, 422, 409 stock/product), `localStorage` cart clamp/persistence. Browser fallback still uses public `/api/products` + `/api/orders` with no tabs/session calls.
  - Mobile/a11y polish: 44px search/field touch targets, 38px qty buttons, 40px icon buttons, 16px mobile inputs, `focus-visible`, `prefers-reduced-motion`, responsive layout.
- **Tests:** added `tests/js/shop_core.test.js`, `tests/js/shop_app.test.js` (fake DOM + mocked fetch/timers for Telegram and browser fallback flows), and `tests/test_shop_ui.py` (asset static checks + runs Node tests when `node` exists). Registered in `scripts/run_tests.py` (now **15 modules**); CI adds `actions/setup-node` (Node 22); `tests/test_shop_api.py` checks `/shop/shop_core.js` and reduced-motion CSS. Offline suite **15/15**, Node tests pass, `ruff check app tests scripts` clean.
- **Docs:** README updated with `web/shop_core.js`, 15-module suite/Node test commands, English-only Mini App UX/accessibility/error-mapping details, and the note that order `language` only affects bot notifications.

### Still open for next sessions
- Live product image URLs still need manual entry in `Products.image_url`; no images are set in the live Sheet yet.
- Real mobile-device test of `/shop/` inside Telegram with a real user (5-person pilot) still pending.
- **Session 4:** Supabase/Postgres transactions, monitoring/error alerts (e.g. Sentry), automated Sheets backups, secrets rotation, real 5-person Telegram pilot, Messenger live testing.
