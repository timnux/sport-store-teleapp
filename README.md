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
│   └── main.py             # FastAPI app (webhooks + health)
├── scripts/
│   └── set_telegram_webhook.py
├── tests/                  # test scripts
├── requirements.txt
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
`Products`, `Customers`, `Orders`, `Conversations`.

Keep these tabs as plain cell ranges — **do not convert them to Google Sheets
Tables** (`Insert > Table`). Tables override the header row and number formats
(such as `000` IDs) and conflict with the app's range-based layout.

## Run tests

Run from the project root:

```bash
python -m tests.test_products
python -m tests.test_tools
python -m tests.test_manager_flow
python -m tests.test_voice
python -m tests.test_customer_form
python -m tests.test_step7
```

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

The `Products` tab has an `image_url` column. Put public HTTPS URLs there
(for example Cloudflare R2 public object URLs) to enable product images.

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

## Progress

- [x] Step 1: Google Sheet + project setup
- [x] Step 2: Tools (search, stock, reserve, orders) + stock locking
- [x] Step 3: AI agent loop (Gemini tool calling + 5-message memory)
- [x] Step 4: Telegram webhook (live tested with @tim_sale_assistant_bot)
- [x] Step 5: Order flow (draft summary, customer confirmation, pending order)
- [x] Step 6: Manager confirm/reject (live Confirm verified; Reject/idempotency tested)
- [x] Step 7: Out-of-stock + human handoff (live tested)
- [ ] Step 8: Messenger webhook (skipped; will add Meta App + webhook later)
- [x] Step 9: Deploy + real testing (Phase 1 complete; Sheets cleaned, tests passed, uvicorn running)
