"""Set the chat-scoped Telegram menu button for the manager chat to "Admin".

The default menu button (all chats) stays the customer Shop page. Telegram's
setChatMenuButton with a chat_id only affects that chat, so only the manager
sees the "Admin" Mini App button.

Usage:
  python -m scripts.set_admin_menu_button [public_base_url]
"""
import os
import sys

import httpx
from dotenv import load_dotenv

from app.sheets import ROOT

load_dotenv(ROOT / ".env")

DEFAULT_BASE_URL = (
    os.environ.get("CLOUD_URL", "https://web-production-62b7c334.up.railway.app")
    .strip()
    .rstrip("/")
)


def main():
    base_url = (
        sys.argv[1] if len(sys.argv) > 1 else DEFAULT_BASE_URL
    ).strip().rstrip("/")
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    manager = os.environ.get("MANAGER_CHAT_ID", "").strip()
    if not token or not manager:
        print("TELEGRAM_BOT_TOKEN and MANAGER_CHAT_ID are required in .env")
        sys.exit(1)

    chat_id = int(manager) if manager.lstrip("-").isdigit() else manager
    admin_url = f"{base_url}/admin/"
    payload = {
        "chat_id": chat_id,
        "menu_button": {
            "type": "web_app",
            "text": "Admin",
            "web_app": {"url": admin_url},
        },
    }
    api = f"https://api.telegram.org/bot{token}"
    with httpx.Client(timeout=20) as client:
        res = client.post(f"{api}/setChatMenuButton", json=payload)
        print("setChatMenuButton:", res.status_code, res.text[:300])
        if res.status_code != 200 or not res.json().get("ok"):
            print("Failed to set the manager menu button.")
            sys.exit(1)
        info = client.post(f"{api}/getChatMenuButton", json={"chat_id": chat_id})
        print("manager menu button:", info.text[:400])
        default_info = client.get(f"{api}/getChatMenuButton")
        print("default menu button:", default_info.text[:300])


if __name__ == "__main__":
    main()
