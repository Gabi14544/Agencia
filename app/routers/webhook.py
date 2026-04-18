import logging
import re

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.agent.conversation import process_message
from app.database.db import get_db

router = APIRouter()
logger = logging.getLogger(__name__)

_PHONE_RE = re.compile(r"^\d{7,15}$")


def _mask_phone(phone: str) -> str:
    if len(phone) > 4:
        return phone[:3] + "*" * (len(phone) - 3)
    return "***"


@router.post("/webhook/evolution")
async def evolution_webhook(request: Request, db: Session = Depends(get_db)):
    """
    Receives incoming WhatsApp messages from Evolution API.

    Expected payload structure (messages.upsert event):
    {
      "event": "messages.upsert",
      "instance": "...",
      "data": {
        "key": {
          "remoteJid": "5491112345678@s.whatsapp.net",
          "fromMe": false,
          "id": "..."
        },
        "message": {
          "conversation": "Hola, busco departamento"
        },
        ...
      }
    }
    """
    try:
        body = await request.json()
    except Exception:
        return {"status": "ok"}

    event = body.get("event", "")
    if event != "messages.upsert":
        return {"status": "ok"}

    data = body.get("data", {})
    key = data.get("key", {})

    # Ignore messages sent by us
    if key.get("fromMe", True):
        return {"status": "ok"}

    remote_jid: str = key.get("remoteJid", "")
    if not remote_jid:
        return {"status": "ok"}

    # Skip group messages
    if remote_jid.endswith("@g.us"):
        return {"status": "ok"}

    # Extract phone number (strip @s.whatsapp.net)
    phone_number = remote_jid.split("@")[0]

    # Validate phone number format
    if not _PHONE_RE.match(phone_number):
        logger.warning("Rejected invalid phone format: %s", _mask_phone(phone_number))
        return {"status": "ok"}

    message = data.get("message", {})
    # Support plain text and extended text messages
    text = (
        message.get("conversation")
        or message.get("extendedTextMessage", {}).get("text")
        or ""
    )

    if not text.strip():
        return {"status": "ok"}

    logger.info("Incoming message from %s: [%d chars]", _mask_phone(phone_number), len(text))

    # pushName: contact name if saved in phone, otherwise WhatsApp profile name
    push_name = data.get("pushName", "").strip()

    # Process in background to return 200 quickly to Evolution
    import asyncio
    asyncio.create_task(process_message(db, phone_number, text.strip(), push_name=push_name))

    return {"status": "ok"}
