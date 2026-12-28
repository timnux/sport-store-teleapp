import asyncio
import os
from unittest.mock import patch

import app.state_store as state_store
import app.telegram_bot as tb
from app.agent import _out_of_stock_event
from app.order_flow import CURRENT_CONTEXT, request_human_handoff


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


async def test_out_of_stock_alert_sent_to_manager():
    os.environ["MANAGER_CHAT_ID"] = "999"
    sent = []

    def fake_agent_chat(text, user_id, channel, on_order_created=None,
                        on_customer_form_needed=None, language_override=None,
                        on_manager_alert=None):
        if on_manager_alert:
            on_manager_alert({
                "type": "out_of_stock",
                "product_id": "010",
                "name": "Sandal",
                "requested": 1,
                "available": 0,
            })
        return "Sorry, the Sandal is out of stock right now."

    logged = []

    def fake_log(alert_type, channel, chat_id, reason, message):
        logged.append((alert_type, channel, chat_id, reason, message))

    async def fake_send(chat_id, text, reply_markup=None):
        sent.append((chat_id, text, reply_markup))
        return FakeResponse()

    tb._last_language.clear()
    with patch.object(tb, "agent_chat", fake_agent_chat), \
            patch.object(tb, "send_message", fake_send), \
            patch.object(tb, "send_mentioned_product_photos", fake_mention_photos), \
            patch("app.alerts.log_alert", fake_log):
        await tb.handle_update({
            "update_id": 940001,
            "message": {"chat": {"id": 555}, "from": {"id": 555}, "text": "Do you have sandals?"},
        })

    assert len(sent) == 2
    assert sent[0][0] == 555 and "out of stock" in sent[0][1]
    assert str(sent[1][0]) == "999"
    alert = sent[1][1]
    assert "Out of stock request" in alert
    assert "Sandal (010) x 1" in alert
    assert "Available: 0" in alert
    assert "Do you have sandals?" in alert
    assert "Should we restock this item" in alert
    assert len(logged) == 1, logged
    assert logged[0][0] == "out_of_stock" and logged[0][1] == "telegram"
    assert str(logged[0][2]) == "555"
    assert "Sandal (010) x 1" in logged[0][3]
    assert logged[0][4] == "Do you have sandals?"
    print("ok: out-of-stock request notifies manager and logs alert")


async def test_handoff_keyword_khmer_skips_ai_and_notifies_manager():
    os.environ["MANAGER_CHAT_ID"] = "999"
    sent, ai_calls, cleared = [], [], []

    def fake_agent_chat(*args, **kwargs):
        ai_calls.append(True)
        return "AI should not be called"

    def fake_clear_draft(conversation_id):
        cleared.append(conversation_id)

    async def fake_send(chat_id, text, reply_markup=None):
        sent.append((chat_id, text, reply_markup))
        return FakeResponse()

    logged = []

    def fake_log(alert_type, channel, chat_id, reason, message):
        logged.append((alert_type, channel, chat_id, reason, message))

    tb._last_language.clear()
    with patch.object(tb, "agent_chat", fake_agent_chat), \
            patch.object(tb, "clear_draft", fake_clear_draft), \
            patch.object(tb, "send_message", fake_send), \
            patch.object(tb, "send_mentioned_product_photos", fake_mention_photos), \
            patch("app.alerts.log_alert", fake_log):
        await tb.handle_update({
            "update_id": 940101,
            "message": {
                "chat": {"id": 555},
                "from": {"id": 555, "language_code": "km"},
                "text": "ខ្ញុំចង់និយាយជាមួយម្ចាស់ហាង",
            },
        })

    assert not ai_calls, "AI sales flow must stop for human handoff"
    assert cleared == ["telegram:555"]
    assert len(sent) == 2
    assert sent[0][0] == 555 and has_khmer(sent[0][1])
    assert "ម្ចាស់ហាង" in sent[0][1]
    assert str(sent[1][0]) == "999"
    alert = sent[1][1]
    assert "needs a human" in alert
    assert "555" in alert
    assert "ខ្ញុំចង់និយាយជាមួយម្ចាស់ហាង" in alert
    assert "keyword: ម្ចាស់ហាង" in alert
    assert len(logged) == 1 and logged[0][0] == "handoff", logged
    assert logged[0][4] == "ខ្ញុំចង់និយាយជាមួយម្ចាស់ហាង"
    print("ok: Khmer human-handoff keyword stops AI and notifies manager")


