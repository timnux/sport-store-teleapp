import hashlib
import hmac
import json
import os
import time
from unittest.mock import patch
from urllib.parse import urlencode

import gspread
from fastapi.testclient import TestClient

import app.main as main_module
import app.shop_api as shop_api
import app.tools as tools
import app.web_orders as web_orders

BOT_TOKEN = "test-bot-token"
MANAGER_ID = 6054288106
CUSTOMER_ID = 555001
OTHER_ID = 777002
KHMER_ID = 555002
NEW_ID = 888001

PRODUCT_HEADERS = [
    "product_id", "name", "category", "price", "stock", "reserved",
    "image_url", "description",
]
PRODUCT_ROWS = [
    ["001", "Nike Air Zoom size 42", "shoes", "120", "3", "1", "", ""],
    ["002", "Adidas Ultraboost size 42", "shoes", "140", "2", "0", "", ""],
    ["010", "Sandal", "shoes", "20", "10", "0", "", ""],
]
CUSTOMER_HEADERS = ["customer_id", "name", "phone", "address", "channel", "created_at"]
CUSTOMER_ROWS = [
    ["001", "Sokha Chan", "012345678", "Phnom Penh", "telegram", "2020-01-01T00:00:00Z"],
    ["002", "Dara Web", "098765432", "Siem Reap", "web", "2020-01-01T00:00:00Z"],
    ["003", "Vichea", "011222333", "Battambang", "telegram", "2020-01-01T00:00:00Z"],
]
ORDER_HEADERS = [
    "order_id", "customer_id", "items", "total", "status", "created_at",
    "channel", "customer_chat_id", "language", "payment_status",
]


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
     "2020-01-02T02:00:00Z", "telegram", str(CUSTOMER_ID), "English", ""],
    ["002", "003", _items("010", "Sandal", 1, 20), "20", "pending",
     "2020-01-02T03:00:00Z", "telegram", str(OTHER_ID), "English", ""],
    ["003", "001", _items("010", "Sandal", 1, 20), "20", "confirmed",
     "2020-01-02T04:00:00Z", "telegram", str(CUSTOMER_ID), "Khmer", "paid"],
    ["004", "002", _items("001", "Nike Air Zoom size 42", 1, 120), "120", "rejected",
     "2020-01-01T00:00:00Z", "web", "", "English", ""],
    ["005", "003", _items("010", "Sandal", 1, 20), "20", "pending",
     "2020-01-03T00:00:00Z", "telegram", str(OTHER_ID), "English", ""],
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


