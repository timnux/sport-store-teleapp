import asyncio
import os
import re
from unittest.mock import patch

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


def has_latin(text):
    return bool(re.search(r"[A-Za-z]", str(text)))


class FakeOrderBackend:
    def __init__(self, state="pending", stock=3, reserved=1, language="English",
                 customer_chat_id="555", channel="telegram"):
        self.state = state
        self.stock = stock
        self.reserved = reserved
        self.language = language
        self.customer_chat_id = customer_chat_id
        self.channel = channel
        self.stock_updates = 0

    def recipient(self, order_id):
        return {
            "order_id": order_id,
            "items": [{"product_id": "001", "name": "Nike Air Zoom size 42",
                       "qty": 1, "unit_price": 120, "subtotal": 120}],
            "customer_chat_id": self.customer_chat_id,
            "channel": self.channel,
            "language": self.language,
            "total": 120.0,
        }

    def update_order_status(self, order_id, status):
        new_status = str(status or "").lower()
        if self.state == new_status:
            return {
                "success": False,
                "already": True,
                "status": self.state,
                "error": f"Order is already {self.state}",
                **self.recipient(order_id),
            }
        if self.state != "pending":
            return {
                "success": False,
                "status": self.state,
                "error": f"Cannot update order in status '{self.state}'",
                **self.recipient(order_id),
            }
        self.state = new_status
        self.stock_updates += 1
        if new_status == "confirmed":
            self.stock -= 1
            self.reserved -= 1
        else:
            self.reserved -= 1
        return {"success": True, "status": new_status, **self.recipient(order_id)}


def make_callback_update(update_id, data, chat_id=999, reply_markup=None):
    message = {
        "chat": {"id": chat_id},
        "message_id": 10,
        "text": "🛒 New pending order #001\nTotal: $120",
    }
    if reply_markup is None:
        reply_markup = tb.manager_keyboard("001")
    message["reply_markup"] = reply_markup
    return {
        "update_id": update_id,
        "callback_query": {
            "id": f"cb-{update_id}",
            "data": data,
            "from": {"id": chat_id},
            "message": message,
        },
    }


async def test_manager_notified_on_new_order():
    os.environ["MANAGER_CHAT_ID"] = "999"
    sent = []

    async def fake_send(chat_id, text, reply_markup=None):
        sent.append((chat_id, text, reply_markup))
        return FakeResponse()

    order = {
        "order_id": "001",
        "customer_id": "003",
        "items": [{"product_id": "001", "name": "Nike Air Zoom size 42",
                   "qty": 1, "unit_price": 120, "subtotal": 120}],
        "total": 120.0,
        "status": "pending",
        "channel": "telegram",
        "customer_chat_id": "555",
        "language": "Khmer",
        "customer": {"name": "Sokha Chan", "phone": "012345678", "address": "Phnom Penh"},
        "summary": {"items": [{"product_id": "001", "name": "Nike Air Zoom size 42",
                               "qty": 1, "unit_price": 120, "subtotal": 120}], "total": 120.0},
    }

    def fake_agent_chat(text, user_id, channel, on_order_created,
                        on_customer_form_needed=None, language_override=None,
                        on_manager_alert=None):
        on_order_created(order)
        return "Order created."

    with patch.object(tb, "send_message", fake_send), \
            patch.object(tb, "send_mentioned_product_photos", fake_mention_photos), \
            patch.object(tb, "agent_chat", fake_agent_chat):
        await tb.handle_update({
            "update_id": 910001,
            "message": {"chat": {"id": 555}, "text": "yes"},
        })

    assert len(sent) == 2, sent
    assert sent[0][0] == 555 and sent[0][1] == "Order created."
    manager_chat, manager_text, markup = sent[1]
    assert str(manager_chat) == "999"
    assert "New pending order #001" in manager_text
    assert "Sokha Chan" in manager_text
    assert "Total: $120" in manager_text
    buttons = markup["inline_keyboard"][0]
    assert [b["callback_data"] for b in buttons] == ["confirm:001", "reject:001"]
    print("ok: manager notification with Confirm/Reject buttons")


async def test_confirm_deducts_stock_once_and_messages_khmer_customer():
    os.environ["MANAGER_CHAT_ID"] = "999"
    backend = FakeOrderBackend(language="Khmer")
    sent, answers, edits = [], [], []

    async def fake_send(chat_id, text, reply_markup=None):
        sent.append((chat_id, text, reply_markup))
        return FakeResponse()

    async def fake_answer(callback_id, text="", show_alert=False):
        answers.append((callback_id, text, show_alert))
        return FakeResponse()

    async def fake_edit(chat_id, message_id, text, reply_markup=None):
        edits.append((chat_id, message_id, text, reply_markup))
        return FakeResponse()

    with patch.object(tb, "update_order_status", backend.update_order_status), \
            patch.object(tb, "send_message", fake_send), \
            patch.object(tb, "send_mentioned_product_photos", fake_mention_photos), \
            patch.object(tb, "answer_callback_query", fake_answer), \
            patch.object(tb, "edit_message_text", fake_edit):
        first = make_callback_update(910101, "confirm:001")
        await tb.handle_update(first)

        assert backend.state == "confirmed"
        assert backend.stock == 2 and backend.reserved == 0
        assert backend.stock_updates == 1
        assert len(sent) == 1
        customer_chat, customer_text, _ = sent[0]
        assert str(customer_chat) == "555"
        assert "#001" in customer_text and has_khmer(customer_text)
        assert not has_latin(customer_text), customer_text
        assert "Confirmed" in edits[0][2]
        assert edits[0][3] == {"inline_keyboard": []}
        assert answers[-1][1].startswith("Order #001 confirmed")

        # Double click: same action delivered again (new update_id, buttons still shown).
        await tb.handle_update(make_callback_update(910102, "confirm:001"))
        assert backend.state == "confirmed"
        assert backend.stock == 2 and backend.reserved == 0
        assert backend.stock_updates == 1
        assert len(sent) == 1, "customer must not be messaged twice"
        assert "already confirmed" in answers[-1][1]

        # Duplicate Telegram delivery of the exact same update_id is ignored.
        await tb.handle_update(first)
        assert len(answers) == 2
        assert len(sent) == 1

    print("ok: Confirm deducts stock once, Khmer customer message, double-click idempotent")


