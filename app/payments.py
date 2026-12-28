"""Order payment helpers (mark paid + customer notification)."""
import logging

from app.sheets import get_sheet
from app.tools import LOCK, _fmt_id, _read_table, _recipient

logger = logging.getLogger(__name__)

PAID_MESSAGES = {
    "Khmer": (
        "✅ ការបង់ប្រាក់សម្រាប់ការបញ្ជាទិញ #{order_id} របស់អ្នកត្រូវបានបញ្ជាក់រួចរាល់។ "
        "សូមអរគុណដែលបានទិញទំនិញពីយើងខ្ញុំ!"
    ),
    "English": (
        "✅ Payment for your order #{order_id} has been confirmed. "
        "Thank you for shopping with us!"
    ),
}


def paid_message(language, order_id):
    lang = "Khmer" if str(language or "").strip().lower() == "khmer" else "English"
    return PAID_MESSAGES[lang].format(order_id=order_id)


def _find_order(ows, order_id):
    headers, rows = _read_table(ows)
    wanted = _fmt_id(order_id)
    for row_number, rec in rows:
        if _fmt_id(rec.get("order_id", "")) == wanted:
            return headers, row_number, rec
    return headers, None, None


def _payment_col(ows, headers):
    for index, header in enumerate(headers):
        if header == "payment_status":
            return index + 1
    # Use the first free header slot (J = column 10 on the standard Orders tab).
    col_index = len(headers) + 1
    for index, header in enumerate(headers):
        if not str(header).strip():
            col_index = index + 1
            break
    ows.update_cell(1, col_index, "payment_status")
    return col_index


def mark_order_paid(order_id):
    """Mark an order's payment_status as 'paid'.

    Idempotent: a second call for the same order returns already=True and does
    not change the sheet again. Rejected orders cannot be marked paid.
    """
    with LOCK:
        sheet = get_sheet()
        ows = sheet.worksheet("Orders")
        headers, row_number, rec = _find_order(ows, order_id)
        if rec is None:
            return {"success": False, "error": f"Order '{order_id}' not found"}
        actual_id = str(rec.get("order_id", "")).strip() or _fmt_id(order_id)
        base = {"order_id": actual_id, **_recipient(rec)}
        current_payment = str(rec.get("payment_status", "")).strip().lower()
        if current_payment == "paid":
            return {
                "success": False,
                "already": True,
                "payment_status": "paid",
                "error": "Order is already marked as paid",
                **base,
            }
        status = str(rec.get("status", "")).strip().lower() or "pending"
        if status == "rejected":
            return {
                "success": False,
                "status": status,
                "error": "Cannot mark a rejected order as paid",
                **base,
            }
        col_index = _payment_col(ows, headers)
        ows.update_cell(row_number, col_index, "paid")
        return {
            "success": True,
            "already": False,
            "payment_status": "paid",
            "status": status,
            **base,
        }


async def notify_order_paid(result):
    """Tell the customer their payment was confirmed.

    Returns True/False when a notification was attempted, None when the order
    has no reachable chat (e.g. web checkout).
    """
    result = result or {}
    order_id = str(result.get("order_id") or "").strip()
    if not order_id:
        return None
    channel = str(result.get("channel") or "").strip().lower()
    chat_id = str(result.get("customer_chat_id") or "").strip()
    language = result.get("language") or "English"
    text = paid_message(language, order_id)
    try:
        if channel == "messenger":
            if not chat_id:
                return None
            from app import messenger

            response = await messenger.send_messenger_text(chat_id, text)
            return bool(response is not None and response.status_code == 200)
        if channel in ("", "telegram") and chat_id:
            from app import telegram_bot

            response = await telegram_bot.send_message(chat_id, text)
            return bool(response is not None and getattr(response, "status_code", 0) == 200)
    except Exception as exc:
        logger.warning("[payments] customer notify error: %s: %s", type(exc).__name__, exc)
        return False
    return None
