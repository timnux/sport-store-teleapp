"""Small persistent key/value state backed by a Google Sheets ``State`` tab.

Used for durable Telegram update dedupe and order drafts so a Railway restart
does not re-process old updates or lose a customer's order draft. The tab is
created on demand with headers ``key, value, updated_at`` and JSON-encoded
values.

All public operations are best-effort: if the Sheets API is unavailable the
in-memory copy is still used and a warning is logged; callers never see an
exception. A short failure cooldown avoids hammering the Sheets API on every
message while it is down.

Test hook: patch ``state_store.get_sheet`` with ``lambda: None`` to run
memory-only, or with a fake sheet implementing ``worksheet``/``add_worksheet``.
Call ``reset_state_store()`` between tests.
"""
import json
import logging
import os
import threading
import time
from datetime import datetime, timezone

import gspread

from app.sheets import get_sheet

logger = logging.getLogger(__name__)

STATE_TAB = "State"
STATE_HEADERS = ["key", "value", "updated_at"]
UPDATE_DEDUPE_KEY = "telegram:seen_update_ids"
UPDATE_DEDUPE_MAX_IDS = 500
DEFAULT_RETRY_SECONDS = 30

_lock = threading.RLock()
_clock = time.monotonic

_cache = {}
_rows = {}
_pending = {}
_loaded = False
_ws = None
_failed_until = 0.0

_recent_update_ids = []
_recent_update_id_set = set()
_update_ids_loaded = False


def _retry_seconds():
    raw = str(os.environ.get("STATE_STORE_RETRY_SECONDS", "") or "").strip()
    if not raw:
        return DEFAULT_RETRY_SECONDS
    try:
        return max(1, int(raw))
    except ValueError:
        return DEFAULT_RETRY_SECONDS


def _now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _state_ws(sheet):
    try:
        ws = sheet.worksheet(STATE_TAB)
    except gspread.WorksheetNotFound:
        ws = sheet.add_worksheet(
            title=STATE_TAB, rows=1000, cols=len(STATE_HEADERS)
        )
        ws.update([STATE_HEADERS], "A1", value_input_option="USER_ENTERED")
        return ws
    values = ws.get_all_values()
    if not values:
        ws.update([STATE_HEADERS], "A1", value_input_option="USER_ENTERED")
    return ws


def _mark_failed_locked(exc=None):
    global _ws, _loaded, _failed_until
    _ws = None
    _loaded = False
    _failed_until = _clock() + _retry_seconds()
    if exc is not None:
        logger.warning(
            "[state] persistent state unavailable; using memory fallback: %s: %s",
            type(exc).__name__,
            exc,
        )


def _get_ws_locked():
    global _ws, _failed_until
    if _ws is not None:
        return _ws
    if _clock() < _failed_until:
        return None
    try:
        sheet = get_sheet()
    except Exception as exc:
        _mark_failed_locked(exc)
        return None
    if sheet is None:
        # Explicitly disabled (memory-only test hook): stay quiet.
        _failed_until = _clock() + _retry_seconds()
        return None
    try:
        _ws = _state_ws(sheet)
        return _ws
    except Exception as exc:
        _mark_failed_locked(exc)
        return None


def _write_row_locked(ws, key, raw):
    """Insert/update/delete one State row. ``raw=None`` deletes the key."""
    row = _rows.get(key)
    if raw is None:
        if not row:
            return
        delete_rows = getattr(ws, "delete_rows", None)
        if callable(delete_rows):
            delete_rows(row)
        else:
            ws.update_cell(row, 2, "")
            ws.update_cell(row, 3, _now_iso())
        _rows.pop(key, None)
        for other_key, other_row in list(_rows.items()):
            if other_row > row:
                _rows[other_key] = other_row - 1
        return

    stamp = _now_iso()
    if row:
        ws.update(
            [[key, raw, stamp]],
            f"A{row}",
            value_input_option="RAW",
        )
        return
    values = ws.get_all_values()
    next_row = max(len(values) + 1, max(_rows.values(), default=1) + 1)
    ws.update(
        [[key, raw, stamp]],
        f"A{next_row}",
        value_input_option="RAW",
    )
    _rows[key] = next_row


def _ensure_loaded_locked():
    """Load the State tab once and flush any pending writes."""
    global _loaded
    if _loaded and _ws is not None:
        return _ws
    ws = _get_ws_locked()
    if ws is None:
        return None
    try:
        values = ws.get_all_values()
    except Exception as exc:
        _mark_failed_locked(exc)
        return None

    _rows.clear()
    cache = {}
    for idx, row in enumerate(values[1:], start=2):
        if not row:
            continue
        key = str(row[0]).strip()
        if not key:
            continue
        raw = str(row[1]) if len(row) > 1 else ""
        _rows[key] = idx
        if key in _pending:
            continue
        if raw != "":
            cache[key] = raw

    for key, raw in _pending.items():
        if raw is None:
            cache.pop(key, None)
        else:
            cache[key] = raw
    _cache.clear()
    _cache.update(cache)

    for key, raw in list(_pending.items()):
        try:
            _write_row_locked(ws, key, raw)
        except Exception as exc:
            _mark_failed_locked(exc)
            return None
        _pending.pop(key, None)

    _loaded = True
    return ws


