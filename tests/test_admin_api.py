import asyncio
import hashlib
import hmac
import json
import os
import time
from datetime import datetime, timedelta, timezone
from unittest.mock import patch
from urllib.parse import urlencode

import gspread
from fastapi.testclient import TestClient

import app.admin_api as admin_api
import app.alerts as alerts
import app.main as main_module
import app.payments as payments
import app.storage as storage
import app.telegram_bot as tb
import app.tools as tools
from app.alerts import ALERT_HEADERS
from app.telegram_auth import InitDataError, verify_init_data

BOT_TOKEN = "test-bot-token"
MANAGER_ID = 6054288106
R2_ENV = {
    "R2_ACCOUNT_ID": "d80a56be38af69eba7b9cd707099d947",
    "R2_BUCKET": "sport-store",
    "R2_ACCESS_KEY_ID": "test-access-key",
    "R2_SECRET_ACCESS_KEY": "test-secret-key",
    "R2_PUBLIC_BASE_URL": "https://pub-3c100f76f2704a3c958a4a262671b595.r2.dev",
}

PRODUCT_HEADERS = [
    "product_id", "name", "category", "price", "stock", "reserved",
    "image_url", "description",
]
PRODUCT_ROWS = [
    ["001", "Nike Air Zoom size 42", "shoes", "120", "3", "1", "", ""],
    ["002", "Adidas Ultraboost size 42", "shoes", "140", "2", "2", "", ""],
    ["010", "Sandal", "shoes", "20", "10", "2", "", ""],
]
CUSTOMER_HEADERS = ["customer_id", "name", "phone", "address", "channel", "created_at"]
CUSTOMER_ROWS = [
    ["001", "Sokha Chan", "012345678", "Phnom Penh", "telegram", "2026-12-27T01:00:00Z"],
    ["002", "Dara Web", "098765432", "Siem Reap", "web", "2026-12-27T02:00:00Z"],
]
ORDER_HEADERS = [
    "order_id", "customer_id", "items", "total", "status", "created_at",
    "channel", "customer_chat_id", "language",
]


def _today(hour):
    day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    return f"{day}T{hour:02d}:00:00Z"


def _yesterday():
    return (datetime.now(timezone.utc) - timedelta(days=1)).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )


def _items(product_id, name, qty, unit_price):
    return json.dumps([
        {
            "product_id": product_id,
            "name": name,
            "qty": qty,
            "unit_price": unit_price,
            "subtotal": unit_price * qty,
        }
    ])


ORDER_ROWS = [
    ["001", "001", _items("001", "Nike Air Zoom size 42", 1, 120), "120", "pending",
     _today(2), "telegram", "555001", "English"],
    ["002", "002", _items("010", "Sandal", 2, 20), "40", "pending",
     _today(3), "web", "", "English"],
    ["003", "001", _items("010", "Sandal", 1, 20), "20", "confirmed",
     _today(4), "telegram", "555001", "Khmer"],
    ["004", "002", _items("001", "Nike Air Zoom size 42", 1, 120), "120", "rejected",
     _yesterday(), "web", "", "English"],
]


class FakeWS:
    def __init__(self, rows):
        self.rows = [list(r) for r in rows]

    def get_all_values(self):
        return [list(r) for r in self.rows]

    def update_cell(self, row, col, value):
        while len(self.rows) < row:
            self.rows.append([])
        row_values = self.rows[row - 1]
        while len(row_values) < col:
            row_values.append("")
        row_values[col - 1] = value

    def update(self, values, range_name, value_input_option=None):
        start = int("".join(ch for ch in range_name if ch.isdigit()))
        for offset, row_values in enumerate(values):
            index = start - 1 + offset
            while len(self.rows) <= index:
                self.rows.append([])
            self.rows[index] = list(row_values)


