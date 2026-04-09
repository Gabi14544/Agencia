import json
import logging

import google.generativeai as genai

from app.agent.prompts import EXTRACTION_PROMPT, SYSTEM_PROMPT
from app.config import settings

logger = logging.getLogger(__name__)

genai.configure(api_key=settings.gemini_api_key)

_chat_model = genai.GenerativeModel(
    model_name="gemini-2.0-flash",
    system_instruction=SYSTEM_PROMPT,
)

_extract_model = genai.GenerativeModel(
    model_name="gemini-2.0-flash",
)


def _to_gemini_history(conversation_history: list[dict]) -> tuple[list[dict], str]:
    """
    Splits conversation history into:
    - gemini_history: all messages except the last (for start_chat)
    - last_user_message: the current message to send

    Also converts role "assistant" → "model" (Gemini's naming).
    """
    if not conversation_history:
        return [], ""

    prior = conversation_history[:-1]
    last_msg = conversation_history[-1]["content"]

    gemini_history = []
    for msg in prior:
        role = "model" if msg["role"] == "assistant" else "user"
        gemini_history.append({"role": role, "parts": [{"text": msg["content"]}]})

    return gemini_history, last_msg


def get_response(conversation_history: list[dict]) -> tuple[str, dict]:
    """
    Calls Gemini twice:
    1. Conversational reply (the message sent back to the user)
    2. Structured extraction (JSON with lead fields discovered so far)

    Returns: (reply_text, lead_updates_dict)
    """
    history, last_user_msg = _to_gemini_history(conversation_history)

    # ── Step 1: Get the conversational reply ──────────────────────────────────
    chat = _chat_model.start_chat(history=history)
    response = chat.send_message(last_user_msg)
    reply_text = response.text.strip()

    # ── Step 2: Extract structured lead data from the full conversation ───────
    conv_lines = []
    for msg in conversation_history:
        speaker = "Cliente" if msg["role"] == "user" else "Jarvis"
        conv_lines.append(f"{speaker}: {msg['content']}")
    conv_text = "\n".join(conv_lines)

    extraction_prompt = EXTRACTION_PROMPT.format(conversation=conv_text)

    lead_updates: dict = {}
    try:
        extract_response = _extract_model.generate_content(extraction_prompt)
        raw = extract_response.text.strip()

        # Strip markdown code fences if Gemini wraps the JSON
        if raw.startswith("```"):
            lines = raw.splitlines()
            raw = "\n".join(lines[1:-1] if lines[-1] == "```" else lines[1:])

        parsed = json.loads(raw)
        lead_updates = {k: v for k, v in parsed.items() if v is not None}
    except Exception as exc:
        logger.warning("Lead extraction failed (non-critical): %s", exc)

    return reply_text, lead_updates
