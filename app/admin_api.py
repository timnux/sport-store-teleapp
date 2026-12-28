"""Manager-only Admin Dashboard API (served at /api/admin).

Every endpoint requires the Telegram Mini App ``X-Telegram-Init-Data`` header.
The initData HMAC must be valid and the Telegram user id must equal
MANAGER_CHAT_ID.
"""
import asyncio
import json
import os
from datetime import datetime, timezone
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from pydantic import BaseModel, Field, field_validator

from app import payments, storage
from app.alerts import list_alerts, resolve_alert
from app.sheets import get_sheet
from app.telegram_auth import InitDataError, verify_init_data
from app.tools import (
    LOCK,
    _fmt_id,
    _num,
    _product,
    _read_table,
    update_order_status,
)

router = APIRouter(prefix="/api/admin", tags=["admin"])

LOW_STOCK_THRESHOLD = 3


def _now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def get_current_manager(
    x_telegram_init_data: str = Header(default="", alias="X-Telegram-Init-Data"),
):
    """FastAPI dependency: verify initData and require MANAGER_CHAT_ID."""
    if not str(x_telegram_init_data or "").strip():
        raise HTTPException(status_code=401, detail="Missing Telegram init data")
    try:
        data = verify_init_data(x_telegram_init_data)
    except InitDataError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    manager_id = os.environ.get("MANAGER_CHAT_ID", "").strip()
    if not manager_id:
        raise HTTPException(status_code=403, detail="Manager access is not configured")
    user = data["user"]
    if str(user.get("id", "")).strip() != manager_id:
        raise HTTPException(status_code=403, detail="Manager access only")
    return user


# ---------------------------------------------------------------------------
# Sheet read helpers
# ---------------------------------------------------------------------------

def _order_items(raw):
    if isinstance(raw, list):
        return raw
    try:
        items = json.loads(raw or "[]")
    except (TypeError, ValueError):
        return []
    return items if isinstance(items, list) else []


def _customers_list(sheet):
    _headers, rows = _read_table(sheet.worksheet("Customers"))
    customers = []
    for _, rec in rows:
        cid = _fmt_id(rec.get("customer_id", ""))
        if not cid:
            continue
        customers.append({
            "customer_id": cid,
            "name": str(rec.get("name", "")).strip(),
            "phone": str(rec.get("phone", "")).strip(),
            "address": str(rec.get("address", "")).strip(),
            "channel": str(rec.get("channel", "")).strip(),
            "created_at": str(rec.get("created_at", "")).strip(),
        })
    return customers


def _clean_order(rec, customers):
    oid = _fmt_id(rec.get("order_id", ""))
    customer_id = _fmt_id(rec.get("customer_id", ""))
    customer = customers.get(customer_id) or {}
    return {
        "order_id": oid,
        "customer_id": customer_id,
        "customer": {
            "name": customer.get("name", ""),
            "phone": customer.get("phone", ""),
            "address": customer.get("address", ""),
        },
        "items": _order_items(rec.get("items")),
        "total": round(_num(rec.get("total")), 2),
        "status": str(rec.get("status", "")).strip().lower() or "pending",
        "payment_status": str(rec.get("payment_status", "")).strip().lower() or "unpaid",
        "created_at": str(rec.get("created_at", "")).strip(),
        "channel": str(rec.get("channel", "")).strip() or "telegram",
        "language": str(rec.get("language", "")).strip() or "English",
    }


def _orders_list(sheet, customers=None):
    if customers is None:
        customers = {c["customer_id"]: c for c in _customers_list(sheet)}
    _headers, rows = _read_table(sheet.worksheet("Orders"))
    orders = [
        _clean_order(rec, customers)
        for _, rec in rows
        if str(rec.get("order_id", "")).strip()
    ]
    orders.sort(key=lambda o: (o["created_at"], o["order_id"]), reverse=True)
    return orders


def _product_view(rec):
    product = _product(rec)
    product["available"] = max(0, product["stock"] - product["reserved"])
    product["low_stock"] = product["available"] <= LOW_STOCK_THRESHOLD
    product["out_of_stock"] = product["available"] <= 0
    return product


