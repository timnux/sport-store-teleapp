import os
from dotenv import load_dotenv
import gspread

load_dotenv()

_client = None
_sheet = None

def get_sheet():
    global _client, _sheet
    if _sheet is None:
        key_file = os.environ.get("GOOGLE_SERVICE_ACCOUNT_FILE", "service_account.json")
        _client = gspread.service_account(filename=key_file)
        _sheet = _client.open_by_key(os.environ["GOOGLE_SHEET_ID"])
    return _sheet
