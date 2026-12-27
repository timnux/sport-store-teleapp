import asyncio
import os

import httpx

from app.agent import chat as agent_chat

TELEGRAM_API = "https://api.telegram.org"
WEBHOOK_SECRET = os.environ.get("TELEGRAM_WEBHOOK_SECRET", "")

WELCOME_TEXT = (
    "សួស្តី! ខ្ញុំជាអ្នកជំនួយលក់ទំនិញរបស់ហាង។ "
    "សូមសួរអំពីទំនិញ តម្លៃ ឬស្តុកបាន។\n"
    "Hello! I am the shop sales assistant. "
    "Ask me about products, prices, or stock."
)

_seen_update_ids = set()


def _token():
    return os.environ["TELEGRAM_BOT_TOKEN"]


def is_duplicate_update(update):
    update_id = update.get("update_id")
    if update_id is None:
        return False
    if update_id in _seen_update_ids:
        return True
    _seen_update_ids.add(update_id)
    if len(_seen_update_ids) > 1000:
        _seen_update_ids.clear()
    return False


async def send_message(chat_id, text):
    payload = {"chat_id": chat_id, "text": str(text).replace("**", "")}
    url = f"{TELEGRAM_API}/bot{_token()}/sendMessage"
    async with httpx.AsyncClient(timeout=20) as client:
        response = await client.post(url, json=payload)
    if response.status_code != 200:
        print("[telegram] sendMessage failed:", response.status_code, response.text[:300])
    return response


async def handle_update(update):
    if is_duplicate_update(update):
        return
    message = update.get("message") or {}
    chat = message.get("chat") or {}
    chat_id = chat.get("id")
    text = (message.get("text") or "").strip()
    if not chat_id or not text:
        return

    try:
        if text.startswith("/start") or text.startswith("/help"):
            await send_message(chat_id, WELCOME_TEXT)
            return
        reply = await asyncio.to_thread(agent_chat, text, str(chat_id), "telegram")
        await send_message(chat_id, reply)
    except Exception as exc:
        print("[telegram] error:", type(exc).__name__, exc)