def _products_list(sheet):
    _headers, rows = _read_table(sheet.worksheet("Products"))
    products = []
    for _, rec in rows:
        if not str(rec.get("product_id", "")).strip():
            continue
        products.append(_product_view(rec))
    products.sort(key=lambda p: p["product_id"])
    return products


# ---------------------------------------------------------------------------
# Customer notifications for admin order actions
# ---------------------------------------------------------------------------

async def _notify_customer_status(result, status):
    result = result or {}
    order_id = str(result.get("order_id") or "").strip()
    if not order_id:
        return None
    language = result.get("language") or "English"
    channel = str(result.get("channel") or "").strip().lower()
    chat_id = str(result.get("customer_chat_id") or "").strip()
    try:
        if channel == "messenger":
            if not chat_id:
                return None
            from app import messenger

            return await messenger.send_order_status_message(result, status)
        if channel in ("", "telegram") and chat_id:
            from app import telegram_bot

            response = await telegram_bot.send_message(
                chat_id, telegram_bot.customer_message(status, language, order_id)
            )
            return bool(
                response is not None and getattr(response, "status_code", 0) == 200
            )
    except Exception as exc:
        print("[admin] customer notify error:", type(exc).__name__, exc)
        return False
    return None


def _notified_note(notified):
    if notified is True:
        return "Customer notified."
    if notified is False:
        return "Customer notification failed."
    return "Customer not notified."


async def _change_order_status(order_id, new_status):
    try:
        result = await asyncio.to_thread(update_order_status, order_id, new_status)
    except Exception as exc:
        print("[admin] update_order_status error:", type(exc).__name__, exc)
        raise HTTPException(status_code=500, detail="Could not update order") from exc

    actual_id = str(result.get("order_id") or _fmt_id(order_id))
    if result.get("success"):
        notified = await _notify_customer_status(result, new_status)
        return {
            "ok": True,
            "already": False,
            "order_id": actual_id,
            "status": new_status,
            "customer_notified": notified,
            "message": f"Order #{actual_id} {new_status}. {_notified_note(notified)}",
        }
    if result.get("already"):
        status_now = str(result.get("status") or new_status).strip().lower()
        return {
            "ok": True,
            "already": True,
            "order_id": actual_id,
            "status": status_now,
            "customer_notified": False,
            "message": f"Order #{actual_id} is already {status_now}.",
        }
    error = str(result.get("error") or "Could not update order.")
    if "not found" in error.lower():
        raise HTTPException(status_code=404, detail=error)
    raise HTTPException(status_code=409, detail=error)


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@router.get("/me")
def admin_me(user=Depends(get_current_manager)):
    return {
        "user": {
            "id": user.get("id"),
            "first_name": user.get("first_name") or "",
            "last_name": user.get("last_name") or "",
            "username": user.get("username") or "",
            "language_code": user.get("language_code") or "",
        },
        "is_manager": True,
    }


@router.get("/dashboard")
def admin_dashboard(_manager=Depends(get_current_manager)):
    sheet = get_sheet()
    customers = _customers_list(sheet)
    customers_map = {c["customer_id"]: c for c in customers}
    orders = _orders_list(sheet, customers_map)
    products = _products_list(sheet)
    open_alerts = list_alerts("open")
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    counts = {"pending": 0, "confirmed": 0, "rejected": 0}
    revenue = 0.0
    paid_revenue = 0.0
    paid_orders = 0
    unpaid_confirmed = 0
    today_orders = 0
    today_revenue = 0.0
    for order in orders:
        status = order["status"]
        if status in counts:
            counts[status] += 1
        is_today = order["created_at"][:10] == today
        if is_today:
            today_orders += 1
        if status == "confirmed":
            revenue = round(revenue + order["total"], 2)
            if is_today:
                today_revenue = round(today_revenue + order["total"], 2)
        if order["payment_status"] == "paid":
            paid_orders += 1
            paid_revenue = round(paid_revenue + order["total"], 2)
        elif status == "confirmed":
            unpaid_confirmed += 1

    low_all = sorted(
        [p for p in products if p["low_stock"]],
        key=lambda p: (p["available"], p["product_id"]),
    )
    out_count = sum(1 for p in products if p["out_of_stock"])

    stats = {
        "orders_total": len(orders),
        "pending_orders": counts["pending"],
        "confirmed_orders": counts["confirmed"],
        "rejected_orders": counts["rejected"],
        "paid_orders": paid_orders,
        "unpaid_confirmed_orders": unpaid_confirmed,
        "today_orders": today_orders,
        "today_revenue": today_revenue,
        "revenue": revenue,
        "paid_revenue": paid_revenue,
        "products_total": len(products),
        "low_stock_count": len(low_all),
        "out_of_stock_count": out_count,
        "customers_total": len(customers),
        "open_alerts": len(open_alerts),
    }
    return {
        "stats": stats,
        "recent_orders": orders[:5],
        "low_stock": low_all[:10],
        "recent_alerts": open_alerts[:5],
        "low_stock_threshold": LOW_STOCK_THRESHOLD,
        "generated_at": _now_iso(),
    }


