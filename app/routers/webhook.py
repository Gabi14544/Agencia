import logging

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.agent.conversation import process_message
from app.database.db import get_db

router = APIRouter()
logger = logging.getLogger(__name__)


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

    # Extract phone number (strip @s.whatsapp.net or @g.us for groups)
    phone_number = remote_jid.split("@")[0]

    # Skip group messages
    if remote_jid.endswith("@g.us"):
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

    logger.info("Incoming message from %s: %s", phone_number, text[:80])

    # pushName: contact name if saved in phone, otherwise WhatsApp profile name
    push_name = data.get("pushName", "").strip()

    # Process in background to return 200 quickly to Evolution
    import asyncio
    asyncio.create_task(process_message(db, phone_number, text.strip(), push_name=push_name))

    return {"status": "ok"}
