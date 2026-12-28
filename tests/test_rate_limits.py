import asyncio
import hashlib
import hmac
import json
import os
import re
import time
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import urlencode

from fastapi.testclient import TestClient
from google.genai import errors as genai_errors

import app.agent as agent
import app.main as main_module
import app.rate_limit as rl
import app.state_store as state_store
import app.telegram_bot as tb
from app.rate_limit import GeminiQuotaExceeded

BOT_TOKEN = "test-bot-token"


class FakeResponse:
    def __init__(self, status_code=200, text="ok"):
        self.status_code = status_code
        self.text = text


def has_khmer(text):
    return any("\u1780" <= ch <= "\u17ff" for ch in str(text))


def has_latin(text):
    return bool(re.search(r"[A-Za-z]", str(text)))


def make_init_data(user_id, language_code="en"):
    fields = {
        "auth_date": str(int(time.time())),
        "query_id": "AAHdF6IQAAAAAN0XohDhrOrc",
        "user": json.dumps(
            {
                "id": user_id,
                "first_name": "Test",
                "last_name": "User",
                "username": "testuser",
                "language_code": language_code,
            },
            separators=(",", ":"),
        ),
    }
    data_check_string = "\n".join(f"{k}={fields[k]}" for k in sorted(fields))
    secret_key = hmac.new(b"WebAppData", BOT_TOKEN.encode(), hashlib.sha256).digest()
    fields["hash"] = hmac.new(
        secret_key, data_check_string.encode(), hashlib.sha256
    ).hexdigest()
    return urlencode(fields)


@contextmanager
def limit_env(**values):
    with patch.dict(os.environ, {k: str(v) for k, v in values.items()}):
        rl.reset_rate_limits()
        try:
            yield
        finally:
            rl.reset_rate_limits()


def server_error():
    return genai_errors.ServerError(
        503, {"error": {"code": 503, "message": "high demand", "status": "UNAVAILABLE"}}
    )


def test_window_limiter_env_config_and_expiry():
    now = [1000.0]
    with limit_env(WEB_ORDER_RATE_LIMIT=2, WEB_ORDER_RATE_WINDOW=60):
        with patch.object(rl, "_clock", lambda: now[0]):
            first = rl.check_web_order("203.0.113.1")
            second = rl.check_web_order("203.0.113.1")
            third = rl.check_web_order("203.0.113.1")
            other = rl.check_web_order("203.0.113.2")
            assert first.allowed and first.remaining == 1
            assert second.allowed and second.remaining == 0
            assert not third.allowed and third.retry_after == 60
            assert other.allowed
            now[0] += 59
            still = rl.check_web_order("203.0.113.1")
            assert not still.allowed and still.retry_after == 1
            now[0] += 2
            assert rl.check_web_order("203.0.113.1").allowed

    with limit_env(WEB_ORDER_RATE_LIMIT="not-a-number", WEB_ORDER_RATE_WINDOW="0"):
        result = rl.check_web_order("198.51.100.1")
        assert result.allowed and result.limit == 10
    print("ok: window limiter respects env config, per-key buckets and window expiry")


def test_shop_and_telegram_limits_are_per_key():
    with limit_env(
        SHOP_ORDER_RATE_LIMIT=1,
        SHOP_ORDER_RATE_WINDOW=120,
        TELEGRAM_RATE_LIMIT=1,
        TELEGRAM_RATE_WINDOW=30,
    ):
        assert rl.check_shop_order(111).allowed
        denied = rl.check_shop_order(111)
        assert not denied.allowed and denied.limit == 1 and denied.retry_after >= 1
        assert rl.check_shop_order(222).allowed
        assert rl.check_telegram_message("555").allowed
        assert not rl.check_telegram_message(555).allowed
        assert rl.check_telegram_message("556").allowed
    print("ok: shop (per Telegram user) and Telegram (per chat) limits are isolated")


def test_client_ip_from_request_uses_proxy_headers():
    req = SimpleNamespace(
        headers={"x-forwarded-for": "203.0.113.7, 10.0.0.1"},
        client=SimpleNamespace(host="127.0.0.1"),
    )
    assert rl.client_ip_from_request(req) == "203.0.113.7"
    req2 = SimpleNamespace(
        headers={"x-real-ip": "198.51.100.4"},
        client=SimpleNamespace(host="127.0.0.1"),
    )
    assert rl.client_ip_from_request(req2) == "198.51.100.4"
    req3 = SimpleNamespace(headers={}, client=SimpleNamespace(host="127.0.0.1"))
    assert rl.client_ip_from_request(req3) == "127.0.0.1"
    req4 = SimpleNamespace(headers=None, client=None)
    assert rl.client_ip_from_request(req4) == "unknown"
    print("ok: client IP helper prefers proxy headers with socket fallback")


