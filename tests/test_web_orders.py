import json
from unittest.mock import patch

from fastapi.testclient import TestClient

import app.main as main_module
import app.tools as tools
import app.web_orders as web_orders

PRODUCT_HEADERS = [
    "product_id", "name", "category", "price", "stock", "reserved",
    "image_url", "description",
]
PRODUCT_ROWS = [
    ["001", "Nike Air Zoom size 42", "shoes", "120", "3", "0", "", ""],
    ["002", "Adidas Ultraboost size 42", "shoes", "140", "1", "0", "", ""],
]
CUSTOMER_HEADERS = ["customer_id", "name", "phone", "address", "channel", "created_at"]
ORDER_HEADERS = [
    "order_id", "customer_id", "items", "total", "status", "created_at",
    "channel", "customer_chat_id", "language",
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
            "Customers": FakeWS([CUSTOMER_HEADERS]),
            "Orders": FakeWS([ORDER_HEADERS]),
        }

    def worksheet(self, name):
        return self.worksheets[name]


def product_row(sheet, product_id):
    ws = sheet.worksheets["Products"]
    for row in ws.get_all_values()[1:]:
        if row and row[0] == product_id:
            return row
    raise AssertionError(f"product {product_id} not found")


def order_rows(sheet):
    return sheet.worksheets["Orders"].get_all_values()[1:]


def main():
    sheet = FakeSheet()
    notifications = []

    async def fake_notify(order):
        notifications.append(order)

    payload = {
        "name": "Sokha Chan",
        "phone": "012 345 678",
        "address": "Phnom Penh",
        "items": [
            {"product_id": "001", "qty": 1},
            {"product_id": "001", "qty": 1},
        ],
    }

    with patch.object(tools, "get_sheet", lambda: sheet), \
            patch.object(web_orders, "get_sheet", lambda: sheet), \
            patch.object(main_module, "notify_manager_new_order", fake_notify):
        client = TestClient(main_module.app)

        # 1. Checkout creates the order through create_order and reserves stock.
        res = client.post("/api/orders", json=payload)
        assert res.status_code == 200, res.text
        order = res.json()["order"]
        assert order["order_id"] == "001"
        assert order["status"] == "pending"
        assert order["total"] == 240.0, order
        assert order["items"] == [{
            "product_id": "001",
            "name": "Nike Air Zoom size 42",
            "qty": 2,
            "unit_price": 120.0,
            "subtotal": 240.0,
        }], order["items"]
        assert product_row(sheet, "001")[5] == 2, "reserved must increase by 2"
        print("ok: POST /api/orders creates pending order and reserves stock (duplicates merged)")

        # Orders row + Customers row written to the shared sheets.
        orders = order_rows(sheet)
        assert len(orders) == 1
        assert orders[0][4] == "pending" and orders[0][6] == "web"
        assert json.loads(orders[0][2])[0]["qty"] == 2
        customers = sheet.worksheets["Customers"].get_all_values()[1:]
        assert len(customers) == 1
        assert customers[0][1] == "Sokha Chan"
        assert customers[0][2] == "012345678", customers[0]
        assert customers[0][4] == "web"
        print("ok: order + customer rows stored with channel 'web'")

        # Manager gets the Telegram notification with customer details.
        assert len(notifications) == 1, notifications
        sent = notifications[0]
        assert sent["order_id"] == "001"
        assert sent["customer"] == {
            "name": "Sokha Chan", "phone": "012345678", "address": "Phnom Penh",
        }, sent["customer"]
        assert sent["total"] == 240.0
        print("ok: manager notification scheduled with customer details")

        # 2. Not enough stock -> 409, no order row, stock untouched.
        res = client.post("/api/orders", json={**payload, "items": [{"product_id": "002", "qty": 2}]})
        assert res.status_code == 409, res.text
        assert "Not enough stock" in res.json()["detail"], res.text
        assert len(order_rows(sheet)) == 1
        assert str(product_row(sheet, "002")[5]) == "0"
        print("ok: out-of-stock checkout rejected with 409 and no stock change")

        # 3. Invalid phone -> 400.
        res = client.post("/api/orders", json={**payload, "phone": "abc"})
        assert res.status_code == 400, res.text
        assert res.json()["detail"] == "Please enter a valid phone number."
        print("ok: invalid phone rejected with 400")

        # 4. Empty items -> 422 from validation.
        res = client.post("/api/orders", json={**payload, "items": []})
        assert res.status_code == 422, res.text
        print("ok: empty cart rejected with 422")

        # 5. Status lookup.
        res = client.get("/api/orders/001")
        assert res.status_code == 200
        assert res.json() == {"order_id": "001", "status": "pending"}
        res = client.get("/api/orders/999")
        assert res.status_code == 404
        print("ok: GET /api/orders/{id} returns status, 404 for unknown")

        # 6. Manager confirm uses the same stock math as Telegram orders.
        confirm = tools.update_order_status("001", "confirmed")
        assert confirm["success"] is True
        assert product_row(sheet, "001")[4] == 1 and product_row(sheet, "001")[5] == 0
        res = client.get("/api/orders/001")
        assert res.json()["status"] == "confirmed"
        print("ok: confirmed web order deducts stock and status endpoint reflects it")

    print("\nAll web order tests passed")


if __name__ == "__main__":
    main()
