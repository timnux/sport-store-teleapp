# AI Sales Assistant (Python) — Phase 1

Chatbot selling products via Telegram and Messenger, using Google Sheets as the
database, with manager confirm/reject via Telegram.

## Project structure

```
ai-sales-assistant/
├── app/                    # application code
│   ├── sheets.py           # Google Sheets connection (storage)
│   ├── tools.py            # business logic: products, stock, orders
│   ├── order_flow.py       # order draft + customer confirmation safety gate
│   ├── agent.py            # AI agent loop (Gemini tool calling)
│   ├── telegram_bot.py     # Telegram webhook + manager confirm/reject buttons
│   ├── messenger.py        # Messenger webhook (Send API)
│   ├── web_orders.py       # web checkout validation → create_order
│   ├── payments.py         # mark order paid + customer notification
│   ├── alerts.py           # persistent Alerts tab (handoff / out-of-stock)
│   ├── rate_limit.py       # per-IP/user/chat limits + daily Gemini call cap
│   ├── state_store.py      # persistent State tab (update dedupe + drafts)
│   ├── telegram_auth.py    # Telegram Mini App initData HMAC verification
│   ├── shop_api.py         # /api/shop/* customer Mini App API
│   ├── logging_config.py   # stdlib logging setup (LOG_LEVEL)
│   └── main.py             # FastAPI app (webhooks, health, shop API)
├── web/                    # Phase 2: web catalog + Shop Mini App (English UI)
│   ├── index.html
│   ├── styles.css
│   ├── shop_core.js        # pure helpers (catalog filter, validation, error text)
│   ├── app.js              # Shop UI wiring (Telegram Mini App + browser fallback)
│   └── icons.js
├── scripts/
│   ├── set_telegram_webhook.py
│   ├── run_tests.py        # offline test runner (deterministic dummy env)
│   ├── switch_server.py    # local Docker ↔ cloud Railway switcher
│   └── local_bot.py        # long-polling runner for local Docker mode
├── tests/                  # offline test scripts (+ tests/js/ for Shop UI)
├── .github/workflows/ci.yml  # lint + offline tests (Python + Node) on push/PR
├── requirements.txt        # pinned runtime dependencies
├── requirements-dev.txt    # runtime + ruff (dev/CI)
├── pyproject.toml          # ruff configuration
├── .env.example            # template (committed)
├── .env                    # real keys (NOT committed)
├── service_account.json    # Google key (NOT committed)
└── README.md
```

Data flow: `channels → agent → tools → sheets → Google Sheets`.
The AI never edits the Sheet directly; code owns prices and stock.

