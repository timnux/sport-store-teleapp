"""Customer-facing Shop Mini App API (served at /api/shop).

Every endpoint requires a valid Telegram Mini App ``X-Telegram-Init-Data``
header. Any Telegram user is allowed here. The verified
Telegram user id scopes everything: order history only includes orders whose
``customer_chat_id`` equals that id, and new orders always take their
``customer_chat_id`` from the verified initData (never from the request body).
"""
import asyncio
import json
import logging

from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException

from app import rate_limit
from app.sheets import get_sheet
from app.telegram_auth import InitDataError, verify_init_data
from app.telegram_bot import notify_manager_new_order
from app.tools import _fmt_id, _num, _read_table
from app.web_orders import OrderIn, WebOrderError, place_shop_order

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/shop", tags=["shop"])


def get_current_customer(
    x_telegram_init_data: str = Header(default="", alias="X-Telegram-Init-Data"),
):
    """FastAPI dependency: verify initData and return the Telegram user."""
    if not str(x_telegram_init_data or "").strip():
        raise HTTPException(status_code=401, detail="Missing Telegram init data")
    try:
        data = verify_init_data(x_telegram_init_data)
    except InitDataError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    return data["user"]


def _user_view(user):
    user = user or {}
    return {
        "id": user.get("id"),
        "first_name": str(user.get("first_name") or "").strip(),
        "last_name": str(user.get("last_name") or "").strip(),
        "username": str(user.get("username") or "").strip(),
        "language_code": str(user.get("language_code") or "").strip(),
    }


def _order_items(raw):
    if isinstance(raw, list):
        return raw
    try:
        items = json.loads(raw or "[]")
    except (TypeError, ValueError):
        return []
    return items if isinstance(items, list) else []


def _customers_map(sheet):
    try:
        _headers, rows = _read_table(sheet.worksheet("Customers"))
    except Exception:
        return {}
    customers = {}
    for _, rec in rows:
        cid = _fmt_id(rec.get("customer_id", ""))
        if cid:
            customers[cid] = rec
    return customers


def _orders_for_user(sheet, user_id, customers=None):
    """Return this Telegram user's orders (matched only by customer_chat_id)."""
    uid = str(user_id or "").strip()
    if not uid:
        return []
    if customers is None:
        customers = _customers_map(sheet)
    _headers, rows = _read_table(sheet.worksheet("Orders"))
    orders = []
    for _, rec in rows:
        oid = _fmt_id(rec.get("order_id", ""))
        if not oid:
            continue
        if str(rec.get("customer_chat_id", "")).strip() != uid:
            continue
        customer_id = _fmt_id(rec.get("customer_id", ""))
        customer = customers.get(customer_id) or {}
        orders.append({
            "order_id": oid,
            "customer_id": customer_id,
            "customer": {
                "name": str(customer.get("name", "")).strip(),
                "phone": str(customer.get("phone", "")).strip(),
                "address": str(customer.get("address", "")).strip(),
            },
            "items": _order_items(rec.get("items")),
            "total": round(_num(rec.get("total")), 2),
            "status": str(rec.get("status", "")).strip().lower() or "pending",
            "payment_status": str(rec.get("payment_status", "")).strip().lower() or "unpaid",
            "created_at": str(rec.get("created_at", "")).strip(),
            "channel": str(rec.get("channel", "")).strip() or "telegram",
        })
    orders.sort(key=lambda o: (o["created_at"], o["order_id"]), reverse=True)
    return orders


async def _notify_manager(order):
    try:
        await notify_manager_new_order(order)
    except Exception as exc:
        logger.warning("[shop] manager notify error: %s: %s", type(exc).__name__, exc)


@router.get("/session")
def shop_session(user=Depends(get_current_customer)):
    """Verify the caller's initData and return profile + checkout prefill."""
    sheet = get_sheet()
    customers = _customers_map(sheet)
    orders = _orders_for_user(sheet, user.get("id"), customers)
    telegram_name = " ".join(
        part
        for part in (
            str(user.get("first_name") or "").strip(),
            str(user.get("last_name") or "").strip(),
        )
        if part
    )
    latest = orders[0]["customer"] if orders else {}
    return {
        "user": _user_view(user),
        "profile": {
            "name": latest.get("name") or telegram_name,
            "phone": latest.get("phone") or "",
            "address": latest.get("address") or "",
        },
        "orders_count": len(orders),
    }


@router.get("/orders")
def shop_orders(user=Depends(get_current_customer)):
    """Order history for the verified Telegram user only."""
    sheet = get_sheet()
    orders = _orders_for_user(sheet, user.get("id"))
    return {"orders": orders, "count": len(orders)}


@router.post("/orders")
async def shop_create_order(
    payload: OrderIn,
    background_tasks: BackgroundTasks,
    user=Depends(get_current_customer),
):
    """Place an order as the verified Telegram user (chat id comes from initData)."""
    decision = rate_limit.check_shop_order(user.get("id"))
    if not decision.allowed:
        is_khmer = str(user.get("language_code") or "").strip().lower().startswith("km")
        detail = (
            "អ្នកបានធ្វើសំណើច្រើនពេក។ សូមរង់ចាំបន្តិច ហើយព្យាយាមម្តងទៀត។"
            if is_khmer
            else "Too many order attempts. Please wait and try again."
        )
        raise HTTPException(
            status_code=429,
            detail=detail,
            headers={"Retry-After": str(decision.retry_after)},
        )
    try:
        order = await asyncio.to_thread(place_shop_order, user, payload)
    except WebOrderError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    background_tasks.add_task(_notify_manager, order)
    return {
        "ok": True,
        "order": {
            "order_id": order["order_id"],
            "items": order["items"],
            "total": order["total"],
            "status": order["status"],
            "payment_status": "unpaid",
        },
    }
