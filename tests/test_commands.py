import asyncio
from unittest.mock import patch

import app.telegram_bot as tb

HEADERS = ["product_id", "name", "category", "price", "stock", "reserved", "image_url", "description"]
ROWS = [
    ["001", "Nike Air Zoom size 42", "shoes", "120", "3", "0", "", ""],
    ["010", "Sandal", "shoes", "20", "0", "0", "", ""],
]


class FakeWS:
    def __init__(self):
        self.updates = []

    def get_all_values(self):
        return [HEADERS] + [list(r) for r in ROWS]

    def update_cell(self, row, col, value):
        self.updates.append((row, col, value))


class FakeSheet:
    def __init__(self, ws):
        self.ws = ws

    def worksheet(self, name):
        assert name == "Products"
        return self.ws


class FakeResponse:
    def __init__(self, status_code=200, text="ok"):
        self.status_code = status_code
        self.text = text


async def run_case(text, chat_id="555", manager="999"):
    sent = []
    ws = FakeWS()

    async def fake_send(chat_id, text, reply_markup=None):
        sent.append(text)
        return FakeResponse()

    with patch.object(tb, "send_message", fake_send), \
            patch.object(tb, "get_sheet", lambda: FakeSheet(ws)), \
            patch.object(tb, "_manager_chat_id", lambda: manager):
        await tb._process_user_text(chat_id, text)
    return sent, ws.updates


async def test_id_command_case_insensitive():
    sent, _ = await run_case("/Id", chat_id="555")
    assert sent == ["Your chat ID is: 555"], sent
    print("ok: /Id works case-insensitively")


async def test_set_stock_requires_manager():
    sent, updates = await run_case("/set_stock 010 10", chat_id="555", manager="999")
    assert "Not authorized" in sent[0], sent
    assert updates == []
    print("ok: /set_stock blocked for non-manager")


async def test_set_stock_by_id():
    sent, updates = await run_case("/SET_STOCK 010 10", chat_id="999", manager="999")
    assert updates == [(3, 5, 10)], updates
    assert "Stock updated" in sent[0] and "Sandal" in sent[0]
    print("ok: /set_stock by id updates stock (case-insensitive)")


async def test_set_stock_by_name_khmer_digits():
    sent, updates = await run_case("/set_stock sandal ១០", chat_id="999", manager="999")
    assert updates == [(3, 5, 10)], updates
    print("ok: /set_stock by name with Khmer digits")


async def test_set_stock_ambiguous_and_missing():
    sent, updates = await run_case("/set_stock Nike 10", chat_id="999", manager="999")
    # only one product starts with "Nike" in the fake data, so it matches
    assert updates == [(2, 5, 10)], updates
    sent, updates = await run_case("/set_stock Unknown 10", chat_id="999", manager="999")
    assert "not found" in sent[0].lower()
    assert updates == []
    print("ok: /set_stock handles name match and unknown product")


async def main():
    await test_id_command_case_insensitive()
    await test_set_stock_requires_manager()
    await test_set_stock_by_id()
    await test_set_stock_by_name_khmer_digits()
    await test_set_stock_ambiguous_and_missing()
    print("\nAll command tests passed")


if __name__ == "__main__":
    asyncio.run(main())