async def test_reject_releases_reserved_and_sends_apology():
    os.environ["MANAGER_CHAT_ID"] = "999"
    backend = FakeOrderBackend(language="English")
    sent, answers, edits = [], [], []

    async def fake_send(chat_id, text, reply_markup=None):
        sent.append((chat_id, text, reply_markup))
        return FakeResponse()

    async def fake_answer(callback_id, text="", show_alert=False):
        answers.append((callback_id, text, show_alert))
        return FakeResponse()

    async def fake_edit(chat_id, message_id, text, reply_markup=None):
        edits.append((chat_id, message_id, text, reply_markup))
        return FakeResponse()

    with patch.object(tb, "update_order_status", backend.update_order_status), \
            patch.object(tb, "send_message", fake_send), \
            patch.object(tb, "send_mentioned_product_photos", fake_mention_photos), \
            patch.object(tb, "answer_callback_query", fake_answer), \
            patch.object(tb, "edit_message_text", fake_edit):
        await tb.handle_update(make_callback_update(910201, "reject:001"))
        assert backend.state == "rejected"
        assert backend.stock == 3 and backend.reserved == 0
        assert backend.stock_updates == 1
        assert len(sent) == 1
        assert str(sent[0][0]) == "555"
        assert "Sorry" in sent[0][1] and "#001" in sent[0][1]
        assert not has_khmer(sent[0][1])
        assert "Rejected" in edits[0][2]
        assert answers[-1][1].startswith("Order #001 rejected")

        await tb.handle_update(make_callback_update(910202, "reject:001"))
        assert backend.stock_updates == 1
        assert backend.stock == 3 and backend.reserved == 0
        assert len(sent) == 1
        assert "already rejected" in answers[-1][1]

    print("ok: Reject releases reserved stock, English apology, double-click idempotent")


async def test_confirm_then_reject_is_blocked():
    os.environ["MANAGER_CHAT_ID"] = "999"
    backend = FakeOrderBackend(state="confirmed", stock=2, reserved=0, language="English")
    sent, answers, edits = [], [], []

    async def fake_send(chat_id, text, reply_markup=None):
        sent.append((chat_id, text, reply_markup))
        return FakeResponse()

    async def fake_answer(callback_id, text="", show_alert=False):
        answers.append((callback_id, text, show_alert))
        return FakeResponse()

    async def fake_edit(chat_id, message_id, text, reply_markup=None):
        edits.append((chat_id, message_id, text, reply_markup))
        return FakeResponse()

    with patch.object(tb, "update_order_status", backend.update_order_status), \
            patch.object(tb, "send_message", fake_send), \
            patch.object(tb, "send_mentioned_product_photos", fake_mention_photos), \
            patch.object(tb, "answer_callback_query", fake_answer), \
            patch.object(tb, "edit_message_text", fake_edit):
        await tb.handle_update(make_callback_update(910301, "reject:001"))
        assert backend.state == "confirmed"
        assert backend.stock == 2 and backend.reserved == 0
        assert backend.stock_updates == 0
        assert len(sent) == 0
        assert answers[-1][2] is True
        assert "Cannot update order in status 'confirmed'" in answers[-1][1]
        assert len(edits) == 1 and "Order confirmed" in edits[0][2]

    print("ok: Reject after Confirm is blocked without stock/customer side effects")


async def test_unauthorized_callback_is_ignored():
    os.environ["MANAGER_CHAT_ID"] = "999"
    backend = FakeOrderBackend()
    sent, answers, edits = [], [], []

    async def fake_send(chat_id, text, reply_markup=None):
        sent.append((chat_id, text, reply_markup))
        return FakeResponse()

    async def fake_answer(callback_id, text="", show_alert=False):
        answers.append((callback_id, text, show_alert))
        return FakeResponse()

    async def fake_edit(chat_id, message_id, text, reply_markup=None):
        edits.append((chat_id, message_id, text, reply_markup))
        return FakeResponse()

    with patch.object(tb, "update_order_status", backend.update_order_status), \
            patch.object(tb, "send_message", fake_send), \
            patch.object(tb, "send_mentioned_product_photos", fake_mention_photos), \
            patch.object(tb, "answer_callback_query", fake_answer), \
            patch.object(tb, "edit_message_text", fake_edit):
        await tb.handle_update(make_callback_update(910401, "confirm:001", chat_id=123))
        assert backend.state == "pending"
        assert backend.stock_updates == 0
        assert len(sent) == 0 and len(edits) == 0
        assert answers[-1][1] == "Not authorized."

    print("ok: unauthorized callback is rejected")


async def main():
    await test_manager_notified_on_new_order()
    await test_confirm_deducts_stock_once_and_messages_khmer_customer()
    await test_reject_releases_reserved_and_sends_apology()
    await test_confirm_then_reject_is_blocked()
    await test_unauthorized_callback_is_ignored()
    print("\nAll Step 6 manager flow tests passed")


if __name__ == "__main__":
    asyncio.run(main())
