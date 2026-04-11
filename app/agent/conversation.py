import logging

from sqlalchemy.orm import Session

from app.agent.scorer import is_qualification_complete, score_lead
from app.integrations import gemini as gemini_client
from app.integrations.email_notifier import send_hot_lead_email
from app.integrations.evolution import notify_agent, send_text
from app.models.lead import Lead, Message

logger = logging.getLogger(__name__)


def _get_or_create_lead(db: Session, phone_number: str) -> Lead:
    lead = db.query(Lead).filter(Lead.phone_number == phone_number).first()
    if not lead:
        lead = Lead(phone_number=phone_number)
        db.add(lead)
        db.commit()
        db.refresh(lead)
    return lead


def _load_history(db: Session, lead: Lead) -> list[dict]:
    messages = (
        db.query(Message)
        .filter(Message.lead_id == lead.id)
        .order_by(Message.created_at.asc())
        .all()
    )
    return [{"role": m.role, "content": m.content} for m in messages]


def _save_message(db: Session, lead: Lead, role: str, content: str) -> None:
    msg = Message(lead_id=lead.id, role=role, content=content)
    db.add(msg)
    db.commit()


def _apply_updates(db: Session, lead: Lead, updates: dict) -> None:
    for field, value in updates.items():
        if hasattr(lead, field) and value is not None:
            setattr(lead, field, value)
    db.commit()
    db.refresh(lead)


async def process_message(db: Session, phone_number: str, user_text: str) -> None:
    """
    Main entry point: receives a WhatsApp message, runs it through Claude,
    updates the lead in DB, and sends the reply back via Evolution API.
    """
    lead = _get_or_create_lead(db, phone_number)

    if lead.status == "notified":
        # Lead already handed off — just acknowledge
        await send_text(
            phone_number,
            "Un asesor ya fue notificado y se pondrá en contacto contigo en breve. "
            "¡Gracias por tu paciencia!",
        )
        return

    history = _load_history(db, lead)
    history.append({"role": "user", "content": user_text})

    try:
        reply_text, lead_updates = gemini_client.get_response(history)
    except Exception as exc:
        logger.error("Gemini API error for %s: %s", phone_number, exc)
        await send_text(
            phone_number,
            "Disculpa, tuve un problema técnico. ¿Podrías repetir tu mensaje?",
        )
        return

    _save_message(db, lead, "user", user_text)
    _save_message(db, lead, "assistant", reply_text)

    if lead_updates:
        _apply_updates(db, lead, lead_updates)

    # Score and notify if qualification is complete
    if lead.status == "qualifying" and is_qualification_complete(lead):
        score, category = score_lead(lead)
        lead.score = score
        lead.category = category
        lead.status = "qualified"
        db.commit()
        db.refresh(lead)

        if category == "hot":
            try:
                await notify_agent(lead)
                send_hot_lead_email(lead)
                lead.status = "notified"
                db.commit()
            except Exception as exc:
                logger.error("Failed to notify agent for lead %s: %s", lead.id, exc)

    await send_text(phone_number, reply_text)
