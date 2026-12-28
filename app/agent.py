import logging
import os
import time
import uuid

from google import genai
from google.genai import errors as genai_errors
from google.genai import types

from app import rate_limit
from app.order_flow import (
    CURRENT_CONTEXT,
    confirm_order,
    prepare_order,
    request_human_handoff,
)
from app.rate_limit import GeminiQuotaExceeded
from app.sheets import append_row, get_sheet
from app.tools import _now, _read_table, check_stock, search_product

logger = logging.getLogger(__name__)

MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite")
MAX_TOOL_ROUNDS = 6
HISTORY_LIMIT = 5
GEMINI_MAX_ATTEMPTS = 3
GEMINI_RETRY_BASE_DELAY = 1.0
TRANSIENT_ERROR_CODES = {408, 429, 500, 502, 503, 504}
TRANSIENT_ERROR_NAMES = {
    "TimeoutException",
    "ConnectTimeout",
    "ReadTimeout",
    "WriteTimeout",
    "PoolTimeout",
    "ConnectError",
    "NetworkError",
    "RemoteProtocolError",
}

client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])

TOOLS = {
    "search_product": search_product,
    "check_stock": check_stock,
    "prepare_order": prepare_order,
    "confirm_order": confirm_order,
    "request_human_handoff": request_human_handoff,
}

SYSTEM_PROMPT = """You are a polite, friendly sales assistant for an online shop.
You serve customers in Khmer and English.

Rules:
1. LANGUAGE RULE (most important): Reply ONLY in the same language as the customer's latest message.
   - If the customer writes in Khmer, reply ONLY in Khmer.
   - If the customer writes in English, reply ONLY in English.
   - Never translate, never mix languages in one reply. Product names can stay as-is.
2. Be polite and concise. Use polite Khmer words such as បាទ/ចាស and សូម when replying in Khmer.
3. NEVER invent prices, stock quantities, product names, or order details. Always get them from tools.
4. For any question about products, price, or stock:
   - Call search_product first to find the product and its product_id.
   - The catalog is in English: translate Khmer product words to English in the query
     (e.g. ស្បែកជើង → shoes, អាវ → shirt, ខោ → pants, មួក → cap, កាបូប → bag,
     ទំហំ → size) and use English digits (៤២ → 42).
   - Then call check_stock with the product_id and the quantity the customer asks about.
   - Answer ONLY from the tool results.
5. If a product does not exist, say politely that the shop does not have it.
   You may suggest similar products found by search_product. Never make up a product.
6. OUT OF STOCK: If the product exists but is out of stock (available is 0, or enough is false
   because available is 0), apologize politely and say it is out of stock right now.
   Then call search_product with the category (for example "shoes") and offer 1-2 in-stock
   alternatives (available > 0) with their price. Say you will let the shop staff know about
   their request. NEVER invent a restock date or promise the item will be available.
   The manager is notified automatically by the system.
   If the customer asks for more than the available quantity (but available > 0), tell them
   the available quantity and ask if they want that amount.
7. ORDER FLOW (follow every step, in order):
   a. When the customer wants to buy: find the product with search_product and verify stock
      with check_stock. Ask how many they want if not stated.
   b. Collect the customer's full name, phone number, and delivery address. Ask for any
      missing piece (you may ask for all three in one message). Never make up these details.
      The interface may show buttons to share a phone number and a location on a map.
      Treat a shared phone number as the customer's phone and a shared map link as the
      delivery address. Still ask for any missing piece.
   c. Only after you have name, phone, address, and items, call
      prepare_order(customer_name, phone, address, items=[{product_id, qty}]).
      (Skip search_product on later turns if you already have the product_id.)
   d. Show the customer the order summary from the tool result: each item name, quantity,
      unit price, and total. NEVER calculate or change the total yourself; use the total
      returned by the tool.
   e. Then ask the customer to confirm: in English "Do you confirm this order?" /
      in Khmer "បញ្ជាក់ទេ?" and wait for their NEXT message.
   f. NEVER call confirm_order in the same turn as prepare_order or before the customer
      clearly says yes. When the customer's next message is a clear confirmation
      (yes, ok, confirm, បាទ, ចាស, យល់ព្រម, បញ្ជាក់), call confirm_order() directly with no
      arguments — the system uses the current draft for this conversation. Do NOT call
      prepare_order or search_product again while the customer is confirming.
   g. If the customer says no, wants to cancel, or wants changes (different qty, address,
      item), do NOT call confirm_order. Make the changes with prepare_order again and ask
      for confirmation again. If they cancel, just acknowledge. Calling prepare_order again
      with the same details keeps the same draft.
   h. After confirm_order succeeds, tell the customer: the order number from the tool,
      the total, that the order status is pending, and that a staff member will confirm
      it shortly. NEVER invent an order number, total, or status.
8. If you are not sure about something, call a tool or say you will check. Do not guess.
9. If someone asks whether you can check the product catalog, stock, or Google Sheets,
   say yes — you can look up products, prices, and real-time stock. Then ask what
   product they are looking for. Never say you cannot access Google Sheets.
10. HUMAN HANDOFF: If the customer asks to speak to a human, shop owner, manager, or staff,
    or says they have a complaint, problem, refund, wrong order, or broken item, STOP the
    sales flow (do not call search_product, prepare_order, or confirm_order). Call
    request_human_handoff(reason="short reason") and then tell the customer politely in
    their language that a staff member will contact them shortly. Do not argue or keep selling.
"""

