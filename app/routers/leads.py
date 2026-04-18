import csv
import io
import secrets
from datetime import datetime

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.config import settings
from app.database.db import get_db
from app.models.lead import Lead

router = APIRouter()


def _require_api_key(x_admin_key: str | None = Header(default=None)) -> None:
    """Protect endpoints with the same key used for the admin panel."""
    if not x_admin_key or not secrets.compare_digest(
        x_admin_key.encode("utf-8"), settings.admin_password.encode("utf-8")
    ):
        raise HTTPException(status_code=401, detail="API key requerida (header X-Admin-Key)")


def _lead_to_dict(lead: Lead) -> dict:
    return {
        "id": lead.id,
        "phone_number": lead.phone_number,
        "name": lead.name,
        "intent": lead.intent,
        "property_type": lead.property_type,
        "budget_min": lead.budget_min,
        "budget_max": lead.budget_max,
        "location": lead.location,
        "timeline": lead.timeline,
        "pre_approved": lead.pre_approved,
        "score": lead.score,
        "category": lead.category,
        "notes": lead.notes,
        "status": lead.status,
        "created_at": lead.created_at.isoformat() if lead.created_at else None,
        "updated_at": lead.updated_at.isoformat() if lead.updated_at else None,
    }


@router.get("/leads", dependencies=[Depends(_require_api_key)])
def list_leads(
    category: str | None = Query(None, description="hot | warm | cold"),
    status: str | None = Query(None, description="qualifying | qualified | notified"),
    date_from: str | None = Query(None, description="YYYY-MM-DD"),
    date_to: str | None = Query(None, description="YYYY-MM-DD"),
    limit: int = Query(50, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
):
    query = db.query(Lead)

    if category:
        query = query.filter(Lead.category == category)
    if status:
        query = query.filter(Lead.status == status)
    if date_from:
        query = query.filter(Lead.created_at >= datetime.fromisoformat(date_from))
    if date_to:
        query = query.filter(Lead.created_at <= datetime.fromisoformat(date_to + "T23:59:59"))

    total = query.count()
    leads = query.order_by(Lead.created_at.desc()).offset(offset).limit(limit).all()

    return {
        "total": total,
        "offset": offset,
        "limit": limit,
        "leads": [_lead_to_dict(lead) for lead in leads],
    }


@router.get("/leads/export", dependencies=[Depends(_require_api_key)])
def export_leads(
    category: str | None = Query(None),
    db: Session = Depends(get_db),
):
    query = db.query(Lead)
    if category:
        query = query.filter(Lead.category == category)
    leads = query.order_by(Lead.created_at.desc()).all()

    output = io.StringIO()
    fieldnames = [
        "id", "phone_number", "name", "intent", "property_type",
        "budget_min", "budget_max", "location", "timeline", "pre_approved",
        "score", "category", "notes", "status", "created_at", "updated_at",
    ]
    writer = csv.DictWriter(output, fieldnames=fieldnames)
    writer.writeheader()
    for lead in leads:
        writer.writerow(_lead_to_dict(lead))

    output.seek(0)
    filename = f"leads_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


@router.get("/leads/{lead_id}", dependencies=[Depends(_require_api_key)])
def get_lead(lead_id: int, db: Session = Depends(get_db)):
    lead = db.query(Lead).filter(Lead.id == lead_id).first()
    if not lead:
        raise HTTPException(status_code=404, detail="Lead not found")

    data = _lead_to_dict(lead)
    data["messages"] = [
        {"role": m.role, "content": m.content, "created_at": m.created_at.isoformat()}
        for m in sorted(lead.messages, key=lambda m: m.created_at)
    ]
    return data


@router.get("/test/hot-lead-email", dependencies=[Depends(_require_api_key)])
def test_hot_lead_email():
    """Sends a mock HOT lead email to verify Gmail SMTP is working."""
    from app.integrations.email_notifier import send_hot_lead_email

    mock_lead = Lead(
        id=0,
        phone_number="5492641234567",
        name="María González",
        intent="buy",
        property_type="apartment",
        budget_min=80000,
        budget_max=120000,
        location="Palermo, Buenos Aires",
        timeline="1-3months",
        pre_approved=True,
        score=9,
        category="hot",
        notes="Tiene preaprobación del Banco Nación. Busca 2 ambientes con balcón.",
        status="qualified",
    )

    try:
        send_hot_lead_email(mock_lead)
        return {"status": "ok", "message": "Email de prueba enviado correctamente"}
    except Exception as exc:
        import logging as _logging
        _logging.getLogger(__name__).error("Test email failed: %s", exc, exc_info=True)
        raise HTTPException(status_code=500, detail="Error al enviar el email. Verificá la configuración SMTP.")
