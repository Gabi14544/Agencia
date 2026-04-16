import hashlib
import hmac
import html as html_module
import secrets
from urllib.parse import quote_plus

from fastapi import APIRouter, Cookie, Depends, File, Form, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy.orm import Session

from app.config import settings
from app.database.db import get_db
from app.integrations.catalog_parser import parse_catalog
from app.models.lead import Lead, Message
from app.models.property import CatalogUpload, Property

router = APIRouter()

_COOKIE_NAME = "fdo_session"
_COOKIE_MAX_AGE = 60 * 60 * 24 * 7  # 7 days

# ── CRM constants ─────────────────────────────────────────────────────────────

_VALID_STATUSES = {"qualifying", "qualified", "notified", "contacted", "won", "lost"}

_INTENT_MAP = {"buy": "Comprar", "rent": "Alquilar"}
_TYPE_MAP = {
    "house": "Casa", "apartment": "Departamento", "commercial": "Local comercial",
    "land": "Terreno", "other": "Otro",
}
_TIMELINE_MAP = {
    "immediate": "Inmediato", "1-3months": "1–3 meses",
    "3-6months": "3–6 meses", "6months+": "+6 meses",
}
_STATUS_LABELS = {
    "qualifying": "Calificando", "qualified": "Calificado",
    "notified": "Notificado ✅", "contacted": "Contactado",
    "won": "Ganado 🎉", "lost": "Perdido ❌",
}
_CAT_LABELS = {"hot": "🔥 HOT", "warm": "🌡️ WARM", "cold": "❄️ COLD"}


# ── Auth helpers ──────────────────────────────────────────────────────────────

def _session_token() -> str:
    """Derive a non-forgeable session token from the admin password."""
    return hmac.new(
        settings.admin_password.encode(),
        b"filtro-de-oro-admin-v1",
        hashlib.sha256,
    ).hexdigest()


def _is_auth(token: str | None) -> bool:
    if not token:
        return False
    return secrets.compare_digest(token, _session_token())


def _esc(value) -> str:
    return html_module.escape(str(value)) if value is not None else ""


def _fmt_budget(budget_min, budget_max) -> str:
    if budget_min and budget_max:
        return f"${budget_min:,.0f} – ${budget_max:,.0f}"
    if budget_max:
        return f"Hasta ${budget_max:,.0f}"
    if budget_min:
        return f"Desde ${budget_min:,.0f}"
    return "No especificado"


def _score_class(score) -> str:
    if score is None:
        return "score-low"
    if score >= 8:
        return "score-high"
    if score >= 5:
        return "score-mid"
    return "score-low"


def _nav_tabs_html(active: str) -> str:
    def cls(tab):
        return "nav-tab active" if active == tab else "nav-tab"
    return (
        f'<nav class="nav-tabs">'
        f'<a href="/admin" class="{cls("catalog")}">📂 Catálogo</a>'
        f'<a href="/admin/leads" class="{cls("leads")}">👥 Leads CRM</a>'
        f'</nav>'
    )


def _qs(**params) -> str:
    """Build query string, omitting None/empty values."""
    parts = [f"{k}={quote_plus(str(v))}" for k, v in params.items() if v is not None and str(v) != ""]
    return "?" + "&".join(parts) if parts else ""


# ── Shared CSS ────────────────────────────────────────────────────────────────

