import json
import threading
from datetime import datetime, timezone

from app.sheets import append_row, get_sheet

LOCK = threading.Lock()

def _now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

def _num(value):
    if value is None:
        return 0.0
    text = str(value).replace("$", "").replace(",", "").strip()
    return float(text) if text else 0.0

def _read_table(ws):
    values = ws.get_all_values()
    if not values:
        return [], []
    headers = [h.strip() for h in values[0]]
    records = []
    for row_number, row in enumerate(values[1:], start=2):
        if not any(str(c).strip() for c in row):
            continue
        row = row + [""] * (len(headers) - len(row))
        records.append((row_number, dict(zip(headers, row, strict=False))))
    return headers, records

def _col(headers):
    return {h: i + 1 for i, h in enumerate(headers)}

def _fmt_id(value):
    text = str(value).strip()
    if text.isdigit():
        return f"{int(text):03d}"
    return text

def _product(rec):
    return {
        "product_id": _fmt_id(rec.get("product_id", "")),
        "name": str(rec.get("name", "")).strip(),
        "category": str(rec.get("category", "")).strip(),
        "price": _num(rec.get("price")),
        "stock": int(_num(rec.get("stock"))),
        "reserved": int(_num(rec.get("reserved"))),
        "image_url": str(rec.get("image_url", "")).strip(),
        "description": str(rec.get("description", "")).strip(),
    }

KHMER_DIGITS = str.maketrans("០១២៣៤៥៦៧៨៩", "0123456789")

KEYWORD_ALIASES = [
    ("ស្បែកជើងស្រួយ", "sandals"),
    ("ស្បែកជើងកីឡា", "shoes"),
    ("ស៊ន់ដាល់", "sandals"),
    ("សានដាល់", "sandals"),
    ("ស្បែកជើង", "shoes"),
    ("អាវយឺត", "shirt"),
    ("អាវក្រៅ", "hoodie"),
    ("អាវ", "shirt"),
    ("ខោខូវប៊យ", "jeans"),
    ("ខោវែង", "jeans"),
    ("ខោ", "pants"),
    ("មួក", "cap"),
    ("កាបូប", "bag"),
    ("ទំហំ", "size"),
]


def _has_khmer(text):
    return any("\u1780" <= ch <= "\u17ff" for ch in str(text))


def _search_tokens(query):
    text = str(query or "").lower().translate(KHMER_DIGITS)
    for khmer, english in KEYWORD_ALIASES:
        text = text.replace(khmer, f" {english} ")
    return [tok for tok in text.split() if tok and not _has_khmer(tok)]


def search_product(query: str) -> list[dict]:
    """Search the product catalog by keyword (name, category, or product_id).
    Returns matching products with product_id, name, category, price, stock, reserved, available, image_url and description.
    """
    tokens = _search_tokens(query)
    if not tokens:
        return []
    ws = get_sheet().worksheet("Products")
    _, rows = _read_table(ws)
    results = []
    for _, rec in rows:
        p = _product(rec)
        haystack = " ".join(
            [p["product_id"], p["name"], p["category"], p["description"]]
        ).lower()
        if all(token in haystack for token in tokens):
            p["available"] = max(0, p["stock"] - p["reserved"])
            results.append(p)
    return results

def list_products() -> list[dict]:
    """List every product in the catalog with available = stock - reserved."""
    ws = get_sheet().worksheet("Products")
    _, rows = _read_table(ws)
    products = []
    for _, rec in rows:
        p = _product(rec)
        p["available"] = max(0, p["stock"] - p["reserved"])
        products.append(p)
    return products


def check_stock(product_id: str, qty: int = 1) -> dict:
    """Check real-time price, stock and availability for one product_id and requested quantity.
    Returns product details including price, stock, reserved, available and enough (whether stock is sufficient).
    """
    qty = int(qty)
    ws = get_sheet().worksheet("Products")
    _, rows = _read_table(ws)
    for _, rec in rows:
        p = _product(rec)
        if p["product_id"].lower() == _fmt_id(product_id).lower():
            p["available"] = max(0, p["stock"] - p["reserved"])
            p["requested"] = qty
            p["enough"] = 0 < qty <= p["available"]
            return p
    return {"error": f"Product '{product_id}' not found"}


