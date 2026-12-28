import asyncio
import json
from unittest.mock import patch

import gspread

import app.order_flow as order_flow
import app.state_store as state_store
import app.telegram_bot as tb
import app.tools as tools

PRODUCT_HEADERS = [
    "product_id", "name", "category", "price", "stock", "reserved",
    "image_url", "description",
]
PRODUCT_ROWS = [
    ["001", "Nike Air Zoom size 42", "shoes", "120", "3", "0", "", ""],
    ["010", "Sandal", "shoes", "20", "10", "0", "", ""],
]
CUSTOMER_HEADERS = ["customer_id", "name", "phone", "address", "channel", "created_at"]
ORDER_HEADERS = [
    "order_id", "customer_id", "items", "total", "status", "created_at",
    "channel", "customer_chat_id", "language",
]


class FakeWS:
    def __init__(self, rows=None):
        self.rows = [list(r) for r in (rows or [])]

    def get_all_values(self):
        return [list(r) for r in self.rows]

    def update_cell(self, row, col, value):
        while len(self.rows) < row:
            self.rows.append([])
        row_values = self.rows[row - 1]
        while len(row_values) < col:
            row_values.append("")
        row_values[col - 1] = value

    def update(self, values, range_name, value_input_option=None):
        digits = "".join(ch for ch in str(range_name) if ch.isdigit())
        start = int(digits) if digits else 1
        for offset, row_values in enumerate(values):
            index = start - 1 + offset
            while len(self.rows) <= index:
                self.rows.append([])
            self.rows[index] = list(row_values)

    def delete_rows(self, row):
        del self.rows[row - 1]


class FakeSheet:
    def __init__(self, with_store=False):
        self.worksheets = {}
        if with_store:
            self.worksheets["Products"] = FakeWS([PRODUCT_HEADERS, *PRODUCT_ROWS])
            self.worksheets["Customers"] = FakeWS([CUSTOMER_HEADERS])
            self.worksheets["Orders"] = FakeWS([ORDER_HEADERS])

    def worksheet(self, name):
        if name not in self.worksheets:
            raise gspread.WorksheetNotFound(name)
        return self.worksheets[name]

    def add_worksheet(self, title=None, rows=1000, cols=26):
        ws = FakeWS([])
        self.worksheets[title] = ws
        return ws


def state_rows(sheet):
    values = sheet.worksheets["State"].get_all_values()[1:]
    return [row for row in values if any(str(cell).strip() for cell in row)]


def context_for(conversation_id, text, turn_id):
    return {
        "conversation_id": conversation_id,
        "channel": "telegram",
        "user_id": conversation_id.split(":", 1)[1],
        "user_text": text,
        "language": "English",
        "turn_id": turn_id,
    }


def test_state_tab_autocreated_upsert_and_delete():
    sheet = FakeSheet(with_store=False)
    with patch.object(state_store, "get_sheet", lambda: sheet):
        state_store.reset_state_store()
        try:
            assert state_store.set_json("alpha", {"name": "សុខា", "n": 1}) is True
            assert state_store.set_json("beta", [1, 2, 3]) is True
            values = sheet.worksheets["State"].get_all_values()
            assert values[0] == ["key", "value", "updated_at"]
            assert len(state_rows(sheet)) == 2
            assert state_store.get_json("alpha") == {"name": "សុខា", "n": 1}
            assert state_store.get_json("beta") == [1, 2, 3]
            assert state_store.get_json("missing") is None

            # Upsert updates the existing row instead of appending duplicates.
            assert state_store.set_json("alpha", {"n": 2}) is True
            assert len(state_rows(sheet)) == 2
            assert state_store.get_json("alpha") == {"n": 2}

            assert state_store.delete_state("alpha") is True
            assert state_store.get_json("alpha") is None
            rows = state_rows(sheet)
            assert len(rows) == 1 and rows[0][0] == "beta"
            assert state_store.delete_state("missing") is True
        finally:
            state_store.reset_state_store()
    print("ok: State tab auto-created, upsert updates rows, delete removes key")


def test_state_falls_back_to_memory_when_sheets_unavailable():
    def boom():
        raise RuntimeError("sheets down")

    with patch.object(state_store, "get_sheet", boom):
        state_store.reset_state_store()
        try:
            assert state_store.set_json("k", {"v": 1}) is False
            assert state_store.get_json("k") == {"v": 1}
            assert state_store.delete_state("k") is False
            assert state_store.get_json("k") is None
            assert state_store.remember_update(1) is False
            assert state_store.remember_update(1) is True
            assert state_store.remember_update(2) is False
        finally:
            state_store.reset_state_store()

    with patch.object(state_store, "get_sheet", lambda: None):
        state_store.reset_state_store()
        try:
            assert state_store.set_json("mem", {"ok": True}) is False
            assert state_store.get_json("mem") == {"ok": True}
        finally:
            state_store.reset_state_store()
    print("ok: state store degrades to memory without raising when Sheets is unavailable")


