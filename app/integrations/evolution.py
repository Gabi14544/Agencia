import httpx

from app.config import settings

BASE_URL = settings.evolution_api_url.rstrip("/")
HEADERS = {
    "apikey": settings.evolution_api_key,
    "Content-Type": "application/json",
}


async def send_text(phone: str, message: str) -> None:
    """Send a WhatsApp text message via Evolution API."""
    url = f"{BASE_URL}/message/sendText/{settings.evolution_instance}"
    payload = {"number": phone, "text": message}
    async with httpx.AsyncClient(timeout=10) as client:
        response = await client.post(url, json=payload, headers=HEADERS)
        response.raise_for_status()


async def notify_agent(lead) -> None:
    """Send a HOT lead notification to the human agent."""
    budget_str = ""
    if lead.budget_min and lead.budget_max:
        budget_str = f"${lead.budget_min:,.0f} – ${lead.budget_max:,.0f}"
    elif lead.budget_max:
        budget_str = f"hasta ${lead.budget_max:,.0f}"
    elif lead.budget_min:
        budget_str = f"desde ${lead.budget_min:,.0f}"
    else:
        budget_str = "no especificado"

    intent_map = {"buy": "Comprar", "rent": "Alquilar"}
    type_map = {
        "house": "Casa",
        "apartment": "Departamento",
        "commercial": "Local comercial",
        "land": "Terreno",
        "other": "Otro",
    }
    timeline_map = {
        "immediate": "Inmediato",
        "1-3months": "1-3 meses",
        "3-6months": "3-6 meses",
        "6months+": "+6 meses",
    }

    message = (
        f"🔥 *LEAD HOT — Score {lead.score}/10*\n\n"
        f"👤 *Nombre:* {lead.name or 'No indicó'}\n"
        f"📱 *WhatsApp:* {lead.phone_number}\n"
        f"🎯 *Intención:* {intent_map.get(lead.intent or '', lead.intent or 'N/A')}\n"
        f"🏠 *Tipo:* {type_map.get(lead.property_type or '', lead.property_type or 'N/A')}\n"
        f"💰 *Presupuesto:* {budget_str}\n"
        f"📍 *Zona:* {lead.location or 'No especificó'}\n"
        f"⏰ *Plazo:* {timeline_map.get(lead.timeline or '', lead.timeline or 'N/A')}\n"
        f"🏦 *Preaprobación:* {'Sí' if lead.pre_approved else 'No' if lead.pre_approved is False else 'N/A'}\n"
        + (f"\n📝 *Notas:* {lead.notes}" if lead.notes else "")
    )

    await send_text(settings.agent_phone, message)