def reserve_stock(product_id, qty):
    qty = int(qty)
    if qty <= 0:
        return {"success": False, "error": "Quantity must be at least 1"}
    with LOCK:
        ws = get_sheet().worksheet("Products")
        headers, rows = _read_table(ws)
        cols = _col(headers)
        pid = _fmt_id(product_id).lower()
        for row_number, rec in rows:
            p = _product(rec)
            if p["product_id"].lower() != pid:
                continue
            available = p["stock"] - p["reserved"]
            if qty > available:
                return {
                    "success": False,
                    "error": "Not enough stock",
                    "product_id": p["product_id"],
                    "name": p["name"],
                    "requested": qty,
                    "available": max(0, available),
                    "stock": p["stock"],
                    "reserved": p["reserved"],
                }
            p["reserved"] += qty
            ws.update_cell(row_number, cols["reserved"], p["reserved"])
            return {
                "success": True,
                "product_id": p["product_id"],
                "name": p["name"],
                "requested": qty,
                "stock": p["stock"],
                "reserved": p["reserved"],
                "available": p["stock"] - p["reserved"],
            }
        return {"success": False, "error": f"Product '{product_id}' not found"}


def _find_or_create_customer(ws, customer):
    name = str(customer.get("name", "")).strip()
    phone = str(customer.get("phone", "")).strip()
    address = str(customer.get("address", "")).strip()
    channel = str(customer.get("channel", "")).strip()
    headers, rows = _read_table(ws)
    if phone:
        for _, rec in rows:
            if str(rec.get("phone", "")).strip() == phone:
                return str(rec.get("customer_id", "")).strip()
    max_id = 0
    for _, rec in rows:
        cid = str(rec.get("customer_id", "")).strip()
        if cid.isdigit():
            max_id = max(max_id, int(cid))
    customer_id = _fmt_id(max_id + 1)
    append_row(
        ws,
        [customer_id, name, phone, address, channel, _now()],
        value_input_option="USER_ENTERED",
    )
    return customer_id


def create_order(customer, items):
    customer = customer or {}
    channel = str(customer.get("channel", "")).strip()
    customer_chat_id = str(customer.get("chat_id", "")).strip()
    language = str(customer.get("language", "English")).strip() or "English"
    wanted = []
    for item in items or []:
        pid = _fmt_id(item.get("product_id", ""))
        qty = int(item.get("qty", 0))
        if not pid or qty <= 0:
            return {"success": False, "error": "Each item needs product_id and qty >= 1"}
        wanted.append({"product_id": pid, "qty": qty})
    if not wanted:
        return {"success": False, "error": "Order must contain at least one item"}

    with LOCK:
        sheet = get_sheet()
        pws = sheet.worksheet("Products")
        headers, rows = _read_table(pws)
        cols = _col(headers)
        by_id = {}
        row_of = {}
        for row_number, rec in rows:
            p = _product(rec)
            by_id[p["product_id"].lower()] = p
            row_of[p["product_id"].lower()] = row_number

        needed = {}
        for item in wanted:
            key = item["product_id"].lower()
            p = by_id.get(key)
            if not p:
                return {"success": False, "error": f"Product '{item['product_id']}' not found"}
            needed[p["product_id"]] = needed.get(p["product_id"], 0) + item["qty"]

        order_lines = []
        total = 0.0
        for pid, qty in needed.items():
            p = by_id[pid.lower()]
            available = p["stock"] - p["reserved"]
            if qty > available:
                return {
                    "success": False,
                    "error": f"Not enough stock for {p['name']}",
                    "product_id": p["product_id"],
                    "requested": qty,
                    "available": max(0, available),
                }
            subtotal = round(p["price"] * qty, 2)
            total = round(total + subtotal, 2)
            order_lines.append({
                "product_id": p["product_id"],
                "name": p["name"],
                "qty": qty,
                "unit_price": p["price"],
                "subtotal": subtotal,
            })

        for pid, qty in needed.items():
            p = by_id[pid.lower()]
            pws.update_cell(row_of[pid.lower()], cols["reserved"], p["reserved"] + qty)

        customer_id = _find_or_create_customer(sheet.worksheet("Customers"), customer)

        ows = sheet.worksheet("Orders")
        _, order_rows = _read_table(ows)
        max_order_id = 0
        for _, rec in order_rows:
            oid = str(rec.get("order_id", "")).strip()
            if oid.isdigit():
                max_order_id = max(max_order_id, int(oid))
        order_id = _fmt_id(max_order_id + 1)
        append_row(
            ows,
            [
                order_id,
                customer_id,
                json.dumps(order_lines, ensure_ascii=False),
                total,
                "pending",
                _now(),
                channel,
                customer_chat_id,
                language,
            ],
            value_input_option="USER_ENTERED",
        )
        return {
            "success": True,
            "order_id": order_id,
            "customer_id": customer_id,
            "items": order_lines,
            "total": total,
            "status": "pending",
            "channel": channel,
            "customer_chat_id": customer_chat_id,
            "language": language,
        }


