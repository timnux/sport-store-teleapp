import asyncio
import logging
import os

import httpx

from app import rate_limit, state_store
from app.agent import (
    FALLBACK_TEXT,
    FALLBACK_TEXT_EN,
    _is_image_url,
    detect_language,
    transcribe_audio,
)
from app.agent import chat as agent_chat
from app.order_flow import clear_draft
from app.sheets import get_sheet
from app.tools import KHMER_DIGITS, _fmt_id, _num, _read_table, update_order_status

logger = logging.getLogger(__name__)

TELEGRAM_API = "https://api.telegram.org"
WEBHOOK_SECRET = os.environ.get("TELEGRAM_WEBHOOK_SECRET", "")

WELCOME_TEXT = (
    "សួស្តី! ខ្ញុំជាអ្នកជំនួយលក់ទំនិញរបស់ហាង។ "
    "សូមសួរអំពីទំនិញ តម្លៃ ឬស្តុកបាន។\n"
    "Hello! I am the shop sales assistant. "
    "Ask me about products, prices, or stock.\n"
    "Commands: /products to list all products with photos, /id for your chat ID."
)

VOICE_EMPTY_TEXT = {
    "Khmer": (
        "សូមអភ័យទោស ខ្ញុំមិនអាចស្តាប់ឮសំដីក្នុងសារសំឡេងរបស់អ្នកបានទេ។ "
        "សូមព្យាយាមម្តងទៀត ឬវាយបញ្ចូលសាររបស់អ្នក។"
    ),
    "English": (
        "Sorry, I couldn't hear any speech in your voice message. "
        "Please try again or type your message."
    ),
}

VOICE_ERROR_TEXT = {
    "Khmer": (
        "សូមអភ័យទោស ខ្ញុំមិនអាចដំណើរការសារសំឡេងរបស់អ្នកបានទេឥឡូវនេះ។ "
        "សូមព្យាយាមម្តងទៀត ឬវាយបញ្ចូលសាររបស់អ្នក។"
    ),
    "English": (
        "Sorry, I couldn't process your voice message right now. "
        "Please try again or type your message."
    ),
}

HANDOFF_REPLY = {
    "Khmer": (
        "បាទ/ចាស ខ្ញុំបានជូនដំណឹងទៅម្ចាស់ហាង/បុគ្គលិករួចរាល់ហើយ។ "
        "សូមរង់ចាំបន្តិច ពួកគេនឹងទាក់ទងមកអ្នកវិញឆាប់ៗ។"
    ),
    "English": (
        "I have informed our manager/staff about your request. "
        "They will contact you shortly."
    ),
}

THROTTLE_TEXT = {
    "Khmer": (
        "សូមអភ័យទោស អ្នកបានផ្ញើសារច្រើនពេក។ "
        "សូមរង់ចាំបន្តិច ហើយព្យាយាមម្តងទៀត។"
    ),
    "English": (
        "Sorry, you are sending messages too quickly. "
        "Please wait a moment and try again."
    ),
}

HANDOFF_KEYWORDS_EN = (
    "owner",
    "manager",
    "human",
    "real person",
    "staff",
    "customer service",
    "complain",
    "complaint",
    "refund",
    "wrong order",
    "broken",
    "scam",
    "cheated",
)

HANDOFF_KEYWORDS_KM = (
    "ម្ចាស់ហាង",
    "ជួបមនុស្ស",
    "និយាយជាមួយមនុស្ស",
    "និយាយជាមួយម្ចាស់",
    "បុគ្គលិក",
    "អ្នកគ្រប់គ្រង",
    "ត្អូញត្អែរ",
    "បណ្តឹង",
    "ប្តឹង",
    "រអ៊ូរទាំ",
    "មិនពេញចិត្ត",
    "បង្វិលប្រាក់",
    "ខូច",
    "បោកប្រាស់",
)

