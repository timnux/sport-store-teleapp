import json
import logging
import re
import threading
import uuid
from contextvars import ContextVar
from typing import TypedDict

from app import state_store
from app.tools import KHMER_DIGITS, _fmt_id, check_stock, create_order

logger = logging.getLogger(__name__)

DRAFT_PREFIX = "order_draft:"

CURRENT_CONTEXT = ContextVar("current_context", default=None)

_DRAFTS = {}
_DRAFTS_LOCK = threading.Lock()


def _draft_key(conversation_id):
    return f"{DRAFT_PREFIX}{conversation_id}"


def _load_draft_locked(conversation_id):
    draft = _DRAFTS.get(conversation_id)
    if draft is not None:
        return draft
    persisted = state_store.get_json(_draft_key(conversation_id))
    if isinstance(persisted, dict):
        _DRAFTS[conversation_id] = persisted
        return persisted
    return None


def _save_draft_locked(conversation_id, draft):
    _DRAFTS[conversation_id] = draft
    state_store.set_json(_draft_key(conversation_id), draft)


def _delete_draft_locked(conversation_id):
    _DRAFTS.pop(conversation_id, None)
    state_store.delete_state(_draft_key(conversation_id))

_NEGATIVE_RE = re.compile(
    r"\b(no|nope|not|cancel|stop|don'?t|do not|wrong)\b|មិន|កុំ|ទេ|បោះបង់|ខុស",
    re.IGNORECASE,
)
_POSITIVE_RE = re.compile(
    r"\b(yes|yeah|yep|ok|okay|sure|confirm|confirmed|correct|agree|agreed|"
    r"go ahead|proceed)\b|"
    r"បាទ|ចាស|យល់ព្រម|បញ្ជាក់|អូខេ",
    re.IGNORECASE,
)


class OrderItem(TypedDict):
    product_id: str
    qty: int


def is_affirmative(text):
    text = str(text or "").strip()
    if not text:
        return False
    if _NEGATIVE_RE.search(text):
        return False
    return bool(_POSITIVE_RE.search(text))


def _detect_language(text):
    for ch in str(text or ""):
        if "\u1780" <= ch <= "\u17ff":
            return "Khmer"
    return "English"


def prepare_order(
    customer_name: str,
    phone: str,
    address: str,
    items: list[OrderItem],
) -> dict:
    """Validate items and stock, calculate the total, and save an order draft for customer confirmation.
    Does NOT reserve stock or create an order yet.
    Call this after collecting the customer's name, phone, address, and items.
    Show the returned summary (items, quantity, unit price, total) to the customer and ask them to confirm.
    Only after the customer explicitly says yes, call confirm_order with the returned draft_id.
    """
    ctx = CURRENT_CONTEXT.get() or {}
    conversation_id = ctx.get("conversation_id")
    if not conversation_id:
        return {"success": False, "error": "No conversation context"}

    name = str(customer_name or "").strip()
    phone_text = (
        str(phone or "").strip().translate(KHMER_DIGITS).replace(" ", "").replace("-", "")
    )
    addr = str(address or "").strip()

    missing = []
    if not name:
        missing.append("customer_name")
    if not phone_text:
        missing.append("phone")
    if not addr:
        missing.append("address")
    if not items:
        missing.append("items")
    if missing:
        ctx["needs_customer_form"] = True
        return {
            "success": False,
            "error": "Missing required information: "
            + ", ".join(missing)
            + ". Ask the customer for it first.",
        }

    grouped = {}
    for item in items:
        pid = _fmt_id(item.get("product_id", ""))
        try:
            qty = int(item.get("qty", 0))
        except (TypeError, ValueError):
            qty = 0
        if not pid or qty <= 0:
            return {"success": False, "error": "Each item needs a product_id and qty >= 1."}
        grouped[pid] = grouped.get(pid, 0) + qty

    lines = []
    total = 0.0
    for pid, qty in grouped.items():
        stock_info = check_stock(pid, qty)
        if stock_info.get("error"):
            return {"success": False, "error": stock_info["error"]}
        if not stock_info.get("enough"):
            return {
                "success": False,
                "error": f"Not enough stock for {stock_info['name']}",
                "product_id": stock_info["product_id"],
                "requested": qty,
                "available": stock_info.get("available", 0),
            }
        unit_price = float(stock_info["price"])
        subtotal = round(unit_price * qty, 2)
        total = round(total + subtotal, 2)
        lines.append(
            {
                "product_id": stock_info["product_id"],
                "name": stock_info["name"],
                "qty": qty,
                "unit_price": unit_price,
                "subtotal": subtotal,
            }
        )

    customer = {
        "name": name,
        "phone": phone_text,
        "address": addr,
        "channel": ctx.get("channel", ""),
        "chat_id": str(ctx.get("user_id", "")).strip(),
        "language": ctx.get("language") or _detect_language(ctx.get("user_text", "")),
    }
    signature = json.dumps(
        [
            customer["name"],
            customer["phone"],
            customer["address"],
            [[item["product_id"], item["qty"]] for item in lines],
        ],
        ensure_ascii=False,
        separators=(",", ":"),
    )

    with _DRAFTS_LOCK:
        existing = _load_draft_locked(conversation_id)
        if (
            existing
            and existing.get("status") == "pending_confirmation"
            and existing.get("signature") == signature
        ):
            draft = existing
        else:
            draft = {
                "draft_id": "D-" + uuid.uuid4().hex[:8].upper(),
                "customer": customer,
                "items": lines,
                "total": total,
                "status": "pending_confirmation",
                "prepared_turn": ctx.get("turn_id"),
                "signature": signature,
            }
            _save_draft_locked(conversation_id, draft)

    return {
        "success": True,
        "draft_id": draft["draft_id"],
        "customer": draft["customer"],
        "items": draft["items"],
        "total": draft["total"],
        "status": "awaiting_confirmation",
        "note": (
            "Show this summary to the customer and ask them to confirm. "
            "Do not call confirm_order until the customer explicitly says yes. "
            "On the customer's next message you can call confirm_order with no "
            "arguments; do not call prepare_order again while they are confirming."
        ),
    }