def make_init_data(
    user_id=CUSTOMER_ID,
    token=BOT_TOKEN,
    auth_date=None,
    first_name="Sokha",
    last_name="Chan",
    username="sokha",
    language_code="en",
    extra=None,
):
    if auth_date is None:
        auth_date = int(time.time())
    fields = {
        "auth_date": str(auth_date),
        "query_id": "AAHdF6IQAAAAAN0XohDhrOrc",
        "user": json.dumps(
            {
                "id": user_id,
                "first_name": first_name,
                "last_name": last_name,
                "username": username,
                "language_code": language_code,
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


def headers_for(init_data):
    return {"X-Telegram-Init-Data": init_data}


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


def customer_rows(sheet):
    return sheet.worksheets["Customers"].get_all_values()[1:]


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
    print("\nAll shop API tests passed")


def _run():
    sheet = FakeSheet()
    shop_notified = []
    web_notified = []

    async def fake_shop_notify(order):
        shop_notified.append(order)

    async def fake_web_notify(order):
        web_notified.append(order)

    customer_headers = headers_for(make_init_data())
    other_headers = headers_for(
        make_init_data(
            user_id=OTHER_ID, first_name="Vichea", last_name="", username="vichea"
        )
    )
    khmer_headers = headers_for(
        make_init_data(
            user_id=KHMER_ID,
            first_name="Sok",
            last_name="Dara",
            username="sokdara",
            language_code="km-KH",
        )
    )
    new_headers = headers_for(
        make_init_data(
            user_id=NEW_ID, first_name="New", last_name="User", username="newuser"
        )
    )
    manager_headers = headers_for(
        make_init_data(
            user_id=MANAGER_ID, first_name="Boss", last_name="", username="boss"
        )
    )

    valid_payload = {
        "name": "Sokha Chan",
        "phone": "012 345 678",
        "address": "Phnom Penh",
        "items": [{"product_id": "001", "qty": 1}],
    }

    with patch.object(tools, "get_sheet", lambda: sheet), \
            patch.object(shop_api, "get_sheet", lambda: sheet), \
            patch.object(shop_api, "notify_manager_new_order", fake_shop_notify), \
            patch.object(web_orders, "get_sheet", lambda: sheet), \
            patch.object(main_module, "notify_manager_new_order", fake_web_notify):
        client = TestClient(main_module.app)

        # 1. Auth: every shop endpoint requires valid initData.
        for path in ("/api/shop/session", "/api/shop/orders"):
            assert client.get(path).status_code == 401, path
            assert client.get(path, headers={"X-Telegram-Init-Data": "garbage"}).status_code == 401, path
        assert client.post("/api/shop/orders", json=valid_payload).status_code == 401
        raw = make_init_data()
        tampered = raw[:-1] + ("0" if raw[-1] != "0" else "1")
        assert client.get(
            "/api/shop/orders", headers={"X-Telegram-Init-Data": tampered}
        ).status_code == 401
        expired = make_init_data(auth_date=int(time.time()) - 90000)
        assert client.get(
            "/api/shop/session", headers=headers_for(expired)
        ).status_code == 401
        assert client.get("/api/shop/orders", headers=customer_headers).status_code == 200
        assert client.get("/api/shop/orders", headers=manager_headers).status_code == 200
        print("ok: shop endpoints require a valid, unexpired initData (any Telegram user)")

        # 2. Session returns the Telegram user, checkout prefill and orders count.
        res = client.get("/api/shop/session", headers=customer_headers)
        assert res.status_code == 200, res.text
        body = res.json()
        assert body["user"] == {
            "id": CUSTOMER_ID,
            "first_name": "Sokha",
            "last_name": "Chan",
            "username": "sokha",
            "language_code": "en",
        }, body["user"]
        assert body["profile"] == {
            "name": "Sokha Chan",
            "phone": "012345678",
            "address": "Phnom Penh",
        }, body["profile"]
        assert body["orders_count"] == 2
        res = client.get("/api/shop/session", headers=new_headers)
        assert res.status_code == 200, res.text
        body = res.json()
        assert body["profile"] == {"name": "New User", "phone": "", "address": ""}, body
        assert body["orders_count"] == 0
        # Managers are ordinary customers in the Shop (no orders here).
        res = client.get("/api/shop/session", headers=manager_headers)
        assert res.status_code == 200, res.text
        assert res.json()["orders_count"] == 0
        assert res.json()["profile"]["name"] == "Boss"
        print("ok: session returns user, prefill profile and order count")

        # 3. Order history is scoped strictly by customer_chat_id.
        res = client.get("/api/shop/orders", headers=customer_headers)
        assert res.status_code == 200, res.text
        data = res.json()
        assert data["count"] == 2, data
        assert [o["order_id"] for o in data["orders"]] == ["003", "001"]
        newest, oldest = data["orders"]
        assert newest["status"] == "confirmed"
        assert newest["payment_status"] == "paid"
        assert newest["total"] == 20.0
        assert newest["customer"] == {
            "name": "Sokha Chan", "phone": "012345678", "address": "Phnom Penh",
        }
        assert newest["items"][0]["name"] == "Sandal"
        assert newest["channel"] == "telegram"
        assert newest["created_at"] == "2020-01-02T04:00:00Z"
        assert oldest["status"] == "pending"
        assert oldest["payment_status"] == "unpaid"
        assert oldest["total"] == 120.0

        res = client.get("/api/shop/orders", headers=other_headers)
        assert res.status_code == 200, res.text
        data = res.json()
        assert data["count"] == 2
        assert [o["order_id"] for o in data["orders"]] == ["005", "002"]
        assert data["orders"][0]["customer"]["name"] == "Vichea"
        for order in data["orders"]:
            assert order["order_id"] not in ("001", "003", "004")

        res = client.get("/api/shop/orders", headers=new_headers)
        assert res.status_code == 200 and res.json() == {"orders": [], "count": 0}
        res = client.get("/api/shop/orders", headers=manager_headers)
        assert res.status_code == 200 and res.json() == {"orders": [], "count": 0}
        print("ok: order history lists only the caller's orders (no cross-user or web leak)")

        # 4. Authenticated checkout: verified chat id, merged items, reserved stock.
        payload = {
            "name": "Sokha Chan",
            "phone": "012 345 678",
            "address": "Phnom Penh",
            "items": [
                {"product_id": "001", "qty": 1},
                {"product_id": "1", "qty": 1},
            ],
            "chat_id": str(OTHER_ID),  # ignored: chat id always comes from initData
            "channel": "web",  # ignored too
        }
        res = client.post("/api/shop/orders", json=payload, headers=customer_headers)
        assert res.status_code == 200, res.text
        body = res.json()
        assert body["ok"] is True
        order = body["order"]
        assert order["order_id"] == "006"
        assert order["status"] == "pending"
        assert order["payment_status"] == "unpaid"
        assert order["total"] == 240.0
        assert order["items"] == [{
            "product_id": "001",
            "name": "Nike Air Zoom size 42",
            "qty": 2,
            "unit_price": 120.0,
            "subtotal": 240.0,
        }], order["items"]
        row = order_row(sheet, "006")
        assert row[1] == "001" and row[4] == "pending"
        assert row[6:9] == ["telegram", str(CUSTOMER_ID), "English"], row
        assert (row[9] if len(row) > 9 else "") == ""
        assert json.loads(row[2])[0]["qty"] == 2
        assert float(row[3]) == 240.0
        assert int(product_row(sheet, "001")[5]) == 3, "reserved 1 -> 3"
        assert len(shop_notified) == 1, shop_notified
        sent = shop_notified[-1]
        assert sent["order_id"] == "006"
        assert sent["channel"] == "telegram"
        assert sent["customer_chat_id"] == str(CUSTOMER_ID)
        assert sent["language"] == "English"
        assert sent["customer"] == {
            "name": "Sokha Chan", "phone": "012345678", "address": "Phnom Penh",
        }
        assert sent["total"] == 240.0

        res = client.get("/api/shop/orders", headers=customer_headers)
        assert res.status_code == 200, res.text
        data = res.json()
        assert data["count"] == 3
        assert [o["order_id"] for o in data["orders"]] == ["006", "003", "001"]
        assert data["orders"][0]["status"] == "pending"
        assert data["orders"][0]["payment_status"] == "unpaid"
        assert data["orders"][0]["items"][0]["qty"] == 2
        res = client.get("/api/shop/session", headers=customer_headers)
        assert res.json()["orders_count"] == 3
        print("ok: POST /api/shop/orders creates a telegram order from the verified user")

        # 5. Khmer Telegram user: Khmer language stored, new customer created.
        res = client.post(
            "/api/shop/orders",
            json={
                "name": "Sok Dara",
                "phone": "010 999 888",
                "address": "Phnom Penh",
                "items": [{"product_id": "002", "qty": 1}],
            },
            headers=khmer_headers,
        )
        assert res.status_code == 200, res.text
        order = res.json()["order"]
        assert order["order_id"] == "007"
        assert order["total"] == 140.0
        row = order_row(sheet, "007")
        assert row[1] == "004"
        assert row[6:9] == ["telegram", str(KHMER_ID), "Khmer"], row
        assert int(product_row(sheet, "002")[5]) == 1, "reserved 0 -> 1"
        customers = customer_rows(sheet)
        assert len(customers) == 4, customers
        assert customers[-1][:5] == [
            "004", "Sok Dara", "010999888", "Phnom Penh", "telegram",
        ], customers[-1]
        assert len(shop_notified) == 2
        assert shop_notified[-1]["language"] == "Khmer"
        assert shop_notified[-1]["customer_chat_id"] == str(KHMER_ID)

        res = client.get("/api/shop/orders", headers=khmer_headers)
        assert res.status_code == 200, res.text
        data = res.json()
        assert data["count"] == 1
        assert [o["order_id"] for o in data["orders"]] == ["007"]
        res = client.get("/api/shop/session", headers=khmer_headers)
        assert res.json()["profile"] == {
            "name": "Sok Dara", "phone": "010999888", "address": "Phnom Penh",
        }
        assert res.json()["orders_count"] == 1
        print("ok: Khmer user order stores language Khmer and creates/links customer")

        # 6. Validation, stock errors and failed attempts change nothing.
        orders_before = len(sheet.worksheets["Orders"].get_all_values())
        customers_before = len(customer_rows(sheet))
        reserved_before = (
            str(product_row(sheet, "001")[5]),
            str(product_row(sheet, "002")[5]),
            str(product_row(sheet, "010")[5]),
        )
        notified_before = len(shop_notified)

        res = client.post(
            "/api/shop/orders", json={**valid_payload, "items": []}, headers=customer_headers
        )
        assert res.status_code == 422, res.text
        res = client.post(
            "/api/shop/orders",
            json={**valid_payload, "items": [{"product_id": "001", "qty": 0}]},
            headers=customer_headers,
        )
        assert res.status_code == 422, res.text
        res = client.post(
            "/api/shop/orders",
            json={**valid_payload, "items": [{"product_id": "001", "qty": 100}]},
            headers=customer_headers,
        )
        assert res.status_code == 422, res.text
        res = client.post(
            "/api/shop/orders", json={**valid_payload, "name": "   "}, headers=customer_headers
        )
        assert res.status_code == 400, res.text
        assert res.json()["detail"] == "Please enter your name."
        res = client.post(
            "/api/shop/orders", json={**valid_payload, "phone": "abc"}, headers=customer_headers
        )
        assert res.status_code == 400, res.text
        assert res.json()["detail"] == "Please enter a valid phone number."
        res = client.post(
            "/api/shop/orders", json={**valid_payload, "address": "   "}, headers=customer_headers
        )
        assert res.status_code == 400, res.text
        assert res.json()["detail"] == "Please enter your delivery address."
        res = client.post(
            "/api/shop/orders",
            json={**valid_payload, "items": [{"product_id": "010", "qty": 11}]},
            headers=customer_headers,
        )
        assert res.status_code == 409, res.text
        assert res.json()["detail"] == "Not enough stock for Sandal"
        # 001 has available 0 now (stock 3, reserved 3).
        res = client.post(
            "/api/shop/orders",
            json={**valid_payload, "items": [{"product_id": "001", "qty": 1}]},
            headers=customer_headers,
        )
        assert res.status_code == 409, res.text
        assert "Not enough stock" in res.json()["detail"]
        res = client.post(
            "/api/shop/orders",
            json={**valid_payload, "items": [{"product_id": "999", "qty": 1}]},
            headers=customer_headers,
        )
        assert res.status_code == 409, res.text
        assert res.json()["detail"] == "Product '999' not found"

        assert len(sheet.worksheets["Orders"].get_all_values()) == orders_before
        assert len(customer_rows(sheet)) == customers_before
        assert (
            str(product_row(sheet, "001")[5]),
            str(product_row(sheet, "002")[5]),
            str(product_row(sheet, "010")[5]),
        ) == reserved_before
        assert len(shop_notified) == notified_before
        print("ok: validation (422/400), stock/product errors (409) leave data untouched")

        # 7. Browser fallback: /shop/ assets, public /api/products + /api/orders.
        res = client.get("/shop/")
        assert res.status_code == 200, res.text
        assert "text/html" in res.headers["content-type"]
        html = res.text
        assert "Sport Store" in html
        assert "telegram-web-app.js" in html
        assert "icons.js" in html and "app.js" in html
        assert "My orders" in html and "shop-tabs" in html
        res = client.get("/shop/icons.js")
        assert res.status_code == 200 and "ShopIcons" in res.text
        assert "shopping-cart" in res.text and "receipt-item" in res.text
        res = client.get("/shop/app.js")
        assert res.status_code == 200
        assert "/api/shop/session" in res.text and "/api/shop/orders" in res.text
        assert "/api/orders" in res.text and "/api/products" in res.text
        res = client.get("/shop/styles.css")
        assert res.status_code == 200
        assert "[hidden]" in res.text
        assert 'data-theme="dark"' in res.text

        res = client.get("/api/products")
        assert res.status_code == 200, res.text
        products = {p["product_id"]: p for p in res.json()["products"]}
        assert len(products) == 3
        assert products["001"]["available"] == 0
        assert products["002"]["available"] == 1
        assert products["010"]["available"] == 10

        res = client.post(
            "/api/orders",
            json={
                "name": "Web Buyer",
                "phone": "098 111 222",
                "address": "Siem Reap",
                "items": [{"product_id": "010", "qty": 1}],
            },
        )
        assert res.status_code == 200, res.text
        body = res.json()
        assert body["ok"] is True
        order = body["order"]
        assert order["order_id"] == "008"
        assert order["total"] == 20.0
        assert order["status"] == "pending"
        row = order_row(sheet, "008")
        assert row[6] == "web" and row[7] == "" and row[8] == "English", row
        assert int(product_row(sheet, "010")[5]) == 1
        customers = customer_rows(sheet)
        assert customers[-1][:5] == [
            "005", "Web Buyer", "098111222", "Siem Reap", "web",
        ], customers[-1]
        assert len(web_notified) == 1
        assert web_notified[0]["channel"] == "web"
        assert web_notified[0]["customer_chat_id"] == ""
        assert len(shop_notified) == notified_before

        res = client.get("/api/orders/008")
        assert res.status_code == 200
        assert res.json() == {"order_id": "008", "status": "pending"}
        assert client.get("/api/orders/999").status_code == 404

        # A web order (empty chat id) must never show up in any Mini App history.
        res = client.get("/api/shop/orders", headers=customer_headers)
        assert res.json()["count"] == 3
        assert "008" not in [o["order_id"] for o in res.json()["orders"]]
        res = client.get("/api/shop/orders", headers=other_headers)
        assert res.json()["count"] == 2
        print("ok: /shop/ static files and public web order endpoints still work")

        # 8. Admin API is unaffected: non-manager customer gets 403 there.
        res = client.get("/api/admin/me", headers=customer_headers)
        assert res.status_code == 403, res.text
        assert res.json()["detail"] == "Manager access only"
        res = client.get("/api/admin/me", headers=manager_headers)
        assert res.status_code == 200, res.text
        print("ok: admin API remains manager-only while shop accepts any Telegram user")


if __name__ == "__main__":
    main()
