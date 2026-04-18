import html as html_module
import logging
import smtplib
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

from app.config import settings
from app.models.lead import Lead

logger = logging.getLogger(__name__)

_INTENT_MAP = {"buy": "Comprar", "rent": "Alquilar"}
_TYPE_MAP = {
    "house": "Casa",
    "apartment": "Departamento",
    "commercial": "Local comercial",
    "land": "Terreno",
    "other": "Otro",
}
_TIMELINE_MAP = {
    "immediate": "Inmediato",
    "1-3months": "1 a 3 meses",
    "3-6months": "3 a 6 meses",
    "6months+": "Más de 6 meses",
}


def _build_html(lead: Lead) -> str:
    budget = "No especificado"
    if lead.budget_min and lead.budget_max:
        budget = f"${lead.budget_min:,.0f} – ${lead.budget_max:,.0f}"
    elif lead.budget_max:
        budget = f"Hasta ${lead.budget_max:,.0f}"
    elif lead.budget_min:
        budget = f"Desde ${lead.budget_min:,.0f}"

    def row(label: str, value: str) -> str:
        return f"""
        <tr>
          <td style="padding:10px 16px;background:#0D0F18;font-weight:600;
                     color:#8A87A0;width:160px;border-bottom:1px solid #1C1F2E;
                     font-family:'IBM Plex Mono',Consolas,monospace;font-size:12px;
                     letter-spacing:.5px;text-transform:uppercase;">{label}</td>
          <td style="padding:10px 16px;color:#EDE9E0;border-bottom:1px solid #1C1F2E;
                     font-family:'IBM Plex Sans',Arial,sans-serif;font-size:14px;">
            {value or '<span style="color:#454260;">No especificado</span>'}
          </td>
        </tr>"""

    pre_approved_text = (
        "Sí ✅" if lead.pre_approved is True
        else "No ❌" if lead.pre_approved is False
        else None
    )

    notes_block = (
        '<tr><td style="padding:8px 32px 8px;">'
        '<p style="margin:0 0 6px;font-size:11px;font-weight:700;color:#8A87A0;'
        'letter-spacing:1.5px;text-transform:uppercase;'
        'font-family:\'IBM Plex Mono\',Consolas,monospace;">Notas adicionales</p>'
        '<p style="margin:0;padding:12px 16px;background:rgba(201,162,39,.1);'
        'border-left:3px solid #C9A227;border-radius:4px;'
        'color:#EDE9E0;font-size:14px;line-height:1.5;">'
        + html_module.escape(lead.notes) +
        '</p></td></tr>'
        if lead.notes else ""
    )

    return f"""<!DOCTYPE html>
<html lang="es">
<head><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1"></head>
<body style="margin:0;padding:0;background:#08090E;font-family:'IBM Plex Sans','Segoe UI',Arial,sans-serif;">
  <table width="100%" cellpadding="0" cellspacing="0" style="background:#08090E;padding:32px 0;">
    <tr><td align="center">
      <table width="600" cellpadding="0" cellspacing="0"
             style="background:#111320;border-radius:12px;overflow:hidden;
                    box-shadow:0 4px 24px rgba(0,0,0,.5);">

        <!-- HEADER -->
        <tr>
          <td style="background:#0D0F18;border-bottom:2px solid #C9A227;
                     padding:28px 32px;text-align:center;">
            <p style="margin:0 0 6px;font-size:13px;color:rgba(201,162,39,.85);
                      letter-spacing:2px;text-transform:uppercase;
                      font-family:'IBM Plex Mono',Consolas,monospace;font-weight:600;">
              Nuevo lead calificado
            </p>
            <h1 style="margin:0;font-size:32px;color:#EDE9E0;font-weight:700;">🔥 Lead HOT</h1>
            <p style="margin:8px 0 0;font-size:22px;color:#C9A227;font-weight:700;
                      font-family:'IBM Plex Mono',Consolas,monospace;">
              Score {lead.score}/10
            </p>
          </td>
        </tr>

        <!-- CONTACT BANNER -->
        <tr>
          <td style="background:#0D0F18;padding:16px 32px;text-align:center;">
            <p style="margin:0;font-size:18px;color:#EDE9E0;font-weight:600;">
              {html_module.escape(lead.name) if lead.name else 'Nombre no registrado'}
            </p>
            <p style="margin:8px 0 0;display:inline-block;">
              <span style="display:inline-block;padding:4px 14px;
                           background:rgba(201,162,39,.15);border-radius:20px;
                           color:#C9A227;font-size:14px;font-weight:600;
                           font-family:'IBM Plex Mono',Consolas,monospace;">
                📱 +{html_module.escape(lead.phone_number)}
              </span>
            </p>
          </td>
        </tr>

        <!-- DETAILS TABLE -->
        <tr>
          <td style="padding:24px 32px 8px;">
            <p style="margin:0 0 12px;font-size:11px;font-weight:700;
                      color:#8A87A0;letter-spacing:1.5px;text-transform:uppercase;
                      font-family:'IBM Plex Mono',Consolas,monospace;">Datos de cualificación</p>
            <table width="100%" cellpadding="0" cellspacing="0"
                   style="border-radius:8px;overflow:hidden;border:1px solid #1C1F2E;">
              {row("Intención", _INTENT_MAP.get(lead.intent or "", lead.intent))}
              {row("Tipo de propiedad", _TYPE_MAP.get(lead.property_type or "", lead.property_type))}
              {row("Presupuesto", budget)}
              {row("Zona / Barrio", lead.location)}
              {row("Plazo", _TIMELINE_MAP.get(lead.timeline or "", lead.timeline))}
              {row("Preaprobación bancaria", pre_approved_text)}
            </table>
          </td>
        </tr>

        <!-- NOTES -->
        {notes_block}

        <!-- CTA -->
        <tr>
          <td style="padding:24px 32px;">
            <a href="https://wa.me/{lead.phone_number}"
               style="display:block;text-align:center;background:#25d366;color:#ffffff;
                      text-decoration:none;font-weight:700;font-size:16px;
                      padding:14px 24px;border-radius:8px;">
              💬 Contactar por WhatsApp
            </a>
          </td>
        </tr>

        <!-- FOOTER -->
        <tr>
          <td style="padding:16px 32px 24px;text-align:center;border-top:1px solid #1C1F2E;">
            <p style="margin:0;font-size:12px;color:#454260;
                      font-family:'IBM Plex Mono',Consolas,monospace;letter-spacing:.5px;">
              {settings.agency_name} · Auris · Notificación automática
            </p>
          </td>
        </tr>

      </table>
    </td></tr>
  </table>
</body>
</html>"""


def _sanitize_header(value: str) -> str:
    """Strip CR/LF to prevent SMTP header injection."""
    return value.replace("\r", "").replace("\n", "") if value else ""


def send_hot_lead_email(lead: Lead) -> None:
    """Send a styled HTML email notification for a HOT lead."""
    if not all([settings.gmail_sender, settings.gmail_app_password, settings.notification_email]):
        logger.warning("Gmail not configured — skipping email notification")
        return

    display_name = _sanitize_header(lead.name or lead.phone_number)
    agency = _sanitize_header(settings.agency_name)

    msg = MIMEMultipart("alternative")
    msg["Subject"] = f"🔥 Lead HOT | Score {lead.score}/10 — {display_name}"
    msg["From"] = f"{agency} <{settings.gmail_sender}>"
    msg["To"] = settings.notification_email

    msg.attach(MIMEText(_build_html(lead), "html"))

    with smtplib.SMTP("smtp.gmail.com", 587) as server:
        server.ehlo()
        server.starttls()
        server.login(settings.gmail_sender, settings.gmail_app_password)
        server.sendmail(settings.gmail_sender, settings.notification_email, msg.as_string())

    logger.info("HOT lead email sent to %s for lead %s", settings.notification_email, lead.id)