## Setup

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env    # then fill in values
```

Put your Google service account JSON in `service_account.json`, share the Sheet
with the service account email as Editor, and create the tabs:
`Products`, `Customers`, `Orders`, `Conversations`. The `Alerts` and `State`
tabs are created automatically on first use.

Keep these tabs as plain cell ranges — **do not convert them to Google Sheets
Tables** (`Insert > Table`). Tables override the header row and number formats
(such as `000` IDs) and conflict with the app's range-based layout.

## Run tests & quality checks

```bash
pip install -r requirements-dev.txt
python scripts/run_tests.py       # offline suite (15 modules, all mocked, no live APIs)
ruff check app tests scripts      # lint
node tests/js/shop_core.test.js   # optional: Shop UI helpers directly
node tests/js/shop_app.test.js    # optional: fake-DOM Shop UI flows
```

The same checks run in GitHub Actions (`.github/workflows/ci.yml`) on every
push to `main` and pull request (Python 3.12 + Node 22). The runner injects dummy
`GEMINI_API_KEY`, `TELEGRAM_BOT_TOKEN`, `MANAGER_CHAT_ID`, `GOOGLE_SHEET_ID` and
`LOG_LEVEL=WARNING` so tests never touch live Sheets, Telegram or Gemini.
`tests/test_shop_ui.py` runs the dependency-free Node tests (when `node` is on
PATH) plus static checks on the shipped web assets. Individual Python tests can
still be run with `python -m tests.test_<name>`.

Production logs use Python's standard `logging` module (no `print()` in
production paths); set `LOG_LEVEL` (default `INFO`, e.g. `WARNING` or `DEBUG`)
in `.env` / Railway Variables to control verbosity.

## Abuse protection & durable state

### Rate limits and AI spend cap

All limits are configurable per environment (defaults in `.env.example`):

| Variable | Default | Purpose |
|---|---:|---|
| `WEB_ORDER_RATE_LIMIT` / `WEB_ORDER_RATE_WINDOW` | `10` / `600`s | `POST /api/orders` attempts per client IP (`X-Forwarded-For` first hop, then `X-Real-IP`, then socket peer) |
| `SHOP_ORDER_RATE_LIMIT` / `SHOP_ORDER_RATE_WINDOW` | `10` / `600`s | `POST /api/shop/orders` attempts per verified Telegram user |
| `TELEGRAM_RATE_LIMIT` / `TELEGRAM_RATE_WINDOW` | `20` / `60`s | Telegram messages per chat |
| `GEMINI_DAILY_CALL_LIMIT` | `500` | Daily Gemini API calls across all users; `0` disables AI calls |
| `STATE_STORE_RETRY_SECONDS` | `30` | Cooldown before retrying Sheets after a persistent-state failure |

- Over-limit checkout requests return HTTP `429` with `Retry-After` and a
  localized detail (Khmer for `km` Telegram users, English otherwise).
- Over-limit Telegram text/voice messages get a polite Khmer/English notice in
  the customer's language and never call Gemini or download/transcribe voice.
  Manager commands `/set_stock` and `/mark_paid` bypass the per-chat throttle.
- Every Gemini request (including transient-error retries) consumes one call
  from the daily cap. When exhausted, `GeminiQuotaExceeded` is non-retryable and
  the existing localized fallback/voice error reply is used.
- Limiter state and the daily Gemini counter are per process (UTC day). Railway
  currently runs one instance; a multi-instance deployment will need a shared
  store (see Supabase/Postgres migration).

### Persistent update dedupe & order drafts

- `app/state_store.py` uses an auto-created `State` tab
  (`key, value, updated_at`; JSON values) with an in-memory cache and a
  best-effort fallback: if Sheets is unavailable, operations keep working from
  memory and log a warning, with a retry cooldown.
- Telegram `update_id`s are deduplicated in memory (fast path) and persisted in
  `State` (newest 500 kept), so webhook retries after a Railway restart do not
  re-process old updates.
- Order drafts are saved on `prepare_order`, `confirm_order`, `clear_draft` and
  human handoff, and reloaded from `State` after a restart. Confirming an
  already-confirmed draft still returns the existing order (idempotent).
- State tab rows only store small state keys (`telegram:seen_update_ids`,
  `order_draft:<conversation_id>`); stock/orders remain in their normal tabs.

## Terminal chat (Step 3)

```bash
python -m app.agent
```

Uses Gemini (`GEMINI_API_KEY`, `GEMINI_MODEL`, default `gemini-3.5-flash-lite`).
Conversation history is stored in the `Conversations` tab (last 5 messages sent to the model).

## Telegram (Step 4)

1. Put `TELEGRAM_BOT_TOKEN` (from @BotFather) in `.env`
2. Start the server:
   ```bash
   uvicorn app.main:app --host 0.0.0.0 --port 8000
   ```
3. Expose the server with a public HTTPS URL. Either start a tunnel in another
   terminal:
   ```bash
   cloudflared tunnel --url http://localhost:8000
   ```
   (or `ngrok http 8000`), or deploy to a free host such as
   [Railway](https://railway.app) (set the root directory to the project
   folder; Railway gives you a `*.up.railway.app` HTTPS URL).
4. Register the webhook with the HTTPS URL:
   ```bash
   python -m scripts.set_telegram_webhook https://YOUR-URL
   ```
5. Send a message to your bot on Telegram.

## Order flow (Step 5)

When a customer wants to buy, the assistant collects name, phone, address, and
items, then calls `prepare_order()` (`app/order_flow.py`). This validates stock,
computes the total in code, and shows a summary **without** changing stock or
creating an order. Only after the customer explicitly confirms on a later turn
does `confirm_order()` create a `pending` order and reserve stock. Repeated
confirmations return the existing order instead of creating a duplicate.

## Manager confirm/reject (Step 6)

Set `MANAGER_CHAT_ID` in `.env` to the manager's Telegram chat ID. To find it,
send `/id` to the bot in a private chat; for a manager group, add the bot to
the group and use the group's negative chat ID. Restart `uvicorn` after
changing `.env`.

When a customer confirms an order, the bot creates a `pending` order (storing
`channel`, `customer_chat_id`, and `language` on the order) and sends the
manager a message with the customer details, items, total, and two inline
buttons: **Confirm** and **Reject**.

- **Confirm**: sets status to `confirmed`, deducts `stock` and `reserved` by
  the ordered quantity, removes the manager buttons, and sends the customer a
  confirmation in the language stored on the order.
- **Reject**: sets status to `rejected`, releases `reserved` stock (actual
  `stock` is unchanged), removes the manager buttons, and sends the customer
  an apology in the language stored on the order.
- **Idempotency**: repeated clicks (double-click or stale buttons) answer the
  callback without changing stock again or sending the customer a second
  message. Reject after Confirm (or Confirm after Reject) is blocked.

Only callbacks from `MANAGER_CHAT_ID` are accepted; other chats are rejected.

## Bot commands

Commands are case-insensitive (`/Id`, `/PRODUCTS`, ...).

- `/start`, `/help` — welcome text.
- `/id` — show your Telegram chat ID.
- `/products` — list all products with stock (and photos when `image_url` is set).
- `/set_stock <product_id or name> <quantity>` — **manager only**: set a
  product's stock (e.g. `/set_stock 010 10` or `/set_stock Sandal 10`).
  Blocked if quantity is below the reserved amount.
- `/mark_paid <order_id>` — **manager only**: mark an order paid and notify
  the customer.

## Voice messages

Telegram voice notes are downloaded with the Bot API `getFile` endpoint,
transcribed by Gemini (`transcribe_audio()` in `app/agent.py`), and passed to
the normal text sales flow. The transcript stays in the language spoken, so
the Khmer/English reply rule still applies. If the voice note is empty or
transcription fails, the bot replies politely using the sender's Telegram
`language_code`. Other non-text messages (photos, stickers, etc.) are ignored.

## Customer details buttons (phone + map)

When the assistant needs the customer's name, phone, or address, the Telegram
reply keyboard shows **📞 Share phone number** and **📍 Share location (map)**
buttons. Tapping them sends the customer's own phone number or a map pin:
- Contact share → converted to a phone-number message for the assistant.
- Location share → converted to a Google Maps link used as the delivery address.
- The conversation's current language (Khmer/English) is preserved.
- The keyboard is removed once the details are complete.

A true multi-field form with a map picker inside one screen would be a Telegram
Mini App (Phase 2); this uses Telegram's native buttons for Phase 1.

## Product images + `/products` command

The `Products` tab has an `image_url` column holding public HTTPS URLs.
Managers can paste any public HTTPS URL manually (for example an image
uploaded to Cloudflare R2 and shared via its public URL or custom domain).

- `/products` lists all products (id, name, price, stock, category) and, for
  every product that has an `image_url`, sends its photo via Telegram
  `sendPhoto` with a caption.
- In the normal chat flow, if the customer's message mentions a product
  (full name or a word from it), the bot also sends that product's photo
  right after the assistant's reply.

## Messenger (Step 8)

1. Create a Meta App, add the **Messenger** product, and connect your Facebook
   Page. Put `MESSENGER_PAGE_ACCESS_TOKEN` and `MESSENGER_VERIFY_TOKEN` (any
   secret you choose) in `.env`, then restart `uvicorn`.
2. With the server reachable over HTTPS (same tunnel as Telegram), subscribe
   the app to the Page's `messages` webhook field and register:
   `https://YOUR-TUNNEL-URL/messenger/webhook`
   Meta verifies it via `GET` (`hub.verify_token` must equal
   `MESSENGER_VERIFY_TOKEN`); events arrive via `POST` and are processed in the
   background after a fast `200` reply, per Meta's requirements.