_STYLE = """
<style>
  /* ── SSI Identity Palette ──
     #0A0A0A Negro Obsidiana  — fondo principal
     #1A1A1A Gris Carbón      — cards, inputs
     #00E5FF Cian Eléctrico   — acento, botones, HOT
     #FFFFFF Blanco Puro      — textos
  */
  *, *::before, *::after { box-sizing: border-box; margin: 0; padding: 0; }
  body { font-family: 'Segoe UI', system-ui, Arial, sans-serif; background: #0A0A0A; color: #FFFFFF; }

  /* ── Header ── */
  .header {
    background: #0A0A0A;
    border-bottom: 1px solid #2A2A2A;
    padding: 0 32px; height: 64px;
    display: flex; align-items: center; justify-content: space-between;
    box-shadow: 0 2px 16px rgba(0,0,0,.6);
    position: sticky; top: 0; z-index: 100;
  }
  .header-brand { display: flex; align-items: center; gap: 12px; color: #fff; font-size: 18px; font-weight: 700; }
  .header-brand .emoji { font-size: 22px; }
  .header-badge {
    background: #00E5FF; color: #0A0A0A;
    font-size: 10px; font-weight: 700;
    padding: 2px 9px; border-radius: 20px;
    text-transform: uppercase; letter-spacing: 1px;
  }
  .btn-logout {
    background: rgba(0,229,255,.1); color: #00E5FF;
    border: 1px solid rgba(0,229,255,.3);
    padding: 8px 18px; border-radius: 7px;
    cursor: pointer; font-size: 13px; font-weight: 500;
    text-decoration: none; transition: background .2s;
  }
  .btn-logout:hover { background: rgba(0,229,255,.2); }

  /* ── Layout ── */
  .main { max-width: 920px; margin: 0 auto; padding: 32px 20px; }

  /* ── Stats ── */
  .stats { display: grid; grid-template-columns: repeat(3, 1fr); gap: 16px; margin-bottom: 28px; }
  .stat-card {
    background: #1A1A1A; border-radius: 14px;
    padding: 22px 24px; box-shadow: 0 2px 10px rgba(0,0,0,.4);
    text-align: center; border-top: 3px solid transparent;
    border: 1px solid #2A2A2A; border-top-width: 3px;
  }
  .stat-card.accent { border-top-color: #00E5FF; }
  .stat-card.success { border-top-color: #22C55E; }
  .stat-card .stat-value { font-size: 34px; font-weight: 700; color: #FFFFFF; line-height: 1; }
  .stat-card.accent .stat-value { color: #00E5FF; }
  .stat-card.success .stat-value { color: #22C55E; font-size: 26px; }
  .stat-card .stat-label { font-size: 11px; color: rgba(255,255,255,.45); text-transform: uppercase; letter-spacing: 1px; margin-top: 6px; }

  /* ── Cards ── */
  .card { background: #1A1A1A; border-radius: 14px; box-shadow: 0 2px 10px rgba(0,0,0,.4); margin-bottom: 24px; overflow: hidden; border: 1px solid #2A2A2A; }
  .card-header {
    padding: 18px 24px; border-bottom: 1px solid #2A2A2A;
    display: flex; align-items: center; gap: 10px;
  }
  .card-header h2 { font-size: 15px; font-weight: 700; color: #FFFFFF; }
  .card-header .icon { font-size: 18px; }
  .card-body { padding: 24px; }

  /* ── Upload zone ── */
  .upload-zone {
    border: 2px dashed #2A2A2A; border-radius: 12px;
    padding: 42px 20px; text-align: center; cursor: pointer;
    transition: all .2s; background: #111111; position: relative;
  }
  .upload-zone:hover, .upload-zone.drag-over {
    border-color: #00E5FF; background: rgba(0,229,255,.06);
  }
  .upload-zone input[type=file] {
    position: absolute; inset: 0; opacity: 0; cursor: pointer; width: 100%; height: 100%;
  }
  .upload-zone .up-icon { font-size: 44px; margin-bottom: 12px; }
  .upload-zone .up-title { font-size: 16px; font-weight: 600; color: rgba(255,255,255,.75); margin-bottom: 5px; }
  .upload-zone .up-sub { font-size: 13px; color: rgba(255,255,255,.35); }
  .upload-zone .file-chosen { font-size: 14px; font-weight: 600; color: #00E5FF; margin-top: 10px; display: none; }

  /* ── Formats ── */
  .formats { display: flex; gap: 8px; flex-wrap: wrap; margin-top: 14px; }
  .fmt { background: #222222; color: rgba(255,255,255,.7); font-size: 12px; font-weight: 600; padding: 4px 13px; border-radius: 20px; border: 1px solid #2A2A2A; }

  /* ── Buttons ── */
  .btn-upload {
    display: block; width: 100%; margin-top: 18px;
    padding: 14px; border-radius: 9px; border: none;
    background: #00E5FF; color: #0A0A0A;
    font-size: 15px; font-weight: 700; cursor: pointer;
    transition: background .2s, transform .1s;
  }
  .btn-upload:hover { background: #00B8D4; }
  .btn-upload:active { transform: scale(.98); }
  .btn-upload:disabled { background: #2A2A2A; color: rgba(255,255,255,.3); cursor: not-allowed; }

  /* ── Alerts ── */
  .alert {
    padding: 14px 18px; border-radius: 9px; margin-bottom: 22px;
    font-size: 14px; font-weight: 500;
    display: flex; align-items: center; gap: 10px;
  }
  .alert-success { background: rgba(34,197,94,.12); color: #22C55E; border: 1px solid rgba(34,197,94,.3); }
  .alert-error   { background: rgba(239,68,68,.12); color: #EF4444; border: 1px solid rgba(239,68,68,.3); }

  /* ── Table ── */
  .tbl-wrap { overflow-x: auto; }
  table { width: 100%; border-collapse: collapse; font-size: 13.5px; }
  th {
    text-align: left; padding: 10px 16px;
    font-size: 11px; font-weight: 700; color: rgba(255,255,255,.45);
    text-transform: uppercase; letter-spacing: 1px;
    border-bottom: 2px solid #2A2A2A; white-space: nowrap;
  }
  td { padding: 12px 16px; border-bottom: 1px solid #222222; color: rgba(255,255,255,.75); vertical-align: middle; }
  tr:last-child td { border-bottom: none; }
  tbody tr:hover td { background: #111111; }
  .empty-row td { text-align: center; color: rgba(255,255,255,.3); padding: 32px; font-size: 13px; }

  /* ── Badges ── */
  .badge { display: inline-block; padding: 3px 11px; border-radius: 20px; font-size: 11px; font-weight: 700; text-transform: uppercase; letter-spacing: .5px; }
  .badge-active   { background: rgba(34,197,94,.15); color: #22C55E; }
  .badge-inactive { background: #222222; color: rgba(255,255,255,.45); }

  /* ── Login ── */
  .login-wrap {
    min-height: 100vh; display: flex; align-items: center; justify-content: center;
    background: #0A0A0A;
  }
  .login-card {
    background: #1A1A1A; border-radius: 18px;
    padding: 52px 44px; width: 100%; max-width: 400px;
    box-shadow: 0 24px 64px rgba(0,0,0,.6);
    border: 1px solid #2A2A2A;
  }
  .login-logo { text-align: center; margin-bottom: 36px; }
  .login-logo .lg-icon { font-size: 52px; }
  .login-logo h1 { font-size: 22px; font-weight: 700; color: #FFFFFF; margin-top: 12px; }
  .login-logo p  { font-size: 13px; color: rgba(255,255,255,.45); margin-top: 4px; }
  .form-group { margin-bottom: 22px; }
  .form-group label { display: block; font-size: 13px; font-weight: 600; color: rgba(255,255,255,.7); margin-bottom: 8px; }
  .form-group input[type=password] {
    width: 100%; padding: 13px 16px; border: 1.5px solid #2A2A2A;
    border-radius: 9px; font-size: 15px; outline: none; transition: border-color .2s;
    background: #111111; color: #FFFFFF;
  }
  .form-group input[type=password]:focus { border-color: #00E5FF; box-shadow: 0 0 0 3px rgba(0,229,255,.12); }
  .btn-login {
    display: block; width: 100%; padding: 14px;
    background: #00E5FF; color: #0A0A0A; border: none; border-radius: 9px;
    font-size: 16px; font-weight: 700; cursor: pointer; transition: background .2s;
  }
  .btn-login:hover { background: #00B8D4; }
  .login-footer { text-align: center; margin-top: 20px; font-size: 12px; color: rgba(255,255,255,.3); }

  /* ── Responsive ── */
  @media (max-width: 620px) {
    .stats { grid-template-columns: 1fr 1fr; }
    .stats .stat-card:last-child { grid-column: span 2; }
    .header { padding: 0 16px; }
    .main { padding: 20px 12px; }
    .login-card { padding: 36px 24px; }
  }

  /* ── CRM: Tabs de navegación ── */
  .nav-tabs { display:flex; gap:4px; border-bottom:2px solid #2A2A2A; margin-bottom:28px; }
  .nav-tab { padding:10px 20px; border-radius:8px 8px 0 0; font-size:13px; font-weight:600; color:rgba(255,255,255,.45); text-decoration:none; border:1px solid transparent; border-bottom:none; transition:all .15s; }
  .nav-tab:hover { color:#FFFFFF; background:#1A1A1A; }
  .nav-tab.active { color:#00E5FF; background:#1A1A1A; border-color:#2A2A2A; border-bottom-color:#1A1A1A; margin-bottom:-2px; }

  /* ── CRM: Filtros ── */
  .filters-bar { display:flex; flex-wrap:wrap; gap:10px; align-items:center; margin-bottom:20px; }
  .filter-select, .filter-input { padding:8px 12px; border:1.5px solid #2A2A2A; border-radius:8px; font-size:13px; background:#1A1A1A; color:#FFFFFF; outline:none; transition:border-color .2s; }
  .filter-select:focus, .filter-input:focus { border-color:#00E5FF; }
  .filter-input { min-width:180px; }
  .btn-filter { padding:8px 18px; background:#00E5FF; color:#0A0A0A; border:none; border-radius:8px; font-size:13px; font-weight:700; cursor:pointer; text-decoration:none; transition:background .2s; }
  .btn-filter:hover { background:#00B8D4; }
  .btn-export { padding:8px 18px; background:#00E5FF; color:#0A0A0A; border:none; border-radius:8px; font-size:13px; font-weight:700; text-decoration:none; margin-left:auto; transition:background .2s; }
  .btn-export:hover { background:#00B8D4; }

  /* ── CRM: Tabla clickeable ── */
  tbody tr.clickable { cursor:pointer; }
  tbody tr.clickable:hover td { background:rgba(0,229,255,.05); }

  /* ── CRM: Score pill ── */
  .score-pill { display:inline-block; width:28px; height:28px; border-radius:50%; font-size:12px; font-weight:700; text-align:center; line-height:28px; }
  .score-high { background:rgba(0,229,255,.2); color:#00E5FF; }
  .score-mid  { background:rgba(245,158,11,.2); color:#F59E0B; }
  .score-low  { background:rgba(239,68,68,.2); color:#EF4444; }

  /* ── CRM: Badges semánticos ── */
  .badge-hot  { background:rgba(0,229,255,.15); color:#00E5FF; }
  .badge-warm { background:rgba(245,158,11,.15); color:#F59E0B; }
  .badge-cold { background:rgba(96,165,250,.15); color:#60A5FA; }
  .badge-qualifying { background:#222222; color:rgba(255,255,255,.6); }
  .badge-qualified  { background:rgba(34,197,94,.15); color:#22C55E; }
  .badge-notified   { background:rgba(0,229,255,.15); color:#00E5FF; }
  .badge-contacted  { background:rgba(167,139,250,.15); color:#A78BFA; }
  .badge-won  { background:rgba(34,197,94,.15); color:#22C55E; }
  .badge-lost { background:rgba(239,68,68,.15); color:#EF4444; }

  /* ── CRM: Paginación ── */
  .pagination { display:flex; justify-content:center; align-items:center; gap:12px; padding:20px 0 8px; }
  .page-btn { padding:7px 18px; border:1.5px solid #2A2A2A; border-radius:8px; font-size:13px; font-weight:600; color:rgba(255,255,255,.7); text-decoration:none; background:#1A1A1A; transition:all .15s; }
  .page-btn:hover { border-color:#00E5FF; color:#00E5FF; }
  .page-btn.disabled { color:rgba(255,255,255,.2); pointer-events:none; border-color:#222222; }
  .page-info { font-size:13px; color:rgba(255,255,255,.45); }

  /* ── CRM: Stats 4 columnas ── */
  .stats-4 { grid-template-columns:repeat(4, 1fr); }

  /* ── CRM: Detalle de lead ── */
  .lead-detail-grid { display:grid; grid-template-columns:1fr 1fr; gap:12px; margin-bottom:16px; }
  .detail-row { display:flex; flex-direction:column; gap:3px; }
  .detail-label { font-size:10px; font-weight:700; color:rgba(255,255,255,.35); text-transform:uppercase; letter-spacing:1px; }
  .detail-value { font-size:14px; color:#FFFFFF; font-weight:500; }

  /* ── CRM: Chat ── */
  .chat-wrap { display:flex; flex-direction:column; gap:12px; padding:4px 0; }
  .chat-msg { max-width:78%; padding:10px 14px; border-radius:12px; font-size:13.5px; line-height:1.5; white-space:pre-wrap; word-break:break-word; }
  .chat-msg.user      { align-self:flex-end;   background:#00E5FF; color:#0A0A0A; border-bottom-right-radius:3px; }
  .chat-msg.assistant { align-self:flex-start; background:#222222; color:#FFFFFF; border-bottom-left-radius:3px; }
  .chat-time { font-size:10px; opacity:.65; margin-top:4px; }
  .chat-msg.user .chat-time { text-align:right; }

  /* ── CRM: Barra de acciones ── */
  .action-bar { display:flex; gap:10px; flex-wrap:wrap; align-items:center; margin-bottom:20px; }
  .btn-whatsapp { padding:10px 20px; background:#25d366; color:#fff; border:none; border-radius:8px; font-size:14px; font-weight:700; text-decoration:none; transition:background .2s; }
  .btn-whatsapp:hover { background:#1aab55; }
  .btn-back { padding:10px 18px; background:#1A1A1A; color:rgba(255,255,255,.7); border:1px solid #2A2A2A; border-radius:8px; font-size:14px; font-weight:600; text-decoration:none; transition:all .2s; }
  .btn-back:hover { background:#222222; color:#FFFFFF; }
  .status-form { display:flex; gap:8px; align-items:center; margin-left:auto; }
  .btn-update { padding:10px 18px; background:#00E5FF; color:#0A0A0A; border:none; border-radius:8px; font-size:13px; font-weight:700; cursor:pointer; transition:background .2s; }
  .btn-update:hover { background:#00B8D4; }

  /* ── CRM: Formulario de edición ── */
  .edit-form .form-row { display:grid; grid-template-columns:1fr 1fr; gap:16px; margin-bottom:16px; }
  .edit-form .form-field { display:flex; flex-direction:column; gap:6px; }
  .edit-form label { font-size:12px; font-weight:600; color:rgba(255,255,255,.6); }
  .edit-form input[type=text], .edit-form input[type=number], .edit-form select { padding:10px 12px; border:1.5px solid #2A2A2A; border-radius:8px; font-size:14px; outline:none; transition:border-color .2s; background:#111111; color:#FFFFFF; width:100%; }
  .edit-form input:focus, .edit-form select:focus { border-color:#00E5FF; }
  .btn-save { padding:12px 28px; background:#00E5FF; color:#0A0A0A; border:none; border-radius:8px; font-size:15px; font-weight:700; cursor:pointer; transition:background .2s; }
  .btn-save:hover { background:#00B8D4; }
  @media (max-width:620px) { .edit-form .form-row { grid-template-columns:1fr; } }

  /* ── CRM: Notas manuales ── */
  .notes-form textarea { width:100%; padding:10px 12px; border:1.5px solid #2A2A2A; border-radius:8px; font-size:13px; resize:vertical; min-height:80px; font-family:inherit; outline:none; transition:border-color .2s; background:#111111; color:#FFFFFF; }
  .notes-form textarea:focus { border-color:#00E5FF; }
  .notes-form .btn-save-note { margin-top:10px; padding:9px 20px; background:#1A1A1A; color:#00E5FF; border:1px solid #00E5FF; border-radius:8px; font-size:13px; font-weight:600; cursor:pointer; transition:all .2s; }
  .notes-form .btn-save-note:hover { background:#00E5FF; color:#0A0A0A; }

  /* ── CRM: Responsive ── */
  @media (max-width: 620px) {
    .stats-4 { grid-template-columns:repeat(2, 1fr); }
    .lead-detail-grid { grid-template-columns:1fr; }
    .filters-bar { flex-direction:column; align-items:stretch; }
    .btn-export { margin-left:0; }
    .chat-msg { max-width:92%; }
    .action-bar { flex-direction:column; align-items:stretch; }
    .status-form { margin-left:0; }
  }
</style>
"""

