# Skip / Keep in Mind — Quality Assessment

_Last updated: 2026-12-28_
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
| Architecture & structure | 8.5 | 8 | 9 | Clear modules; still has a 909-line `telegram_bot.py` and ~950-line single-file shop JS |
| Business logic correctness | 8.5 | 8 | 9 | Code owns totals/stock, draft→confirm gate, idempotent confirm/reject, stock reservation |
| Security & access control | 7.5 | 7.5 | 9 | Good `initData` HMAC, 24h expiry, manager-chat checks, webhook secret. Missing rate limiting, cost controls, secret rotation |
| Reliability & error handling | 7.5 | 7.5 | 9 | Gemini retry + localized fallback added; still 37 broad `except Exception`, in-memory duplicate-update set, no Sheets/Telegram API retries |
| Testing & QA | 8.0 | 7 | 9.5 | Strong unit/live smoke coverage for a project this size; **no CI**, no coverage, no committed browser E2E, one stale live-sheet test (`test_tools`) |
| UX & localization | 7.5 | 7.5 | 9 | Bot is bilingual and polished; **Shop Mini App UI is English-only** (0 Khmer strings), no product images yet, no search/filter |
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
7. **Shop UI not localized** — bot speaks Khmer, but the Mini App UI is English-only.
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

### Keep in mind
- Rotate leaked secrets (Telegram bot token, Gemini key, service-account key, webhook secret) and update `.env` + Railway Variables.
- Run a real 5-person Telegram pilot and test the Shop Mini App on actual mobile devices.
- Add product image URLs manually to `Products.image_url` (public HTTPS URLs).
- Pin dependency versions in `requirements.txt`.
- Add CI (run tests on push) plus lint/type checks and coverage.
- Replace `print()` with structured logging and add error monitoring.
- Add rate limiting/spend protection for public endpoints and Gemini calls.
- Move to real DB transactions (Supabase/Postgres) before scaling beyond a single instance.
- Localize the Shop Mini App UI to Khmer.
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
- **Session 3:** Khmer Shop Mini App UI, product images, search/filter, empty/loading states, real mobile UX test.
- **Session 4:** Supabase/Postgres transactions, monitoring/error alerts (e.g. Sentry), automated Sheets backups, secrets rotation, real 5-person Telegram pilot, Messenger live testing.
