import logging
from datetime import datetime, timedelta, timezone

from app.config import settings
from app.database.db import SessionLocal
from app.integrations.evolution import send_text
from app.models.lead import Lead

logger = logging.getLogger(__name__)


def _format_lead_line(lead: Lead) -> str:
    budget = ""
    if lead.budget_min or lead.budget_max:
        lo = f"${lead.budget_min:,.0f}" if lead.budget_min else ""
        hi = f"${lead.budget_max:,.0f}" if lead.budget_max else ""
        budget = f"{lo}–{hi}" if lo and hi else lo or hi
    return (
        f"• {lead.name or lead.phone_number} | "
        f"{lead.intent or '?'} {lead.property_type or '?'} | "
        f"{budget} | {lead.location or '?'} | score {lead.score}"
    )


async def send_daily_summary() -> None:
    db = SessionLocal()
    try:
        since = datetime.now(timezone.utc) - timedelta(hours=24)
        warm_leads = (
            db.query(Lead)
            .filter(Lead.category == "warm", Lead.created_at >= since)
            .all()
        )
        if not warm_leads:
            return

        lines = [f"*Resumen diario — Leads WARM ({len(warm_leads)})*\n"]
        lines += [_format_lead_line(l) for l in warm_leads]
        await send_text(settings.agent_phone, "\n".join(lines))
    except Exception as exc:
        logger.error("Daily summary failed: %s", exc)
    finally:
        db.close()


async def send_weekly_summary() -> None:
    db = SessionLocal()
    try:
        since = datetime.now(timezone.utc) - timedelta(days=7)
        cold_leads = (
            db.query(Lead)
            .filter(Lead.category == "cold", Lead.created_at >= since)
            .all()
        )
        if not cold_leads:
            return

        lines = [f"*Resumen semanal — Leads COLD ({len(cold_leads)})*\n"]
        lines += [_format_lead_line(l) for l in cold_leads]
        await send_text(settings.agent_phone, "\n".join(lines))
    except Exception as exc:
        logger.error("Weekly summary failed: %s", exc)
    finally:
        db.close()