class FakeSheet:
    def __init__(self):
        self.worksheets = {
            "Products": FakeWS([PRODUCT_HEADERS, *PRODUCT_ROWS]),
            "Customers": FakeWS([CUSTOMER_HEADERS, *CUSTOMER_ROWS]),
            "Orders": FakeWS([ORDER_HEADERS, *ORDER_ROWS]),
        }

    def worksheet(self, name):
        if name not in self.worksheets:
            raise gspread.WorksheetNotFound(name)
        return self.worksheets[name]

    def add_worksheet(self, title=None, rows=1000, cols=26):
        ws = FakeWS([])
        self.worksheets[title] = ws
        return ws


class FakeResponse:
    def __init__(self, status_code=200, text="ok"):
        self.status_code = status_code
        self.text = text


def make_init_data(user_id=MANAGER_ID, token=BOT_TOKEN, auth_date=None, extra=None):
    if auth_date is None:
        auth_date = int(time.time())
    fields = {
        "auth_date": str(auth_date),
        "query_id": "AAHdF6IQAAAAAN0XohDhrOrc",
        "user": json.dumps(
            {
                "id": user_id,
                "first_name": "Manager",
                "username": "mgr",
                "language_code": "en",
            },
            separators=(",", ":"),
        ),
    }
    if extra:
        fields.update(extra)
    data_check_string = "\n".join(f"{k}={fields[k]}" for k in sorted(fields))
    secret_key = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
    fields["hash"] = hmac.new(
        secret_key, data_check_string.encode(), hashlib.sha256
    ).hexdigest()
    return urlencode(fields)


def product_row(sheet, product_id):
    for row in sheet.worksheets["Products"].get_all_values()[1:]:
        if row and row[0] == product_id:
            return row
    raise AssertionError(f"product {product_id} not found")


def order_row(sheet, order_id):
    for row in sheet.worksheets["Orders"].get_all_values()[1:]:
        if row and row[0] == order_id:
            return row
    raise AssertionError(f"order {order_id} not found")


def main():
    old_token = os.environ.get("TELEGRAM_BOT_TOKEN")
    old_manager = os.environ.get("MANAGER_CHAT_ID")
    os.environ["TELEGRAM_BOT_TOKEN"] = BOT_TOKEN
    os.environ["MANAGER_CHAT_ID"] = str(MANAGER_ID)
    try:
        _run()
    finally:
        if old_token is None:
            os.environ.pop("TELEGRAM_BOT_TOKEN", None)
        else:
            os.environ["TELEGRAM_BOT_TOKEN"] = old_token
        if old_manager is None:
            os.environ.pop("MANAGER_CHAT_ID", None)
        else:
            os.environ["MANAGER_CHAT_ID"] = old_manager
    print("\nAll admin API tests passed")