def test_update_dedupe_persists_across_cache_reset_and_prunes():
    sheet = FakeSheet(with_store=False)
    with patch.object(state_store, "get_sheet", lambda: sheet), \
            patch.object(state_store, "UPDATE_DEDUPE_MAX_IDS", 4):
        state_store.reset_state_store()
        try:
            assert state_store.remember_update(100) is False
            assert state_store.remember_update(100) is True
            assert state_store.remember_update(101) is False
            rows = state_rows(sheet)
            assert len(rows) == 1 and rows[0][0] == state_store.UPDATE_DEDUPE_KEY
            assert json.loads(rows[0][1]) == ["100", "101"]

            # Simulated restart: memory cleared, same Sheets backing.
            state_store.reset_state_store()
            assert state_store.remember_update(100) is True
            assert state_store.remember_update(102) is False
            assert state_store.remember_update(4) is False
            assert state_store.remember_update(5) is False
            stored = json.loads(state_rows(sheet)[0][1])
            assert stored == ["101", "102", "4", "5"], stored

            assert state_store.remember_update(100) is False
            stored = json.loads(state_rows(sheet)[0][1])
            assert stored == ["102", "4", "5", "100"], stored

            state_store.reset_state_store()
            assert state_store.remember_update(100) is True
            assert state_store.remember_update(101) is False
        finally:
            state_store.reset_state_store()
    print("ok: update dedupe survives cache reset and keeps only the newest ids")


async def test_handle_update_dedupes_duplicates_across_restart():
    sheet = FakeSheet(with_store=False)
    handled = []

    async def fake_callback(callback_query):
        handled.append(callback_query.get("data"))

    with patch.object(state_store, "get_sheet", lambda: sheet), \
            patch.object(tb, "handle_callback_query", fake_callback):
        state_store.reset_state_store()
        try:
            update = {
                "update_id": 970001,
                "callback_query": {"id": "cb1", "data": "confirm:001"},
            }
            await tb.handle_update(update)
            await tb.handle_update(update)
            assert handled == ["confirm:001"]
            state_store.reset_state_store()
            await tb.handle_update(update)
            assert handled == ["confirm:001"]
            await tb.handle_update({
                "update_id": 970002,
                "callback_query": {"id": "cb2", "data": "reject:001"},
            })
            assert handled == ["confirm:001", "reject:001"]
        finally:
            state_store.reset_state_store()
    print("ok: handle_update ignores duplicate update ids even after a restart")


def test_draft_survives_restart_confirm_is_idempotent():
    sheet = FakeSheet(with_store=True)
    with patch.object(tools, "get_sheet", lambda: sheet), \
            patch.object(state_store, "get_sheet", lambda: sheet):
        state_store.reset_state_store()
        order_flow._DRAFTS.clear()
        try:
            token = order_flow.CURRENT_CONTEXT.set(
                context_for("telegram:555", "I want Nike", "t1")
            )
            try:
                prepared = order_flow.prepare_order(
                    "Sokha Chan", "012 345 678", "Phnom Penh",
                    [{"product_id": "001", "qty": 1}],
                )
            finally:
                order_flow.CURRENT_CONTEXT.reset(token)
            assert prepared["success"] is True, prepared
            draft_id = prepared["draft_id"]
            assert prepared["status"] == "awaiting_confirmation"
            assert sheet.worksheets["Products"].get_all_values()[1][5] == "0"
            rows = [r for r in state_rows(sheet) if r[0] == "order_draft:telegram:555"]
            assert len(rows) == 1
            persisted = json.loads(rows[0][1])
            assert persisted["draft_id"] == draft_id
            assert persisted["status"] == "pending_confirmation"
            assert persisted["customer"]["phone"] == "012345678"

            # Simulated Railway restart between draft and confirmation.
            state_store.reset_state_store()
            order_flow._DRAFTS.clear()

            token = order_flow.CURRENT_CONTEXT.set(
                context_for("telegram:555", "Nike again", "t2")
            )
            try:
                again = order_flow.prepare_order(
                    "Sokha Chan", "012345678", "Phnom Penh",
                    [{"product_id": "1", "qty": 1}],
                )
            finally:
                order_flow.CURRENT_CONTEXT.reset(token)
            assert again["success"] is True and again["draft_id"] == draft_id
            rows = [r for r in state_rows(sheet) if r[0] == "order_draft:telegram:555"]
            assert len(rows) == 1

            # Customer confirms after another restart; draft loads from Sheets.
            state_store.reset_state_store()
            order_flow._DRAFTS.clear()
            token = order_flow.CURRENT_CONTEXT.set(
                context_for("telegram:555", "yes", "t3")
            )
            try:
                confirmed = order_flow.confirm_order()
            finally:
                order_flow.CURRENT_CONTEXT.reset(token)
            assert confirmed["success"] is True, confirmed
            assert confirmed["order_id"] == "001"
            assert int(sheet.worksheets["Products"].get_all_values()[1][5]) == 1
            assert len(sheet.worksheets["Orders"].get_all_values()) == 2
            rows = [r for r in state_rows(sheet) if r[0] == "order_draft:telegram:555"]
            persisted = json.loads(rows[0][1])
            assert persisted["status"] == "confirmed"
            assert persisted["order"]["order_id"] == "001"

            # Confirming again after a restart is idempotent.
            state_store.reset_state_store()
            order_flow._DRAFTS.clear()
            token = order_flow.CURRENT_CONTEXT.set(
                context_for("telegram:555", "yes", "t4")
            )
            try:
                again_confirm = order_flow.confirm_order()
            finally:
                order_flow.CURRENT_CONTEXT.reset(token)
            assert again_confirm["success"] is True
            assert again_confirm.get("already_confirmed") is True
            assert again_confirm["order_id"] == "001"
            assert len(sheet.worksheets["Orders"].get_all_values()) == 2
        finally:
            order_flow._DRAFTS.clear()
            state_store.reset_state_store()
    print("ok: order draft survives restarts and confirm remains idempotent")


