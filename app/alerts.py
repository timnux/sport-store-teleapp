"""Persistent manager alerts (human handoff, out-of-stock requests).

Stored in an ``Alerts`` tab that is created on demand. Columns:
alert_id, created_at, type, channel, chat_id, reason, message, status
"""
import gspread

from app.sheets import append_row, get_sheet
from app.tools import LOCK, _fmt_id, _now, _read_table

ALERTS_TAB = "Alerts"
ALERT_HEADERS = [
    "alert_id",
    "created_at",
    "type",
    "channel",
    "chat_id",
    "reason",
    "message",
    "status",
]


def _alerts_ws(sheet=None):
    sheet = sheet or get_sheet()
    try:
        ws = sheet.worksheet(ALERTS_TAB)
    except gspread.WorksheetNotFound:
        ws = sheet.add_worksheet(
            title=ALERTS_TAB, rows=1000, cols=len(ALERT_HEADERS)
        )
        ws.update([ALERT_HEADERS], "A1", value_input_option="USER_ENTERED")
        return ws
    values = ws.get_all_values()
    if not values:
        ws.update([ALERT_HEADERS], "A1", value_input_option="USER_ENTERED")
    return ws


def _alert(rec):
    return {
        "alert_id": _fmt_id(rec.get("alert_id", "")),
        "created_at": str(rec.get("created_at", "")).strip(),
        "type": str(rec.get("type", "")).strip() or "handoff",
        "channel": str(rec.get("channel", "")).strip(),
        "chat_id": str(rec.get("chat_id", "")).strip(),
        "reason": str(rec.get("reason", "")).strip(),
        "message": str(rec.get("message", "")).strip(),
        "status": str(rec.get("status", "")).strip().lower() or "open",
    }


def log_alert(alert_type, channel, chat_id, reason="", message="", status="open"):
    """Append one alert to the Alerts tab and return the stored record."""
    with LOCK:
        ws = _alerts_ws()
        _headers, rows = _read_table(ws)
        max_id = 0
        for _, rec in rows:
            aid = str(rec.get("alert_id", "")).strip()
            if aid.isdigit():
                max_id = max(max_id, int(aid))
        record = {
            "alert_id": _fmt_id(max_id + 1),
            "created_at": _now(),
            "type": str(alert_type or "handoff").strip(),
            "channel": str(channel or "").strip(),
            "chat_id": str(chat_id or "").strip(),
            "reason": str(reason or "").strip(),
            "message": str(message or "").strip(),
            "status": str(status or "open").strip().lower(),
        }
        append_row(
            ws,
            [record[h] for h in ALERT_HEADERS],
            value_input_option="USER_ENTERED",
        )
        return record


def list_alerts(status="all"):
    """Return alerts newest first. status: 'all', 'open' or 'resolved'."""
    ws = _alerts_ws()
    _headers, rows = _read_table(ws)
    alerts = []
    for _, rec in rows:
        if not any(str(v).strip() for v in rec.values()):
            continue
        alerts.append(_alert(rec))
    wanted = str(status or "all").strip().lower()
    if wanted in ("open", "resolved"):
        alerts = [a for a in alerts if a["status"] == wanted]
    alerts.sort(key=lambda a: (a["created_at"], a["alert_id"]), reverse=True)
    return alerts


def resolve_alert(alert_id):
    """Mark an alert resolved. Idempotent: resolving an already resolved alert
    succeeds with already=True."""
    with LOCK:
        ws = _alerts_ws()
        headers, rows = _read_table(ws)
        col = {h: i + 1 for i, h in enumerate(headers)}
        wanted = _fmt_id(alert_id)
        for row_number, rec in rows:
            if _fmt_id(rec.get("alert_id", "")) == wanted:
                current = _alert(rec)
                if current["status"] == "resolved":
                    return {"success": True, "already": True, "alert": current}
                ws.update_cell(row_number, col.get("status", len(ALERT_HEADERS)), "resolved")
                current["status"] = "resolved"
                return {"success": True, "already": False, "alert": current}
        return {"success": False, "error": f"Alert '{alert_id}' not found"}
