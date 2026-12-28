"""In-process abuse protection: request rate limits and daily Gemini call cap.

All limits are configurable through environment variables (read at call time):

- ``WEB_ORDER_RATE_LIMIT`` / ``WEB_ORDER_RATE_WINDOW`` (default 10 / 600s)
- ``SHOP_ORDER_RATE_LIMIT`` / ``SHOP_ORDER_RATE_WINDOW`` (default 10 / 600s)
- ``TELEGRAM_RATE_LIMIT`` / ``TELEGRAM_RATE_WINDOW`` (default 20 / 60s)
- ``GEMINI_DAILY_CALL_LIMIT`` (default 500, ``0`` disables AI calls)

The limiter is a fixed-window counter guarded by a lock. State is per process;
Railway currently runs a single instance. Durable state (update dedupe and order
drafts) lives in ``app.state_store``.
"""
import logging
import math
import os
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone

logger = logging.getLogger(__name__)

_lock = threading.Lock()
_buckets = {}
_clock = time.monotonic

_gemini_date = None
_gemini_count = 0


class GeminiQuotaExceeded(Exception):
    """Raised when the daily Gemini call cap has been reached."""


@dataclass(frozen=True)
class RateLimitResult:
    allowed: bool
    limit: int
    remaining: int
    retry_after: int


def _env_int(name, default, minimum=1):
    raw = str(os.environ.get(name, "") or "").strip()
    if not raw:
        value = default
    else:
        try:
            value = int(raw)
        except ValueError:
            value = default
    return max(minimum, value)


def _hit(scope, key, limit_env, default_limit, window_env, default_window):
    limit = _env_int(limit_env, default_limit, minimum=1)
    window = _env_int(window_env, default_window, minimum=1)
    now = _clock()
    bucket_key = (scope, str(key or "unknown"))
    with _lock:
        if len(_buckets) > 1000:
            expired = [
                k for k, entry in _buckets.items()
                if now - entry[0] >= entry[2]
            ]
            for k in expired:
                _buckets.pop(k, None)
        entry = _buckets.get(bucket_key)
        if entry is None or now - entry[0] >= window:
            entry = [now, 0, window]
            _buckets[bucket_key] = entry
        if entry[1] >= limit:
            retry_after = max(1, int(math.ceil(window - (now - entry[0]))))
            return RateLimitResult(False, limit, 0, retry_after)
        entry[1] += 1
        return RateLimitResult(True, limit, max(0, limit - entry[1]), 0)


def check_web_order(client_ip):
    """Allow or deny a public web checkout attempt for one client IP."""
    return _hit(
        "web_order",
        client_ip,
        "WEB_ORDER_RATE_LIMIT",
        10,
        "WEB_ORDER_RATE_WINDOW",
        600,
    )


def check_shop_order(user_id):
    """Allow or deny a Shop Mini App checkout attempt for one Telegram user."""
    return _hit(
        "shop_order",
        user_id,
        "SHOP_ORDER_RATE_LIMIT",
        10,
        "SHOP_ORDER_RATE_WINDOW",
        600,
    )


def check_telegram_message(chat_id):
    """Allow or deny one incoming Telegram message for a chat."""
    return _hit(
        "telegram",
        chat_id,
        "TELEGRAM_RATE_LIMIT",
        20,
        "TELEGRAM_RATE_WINDOW",
        60,
    )


def client_ip_from_request(request):
    """Return the best client IP for a FastAPI request behind Railway's proxy.

    Railway terminates TLS and forwards the original client in
    ``X-Forwarded-For`` (first address). Fall back to ``X-Real-IP`` and then the
    direct socket peer for local/test requests.
    """
    headers = getattr(request, "headers", None)
    if headers is not None:
        forwarded = str(headers.get("x-forwarded-for", "") or "").strip()
        if forwarded:
            first = forwarded.split(",")[0].strip()
            if first:
                return first
        real_ip = str(headers.get("x-real-ip", "") or "").strip()
        if real_ip:
            return real_ip
    client = getattr(request, "client", None)
    host = str(getattr(client, "host", "") or "").strip()
    return host or "unknown"


def _utc_today():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def consume_gemini_call():
    """Reserve one Gemini API call for today or raise ``GeminiQuotaExceeded``."""
    global _gemini_date, _gemini_count
    limit = _env_int("GEMINI_DAILY_CALL_LIMIT", 500, minimum=0)
    today = _utc_today()
    with _lock:
        if _gemini_date != today:
            _gemini_date = today
            _gemini_count = 0
        if _gemini_count >= limit:
            logger.warning("[rate_limit] daily Gemini call limit reached (%d)", limit)
            raise GeminiQuotaExceeded(
                f"Daily Gemini call limit reached ({limit})"
            )
        _gemini_count += 1
        return _gemini_count


def gemini_usage():
    """Return today's Gemini call count and configured limit (diagnostics)."""
    limit = _env_int("GEMINI_DAILY_CALL_LIMIT", 500, minimum=0)
    with _lock:
        today = _utc_today()
        count = _gemini_count if _gemini_date == today else 0
        return {"date": today, "count": count, "limit": limit}


def reset_rate_limits():
    """Clear all limiter buckets and the daily Gemini counter (tests/restart)."""
    global _gemini_date, _gemini_count
    with _lock:
        _buckets.clear()
        _gemini_date = None
        _gemini_count = 0
