import os

from google import genai
from google.genai import types

from app.sheets import append_row, get_sheet
from app.tools import _now, _read_table, check_stock, search_product

MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite")
MAX_TOOL_ROUNDS = 5
HISTORY_LIMIT = 5

client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])

TOOLS = {
    "search_product": search_product,
    "check_stock": check_stock,
}

SYSTEM_PROMPT = """You are a polite, friendly sales assistant for an online shop.
You serve customers in Khmer and English.

Rules:
1. Reply in the same language the customer uses (Khmer if they write Khmer, English if they write English).
2. Be polite and concise. Use polite Khmer words such as បាទ/ចាស and សូម.
3. NEVER invent prices, stock quantities, product names, or order details. Always get them from tools.
4. For any question about products, price, or stock:
   - Call search_product first to find the product and its product_id.
   - Then call check_stock with the product_id and the quantity the customer asks about.
   - Answer ONLY from the tool results.
5. If a product does not exist, say politely that the shop does not have it.
   You may suggest similar products found by search_product. Never make up a product.
6. If the customer asks for more than the available quantity, tell them the available quantity
   and ask if they want that amount.
7. You cannot create or confirm orders yet. If the customer wants to order, say a staff member
   will help them with the order shortly.
8. If you are not sure about something, call a tool or say you will check. Do not guess.
9. If someone asks whether you can check the product catalog, stock, or Google Sheets,
   say yes — you can look up products, prices, and real-time stock. Then ask what
   product they are looking for. Never say you cannot access Google Sheets.
"""

CONFIG = types.GenerateContentConfig(
    system_instruction=SYSTEM_PROMPT,
    tools=[search_product, check_stock],
    automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
)

FALLBACK_TEXT = "សូមអភ័យទោស ខ្ញុំមិនអាចរកចម្លើយបានទេឥឡូវនេះ។ សូមព្យាយាមម្តងទៀត។"


def _conversation_id(channel, user_id):
    return f"{channel}:{user_id}"


def load_history(channel, user_id, limit=HISTORY_LIMIT):
    ws = get_sheet().worksheet("Conversations")
    _, rows = _read_table(ws)
    cid = _conversation_id(channel, user_id)
    history = []
    for _, rec in rows:
        if str(rec.get("conversation_id", "")).strip() != cid:
            continue
        role = str(rec.get("role", "")).strip().lower()
        text = str(rec.get("message", "")).strip()
        if role not in {"user", "assistant"} or not text:
            continue
        history.append((role, text))
    return history[-limit:]


def save_message(channel, user_id, role, text):
    ws = get_sheet().worksheet("Conversations")
    append_row(
        ws,
        [_conversation_id(channel, user_id), channel, str(user_id), role, text, _now()],
        value_input_option="RAW",
    )


def _build_contents(history, user_text):
    contents = []
    for role, text in history:
        gemini_role = "user" if role == "user" else "model"
        contents.append(
            types.Content(role=gemini_role, parts=[types.Part.from_text(text=text)])
        )
    contents.append(
        types.Content(role="user", parts=[types.Part.from_text(text=user_text)])
    )
    return contents


def chat(user_text, user_id="local", channel="terminal"):
    history = load_history(channel, user_id)
    save_message(channel, user_id, "user", user_text)
    contents = _build_contents(history, user_text)

    final_text = ""
    for _ in range(MAX_TOOL_ROUNDS):
        response = client.models.generate_content(
            model=MODEL, contents=contents, config=CONFIG
        )
        calls = response.function_calls or []
        if not calls:
            final_text = (response.text or "").strip()
            break

        contents.append(response.candidates[0].content)
        response_parts = []
        for call in calls:
            args = dict(call.args or {})
            print(f"[tool] {call.name}({args})")
            handler = TOOLS.get(call.name)
            if handler is None:
                result = {"error": f"Unknown tool: {call.name}"}
            else:
                try:
                    result = handler(**args)
                except Exception as exc:
                    result = {"error": f"{type(exc).__name__}: {exc}"}
            response_parts.append(
                types.Part.from_function_response(
                    name=call.name, response={"result": result}
                )
            )
        contents.append(types.Content(role="user", parts=response_parts))
    else:
        final_text = FALLBACK_TEXT

    final_text = final_text or FALLBACK_TEXT
    save_message(channel, user_id, "assistant", final_text)
    return final_text


def main():
    print("AI Sales Assistant — terminal chat (type 'exit' to stop)")
    while True:
        try:
            text = input("You: ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if not text:
            continue
        if text.lower() in {"exit", "quit"}:
            break
        reply = chat(text, user_id="local", channel="terminal")
        print(f"AI: {reply}\n")


if __name__ == "__main__":
    main()
