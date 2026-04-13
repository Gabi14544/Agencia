# CLAUDE.md — El Filtro de Oro

Contexto completo del proyecto para sesiones futuras.

---

## ¿Qué es este proyecto?

**El Filtro de Oro** — MVP de agente de IA para inmobiliarias.  
Funciona como asistente virtual 24/7 en WhatsApp: califica leads de forma natural, les asigna un score y notifica al asesor humano cuando detecta un prospecto caliente.

**Usuario:** Gabi — dueño de una nueva agencia de IA. Quiere este producto como demo para vender a inmobiliarias clientes. Aún no tiene clientes, el sistema está desplegado como demo propio.

---

## Stack técnico

| Componente | Tecnología |
|---|---|
| Backend | Python 3.11 + FastAPI + Uvicorn |
| IA | Google Gemini 2.5 Flash (`gemini-2.5-flash-preview-04-17`) via `google-genai` SDK |
| WhatsApp | Evolution API (self-hosted en VPS via EasyPanel) |
| Base de datos | SQLite + SQLAlchemy 2.0 |
| Notificaciones email | Gmail SMTP (puerto 587, STARTTLS) con HTML estilizado |
| Scheduler | APScheduler (resúmenes diarios/semanales) |
| Deploy | EasyPanel (Docker en VPS con Ubuntu) |

---

## Estructura de archivos

```
agencia/
├── CLAUDE.md                          ← este archivo
├── Dockerfile
├── requirements.txt
├── sample_catalog.csv                 ← catálogo demo (San Juan, Argentina)
├── app/
│   ├── main.py                        ← FastAPI app, routers, scheduler
│   ├── config.py                      ← Pydantic Settings (env vars)
│   ├── agent/
│   │   ├── conversation.py            ← orquestador principal
│   │   ├── prompts.py                 ← SYSTEM_PROMPT de Jarvis + formato [DATOS]
│   │   └── scorer.py                  ← algoritmo Hot/Warm/Cold
│   ├── integrations/
│   │   ├── gemini.py                  ← cliente google-genai (single-call)
│   │   ├── evolution.py               ← cliente Evolution API (send/notify)
│   │   ├── email_notifier.py          ← HTML email via Gmail SMTP
│   │   └── catalog_parser.py          ← parser universal CSV/XLSX/JSON/TXT
│   ├── models/
│   │   ├── lead.py                    ← modelos Lead + Message
│   │   └── property.py                ← modelos CatalogUpload + Property
│   ├── database/
│   │   └── db.py                      ← engine SQLite, SessionLocal, init_db()
│   ├── routers/
│   │   ├── webhook.py                 ← POST /webhook/evolution
│   │   ├── leads.py                   ← GET /leads, /leads/export, /leads/{id}
│   │   └── catalog.py                 ← POST /catalog/upload, GET /catalog
│   └── tasks/
│       └── summaries.py               ← resúmenes diarios (warm) y semanales (cold)
```

---

## Variables de entorno requeridas

Configuradas en EasyPanel → Variables de entorno:

```env
GEMINI_API_KEY=AIzaSyCXJVqW4Gx1MAcNlAx0XV_mRumeAf73W-I
EVOLUTION_API_URL=http://...                # URL interna de Evolution en EasyPanel
EVOLUTION_API_KEY=...                       # apikey de la instancia Evolution
EVOLUTION_INSTANCE=...                      # nombre de la instancia (ej: agencia)
AGENT_PHONE=549264XXXXXXX                   # número WhatsApp del vendedor (con código país)
DATABASE_URL=sqlite:///./leads.db
AGENCY_NAME=Inmobiliaria Demo
GMAIL_SENDER=senkuishigami2434@gmail.com
GMAIL_APP_PASSWORD=gmdq wkzv iwjp ylmg     # App Password de Google (no la contraseña real)
NOTIFICATION_EMAIL=reddark4358@gmail.com
ADMIN_PASSWORD=filtro2024                   # Contraseña del panel /admin — CAMBIAR por cliente
```

