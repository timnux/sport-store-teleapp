# AI Sales Assistant (Python) — Phase 1

Chatbot selling products via Telegram and Messenger, using Google Sheets as the
database, with manager confirm/reject via Telegram.

## Project structure

```
ai-sales-assistant/
├── app/                    # application code
│   ├── sheets.py           # Google Sheets connection (storage)
│   ├── tools.py            # business logic: products, stock, orders
│   ├── agent.py            # AI agent loop (Gemini tool calling)
│   ├── telegram_bot.py     # Telegram webhook handling
│   ├── messenger.py        # (Step 8) Messenger webhook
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

## Run tests

Run from the project root:

```bash
python -m tests.test_products
python -m tests.test_tools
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
3. Start a public HTTPS tunnel (in another terminal):
   ```bash
   cloudflared tunnel --url http://localhost:8000
   ```
   (or `ngrok http 8000`)
4. Register the webhook with the HTTPS URL from the tunnel:
   ```bash
   python -m scripts.set_telegram_webhook https://YOUR-TUNNEL-URL
   ```
5. Send a message to your bot on Telegram.

## Progress

- [x] Step 1: Google Sheet + project setup
- [x] Step 2: Tools (search, stock, reserve, orders) + stock locking
- [x] Step 3: AI agent loop (Gemini tool calling + 5-message memory)
- [ ] Step 4: Telegram webhook (code done, waiting for bot token + live test)
- [ ] Step 5: Order flow
- [ ] Step 6: Manager confirm/reject
- [ ] Step 7: Out-of-stock + human handoff
- [ ] Step 8: Messenger webhook
- [ ] Step 9: Deploy + real testing
