"""Verify Telegram Mini App initData (https://core.telegram.org/bots/webapps)."""
import hashlib
import hmac
import json
import os
import time
from urllib.parse import parse_qsl

# Reject initData older than this (Telegram recommends checking auth_date).
MAX_INIT_DATA_AGE_SECONDS = 24 * 60 * 60


class InitDataError(Exception):
    pass


def _bot_token(bot_token=None):
    token = (
        bot_token
        if bot_token is not None
        else os.environ.get("TELEGRAM_BOT_TOKEN", "")
    )
    token = str(token or "").strip()
    if not token:
        raise InitDataError("Bot token is not configured")
    return token


def verify_init_data(init_data, bot_token=None, max_age_seconds=MAX_INIT_DATA_AGE_SECONDS):
    """Validate a Mini App ``initData`` string and return its parsed payload.

    secret_key = HMAC_SHA256(key="WebAppData", msg=bot_token)
    hash       = HMAC_SHA256(key=secret_key, msg=data_check_string)
    where data_check_string is the alphabetically sorted ``key=value`` lines
    (excluding ``hash``) joined by newlines.

    Raises InitDataError on any failure.
    """
    raw = str(init_data or "").strip()
    if not raw:
        raise InitDataError("Missing Telegram init data")
    fields = {}
    for key, value in parse_qsl(raw, keep_blank_values=True):
        fields[key] = value
    received_hash = fields.pop("hash", "").strip().lower()
    if not received_hash:
        raise InitDataError("Missing init data hash")

    data_check_string = "\n".join(f"{key}={fields[key]}" for key in sorted(fields))
    secret_key = hmac.new(
        b"WebAppData", _bot_token(bot_token).encode("utf-8"), hashlib.sha256
    ).digest()
    expected_hash = hmac.new(
        secret_key, data_check_string.encode("utf-8"), hashlib.sha256
    ).hexdigest()
    if not hmac.compare_digest(expected_hash, received_hash):
        raise InitDataError("Invalid Telegram init data signature")

    try:
        auth_date = int(fields.get("auth_date") or 0)
    except (TypeError, ValueError) as exc:
        raise InitDataError("Invalid auth_date in init data") from exc
    if auth_date <= 0:
        raise InitDataError("Missing auth_date in init data")
    now = int(time.time())
    if max_age_seconds and now - auth_date > int(max_age_seconds):
        raise InitDataError("Telegram init data has expired")
    if auth_date > now + 300:
        raise InitDataError("Invalid auth_date in init data")

    try:
        user = json.loads(fields.get("user") or "{}")
    except (TypeError, ValueError) as exc:
        raise InitDataError("Invalid user data in init data") from exc
    if not isinstance(user, dict) or not str(user.get("id") or "").strip():
        raise InitDataError("Missing user in init data")

    return {
        "user": user,
        "auth_date": auth_date,
        "query_id": fields.get("query_id", ""),
        "start_param": fields.get("start_param", ""),
        "fields": fields,
    }
