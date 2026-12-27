import os
from pathlib import Path

from dotenv import load_dotenv
import gspread

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

_client = None
_sheet = None


def get_sheet():
    global _client, _sheet
    if _sheet is None:
        key_file = os.environ.get("GOOGLE_SERVICE_ACCOUNT_FILE", "service_account.json")
        key_path = Path(key_file)
        if not key_path.is_absolute():
            key_path = ROOT / key_path
        _client = gspread.service_account(filename=str(key_path))
        _sheet = _client.open_by_key(os.environ["GOOGLE_SHEET_ID"])
    return _sheet