CUSTOMER_MESSAGES = {
    ("confirmed", "Khmer"): (
        "✅ ការបញ្ជាទិញ #{order_id} របស់អ្នកត្រូវបានបញ្ជាក់រួចរាល់។ "
        "សូមអរគុណដែលបានទិញទំនិញពីយើងខ្ញុំ!"
    ),
    ("confirmed", "English"): (
        "✅ Your order #{order_id} has been confirmed. "
        "Thank you for shopping with us!"
    ),
    ("rejected", "Khmer"): (
        "សូមអភ័យទោស! ការបញ្ជាទិញ #{order_id} របស់អ្នកមិនអាចទទួលយកបានទេ "
        "ហើយត្រូវបានបោះបង់។ សូមទាក់ទងយើងខ្ញុំប្រសិនបើមានសំណួរ។"
    ),
    ("rejected", "English"): (
        "Sorry! Your order #{order_id} could not be accepted and has been cancelled. "
        "Please contact us if you have any questions."
    ),
}

_last_language = {}


def _token():
    return os.environ["TELEGRAM_BOT_TOKEN"]


def _manager_chat_id():
    return os.environ.get("MANAGER_CHAT_ID", "").strip()


def _payment_status_col():
    """Return the column index for payment_status (J = 10)."""
    return 10


def _clean(text):
    return str(text).replace("**", "")


def _money(value):
    try:
        amount = float(value or 0)
    except (TypeError, ValueError):
        amount = 0.0
    if amount.is_integer():
        return f"${int(amount)}"
    return f"${amount:.2f}"


def is_duplicate_update(update):
    update_id = (update or {}).get("update_id")
    if update_id is None:
        return False
    return state_store.remember_update(update_id)


async def _post(method, payload):
    url = f"{TELEGRAM_API}/bot{_token()}/{method}"
    async with httpx.AsyncClient(timeout=20) as client:
        return await client.post(url, json=payload)


async def send_message(chat_id, text, reply_markup=None):
    payload = {"chat_id": chat_id, "text": _clean(text)}
    if reply_markup is not None:
        payload["reply_markup"] = reply_markup
    response = await _post("sendMessage", payload)
    if response.status_code != 200:
        logger.warning("[telegram] sendMessage failed: %s %.300s", response.status_code, response.text)
    return response


async def send_photo(chat_id, photo_url, caption=None):
    payload = {"chat_id": chat_id, "photo_url": photo_url}
    if caption:
        payload["caption"] = _clean(caption)[:1024]
    response = await _post("sendPhoto", payload)
    if response.status_code != 200:
        logger.warning("[telegram] sendPhoto failed: %s %.300s", response.status_code, response.text)
    return response


async def send_mentioned_product_photos(chat_id, text):
    """Send product photos for products whose names appear in the user's text."""
    try:
        ws = get_sheet().worksheet("Products")
        _, rows = _read_table(ws)
        low = str(text or "").lower()
        seen = set()
        for _, rec in rows:
            name = str(rec.get("name", "")).strip()
            if not name:
                continue
            # Match if the full name appears, or any word of the name does.
            name_low = name.lower()
            words = {w for w in name_low.split() if w}
            if name_low not in low and not any(w in low for w in words):
                continue
            pid = _fmt_id(rec.get("product_id", ""))
            if pid in seen:
                continue
            seen.add(pid)
            img = str(rec.get("image_url", "")).strip()
            if not (_is_image_url(img) and img):
                continue
            caption = f"{pid} — {name}" if name else f"{pid}"
            try:
                await send_photo(chat_id, img, caption=caption)
            except Exception as exc:
                logger.warning("[telegram] sendPhoto error: %s: %s", type(exc).__name__, exc)
    except Exception as exc:
        logger.warning("[telegram] product image lookup error: %s: %s", type(exc).__name__, exc)


async def download_telegram_file(file_id):
    token = _token()
    async with httpx.AsyncClient(timeout=30) as client:
        info = await client.get(
            f"{TELEGRAM_API}/bot{token}/getFile",
            params={"file_id": file_id},
        )
        if info.status_code != 200:
            logger.warning("[telegram] getFile failed: %s", info.status_code)
            return None
        file_path = (info.json().get("result") or {}).get("file_path")
        if not file_path:
            logger.warning("[telegram] getFile returned no file_path")
            return None
        file_response = await client.get(f"{TELEGRAM_API}/file/bot{token}/{file_path}")
        if file_response.status_code != 200:
            logger.warning("[telegram] file download failed: %s", file_response.status_code)
            return None
        return file_response.content


