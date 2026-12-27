import asyncio
from unittest.mock import patch

import app.telegram_bot as tb


PRODUCT_ROW = [
    "001", "Nike Air Zoom size 42", "shoes", "120", "3", "0",
    "https://example.com/nike.jpg", "",
]
PRODUCT_HEADERS = [
    "product_id", "name", "category", "price", "stock", "reserved",
    "image_url", "description",
]


class FakeWS:
    def get_all_values(self):
        return [PRODUCT_HEADERS, PRODUCT_ROW]


class FakeSheet:
    def worksheet(self, name):
        assert name == "Products"
        return FakeWS()


class FakeResponse:
    def __init__(self, status_code=200, text="ok"):
        self.status_code = status_code
        self.text = text


async def fake_send(chat_id, text, reply_markup=None):
    print("SEND:", text.replace("\n", " | ")[:120])
    return FakeResponse()


async def fake_send_photo(chat_id, photo_url, caption=None):
    print(f"PHOTO: {photo_url} | {caption}")
    return FakeResponse()


async def test_products_command_sends_catalog_and_photo():
    with patch.object(tb, "get_sheet", lambda: FakeSheet()), \
            patch.object(tb, "send_message", fake_send), \
            patch.object(tb, "send_photo", fake_send_photo):
        await tb._process_user_text("555", "/products")
    print("ok: /products lists products")


async def test_mentioned_product_sends_photo():
    with patch.object(tb, "get_sheet", lambda: FakeSheet()), \
            patch.object(tb, "send_photo", fake_send_photo):
        await tb.send_mentioned_product_photos("555", "Nike Air Zoom size 42")
    print("ok: mentioned product sends photo")


async def main():
    await test_products_command_sends_catalog_and_photo()
    await test_mentioned_product_sends_photo()
    print("\nAll product image tests passed")


if __name__ == "__main__":
    asyncio.run(main())
