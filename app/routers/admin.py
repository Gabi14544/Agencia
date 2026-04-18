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
        b"auris-admin-v1",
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
<script>
  (function(){
    try {
      var t = localStorage.getItem('auris-theme') || 'dark';
      document.documentElement.setAttribute('data-theme', t);
    } catch(e) {}
  })();
</script>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400;600&family=IBM+Plex+Sans:wght@400;500;600;700&display=swap" rel="stylesheet">
<style>
  /* ── Auris Identity · Dark (default) ── */
  :root {
    --bg-main:    #08090E;
    --bg-header:  #0D0F18;
    --bg-card:    #111320;
    --bg-hover:   #161826;
    --bg-input:   #0D0F18;
    --border:     #1C1F2E;
    --border-h:   #252840;
    --txt-1:      #EDE9E0;
    --txt-2:      #8A87A0;
    --txt-3:      #454260;
    --gold:       #C9A227;
    --gold-l:     #E8C547;
    --gold-dim:   rgba(201,162,39,.12);
    --teal:       #00C9B1;
    --teal-dim:   rgba(0,201,177,.10);
    --hot:        #C9A227;
    --warm:       #00C9B1;
    --cold:       #6B68A8;
    --ok:         #3ED68A;
    --danger:     #E05252;
    --shadow:     0 2px 16px rgba(0,0,0,.6);
    --shadow-card:0 2px 10px rgba(0,0,0,.4);
  }

  /* ── Auris · Light ── */
  [data-theme="light"] {
    --bg-main:    #F4F2ED;
    --bg-header:  #FFFFFF;
    --bg-card:    #FFFFFF;
    --bg-hover:   #EAE7DF;
    --bg-input:   #F4F2ED;
    --border:     #DDD9CF;
    --border-h:   #C9A227;
    --txt-1:      #0D0F18;
    --txt-2:      #454260;
    --txt-3:      #8A87A0;
    --gold:       #7A4D00;
    --gold-l:     #C9A227;
    --gold-dim:   rgba(122,77,0,.10);
    --teal:       #007A6E;
    --teal-dim:   rgba(0,122,110,.10);
    --hot:        #7A4D00;
    --warm:       #007A6E;
    --cold:       #4B488A;
    --ok:         #1E8A52;
    --danger:     #C83B3B;
    --shadow:     0 2px 16px rgba(0,0,0,.08);
    --shadow-card:0 2px 10px rgba(0,0,0,.05);
  }

  *, *::before, *::after { box-sizing: border-box; margin: 0; padding: 0; }
  body { font-family: 'IBM Plex Sans', system-ui, 'Segoe UI', Arial, sans-serif; background: var(--bg-main); color: var(--txt-1); transition: background .25s, color .25s; }
  .mono { font-family: 'IBM Plex Mono', ui-monospace, monospace; }

  /* ── Header ── */
  .header {
    background: var(--bg-header);
    border-bottom: 1px solid var(--border);
    padding: 0 32px; height: 64px;
    display: flex; align-items: center; justify-content: space-between;
    box-shadow: var(--shadow);
    position: sticky; top: 0; z-index: 100;
    transition: background .25s, border-color .25s;
  }
  .header-brand { display: flex; align-items: center; gap: 10px; color: var(--txt-1); text-decoration: none; }
  .logo-mark { color: var(--gold); display: inline-flex; flex-shrink: 0; transition: color .25s; }
  .brand-name { font-size: 18px; font-weight: 700; color: var(--gold); letter-spacing: 2px; font-family: 'IBM Plex Sans', sans-serif; transition: color .25s; }
  .header-badge {
    background: var(--gold-dim); color: var(--gold);
    font-size: 10px; font-weight: 600;
    padding: 3px 10px; border-radius: 20px;
    text-transform: uppercase; letter-spacing: 1px;
    font-family: 'IBM Plex Mono', monospace;
    margin-left: 4px;
  }
  .header-actions { display: flex; align-items: center; gap: 10px; }
  .btn-theme {
    background: var(--bg-card); color: var(--txt-2);
    border: 1px solid var(--border);
    padding: 7px 12px; border-radius: 7px;
    cursor: pointer; font-size: 15px; line-height: 1;
    transition: all .2s;
  }
  .btn-theme:hover { border-color: var(--border-h); color: var(--txt-1); }
  .btn-logout {
    background: transparent; color: var(--txt-2);
    border: 1px solid var(--border);
    padding: 8px 18px; border-radius: 7px;
    cursor: pointer; font-size: 13px; font-weight: 500;
    text-decoration: none; transition: all .2s;
  }
  .btn-logout:hover { border-color: var(--border-h); color: var(--txt-1); }

  /* ── Layout ── */
  .main { max-width: 920px; margin: 0 auto; padding: 32px 20px; }

  /* ── Stats ── */
  .stats { display: grid; grid-template-columns: repeat(3, 1fr); gap: 16px; margin-bottom: 28px; }
  .stat-card {
    background: var(--bg-card); border-radius: 14px;
    padding: 22px 24px; box-shadow: var(--shadow-card);
    text-align: center;
    border: 1px solid var(--border); border-top: 3px solid transparent;
    transition: background .25s, border-color .25s;
  }
  .stat-card.accent  { border-top-color: var(--gold); }
  .stat-card.success { border-top-color: var(--ok); }
  .stat-card.cat-hot  { border-top-color: var(--hot); }
  .stat-card.cat-warm { border-top-color: var(--warm); }
  .stat-card.cat-cold { border-top-color: var(--cold); }
  .stat-card .stat-value { font-size: 34px; font-weight: 700; color: var(--txt-1); line-height: 1; font-family: 'IBM Plex Mono', monospace; }
  .stat-card.accent  .stat-value { color: var(--gold); }
  .stat-card.success .stat-value { color: var(--ok); font-size: 26px; }
  .stat-card.cat-hot  .stat-value { color: var(--hot); }
  .stat-card.cat-warm .stat-value { color: var(--warm); }
  .stat-card.cat-cold .stat-value { color: var(--cold); }
  .stat-card .stat-label { font-size: 11px; color: var(--txt-2); text-transform: uppercase; letter-spacing: 1px; margin-top: 6px; font-family: 'IBM Plex Mono', monospace; }

  /* ── Cards ── */
  .card { background: var(--bg-card); border-radius: 14px; box-shadow: var(--shadow-card); margin-bottom: 24px; overflow: hidden; border: 1px solid var(--border); transition: background .25s, border-color .25s; }
  .card-header {
    padding: 18px 24px; border-bottom: 1px solid var(--border);
    display: flex; align-items: center; gap: 10px;
  }
  .card-header h2 { font-size: 15px; font-weight: 700; color: var(--txt-1); }
  .card-header .icon { font-size: 18px; }
  .card-body { padding: 24px; }

  /* ── Upload zone ── */
  .upload-zone {
    border: 2px dashed var(--border); border-radius: 12px;
    padding: 42px 20px; text-align: center; cursor: pointer;
    transition: all .2s; background: var(--bg-input); position: relative;
  }
  .upload-zone:hover, .upload-zone.drag-over {
    border-color: var(--teal); background: var(--teal-dim);
  }
  .upload-zone input[type=file] {
    position: absolute; inset: 0; opacity: 0; cursor: pointer; width: 100%; height: 100%;
  }
  .upload-zone .up-icon { font-size: 44px; margin-bottom: 12px; }
  .upload-zone .up-title { font-size: 16px; font-weight: 600; color: var(--txt-1); margin-bottom: 5px; }
  .upload-zone .up-sub { font-size: 13px; color: var(--txt-2); }
  .upload-zone .file-chosen { font-size: 14px; font-weight: 600; color: var(--teal); margin-top: 10px; display: none; font-family: 'IBM Plex Mono', monospace; }

  /* ── Formats ── */
  .formats { display: flex; gap: 8px; flex-wrap: wrap; margin-top: 14px; }
  .fmt { background: var(--bg-hover); color: var(--txt-2); font-size: 12px; font-weight: 600; padding: 4px 13px; border-radius: 20px; border: 1px solid var(--border); font-family: 'IBM Plex Mono', monospace; }

  /* ── Buttons ── */
  .btn-upload {
    display: block; width: 100%; margin-top: 18px;
    padding: 14px; border-radius: 9px; border: none;
    background: var(--teal); color: #08090E;
    font-size: 15px; font-weight: 700; cursor: pointer;
    transition: filter .2s, transform .1s;
  }
  .btn-upload:hover { filter: brightness(1.1); }
  .btn-upload:active { transform: scale(.98); }
  .btn-upload:disabled { background: var(--border); color: var(--txt-3); cursor: not-allowed; filter: none; }

  /* ── Alerts ── */
  .alert {
    padding: 14px 18px; border-radius: 9px; margin-bottom: 22px;
    font-size: 14px; font-weight: 500;
    display: flex; align-items: center; gap: 10px;
  }
  .alert-success { background: rgba(62,214,138,.12); color: var(--ok); border: 1px solid rgba(62,214,138,.3); }
  .alert-error   { background: rgba(224,82,82,.12); color: var(--danger); border: 1px solid rgba(224,82,82,.3); }

  /* ── Table ── */
  .tbl-wrap { overflow-x: auto; }
  table { width: 100%; border-collapse: collapse; font-size: 13.5px; }
  th {
    text-align: left; padding: 10px 16px;
    font-size: 11px; font-weight: 600; color: var(--txt-2);
    text-transform: uppercase; letter-spacing: 1px;
    border-bottom: 2px solid var(--border); white-space: nowrap;
    font-family: 'IBM Plex Mono', monospace;
  }
  td { padding: 12px 16px; border-bottom: 1px solid var(--border); color: var(--txt-1); vertical-align: middle; }
  tr:last-child td { border-bottom: none; }
  tbody tr:hover td { background: var(--bg-hover); }
  .empty-row td { text-align: center; color: var(--txt-2); padding: 32px; font-size: 13px; }
  .txt-mute { color: var(--txt-2); font-family: 'IBM Plex Mono', monospace; font-size: 12.5px; }

  /* ── Badges ── */
  .badge { display: inline-block; padding: 3px 11px; border-radius: 20px; font-size: 11px; font-weight: 600; text-transform: uppercase; letter-spacing: .5px; font-family: 'IBM Plex Mono', monospace; }
  .badge-active   { background: rgba(62,214,138,.15); color: var(--ok); }
  .badge-inactive { background: var(--bg-hover); color: var(--txt-2); }

  /* ── Login ── */
  .login-wrap {
    min-height: 100vh; display: flex; align-items: center; justify-content: center;
    background: var(--bg-main); position: relative;
  }
  .login-theme-wrap {
    position: absolute; top: 20px; right: 24px;
  }
  .login-card {
    background: var(--bg-card); border-radius: 18px;
    padding: 52px 44px; width: 100%; max-width: 420px;
    box-shadow: var(--shadow);
    border: 1px solid var(--border);
  }
  .login-logo { text-align: center; margin-bottom: 36px; }
  .login-logo-icon { display: block; margin: 0 auto; color: var(--gold); }
  .login-logo h1 { font-size: 28px; font-weight: 700; color: var(--gold); margin-top: 16px; letter-spacing: 4px; font-family: 'IBM Plex Sans', sans-serif; }
  .login-logo .by-ssi { font-size: 10px; font-weight: 700; color: var(--txt-3); margin-top: 3px; letter-spacing: 3px; font-family: 'IBM Plex Mono', monospace; text-transform: uppercase; }
  .login-logo .login-desc { font-size: 13px; color: var(--txt-2); margin-top: 14px; font-family: 'IBM Plex Mono', monospace; letter-spacing: 1px; }
  .form-group { margin-bottom: 22px; }
  .form-group label { display: block; font-size: 13px; font-weight: 600; color: var(--txt-2); margin-bottom: 8px; }
  .form-group input[type=password] {
    width: 100%; padding: 13px 16px; border: 1.5px solid var(--border);
    border-radius: 9px; font-size: 15px; outline: none; transition: border-color .2s;
    background: var(--bg-input); color: var(--txt-1);
    font-family: inherit;
  }
  .form-group input[type=password]:focus { border-color: var(--teal); box-shadow: 0 0 0 3px var(--teal-dim); }
  .btn-login {
    display: block; width: 100%; padding: 14px;
    background: var(--teal); color: #08090E; border: none; border-radius: 9px;
    font-size: 16px; font-weight: 700; cursor: pointer; transition: filter .2s;
  }
  .btn-login:hover { filter: brightness(1.1); }
  .login-footer { text-align: center; margin-top: 20px; font-size: 12px; color: var(--txt-2); font-family: 'IBM Plex Mono', monospace; }

  /* ── Responsive ── */
  @media (max-width: 620px) {
    .stats { grid-template-columns: 1fr 1fr; }
    .stats .stat-card:last-child { grid-column: span 2; }
    .header { padding: 0 16px; }
    .main { padding: 20px 12px; }
    .login-card { padding: 36px 24px; }
    .header-badge { display: none; }
  }

  /* ── CRM: Tabs de navegación ── */
  .nav-tabs { display:flex; gap:4px; border-bottom:2px solid var(--border); margin-bottom:28px; }
  .nav-tab { padding:10px 20px; border-radius:8px 8px 0 0; font-size:13px; font-weight:600; color:var(--txt-2); text-decoration:none; border:1px solid transparent; border-bottom:none; transition:all .15s; }
  .nav-tab:hover { color:var(--txt-1); background:var(--bg-card); }
  .nav-tab.active { color:var(--gold); background:var(--bg-card); border-color:var(--border); border-bottom-color:var(--bg-card); margin-bottom:-2px; }

  /* ── CRM: Filtros ── */
  .filters-bar { display:flex; flex-wrap:wrap; gap:10px; align-items:center; margin-bottom:20px; }
  .filter-select, .filter-input { padding:8px 12px; border:1.5px solid var(--border); border-radius:8px; font-size:13px; background:var(--bg-card); color:var(--txt-1); outline:none; transition:border-color .2s; font-family:inherit; }
  .filter-select:focus, .filter-input:focus { border-color:var(--teal); }
  .filter-input { min-width:180px; }
  .btn-filter { padding:8px 18px; background:var(--teal); color:#08090E; border:none; border-radius:8px; font-size:13px; font-weight:700; cursor:pointer; text-decoration:none; transition:filter .2s; }
  .btn-filter:hover { filter:brightness(1.1); }
  .btn-export { padding:8px 18px; background:var(--gold); color:#08090E; border:none; border-radius:8px; font-size:13px; font-weight:700; text-decoration:none; margin-left:auto; transition:filter .2s; }
  .btn-export:hover { filter:brightness(1.1); }

  /* ── CRM: Tabla clickeable ── */
  tbody tr.clickable { cursor:pointer; }
  tbody tr.clickable:hover td { background:var(--bg-hover); }

  /* ── CRM: Score pill ── */
  .score-pill { display:inline-block; width:28px; height:28px; border-radius:50%; font-size:12px; font-weight:700; text-align:center; line-height:28px; font-family:'IBM Plex Mono', monospace; }
  .score-high { background:rgba(201,162,39,.2); color:var(--hot); }
  .score-mid  { background:rgba(0,201,177,.2); color:var(--warm); }
  .score-low  { background:rgba(224,82,82,.2); color:var(--danger); }

  /* ── CRM: Badges semánticos ── */
  .badge-hot  { background:rgba(201,162,39,.15); color:var(--hot); }
  .badge-warm { background:rgba(0,201,177,.15); color:var(--warm); }
  .badge-cold { background:rgba(107,104,168,.15); color:var(--cold); }
  .badge-qualifying { background:var(--bg-hover); color:var(--txt-2); }
  .badge-qualified  { background:rgba(62,214,138,.15); color:var(--ok); }
  .badge-notified   { background:rgba(0,201,177,.15); color:var(--teal); }
  .badge-contacted  { background:rgba(107,104,168,.15); color:var(--cold); }
  .badge-won  { background:rgba(62,214,138,.15); color:var(--ok); }
  .badge-lost { background:rgba(224,82,82,.15); color:var(--danger); }

  /* ── CRM: Paginación ── */
  .pagination { display:flex; justify-content:center; align-items:center; gap:12px; padding:20px 0 8px; }
  .page-btn { padding:7px 18px; border:1.5px solid var(--border); border-radius:8px; font-size:13px; font-weight:600; color:var(--txt-2); text-decoration:none; background:var(--bg-card); transition:all .15s; }
  .page-btn:hover { border-color:var(--teal); color:var(--teal); }
  .page-btn.disabled { color:var(--txt-3); pointer-events:none; }
  .page-info { font-size:13px; color:var(--txt-2); font-family:'IBM Plex Mono', monospace; }

  /* ── CRM: Stats 4 columnas ── */
  .stats-4 { grid-template-columns:repeat(4, 1fr); }

  /* ── CRM: Detalle de lead ── */
  .lead-detail-grid { display:grid; grid-template-columns:1fr 1fr; gap:12px; margin-bottom:16px; }
  .detail-row { display:flex; flex-direction:column; gap:3px; }
  .detail-label { font-size:10px; font-weight:600; color:var(--txt-2); text-transform:uppercase; letter-spacing:1px; font-family:'IBM Plex Mono', monospace; }
  .detail-value { font-size:14px; color:var(--txt-1); font-weight:500; }

  /* ── CRM: Chat ── */
  .chat-wrap { display:flex; flex-direction:column; gap:12px; padding:4px 0; }
  .chat-msg { max-width:78%; padding:10px 14px; border-radius:12px; font-size:13.5px; line-height:1.5; white-space:pre-wrap; word-break:break-word; }
  .chat-msg.user      { align-self:flex-end;   background:var(--gold); color:#08090E; border-bottom-right-radius:3px; }
  .chat-msg.assistant { align-self:flex-start; background:var(--bg-hover); color:var(--txt-1); border-bottom-left-radius:3px; }
  .chat-time { font-size:10px; opacity:.65; margin-top:4px; font-family:'IBM Plex Mono', monospace; }
  .chat-msg.user .chat-time { text-align:right; }

  /* ── CRM: Barra de acciones ── */
  .action-bar { display:flex; gap:10px; flex-wrap:wrap; align-items:center; margin-bottom:20px; }
  .btn-whatsapp { padding:10px 20px; background:#25d366; color:#fff; border:none; border-radius:8px; font-size:14px; font-weight:700; text-decoration:none; transition:filter .2s; }
  .btn-whatsapp:hover { filter:brightness(1.1); }
  .btn-back { padding:10px 18px; background:var(--bg-card); color:var(--txt-2); border:1px solid var(--border); border-radius:8px; font-size:14px; font-weight:600; text-decoration:none; transition:all .2s; }
  .btn-back:hover { background:var(--bg-hover); color:var(--txt-1); }
  .status-form { display:flex; gap:8px; align-items:center; margin-left:auto; }
  .btn-update { padding:10px 18px; background:var(--teal); color:#08090E; border:none; border-radius:8px; font-size:13px; font-weight:700; cursor:pointer; transition:filter .2s; }
  .btn-update:hover { filter:brightness(1.1); }
  .btn-danger-outline { padding:10px 18px; background:var(--bg-card); color:var(--danger); border:1.5px solid rgba(224,82,82,.4); border-radius:8px; font-size:13px; font-weight:600; cursor:pointer; transition:all .2s; }
  .btn-danger-outline:hover { background:rgba(224,82,82,.08); border-color:var(--danger); }
  .btn-avail { background:none; border:none; cursor:pointer; font-size:16px; padding:2px 6px; border-radius:4px; transition:background .2s; }
  .btn-avail:hover { background:var(--bg-hover); }

  /* ── CRM: Formulario de edición ── */
  .edit-form .form-row { display:grid; grid-template-columns:1fr 1fr; gap:16px; margin-bottom:16px; }
  .edit-form .form-field { display:flex; flex-direction:column; gap:6px; }
  .edit-form label { font-size:12px; font-weight:600; color:var(--txt-2); }
  .edit-form input[type=text], .edit-form input[type=number], .edit-form select { padding:10px 12px; border:1.5px solid var(--border); border-radius:8px; font-size:14px; outline:none; transition:border-color .2s; background:var(--bg-input); color:var(--txt-1); width:100%; font-family:inherit; }
  .edit-form input:focus, .edit-form select:focus { border-color:var(--teal); }
  .btn-save { padding:12px 28px; background:var(--teal); color:#08090E; border:none; border-radius:8px; font-size:15px; font-weight:700; cursor:pointer; transition:filter .2s; }
  .btn-save:hover { filter:brightness(1.1); }
  @media (max-width:620px) { .edit-form .form-row { grid-template-columns:1fr; } }

  /* ── CRM: Notas manuales ── */
  .notes-form textarea { width:100%; padding:10px 12px; border:1.5px solid var(--border); border-radius:8px; font-size:13px; resize:vertical; min-height:80px; font-family:inherit; outline:none; transition:border-color .2s; background:var(--bg-input); color:var(--txt-1); }
  .notes-form textarea:focus { border-color:var(--teal); }
  .notes-form .btn-save-note { margin-top:10px; padding:9px 20px; background:var(--bg-card); color:var(--teal); border:1px solid var(--teal); border-radius:8px; font-size:13px; font-weight:600; cursor:pointer; transition:all .2s; }
  .notes-form .btn-save-note:hover { background:var(--teal); color:#08090E; }

  /* ── Caja de notas de lead (detalle) ── */
  .notes-box { background:rgba(201,162,39,.1); border-left:3px solid var(--gold); padding:12px 14px; border-radius:6px; color:var(--txt-1); font-size:13px; line-height:1.5; white-space:pre-wrap; }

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
    // ── Theme toggle (funciona en todas las páginas) ──
    const tbtn = document.getElementById('btn-theme');
    if (tbtn) {
      const sync = () => {
        const t = document.documentElement.getAttribute('data-theme') || 'dark';
        tbtn.textContent = t === 'dark' ? '☀️' : '🌙';
        tbtn.title = t === 'dark' ? 'Modo claro' : 'Modo oscuro';
      };
      sync();
      tbtn.addEventListener('click', () => {
        const cur = document.documentElement.getAttribute('data-theme') || 'dark';
        const next = cur === 'dark' ? 'light' : 'dark';
        document.documentElement.setAttribute('data-theme', next);
        try { localStorage.setItem('auris-theme', next); } catch(e) {}
        sync();
      });
    }

    // ── Upload zone (solo en /admin) ──
    const zone  = document.getElementById('upload-zone');
    const input = document.getElementById('file-input');
    const label = document.getElementById('file-chosen');
    const btn   = document.getElementById('submit-btn');
    if (!zone || !input || !label || !btn) return;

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
        const dt = new DataTransfer();
        dt.items.add(e.dataTransfer.files[0]);
        input.files = dt.files;
        setFile(input.files[0]);
      }
    });
  });
</script>
"""

_LOGO_SVG = (
    '<svg class="logo-mark" width="22" height="22" viewBox="0 0 22 22" fill="none" aria-hidden="true">'
    '<path d="M3 3.5h16l-6 7.5v7l-4-1.5V11L3 3.5z" '
    'stroke="currentColor" stroke-width="1.6" stroke-linejoin="round" fill="none"/>'
    '</svg>'
)


def _header_html(agency_name: str) -> str:
    return f"""<header class="header">
  <a href="/admin" class="header-brand" style="text-decoration:none;">
    {_LOGO_SVG}
    <span class="brand-name">AURIS</span>
    <span class="header-badge">{html_module.escape(agency_name)}</span>
  </a>
  <div class="header-actions">
    <button id="btn-theme" class="btn-theme" type="button" aria-label="Cambiar tema">☀️</button>
    <a href="/admin/logout" class="btn-logout">Cerrar sesión</a>
  </div>
</header>"""


# ── HTML builders ─────────────────────────────────────────────────────────────

def _login_html(error: bool = False) -> str:
    alert = '<div class="alert alert-error">❌ Contraseña incorrecta. Intentá de nuevo.</div>' if error else ""
    return f"""<!DOCTYPE html>
<html lang="es">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width,initial-scale=1">
  <title>Acceso — Auris</title>
  {_STYLE}
</head>
<body>
<div class="login-wrap">
  <!-- Theme toggle flotante -->
  <div class="login-theme-wrap">
    <button id="btn-theme" class="btn-theme" type="button" aria-label="Cambiar tema">☀️</button>
  </div>

  <div class="login-card">
    <div class="login-logo">
      <!-- Logo Auris: embudo outline con trazo -->
      <svg class="login-logo-icon" width="64" height="64" viewBox="0 0 22 22" fill="none" aria-hidden="true">
        <path d="M3 3.5h16l-6 7.5v7l-4-1.5V11L3 3.5z"
              stroke="currentColor" stroke-width="1.6" stroke-linejoin="round" fill="none"/>
      </svg>
      <h1>AURIS</h1>
      <p class="by-ssi">BY SSI</p>
      <p class="login-desc">Panel de administración</p>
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
{_JS}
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
            <button type="submit" title="{avail_title}" class="btn-avail">{avail_icon}</button>
          </form></td>
        </tr>"""
    if not prop_rows:
        prop_rows = '<tr class="empty-row"><td colspan="6">Sin propiedades. Subí un catálogo primero.</td></tr>'

    more = (f'<p class="txt-mute" style="text-align:center;font-size:12px;padding:14px 0 4px;">'
            f'Mostrando 20 de {total_props} propiedades</p>') if total_props > 20 else ""

    # ── Delete catalog button (only when active catalog exists) ──
    delete_catalog_btn = ""
    if active:
        delete_catalog_btn = f"""<form method="post" action="/admin/catalog/delete" style="margin-left:auto;"
            onsubmit="return confirm('¿Eliminar el catálogo activo y todas sus propiedades? Esta acción no se puede deshacer.')">
          <button type="submit" class="btn-danger-outline">🗑 Borrar catálogo</button>
        </form>"""

    return f"""<!DOCTYPE html>
<html lang="es">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width,initial-scale=1">
  <title>Panel — Auris</title>
  {_STYLE}
</head>
<body>

{_header_html(settings.agency_name)}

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
      <p class="txt-mute" style="font-size:13px;margin-bottom:14px;">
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
          <td class="txt-mute">+{_esc(lead.phone_number)}</td>
          <td>{_esc(intent)}</td>
          <td>{_esc(ptype)}</td>
          <td>{_esc(budget)}</td>
          <td>{score_html}</td>
          <td><span class="{cat_cls}">{cat_lbl}</span></td>
          <td><span class="{st_cls}">{st_lbl}</span></td>
          <td class="txt-mute">{fecha}</td>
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
  <title>Leads CRM — Auris</title>
  {_STYLE}
</head>
<body>
{_header_html(settings.agency_name)}
<main class="main">
  {_nav_tabs_html("leads")}
  {alert}

  <!-- Stats -->
  <div class="stats stats-4">
    <div class="stat-card">
      <div class="stat-value">{total}</div>
      <div class="stat-label">Total leads</div>
    </div>
    <div class="stat-card cat-hot">
      <div class="stat-value">{hot}</div>
      <div class="stat-label">🔥 HOT</div>
    </div>
    <div class="stat-card cat-warm">
      <div class="stat-value">{warm}</div>
      <div class="stat-label">🌡️ WARM</div>
    </div>
    <div class="stat-card cat-cold">
      <div class="stat-value">{cold}</div>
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
{_JS}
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
        resp.set_cookie(
            _COOKIE_NAME, _session_token(),
            max_age=_COOKIE_MAX_AGE, httponly=True, samesite="strict", secure=True,
        )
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

    import os as _os
    safe_name = _os.path.basename(file.filename or "catalog.txt")
    ext = safe_name.rsplit(".", 1)[-1].lower() if "." in safe_name else "txt"
    if ext not in ALLOWED:
        return RedirectResponse(f"/admin?err=Formato+no+soportado:+.{ext}", status_code=303)

    content = await file.read()
    if len(content) > MAX_SIZE:
        return RedirectResponse("/admin?err=El+archivo+supera+el+limite+de+5+MB", status_code=303)

    fmt, properties = parse_catalog(safe_name, content)
    if not properties:
        return RedirectResponse("/admin?err=No+se+pudieron+extraer+propiedades.+Verifica+el+archivo.", status_code=303)

    db.query(CatalogUpload).update({"is_active": False})
    db.commit()

    upload = CatalogUpload(
        filename=safe_name,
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
    _empty = '<span class="txt-mute">—</span>'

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
        notes_html = f'<div class="notes-box" style="margin-top:16px;">{_esc(lead.notes)}</div>'

    notes_form_html = f"""<div style="margin-top:20px;">
  <p class="txt-mute" style="font-size:11px;font-weight:700;text-transform:uppercase;letter-spacing:1px;margin-bottom:8px;">Agregar nota</p>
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
        chat_html = '<p class="txt-mute" style="text-align:center;padding:24px;font-size:13px;">Sin mensajes registrados.</p>'

    created = lead.created_at.strftime("%d/%m/%Y %H:%M") if lead.created_at else "—"

    return f"""<!DOCTYPE html>
<html lang="es">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width,initial-scale=1">
  <title>{_esc(lead.name or lead.phone_number)} — Auris CRM</title>
  {_STYLE}
</head>
<body>
{_header_html(settings.agency_name)}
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
      <button type="submit" class="btn-danger-outline">🗑 Eliminar</button>
    </form>
  </div>

  <!-- Qualification data -->
  <div class="card">
    <div class="card-header">
      <span class="icon">👤</span>
      <h2>{_esc(lead.name or "Sin nombre")} &nbsp;<span class="txt-mute" style="font-weight:400;font-size:13px;">+{_esc(lead.phone_number)}</span></h2>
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
        <span class="txt-mute" style="font-size:12px;margin-left:auto;">Creado {created}</span>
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
{_JS}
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
  <title>Editar lead — Auris</title>
  {_STYLE}
</head>
<body>
{_header_html(settings.agency_name)}
<main class="main">
  {_nav_tabs_html("leads")}
  {alert}

  <div class="action-bar">
    <a href="/admin/leads/{lead.id}" class="btn-back">← Volver al lead</a>
    <h2 style="font-size:16px;font-weight:700;color:var(--txt-1);">Editar datos de {_esc(lead.name or lead.phone_number)}</h2>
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
{_JS}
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
