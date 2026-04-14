import json
import logging
import re
import time

import anthropic

from app.agent.prompts import SYSTEM_PROMPT
from app.config import settings

logger = logging.getLogger(__name__)

_client = anthropic.Anthropic(api_key=settings.anthropic_api_key)
_MODEL = "claude-haiku-4-5-20251001"


def _parse_response(text: str) -> tuple[str, dict]:
    """Extract conversational reply and [DATOS]{...}[/DATOS] block."""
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
    Single Claude API call using the [DATOS] pattern.
    Returns: (reply_text, lead_updates_dict)
    Retries up to 3 times on rate limit / overload errors.
    """
    system = SYSTEM_PROMPT
    if catalog_context:
        system += (
            "\n\n## Propiedades disponibles en catálogo (LISTA VIGENTE Y COMPLETA)\n"
            + catalog_context
            + "\n\n**REGLA ABSOLUTA:** Esta es la lista COMPLETA y ACTUAL del catálogo. "
            "Si en la conversación anterior mencionaste propiedades que NO aparecen en esta lista, "
            "esas propiedades ya NO están disponibles — no las repitas ni las menciones. "
            "Solo podés mostrar propiedades que estén en esta lista. Nunca inventes datos."
        )

    messages = [{"role": m["role"], "content": m["content"]} for m in conversation_history]

    last_exc = None
    for attempt in range(3):
        try:
            response = _client.messages.create(
                model=_MODEL,
                max_tokens=1024,
                system=system,
                messages=messages,
            )
            return _parse_response(response.content[0].text)
        except (anthropic.RateLimitError, anthropic.APIStatusError) as exc:
            last_exc = exc
            status = getattr(exc, "status_code", 0)
            if status in (429, 529) or isinstance(exc, anthropic.RateLimitError):
                wait = 2 * (attempt + 1)
                logger.warning("Claude %s on attempt %d, retrying in %ds...", type(exc).__name__, attempt + 1, wait)
                time.sleep(wait)
            else:
                raise

    raise last_exc