def _run():
    # 1. initData verification unit checks.
    raw = make_init_data()
    parsed = verify_init_data(raw, BOT_TOKEN)
    assert parsed["user"]["id"] == MANAGER_ID
    assert verify_init_data(make_init_data(user_id=123), BOT_TOKEN)["user"]["id"] == 123

    tampered = raw[:-1] + ("0" if raw[-1] != "0" else "1")
    try:
        verify_init_data(tampered, BOT_TOKEN)
        raise AssertionError("tampered hash must be rejected")
    except InitDataError:
        pass
    try:
        verify_init_data(raw, "wrong-token")
        raise AssertionError("wrong bot token must be rejected")
    except InitDataError:
        pass
    expired = make_init_data(auth_date=int(time.time()) - 90000)
    try:
        verify_init_data(expired, BOT_TOKEN)
        raise AssertionError("expired initData must be rejected")
    except InitDataError:
        pass
    assert verify_init_data(expired, BOT_TOKEN, max_age_seconds=0)["user"]["id"] == MANAGER_ID
    no_user = make_init_data(extra={"user": ""})
    try:
        verify_init_data(no_user, BOT_TOKEN)
        raise AssertionError("missing user must be rejected")
    except InitDataError:
        pass
    print("ok: verify_init_data validates signature, token, age and user")

    sheet = FakeSheet()
    sent = []

    async def fake_send_message(chat_id, text, reply_markup=None):
        sent.append((str(chat_id), text, reply_markup))
        return FakeResponse(200)

    headers = {"X-Telegram-Init-Data": raw}
    stranger_headers = {"X-Telegram-Init-Data": make_init_data(user_id=12345)}

    with patch.object(tools, "get_sheet", lambda: sheet), \
            patch.object(admin_api, "get_sheet", lambda: sheet), \
            patch.object(alerts, "get_sheet", lambda: sheet), \
            patch.object(payments, "get_sheet", lambda: sheet), \
            patch.object(tb, "send_message", fake_send_message):
        client = TestClient(main_module.app)

        # 2. Auth: 401 without/invalid initData, 403 for non-manager.
        res = client.get("/api/admin/me")
        assert res.status_code == 401, res.text
        res = client.get("/api/admin/me", headers={"X-Telegram-Init-Data": "garbage"})
        assert res.status_code == 401, res.text
        res = client.get("/api/admin/me", headers=stranger_headers)
        assert res.status_code == 403, res.text
        assert res.json()["detail"] == "Manager access only"
        res = client.get("/api/admin/me", headers=headers)
        assert res.status_code == 200, res.text
        body = res.json()
        assert body["is_manager"] is True
        assert body["user"]["id"] == MANAGER_ID
        assert body["user"]["first_name"] == "Manager"
        for path in ("/api/admin/dashboard", "/api/admin/orders", "/api/admin/products",
                     "/api/admin/customers", "/api/admin/alerts"):
            assert client.get(path).status_code == 401, path
            assert client.get(path, headers=stranger_headers).status_code == 403, path
        assert client.post("/api/admin/orders/001/confirm").status_code == 401
        assert client.patch("/api/admin/products/001", json={"price": 1}).status_code == 401
        assert client.post("/api/admin/alerts/001/resolve").status_code == 401
        print("ok: admin endpoints require valid manager initData (401/403/200)")

        # 3. Dashboard stats, recent orders, low stock, alerts.
        res = client.get("/api/admin/dashboard", headers=headers)
        assert res.status_code == 200, res.text
        dash = res.json()
        stats = dash["stats"]
        assert stats == {
            "orders_total": 4,
            "pending_orders": 2,
            "confirmed_orders": 1,
            "rejected_orders": 1,
            "paid_orders": 0,
            "unpaid_confirmed_orders": 1,
            "today_orders": 3,
            "today_revenue": 20.0,
            "revenue": 20.0,
            "paid_revenue": 0.0,
            "products_total": 3,
            "low_stock_count": 2,
            "out_of_stock_count": 1,
            "customers_total": 2,
            "open_alerts": 0,
        }, stats
        assert [o["order_id"] for o in dash["recent_orders"]] == ["003", "002", "001", "004"]
        assert [p["product_id"] for p in dash["low_stock"]] == ["002", "001"]
        assert dash["low_stock"][0]["available"] == 0 and dash["low_stock"][0]["out_of_stock"] is True
        assert dash["recent_alerts"] == []
        assert dash["low_stock_threshold"] == 3
        assert sheet.worksheets["Alerts"].get_all_values()[0] == ALERT_HEADERS
        print("ok: dashboard returns stats, recent orders, low stock and creates Alerts tab")

        # 4. Orders list/filter/search.
        res = client.get("/api/admin/orders", headers=headers)
        assert res.status_code == 200, res.text
        data = res.json()
        assert data["counts"] == {
            "all": 4, "pending": 2, "confirmed": 1, "rejected": 1, "paid": 0, "unpaid": 4,
        }, data["counts"]
        assert [o["order_id"] for o in data["orders"]] == ["003", "002", "001", "004"]
        first = data["orders"][0]
        assert first["customer"] == {
            "name": "Sokha Chan", "phone": "012345678", "address": "Phnom Penh",
        }
        assert first["items"][0]["name"] == "Sandal" and first["total"] == 20.0
        assert first["payment_status"] == "unpaid" and first["channel"] == "telegram"
        assert first["language"] == "Khmer"
        res = client.get("/api/admin/orders?status=pending", headers=headers)
        assert [o["order_id"] for o in res.json()["orders"]] == ["002", "001"]
        res = client.get("/api/admin/orders?q=Dara", headers=headers)
        assert [o["order_id"] for o in res.json()["orders"]] == ["002", "004"]
        res = client.get("/api/admin/orders?status=pending&q=Dara", headers=headers)
        assert [o["order_id"] for o in res.json()["orders"]] == ["002"]
        res = client.get("/api/admin/orders?q=Sokha", headers=headers)
        assert [o["order_id"] for o in res.json()["orders"]] == ["003", "001"]
        res = client.get("/api/admin/orders?status=paid", headers=headers)
        assert res.json()["orders"] == []
        print("ok: orders list supports status filters and search")

        # 5. Confirm (idempotent), stock math, customer notification.
        res = client.post("/api/admin/orders/001/confirm", headers=headers)
        assert res.status_code == 200, res.text
        body = res.json()
        assert body["ok"] is True and body["already"] is False
        assert body["status"] == "confirmed" and body["customer_notified"] is True
        assert "Order #001 confirmed" in body["message"]
        assert product_row(sheet, "001")[4:6] == [2, 0]
        assert order_row(sheet, "001")[4] == "confirmed"
        assert len(sent) == 1 and sent[0][0] == "555001"
        assert "#001" in sent[0][1] and "confirmed" in sent[0][1]

        before = (product_row(sheet, "001")[4:6], len(sent))
        res = client.post("/api/admin/orders/001/confirm", headers=headers)
        assert res.status_code == 200, res.text
        body = res.json()
        assert body["already"] is True and body["customer_notified"] is False
        assert "already confirmed" in body["message"]
        assert (product_row(sheet, "001")[4:6], len(sent)) == before
        print("ok: confirm deducts stock, notifies customer once and is idempotent")

        # 6. Reject releases reserved stock, is idempotent, rejects invalid transitions.
        res = client.post("/api/admin/orders/002/reject", headers=headers)
        assert res.status_code == 200, res.text
        body = res.json()
        assert body["ok"] is True and body["already"] is False
        assert body["status"] == "rejected" and body["customer_notified"] is None
        assert "Customer not notified" in body["message"]
        assert order_row(sheet, "002")[4] == "rejected"
        assert [int(v) for v in product_row(sheet, "010")[4:6]] == [10, 0]
        res = client.post("/api/admin/orders/002/reject", headers=headers)
        assert res.status_code == 200 and res.json()["already"] is True
        assert [int(v) for v in product_row(sheet, "010")[4:6]] == [10, 0]

        res = client.post("/api/admin/orders/003/reject", headers=headers)
        assert res.status_code == 409, res.text
        res = client.post("/api/admin/orders/004/confirm", headers=headers)
        assert res.status_code == 409, res.text
        res = client.post("/api/admin/orders/999/confirm", headers=headers)
        assert res.status_code == 404, res.text
        res = client.post("/api/admin/orders/999/reject", headers=headers)
        assert res.status_code == 404, res.text
        print("ok: reject releases reserved stock, idempotent, invalid transitions 409/404")

        # 7. Mark paid (adds payment_status column, notifies, idempotent).
        res = client.post("/api/admin/orders/002/mark_paid", headers=headers)
        assert res.status_code == 409, res.text
        assert "rejected" in res.json()["detail"].lower()
        res = client.post("/api/admin/orders/999/mark_paid", headers=headers)
        assert res.status_code == 404, res.text

        sent_before = len(sent)
        res = client.post("/api/admin/orders/001/mark_paid", headers=headers)
        assert res.status_code == 200, res.text
        body = res.json()
        assert body["ok"] is True and body["already"] is False
        assert body["payment_status"] == "paid" and body["customer_notified"] is True
        orders_ws = sheet.worksheets["Orders"]
        assert orders_ws.get_all_values()[0][9] == "payment_status"
        assert order_row(sheet, "001")[9] == "paid"
        assert len(sent) == sent_before + 1
        assert sent[-1][0] == "555001" and "Payment for your order #001" in sent[-1][1]

        res = client.post("/api/admin/orders/001/mark_paid", headers=headers)
        assert res.status_code == 200, res.text
        body = res.json()
        assert body["already"] is True and body["customer_notified"] is False
        assert len(sent) == sent_before + 1

        res = client.get("/api/admin/orders?status=paid", headers=headers)
        assert [o["order_id"] for o in res.json()["orders"]] == ["001"]
        res = client.get("/api/admin/orders?status=unpaid", headers=headers)
        assert [o["order_id"] for o in res.json()["orders"]] == ["003", "002", "004"]
        print("ok: mark_paid updates payment_status, notifies customer once, idempotent")

        # 8. Products list + PATCH validation/update.
        res = client.get("/api/admin/products", headers=headers)
        assert res.status_code == 200, res.text
        products = {p["product_id"]: p for p in res.json()["products"]}
        assert products["001"]["stock"] == 2 and products["001"]["reserved"] == 0
        assert products["001"]["available"] == 2 and products["001"]["low_stock"] is True
        assert products["002"]["available"] == 0 and products["002"]["out_of_stock"] is True
        assert products["010"]["available"] == 10 and products["010"]["low_stock"] is False

        res = client.patch("/api/admin/products/010", headers=headers, json={
            "name": "  Sandal Premium ",
            "price": 25.5,
            "stock": 12,
            "image_url": "https://example.com/sandal.png",
            "description": "  Comfy   sandal ",
            "category": "shoes",
        })
        assert res.status_code == 200, res.text
        prod = res.json()["product"]
        assert prod["name"] == "Sandal Premium" and prod["price"] == 25.5
        assert prod["stock"] == 12 and prod["available"] == 12
        assert prod["image_url"] == "https://example.com/sandal.png"
        assert prod["description"] == "Comfy sandal"
        row = product_row(sheet, "010")
        assert row[1] == "Sandal Premium" and float(row[3]) == 25.5 and int(row[4]) == 12

        res = client.patch("/api/admin/products/010", headers=headers, json={"image_url": ""})
        assert res.status_code == 200 and res.json()["product"]["image_url"] == ""

        res = client.patch("/api/admin/products/002", headers=headers, json={"stock": 1})
        assert res.status_code == 409, res.text
        assert "reserved" in res.json()["detail"].lower()
        res = client.patch("/api/admin/products/010", headers=headers, json={"image_url": "ftp://x"})
        assert res.status_code == 422, res.text
        res = client.patch("/api/admin/products/010", headers=headers, json={"name": "   "})
        assert res.status_code == 422, res.text
        res = client.patch("/api/admin/products/010", headers=headers, json={})
        assert res.status_code == 400, res.text
        res = client.patch("/api/admin/products/010", headers=headers, json={"price": None})
        assert res.status_code == 400, res.text
        res = client.patch("/api/admin/products/999", headers=headers, json={"price": 5})
        assert res.status_code == 404, res.text
        assert product_row(sheet, "002")[4] == "2"
        print("ok: product PATCH updates fields, validates stock/image_url/empty payload")

        # 8b. Product image upload to Cloudflare R2 (storage mocked; live needs R2_*).
        png_bytes = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
        png_headers = {**headers, "Content-Type": "image/png"}
        with patch.dict(os.environ, {key: "" for key in storage.CONFIG_KEYS}):
            res = client.post(
                "/api/admin/products/001/image", headers=png_headers, content=png_bytes
            )
            assert res.status_code == 503, res.text
            assert "R2_" in res.json()["detail"]
        assert client.post(
            "/api/admin/products/001/image",
            headers={"Content-Type": "image/png"},
            content=png_bytes,
        ).status_code == 401
        assert client.post(
            "/api/admin/products/001/image",
            headers={**stranger_headers, "Content-Type": "image/png"},
            content=png_bytes,
        ).status_code == 403

        uploads = []
        deletes = []

        def fake_put(key, data, content_type):
            uploads.append((key, data, content_type))
            return storage.public_url(key)

        def fake_delete(key):
            deletes.append(key)
            return True

        with patch.dict(os.environ, R2_ENV), \
                patch.object(storage, "put_object", fake_put), \
                patch.object(storage, "delete_object", fake_delete):
            res = client.post(
                "/api/admin/products/999/image", headers=png_headers, content=png_bytes
            )
            assert res.status_code == 404, res.text
            assert uploads == []

            res = client.post(
                "/api/admin/products/001/image",
                headers={**headers, "Content-Type": "image/gif"},
                content=b"GIF89a" + b"\x00" * 20,
            )
            assert res.status_code == 400, res.text
            res = client.post(
                "/api/admin/products/001/image",
                headers={**headers, "Content-Type": "image/jpeg"},
                content=png_bytes,
            )
            assert res.status_code == 400, res.text
            res = client.post(
                "/api/admin/products/001/image",
                headers={**headers, "Content-Type": "image/png"},
                content=b"not an image",
            )
            assert res.status_code == 400, res.text
            res = client.post(
                "/api/admin/products/001/image",
                headers={**headers, "Content-Type": "image/png"},
                content=b"",
            )
            assert res.status_code == 400, res.text
            res = client.post(
                "/api/admin/products/001/image",
                headers={**headers, "Content-Type": "image/png"},
                content=png_bytes + b"\x00" * storage.MAX_IMAGE_BYTES,
            )
            assert res.status_code == 413, res.text
            assert uploads == [] and deletes == []

            # Successful upload stores the object and updates Products.image_url.
            res = client.post(
                "/api/admin/products/001/image", headers=png_headers, content=png_bytes
            )
            assert res.status_code == 200, res.text
            body = res.json()
            key1, data1, type1 = uploads[-1]
            assert key1.startswith("products/001/") and key1.endswith(".png"), key1
            assert data1 == png_bytes and type1 == "image/png"
            url1 = f"{R2_ENV['R2_PUBLIC_BASE_URL']}/{key1}"
            assert body["image_url"] == url1
            assert body["product"]["product_id"] == "001"
            assert body["product"]["image_url"] == url1
            assert body["product"]["name"] == "Nike Air Zoom size 42"
            assert product_row(sheet, "001")[6] == url1
            assert deletes == []
            listed = {
                p["product_id"]: p
                for p in client.get("/api/admin/products", headers=headers).json()["products"]
            }
            assert listed["001"]["image_url"] == url1

            # Replacing the image deletes the previous object from our bucket.
            jpg_bytes = b"\xff\xd8\xff\xe0" + b"\x00" * 24
            res = client.post(
                "/api/admin/products/001/image",
                headers={**headers, "Content-Type": "image/jpeg"},
                content=jpg_bytes,
            )
            assert res.status_code == 200, res.text
            key2, data2, type2 = uploads[-1]
            assert key2.startswith("products/001/") and key2.endswith(".jpg")
            assert key2 != key1 and data2 == jpg_bytes and type2 == "image/jpeg"
            url2 = f"{R2_ENV['R2_PUBLIC_BASE_URL']}/{key2}"
            assert res.json()["image_url"] == url2
            assert product_row(sheet, "001")[6] == url2
            assert deletes == [key1]

            # An external manual image URL is replaced but never deleted from R2.
            res = client.patch(
                "/api/admin/products/010",
                headers=headers,
                json={"image_url": "https://example.com/external.png"},
            )
            assert res.status_code == 200, res.text
            res = client.post(
                "/api/admin/products/010/image", headers=png_headers, content=png_bytes
            )
            assert res.status_code == 200, res.text
            key3 = uploads[-1][0]
            assert key3.startswith("products/010/") and key3.endswith(".png")
            assert product_row(sheet, "010")[6] == res.json()["image_url"]
            assert deletes == [key1]

            # Storage failures return 502/503 and leave the sheet untouched.
            def failing_put(key, data, content_type):
                raise storage.StorageError(
                    "Image storage request failed (403 AccessDenied)."
                )

            with patch.object(storage, "put_object", failing_put):
                res = client.post(
                    "/api/admin/products/001/image", headers=png_headers, content=png_bytes
                )
                assert res.status_code == 502, res.text
                assert "AccessDenied" in res.json()["detail"]

            def unconfigured_put(key, data, content_type):
                raise storage.StorageNotConfigured("Image storage is not configured")

            with patch.object(storage, "put_object", unconfigured_put):
                res = client.post(
                    "/api/admin/products/001/image", headers=png_headers, content=png_bytes
                )
                assert res.status_code == 503, res.text
            assert product_row(sheet, "001")[6] == url2
        print("ok: product image upload validates input, stores in R2 and updates image_url")

        # 9. Customers with derived stats.
        res = client.get("/api/admin/customers", headers=headers)
        assert res.status_code == 200, res.text
        customers = {c["customer_id"]: c for c in res.json()["customers"]}
        assert customers["001"]["name"] == "Sokha Chan"
        assert customers["001"]["orders_count"] == 2
        assert customers["001"]["confirmed_orders"] == 2
        assert customers["001"]["total_spent"] == 140.0
        assert customers["002"]["orders_count"] == 2
        assert customers["002"]["confirmed_orders"] == 0
        assert customers["002"]["total_spent"] == 0.0
        res = client.get("/api/admin/customers?q=Dara", headers=headers)
        assert [c["customer_id"] for c in res.json()["customers"]] == ["002"]
        print("ok: customers list includes order counts and total spent")

        # 10. Alerts: logging from notify_* + manual, list, resolve.
        asyncio.run(tb.notify_manager_handoff("keyword: owner", 777, "I want the owner", "telegram"))
        asyncio.run(tb.notify_manager_out_of_stock(
            {"product_id": "002", "name": "Adidas Ultraboost size 42", "requested": 1, "available": 0},
            778, "Do you have Adidas?", "telegram",
        ))
        alerts.log_alert("handoff", "messenger", "psid-9", "customer asked for a human", "hello?")
        rows = sheet.worksheets["Alerts"].get_all_values()
        assert len(rows) == 4, rows  # header + 3 alerts
        assert rows[1][0] == "001" and rows[1][2] == "handoff" and rows[1][3] == "telegram"
        assert rows[1][4] == "777" and rows[1][5] == "keyword: owner"
        assert rows[1][6] == "I want the owner" and rows[1][7] == "open"
        assert rows[2][2] == "out_of_stock" and "Adidas Ultraboost size 42 (002) x 1" in rows[2][5]
        assert rows[3][3] == "messenger" and rows[3][4] == "psid-9"

        res = client.get("/api/admin/alerts?status=open", headers=headers)
        assert res.status_code == 200, res.text
        data = res.json()
        assert data["open_count"] == 3
        assert [a["alert_id"] for a in data["alerts"]] == ["003", "002", "001"]
        assert data["alerts"][1]["type"] == "out_of_stock"
        assert data["alerts"][0]["reason"] == "customer asked for a human"

        res = client.post("/api/admin/alerts/001/resolve", headers=headers)
        assert res.status_code == 200, res.text
        body = res.json()
        assert body["ok"] is True and body["already"] is False
        assert body["alert"]["status"] == "resolved"
        res = client.post("/api/admin/alerts/001/resolve", headers=headers)
        assert res.status_code == 200 and res.json()["already"] is True
        res = client.post("/api/admin/alerts/999/resolve", headers=headers)
        assert res.status_code == 404, res.text

        res = client.get("/api/admin/alerts?status=open", headers=headers).json()
        assert res["open_count"] == 2
        assert [a["alert_id"] for a in res["alerts"]] == ["003", "002"]
        res = client.get("/api/admin/alerts?status=resolved", headers=headers).json()
        assert [a["alert_id"] for a in res["alerts"]] == ["001"]
        res = client.get("/api/admin/alerts?status=all", headers=headers).json()
        assert len(res["alerts"]) == 3 and res["open_count"] == 2
        res = client.get("/api/admin/dashboard", headers=headers).json()
        assert res["stats"]["open_alerts"] == 2
        assert [a["alert_id"] for a in res["recent_alerts"]] == ["003", "002"]
        print("ok: alerts are logged from handoff/out-of-stock, listed and resolved idempotently")

        # 11. Admin static page is mounted.
        res = client.get("/admin/")
        assert res.status_code == 200, res.text
        assert "text/html" in res.headers["content-type"]
        assert "Sport Store" in res.text
        res = client.get("/admin")
        assert res.status_code == 200, res.text
        print("ok: /admin/ static Mini App is served")


if __name__ == "__main__":
    main()