def test_web_order_endpoint_returns_429_after_limit():
    with limit_env(WEB_ORDER_RATE_LIMIT=1, WEB_ORDER_RATE_WINDOW=60):
        assert rl.check_web_order("203.0.113.10").allowed
        client = TestClient(main_module.app)
        payload = {
            "name": "Web Buyer",
            "phone": "012345678",
            "address": "Phnom Penh",
            "items": [{"product_id": "010", "qty": 1}],
        }
        res = client.post(
            "/api/orders",
            json=payload,
            headers={"X-Forwarded-For": "203.0.113.10"},
        )
        assert res.status_code == 429, res.text
        assert res.json()["detail"] == "Too many order attempts. Please wait and try again."
        assert int(res.headers.get("retry-after", "0")) >= 1
        assert rl.check_web_order("203.0.113.11").allowed
    print("ok: POST /api/orders returns 429 with Retry-After per client IP")


def test_shop_order_endpoint_returns_429_and_localizes_detail():
    payload = {
        "name": "Shop Buyer",
        "phone": "012345678",
        "address": "Phnom Penh",
        "items": [{"product_id": "010", "qty": 1}],
    }
    with limit_env(
        TELEGRAM_BOT_TOKEN=BOT_TOKEN,
        SHOP_ORDER_RATE_LIMIT=1,
        SHOP_ORDER_RATE_WINDOW=60,
    ):
        client = TestClient(main_module.app)
        headers = {"X-Telegram-Init-Data": make_init_data(4242, "en")}
        assert rl.check_shop_order("4242").allowed
        res = client.post("/api/shop/orders", json=payload, headers=headers)
        assert res.status_code == 429, res.text
        assert res.json()["detail"] == "Too many order attempts. Please wait and try again."
        assert int(res.headers.get("retry-after", "0")) >= 1

        km_headers = {"X-Telegram-Init-Data": make_init_data(4243, "km-KH")}
        assert rl.check_shop_order("4243").allowed
        res = client.post("/api/shop/orders", json=payload, headers=km_headers)
        assert res.status_code == 429, res.text
        detail = res.json()["detail"]
        assert has_khmer(detail) and not has_latin(detail), detail
        assert int(res.headers.get("retry-after", "0")) >= 1
    print("ok: POST /api/shop/orders returns 429 per Telegram user with Khmer/English detail")


async def test_telegram_throttle_localized_and_skips_agent():
    sent, agent_calls = [], []

    async def fake_send(chat_id, text, reply_markup=None):
        sent.append((chat_id, text, reply_markup))
        return FakeResponse()

    async def fake_mention_photos(chat_id, text):
        return None

    def fake_agent_chat(text, user_id, channel, on_order_created=None,
                        on_customer_form_needed=None, language_override=None,
                        on_manager_alert=None):
        agent_calls.append((text, language_override))
        return "Reply"

    with limit_env(
        TELEGRAM_RATE_LIMIT=1,
        TELEGRAM_RATE_WINDOW=60,
        MANAGER_CHAT_ID="999",
    ), patch.object(state_store, "get_sheet", lambda: None), \
            patch.object(tb, "send_message", fake_send), \
            patch.object(tb, "send_mentioned_product_photos", fake_mention_photos), \
            patch.object(tb, "agent_chat", fake_agent_chat):
        state_store.reset_state_store()
        tb._last_language.clear()
        try:
            await tb.handle_update({
                "update_id": 960001,
                "message": {
                    "chat": {"id": 701},
                    "from": {"id": 701, "language_code": "en"},
                    "text": "Hello",
                },
            })
            await tb.handle_update({
                "update_id": 960002,
                "message": {
                    "chat": {"id": 701},
                    "from": {"id": 701, "language_code": "en"},
                    "text": "Hello again",
                },
            })
            chat_701 = [item for item in sent if item[0] == 701]
            assert len(chat_701) == 2, chat_701
            assert chat_701[0][1] == "Reply"
            assert chat_701[1][1] == tb.THROTTLE_TEXT["English"]
            assert not has_khmer(chat_701[1][1])

            await tb.handle_update({
                "update_id": 960003,
                "message": {
                    "chat": {"id": 702},
                    "from": {"id": 702, "language_code": "km"},
                    "text": "តើមានស្បែកជើងទេ?",
                },
            })
            await tb.handle_update({
                "update_id": 960004,
                "message": {
                    "chat": {"id": 702},
                    "from": {"id": 702, "language_code": "km"},
                    "text": "តើមានស្បែកជើងទេ?",
                },
            })
            chat_702 = [item for item in sent if item[0] == 702]
            assert len(chat_702) == 2, chat_702
            assert chat_702[1][1] == tb.THROTTLE_TEXT["Khmer"]
            assert has_khmer(chat_702[1][1]) and not has_latin(chat_702[1][1])
            assert len(agent_calls) == 2, agent_calls

            # Manager commands bypass the per-chat throttle even when exhausted.
            assert rl.check_telegram_message("999").allowed
            assert not rl.check_telegram_message("999").allowed
            await tb._process_user_text(999, "/mark_paid")
            assert sent[-1] == (999, "Usage: /mark_paid <order_id>", None)
        finally:
            state_store.reset_state_store()
    print("ok: Telegram throttle sends Khmer/English notice, skips agent, exempts manager commands")


