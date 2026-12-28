"""Run the bot locally without any public URL or tunnel.

Telegram long polling (getUpdates) is used instead of a webhook, so no
Cloudflare/ngrok/Railway URL is needed. The FastAPI web shop is served on
$PORT (default 8000).

Usage: python -m scripts.local_bot
"""
import asyncio
import os
import threading

import httpx
import uvicorn
from dotenv import load_dotenv

from app.logging_config import configure_logging
from app.sheets import ROOT

load_dotenv(ROOT / ".env")
configure_logging()

from app.main import app as fastapi_app  # noqa: E402
from app.telegram_bot import handle_update  # noqa: E402

API = "https://api.telegram.org"


def _token():
    return os.environ["TELEGRAM_BOT_TOKEN"]


def _start_web(port):
    config = uvicorn.Config(
        fastapi_app, host="0.0.0.0", port=port, log_level="warning"
    )
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    return server


async def _poll():
    token = _token()
    async with httpx.AsyncClient(timeout=40) as client:
        # Webhook and getUpdates cannot be used together: take over from the webhook.
        r = await client.post(
            f"{API}/bot{token}/deleteWebhook",
            json={"drop_pending_updates": False},
        )
        print("[local] deleteWebhook:", r.status_code, r.text[:200])
        offset = None
        print("[local] polling for Telegram updates...")
        while True:
            params = {
                "timeout": 25,
                "allowed_updates": ["message", "callback_query"],
            }
            if offset is not None:
                params["offset"] = offset
            try:
                r = await client.get(
                    f"{API}/bot{token}/getUpdates", params=params, timeout=40
                )
                data = r.json()
            except Exception as exc:
                print("[local] getUpdates error:", type(exc).__name__, exc)
                await asyncio.sleep(3)
                continue
            if not data.get("ok"):
                print("[local] getUpdates failed:", data)
                await asyncio.sleep(3)
                continue
            for update in data.get("result", []):
                offset = update["update_id"] + 1
                try:
                    await handle_update(update)
                except Exception as exc:
                    print("[local] handle_update error:", type(exc).__name__, exc)


def main():
    port = int(os.environ.get("PORT", "8000"))
    _start_web(port)
    print(f"[local] web shop: http://localhost:{port}/shop/")
    print(f"[local] health:   http://localhost:{port}/health")
    try:
        asyncio.run(_poll())
    except KeyboardInterrupt:
        print("\n[local] stopped")


if __name__ == "__main__":
    main()