_JS = """
<script>
  document.addEventListener('DOMContentLoaded', () => {
    const zone  = document.getElementById('upload-zone');
    const input = document.getElementById('file-input');
    const label = document.getElementById('file-chosen');
    const btn   = document.getElementById('submit-btn');

    function setFile(file) {
      if (!file) return;
      label.textContent = '📄 ' + file.name;
      label.style.display = 'block';
      btn.disabled = false;
    }

    input.addEventListener('change', () => setFile(input.files[0]));

    zone.addEventListener('dragover',  e => { e.preventDefault(); zone.classList.add('drag-over'); });
    zone.addEventListener('dragleave', ()  => zone.classList.remove('drag-over'));
    zone.addEventListener('drop', e => {
      e.preventDefault(); zone.classList.remove('drag-over');
      if (e.dataTransfer.files.length) {
        // Create a DataTransfer to assign files to the input
        const dt = new DataTransfer();
        dt.items.add(e.dataTransfer.files[0]);
        input.files = dt.files;
        setFile(input.files[0]);
      }
    });
  });
</script>
"""


# ── HTML builders ─────────────────────────────────────────────────────────────

def _login_html(error: bool = False) -> str:
    alert = '<div class="alert alert-error">❌ Contraseña incorrecta. Intentá de nuevo.</div>' if error else ""
    return f"""<!DOCTYPE html>
<html lang="es">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width,initial-scale=1">
  <title>Acceso — El Filtro de Oro</title>
  {_STYLE}
</head>
<body>
<div class="login-wrap">
  <div class="login-card">
    <div class="login-logo">
      <div class="lg-icon">🏠</div>
      <h1>El Filtro de Oro</h1>
      <p>Panel de administración</p>
    </div>
    {alert}
    <form method="post" action="/admin/login">
      <div class="form-group">
        <label for="pwd">Contraseña</label>
        <input type="password" id="pwd" name="password" placeholder="••••••••" autofocus required>
      </div>
      <button type="submit" class="btn-login">Ingresar</button>
    </form>
    <p class="login-footer">{_esc(settings.agency_name)}</p>
  </div>
</div>
</body>
</html>"""


