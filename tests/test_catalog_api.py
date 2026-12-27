from unittest.mock import patch

from fastapi.testclient import TestClient

import app.tools as tools
from app.main import app

PRODUCT_HEADERS = [
    "product_id", "name", "category", "price", "stock", "reserved",
    "image_url", "description",
]
PRODUCT_ROWS = [
    ["001", "Nike Air Zoom size 42", "shoes", "120", "3", "1",
     "https://example.com/nike.jpg", "Running shoes"],
    ["010", "Sandal", "shoes", "20", "0", "0", "", ""],
]


class FakeWS:
    def get_all_values(self):
        return [PRODUCT_HEADERS, *PRODUCT_ROWS]


class FakeSheet:
    def worksheet(self, name):
        assert name == "Products"
        return FakeWS()


def main():
    with patch.object(tools, "get_sheet", lambda: FakeSheet()):
        client = TestClient(app)

        res = client.get("/api/products")
        assert res.status_code == 200, res.text
        products = res.json()["products"]
        assert len(products) == 2

        nike = products[0]
        assert nike["product_id"] == "001"
        assert nike["name"] == "Nike Air Zoom size 42"
        assert nike["category"] == "shoes"
        assert nike["price"] == 120.0
        assert nike["stock"] == 3 and nike["reserved"] == 1
        assert nike["available"] == 2
        assert nike["image_url"] == "https://example.com/nike.jpg"

        sandal = products[1]
        assert sandal["product_id"] == "010"
        assert sandal["available"] == 0
        print("ok: /api/products returns products with available = stock - reserved")

        page = client.get("/shop/")
        assert page.status_code == 200, page.text
        assert "app.js" in page.text and "catalog" in page.text.lower()
        assert client.get("/shop/app.js").status_code == 200
        assert client.get("/shop/styles.css").status_code == 200
        print("ok: /shop/ serves index.html with styles.css and app.js")

    print("\nAll catalog API tests passed")


if __name__ == "__main__":
    main()
