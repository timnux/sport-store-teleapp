import asyncio
import logging
import os
from pathlib import Path

from fastapi import BackgroundTasks, FastAPI, HTTPException, Request
from fastapi.staticfiles import StaticFiles

from app import rate_limit
from app.logging_config import configure_logging
from app.messenger import dispatch_events
from app.messenger import verify_webhook as messenger_verify_webhook
from app.shop_api import router as shop_router
from app.telegram_bot import handle_update, notify_manager_new_order
from app.tools import list_products
from app.web_orders import (
    OrderIn,
    WebOrderError,
    get_order_status,
    place_web_order,
)

configure_logging()
logger = logging.getLogger(__name__)

WEB_DIR = Path(__file__).resolve().parent.parent / "web"

app = FastAPI(title="AI Sales Assistant")


@app.get("/")
def root():
    return {"status": "ok"}


@app.get("/api/products")
def api_products():
    return {"products": list_products()}


async def notify_web_order(order):
    try:
        await notify_manager_new_order(order)
    except Exception as exc:
        logger.warning("[web] manager notify error: %s: %s", type(exc).__name__, exc)


@app.post("/api/orders")
async def api_create_order(
    payload: OrderIn, background_tasks: BackgroundTasks, request: Request
):
    decision = rate_limit.check_web_order(rate_limit.client_ip_from_request(request))
    if not decision.allowed:
        raise HTTPException(
            status_code=429,
            detail="Too many order attempts. Please wait and try again.",
            headers={"Retry-After": str(decision.retry_after)},
        )
    try:
        order = await asyncio.to_thread(place_web_order, payload)
    except WebOrderError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    background_tasks.add_task(notify_web_order, order)
    return {
        "ok": True,
        "order": {
            "order_id": order["order_id"],
            "items": order["items"],
            "total": order["total"],
            "status": order["status"],
        },
    }


@app.get("/api/orders/{order_id}")
def api_order_status(order_id: str):
    found = get_order_status(order_id)
    if not found:
        raise HTTPException(status_code=404, detail="Order not found")
    return found


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/telegram/webhook")
async def telegram_webhook(request: Request, background_tasks: BackgroundTasks):
    secret = os.environ.get("TELEGRAM_WEBHOOK_SECRET", "")
    if secret:
        header = request.headers.get("X-Telegram-Bot-Api-Secret-Token", "")
        if header != secret:
            return {"ok": False}

    update = await request.json()
    background_tasks.add_task(handle_update, update)
    return {"ok": True}


@app.get("/messenger/webhook")
async def messenger_webhook_verify(request: Request):
    return await messenger_verify_webhook(request)


@app.post("/messenger/webhook")
async def messenger_webhook(request: Request, background_tasks: BackgroundTasks):
    # Meta requires a 200 response quickly; process events after replying.
    body = await request.json()
    background_tasks.add_task(dispatch_events, body)
    return {"ok": True}


app.include_router(shop_router)
app.mount("/shop", StaticFiles(directory=WEB_DIR, html=True), name="shop")
