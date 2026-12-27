import os
import sys

import httpx

from app.sheets import ROOT
from dotenv import load_dotenv

load_dotenv(ROOT / ".env")


def main():
    if len(sys.argv) < 2:
        print("Usage: python -m scripts.set_telegram_webhook <public_base_url>")
        print("Example: python -m scripts.set_telegram_webhook https://abc.trycloudflare.com")
        sys.exit(1)

    token = os.environ["TELEGRAM_BOT_TOKEN"]
    base_url = sys.argv[1].rstrip("/")
    webhook_url = f"{base_url}/telegram/webhook"

    payload = {"url": webhook_url}
    secret = os.environ.get("TELEGRAM_WEBHOOK_SECRET", "")
    if secret:
        payload["secret_token"] = secret

    api = f"https://api.telegram.org/bot{token}"
    with httpx.Client(timeout=20) as client:
        res = client.post(f"{api}/setWebhook", json=payload)
        print("setWebhook:", res.status_code, res.text)
        info = client.get(f"{api}/getWebhookInfo")
        print("getWebhookInfo:", info.status_code, info.text)


if __name__ == "__main__":
    main()
