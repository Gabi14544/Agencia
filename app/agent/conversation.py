import logging

from sqlalchemy.orm import Session

from app.agent.scorer import is_qualification_complete, score_lead
from app.config import settings
from app.integrations import claude as claude_client
from app.integrations.email_notifier import send_hot_lead_email
from app.integrations.evolution import send_text
from app.models.lead import Lead, Message
from app.models.property import CatalogUpload, Property

logger = logging.getLogger(__name__)


def _build_catalog_context(db: Session, lead: Lead) -> str:
    """
    Fetch properties from the active catalog that match the lead's known preferences.
    Returns a compact text block to inject into Gemini's system prompt.
    """
    active = db.query(CatalogUpload).filter(CatalogUpload.is_active == True).first()
    if not active:
        return ""

    query = db.query(Property).filter(
        Property.catalog_id == active.id,
        Property.is_available == True,
    )

    # Filter by property type if known
    if lead.property_type:
        query = query.filter(Property.property_type == lead.property_type)

    # Filter by budget if known (allow 20% over max budget to show slightly pricier options)
    if lead.budget_max:
        query = query.filter(Property.price <= lead.budget_max * 1.2)
    if lead.budget_min:
        query = query.filter(Property.price >= lead.budget_min * 0.8)

    props = query.limit(settings.catalog_context_limit).all()

    # If no match with filters, fall back to all available properties
    if not props:
        props = (
            db.query(Property)
            .filter(
                Property.catalog_id == active.id,
                Property.is_available == True,
            )
            .limit(settings.catalog_context_limit)
            .all()
        )

    if not props:
        return ""

    total = len(props)
    lines = [f"Total de propiedades en catálogo: {total}"]
    for i, p in enumerate(props, 1):
        parts = []
        if p.property_type:
            parts.append(p.property_type.capitalize())
        if p.zone:
            parts.append(f"en {p.zone}")
        if p.price:
            parts.append(f"${p.price:,.0f} {p.currency}")
        if p.bedrooms:
            parts.append(f"{p.bedrooms} amb.")
        if p.bathrooms:
            parts.append(f"{p.bathrooms} baños")
        if p.size_m2:
            parts.append(f"{p.size_m2:.0f} m²")
        if p.description:
            parts.append(f"— {p.description[:200]}")
        lines.append(f"[{i}/{total}] " + " | ".join(parts))

    return "\n".join(lines)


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


async def process_message(db: Session, phone_number: str, user_text: str, push_name: str = "") -> None:
    """
    Main entry point: receives a WhatsApp message, runs it through Claude,
    updates the lead in DB, and sends the reply back via Evolution API.
    """
    lead = _get_or_create_lead(db, phone_number)

    # Auto-set name from WhatsApp contact if not already known
    if push_name and not lead.name:
        lead.name = push_name
        db.commit()
        db.refresh(lead)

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

    catalog_context = _build_catalog_context(db, lead)

    # Tell Claude the user's name if already known so it doesn't ask again
    if lead.name:
        catalog_context = f"Nombre del usuario: {lead.name}\n" + catalog_context if catalog_context else f"Nombre del usuario: {lead.name}"

    try:
        reply_text, lead_updates = claude_client.get_response(history, catalog_context=catalog_context)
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
                send_hot_lead_email(lead)
                lead.status = "notified"
                db.commit()
            except Exception as exc:
                logger.error("Failed to send HOT lead email for lead %s: %s", lead.id, exc)

    await send_text(phone_number, reply_text)