def _decode(raw, key):
    if raw in (None, ""):
        return True, None
    try:
        return True, json.loads(raw)
    except (TypeError, ValueError):
        logger.warning("[state] ignoring corrupt value for key %s", key)
        return True, None


def _get_json_status_locked(key):
    """Return ``(sheet_loaded, value)``; falls back to the memory cache."""
    key = str(key)
    ws = _ensure_loaded_locked()
    if key in _cache:
        _ok, value = _decode(_cache.get(key), key)
        return (ws is not None), value
    if ws is None:
        return False, None
    return True, None


def _set_json_locked(key, value):
    key = str(key)
    raw = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    ws = _ensure_loaded_locked()
    _cache[key] = raw
    if ws is None:
        _pending[key] = raw
        return False
    try:
        _write_row_locked(ws, key, raw)
    except Exception as exc:
        _pending[key] = raw
        _mark_failed_locked(exc)
        return False
    _pending.pop(key, None)
    return True


def _delete_key_locked(key):
    key = str(key)
    _cache.pop(key, None)
    ws = _ensure_loaded_locked()
    _cache.pop(key, None)
    if ws is None:
        _pending[key] = None
        return False
    try:
        _write_row_locked(ws, key, None)
    except Exception as exc:
        _pending[key] = None
        _mark_failed_locked(exc)
        return False
    _pending.pop(key, None)
    return True


def get_json(key):
    """Read and JSON-decode one state value (None if missing/unavailable)."""
    try:
        with _lock:
            _ok, value = _get_json_status_locked(key)
            return value
    except Exception as exc:
        logger.warning("[state] get_json error: %s: %s", type(exc).__name__, exc)
        return None


def set_json(key, value):
    """JSON-encode and persist one state value. Returns True if persisted."""
    try:
        with _lock:
            return _set_json_locked(key, value)
    except Exception as exc:
        logger.warning("[state] set_json error: %s: %s", type(exc).__name__, exc)
        return False


def delete_state(key):
    """Remove one state key (best effort). Returns True if persisted."""
    try:
        with _lock:
            return _delete_key_locked(key)
    except Exception as exc:
        logger.warning("[state] delete_state error: %s: %s", type(exc).__name__, exc)
        return False


def delete_prefix(prefix):
    """Remove every known key starting with ``prefix`` (best effort)."""
    prefix = str(prefix)
    try:
        with _lock:
            _ensure_loaded_locked()
            keys = {
                key
                for key in (*_cache.keys(), *_rows.keys(), *_pending.keys())
                if key.startswith(prefix)
            }
            ok = True
            for key in keys:
                ok = _delete_key_locked(key) and ok
            return ok
    except Exception as exc:
        logger.warning("[state] delete_prefix error: %s: %s", type(exc).__name__, exc)
        return False


def remember_update(update_id):
    """Return True if this Telegram update_id was already seen; else remember it.

    Keeps a bounded in-memory list for the fast path and persists it to the
    State tab so retries after a process restart are still deduplicated.
    """
    global _update_ids_loaded
    uid = str(update_id)
    try:
        with _lock:
            if not _update_ids_loaded:
                ok, stored = _get_json_status_locked(UPDATE_DEDUPE_KEY)
                if ok or UPDATE_DEDUPE_KEY in _cache:
                    if isinstance(stored, list):
                        merged = [str(item) for item in stored]
                        seen = set(merged)
                        for existing in _recent_update_ids:
                            if existing not in seen:
                                merged.append(existing)
                                seen.add(existing)
                        kept = merged[-UPDATE_DEDUPE_MAX_IDS:]
                        _recent_update_ids[:] = kept
                        _recent_update_id_set.clear()
                        _recent_update_id_set.update(kept)
                    _update_ids_loaded = True
            if uid in _recent_update_id_set:
                return True
            _recent_update_ids.append(uid)
            _recent_update_id_set.add(uid)
            while len(_recent_update_ids) > UPDATE_DEDUPE_MAX_IDS:
                old = _recent_update_ids.pop(0)
                _recent_update_id_set.discard(old)
            _set_json_locked(UPDATE_DEDUPE_KEY, list(_recent_update_ids))
            return False
    except Exception as exc:
        logger.warning("[state] remember_update error: %s: %s", type(exc).__name__, exc)
        return uid in _recent_update_id_set


def reset_state_store():
    """Clear all in-memory state and caches (tests/simulated restart)."""
    global _loaded, _ws, _failed_until, _update_ids_loaded
    with _lock:
        _cache.clear()
        _rows.clear()
        _pending.clear()
        _loaded = False
        _ws = None
        _failed_until = 0.0
        _recent_update_ids.clear()
        _recent_update_id_set.clear()
        _update_ids_loaded = False