def _admin_html(db: Session, message: str = "", error: str = "") -> str:
    active = db.query(CatalogUpload).filter(CatalogUpload.is_active == True).first()
    uploads = db.query(CatalogUpload).order_by(CatalogUpload.uploaded_at.desc()).limit(8).all()
    total_props = 0
    props = []
    if active:
        total_props = db.query(Property).filter(Property.catalog_id == active.id).count()
        props = db.query(Property).filter(Property.catalog_id == active.id).limit(20).all()

    # ── Alert ──
    alert = ""
    if message:
        alert = f'<div class="alert alert-success">✅ {_esc(message)}</div>'
    elif error:
        alert = f'<div class="alert alert-error">❌ {_esc(error)}</div>'

    # ── Stats ──
    has_active = "Sí" if active else "No"
    last_upload = active.uploaded_at.strftime("%d/%m/%Y") if active else "—"

    # ── Upload history rows ──
    hist_rows = ""
    for u in uploads:
        cls = "badge-active" if u.is_active else "badge-inactive"
        lbl = "Activo" if u.is_active else "Inactivo"
        hist_rows += f"""<tr>
          <td>{_esc(u.filename)}</td>
          <td>{_esc(u.file_format.upper())}</td>
          <td><strong>{u.total_properties}</strong></td>
          <td>{u.uploaded_at.strftime("%d/%m/%Y %H:%M")}</td>
          <td><span class="badge {cls}">{lbl}</span></td>
        </tr>"""
    if not hist_rows:
        hist_rows = '<tr class="empty-row"><td colspan="5">No hay catálogos subidos aún.</td></tr>'

    # ── Properties rows ──
    _type_map = {"house": "Casa", "apartment": "Depto.", "commercial": "Local", "land": "Terreno", "other": "Otro"}
    prop_rows = ""
    for p in props:
        price_str = f"${p.price:,.0f} {_esc(p.currency)}" if p.price else "—"
        avail_icon = "✅" if p.is_available else "❌"
        avail_title = "Disponible — clic para marcar como no disponible" if p.is_available else "No disponible — clic para marcar como disponible"
        prop_rows += f"""<tr>
          <td>{_esc(_type_map.get(p.property_type or "", p.property_type or "—"))}</td>
          <td>{_esc(p.zone or "—")}</td>
          <td>{price_str}</td>
          <td>{p.bedrooms or "—"}</td>
          <td>{f"{p.size_m2:.0f} m²" if p.size_m2 else "—"}</td>
          <td><form method="post" action="/admin/catalog/property/{p.id}/availability" style="display:inline;margin:0;">
            <button type="submit" title="{avail_title}" style="background:none;border:none;cursor:pointer;font-size:16px;padding:2px 6px;border-radius:4px;" onmouseover="this.style.background='#222222'" onmouseout="this.style.background='none'">{avail_icon}</button>
          </form></td>
        </tr>"""
    if not prop_rows:
        prop_rows = '<tr class="empty-row"><td colspan="6">Sin propiedades. Subí un catálogo primero.</td></tr>'

    more = (f'<p style="text-align:center;color:rgba(255,255,255,.35);font-size:12px;padding:14px 0 4px;">'
            f'Mostrando 20 de {total_props} propiedades</p>') if total_props > 20 else ""

    # ── Delete catalog button (only when active catalog exists) ──
    delete_catalog_btn = ""
    if active:
        delete_catalog_btn = f"""<form method="post" action="/admin/catalog/delete" style="margin-left:auto;"
            onsubmit="return confirm('¿Eliminar el catálogo activo y todas sus propiedades? Esta acción no se puede deshacer.')">
          <button type="submit" style="padding:8px 16px;background:#1A1A1A;color:#EF4444;border:1.5px solid rgba(239,68,68,.4);border-radius:8px;font-size:13px;font-weight:600;cursor:pointer;">
            🗑 Borrar catálogo
          </button>
        </form>"""

    return f"""<!DOCTYPE html>
<html lang="es">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width,initial-scale=1">
  <title>Panel — El Filtro de Oro</title>
  {_STYLE}
</head>
<body>

<!-- Header -->
<header class="header">
  <div class="header-brand">
    <span class="emoji">🏠</span>
    {_esc(settings.agency_name)}
    <span class="header-badge">Admin</span>
  </div>
  <a href="/admin/logout" class="btn-logout">Cerrar sesión</a>
</header>

<main class="main">
  {_nav_tabs_html("catalog")}
  {alert}

  <!-- Stats -->
  <div class="stats">
    <div class="stat-card accent">
      <div class="stat-value">{total_props}</div>
      <div class="stat-label">Propiedades activas</div>
    </div>
    <div class="stat-card {'success' if active else ''}">
      <div class="stat-value">{has_active}</div>
      <div class="stat-label">Catálogo cargado</div>
    </div>
    <div class="stat-card">
      <div class="stat-value" style="font-size:22px;">{last_upload}</div>
      <div class="stat-label">Última actualización</div>
    </div>
  </div>

  <!-- Upload -->
  <div class="card">
    <div class="card-header" style="display:flex;align-items:center;gap:12px;">
      <span class="icon">📂</span>
      <h2>Subir nuevo catálogo</h2>
      {delete_catalog_btn}
    </div>
    <div class="card-body">
      <p style="font-size:13px;color:rgba(255,255,255,.45);margin-bottom:14px;">
        Subí el archivo actualizado. El catálogo anterior se reemplaza automáticamente.
      </p>
      <div class="formats">
        <span class="fmt">CSV</span>
        <span class="fmt">Excel (XLSX)</span>
        <span class="fmt">JSON</span>
        <span class="fmt">TXT</span>
      </div>
      <form method="post" action="/admin/upload" enctype="multipart/form-data">
        <div class="upload-zone" id="upload-zone">
          <input type="file" id="file-input" name="file"
                 accept=".csv,.xlsx,.xls,.json,.txt" required>
          <div class="up-icon">📁</div>
          <div class="up-title">Arrastrá tu archivo aquí</div>
          <div class="up-sub">o hacé clic para elegirlo</div>
          <div class="file-chosen" id="file-chosen"></div>
        </div>
        <button type="submit" class="btn-upload" id="submit-btn" disabled>
          Subir catálogo
        </button>
      </form>
    </div>
  </div>

  <!-- Upload history -->
  <div class="card">
    <div class="card-header">
      <span class="icon">🕓</span>
      <h2>Historial de subidas</h2>
    </div>
    <div class="tbl-wrap">
      <table>
        <thead><tr>
          <th>Archivo</th><th>Formato</th><th>Propiedades</th><th>Fecha</th><th>Estado</th>
        </tr></thead>
        <tbody>{hist_rows}</tbody>
      </table>
    </div>
  </div>

  <!-- Properties list -->
  <div class="card">
    <div class="card-header">
      <span class="icon">🏘️</span>
      <h2>Propiedades en catálogo activo</h2>
    </div>
    <div class="tbl-wrap">
      <table>
        <thead><tr>
          <th>Tipo</th><th>Zona</th><th>Precio</th><th>Amb.</th><th>Tamaño</th><th>Disp.</th>
        </tr></thead>
        <tbody>{prop_rows}</tbody>
      </table>
      {more}
    </div>
  </div>

</main>
{_JS}
</body>
</html>"""