def confirm_order(draft_id: str = "") -> dict:
    """Create the pending order from the prepared draft AFTER the customer explicitly confirmed.
    draft_id is optional: if omitted, the current draft for this conversation is used.
    Reserves stock and saves the order with status pending.
    Never call this before the customer says yes, and never in the same turn as prepare_order.
    If the same draft was already confirmed, returns the existing order without creating a duplicate.
    """
    ctx = CURRENT_CONTEXT.get() or {}
    conversation_id = ctx.get("conversation_id")
    if not conversation_id:
        return {"success": False, "error": "No conversation context"}

    if not is_affirmative(ctx.get("user_text", "")):
        return {
            "success": False,
            "error": (
                "The customer has not confirmed yet. Show the order summary "
                "and ask the customer to confirm first."
            ),
        }

    with _DRAFTS_LOCK:
        draft = _load_draft_locked(conversation_id)
        if not draft:
            return {
                "success": False,
                "error": (
                    "No order draft found. Call prepare_order first, show the "
                    "summary, and ask the customer to confirm."
                ),
            }
        requested_draft = str(draft_id or "").strip()
        if requested_draft and draft["draft_id"] != requested_draft:
            return {"success": False, "error": "draft_id does not match the current order draft."}
        if draft["status"] != "confirmed" and ctx.get("turn_id") == draft.get("prepared_turn"):
            return {
                "success": False,
                "error": (
                    "Show the order summary to the customer and wait for their next "
                    "message confirming before calling confirm_order."
                ),
            }
        if draft["status"] == "confirmed":
            return {"success": True, "already_confirmed": True, **draft["order"]}
        if draft["status"] == "confirming":
            return {"success": False, "error": "This order is already being processed."}
        draft["status"] = "confirming"
        _save_draft_locked(conversation_id, draft)
        customer = dict(draft["customer"])
        items = [dict(i) for i in draft["items"]]

    try:
        result = create_order(customer, items)
    except Exception:
        with _DRAFTS_LOCK:
            if _DRAFTS.get(conversation_id) is draft:
                draft["status"] = "pending_confirmation"
                draft["last_error"] = {
                    "success": False,
                    "error": "Order creation failed before completion.",
                }
                _save_draft_locked(conversation_id, draft)
        raise

    with _DRAFTS_LOCK:
        if _DRAFTS.get(conversation_id) is draft:
            if result.get("success"):
                draft["status"] = "confirmed"
                draft["order"] = result
                draft.pop("last_error", None)
            else:
                draft["status"] = "pending_confirmation"
                draft["last_error"] = result
            _save_draft_locked(conversation_id, draft)

    if result.get("success"):
        result = {
            **result,
            "summary": {"items": draft["items"], "total": draft["total"]},
        }
        callback = ctx.get("on_order_created")
        if callback:
            try:
                callback({
                    **result,
                    "customer": {
                        "name": customer.get("name", ""),
                        "phone": customer.get("phone", ""),
                        "address": customer.get("address", ""),
                    },
                })
            except Exception as exc:
                logger.warning("[order_flow] on_order_created error: %s: %s", type(exc).__name__, exc)
    return result


def clear_draft(conversation_id):
    if not conversation_id:
        return
    with _DRAFTS_LOCK:
        _delete_draft_locked(conversation_id)


def request_human_handoff(reason: str = "") -> dict:
    """Forward the conversation to a human manager when the customer asks to speak to a
    human/owner/staff or has a complaint. Call this when human help is needed, then stop
    the sales flow and tell the customer politely that a staff member will follow up soon.
    """
    ctx = CURRENT_CONTEXT.get() or {}
    conversation_id = ctx.get("conversation_id")
    if conversation_id:
        with _DRAFTS_LOCK:
            _delete_draft_locked(conversation_id)
    ctx["handoff_requested"] = {"reason": str(reason or "").strip()}
    return {
        "success": True,
        "message": (
            "The request has been forwarded to the shop manager. Tell the customer "
            "politely in their language that a staff member will contact them shortly. "
            "Do not continue sales or order steps."
        ),
    }


def clear_drafts():
    with _DRAFTS_LOCK:
        _DRAFTS.clear()
        state_store.delete_prefix(DRAFT_PREFIX)
