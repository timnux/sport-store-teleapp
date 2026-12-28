import asyncio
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


async def test_contact_keyboard_shown_when_form_needed():
    sent, calls = [], []

    def fake_agent_chat(text, user_id, channel, on_order_created=None,
                        on_customer_form_needed=None, language_override=None,
                        on_manager_alert=None):
        calls.append((text, language_override))
        if on_customer_form_needed:
            on_customer_form_needed()
        return "Please share your phone number and delivery address."

    async def fake_send(chat_id, text, reply_markup=None):
        sent.append((chat_id, text, reply_markup))
        return FakeResponse()

    tb._last_language.clear()
    with patch.object(tb, "agent_chat", fake_agent_chat), \
            patch.object(tb, "send_message", fake_send), \
            patch.object(tb, "send_mentioned_product_photos", fake_mention_photos):
        await tb.handle_update({
            "update_id": 930001,
            "message": {"chat": {"id": 555}, "from": {"id": 555}, "text": "I want to buy Nike size 42"},
        })

    assert calls == [("I want to buy Nike size 42", None)]
    assert len(sent) == 1
    markup = sent[0][2]
    rows = markup["keyboard"]
    assert rows[0][0]["request_contact"] is True
    assert rows[1][0]["request_location"] is True
    assert "Share phone" in rows[0][0]["text"]
    assert tb._last_language["555"] == "English"
    print("ok: contact/location keyboard shown when details are missing")


async def test_keyboard_shown_when_reply_asks_for_phone_or_address():
    sent = []

    def fake_agent_chat(text, user_id, channel, on_order_created=None,
                        on_customer_form_needed=None, language_override=None,
                        on_manager_alert=None):
        return ("Could you please provide your full name, phone number, "
                "and delivery address so we can proceed with your order?")

    async def fake_send(chat_id, text, reply_markup=None):
        sent.append((chat_id, text, reply_markup))
        return FakeResponse()

    tb._last_language.clear()
    with patch.object(tb, "agent_chat", fake_agent_chat), \
            patch.object(tb, "send_message", fake_send), \
            patch.object(tb, "send_mentioned_product_photos", fake_mention_photos):
        await tb.handle_update({
            "update_id": 930051,
            "message": {"chat": {"id": 555}, "from": {"id": 555}, "text": "I want to buy Nike size 42"},
        })

    markup = sent[0][2]
    rows = markup["keyboard"]
    assert rows[0][0]["request_contact"] is True
    assert rows[1][0]["request_location"] is True
    print("ok: keyboard shown when reply asks for phone/address without tool call")


async def test_shared_contact_and_location_keep_khmer_language():
    sent, calls = [], []

    def fake_agent_chat(text, user_id, channel, on_order_created=None,
                        on_customer_form_needed=None, language_override=None,
                        on_manager_alert=None):
        calls.append((text, language_override))
        return "សូមបញ្ជាក់ព័ត៌មានបន្ថែម។"

    async def fake_send(chat_id, text, reply_markup=None):
        sent.append((chat_id, text, reply_markup))
        return FakeResponse()

    tb._last_language.clear()
    tb._last_language["555"] = "Khmer"
    with patch.object(tb, "agent_chat", fake_agent_chat), \
            patch.object(tb, "send_message", fake_send), \
            patch.object(tb, "send_mentioned_product_photos", fake_mention_photos):
        await tb.handle_update({
            "update_id": 930101,
            "message": {
                "chat": {"id": 555},
                "from": {"id": 555, "language_code": "km"},
                "contact": {"phone_number": "+85512345678", "first_name": "Sokha"},
            },
        })
        assert len(calls) == 1
        text, lang = calls[0]
        assert lang == "Khmer"
        assert "+85512345678" in text
        assert any("\u1780" <= ch <= "\u17ff" for ch in text)

        await tb.handle_update({
            "update_id": 930102,
            "message": {
                "chat": {"id": 555},
                "from": {"id": 555, "language_code": "km"},
                "location": {"latitude": 11.5564, "longitude": 104.9282},
            },
        })
        assert len(calls) == 2
        text, lang = calls[1]
        assert lang == "Khmer"
        assert "https://maps.google.com/?q=11.5564,104.9282" in text
        assert any("\u1780" <= ch <= "\u17ff" for ch in text)

    print("ok: shared contact and map location become Khmer user messages")


async def test_keyboard_removed_after_details_complete():
    sent = []

    def fake_agent_chat(text, user_id, channel, on_order_created=None,
                        on_customer_form_needed=None, language_override=None,
                        on_manager_alert=None):
        return "Here is your order summary."

    async def fake_send(chat_id, text, reply_markup=None):
        sent.append((chat_id, text, reply_markup))
        return FakeResponse()

    tb._last_language.clear()
    with patch.object(tb, "agent_chat", fake_agent_chat), \
            patch.object(tb, "send_message", fake_send), \
            patch.object(tb, "send_mentioned_product_photos", fake_mention_photos):
        await tb.handle_update({
            "update_id": 930201,
            "message": {"chat": {"id": 555}, "from": {"id": 555}, "text": "yes"},
        })

    assert sent[0][2] == {"remove_keyboard": True}
    print("ok: keyboard removed when no more details are needed")


async def main():
    await test_contact_keyboard_shown_when_form_needed()
    await test_keyboard_shown_when_reply_asks_for_phone_or_address()
    await test_shared_contact_and_location_keep_khmer_language()
    await test_keyboard_removed_after_details_complete()
    print("\nAll customer form tests passed")


if __name__ == "__main__":
    asyncio.run(main())
