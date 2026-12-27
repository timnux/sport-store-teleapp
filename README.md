# AI Sales Assistant (Python) — Phase 1

Chatbot selling products via Telegram and Messenger, using Google Sheets as the
database, with manager confirm/reject via Telegram.

## Project structure

```
ai-sales-assistant/
├── app/                    # application code
│   ├── sheets.py           # Google Sheets connection (storage)
│   ├── tools.py            # business logic: products, stock, orders
│   ├── agent.py            # (Step 3) AI agent loop
│   ├── telegram_bot.py     # (Step 4/6) Telegram webhook + manager buttons
│   ├── messenger.py        # (Step 8) Messenger webhook
│   └── main.py             # (Step 4) FastAPI app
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

## Progress

- [x] Step 1: Google Sheet + project setup
- [x] Step 2: Tools (search, stock, reserve, orders) + stock locking
- [ ] Step 3: AI agent loop
- [ ] Step 4: Telegram webhook
- [ ] Step 5: Order flow
- [ ] Step 6: Manager confirm/reject
- [ ] Step 7: Out-of-stock + human handoff
- [ ] Step 8: Messenger webhook
- [ ] Step 9: Deploy + real testing