async def answer_callback_query(callback_query_id, text="", show_alert=False):
    payload = {
        "callback_query_id": callback_query_id,
        "text": _clean(text)[:200],
        "show_alert": show_alert,
    }
    response = await _post("answerCallbackQuery", payload)
    if response.status_code != 200:
        logger.warning("[telegram] answerCallbackQuery failed: %s %.300s", response.status_code, response.text)
    return response


async def edit_message_text(chat_id, message_id, text, reply_markup=None):
    payload = {
        "chat_id": chat_id,
        "message_id": message_id,
        "text": _clean(text),
    }
    if reply_markup is not None:
        payload["reply_markup"] = reply_markup
    response = await _post("editMessageText", payload)
    if response.status_code != 200 and "message is not modified" not in response.text:
        logger.warning("[telegram] editMessageText failed: %s %.300s", response.status_code, response.text)
    return response


def _has_buttons(message):
    markup = (message or {}).get("reply_markup") or {}
    return bool(markup.get("inline_keyboard"))


def contact_keyboard(language="English"):
    if str(language or "").strip().lower() == "khmer":
        phone_text = "📞 ចែករំលែកលេខទូរស័ព្ទ"
        location_text = "📍 ចែករំលែកទីតាំង (ផែនទី)"
        placeholder = "វាយឈ្មោះ ឬព័ត៌មាន..."
    else:
        phone_text = "📞 Share phone number"
        location_text = "📍 Share location (map)"
        placeholder = "Type your details..."
    return {
        "keyboard": [
            [{"text": phone_text, "request_contact": True}],
            [{"text": location_text, "request_location": True}],
        ],
        "resize_keyboard": True,
        "one_time_keyboard": False,
        "input_field_placeholder": placeholder,
    }


def manager_keyboard(order_id):
    return {
        "inline_keyboard": [[
            {"text": "✅ Confirm", "callback_data": f"confirm:{order_id}"},
            {"text": "❌ Reject", "callback_data": f"reject:{order_id}"},
        ]]
    }


def build_manager_order_text(order):
    order = order or {}
    lines = [f"🛒 New pending order #{order.get('order_id', '')}"]
    customer = order.get("customer") or {}
    name = str(customer.get("name") or "").strip()
    phone = str(customer.get("phone") or "").strip()
    address = str(customer.get("address") or "").strip()
    if name:
        lines.append(f"Customer: {name}")
    if phone:
        lines.append(f"Phone: {phone}")
    if address:
        lines.append(f"Address: {address}")
    customer_id = str(order.get("customer_id") or "").strip()
    if customer_id:
        lines.append(f"Customer ID: {customer_id}")

    items = order.get("items") or (order.get("summary") or {}).get("items") or []
    if items:
        lines.append("Items:")
        for item in items:
            qty = item.get("qty", 1)
            item_name = item.get("name") or f"Product {item.get('product_id', '')}"
            subtotal = item.get("subtotal")
            if subtotal is None:
                try:
                    subtotal = float(item.get("unit_price", 0) or 0) * float(qty or 0)
                except (TypeError, ValueError):
                    subtotal = 0
            lines.append(f"- {item_name} x {qty}: {_money(subtotal)}")

    total = order.get("total")
    if total is None:
        total = (order.get("summary") or {}).get("total")
    lines.append(f"Total: {_money(total)}")
    return "\n".join(lines)


def customer_message(status, language, order_id):
    lang = "Khmer" if str(language or "").strip().lower() == "khmer" else "English"
    template = CUSTOMER_MESSAGES.get((status, lang)) or CUSTOMER_MESSAGES[(status, "English")]
    return template.format(order_id=order_id)


async def notify_manager_new_order(order):
    manager_chat_id = _manager_chat_id()
    if not manager_chat_id:
        logger.warning("[telegram] MANAGER_CHAT_ID is not set; skipping manager notification")
        return None
    order_id = str((order or {}).get("order_id") or "").strip()
    if not order_id:
        return None
    return await send_message(
        manager_chat_id,
        build_manager_order_text(order),
        reply_markup=manager_keyboard(order_id),
    )


