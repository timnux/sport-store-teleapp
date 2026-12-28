import asyncio
import logging
import os

import httpx
from fastapi import Request
from fastapi.responses import PlainTextResponse

from app.agent import chat as agent_chat
from app.agent import detect_language
from app.order_flow import clear_draft
from app.telegram_bot import (
    HANDOFF_REPLY,
    customer_message,
    detect_handoff_reason,
    notify_manager_handoff,
    notify_manager_new_order,
    notify_manager_out_of_stock,
)

logger = logging.getLogger(__name__)

GRAPH_API = "https://graph.facebook.com/v21.0"

_last_language = {}


def _page_token():
    return os.environ.get("MESSENGER_PAGE_ACCESS_TOKEN", "").strip()


def _verify_token():
    return os.environ.get("MESSENGER_VERIFY_TOKEN", "").strip()


async def send_messenger_text(recipient_id, text):
    token = _page_token()
    if not token:
        logger.warning("[messenger] MESSENGER_PAGE_ACCESS_TOKEN is not set; skipping send")
        return None
    if not recipient_id:
        return None
    payload = {
        "recipient": {"id": str(recipient_id)},
        "message": {"text": str(text or "")},
        "messaging_type": "RESPONSE",
    }
    url = f"{GRAPH_API}/me/messages?access_token={token}"
    async with httpx.AsyncClient(timeout=20) as client:
        response = await client.post(url, json=payload)
    if response.status_code != 200:
        logger.warning("[messenger] send failed: %s %.300s", response.status_code, response.text)
    return response


async def verify_webhook(request: Request):
    params = request.query_params
    mode = params.get("hub.mode", "")
    token = params.get("hub.verify_token", "")
    challenge = params.get("hub.challenge", "")
    if mode == "subscribe" and token and token == _verify_token():
        return PlainTextResponse(challenge or "")
    return PlainTextResponse("Forbidden", status_code=403)


async def dispatch_events(body):
    for entry in (body or {}).get("entry") or []:
        for event in (entry or {}).get("messaging") or []:
            await _handle_event(event)


async def _handle_event(event):
    sender = (event or {}).get("sender") or {}
    psid = str(sender.get("id") or "").strip()
    if not psid:
        return

    message = event.get("message") or {}
    if message.get("is_echo"):
        return
    text = str(message.get("text") or "").strip()
    if not text:
        return

    await _process_user_text(psid, text, sender.get("locale") or "")


async def _process_user_text(psid, text, locale=""):
    language = detect_language(text)
    if str(locale or "").lower().startswith("km"):
        language = "Khmer"
    _last_language[psid] = language

    handoff_reason = detect_handoff_reason(text)
    if handoff_reason:
        clear_draft(f"messenger:{psid}")
        await send_messenger_text(psid, HANDOFF_REPLY[language])
        try:
            await notify_manager_handoff(handoff_reason, psid, text, "messenger")
        except Exception as exc:
            logger.warning("[messenger] manager alert error: %s: %s", type(exc).__name__, exc)
        return

    created_orders = []
    alerts = []
    try:
        reply = await asyncio.to_thread(
            agent_chat,
            text,
            psid,
            "messenger",
            on_order_created=created_orders.append,
            language_override=language,
            on_manager_alert=alerts.append,
        )
        await send_messenger_text(psid, reply)
    except Exception as exc:
        logger.warning("[messenger] error: %s: %s", type(exc).__name__, exc)

    for order in created_orders:
        try:
            await notify_manager_new_order(order)
        except Exception as exc:
            logger.warning("[messenger] manager notify error: %s: %s", type(exc).__name__, exc)

    for alert in alerts:
        try:
            if alert.get("type") == "out_of_stock":
                await notify_manager_out_of_stock(alert, psid, text, "messenger")
            elif alert.get("type") == "human_handoff":
                await notify_manager_handoff(
                    alert.get("reason") or "customer asked for a human",
                    psid,
                    text,
                    "messenger",
                )
        except Exception as exc:
            logger.warning("[messenger] manager alert error: %s: %s", type(exc).__name__, exc)


async def send_order_status_message(order, status):
    """Send the customer a confirm/reject message on Messenger."""
    order = order or {}
    customer_chat_id = str(order.get("customer_chat_id") or "").strip()
    order_id = str(order.get("order_id") or "")
    language = order.get("language") or "English"
    if not order_id or not customer_chat_id:
        return False
    try:
        response = await send_messenger_text(
            customer_chat_id, customer_message(status, language, order_id)
        )
        return bool(response is not None and response.status_code == 200)
    except Exception as exc:
        logger.warning("[messenger] customer notify error: %s: %s", type(exc).__name__, exc)
        return False