async def test_handoff_ai_tool_alert_sent_to_manager():
    os.environ["MANAGER_CHAT_ID"] = "999"
    sent = []

    def fake_agent_chat(text, user_id, channel, on_order_created=None,
                        on_customer_form_needed=None, language_override=None,
                        on_manager_alert=None):
        if on_manager_alert:
            on_manager_alert({"type": "human_handoff", "reason": "broken item complaint"})
        return "I have informed our manager. They will contact you shortly."

    async def fake_send(chat_id, text, reply_markup=None):
        sent.append((chat_id, text, reply_markup))
        return FakeResponse()

    logged = []

    def fake_log(alert_type, channel, chat_id, reason, message):
        logged.append((alert_type, channel, chat_id, reason, message))

    tb._last_language.clear()
    with patch.object(tb, "agent_chat", fake_agent_chat), \
            patch.object(tb, "send_message", fake_send), \
            patch.object(tb, "send_mentioned_product_photos", fake_mention_photos), \
            patch("app.alerts.log_alert", fake_log):
        await tb.handle_update({
            "update_id": 940201,
            "message": {"chat": {"id": 555}, "from": {"id": 555}, "text": "My item arrived damaged, I want help"},
        })

    assert len(sent) == 2
    assert sent[0][0] == 555
    assert str(sent[1][0]) == "999"
    assert "broken item complaint" in sent[1][1]
    assert "needs a human" in sent[1][1]
    assert len(logged) == 1 and logged[0][0] == "handoff", logged
    print("ok: AI handoff tool alert reaches manager and logs alert")


def test_request_human_handoff_tool_sets_context():
    ctx = {"conversation_id": "telegram:555"}
    token = CURRENT_CONTEXT.set(ctx)
    try:
        result = request_human_handoff("wants owner")
    finally:
        CURRENT_CONTEXT.reset(token)
    assert result["success"] is True
    assert ctx["handoff_requested"] == {"reason": "wants owner"}
    print("ok: request_human_handoff sets context flag")


def test_out_of_stock_event_extraction():
    zero = _out_of_stock_event("check_stock", {
        "product_id": "010", "name": "Sandal", "requested": 1,
        "available": 0, "enough": False,
    })
    assert zero and zero["type"] == "out_of_stock" and zero["name"] == "Sandal"
    partial = _out_of_stock_event("check_stock", {
        "product_id": "010", "name": "Sandal", "requested": 5,
        "available": 2, "enough": False,
    })
    assert partial is None
    not_found = _out_of_stock_event("check_stock", {"error": "Product 'x' not found"})
    assert not_found is None
    order_fail = _out_of_stock_event("prepare_order", {
        "success": False, "error": "Not enough stock for Sandal",
        "product_id": "010", "name": "Sandal", "requested": 1, "available": 0,
    })
    assert order_fail and order_fail["type"] == "out_of_stock"
    assert _out_of_stock_event("prepare_order", {"success": True}) is None
    print("ok: out-of-stock extraction handles zero, partial, and errors")


async def main():
    await test_out_of_stock_alert_sent_to_manager()
    await test_handoff_keyword_khmer_skips_ai_and_notifies_manager()
    await test_handoff_ai_tool_alert_sent_to_manager()
    test_request_human_handoff_tool_sets_context()
    test_out_of_stock_event_extraction()
    print("\nAll Step 7 tests passed")


if __name__ == "__main__":
    asyncio.run(main())