async def mark_payment_paid(order_id):
    """Mark an order as paid and notify the customer.

    Delegates to app.payments. Returns the
    payments.mark_order_paid dict, with customer_notified added when the order
    was updated.
    """
    from app import payments

    result = await asyncio.to_thread(payments.mark_order_paid, order_id)
    if result.get("success"):
        result["customer_notified"] = await payments.notify_order_paid(result)
    return result


async def _remove_manager_buttons(chat_id, message_id, text, suffix=""):
    if not message_id:
        return None
    text = _clean(text)
    if suffix and suffix not in text:
        text = f"{text}\n\n{suffix}" if text else suffix
    return await edit_message_text(chat_id, message_id, text, reply_markup={"inline_keyboard": []})


async def handle_callback_query(callback_query):
    callback_query = callback_query or {}
    callback_id = callback_query.get("id")
    data = str(callback_query.get("data") or "").strip()
    message = callback_query.get("message") or {}
    chat = message.get("chat") or {}
    chat_id = chat.get("id")
    message_id = message.get("message_id")

    manager_chat_id = _manager_chat_id()
    if not manager_chat_id or str(chat_id).strip() != manager_chat_id:
        logger.warning("[telegram] unauthorized callback query from chat %s", chat_id)
        if callback_id:
            await answer_callback_query(callback_id, "Not authorized.")
        return

    action, _, order_id = data.partition(":")
    action = action.strip().lower()
    order_id = order_id.strip()
    if action not in ("confirm", "reject") or not order_id:
        if callback_id:
            await answer_callback_query(callback_id, "Invalid action.")
        return

    new_status = "confirmed" if action == "confirm" else "rejected"
    original_text = message.get("text") or ""

    try:
        result = await asyncio.to_thread(update_order_status, order_id, new_status)
    except Exception as exc:
        logger.warning("[telegram] update_order_status error: %s: %s", type(exc).__name__, exc)
        if callback_id:
            await answer_callback_query(callback_id, "Error updating order.", show_alert=True)
        return

    if result.get("success"):
        actual_id = str(result.get("order_id") or order_id)
        status = str(result.get("status") or new_status).lower()
        language = result.get("language") or "English"
        channel = str(result.get("channel") or "").strip().lower()
        customer_chat_id = str(result.get("customer_chat_id") or "").strip()

        customer_notified = None
        if channel == "messenger":
            try:
                from app.messenger import send_order_status_message

                customer_notified = await send_order_status_message(result, status)
            except Exception as exc:
                logger.warning("[telegram] messenger notify error: %s: %s", type(exc).__name__, exc)
                customer_notified = False
        elif channel in ("", "telegram") and customer_chat_id:
            try:
                response = await send_message(
                    customer_chat_id,
                    customer_message(status, language, actual_id),
                )
                customer_notified = response.status_code == 200
            except Exception as exc:
                logger.warning("[telegram] customer message error: %s: %s", type(exc).__name__, exc)
                customer_notified = False

        if customer_notified is True:
            note = "customer notified"
        elif customer_notified is False:
            note = "customer notification failed"
        else:
            note = "customer not notified"

        if status == "confirmed":
            suffix = f"✅ Confirmed — stock deducted; {note}."
            answer = f"Order #{actual_id} confirmed. {note.capitalize()}."
        else:
            suffix = f"❌ Rejected — reserved stock released; {note}."
            answer = f"Order #{actual_id} rejected. {note.capitalize()}."

        await _remove_manager_buttons(chat_id, message_id, original_text, suffix)
        if callback_id:
            await answer_callback_query(callback_id, answer)
        return

    if result.get("already"):
        status = str(result.get("status") or new_status).lower()
        suffix = f"ℹ️ Order already {status}; no stock changes applied."
        if _has_buttons(message):
            await _remove_manager_buttons(chat_id, message_id, original_text, suffix)
        if callback_id:
            await answer_callback_query(callback_id, f"Order #{order_id} is already {status}.")
        return

    status = str(result.get("status") or "").lower()
    error = result.get("error") or "Could not update order."
    if status in ("confirmed", "rejected") and _has_buttons(message):
        await _remove_manager_buttons(
            chat_id,
            message_id,
            original_text,
            f"ℹ️ Order {status}; no stock changes applied.",
        )
    if callback_id:
        await answer_callback_query(callback_id, error, show_alert=True)


