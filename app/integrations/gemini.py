import logging
import re

from google import genai
from google.genai import types

from app.agent.prompts import SYSTEM_PROMPT
from app.config import settings

logger = logging.getLogger(__name__)

_client = genai.Client(api_key=settings.gemini_api_key)
_MODEL = "gemini-2.5-flash"


def _build_contents(conversation_history: list[dict]) -> list:
    """Convert internal history format to google-genai Contents."""
    contents = []
    for msg in conversation_history:
        role = "model" if msg["role"] == "assistant" else "user"
        contents.append(
            types.Content(role=role, parts=[types.Part(text=msg["content"])])
        )
    return contents


def _parse_response(text: str) -> tuple[str, dict]:
    """
    Extracts the conversational reply and the [DATOS]{...}[/DATOS] block.
    Returns: (clean_reply_text, lead_updates_dict)
    """
    import json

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


def get_response(conversation_history: list[dict], catalog_context: str = "") -> tuple[str, dict]:
    """
    Single Gemini API call using google-genai SDK.
    Retries up to 3 times on 503 (high demand) errors.
    Returns: (reply_text, lead_updates_dict)
    """
    import time

    contents = _build_contents(conversation_history)

    system = SYSTEM_PROMPT
    if catalog_context:
        system += (
            "\n\n## Propiedades disponibles en catálogo\n"
            + catalog_context
            + "\nMencioná estas propiedades cuando el usuario pregunte sobre disponibilidad o busque opciones. "
            "Nunca inventes datos que no estén en el catálogo."
        )

    last_exc = None
    for attempt in range(3):
        try:
            response = _client.models.generate_content(
                model=_MODEL,
                contents=contents,
                config=types.GenerateContentConfig(
                    system_instruction=system,
                    max_output_tokens=1024,
                ),
            )
            return _parse_response(response.text)
        except Exception as exc:
            last_exc = exc
            error_str = str(exc)
            # Retry only on 503 (overloaded) or 429 (rate limit)
            if "503" in error_str or "429" in error_str or "UNAVAILABLE" in error_str:
                wait = 2 * (attempt + 1)  # 2s, 4s, 6s
                logger.warning("Gemini %s on attempt %d, retrying in %ds...", error_str[:60], attempt + 1, wait)
                time.sleep(wait)
            else:
                raise  # Non-retriable error, fail immediately

    raise last_exc