FALLBACK_TEXT = "សូមអភ័យទោស ខ្ញុំមិនអាចរកចម្លើយបានទេឥឡូវនេះ។ សូមព្យាយាមម្តងទៀត។"
FALLBACK_TEXT_EN = "Sorry, I cannot get an answer right now. Please try again."

TRANSCRIBE_PROMPT = (
    "Transcribe this voice message exactly in the language spoken. "
    "Return ONLY the transcribed text without quotes, labels, or translation. "
    "If there is no speech, return an empty string."
)


def _is_transient_gemini_error(exc):
    """True for errors worth retrying (Gemini overload/rate limit/network timeout)."""
    if isinstance(exc, genai_errors.APIError):
        return getattr(exc, "code", None) in TRANSIENT_ERROR_CODES
    if isinstance(exc, (TimeoutError, ConnectionError)):
        return True
    names = {cls.__name__ for cls in type(exc).__mro__}
    return bool(names & TRANSIENT_ERROR_NAMES)


def _generate_content(contents, config):
    attempts = max(1, int(GEMINI_MAX_ATTEMPTS))
    for attempt in range(1, attempts + 1):
        # Count every outgoing Gemini request (including retries) against the
        # daily cap. Quota exhaustion is non-retryable and handled by callers.
        rate_limit.consume_gemini_call()
        try:
            return client.models.generate_content(
                model=MODEL, contents=contents, config=config
            )
        except Exception as exc:
            if not _is_transient_gemini_error(exc) or attempt >= attempts:
                raise
            delay = GEMINI_RETRY_BASE_DELAY * (2 ** (attempt - 1))
            logger.warning(
                "[agent] transient Gemini error (%s code=%s), retry %d/%d in %.1fs",
                type(exc).__name__,
                getattr(exc, "code", ""),
                attempt + 1,
                attempts,
                delay,
            )
            if delay > 0:
                time.sleep(delay)


def transcribe_audio(audio_bytes, mime_type="audio/ogg"):
    part = types.Part.from_bytes(
        data=audio_bytes,
        mime_type=mime_type or "audio/ogg",
    )
    response = _generate_content(
        [part, TRANSCRIBE_PROMPT],
        types.GenerateContentConfig(temperature=0),
    )
    return (response.text or "").strip()


def detect_language(text):
    for ch in str(text or ""):
        if "\u1780" <= ch <= "\u17ff":
            return "Khmer"
    return "English"


def _is_image_url(url):
    return str(url or "").strip().lower().startswith(("http://", "https://"))


def build_config(language):
    instruction = (
        SYSTEM_PROMPT
        + f"\nIMPORTANT: The customer's latest message is in {language}. "
        + f"You MUST reply ONLY in {language}. Do not use the other language."
    )
    return types.GenerateContentConfig(
        system_instruction=instruction,
        tools=[
            search_product,
            check_stock,
            prepare_order,
            confirm_order,
            request_human_handoff,
        ],
        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
    )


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