def _message_language(message):
    code = str(((message or {}).get("from") or {}).get("language_code") or "").strip().lower()
    return "Khmer" if code.startswith("km") else "English"


def reply_needs_contact_keyboard(reply):
    text = str(reply or "").lower()
    markers = ("phone", "address", "លេខទូរស័ព្ទ", "អាសយដ្ឋាន")
    return any(marker in text for marker in markers)


def detect_handoff_reason(text):
    raw = str(text or "")
    low = raw.lower()
    for keyword in HANDOFF_KEYWORDS_EN:
        if keyword in low:
            return f"keyword: {keyword}"
    for keyword in HANDOFF_KEYWORDS_KM:
        if keyword in raw:
            return f"keyword: {keyword}"
    return ""


def build_out_of_stock_alert_text(event, chat_id, user_text, channel="telegram"):
    event = event or {}
    name = event.get("name") or f"Product {event.get('product_id', '')}"
    product_id = event.get("product_id", "")
    requested = event.get("requested") or 1
    available = event.get("available", 0)
    return "\n".join([
        "⚠️ Out of stock request",
        f"Customer ({channel}:{chat_id}) asked for: {name} ({product_id}) x {requested}",
        f"Available: {available}",
        f"Customer message: {user_text}",
        "Should we restock this item, or tell the customer when it will be available?",
    ])


def _log_manager_alert(alert_type, channel, chat_id, reason, message):
    """Persist a manager alert in the Alerts tab (best effort; never raises)."""
    try:
        from app.alerts import log_alert

        return log_alert(alert_type, channel, chat_id, reason, message)
    except Exception as exc:
        logger.warning("[telegram] alert log error: %s: %s", type(exc).__name__, exc)
        return None


async def notify_manager_out_of_stock(event, chat_id, user_text, channel="telegram"):
    manager_chat_id = _manager_chat_id()
    if not manager_chat_id:
        logger.warning("[telegram] MANAGER_CHAT_ID is not set; skipping out-of-stock alert")
        return None
    event = event or {}
    name = event.get("name") or f"Product {event.get('product_id', '')}"
    reason = (
        f"{name} ({event.get('product_id', '')}) x {event.get('requested') or 1}"
        f" · available {event.get('available', 0)}"
    )
    _log_manager_alert("out_of_stock", channel, chat_id, reason, user_text)
    return await send_message(
        manager_chat_id,
        build_out_of_stock_alert_text(event, chat_id, user_text, channel),
    )


async def notify_manager_handoff(reason, chat_id, user_text, channel="telegram"):
    manager_chat_id = _manager_chat_id()
    if not manager_chat_id:
        logger.warning("[telegram] MANAGER_CHAT_ID is not set; skipping handoff alert")
        return None
    _log_manager_alert("handoff", channel, chat_id, reason or "customer request", user_text)
    text = "\n".join([
        "🙋 Customer needs a human / has a complaint",
        f"Customer ({channel}:{chat_id})",
        f"Reason: {reason or 'customer request'}",
        f"Customer message: {user_text}",
        "Please follow up with the customer. The AI has paused sales for this request.",
    ])
    return await send_message(manager_chat_id, text)


def _throttle_language(chat_id, text, language_override):
    if language_override in ("Khmer", "English"):
        return language_override
    if detect_language(text) == "Khmer":
        return "Khmer"
    return _last_language.get(str(chat_id)) or "English"


