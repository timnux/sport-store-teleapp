import os
from dotenv import load_dotenv
import gspread


load_dotenv()
sheet_id = os.environ["GOOGLE_SHEET_ID"]
key_file = os.environ.get("GOOGLE_SERVICE_ACCOUNT_FILE", "service_account.json")

client = gspread.service_account(filename=key_file)
sheet = client.open_by_key(sheet_id)
worksheet = sheet.worksheet("Products")
products = worksheet.get_all_records()

print(f"Found {len(products)} products:\n")
for p in products:
     print(f"- {p['name']} | price={p['price']} | stock={p['stock']} | reserved={p['reserved']}")
