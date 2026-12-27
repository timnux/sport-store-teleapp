from app.sheets import get_sheet
from app.tools import search_product, check_stock, reserve_stock


def reset_reserved(product_id):
    ws = get_sheet().worksheet("Products")
    values = ws.get_all_values()
    headers = [h.strip() for h in values[0]]
    cols = {h: i + 1 for i, h in enumerate(headers)}
    for row_number, row in enumerate(values[1:], start=2):
        if row and row[0].strip() == product_id:
            ws.update_cell(row_number, cols["reserved"], 0)


def main():
    print("== search_product('nike') ==")
    for p in search_product("nike"):
        print(p["product_id"], p["name"], "price:", p["price"], "available:", p["available"])

    print("\n== Scenario: reserve 4 when stock is 3 ==")
    reset_reserved("001")
    r = reserve_stock("001", 4)
    print("reserve 4 ->", r)
    assert r["success"] is False
    s = check_stock("001", 4)
    assert s["stock"] == 3 and s["reserved"] == 0 and s["available"] == 3
    print("stock unchanged: stock=3 reserved=0 available=3")

    print("\n== reserve 3 succeeds, then a 4th fails ==")
    r1 = reserve_stock("001", 3)
    print("reserve 3 ->", r1)
    assert r1["success"] is True and r1["reserved"] == 3
    r2 = reserve_stock("001", 1)
    print("reserve 1 ->", r2)
    assert r2["success"] is False
    s = check_stock("001", 1)
    assert s["stock"] == 3 and s["reserved"] == 3 and s["available"] == 0

    reset_reserved("001")
    print("\nAll Step 2 tests passed")


if __name__ == "__main__":
    main()