async def _process_user_text(chat_id, text, language_override=None, skip_rate_limit=False):
    stripped = str(text or "").strip()
    parts = stripped.split()
    cmd = parts[0].split("@")[0].lower() if parts else ""

    # Per-chat throttle: manager commands are always allowed so the shop owner
    # can confirm/reject/set stock even while a customer chat is being spammed.
    if not skip_rate_limit and cmd not in ("/set_stock", "/mark_paid"):
        decision = rate_limit.check_telegram_message(str(chat_id))
        if not decision.allowed:
            language = _throttle_language(chat_id, text, language_override)
            try:
                await send_message(chat_id, THROTTLE_TEXT[language])
            except Exception as exc:
                logger.warning("[telegram] throttle notice error: %s: %s", type(exc).__name__, exc)
            return

    if cmd in ("/start", "/help"):
        try:
            await send_message(chat_id, WELCOME_TEXT)
        except Exception as exc:
            logger.warning("[telegram] error: %s: %s", type(exc).__name__, exc)
        return

    if cmd == "/id":
        try:
            await send_message(chat_id, f"Your chat ID is: {chat_id}")
        except Exception as exc:
            logger.warning("[telegram] error: %s: %s", type(exc).__name__, exc)
        return

    if cmd == "/products":
        # List all products with details; send product images as photos.
        ws = get_sheet().worksheet("Products")
        _, rows = _read_table(ws)
        lines = ["📋 Product Catalog:"]
        image_products = []
        for _, rec in rows:
            pid = _fmt_id(rec.get("product_id", ""))
            name = str(rec.get("name", "")).strip()
            price = _num(rec.get("price"))
            stock = int(_num(rec.get("stock")))
            reserved = int(_num(rec.get("reserved")))
            available = max(0, stock - reserved)
            category = str(rec.get("category", "")).strip()
            img = str(rec.get("image_url", "")).strip()
            marker = "📷" if (_is_image_url(img) and img) else "📦"
            lines.append(
                f"{marker} {pid}: {name} | តម្លៃ: ${price} | Stock: {available}/{stock} | {category}"
            )
            if _is_image_url(img) and img:
                caption = f"{pid} — {name}" if name else f"{pid}"
                image_products.append((img, caption))
        msg = "\n".join(lines)
        await send_message(chat_id, msg)
        for img, caption in image_products:
            try:
                await send_photo(chat_id, img, caption=caption)
            except Exception as exc:
                logger.warning("[telegram] sendPhoto error: %s: %s", type(exc).__name__, exc)
        return

    if cmd == "/set_stock":
        # Manager-only: /set_stock <product_id or name> <quantity>
        manager_chat_id = _manager_chat_id()
        if not manager_chat_id or str(chat_id).strip() != str(manager_chat_id).strip():
            await send_message(chat_id, "❌ Not authorized. This command is for the manager only.")
            return
        if len(parts) < 3:
            await send_message(
                chat_id,
                "Usage: /set_stock <product_id or name> <quantity>\n"
                "Examples: /set_stock 010 10  or  /set_stock Sandal 10",
            )
            return
        qty_raw = parts[-1].translate(KHMER_DIGITS)
        try:
            qty = int(qty_raw)
            if qty < 0:
                raise ValueError
        except ValueError:
            await send_message(chat_id, f"❌ Quantity must be a non-negative whole number: {parts[-1]}")
            return
        query = " ".join(parts[1:-1]).strip()
        try:
            ws = get_sheet().worksheet("Products")
            headers, rows = _read_table(ws)
            matches = []
            query_low = query.lower()
            for row_number, rec in rows:
                pid = _fmt_id(rec.get("product_id", ""))
                name = str(rec.get("name", "")).strip()
                if (pid == _fmt_id(query)) or (name.lower() == query_low) or (query_low in name.lower()):
                    matches.append((row_number, pid, name, rec))
            if not matches:
                await send_message(chat_id, f"❌ Product not found: {query}")
                return
            if len(matches) > 1:
                listing = "\n".join(f"• {pid}: {name}" for _, pid, name, _ in matches)
                await send_message(
                    chat_id,
                    f"Multiple products match \"{query}\". Use the product ID:\n{listing}",
                )
                return
            row_number, pid, name, rec = matches[0]
            reserved = int(_num(rec.get("reserved")))
            if qty < reserved:
                await send_message(
                    chat_id,
                    f"❌ Cannot set stock below reserved quantity ({reserved}) for {pid} {name}.",
                )
                return
            stock_col = headers.index("stock") + 1
            ws.update_cell(row_number, stock_col, qty)
            await send_message(
                chat_id,
                f"✅ Stock updated: {pid} {name} → stock {qty} (reserved {reserved}, available {qty - reserved})",
            )
        except Exception as exc:
            logger.warning("[telegram] set_stock error: %s: %s", type(exc).__name__, exc)
            await send_message(chat_id, f"❌ Failed to update stock: {type(exc).__name__}")
        return

    if cmd == "/mark_paid":
        # Only the manager can use this command
        manager_chat_id = _manager_chat_id()
        if not manager_chat_id or str(chat_id).strip() != str(manager_chat_id).strip():
            await send_message(chat_id, "❌ Not authorized. This command is for the manager only.")
            return
        # Extract order_id from command: /mark_paid 001
        if len(parts) < 2:
            await send_message(chat_id, "Usage: /mark_paid <order_id>")
            return
        order_id = parts[1].strip()
        try:
            result = await mark_payment_paid(order_id)
        except Exception as exc:
            logger.warning("[telegram] mark_paid error: %s: %s", type(exc).__name__, exc)
            await send_message(chat_id, f"❌ Failed to mark order {order_id} as paid: {type(exc).__name__}")
            return
        actual_id = result.get("order_id") or order_id
        if result.get("success"):
            note = "Customer notified." if result.get("customer_notified") is True else "Customer not notified."
            await send_message(chat_id, f"✅ Order {actual_id} marked as paid. {note}")
        elif result.get("already"):
            await send_message(chat_id, f"ℹ️ Order {actual_id} is already marked as paid.")
        else:
            await send_message(chat_id, f"❌ Failed to mark order {order_id} as paid: {result.get('error', 'unknown error')}")
        return

    language = (
        language_override
        if language_override in ("Khmer", "English")
        else detect_language(text)
    )
    _last_language[str(chat_id)] = language

    handoff_reason = detect_handoff_reason(text)
    if handoff_reason:
        clear_draft(f"telegram:{chat_id}")
        try:
            await send_message(
                chat_id,
                HANDOFF_REPLY[language],
                reply_markup={"remove_keyboard": True},
            )
        except Exception as exc:
            logger.warning("[telegram] error: %s: %s", type(exc).__name__, exc)
        try:
            await notify_manager_handoff(handoff_reason, chat_id, text, "telegram")
        except Exception as exc:
            logger.warning("[telegram] manager alert error: %s: %s", type(exc).__name__, exc)
        return

    created_orders = []
    form_needed = []
    alerts = []
    try:
        reply = await asyncio.to_thread(
            agent_chat,
            text,
            str(chat_id),
            "telegram",
            on_order_created=created_orders.append,
            on_customer_form_needed=lambda: form_needed.append(True),
            language_override=language_override,
            on_manager_alert=alerts.append,
        )
        reply_markup = (
            contact_keyboard(language)
            if form_needed or reply_needs_contact_keyboard(reply)
            else {"remove_keyboard": True}
        )
        await send_message(chat_id, reply, reply_markup=reply_markup)
        await send_mentioned_product_photos(chat_id, text)
    except Exception as exc:
        logger.warning("[telegram] error: %s: %s", type(exc).__name__, exc)
        try:
            await send_message(
                chat_id,
                FALLBACK_TEXT if language == "Khmer" else FALLBACK_TEXT_EN,
            )
        except Exception as send_exc:
            logger.warning("[telegram] fallback send error: %s: %s", type(send_exc).__name__, send_exc)

    for order in created_orders:
        try:
            await notify_manager_new_order(order)
        except Exception as exc:
            logger.warning("[telegram] manager notify error: %s: %s", type(exc).__name__, exc)

    for alert in alerts:
        try:
            if alert.get("type") == "out_of_stock":
                await notify_manager_out_of_stock(alert, chat_id, text, "telegram")
            elif alert.get("type") == "human_handoff":
                await notify_manager_handoff(
                    alert.get("reason") or "customer asked for a human",
                    chat_id,
                    text,
                    "telegram",
                )
        except Exception as exc:
            logger.warning("[telegram] manager alert error: %s: %s", type(exc).__name__, exc)


