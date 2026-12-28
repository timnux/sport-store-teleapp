from unittest.mock import patch

import app.tools as tools

PRODUCT_HEADERS = [
    "product_id", "name", "category", "price", "stock", "reserved",
    "image_url", "description",
]
PRODUCT_ROWS = [
    ["001", "Nike Air Zoom size 42", "shoes", "120", "3", "0", "", "Nike running shoes"],
    ["010", "Sandal", "shoes", "20", "10", "0", "", "Casual sandal"],
]


class FakeWS:
    def __init__(self, rows):
        self.rows = [list(r) for r in rows]

    def get_all_values(self):
        return [list(r) for r in self.rows]

    def update_cell(self, row, col, value):
        while len(self.rows[row - 1]) < col:
            self.rows[row - 1].append("")
        self.rows[row - 1][col - 1] = value


class FakeSheet:
    def __init__(self):
        self.products = FakeWS([PRODUCT_HEADERS, *PRODUCT_ROWS])

    def worksheet(self, name):
        assert name == "Products", name
        return self.products


def main():
    sheet = FakeSheet()
    with patch.object(tools, "get_sheet", lambda: sheet):
        print("== search_product('nike') ==")
        found = tools.search_product("nike")
        assert [p["product_id"] for p in found] == ["001"]
        assert found[0]["available"] == 3
        print(found[0]["product_id"], found[0]["name"], "price:", found[0]["price"],
              "available:", found[0]["available"])

        print("\n== Scenario: reserve 4 when stock is 3 ==")
        r = tools.reserve_stock("001", 4)
        print("reserve 4 ->", r)
        assert r["success"] is False
        s = tools.check_stock("001", 4)
        assert s["stock"] == 3 and s["reserved"] == 0 and s["available"] == 3
        print("stock unchanged: stock=3 reserved=0 available=3")

        print("\n== reserve 3 succeeds, then a 4th fails ==")
        r1 = tools.reserve_stock("001", 3)
        print("reserve 3 ->", r1)
        assert r1["success"] is True and r1["reserved"] == 3
        r2 = tools.reserve_stock("001", 1)
        print("reserve 1 ->", r2)
        assert r2["success"] is False
        s = tools.check_stock("001", 1)
        assert s["stock"] == 3 and s["reserved"] == 3 and s["available"] == 0

    print("\nAll tool tests passed")


if __name__ == "__main__":
    main()