---

## Cómo funciona el agente (flujo completo)

```
Usuario WhatsApp → Evolution API → POST /webhook/evolution
    → conversation.py (orquestador)
        → carga historial DB
        → _build_catalog_context() — busca propiedades activas filtradas por lead
        → gemini.get_response(history, catalog_context)
            → Gemini devuelve: texto conversacional + [DATOS]{json}[/DATOS]
        → guarda mensajes en DB
        → _apply_updates() — actualiza campos del Lead
        → scorer.score_lead() si está completo
            → HOT (8-10) → notify_agent() WhatsApp + send_hot_lead_email()
            → WARM (5-7) → resumen diario a las 8 AM
            → COLD (1-4) → resumen semanal los lunes 8 AM
        → send_text() → respuesta al usuario en WhatsApp
```

---

## Patrón [DATOS] — clave del diseño

Para evitar hacer 2 llamadas a Gemini (costoso en free tier), el system prompt instruye a Gemini a incluir al final de **cada respuesta** un bloque invisible:

```
[DATOS]{"name":null,"intent":"buy","property_type":"apartment",...}[/DATOS]
```

`gemini.py::_parse_response()` extrae ese bloque con regex y devuelve:
- `reply_text` → el texto conversacional (sin el bloque)
- `lead_updates` → dict con los campos del lead actualizados

---

## Scoring de leads

| Campo | Puntos |
|---|---|
| Presupuesto definido | +2 |
| Zona definida | +2 |
| Plazo "immediate" | +3 |
| Plazo "1-3months" | +2 |
| Plazo "3-6months" | +1 |
| Preaprobación = True | +3 |
| Preaprobación = False | +1 |
| **Total max** | **10** |

- **HOT (8-10):** notificación inmediata por WhatsApp + email HTML
- **WARM (5-7):** resumen diario a las 8 AM
- **COLD (1-4):** resumen semanal lunes 8 AM

La cualificación se considera completa cuando `intent`, `location`, `timeline` y al menos un valor de presupuesto están definidos.

---

## Catálogo de propiedades (adaptativo)

### Endpoints
- `POST /catalog/upload` — sube archivo (CSV/XLSX/JSON/TXT), reemplaza el catálogo activo
- `GET /catalog` — lista todas las propiedades del catálogo activo
- `GET /catalog/uploads` — historial de uploads

### Parser universal (`catalog_parser.py`)
Detecta columnas por keywords fuzzy. Ejemplos:
- `precio`, `price`, `valor`, `costo`, `importe` → campo `price`
- `tipo`, `type`, `propiedad`, `inmueble` → campo `property_type`
- `zona`, `barrio`, `ubicacion`, `direccion` → campo `zone`
- `m2`, `metros`, `superficie`, `area` → campo `size_m2`

Formatos soportados: **CSV, XLSX, XLS, JSON, TXT**. Funciona con cualquier planilla de cualquier inmobiliaria sin modificar el archivo.

### Integración con el agente
En cada mensaje, `conversation.py::_build_catalog_context()`:
1. Busca el catálogo activo
2. Filtra propiedades por tipo y presupuesto del lead (±20% de tolerancia)
3. Si no hay match, muestra las primeras 6 propiedades disponibles
4. Pasa el resultado como texto al system prompt de Gemini

---

## Endpoints disponibles

| Método | Path | Descripción |
|---|---|---|
| GET | `/health` | Health check |
| POST | `/webhook/evolution` | Recibe mensajes de WhatsApp |
| GET | `/leads` | Lista leads (filtros: category, status, date_from/to) |
| GET | `/leads/{id}` | Detalle de un lead con historial de mensajes |
| GET | `/leads/export` | Descarga CSV con todos los leads |
| POST | `/catalog/upload` | Sube catálogo (multipart/form-data, campo `file`) — API |
| GET | `/catalog` | Lista propiedades del catálogo activo — API |
| GET | `/catalog/uploads` | Historial de uploads — API |
| GET | `/test/hot-lead-email` | Prueba el envío de email con lead mock |
| GET | `/admin` | Panel visual de administración (requiere login) |
| GET | `/admin/login` | Página de login del panel |
| GET | `/docs` | Swagger UI (FastAPI automático) |