def _chat_language(chat_id, message):
    lang = _last_language.get(str(chat_id))
    if lang:
        return lang
    return _message_language(message)


def contact_as_text(contact, language):
    contact = contact or {}
    phone = str(contact.get("phone_number") or "").strip()
    if not phone:
        return ""
    if language == "Khmer":
        return f"លេខទូរស័ព្ទរបស់ខ្ញុំគឺ {phone}។"
    return f"My phone number is {phone}."


def location_as_text(location, language, venue=None):
    location = location or {}
    lat = location.get("latitude")
    lon = location.get("longitude")
    if lat is None or lon is None:
        return ""
    link = f"https://maps.google.com/?q={lat},{lon}"
    detail = ""
    if venue:
        title = str(venue.get("title") or "").strip()
        address = str(venue.get("address") or "").strip()
        detail = ", ".join(part for part in (title, address) if part)
    if language == "Khmer":
        if detail:
            return f"អាសយដ្ឋានសម្រាប់ដឹកជញ្ជូនរបស់ខ្ញុំគឺ៖ {detail} ({link})"
        return f"អាសយដ្ឋានសម្រាប់ដឹកជញ្ជូនរបស់ខ្ញុំនៅទីនេះ៖ {link}"
    if detail:
        return f"My delivery address is: {detail} ({link})"
    return f"My delivery address is here: {link}"


