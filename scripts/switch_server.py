"""Switch the Telegram bot between local Docker (polling) and cloud Railway (webhook).

Usage:
  python -m scripts.switch_server local     # start Docker local bot (takes over via getUpdates)
  python -m scripts.switch_server cloud     # stop Docker, set Railway webhook
  python -m scripts.switch_server status    # show which mode is active right now
  python -m scripts.switch_server cloud https://your-app.up.railway.app
"""
import os
import subprocess
import sys
import time
from pathlib import Path

import httpx
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

DEFAULT_CLOUD_URL = (
    os.environ.get("CLOUD_URL", "https://web-production-62b7c334.up.railway.app")
    .strip()
    .rstrip("/")
)
LOCAL_URL = "http://localhost:8000"
TELEGRAM_API = "https://api.telegram.org"


def _token():
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        print("TELEGRAM_BOT_TOKEN is missing from .env")
        sys.exit(1)
    return token


def _run(cmd):
    print("$", " ".join(cmd))
    return subprocess.run(cmd, cwd=ROOT)


def _set_webhook(base_url):
    base_url = base_url.strip().rstrip("/")
    token = _token()
    payload = {"url": f"{base_url}/telegram/webhook"}
    secret = os.environ.get("TELEGRAM_WEBHOOK_SECRET", "").strip()
    if secret:
        payload["secret_token"] = secret
    api = f"{TELEGRAM_API}/bot{token}"
    with httpx.Client(timeout=20) as client:
        res = client.post(f"{api}/setWebhook", json=payload)
        print("setWebhook:", res.status_code, res.text[:300])
        if res.status_code != 200 or not res.json().get("ok"):
            print("Failed to set webhook.")
            sys.exit(1)


def _webhook_info():
    token = _token()
    with httpx.Client(timeout=20) as client:
        res = client.get(f"{TELEGRAM_API}/bot{token}/getWebhookInfo")
        return res.json().get("result", {})


def _health(base):
    try:
        with httpx.Client(timeout=5) as client:
            res = client.get(f"{base}/health")
            return res.status_code == 200 and res.json().get("status") == "ok"
    except Exception:
        return False


def _wait_health(base, seconds=45):
    deadline = time.time() + seconds
    while time.time() < deadline:
        if _health(base):
            return True
        time.sleep(2)
    return False


def _local_running():
    try:
        res = subprocess.run(
            ["docker", "compose", "ps", "-q"],
            cwd=ROOT, capture_output=True, text=True, timeout=20,
        )
        return bool(res.stdout.strip())
    except Exception:
        return False


def cmd_local():
    print("== Switching to LOCAL (Docker polling) ==")
    res = _run(["docker", "compose", "up", "-d", "--build"])
    if res.returncode != 0:
        print("docker compose up failed.")
        sys.exit(1)
    ok = _wait_health(LOCAL_URL, 45)
    print("local health:", "OK" if ok else "NOT REACHABLE")
    info = _webhook_info()
    if info.get("url"):
        print("WARNING: Telegram webhook is still set:", info.get("url"))
        print("The local poller normally deletes it on startup; check `docker compose logs`.")
    else:
        print("Telegram webhook deleted -> local polling is active.")
    print("Local shop: http://localhost:8000/shop/")
    print("Logs: docker compose logs -f")
    print("Note: the Telegram Mini App menu button still points to the cloud /shop/ URL.")
    if not ok:
        sys.exit(1)


def cmd_cloud(base_url=DEFAULT_CLOUD_URL):
    print(f"== Switching to CLOUD ({base_url}) ==")
    if _local_running():
        res = _run(["docker", "compose", "down"])
        if res.returncode != 0:
            print("docker compose down failed.")
            sys.exit(1)
    else:
        print("local Docker container not running (nothing to stop).")
    ok = _wait_health(base_url, 60)
    print("cloud health:", "OK" if ok else "NOT REACHABLE")
    if not ok:
        print("Cloud is not healthy yet; webhook not changed. Check Railway deploy logs.")
        sys.exit(1)
    _set_webhook(base_url)
    info = _webhook_info()
    url = info.get("url")
    print("webhook url:", url or "(none)")
    if url != f"{base_url}/telegram/webhook":
        print("WARNING: webhook URL does not match expected value.")
        sys.exit(1)
    print("Cloud webhook is active.")


def cmd_status():
    info = _webhook_info()
    url = info.get("url") or ""
    print("Telegram webhook:", url or "(none - polling mode)")
    print("pending updates:", info.get("pending_update_count", 0))
    if info.get("last_error_message"):
        print("last webhook error:", info.get("last_error_message"))
    local_up = _local_running()
    local_ok = _health(LOCAL_URL)
    cloud_ok = _health(DEFAULT_CLOUD_URL)
    print("local docker:", "running" if local_up else "stopped",
          "| local health:", "OK" if local_ok else "-")
    print("cloud health:", "OK" if cloud_ok else "DOWN", f"({DEFAULT_CLOUD_URL})")
    if url:
        print("ACTIVE MODE: CLOUD (Railway webhook)")
    elif local_ok:
        print("ACTIVE MODE: LOCAL (Docker polling)")
    else:
        print("ACTIVE MODE: none (bot is not receiving updates)")


def main():
    args = sys.argv[1:]
    if not args or args[0] in ("-h", "--help", "help"):
        print(__doc__.strip())
        return
    cmd = args[0].lower()
    if cmd == "local":
        cmd_local()
    elif cmd == "cloud":
        cmd_cloud(args[1] if len(args) > 1 else DEFAULT_CLOUD_URL)
    elif cmd == "status":
        cmd_status()
    else:
        print("Unknown command:", cmd)
        print("Use: local | cloud | status")
        sys.exit(1)


if __name__ == "__main__":
    main()