def _leads_html(
    db: Session,
    page: int = 1,
    category: str | None = None,
    status: str | None = None,
    q: str | None = None,
    message: str = "",
    error: str = "",
) -> str:
    PAGE_SIZE = 20

    # ── Stats cards ──
    total = db.query(Lead).count()
    hot   = db.query(Lead).filter(Lead.category == "hot").count()
    warm  = db.query(Lead).filter(Lead.category == "warm").count()
    cold  = db.query(Lead).filter(Lead.category == "cold").count()

    # ── Filtered query ──
    qry = db.query(Lead)
    if category:
        qry = qry.filter(Lead.category == category)
    if status:
        qry = qry.filter(Lead.status == status)
    if q:
        p = f"%{q}%"
        qry = qry.filter((Lead.name.ilike(p)) | (Lead.phone_number.ilike(p)))

    filtered_total = qry.count()
    leads = qry.order_by(Lead.created_at.desc()).offset((page - 1) * PAGE_SIZE).limit(PAGE_SIZE).all()
    total_pages = max(1, (filtered_total + PAGE_SIZE - 1) // PAGE_SIZE)

    # ── Alert ──
    alert = ""
    if message:
        alert = f'<div class="alert alert-success">✅ {_esc(message)}</div>'
    elif error:
        alert = f'<div class="alert alert-error">❌ {_esc(error)}</div>'

    # ── Table rows ──
    rows = ""
    for lead in leads:
        cat_cls = f"badge badge-{lead.category}" if lead.category else "badge badge-inactive"
        cat_lbl = _CAT_LABELS.get(lead.category or "", lead.category or "—")
        st_cls  = f"badge badge-{lead.status}" if lead.status else "badge badge-inactive"
        st_lbl  = _STATUS_LABELS.get(lead.status or "", lead.status or "—")
        score_html = (
            f'<span class="score-pill {_score_class(lead.score)}">{lead.score}</span>'
            if lead.score else "—"
        )
        budget = _fmt_budget(lead.budget_min, lead.budget_max)
        intent = _INTENT_MAP.get(lead.intent or "", lead.intent or "—")
        ptype  = _TYPE_MAP.get(lead.property_type or "", lead.property_type or "—")
        fecha  = lead.created_at.strftime("%d/%m/%Y") if lead.created_at else "—"
        rows += f"""<tr class="clickable" onclick="location.href='/admin/leads/{lead.id}'">
          <td><strong>{_esc(lead.name or "—")}</strong></td>
          <td style="color:rgba(255,255,255,.45);">+{_esc(lead.phone_number)}</td>
          <td>{_esc(intent)}</td>
          <td>{_esc(ptype)}</td>
          <td>{_esc(budget)}</td>
          <td>{score_html}</td>
          <td><span class="{cat_cls}">{cat_lbl}</span></td>
          <td><span class="{st_cls}">{st_lbl}</span></td>
          <td style="color:rgba(255,255,255,.45);">{fecha}</td>
        </tr>"""
    if not rows:
        rows = '<tr class="empty-row"><td colspan="9">No hay leads que coincidan con los filtros.</td></tr>'

    # ── Pagination ──
    base_qs = _qs(category=category, status=status, q=q)
    prev_url = f"/admin/leads{_qs(page=page-1, category=category, status=status, q=q)}"
    next_url = f"/admin/leads{_qs(page=page+1, category=category, status=status, q=q)}"
    prev_cls = "page-btn" if page > 1 else "page-btn disabled"
    next_cls = "page-btn" if page < total_pages else "page-btn disabled"
    pagination = f"""<div class="pagination">
      <a href="{prev_url}" class="{prev_cls}">← Anterior</a>
      <span class="page-info">Página {page} de {total_pages} · {filtered_total} leads</span>
      <a href="{next_url}" class="{next_cls}">Siguiente →</a>
    </div>""" if filtered_total > 0 else ""

    # ── Filter selects ──
    def opt(val, lbl, cur):
        sel = " selected" if cur == val else ""
        return f'<option value="{val}"{sel}>{lbl}</option>'

    cat_opts = (
        opt("", "Todas las categorías", category)
        + opt("hot", "🔥 HOT", category)
        + opt("warm", "🌡️ WARM", category)
        + opt("cold", "❄️ COLD", category)
    )
    st_opts = (
        opt("", "Todos los estados", status)
        + opt("qualifying", "Calificando", status)
        + opt("qualified", "Calificado", status)
        + opt("notified", "Notificado", status)
        + opt("contacted", "Contactado", status)
        + opt("won", "Ganado", status)
        + opt("lost", "Perdido", status)
    )
    q_val = _esc(q or "")
    export_url = f"/leads/export{_qs(category=category)}"

    return f"""<!DOCTYPE html>
<html lang="es">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width,initial-scale=1">
  <title>Leads CRM — El Filtro de Oro</title>
  {_STYLE}
</head>
<body>
<header class="header">
  <div class="header-brand">
    <span class="emoji">🏠</span>
    {_esc(settings.agency_name)}
    <span class="header-badge">Admin</span>
  </div>
  <a href="/admin/logout" class="btn-logout">Cerrar sesión</a>
</header>
<main class="main">
  {_nav_tabs_html("leads")}
  {alert}

  <!-- Stats -->
  <div class="stats stats-4">
    <div class="stat-card">
      <div class="stat-value">{total}</div>
      <div class="stat-label">Total leads</div>
    </div>
    <div class="stat-card" style="border-top-color:#00E5FF;">
      <div class="stat-value" style="color:#00E5FF;">{hot}</div>
      <div class="stat-label">🔥 HOT</div>
    </div>
    <div class="stat-card" style="border-top-color:#F59E0B;">
      <div class="stat-value" style="color:#F59E0B;">{warm}</div>
      <div class="stat-label">🌡️ WARM</div>
    </div>
    <div class="stat-card" style="border-top-color:#60A5FA;">
      <div class="stat-value" style="color:#60A5FA;">{cold}</div>
      <div class="stat-label">❄️ COLD</div>
    </div>
  </div>

  <!-- Filters -->
  <form method="get" action="/admin/leads">
    <div class="filters-bar">
      <select name="category" class="filter-select">{cat_opts}</select>
      <select name="status" class="filter-select">{st_opts}</select>
      <input name="q" class="filter-input" placeholder="Buscar por nombre o teléfono" value="{q_val}">
      <button type="submit" class="btn-filter">Filtrar</button>
      <a href="{_esc(export_url)}" class="btn-export">⬇ Exportar CSV</a>
    </div>
  </form>

  <!-- Table -->
  <div class="card">
    <div class="tbl-wrap">
      <table>
        <thead><tr>
          <th>Nombre</th><th>Teléfono</th><th>Intención</th><th>Tipo</th>
          <th>Presupuesto</th><th>Score</th><th>Categoría</th><th>Estado</th><th>Fecha</th>
        </tr></thead>
        <tbody>{rows}</tbody>
      </table>
      {pagination}
    </div>
  </div>
</main>
</body>
</html>"""


# ── Routes ────────────────────────────────────────────────────────────────────

@router.get("/admin/login", response_class=HTMLResponse)
def login_page(error: str = ""):
    return HTMLResponse(_login_html(error=bool(error)))


@router.post("/admin/login")
async def login_submit(password: str = Form(...)):
    # Compare as bytes so non-ASCII passwords (ñ, á, etc.) don't raise TypeError
    if secrets.compare_digest(password.encode("utf-8"), settings.admin_password.encode("utf-8")):
        resp = RedirectResponse("/admin", status_code=303)
        resp.set_cookie(_COOKIE_NAME, _session_token(),
                        max_age=_COOKIE_MAX_AGE, httponly=True, samesite="lax")
        return resp
    return RedirectResponse("/admin/login?error=1", status_code=303)


@router.get("/admin/logout")
def logout():
    resp = RedirectResponse("/admin/login", status_code=303)
    resp.delete_cookie(_COOKIE_NAME)
    return resp


@router.get("/admin", response_class=HTMLResponse)
def admin_panel(
    msg: str = "",
    err: str = "",
    db: Session = Depends(get_db),
    fdo_session: str | None = Cookie(default=None),
):
    if not _is_auth(fdo_session):
        return RedirectResponse("/admin/login", status_code=303)
    return HTMLResponse(_admin_html(db, message=msg, error=err))


@router.post("/admin/upload")
async def admin_upload(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    fdo_session: str | None = Cookie(default=None),
):
    if not _is_auth(fdo_session):
        return RedirectResponse("/admin/login", status_code=303)

    ALLOWED = {"csv", "xlsx", "xls", "json", "txt"}
    MAX_SIZE = 5 * 1024 * 1024

    ext = file.filename.rsplit(".", 1)[-1].lower() if file.filename and "." in file.filename else "txt"
    if ext not in ALLOWED:
        return RedirectResponse(f"/admin?err=Formato+no+soportado:+.{ext}", status_code=303)

    content = await file.read()
    if len(content) > MAX_SIZE:
        return RedirectResponse("/admin?err=El+archivo+supera+el+limite+de+5+MB", status_code=303)

    fmt, properties = parse_catalog(file.filename or "catalog.txt", content)
    if not properties:
        return RedirectResponse("/admin?err=No+se+pudieron+extraer+propiedades.+Verifica+el+archivo.", status_code=303)

    db.query(CatalogUpload).update({"is_active": False})
    db.commit()

    upload = CatalogUpload(
        filename=file.filename or "catalog",
        file_format=fmt,
        total_properties=len(properties),
        is_active=True,
    )
    db.add(upload)
    db.commit()
    db.refresh(upload)

    db.query(Property).filter(
        Property.catalog_id.in_(
            db.query(CatalogUpload.id).filter(CatalogUpload.id != upload.id)
        )
    ).delete(synchronize_session=False)

    for prop_data in properties:
        raw = prop_data.pop("raw_data", None)
        db.add(Property(**prop_data, catalog_id=upload.id, raw_data=raw))

    db.commit()

    msg = f"Catalogo+cargado+con+{len(properties)}+propiedades."
    return RedirectResponse(f"/admin?msg={msg}", status_code=303)


@router.post("/admin/catalog/delete")
def admin_catalog_delete(
    db: Session = Depends(get_db),
    fdo_session: str | None = Cookie(default=None),
):
    if not _is_auth(fdo_session):
        return RedirectResponse("/admin/login", status_code=303)
    active = db.query(CatalogUpload).filter(CatalogUpload.is_active == True).first()
    if not active:
        return RedirectResponse("/admin?err=No+hay+catálogo+activo+para+eliminar", status_code=303)
    db.query(Property).filter(Property.catalog_id == active.id).delete(synchronize_session=False)
    db.delete(active)
    db.commit()
    return RedirectResponse(f"/admin?msg={quote_plus('Catálogo eliminado correctamente')}", status_code=303)


@router.post("/admin/catalog/property/{property_id}/availability")
def admin_toggle_property_availability(
    property_id: int,
    db: Session = Depends(get_db),
    fdo_session: str | None = Cookie(default=None),
):
    if not _is_auth(fdo_session):
        return RedirectResponse("/admin/login", status_code=303)
    prop = db.query(Property).filter(Property.id == property_id).first()
    if not prop:
        return RedirectResponse(f"/admin?err={quote_plus('Propiedad no encontrada')}", status_code=303)
    prop.is_available = not prop.is_available
    db.commit()
    status_msg = "disponible" if prop.is_available else "no disponible"
    return RedirectResponse(f"/admin?msg={quote_plus(f'Propiedad marcada como {status_msg}')}", status_code=303)


def _lead_detail_html(lead: Lead, message: str = "", error: str = "") -> str:
    # ── Alert ──
    alert = ""
    if message:
        alert = f'<div class="alert alert-success">✅ {_esc(message)}</div>'
    elif error:
        alert = f'<div class="alert alert-error">❌ {_esc(error)}</div>'

    # ── Qualification data grid ──
    _empty = '<span style="color:#adb5bd">—</span>'

    def drow(label, value):
        val_html = _esc(value) if value else _empty
        return f'<div class="detail-row"><span class="detail-label">{label}</span><span class="detail-value">{val_html}</span></div>'

    budget_str = _fmt_budget(lead.budget_min, lead.budget_max)
    intent_str = _INTENT_MAP.get(lead.intent or "", lead.intent or "")
    type_str   = _TYPE_MAP.get(lead.property_type or "", lead.property_type or "")
    time_str   = _TIMELINE_MAP.get(lead.timeline or "", lead.timeline or "")
    preappr    = ("Sí ✅" if lead.pre_approved is True else "No ❌" if lead.pre_approved is False else "")

    score_html = (
        f'<span class="score-pill {_score_class(lead.score)}" style="width:32px;height:32px;line-height:32px;font-size:13px;">{lead.score}</span>'
        if lead.score else ""
    )
    cat_html = (
        f'<span class="badge badge-{lead.category}">{_CAT_LABELS.get(lead.category, lead.category)}</span>'
        if lead.category else ""
    )
    st_html = (
        f'<span class="badge badge-{lead.status}">{_STATUS_LABELS.get(lead.status, lead.status)}</span>'
        if lead.status else ""
    )
    notes_html = ""
    if lead.notes:
        notes_html = f'<div style="margin-top:16px;padding:12px 16px;background:rgba(245,158,11,.1);border-left:3px solid #F59E0B;border-radius:4px;font-size:13px;color:rgba(255,255,255,.75);white-space:pre-wrap;">{_esc(lead.notes)}</div>'

    notes_form_html = f"""<div style="margin-top:20px;">
  <p style="font-size:11px;font-weight:700;color:rgba(255,255,255,.45);text-transform:uppercase;letter-spacing:1px;margin-bottom:8px;">Agregar nota</p>
  <form method="post" action="/admin/leads/{lead.id}/notes" class="notes-form">
    <textarea name="note_text" placeholder="Ej: Llamé el lunes, interesado en la propiedad de Rawson..."></textarea>
    <button type="submit" class="btn-save-note">Guardar nota</button>
  </form>
</div>"""

    # ── Status select ──
    status_options = "".join(
        f'<option value="{k}">{v}</option>' if lead.status != k
        else f'<option value="{k}" selected>{v}</option>'
        for k, v in _STATUS_LABELS.items()
    )

    # ── Chat messages ──
    msgs = sorted(lead.messages, key=lambda m: m.created_at)
    chat_html = ""
    for m in msgs:
        ts = m.created_at.strftime("%d/%m %H:%M") if m.created_at else ""
        chat_html += f'<div class="chat-msg {_esc(m.role)}">{_esc(m.content)}<div class="chat-time">{ts}</div></div>'
    if not chat_html:
        chat_html = '<p style="text-align:center;color:rgba(255,255,255,.35);padding:24px;font-size:13px;">Sin mensajes registrados.</p>'

    created = lead.created_at.strftime("%d/%m/%Y %H:%M") if lead.created_at else "—"

    return f"""<!DOCTYPE html>
<html lang="es">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width,initial-scale=1">
  <title>{_esc(lead.name or lead.phone_number)} — CRM</title>
  {_STYLE}
</head>
<body>
<header class="header">
  <div class="header-brand">
    <span class="emoji">🏠</span>
    {_esc(settings.agency_name)}
    <span class="header-badge">Admin</span>
  </div>
  <a href="/admin/logout" class="btn-logout">Cerrar sesión</a>
</header>
<main class="main">
  {_nav_tabs_html("leads")}
  {alert}

  <!-- Action bar -->
  <div class="action-bar">
    <a href="/admin/leads" class="btn-back">← Volver</a>
    <a href="/admin/leads/{lead.id}/edit" class="btn-filter">✏️ Editar datos</a>
    <a href="https://wa.me/{_esc(lead.phone_number)}" target="_blank" class="btn-whatsapp">💬 WhatsApp</a>
    <form method="post" action="/admin/leads/{lead.id}/status" class="status-form">
      <select name="new_status" class="filter-select">{status_options}</select>
      <button type="submit" class="btn-update">Actualizar estado</button>
    </form>
    <form method="post" action="/admin/leads/{lead.id}/delete"
          onsubmit="return confirm('¿Eliminar este lead y toda su conversación? Esta acción no se puede deshacer.')">
      <button type="submit" style="padding:10px 18px;background:#1A1A1A;color:#EF4444;border:1.5px solid rgba(239,68,68,.4);border-radius:8px;font-size:13px;font-weight:600;cursor:pointer;">
        🗑 Eliminar
      </button>
    </form>
  </div>

  <!-- Qualification data -->
  <div class="card">
    <div class="card-header">
      <span class="icon">👤</span>
      <h2>{_esc(lead.name or "Sin nombre")} &nbsp;<span style="font-weight:400;color:rgba(255,255,255,.45);font-size:13px;">+{_esc(lead.phone_number)}</span></h2>
    </div>
    <div class="card-body">
      <div class="lead-detail-grid">
        {drow("Intención", intent_str)}
        {drow("Tipo de propiedad", type_str)}
        {drow("Presupuesto", budget_str)}
        {drow("Zona / Barrio", lead.location)}
        {drow("Plazo", time_str)}
        {drow("Preaprobación bancaria", preappr)}
      </div>
      <div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap;margin-top:8px;">
        {score_html}
        {cat_html}
        {st_html}
        <span style="font-size:12px;color:rgba(255,255,255,.35);margin-left:auto;">Creado {created}</span>
      </div>
      {notes_html}
      {notes_form_html}
    </div>
  </div>

  <!-- Conversation -->
  <div class="card">
    <div class="card-header">
      <span class="icon">💬</span>
      <h2>Conversación completa</h2>
    </div>
    <div class="card-body">
      <div class="chat-wrap">
        {chat_html}
      </div>
    </div>
  </div>
</main>
</body>
</html>"""


def _lead_edit_html(lead: Lead, error: str = "") -> str:
    alert = f'<div class="alert alert-error">❌ {_esc(error)}</div>' if error else ""

    def sel(name, options, current):
        """Build a <select> with the current value pre-selected."""
        opts = ""
        for val, lbl in options:
            sel_attr = " selected" if current == val else ""
            opts += f'<option value="{val}"{sel_attr}>{lbl}</option>'
        return f'<select name="{name}" class="filter-select">{opts}</select>'

    intent_sel = sel("intent", [("", "— Sin definir —"), ("buy", "Comprar"), ("rent", "Alquilar")], lead.intent or "")
    type_sel   = sel("property_type", [
        ("", "— Sin definir —"), ("house", "Casa"), ("apartment", "Departamento"),
        ("commercial", "Local comercial"), ("land", "Terreno"), ("other", "Otro"),
    ], lead.property_type or "")
    timeline_sel = sel("timeline", [
        ("", "— Sin definir —"), ("immediate", "Inmediato"),
        ("1-3months", "1–3 meses"), ("3-6months", "3–6 meses"), ("6months+", "+6 meses"),
    ], lead.timeline or "")
    preappr_val = "" if lead.pre_approved is None else ("true" if lead.pre_approved else "false")
    preappr_sel = sel("pre_approved", [("", "Sin respuesta"), ("true", "Sí ✅"), ("false", "No ❌")], preappr_val)

    bmin = str(int(lead.budget_min)) if lead.budget_min else ""
    bmax = str(int(lead.budget_max)) if lead.budget_max else ""

    return f"""<!DOCTYPE html>
<html lang="es">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width,initial-scale=1">
  <title>Editar lead — {_esc(lead.name or lead.phone_number)}</title>
  {_STYLE}
</head>
<body>
<header class="header">
  <div class="header-brand">
    <span class="emoji">🏠</span>
    {_esc(settings.agency_name)}
    <span class="header-badge">Admin</span>
  </div>
  <a href="/admin/logout" class="btn-logout">Cerrar sesión</a>
</header>
<main class="main">
  {_nav_tabs_html("leads")}
  {alert}

  <div class="action-bar">
    <a href="/admin/leads/{lead.id}" class="btn-back">← Volver al lead</a>
    <h2 style="font-size:16px;font-weight:700;color:#FFFFFF;">Editar datos de {_esc(lead.name or lead.phone_number)}</h2>
  </div>

  <div class="card">
    <div class="card-header"><span class="icon">✏️</span><h2>Datos de cualificación</h2></div>
    <div class="card-body">
      <form method="post" action="/admin/leads/{lead.id}/edit" class="edit-form">
        <div class="form-row">
          <div class="form-field">
            <label>Nombre</label>
            <input type="text" name="name" value="{_esc(lead.name or '')}" placeholder="Nombre del cliente">
          </div>
          <div class="form-field">
            <label>Intención</label>
            {intent_sel}
          </div>
        </div>
        <div class="form-row">
          <div class="form-field">
            <label>Tipo de propiedad</label>
            {type_sel}
          </div>
          <div class="form-field">
            <label>Zona / Barrio</label>
            <input type="text" name="location" value="{_esc(lead.location or '')}" placeholder="Ej: Rawson, Capital">
          </div>
        </div>
        <div class="form-row">
          <div class="form-field">
            <label>Presupuesto mínimo (USD)</label>
            <input type="number" name="budget_min" value="{bmin}" placeholder="0">
          </div>
          <div class="form-field">
            <label>Presupuesto máximo (USD)</label>
            <input type="number" name="budget_max" value="{bmax}" placeholder="0">
          </div>
        </div>
        <div class="form-row">
          <div class="form-field">
            <label>Plazo de mudanza</label>
            {timeline_sel}
          </div>
          <div class="form-field">
            <label>Preaprobación bancaria</label>
            {preappr_sel}
          </div>
        </div>
        <div style="margin-top:8px;">
          <button type="submit" class="btn-save">Guardar cambios</button>
        </div>
      </form>
    </div>
  </div>
</main>
</body>
</html>"""


@router.get("/admin/leads", response_class=HTMLResponse)
def admin_leads(
    page: int = 1,
    category: str | None = None,
    status: str | None = None,
    q: str | None = None,
    msg: str = "",
    err: str = "",
    db: Session = Depends(get_db),
    fdo_session: str | None = Cookie(default=None),
):
    if not _is_auth(fdo_session):
        return RedirectResponse("/admin/login", status_code=303)
    page = max(1, page)
    return HTMLResponse(_leads_html(db, page=page, category=category, status=status, q=q, message=msg, error=err))


@router.get("/admin/leads/{lead_id}", response_class=HTMLResponse)
def admin_lead_detail(
    lead_id: int,
    msg: str = "",
    err: str = "",
    db: Session = Depends(get_db),
    fdo_session: str | None = Cookie(default=None),
):
    if not _is_auth(fdo_session):
        return RedirectResponse("/admin/login", status_code=303)
    lead = db.query(Lead).filter(Lead.id == lead_id).first()
    if not lead:
        return RedirectResponse("/admin/leads?err=Lead+no+encontrado", status_code=303)
    return HTMLResponse(_lead_detail_html(lead, message=msg, error=err))


@router.post("/admin/leads/{lead_id}/status")
def admin_update_status(
    lead_id: int,
    new_status: str = Form(...),
    db: Session = Depends(get_db),
    fdo_session: str | None = Cookie(default=None),
):
    if not _is_auth(fdo_session):
        return RedirectResponse("/admin/login", status_code=303)
    if new_status not in _VALID_STATUSES:
        return RedirectResponse(f"/admin/leads/{lead_id}?err={quote_plus('Estado inválido')}", status_code=303)
    lead = db.query(Lead).filter(Lead.id == lead_id).first()
    if not lead:
        return RedirectResponse("/admin/leads?err=Lead+no+encontrado", status_code=303)
    lead.status = new_status
    db.commit()
    label = _STATUS_LABELS.get(new_status, new_status)
    return RedirectResponse(f"/admin/leads/{lead_id}?msg={quote_plus(f'Estado actualizado a {label}')}", status_code=303)


@router.post("/admin/leads/{lead_id}/notes")
def admin_save_note(
    lead_id: int,
    note_text: str = Form(...),
    db: Session = Depends(get_db),
    fdo_session: str | None = Cookie(default=None),
):
    if not _is_auth(fdo_session):
        return RedirectResponse("/admin/login", status_code=303)
    lead = db.query(Lead).filter(Lead.id == lead_id).first()
    if not lead:
        return RedirectResponse("/admin/leads?err=Lead+no+encontrado", status_code=303)
    note = note_text.strip()
    if not note:
        return RedirectResponse(f"/admin/leads/{lead_id}?err={quote_plus('La nota no puede estar vacía')}", status_code=303)
    if lead.notes:
        lead.notes = lead.notes + "\n\n---\n[Asesor] " + note
    else:
        lead.notes = "[Asesor] " + note
    db.commit()
    return RedirectResponse(f"/admin/leads/{lead_id}?msg=Nota+guardada", status_code=303)


@router.get("/admin/leads/{lead_id}/edit", response_class=HTMLResponse)
def admin_lead_edit_page(
    lead_id: int,
    err: str = "",
    db: Session = Depends(get_db),
    fdo_session: str | None = Cookie(default=None),
):
    if not _is_auth(fdo_session):
        return RedirectResponse("/admin/login", status_code=303)
    lead = db.query(Lead).filter(Lead.id == lead_id).first()
    if not lead:
        return RedirectResponse("/admin/leads?err=Lead+no+encontrado", status_code=303)
    return HTMLResponse(_lead_edit_html(lead, error=err))


@router.post("/admin/leads/{lead_id}/edit")
def admin_lead_edit_save(
    lead_id: int,
    name: str = Form(default=""),
    intent: str = Form(default=""),
    property_type: str = Form(default=""),
    budget_min: str = Form(default=""),
    budget_max: str = Form(default=""),
    location: str = Form(default=""),
    timeline: str = Form(default=""),
    pre_approved: str = Form(default=""),
    db: Session = Depends(get_db),
    fdo_session: str | None = Cookie(default=None),
):
    if not _is_auth(fdo_session):
        return RedirectResponse("/admin/login", status_code=303)
    lead = db.query(Lead).filter(Lead.id == lead_id).first()
    if not lead:
        return RedirectResponse("/admin/leads?err=Lead+no+encontrado", status_code=303)

    lead.name = name.strip() or None
    if intent in ("buy", "rent"):
        lead.intent = intent
    elif intent == "":
        lead.intent = None
    if property_type in ("house", "apartment", "commercial", "land", "other"):
        lead.property_type = property_type
    elif property_type == "":
        lead.property_type = None
    lead.location = location.strip() or None
    if timeline in ("immediate", "1-3months", "3-6months", "6months+"):
        lead.timeline = timeline
    elif timeline == "":
        lead.timeline = None
    if pre_approved == "true":
        lead.pre_approved = True
    elif pre_approved == "false":
        lead.pre_approved = False
    elif pre_approved == "":
        lead.pre_approved = None
    try:
        lead.budget_min = float(budget_min) if budget_min.strip() else None
    except ValueError:
        pass
    try:
        lead.budget_max = float(budget_max) if budget_max.strip() else None
    except ValueError:
        pass

    # Recalculate score if lead was already scored
    if lead.status in ("qualified", "notified"):
        from app.agent.scorer import score_lead
        score, category = score_lead(lead)
        lead.score = score
        lead.category = category

    db.commit()
    return RedirectResponse(f"/admin/leads/{lead_id}?msg=Datos+actualizados", status_code=303)


@router.post("/admin/leads/{lead_id}/delete")
def admin_lead_delete(
    lead_id: int,
    db: Session = Depends(get_db),
    fdo_session: str | None = Cookie(default=None),
):
    if not _is_auth(fdo_session):
        return RedirectResponse("/admin/login", status_code=303)
    lead = db.query(Lead).filter(Lead.id == lead_id).first()
    if not lead:
        return RedirectResponse("/admin/leads?err=Lead+no+encontrado", status_code=303)
    db.delete(lead)
    db.commit()
    return RedirectResponse("/admin/leads?msg=Lead+eliminado+correctamente", status_code=303)
