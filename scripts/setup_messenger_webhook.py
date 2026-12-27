"""Subscribe the Meta app to the Facebook Page's `messages` webhook field.

Prereqs:
  - MESSENGER_PAGE_ACCESS_TOKEN in .env (a Page token with pages_messaging)
  - MESSENGER_PAGE_ID in .env (numeric Facebook Page ID)
  - The app's Messenger product webhook already points at
    https://<host>/messenger/webhook (set in the Meta App dashboard;
    verify token must equal MESSENGER_VERIFY_TOKEN)

Run: python -m scripts.setup_messenger_webhook
"""
import os

import httpx
from dotenv import load_dotenv

from app.sheets import ROOT

load_dotenv(ROOT / ".env")

GRAPH = "https://graph.facebook.com/v21.0"


def main():
    token = os.environ["MESSENGER_PAGE_ACCESS_TOKEN"]
    page_id = os.environ["MESSENGER_PAGE_ID"]

    with httpx.Client(timeout=20) as client:
        res = client.post(
            f"{GRAPH}/{page_id}/subscribed_apps",
            params={
                "subscribed_fields": "messages,messaging_postbacks",
                "access_token": token,
            },
        )
        print("subscribed_apps:", res.status_code, res.text)

        info = client.get(
            f"{GRAPH}/{page_id}/subscribed_apps",
            params={"access_token": token},
        )
        print("current subscriptions:", info.status_code, info.text)


if __name__ == "__main__":
    main()