3. Send a message to the Page from a test account (the app stays in dev mode —
   no App Review needed while only admins/testers message the Page).

Messenger shares the same agent, order flow, stock, and Google Sheets as
Telegram: a customer can complete a full order on Messenger, the manager still
gets the Telegram Confirm/Reject buttons, and the customer is notified of the
result through the Messenger Send API in the language stored on the order.
Only text messages are handled; echoes and non-text messages are ignored.

## Out of stock + human handoff (Step 7)

- **Out of stock:** when `check_stock` (or `prepare_order`) shows `available = 0`,
  the assistant apologizes, offers similar in-stock alternatives from the
  catalog, and never promises a restock date. The bot sends the manager an
  alert with the product, requested quantity, customer chat, and message:
  “Should we restock this item, or tell the customer when it will be available?”
- **Human handoff / complaints:** if the customer asks for the shop owner,
  manager, staff, or a human — or sends a complaint/refund/wrong/broken message
  — the bot stops the sales flow, clears any open order draft, replies politely
  in the customer's language that staff will follow up, and sends the manager a
  handoff alert. Keyword detection in `telegram_bot.py` handles clear cases
  even if the AI does not call the tool; the `request_human_handoff` tool
  covers other complaints recognized by the AI.
- Manager alerts go to `MANAGER_CHAT_ID` like other manager notifications.