@router.get("/orders")
def admin_orders(
    status: str = Query(default="all"),
    payment_status: str = Query(default="all"),
    q: str = Query(default=""),
    _manager=Depends(get_current_manager),
):
    sheet = get_sheet()
    orders = _orders_list(sheet)
    counts = {
        "all": len(orders),
        "pending": 0,
        "confirmed": 0,
        "rejected": 0,
        "paid": 0,
        "unpaid": 0,
    }
    for order in orders:
        if order["status"] in ("pending", "confirmed", "rejected"):
            counts[order["status"]] += 1
        counts["paid" if order["payment_status"] == "paid" else "unpaid"] += 1

    wanted = str(status or "all").strip().lower()
    wanted_payment = str(payment_status or "all").strip().lower()
    query = str(q or "").strip().lower()
    filtered = []
    for order in orders:
        if wanted in ("pending", "confirmed", "rejected") and order["status"] != wanted:
            continue
        if wanted == "paid" and order["payment_status"] != "paid":
            continue
        if wanted == "unpaid" and order["payment_status"] == "paid":
            continue
        if wanted_payment in ("paid", "unpaid") and order["payment_status"] != wanted_payment:
            continue
        if query:
            haystack = " ".join([
                order["order_id"],
                order["customer_id"],
                order["customer"]["name"],
                order["customer"]["phone"],
                order["customer"]["address"],
            ]).lower()
            if query not in haystack:
                continue
        filtered.append(order)
    return {"orders": filtered, "counts": counts}


@router.post("/orders/{order_id}/confirm")
async def admin_confirm_order(order_id: str, _manager=Depends(get_current_manager)):
    return await _change_order_status(order_id, "confirmed")


@router.post("/orders/{order_id}/reject")
async def admin_reject_order(order_id: str, _manager=Depends(get_current_manager)):
    return await _change_order_status(order_id, "rejected")


@router.post("/orders/{order_id}/mark_paid")
async def admin_mark_paid(order_id: str, _manager=Depends(get_current_manager)):
    try:
        result = await asyncio.to_thread(payments.mark_order_paid, order_id)
    except Exception as exc:
        print("[admin] mark_order_paid error:", type(exc).__name__, exc)
        raise HTTPException(status_code=500, detail="Could not update payment") from exc

    actual_id = str(result.get("order_id") or _fmt_id(order_id))
    if result.get("success"):
        notified = await payments.notify_order_paid(result)
        return {
            "ok": True,
            "already": False,
            "order_id": actual_id,
            "payment_status": "paid",
            "customer_notified": notified,
            "message": f"Order #{actual_id} marked as paid. {_notified_note(notified)}",
        }
    if result.get("already"):
        return {
            "ok": True,
            "already": True,
            "order_id": actual_id,
            "payment_status": "paid",
            "customer_notified": False,
            "message": f"Order #{actual_id} is already marked as paid.",
        }
    error = str(result.get("error") or "Could not mark order as paid.")
    if "not found" in error.lower():
        raise HTTPException(status_code=404, detail=error)
    raise HTTPException(status_code=409, detail=error)


@router.get("/products")
def admin_products(_manager=Depends(get_current_manager)):
    return {
        "products": _products_list(get_sheet()),
        "low_stock_threshold": LOW_STOCK_THRESHOLD,
    }


class ProductUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=120)
    category: str | None = Field(default=None, max_length=60)
    price: float | None = Field(default=None, ge=0, le=1_000_000)
    stock: int | None = Field(default=None, ge=0, le=1_000_000)
    image_url: str | None = Field(default=None, max_length=600)
    description: str | None = Field(default=None, max_length=2000)

    @field_validator("name")
    @classmethod
    def _clean_name(cls, value):
        if value is None:
            return None
        cleaned = " ".join(str(value).split())
        if not cleaned:
            raise ValueError("Product name cannot be empty")
        return cleaned

    @field_validator("category", "description")
    @classmethod
    def _clean_text(cls, value):
        if value is None:
            return None
        return " ".join(str(value).split())

    @field_validator("image_url")
    @classmethod
    def _clean_image_url(cls, value):
        if value is None:
            return None
        cleaned = str(value).strip()
        if not cleaned:
            return ""
        parsed = urlparse(cleaned)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise ValueError("image_url must be an http(s) URL")
        return cleaned


@router.patch("/products/{product_id}")
def admin_update_product(
    product_id: str,
    payload: ProductUpdate,
    _manager=Depends(get_current_manager),
):
    updates = payload.model_dump(exclude_unset=True)
    if not updates:
        raise HTTPException(status_code=400, detail="No changes provided")
    if any(value is None for value in updates.values()):
        raise HTTPException(status_code=400, detail="Fields cannot be null")

    wanted = _fmt_id(product_id)
    with LOCK:
        sheet = get_sheet()
        ws = sheet.worksheet("Products")
        headers, rows = _read_table(ws)
        col = {header: index + 1 for index, header in enumerate(headers)}
        target = None
        for row_number, rec in rows:
            if _fmt_id(rec.get("product_id", "")) == wanted:
                target = (row_number, rec)
                break
        if target is None:
            raise HTTPException(
                status_code=404, detail=f"Product '{product_id}' not found"
            )
        row_number, rec = target
        reserved = int(_num(rec.get("reserved")))
        if "stock" in updates and int(updates["stock"]) < reserved:
            raise HTTPException(
                status_code=409,
                detail=f"Stock cannot be below reserved quantity ({reserved})",
            )
        for field, value in updates.items():
            if field not in col:
                raise HTTPException(
                    status_code=400, detail=f"Unknown product field '{field}'"
                )
            ws.update_cell(row_number, col[field], float(value) if field == "price" else value)
        rec = dict(rec)
        rec.update(updates)
        product = _product_view(rec)
    return {"ok": True, "product": product}


MAX_IMAGE_BYTES = storage.MAX_IMAGE_BYTES


def _validate_image_type(data, content_type):
    declared = str(content_type or "").split(";", 1)[0].strip().lower()
    if declared and declared not in storage.IMAGE_CONTENT_TYPES:
        raise HTTPException(status_code=400, detail="Image must be JPEG, PNG or WebP")
    detected = storage.sniff_image_type(data)
    if detected is None:
        raise HTTPException(status_code=400, detail="Image must be JPEG, PNG or WebP")
    if declared and declared != detected:
        raise HTTPException(
            status_code=400,
            detail="Image contents do not match the declared Content-Type",
        )
    return detected, storage.IMAGE_CONTENT_TYPES[detected]