def test_clear_draft_and_handoff_delete_persisted_drafts():
    sheet = FakeSheet(with_store=True)
    with patch.object(tools, "get_sheet", lambda: sheet), \
            patch.object(state_store, "get_sheet", lambda: sheet):
        state_store.reset_state_store()
        order_flow._DRAFTS.clear()
        try:
            token = order_flow.CURRENT_CONTEXT.set(
                context_for("telegram:556", "I want Nike", "t1")
            )
            try:
                prepared = order_flow.prepare_order(
                    "A", "012345678", "PP", [{"product_id": "001", "qty": 1}]
                )
                assert prepared["success"] is True
                order_flow.clear_draft("telegram:556")
            finally:
                order_flow.CURRENT_CONTEXT.reset(token)
            assert not [r for r in state_rows(sheet) if r[0] == "order_draft:telegram:556"]

            state_store.reset_state_store()
            order_flow._DRAFTS.clear()
            token = order_flow.CURRENT_CONTEXT.set(
                context_for("telegram:556", "yes", "t2")
            )
            try:
                result = order_flow.confirm_order()
            finally:
                order_flow.CURRENT_CONTEXT.reset(token)
            assert result["success"] is False
            assert "No order draft" in result["error"]

            token = order_flow.CURRENT_CONTEXT.set(
                context_for("telegram:557", "I want Nike", "t3")
            )
            try:
                prepared = order_flow.prepare_order(
                    "B", "012345679", "PP", [{"product_id": "001", "qty": 1}]
                )
                assert prepared["success"] is True
                handoff = order_flow.request_human_handoff("wants owner")
            finally:
                order_flow.CURRENT_CONTEXT.reset(token)
            assert handoff["success"] is True
            assert not [r for r in state_rows(sheet) if r[0] == "order_draft:telegram:557"]

            token = order_flow.CURRENT_CONTEXT.set(
                context_for("telegram:558", "I want Nike", "t4")
            )
            try:
                prepared = order_flow.prepare_order(
                    "C", "012345670", "PP", [{"product_id": "001", "qty": 1}]
                )
                assert prepared["success"] is True
                order_flow.clear_drafts()
            finally:
                order_flow.CURRENT_CONTEXT.reset(token)
            assert not [r for r in state_rows(sheet) if r[0].startswith("order_draft:")]
        finally:
            order_flow._DRAFTS.clear()
            state_store.reset_state_store()
    print("ok: clear_draft, handoff and clear_drafts remove persisted drafts")


async def main():
    test_state_tab_autocreated_upsert_and_delete()
    test_state_falls_back_to_memory_when_sheets_unavailable()
    test_update_dedupe_persists_across_cache_reset_and_prunes()
    await test_handle_update_dedupes_duplicates_across_restart()
    test_draft_survives_restart_confirm_is_idempotent()
    test_clear_draft_and_handoff_delete_persisted_drafts()
    print("\nAll state persistence tests passed")


if __name__ == "__main__":
    asyncio.run(main())
