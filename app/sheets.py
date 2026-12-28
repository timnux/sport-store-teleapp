import base64
import json
import os
from pathlib import Path

import gspread
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

_client = None
_sheet = None


def get_sheet():
    global _client, _sheet
    if _sheet is None:
        b64_json = os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON_B64", "")
        if b64_json:
            info = json.loads(base64.b64decode(b64_json))
            _client = gspread.service_account_from_dict(info)
        else:
            key_file = os.environ.get("GOOGLE_SERVICE_ACCOUNT_FILE", "service_account.json")
            key_path = Path(key_file)
            if not key_path.is_absolute():
                key_path = ROOT / key_path
            _client = gspread.service_account(filename=str(key_path))
        _sheet = _client.open_by_key(os.environ["GOOGLE_SHEET_ID"])
    return _sheet


def append_row(ws, values, value_input_option="RAW"):
    """Append one row after the last non-empty row of the worksheet."""
    next_row = len(ws.get_all_values()) + 1
    ws.update([values], f"A{next_row}", value_input_option=value_input_option)
    return next_row