@router.post("/products/{product_id}/image")
async def admin_upload_product_image(
    product_id: str,
    request: Request,
    _manager=Depends(get_current_manager),
):
    missing = storage.missing_config()
    if missing:
        raise HTTPException(
            status_code=503,
            detail="Image storage is not configured (missing: " + ", ".join(missing) + ")",
        )

    wanted = _fmt_id(product_id)
    sheet = get_sheet()
    ws = sheet.worksheet("Products")
    with LOCK:
        headers, rows = _read_table(ws)
        if not any(_fmt_id(rec.get("product_id", "")) == wanted for _, rec in rows):
            raise HTTPException(status_code=404, detail=f"Product '{product_id}' not found")
        if "image_url" not in headers:
            raise HTTPException(status_code=400, detail="Products sheet has no image_url column")

    too_large = HTTPException(
        status_code=413,
        detail=f"Image is too large (max {storage.MAX_IMAGE_BYTES // (1024 * 1024)} MB)",
    )
    content_length = request.headers.get("content-length")
    if content_length:
        try:
            if int(content_length) > storage.MAX_IMAGE_BYTES:
                raise too_large
        except ValueError:
            pass
    chunks = []
    total = 0
    async for chunk in request.stream():
        if not chunk:
            continue
        total += len(chunk)
        if total > storage.MAX_IMAGE_BYTES:
            raise too_large
        chunks.append(chunk)
    data = b"".join(chunks)
    if not data:
        raise HTTPException(status_code=400, detail="Image file is empty")

    content_type, ext = _validate_image_type(data, request.headers.get("content-type", ""))
    key = storage.build_key(wanted, ext)
    try:
        image_url = await asyncio.to_thread(storage.put_object, key, data, content_type)
    except storage.StorageNotConfigured as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except storage.StorageError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    try:
        with LOCK:
            headers, rows = _read_table(ws)
            col = {header: index + 1 for index, header in enumerate(headers)}
            target = None
            for row_number, rec in rows:
                if _fmt_id(rec.get("product_id", "")) == wanted:
                    target = (row_number, rec)
                    break
            if target is None:
                raise HTTPException(status_code=404, detail=f"Product '{product_id}' not found")
            row_number, rec = target
            old_url = str(rec.get("image_url", "")).strip()
            ws.update_cell(row_number, col["image_url"], image_url)
            updated = dict(rec)
            updated["image_url"] = image_url
            product = _product_view(updated)
    except Exception:
        try:
            await asyncio.to_thread(storage.delete_object, key)
        except Exception as cleanup_exc:
            print("[admin] uploaded image cleanup error:", type(cleanup_exc).__name__)
        raise

    old_key = storage.key_from_public_url(old_url)
    if old_key and old_key != key:
        try:
            await asyncio.to_thread(storage.delete_object, old_key)
        except Exception as exc:
            print("[admin] old image cleanup error:", type(exc).__name__, exc)

    return {"ok": True, "product": product, "image_url": image_url}


@router.get("/customers")
def admin_customers(
    q: str = Query(default=""),
    _manager=Depends(get_current_manager),
):
    sheet = get_sheet()
    customers = _customers_list(sheet)
    orders = _orders_list(sheet, {c["customer_id"]: c for c in customers})
    stats = {}
    for order in orders:
        cid = order["customer_id"]
        entry = stats.setdefault(cid, {
            "orders_count": 0,
            "confirmed_orders": 0,
            "total_spent": 0.0,
            "last_order_at": "",
        })
        entry["orders_count"] += 1
        if order["status"] == "confirmed":
            entry["confirmed_orders"] += 1
            entry["total_spent"] = round(entry["total_spent"] + order["total"], 2)
        if order["created_at"] > entry["last_order_at"]:
            entry["last_order_at"] = order["created_at"]

    query = str(q or "").strip().lower()
    result = []
    for customer in customers:
        entry = stats.get(customer["customer_id"], {
            "orders_count": 0,
            "confirmed_orders": 0,
            "total_spent": 0.0,
            "last_order_at": "",
        })
        item = {**customer, **entry}
        if query:
            haystack = " ".join([
                customer["customer_id"],
                customer["name"],
                customer["phone"],
                customer["address"],
            ]).lower()
            if query not in haystack:
                continue
        result.append(item)
    result.sort(
        key=lambda c: (c["created_at"], c["customer_id"]), reverse=True
    )
    return {"customers": result}


@router.get("/alerts")
def admin_alerts(
    status: str = Query(default="all"),
    _manager=Depends(get_current_manager),
):
    wanted = str(status or "all").strip().lower()
    if wanted not in ("all", "open", "resolved"):
        wanted = "all"
    all_alerts = list_alerts("all")
    open_count = sum(1 for alert in all_alerts if alert["status"] == "open")
    alerts = [
        alert
        for alert in all_alerts
        if wanted == "all" or alert["status"] == wanted
    ]
    return {"alerts": alerts, "open_count": open_count}


@router.post("/alerts/{alert_id}/resolve")
def admin_resolve_alert(alert_id: str, _manager=Depends(get_current_manager)):
    result = resolve_alert(alert_id)
    if not result.get("success"):
        raise HTTPException(
            status_code=404, detail=str(result.get("error") or "Alert not found")
        )
    return {
        "ok": True,
        "already": bool(result.get("already")),
        "alert": result.get("alert"),
    }
