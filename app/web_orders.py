from pydantic import BaseModel, Field

from app.sheets import get_sheet
from app.tools import KHMER_DIGITS, _fmt_id, _read_table, create_order

MAX_QTY = 99


class WebOrderError(Exception):
    def __init__(self, message, status_code=400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


class OrderItemIn(BaseModel):
    product_id: str = Field(min_length=1, max_length=32)
    qty: int = Field(default=1, ge=1, le=MAX_QTY)


class OrderIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    phone: str = Field(min_length=1, max_length=40)
    address: str = Field(min_length=1, max_length=400)
    items: list[OrderItemIn] = Field(min_length=1, max_length=50)


def _clean(value, limit):
    return " ".join(str(value or "").split())[:limit]


def _phone_number(value):
    text = _clean(value, 40).translate(KHMER_DIGITS)
    for sep in (" ", "-", ".", "(", ")"):
        text = text.replace(sep, "")
    digits = text[1:] if text.startswith("+") else text
    if not digits.isdigit() or not (6 <= len(digits) <= 15):
        raise WebOrderError("Please enter a valid phone number.")
    return ("+" if text.startswith("+") else "") + digits


def _place_order(data: OrderIn, *, channel, chat_id, language) -> dict:
    """Shared checkout validation + create_order call for web and Mini App orders."""
    name = _clean(data.name, 120)
    address = _clean(data.address, 400)
    if not name:
        raise WebOrderError("Please enter your name.")
    if not address:
        raise WebOrderError("Please enter your delivery address.")
    phone = _phone_number(data.phone)

    grouped = {}
    for item in data.items:
        pid = _fmt_id(item.product_id)
        grouped[pid] = grouped.get(pid, 0) + int(item.qty)
    items = [{"product_id": pid, "qty": qty} for pid, qty in grouped.items()]

    customer = {
        "name": name,
        "phone": phone,
        "address": address,
        "channel": channel,
        "chat_id": chat_id,
        "language": language,
    }
    result = create_order(customer, items)
    if not result.get("success"):
        raise WebOrderError(
            result.get("error") or "Could not create the order.",
            status_code=409,
        )

    return {
        "success": True,
        "order_id": result["order_id"],
        "customer_id": result.get("customer_id", ""),
        "items": result.get("items", []),
        "total": result.get("total", 0),
        "status": result.get("status", "pending"),
        "channel": channel,
        "customer_chat_id": str(chat_id or ""),
        "language": language,
        "customer": {"name": name, "phone": phone, "address": address},
    }


def place_web_order(data: OrderIn) -> dict:
    """Validate a web checkout and create the order through the shared create_order tool."""
    return _place_order(data, channel="web", chat_id="", language="English")


def place_shop_order(user, data: OrderIn) -> dict:
    """Create an order for a verified Shop Mini App user.

    The verified Telegram user id is stored as the order's customer_chat_id
    (used for order history and Telegram status notifications); it is never
    read from the request body.
    """
    user = user or {}
    chat_id = str(user.get("id") or "").strip()
    if not chat_id:
        raise WebOrderError("Missing Telegram user.", status_code=401)
    language = (
        "Khmer"
        if str(user.get("language_code") or "").strip().lower().startswith("km")
        else "English"
    )
    return _place_order(data, channel="telegram", chat_id=chat_id, language=language)


def get_order_status(order_id):
    ws = get_sheet().worksheet("Orders")
    _headers, rows = _read_table(ws)
    wanted = _fmt_id(order_id)
    for _, rec in rows:
        if _fmt_id(rec.get("order_id", "")) == wanted:
            return {
                "order_id": str(rec.get("order_id", "")).strip(),
                "status": str(rec.get("status", "")).strip().lower() or "pending",
            }
    return None
