from unittest.mock import patch

import app.tools as tools

PRODUCT_HEADERS = [
    "product_id", "name", "category", "price", "stock", "reserved",
    "image_url", "description",
]
PRODUCT_ROWS = [
    ["001", "Nike Air Zoom size 42", "shoes", "120", "3", "1", "", ""],
    ["010", "Sandal", "shoes", "20", "10", "0", "", ""],
]


class FakeWS:
    def get_all_values(self):
        return [list(PRODUCT_HEADERS), *[list(r) for r in PRODUCT_ROWS]]


class FakeSheet:
    def worksheet(self, name):
        assert name == "Products", name
        return FakeWS()


def main():
    with patch.object(tools, "get_sheet", lambda: FakeSheet()):
        products = tools.list_products()

    assert len(products) == 2
    by_id = {p["product_id"]: p for p in products}
    assert by_id["001"]["name"] == "Nike Air Zoom size 42"
    assert by_id["001"]["price"] == 120.0
    assert by_id["001"]["stock"] == 3 and by_id["001"]["reserved"] == 1
    assert by_id["001"]["available"] == 2
    assert by_id["010"]["price"] == 20.0 and by_id["010"]["available"] == 10

    print(f"Found {len(products)} products:\n")
    for p in products:
        print(
            f"- {p['name']} | price={p['price']} | "
            f"stock={p['stock']} | reserved={p['reserved']}"
        )
    print("\nAll product catalog tests passed")


if __name__ == "__main__":
    main()