async def handle_contact_message(chat_id, message, contact):
    language = _chat_language(chat_id, message)
    text = contact_as_text(contact, language)
    if not text:
        return
    await _process_user_text(chat_id, text, language_override=language)


async def handle_location_message(chat_id, message, location, venue=None):
    language = _chat_language(chat_id, message)
    text = location_as_text(location, language, venue)
    if not text:
        return
    await _process_user_text(chat_id, text, language_override=language)


async def handle_voice_message(chat_id, message, voice):
    language = _message_language(message)
    file_id = str((voice or {}).get("file_id") or "").strip()
    if not file_id:
        return

    # Throttle before downloading/transcribing so voice spam cannot burn Gemini
    # quota. The transcribed text is then passed through without a second count.
    decision = rate_limit.check_telegram_message(str(chat_id))
    if not decision.allowed:
        await send_message(chat_id, THROTTLE_TEXT[language])
        return

    try:
        audio_bytes = await download_telegram_file(file_id)
    except Exception as exc:
        logger.warning("[telegram] voice download error: %s: %s", type(exc).__name__, exc)
        audio_bytes = None

    if not audio_bytes:
        await send_message(chat_id, VOICE_ERROR_TEXT[language])
        return

    mime_type = str((voice or {}).get("mime_type") or "audio/ogg").strip() or "audio/ogg"
    try:
        transcript = await asyncio.to_thread(transcribe_audio, audio_bytes, mime_type)
    except Exception as exc:
        logger.warning("[telegram] transcription error: %s: %s", type(exc).__name__, exc)
        await send_message(chat_id, VOICE_ERROR_TEXT[language])
        return

    transcript = str(transcript or "").strip()
    if not transcript:
        await send_message(chat_id, VOICE_EMPTY_TEXT[language])
        return

    logger.info("[telegram] voice transcribed, chars: %d", len(transcript))
    await _process_user_text(chat_id, transcript, skip_rate_limit=True)


async def handle_update(update):
    if await asyncio.to_thread(is_duplicate_update, update):
        return

    callback_query = update.get("callback_query")
    if callback_query:
        await handle_callback_query(callback_query)
        return

    message = update.get("message") or {}
    chat = message.get("chat") or {}
    chat_id = chat.get("id")
    if not chat_id:
        return

    text = (message.get("text") or "").strip()
    voice = message.get("voice") or message.get("audio")
    if voice and not text:
        try:
            await handle_voice_message(chat_id, message, voice)
        except Exception as exc:
            logger.warning("[telegram] voice error: %s: %s", type(exc).__name__, exc)
        return

    contact = message.get("contact")
    if contact and not text:
        try:
            await handle_contact_message(chat_id, message, contact)
        except Exception as exc:
            logger.warning("[telegram] contact error: %s: %s", type(exc).__name__, exc)
        return

    venue = message.get("venue")
    location = message.get("location") or (venue or {}).get("location")
    if location and not text:
        try:
            await handle_location_message(chat_id, message, location, venue)
        except Exception as exc:
            logger.warning("[telegram] location error: %s: %s", type(exc).__name__, exc)
        return

    if not text:
        return
    await _process_user_text(chat_id, text)