## Web catalog + cart checkout (Phase 2, Steps 1–2)

The FastAPI app also serves a product catalog web page with a cart and checkout:

- `GET /api/products` — JSON list of every product in the `Products` tab,
  with `available = stock - reserved`.
- `POST /api/orders` — web checkout. Body:
  `{"name": "...", "phone": "...", "address": "...", "items": [{"product_id": "001", "qty": 2}]}`.
  Validates the fields, then creates the order through the same
  `create_order()` used by Telegram/Messenger (reserves stock, status
  `pending`, customer saved with channel `web`). The manager gets the usual
  Telegram Confirm/Reject buttons. Returns `409` when stock is insufficient,
  `400` for invalid customer fields, `422` for malformed bodies, `429`
  (with `Retry-After`) when the per-IP order limit is exceeded.
- `GET /api/orders/{order_id}` — `{"order_id", "status"}`; the page polls it
  while the order is pending.
- `GET /shop/` — HTML/CSS/JS catalog page (`web/`, English-only UI) that loads
  `/api/products` and shows a card per product (image or "No image" placeholder,
  category, stock badge, price). The toolbar has live search, category filter
  chips, a clear-search button and a result count. Adding items updates a cart
  kept in `localStorage`; the cart panel has quantity controls (clamped to
  available stock) and a checkout form for name, phone and address. Placing the
  order clears the cart and shows the order number with its live status
  (`pending` → `confirmed` / `rejected`). See **Mini App UI** below for the
  loading/empty/error states, accessibility and mobile polish.

Start the server as usual and open `http://localhost:8000/shop/`:

```bash
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

### Customer Shop Mini App (`/shop/`)

The same `/shop/` page is the customer-facing Telegram Mini App (the bot's
default menu button "Shop" opens it with `initData`). In a plain browser it
falls back to the public `/api/products` + `/api/orders` checkout without any
Mini App chrome.

**Access control**

- Every `/api/shop/*` request must send `X-Telegram-Init-Data` with
  `Telegram.WebApp.initData`. The backend verifies the HMAC signature and
  rejects data older than 24 hours (`401`).
- Any Telegram user is accepted.
- Order history is scoped strictly to `Orders.customer_chat_id == user.id`
  from the verified initData. Orders are never matched by phone/name or by any
  id sent in the request body.
- Checkout stores `channel = "telegram"`, `customer_chat_id = user.id` and
  `language = "Khmer"` when the Telegram `language_code` starts with `km`,
  else `"English"`. Manager confirm/reject/mark-paid notifications then reach
  the customer in Telegram in that language as usual. The Shop UI itself stays
  English-only regardless of `language_code`.

**Endpoints**

- `GET /api/shop/session` — `{"user": {...}, "profile": {"name", "phone",
  "address"}, "orders_count": n}`; the profile prefills checkout from the
  customer's latest order (falling back to the Telegram name).
- `GET /api/shop/orders` — `{"orders": [...], "count": n}` newest first; each
  order has `order_id`, `customer`, `items`, `total`, `status`,
  `payment_status`, `created_at`, `channel`.
- `POST /api/shop/orders` — same body as `POST /api/orders` (name, phone,
  address, items). Creates the order through `place_shop_order` →
  `create_order` (reserves stock, status `pending`, manager gets
  Confirm/Reject buttons) and returns
  `{"ok": true, "order": {"order_id", "items", "total", "status",
  "payment_status": "unpaid"}}`. `400` invalid customer fields, `409`
  stock/product error, `422` malformed body, `429` (with `Retry-After`) when
  the per-Telegram-user order limit is exceeded.

**Mini App UI (English-only)**

The Shop page (`web/index.html`, `web/styles.css`, `web/shop_core.js`,
`web/app.js`) is **English-only by design** — there are no Khmer UI strings, no
language toggle and no auto-switch from Telegram `language_code`. The bot's
chat replies remain Khmer/English as before; only the Shop interface is fixed
to English. Browser fallback and Telegram Mini App share the same English UI.
Pure helpers live in `web/shop_core.js` (`window.ShopCore`, also loadable in
Node for offline tests): catalog filtering, stock/status labels, money/date
formatting, phone validation and English checkout-error mapping.

- **Catalog discovery:** live search (matches product id, name, category and
  description), category chips with **All**, a clear-search button, Escape to
  clear, result count (`N products`), and a **No matching products** state with
  **Clear filters**.
- **States:** catalog loading skeleton cards, empty catalog (**No products
  yet**), initial-load error card with Retry, inline background-refresh error
  with Retry, order-list loading skeletons, orders empty state, orders error
  with **Try again**, and an auth banner with Retry when session loading fails.
- **Product cards:** image or **No image** placeholder (also used when an image
  fails to load), category and stock badges (`Only N left`, `In stock: N`,
  `Out of stock`), description and price (`$120.00` via `en-US` formatting).
- **Cart/checkout:** cart panel is a modal dialog (`role="dialog"`,
  `aria-modal="true"`); opening locks background scroll and moves focus to the
  close button, Tab/Shift+Tab is trapped inside, Escape closes it and focus
  returns to the opener. Checkout validates name, phone (mirrors backend:
  optional `+`, common separators, 6–15 digits, Khmer digits accepted) and
  address before POST. Server errors are mapped to English-only messages —
  401/403 → session-expired, 429 → rate-limit with `Retry-After` seconds, 422 →
  check details, known field/stock/product errors; Khmer server details (e.g.
  a `km` Telegram user hitting the rate limit) are filtered to a generic
  English fallback. Cart items are clamped to available stock and persisted in
  `localStorage` (`shop_cart`).
- **My orders** (Telegram Mini App only; tabs **Shop** / **My orders** appear
  only when `Telegram.WebApp.initData` is non-empty; header greets the user by
  first name) shows order cards with status badges (Waiting for confirmation /
  Confirmed / Rejected), a Paid / Unpaid badge for confirmed orders, item
  lines, total and date, plus Refresh. After ordering, the result panel
  (`role="status"`, `aria-live="polite"`) shows **View my orders**; status
  polling updates the panel and silently refreshes the history when the status
  changes.
- **Telegram integration:** `ready()` / `expand()`, light/dark theme via
  themeChanged, BackButton closes the cart or returns from My orders.
- **Mobile/accessibility:** 44px search/field touch targets, 38px quantity
  buttons, 40px icon buttons, 16px mobile input font (prevents iOS zoom),
  focus-visible outlines, `prefers-reduced-motion` support, and responsive
  single-column/mobile card layout.
- Icons use vendored linear Iconsax SVGs in `web/icons.js`
  (`ShopIcons.svg` / `ShopIcons.hydrate`) with `currentColor` and no emoji;
  there is no build step for the shop.

## Run locally with Docker (one command, no tunnel)

If you want to stop using Railway (e.g. billing) and run the bot on your own
machine, Docker Compose starts everything with long polling (no public URL or
tunnel needed):

```bash
docker compose up -d --build
```

- The bot uses Telegram `getUpdates` long polling, so no webhook URL/tunnel is
  required. On start it calls `deleteWebhook` (takes over from Railway) and
  polls for messages/callbacks using the same `handle_update` code.
- The web shop is also served locally at `http://localhost:8000/shop/`
  (health: `http://localhost:8000/health`).
- Requires `.env` (with `TELEGRAM_BOT_TOKEN`, `GEMINI_API_KEY`,
  `GOOGLE_SHEET_ID`, `MANAGER_CHAT_ID`, ...) and `service_account.json` in the
  project folder (mounted read-only into the container).
- View logs: `docker compose logs -f`; stop: `docker compose down`.

**Quick switcher** (one command each way):

```bash
./switch.sh local    # start Docker local bot (polling), takes over from Railway
./switch.sh cloud    # stop Docker, re-register the Railway webhook
./switch.sh status   # show which mode is active + local/cloud health
```

Equivalent without the wrapper: `python -m scripts.switch_server local|cloud|status`.
The cloud URL defaults to the Railway URL above; override with
`CLOUD_URL=https://other.up.railway.app` or `./switch.sh cloud <url>`.

(While local Docker is running, the webhook is deleted so Railway does not
receive messages; run the two commands above to hand control back. The
Telegram Mini App menu button still points at the Railway `/shop/` URL — open
`http://localhost:8000/shop/` in a browser when running locally.)

## Deploy to Railway (Step 9)

The app runs on any host that can run `uvicorn`; `Procfile` already starts it
on `$PORT`. Railway steps:

1. Push the repo to GitHub (make sure `.env` and `service_account.json` are
   **not** committed — both are gitignored).
2. In Railway: **New Project → Deploy from GitHub repo** → pick the repo.
   Railway detects Python, installs `requirements.txt`, and runs the
   `Procfile` command. You get an `https://<something>.up.railway.app` URL.
3. In the service **Variables** tab, set every key from `.env.example`:
   - `GOOGLE_SHEET_ID`
   - `GOOGLE_SERVICE_ACCOUNT_JSON_B64` — base64 of the service account JSON:
     `base64 -w0 service_account.json` (Linux) or
     `base64 -i service_account.json | tr -d '\n'` (macOS). If you prefer a
     file, set `GOOGLE_SERVICE_ACCOUNT_FILE` instead and keep the JSON
     somewhere on disk — the base64 var is simpler on Railway.
   - `GEMINI_API_KEY`, `GEMINI_MODEL`
   - `TELEGRAM_BOT_TOKEN`, `TELEGRAM_WEBHOOK_SECRET`, `MANAGER_CHAT_ID`
   - `MESSENGER_PAGE_ACCESS_TOKEN`, `MESSENGER_VERIFY_TOKEN`, `MESSENGER_PAGE_ID`
   - Tuning (optional, defaults in `.env.example`): `LOG_LEVEL`,
     `WEB_ORDER_RATE_LIMIT`, `WEB_ORDER_RATE_WINDOW`,
     `SHOP_ORDER_RATE_LIMIT`, `SHOP_ORDER_RATE_WINDOW`,
     `TELEGRAM_RATE_LIMIT`, `TELEGRAM_RATE_WINDOW`,
     `GEMINI_DAILY_CALL_LIMIT`, `STATE_STORE_RETRY_SECONDS`
4. Wait for the deploy to go green, then check `https://<your-app>/health`.
5. Re-point the webhooks at the Railway URL (no more ngrok):
   ```bash
   python -m scripts.set_telegram_webhook https://<your-app>.up.railway.app
   ```
   For Messenger, in the Meta App dashboard set the webhook callback URL to
   `https://<your-app>.up.railway.app/messenger/webhook` with your
   `MESSENGER_VERIFY_TOKEN`, then run:
   ```bash
   python -m scripts.setup_messenger_webhook
   ```
6. Send a test message on Telegram and Messenger; watch **Deploy logs** in
   Railway for errors.

For ongoing ops: Railway's log view covers the "AI is down" alert need for
Phase 1 (check logs if the bot goes silent). Back up the Google Sheet
regularly (File → Make a copy on a schedule).

## Progress

- [x] Step 1: Google Sheet + project setup
- [x] Step 2: Tools (search, stock, reserve, orders) + stock locking
- [x] Step 3: AI agent loop (Gemini tool calling + 5-message memory)
- [x] Step 4: Telegram webhook (live tested with @tim_sale_assistant_bot)
- [x] Step 5: Order flow (draft summary, customer confirmation, pending order)
- [x] Step 6: Manager confirm/reject (live Confirm verified; Reject/idempotency tested)
- [x] Step 7: Out-of-stock + human handoff (live tested)
- [ ] Step 8: Messenger webhook (skipped; will add Meta App + webhook later)
- [ ] Step 9: Deploy + real testing (Railway config + docs ready; awaiting deploy and 5-friend pilot)

## Phase 2 progress

- [x] Step 1: Web catalog (HTML/CSS/JS from `/api/products`, served at `/shop/`)
- [x] Step 2: Cart + checkout via `create_order` (web orders use the same stock/manager flow)
- [x] Step 3: Customer Shop Mini App — verify `initData` + order history in `/shop/`
- [ ] Step 4: Move Google Sheets to Supabase (if customers grow)