def _get_order(sheet, order_id):
    ows = sheet.worksheet("Orders")
    headers, rows = _read_table(ows)
    cols = _col(headers)
    oid = _fmt_id(order_id)
    for row_number, rec in rows:
        if _fmt_id(rec.get("order_id", "")) == oid:
            return ows, cols, row_number, rec
    return ows, cols, None, None


def _recipient(rec):
    return {
        "customer_chat_id": str(rec.get("customer_chat_id", "")).strip(),
        "channel": str(rec.get("channel", "")).strip(),
        "language": str(rec.get("language", "English")).strip() or "English",
        "total": _num(rec.get("total")),
    }


def _update_product_quantities(sheet, items, stock_delta=0, reserved_delta=0):
    pws = sheet.worksheet("Products")
    headers, rows = _read_table(pws)
    cols = _col(headers)
    by_id = {}
    row_of = {}
    for row_number, rec in rows:
        p = _product(rec)
        by_id[p["product_id"].lower()] = p
        row_of[p["product_id"].lower()] = row_number
    for item in items:
        key = _fmt_id(item.get("product_id", "")).lower()
        qty = int(item.get("qty", 0))
        p = by_id.get(key)
        if not p:
            continue
        if stock_delta:
            pws.update_cell(row_of[key], cols["stock"], max(0, p["stock"] + stock_delta * qty))
        if reserved_delta:
            pws.update_cell(row_of[key], cols["reserved"], max(0, p["reserved"] + reserved_delta * qty))


def release_stock(order_id):
    with LOCK:
        sheet = get_sheet()
        ows, cols, row_number, rec = _get_order(sheet, order_id)
        if rec is None:
            return {"success": False, "error": f"Order '{order_id}' not found"}
        actual_id = str(rec.get("order_id", "")).strip()
        status = str(rec.get("status", "")).strip().lower()
        if status == "rejected":
            return {"success": False, "already": True, "order_id": actual_id, "status": status,
                    "error": "Order is already rejected", **_recipient(rec)}
        if status != "pending":
            return {"success": False, "order_id": actual_id, "status": status,
                    "error": f"Cannot release stock for order in status '{status}'", **_recipient(rec)}
        items = json.loads(rec.get("items") or "[]")
        _update_product_quantities(sheet, items, reserved_delta=-1)
        ows.update_cell(row_number, cols["status"], "rejected")
        return {"success": True, "order_id": actual_id, "status": "rejected",
                "released_items": items, "items": items, **_recipient(rec)}


def update_order_status(order_id, status):
    new_status = str(status or "").strip().lower()
    if new_status == "rejected":
        return release_stock(order_id)
    if new_status != "confirmed":
        return {"success": False, "error": f"Unsupported status '{status}'"}

    with LOCK:
        sheet = get_sheet()
        ows, cols, row_number, rec = _get_order(sheet, order_id)
        if rec is None:
            return {"success": False, "error": f"Order '{order_id}' not found"}
        actual_id = str(rec.get("order_id", "")).strip()
        current = str(rec.get("status", "")).strip().lower()
        if current == "confirmed":
            return {"success": False, "already": True, "order_id": actual_id, "status": current,
                    "error": "Order is already confirmed", **_recipient(rec)}
        if current != "pending":
            return {"success": False, "order_id": actual_id, "status": current,
                    "error": f"Cannot confirm order in status '{current}'", **_recipient(rec)}
        items = json.loads(rec.get("items") or "[]")
        _update_product_quantities(sheet, items, stock_delta=-1, reserved_delta=-1)
        ows.update_cell(row_number, cols["status"], "confirmed")
        return {"success": True, "order_id": actual_id, "status": "confirmed",
                "items": items, **_recipient(rec)}
