import asyncio
import os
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


async def test_voice_is_transcribed_and_sent_to_agent():
    os.environ["MANAGER_CHAT_ID"] = "999"
    sent, agent_calls = [], []

    async def fake_download(file_id):
        assert file_id == "voice-file-1"
        return b"fake-ogg-audio"

    def fake_transcribe(audio_bytes, mime_type="audio/ogg"):
        assert audio_bytes == b"fake-ogg-audio"
        assert mime_type == "audio/ogg"
        return "Do you have Nike shoes in size 42?"

    order = {
        "order_id": "001",
        "customer_id": "003",
        "items": [{"product_id": "001", "name": "Nike Air Zoom size 42",
                   "qty": 1, "unit_price": 120, "subtotal": 120}],
        "total": 120.0,
        "status": "pending",
        "channel": "telegram",
        "customer_chat_id": "555",
        "language": "English",
        "customer": {"name": "Sokha Chan", "phone": "012345678", "address": "Phnom Penh"},
    }

    def fake_agent_chat(text, user_id, channel, on_order_created,
                        on_customer_form_needed=None, language_override=None,
                        on_manager_alert=None):
        agent_calls.append((text, user_id, channel))
        on_order_created(order)
        return "Order created."

    async def fake_send(chat_id, text, reply_markup=None):
        sent.append((chat_id, text, reply_markup))
        return FakeResponse()

    with patch.object(tb, "download_telegram_file", fake_download), \
            patch.object(tb, "transcribe_audio", fake_transcribe), \
            patch.object(tb, "agent_chat", fake_agent_chat), \
            patch.object(tb, "send_message", fake_send), \
            patch.object(tb, "send_mentioned_product_photos", fake_mention_photos):
        await tb.handle_update({
            "update_id": 920001,
            "message": {
                "chat": {"id": 555, "type": "private"},
                "from": {"id": 555, "language_code": "en"},
                "voice": {"file_id": "voice-file-1", "mime_type": "audio/ogg", "duration": 3},
            },
        })

    assert agent_calls == [("Do you have Nike shoes in size 42?", "555", "telegram")]
    assert len(sent) == 2
    assert sent[0] == (555, "Order created.", {"remove_keyboard": True})
    assert str(sent[1][0]) == "999"
    buttons = sent[1][2]["inline_keyboard"][0]
    assert [b["callback_data"] for b in buttons] == ["confirm:001", "reject:001"]
    print("ok: voice transcribed, agent replies, manager notified on order")


async def test_voice_empty_transcript_uses_fallback_language():
    sent, agent_called = [], []

    async def fake_download(file_id):
        return b"silence"

    def fake_transcribe(audio_bytes, mime_type="audio/ogg"):
        return ""

    def fake_agent_chat(*args, **kwargs):
        agent_called.append(True)
        return "should not be called"

    async def fake_send(chat_id, text, reply_markup=None):
        sent.append((chat_id, text, reply_markup))
        return FakeResponse()

    with patch.object(tb, "download_telegram_file", fake_download), \
            patch.object(tb, "transcribe_audio", fake_transcribe), \
            patch.object(tb, "agent_chat", fake_agent_chat), \
            patch.object(tb, "send_message", fake_send), \
            patch.object(tb, "send_mentioned_product_photos", fake_mention_photos):
        await tb.handle_update({
            "update_id": 920101,
            "message": {
                "chat": {"id": 555, "type": "private"},
                "from": {"id": 555, "language_code": "km"},
                "voice": {"file_id": "voice-file-2", "mime_type": "audio/ogg"},
            },
        })

    assert not agent_called
    assert len(sent) == 1 and sent[0][0] == 555
    assert has_khmer(sent[0][1])
    assert sent[0][1] == tb.VOICE_EMPTY_TEXT["Khmer"]
    print("ok: empty voice transcript gets Khmer fallback for km users")


async def test_voice_transcription_error_gets_fallback():
    sent, agent_called = [], []

    async def fake_download(file_id):
        return b"bad-audio"

    def fake_transcribe(audio_bytes, mime_type="audio/ogg"):
        raise RuntimeError("transcription failed")

    def fake_agent_chat(*args, **kwargs):
        agent_called.append(True)
        return "should not be called"

    async def fake_send(chat_id, text, reply_markup=None):
        sent.append((chat_id, text, reply_markup))
        return FakeResponse()

    with patch.object(tb, "download_telegram_file", fake_download), \
            patch.object(tb, "transcribe_audio", fake_transcribe), \
            patch.object(tb, "agent_chat", fake_agent_chat), \
            patch.object(tb, "send_message", fake_send), \
            patch.object(tb, "send_mentioned_product_photos", fake_mention_photos):
        await tb.handle_update({
            "update_id": 920201,
            "message": {
                "chat": {"id": 555, "type": "private"},
                "from": {"id": 555, "language_code": "en"},
                "voice": {"file_id": "voice-file-3", "mime_type": "audio/ogg"},
            },
        })

    assert not agent_called
    assert len(sent) == 1 and sent[0][1] == tb.VOICE_ERROR_TEXT["English"]
    print("ok: transcription failure gets polite fallback")


async def main():
    await test_voice_is_transcribed_and_sent_to_agent()
    await test_voice_empty_transcript_uses_fallback_language()
    await test_voice_transcription_error_gets_fallback()
    print("\nAll voice tests passed")


if __name__ == "__main__":
    asyncio.run(main())
