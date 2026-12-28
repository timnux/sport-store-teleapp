import asyncio
import os
from types import SimpleNamespace
from unittest.mock import patch

from google.genai import errors as genai_errors
from google.genai import types

import app.agent as agent
import app.state_store as state_store
import app.telegram_bot as tb


async def fake_mention_photos(chat_id, text):
    return None


# Keep legacy bot tests offline: no State tab reads/writes.
state_store.get_sheet = lambda: None


class FakeResponse:
    def __init__(self, status_code=200, text="ok"):
        self.status_code = status_code
        self.text = text


def has_khmer(text):
    return any("\u1780" <= ch <= "\u17ff" for ch in str(text))


def server_error():
    return genai_errors.ServerError(
        503, {"error": {"code": 503, "message": "high demand", "status": "UNAVAILABLE"}}
    )


def test_generate_content_retries_transient_errors():
    calls = []

    def fake_generate(**kwargs):
        calls.append(kwargs)
        if len(calls) < 3:
            raise server_error()
        return "ok-response"

    fake_client = SimpleNamespace(models=SimpleNamespace(generate_content=fake_generate))
    with patch.object(agent, "client", fake_client), \
            patch.object(agent, "GEMINI_RETRY_BASE_DELAY", 0):
        result = agent._generate_content(["contents"], "config")

    assert result == "ok-response"
    assert len(calls) == 3
    assert all(c["model"] == agent.MODEL for c in calls)
    print("ok: transient 503 retried with bounded attempts")


def test_generate_content_does_not_retry_client_errors_and_gives_up():
    bad_calls = []

    def bad_generate(**kwargs):
        bad_calls.append(True)
        raise genai_errors.ClientError(
            400, {"error": {"code": 400, "message": "bad", "status": "INVALID_ARGUMENT"}}
        )

    fake_client = SimpleNamespace(models=SimpleNamespace(generate_content=bad_generate))
    with patch.object(agent, "client", fake_client), \
            patch.object(agent, "GEMINI_RETRY_BASE_DELAY", 0):
        try:
            agent._generate_content(["contents"], "config")
            raise AssertionError("ClientError should not be swallowed")
        except genai_errors.ClientError:
            pass
    assert len(bad_calls) == 1

    down_calls = []

    def down_generate(**kwargs):
        down_calls.append(True)
        raise server_error()

    fake_client = SimpleNamespace(models=SimpleNamespace(generate_content=down_generate))
    with patch.object(agent, "client", fake_client), \
            patch.object(agent, "GEMINI_RETRY_BASE_DELAY", 0):
        try:
            agent._generate_content(["contents"], "config")
            raise AssertionError("Persistent ServerError should surface to chat fallback")
        except genai_errors.ServerError:
            pass
    assert len(down_calls) == agent.GEMINI_MAX_ATTEMPTS
    print("ok: 400 not retried; persistent 503 stops after bounded attempts")


def test_chat_khmer_fallback_on_gemini_outage():
    saved = []

    def boom(contents, config):
        raise server_error()

    with patch.object(agent, "load_history", lambda *a, **k: []), \
            patch.object(agent, "save_message", lambda *a, **k: saved.append(a)), \
            patch.object(agent, "_generate_content", boom):
        reply = agent.chat(
            "តើមានស្បែកជើងទេ?",
            user_id="test-km",
            channel="test",
            language_override="Khmer",
        )

    assert reply == agent.FALLBACK_TEXT
    assert has_khmer(reply)
    assert saved[0][2] == "user" and saved[0][3] == "តើមានស្បែកជើងទេ?"
    assert saved[1][2] == "assistant" and saved[1][3] == agent.FALLBACK_TEXT
    print("ok: Khmer Gemini outage returns and saves Khmer-only fallback")


def test_chat_tool_alert_survives_followup_gemini_failure():
    call = SimpleNamespace(name="check_stock", args={"product_id": "010", "qty": 1})
    first_response = SimpleNamespace(
        function_calls=[call],
        candidates=[
            SimpleNamespace(
                content=types.Content(
                    role="model", parts=[types.Part.from_text(text="checking stock")]
                )
            )
        ],
        text="",
    )
    calls = []

    def fake_generate(contents, config):
        calls.append(True)
        if len(calls) == 1:
            return first_response
        raise server_error()

    def fake_check_stock(product_id, qty):
        return {
            "product_id": product_id,
            "name": "Sandal",
            "requested": qty,
            "available": 0,
            "enough": False,
        }

    saved, alerts = [], []
    with patch.object(agent, "load_history", lambda *a, **k: []), \
            patch.object(agent, "save_message", lambda *a, **k: saved.append(a)), \
            patch.object(agent, "_generate_content", fake_generate), \
            patch.dict(agent.TOOLS, {"check_stock": fake_check_stock}):
        reply = agent.chat(
            "Do you have sandals?",
            user_id="test-en",
            channel="test",
            language_override="English",
            on_manager_alert=alerts.append,
        )

    assert reply == agent.FALLBACK_TEXT_EN
    assert not has_khmer(reply)
    assert saved[-1][2] == "assistant" and saved[-1][3] == agent.FALLBACK_TEXT_EN
    assert len(alerts) == 1
    assert alerts[0]["type"] == "out_of_stock"
    assert alerts[0]["product_id"] == "010"
    print("ok: English fallback after tool failure still emits out-of-stock alert")


async def test_telegram_sends_localized_fallback_when_agent_raises():
    os.environ["MANAGER_CHAT_ID"] = "999"
    sent = []

    def failing_agent(*args, **kwargs):
        raise RuntimeError("gemini unavailable")

    async def fake_send(chat_id, text, reply_markup=None):
        sent.append((chat_id, text, reply_markup))
        return FakeResponse()

    tb._last_language.clear()
    with patch.object(tb, "agent_chat", failing_agent), \
            patch.object(tb, "send_message", fake_send), \
            patch.object(tb, "send_mentioned_product_photos", fake_mention_photos):
        await tb.handle_update({
            "update_id": 950001,
            "message": {
                "chat": {"id": 555},
                "from": {"id": 555, "language_code": "en"},
                "text": "Hello, do you have shoes?",
            },
        })
        await tb.handle_update({
            "update_id": 950002,
            "message": {
                "chat": {"id": 556},
                "from": {"id": 556, "language_code": "km"},
                "text": "សួស្តី តើមានស្បែកជើងទេ?",
            },
        })

    assert sent[0] == (555, tb.FALLBACK_TEXT_EN, None)
    assert not has_khmer(sent[0][1])
    assert sent[1] == (556, tb.FALLBACK_TEXT, None)
    assert has_khmer(sent[1][1])
    print("ok: Telegram bot sends localized fallback on agent exception")


async def main():
    test_generate_content_retries_transient_errors()
    test_generate_content_does_not_retry_client_errors_and_gives_up()
    test_chat_khmer_fallback_on_gemini_outage()
    test_chat_tool_alert_survives_followup_gemini_failure()
    await test_telegram_sends_localized_fallback_when_agent_raises()
    print("\nAll agent resilience tests passed")


if __name__ == "__main__":
    asyncio.run(main())