## Panel de administración (`/admin`)

Página web visual para que el cliente pueda subir catálogos sin conocimientos técnicos.

- **Login:** contraseña configurada en `ADMIN_PASSWORD` (env var). Default: `filtro2024`.  
  **Cambiar en EasyPanel antes de entregar al cliente.**
- **Seguridad:** cookie HMAC firmada, `httponly=True`, `secrets.compare_digest` (anti timing-attack), todo el contenido dinámico HTML-escaped.
- **Funciones:** ver stats del catálogo activo, subir archivo con drag & drop, ver historial de subidas, ver propiedades cargadas.
- **Archivo:** `app/routers/admin.py`

---

## Deploy en EasyPanel

- **Servicio:** `gabi-project` → `agente`
- **URL:** `https://gabi-project-agente.rr4srb.easypanel.host`
- **Branch:** `claude/real-estate-agent-mvp-5G0bO`
- **Dockerfile:** en raíz del repo
- **Puerto interno:** 8000 (HTTP, no HTTPS internamente)
- **Protocolo destino EasyPanel:** HTTP (no HTTPS)
- **"Webhook by Events"** en Evolution API: **DESACTIVADO** (para que todos los eventos lleguen a `/webhook/evolution` sin sufijo)

Para redesplegar: EasyPanel → Deploy (o push al branch activa redeploy automático si está configurado).

---

## Configuración de Evolution API

- Evolution API está en el mismo VPS que EasyPanel
- La instancia debe tener el webhook configurado a: `https://gabi-project-agente.rr4srb.easypanel.host/webhook/evolution`
- **"Webhook by Events"** debe estar **OFF**
- El número de WhatsApp del agente se configura con `AGENT_PHONE` (formato: `549264XXXXXXX`, sin `+`)

---

## Errores conocidos y sus soluciones

| Error | Causa | Solución |
|---|---|---|
| `limit: 0, model: gemini-2.0-flash` | Modelo no disponible en Argentina | Usar `gemini-2.5-flash-preview-04-17` con SDK `google-genai` |
| `404 on v1beta` | SDK `google-generativeai` viejo | Migrar a `google-genai>=1.0` |
| Health check 503 | Destino protocolo EasyPanel en HTTPS | Cambiar a HTTP, puerto 8000 |
| Webhook no responde | "Webhook by Events" activado en Evolution | Desactivarlo |
| Email no llega | Variables Gmail no guardadas en EasyPanel | Re-ingresar y hacer clic en Save |
| Gemini quota exceeded | 2 llamadas por mensaje en free tier | Patrón [DATOS] — 1 sola llamada |

---

## Archivos de datos y prueba

- `sample_catalog.csv` — 10 propiedades ficticias de San Juan, Argentina para demo
- `leads.db` — SQLite generado automáticamente al arrancar (no commitear)

---

## Branch de desarrollo

`claude/real-estate-agent-mvp-5G0bO`

Todos los cambios van a este branch. Para deployar, pushear a este branch.

---

## Tareas pendientes / próximas features

- [ ] Probar conversación WhatsApp end-to-end con `gemini-2.5-flash-preview-04-17` 
- [ ] Panel web de administración (actualmente solo API REST + `/docs`)
- [ ] Soporte para imágenes de propiedades en el catálogo
- [ ] Multi-tenant: configuración por cliente (múltiples inmobiliarias)
- [ ] Webhook de Evolution para confirmación de lectura (doble check azul)
- [ ] Rate limiting para evitar spam
