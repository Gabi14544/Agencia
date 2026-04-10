import json
import logging
import re

import google.generativeai as genai

from app.agent.prompts import SYSTEM_PROMPT
from app.config import settings

logger = logging.getLogger(__name__)

genai.configure(api_key=settings.gemini_api_key)

_model = genai.GenerativeModel(
    model_name="gemini-2.0-flash",
    system_instruction=SYSTEM_PROMPT,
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


def _parse_response(text: str) -> tuple[str, dict]:
    """
    Extracts the conversational reply and the lead data block from Gemini's response.

    Gemini is instructed to always append:
        [DATOS]{...json...}[/DATOS]

    Returns: (clean_reply_text, lead_updates_dict)
    """
    match = re.search(r"\[DATOS\](.*?)\[/DATOS\]", text, re.DOTALL)
    if not match:
        return text.strip(), {}

    conversational = text[: match.start()].strip()
    json_str = match.group(1).strip()

    lead_updates: dict = {}
    try:
        parsed = json.loads(json_str)
        lead_updates = {k: v for k, v in parsed.items() if v is not None}
    except Exception as exc:
        logger.warning("Could not parse [DATOS] block: %s | raw: %s", exc, json_str)

    return conversational, lead_updates


def get_response(conversation_history: list[dict]) -> tuple[str, dict]:
    """
    Single Gemini API call that returns both the conversational reply and
    the structured lead data extracted from the conversation.

    Returns: (reply_text, lead_updates_dict)
    """
    history, last_user_msg = _to_gemini_history(conversation_history)

    chat = _model.start_chat(history=history)
    response = chat.send_message(last_user_msg)

    return _parse_response(response.text)
