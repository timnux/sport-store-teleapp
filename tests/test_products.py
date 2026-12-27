from app.sheets import get_sheet


def main():
    worksheet = get_sheet().worksheet("Products")
    products = worksheet.get_all_records()

    print(f"Found {len(products)} products:\n")
    for p in products:
        print(
            f"- {p['name']} | price={p['price']} | "
            f"stock={p['stock']} | reserved={p['reserved']}"
        )


if __name__ == "__main__":
    main()