async def test_voice_throttle_blocks_before_transcription():
    sent, downloads, transcriptions = [], [], []

    async def fake_send(chat_id, text, reply_markup=None):
        sent.append((chat_id, text))
        return FakeResponse()

    async def fake_download(file_id):
        downloads.append(file_id)
        return b"audio"

    def fake_transcribe(audio_bytes, mime_type="audio/ogg"):
        transcriptions.append(True)
        return "hello"

    with limit_env(TELEGRAM_RATE_LIMIT=1, TELEGRAM_RATE_WINDOW=60), \
            patch.object(state_store, "get_sheet", lambda: None), \
            patch.object(tb, "send_message", fake_send), \
            patch.object(tb, "download_telegram_file", fake_download), \
            patch.object(tb, "transcribe_audio", fake_transcribe):
        state_store.reset_state_store()
        try:
            assert rl.check_telegram_message("703").allowed
            await tb.handle_update({
                "update_id": 960101,
                "message": {
                    "chat": {"id": 703},
                    "from": {"id": 703, "language_code": "en"},
                    "voice": {"file_id": "voice-1", "mime_type": "audio/ogg"},
                },
            })
        finally:
            state_store.reset_state_store()
    assert downloads == [] and transcriptions == []
    assert sent == [(703, tb.THROTTLE_TEXT["English"])]
    print("ok: throttled voice message never downloads or transcribes")


def test_gemini_daily_cap_counts_calls_and_blocks_retries():
    calls = []

    def fake_generate(**kwargs):
        calls.append(kwargs)
        return "ok"

    fake_client = SimpleNamespace(models=SimpleNamespace(generate_content=fake_generate))
    with limit_env(GEMINI_DAILY_CALL_LIMIT=2):
        with patch.object(agent, "client", fake_client):
            assert agent._generate_content(["c"], "cfg") == "ok"
            assert agent._generate_content(["c"], "cfg") == "ok"
            try:
                agent._generate_content(["c"], "cfg")
                raise AssertionError("third call should hit the daily cap")
            except GeminiQuotaExceeded:
                pass
            assert len(calls) == 2
            usage = rl.gemini_usage()
            assert usage["count"] == 2 and usage["limit"] == 2

    retry_calls = []

    def flaky_generate(**kwargs):
        retry_calls.append(True)
        raise server_error()

    flaky_client = SimpleNamespace(models=SimpleNamespace(generate_content=flaky_generate))
    with limit_env(GEMINI_DAILY_CALL_LIMIT=1):
        with patch.object(agent, "client", flaky_client), \
                patch.object(agent, "GEMINI_RETRY_BASE_DELAY", 0):
            try:
                agent._generate_content(["c"], "cfg")
                raise AssertionError("quota should stop the retry loop")
            except GeminiQuotaExceeded:
                pass
            assert len(retry_calls) == 1
    print("ok: daily Gemini cap counts attempts and quota is non-retryable")


def test_chat_returns_localized_fallback_when_daily_cap_exhausted():
    def must_not_call(**kwargs):
        raise AssertionError("Gemini must not be called when cap is exhausted")

    fake_client = SimpleNamespace(models=SimpleNamespace(generate_content=must_not_call))
    saved = []
    with limit_env(GEMINI_DAILY_CALL_LIMIT=0):
        with patch.object(agent, "client", fake_client), \
                patch.object(agent, "load_history", lambda *a, **k: []), \
                patch.object(agent, "save_message", lambda *a, **k: saved.append(a)):
            km = agent.chat(
                "តើមានស្បែកជើងទេ?",
                user_id="quota-km",
                channel="test",
            )
            en = agent.chat(
                "Do you have shoes?",
                user_id="quota-en",
                channel="test",
            )
            assert km == agent.FALLBACK_TEXT
            assert has_khmer(km) and not has_latin(km)
            assert en == agent.FALLBACK_TEXT_EN and not has_khmer(en)
            assert saved[1][2] == "assistant" and saved[1][3] == agent.FALLBACK_TEXT
            assert saved[3][2] == "assistant" and saved[3][3] == agent.FALLBACK_TEXT_EN

            try:
                agent.transcribe_audio(b"fake-audio", "audio/ogg")
                raise AssertionError("voice transcription should hit the quota")
            except GeminiQuotaExceeded:
                pass
    print("ok: exhausted Gemini quota returns Khmer/English fallbacks and blocks voice transcription")


async def main():
    test_window_limiter_env_config_and_expiry()
    test_shop_and_telegram_limits_are_per_key()
    test_client_ip_from_request_uses_proxy_headers()
    test_web_order_endpoint_returns_429_after_limit()
    test_shop_order_endpoint_returns_429_and_localizes_detail()
    await test_telegram_throttle_localized_and_skips_agent()
    await test_voice_throttle_blocks_before_transcription()
    test_gemini_daily_cap_counts_calls_and_blocks_retries()
    test_chat_returns_localized_fallback_when_daily_cap_exhausted()
    print("\nAll rate limit tests passed")


if __name__ == "__main__":
    asyncio.run(main())