def _out_of_stock_event(tool_name, result):
    if not isinstance(result, dict):
        return None
    if tool_name == "check_stock":
        if result.get("error") or "product_id" not in result:
            return None
        if result.get("enough") is False and int(result.get("available") or 0) <= 0:
            return {
                "type": "out_of_stock",
                "product_id": str(result.get("product_id") or ""),
                "name": str(result.get("name") or ""),
                "requested": int(result.get("requested") or 0),
                "available": int(result.get("available") or 0),
            }
    if tool_name == "prepare_order":
        if (
            not result.get("success")
            and "not enough stock" in str(result.get("error") or "").lower()
            and int(result.get("available") or 0) <= 0
        ):
            return {
                "type": "out_of_stock",
                "product_id": str(result.get("product_id") or ""),
                "name": str(result.get("name") or ""),
                "requested": int(result.get("requested") or 0),
                "available": int(result.get("available") or 0),
            }
    return None


def chat(
    user_text,
    user_id="local",
    channel="terminal",
    on_order_created=None,
    on_customer_form_needed=None,
    language_override=None,
    on_manager_alert=None,
):
    language = (
        language_override
        if language_override in ("Khmer", "English")
        else detect_language(user_text)
    )
    config = build_config(language)
    history = load_history(channel, user_id)
    save_message(channel, user_id, "user", user_text)
    contents = _build_contents(history, user_text)

    context = {
        "conversation_id": _conversation_id(channel, user_id),
        "channel": channel,
        "user_id": str(user_id),
        "user_text": user_text,
        "language": language,
        "turn_id": uuid.uuid4().hex,
        "on_order_created": on_order_created,
    }
    token = CURRENT_CONTEXT.set(context)
    form_needed = False
    out_of_stock_events = []
    handoff_requested = None
    try:
        final_text = ""
        try:
            for _ in range(MAX_TOOL_ROUNDS):
                response = _generate_content(contents, config)
                calls = response.function_calls or []
                if not calls:
                    final_text = (response.text or "").strip()
                    break

                contents.append(response.candidates[0].content)
                response_parts = []
                for call in calls:
                    args = dict(call.args or {})
                    logger.info("[tool] %s(%s)", call.name, args)
                    handler = TOOLS.get(call.name)
                    if handler is None:
                        result = {"error": f"Unknown tool: {call.name}"}
                    else:
                        try:
                            result = handler(**args)
                        except Exception as exc:
                            result = {"error": f"{type(exc).__name__}: {exc}"}
                    alert = _out_of_stock_event(call.name, result)
                    if alert:
                        out_of_stock_events.append(alert)
                    response_parts.append(
                        types.Part.from_function_response(
                            name=call.name, response={"result": result}
                        )
                    )
                contents.append(types.Content(role="user", parts=response_parts))
            else:
                final_text = FALLBACK_TEXT if language == "Khmer" else FALLBACK_TEXT_EN

            if not final_text:
                final_text = FALLBACK_TEXT if language == "Khmer" else FALLBACK_TEXT_EN
        except GeminiQuotaExceeded as exc:
            logger.warning("[agent] daily Gemini call cap reached: %s", exc)
            final_text = FALLBACK_TEXT if language == "Khmer" else FALLBACK_TEXT_EN
        except Exception as exc:
            # Never leave the customer without a reply when Gemini is down.
            logger.exception("[agent] error: %s: %s", type(exc).__name__, exc)
            final_text = FALLBACK_TEXT if language == "Khmer" else FALLBACK_TEXT_EN
        form_needed = bool(context.get("needs_customer_form"))
        handoff_requested = context.get("handoff_requested")
    finally:
        CURRENT_CONTEXT.reset(token)

    save_message(channel, user_id, "assistant", final_text)
    if form_needed and on_customer_form_needed:
        try:
            on_customer_form_needed()
        except Exception as exc:
            logger.warning("[agent] on_customer_form_needed error: %s: %s", type(exc).__name__, exc)

    alerts = []
    seen = set()
    for event in out_of_stock_events:
        key = (event.get("product_id"), event.get("requested"))
        if key not in seen:
            seen.add(key)
            alerts.append(event)
    if handoff_requested:
        alerts.append({
            "type": "human_handoff",
            "reason": str((handoff_requested or {}).get("reason") or ""),
        })
    if on_manager_alert:
        for alert in alerts:
            try:
                on_manager_alert(alert)
            except Exception as exc:
                logger.warning("[agent] on_manager_alert error: %s: %s", type(exc).__name__, exc)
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
