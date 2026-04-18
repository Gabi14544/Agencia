# CLAUDE.md — Auris

Contexto completo del proyecto para sesiones futuras.

---

## ¿Qué es este proyecto?

**Auris** (antes "El Filtro de Oro") — MVP de agente de IA para inmobiliarias.
Funciona como asistente virtual 24/7 en WhatsApp: califica leads de forma natural, les asigna un score y notifica al asesor humano cuando detecta un prospecto caliente.

**Usuario:** Gabi — dueño de una nueva agencia de IA (SSI). Quiere este producto como demo para vender a inmobiliarias clientes. Aún no tiene clientes, el sistema está desplegado como demo propio.

---

## Stack técnico

| Componente | Tecnología |
|---|---|
| Backend | Python 3.11 + FastAPI + Uvicorn |
| IA | Claude Haiku (`claude-haiku-4-5-20251001`) via SDK `anthropic` |
| WhatsApp | Evolution API (self-hosted en VPS via EasyPanel) |
| Base de datos | SQLite + SQLAlchemy 2.0 |
| Notificaciones email | Gmail SMTP (puerto 587, STARTTLS) con HTML estilizado |
| Scheduler | APScheduler (resúmenes diarios/semanales — desactivado, plan premium) |
| Deploy | EasyPanel (Docker en VPS con Ubuntu) |

---

## Estructura de archivos

```
agencia/
├── CLAUDE.md                          ← este archivo
├── Dockerfile
├── requirements.txt
├── sample_catalog.csv                 ← catálogo demo (San Juan, Argentina)
├── docs/
│   └── auris-informe.html             ← documento informativo para clientes
├── app/
│   ├── main.py                        ← FastAPI app + security headers middleware
│   ├── config.py                      ← Pydantic Settings (env vars)
│   ├── agent/
│   │   ├── conversation.py            ← orquestador principal
│   │   ├── prompts.py                 ← SYSTEM_PROMPT de Auris + formato [DATOS]
│   │   └── scorer.py                  ← algoritmo Hot/Warm/Cold
│   ├── integrations/
│   │   ├── claude.py                  ← cliente Anthropic SDK — importado en conversation.py como claude_client
│   │   ├── evolution.py               ← cliente Evolution API (send/notify)
│   │   ├── email_notifier.py          ← HTML email via Gmail SMTP (paleta Auris)
│   │   └── catalog_parser.py          ← parser universal CSV/XLSX/JSON/TXT
│   ├── models/
│   │   ├── lead.py                    ← modelos Lead + Message
│   │   └── property.py                ← modelos CatalogUpload + Property
│   ├── database/
│   │   └── db.py                      ← engine SQLite, SessionLocal, init_db()
│   ├── routers/
│   │   ├── webhook.py                 ← POST /webhook/evolution
│   │   ├── leads.py                   ← GET /leads, /leads/export, /leads/{id} (requieren X-Admin-Key)
│   │   ├── catalog.py                 ← POST /catalog/upload, GET /catalog
│   │   └── admin.py                   ← Panel CRM completo con dark/light toggle
│   └── tasks/
│       └── summaries.py               ← resúmenes diarios (warm) y semanales (cold)
```

---

## Variables de entorno requeridas

Configuradas en EasyPanel → Variables de entorno:

```env
ANTHROPIC_API_KEY=...                   # API key de Anthropic (Claude)
EVOLUTION_API_URL=http://...            # URL interna de Evolution en EasyPanel
EVOLUTION_API_KEY=...                   # apikey de la instancia Evolution
EVOLUTION_INSTANCE=...                  # nombre de la instancia (ej: agencia)
AGENT_PHONE=549264XXXXXXX              # número WhatsApp del vendedor (con código país)
DATABASE_URL=sqlite:///./leads.db
AGENCY_NAME=Inmobiliaria Demo
GMAIL_SENDER=...                        # cuenta Gmail remitente
GMAIL_APP_PASSWORD=...                  # App Password de Google (no la contraseña real)
NOTIFICATION_EMAIL=...                  # email del asesor que recibe alertas HOT
ADMIN_PASSWORD=filtro2024              # Contraseña del panel /admin Y API key de /leads — CAMBIAR por cliente
CATALOG_CONTEXT_LIMIT=50               # Máx. propiedades que el agente muestra (default 50)
```

---

## Cómo funciona el agente (flujo completo)

```
Usuario WhatsApp → Evolution API → POST /webhook/evolution
    → conversation.py (orquestador)
        → carga historial DB
        → _build_catalog_context() — busca propiedades activas filtradas por lead
          (límite configurable via CATALOG_CONTEXT_LIMIT, default 50)
        → claude.get_response(history, catalog_context)
            → Claude devuelve: texto conversacional + [DATOS]{json}[/DATOS]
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

Para evitar hacer 2 llamadas a Claude (costoso), el system prompt instruye al modelo a incluir al final de **cada respuesta** un bloque invisible:

```
[DATOS]{"name":null,"intent":"buy","property_type":"apartment",...}[/DATOS]
```

`claude.py::_parse_response()` extrae ese bloque con regex y devuelve:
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

La cualificación se considera completa cuando `intent`, `timeline` y al menos un valor de presupuesto están definidos.

---

## Catálogo de propiedades (adaptativo)

### Endpoints
- `POST /catalog/upload` — sube archivo (CSV/XLSX/JSON/TXT), reemplaza el catálogo activo **(requiere X-Admin-Key)**
- `GET /catalog` — lista todas las propiedades del catálogo activo (público)
- `GET /catalog/uploads` — historial de uploads

### Parser universal (`catalog_parser.py`)
Detecta columnas por keywords fuzzy. Ejemplos:
- `precio`, `price`, `valor`, `costo`, `importe` → campo `price`
- `tipo`, `type`, `propiedad`, `inmueble` → campo `property_type`
- `zona`, `barrio`, `ubicacion`, `direccion` → campo `zone`
- `m2`, `metros`, `superficie`, `area` → campo `size_m2`

Formatos soportados: **CSV, XLSX, XLS, JSON, TXT**.

### Integración con el agente
En cada mensaje, `conversation.py::_build_catalog_context()`:
1. Busca el catálogo activo
2. Filtra propiedades por tipo y presupuesto del lead (±20% de tolerancia)
3. Si no hay match, muestra todas las propiedades disponibles (hasta `CATALOG_CONTEXT_LIMIT`)
4. Numera cada propiedad `[1/N]…[N/N]` e incluye header `"Total de propiedades: N"`
5. Pasa el resultado como texto al system prompt de Claude

El prompt instruye a Claude a listar **todas** las propiedades del contexto sin omitir ninguna, usando el total como referencia. `max_tokens=2048` para evitar truncado silencioso.

---

## Panel de administración (`/admin`) — Auris CRM

Panel web visual completo con diseño **Auris dark/light theme**.

- **Login:** `ADMIN_PASSWORD` env var. Default: `filtro2024`. **Cambiar antes de entregar al cliente.**
- **Seguridad:** HMAC key `auris-admin-v1`, cookie `httponly=True`, `secure=True`, `samesite="strict"`, `secrets.compare_digest`.
- **Toggle dark/light:** botón ☀️/🌙 en header y login. Persiste en `localStorage` (`auris-theme`). Anti-FOUC con IIFE en `<head>`.
- **Logo:** SVG inline (embudo outline ▽ + "AURIS" + "BY SSI"), `stroke="currentColor"` adapta al tema.
- **Tipografía:** IBM Plex Sans (UI) + IBM Plex Mono (scores, IDs, timestamps).
- **Tabs:**
  - 📂 **Catálogo** — subir CSV/XLSX/JSON/TXT con drag & drop, historial, toggle disponibilidad por propiedad
  - 👥 **Leads CRM** — tabla filtrable (categoría/estado/búsqueda), detalle con chat completo, exportar CSV, editar datos, cambiar estado, eliminar
- **Archivo:** `app/routers/admin.py`

---

## Seguridad

### Medidas implementadas

| Área | Implementación |
|---|---|
| XSS en email | `html.escape()` en todos los campos de usuario en `email_notifier.py` |
| SMTP header injection | `_sanitize_header()` elimina `\r\n` de Subject y From |
| Path traversal | `os.path.basename()` en filename de uploads de catálogo |
| Cookie de sesión | `httponly=True`, `secure=True`, `samesite="strict"` |
| Teléfonos inválidos | Regex `^\d{7,15}$` en webhook; rechaza formatos no válidos |
| Logs de PII | `_mask_phone()` enmascara números en todos los logs |
| Error disclosure | Errores internos solo se loguean, nunca se devuelven al cliente |
| Security headers | Middleware global: `X-Frame-Options`, `X-Content-Type-Options`, `X-XSS-Protection`, `Referrer-Policy` |
| API de leads | Header `X-Admin-Key` requerido (mismo valor que `ADMIN_PASSWORD`) |
| Password por defecto | Warning en startup si se usa `filtro2024` |

### Autenticación de la API REST

Los siguientes endpoints requieren el header:

```
X-Admin-Key: <valor de ADMIN_PASSWORD>
```

| Endpoint | Motivo |
|---|---|
| `POST /catalog/upload` | Evita que terceros sobrescriban el catálogo |
| `GET /leads` | Contiene PII de clientes |
| `GET /leads/{id}` | Contiene PII + historial de conversación |
| `GET /leads/export` | CSV con todos los datos de clientes |
| `GET /test/hot-lead-email` | Operación administrativa |

`GET /catalog` y `GET /catalog/uploads` son públicos (solo exponen propiedades, sin PII).

En Swagger (`/docs`): clic en **Authorize** → ingresar el key.

### Pendiente (no implementado en MVP)
- CSRF tokens en formularios del panel admin
- Rate limiting en `/webhook/evolution`
- JWT con expiración real para sesiones admin

---

## Endpoints disponibles

| Método | Path | Auth | Descripción |
|---|---|---|---|
| GET | `/health` | — | Health check |
| POST | `/webhook/evolution` | — | Recibe mensajes de WhatsApp |
| GET | `/leads` | X-Admin-Key | Lista leads (filtros: category, status, date_from/to) |
| GET | `/leads/{id}` | X-Admin-Key | Detalle de un lead con historial de mensajes |
| GET | `/leads/export` | X-Admin-Key | Descarga CSV con todos los leads |
| GET | `/test/hot-lead-email` | X-Admin-Key | Prueba envío de email con lead mock |
| POST | `/catalog/upload` | X-Admin-Key | Sube catálogo (multipart/form-data, campo `file`) |
| GET | `/catalog` | — | Lista propiedades del catálogo activo |
| GET | `/catalog/uploads` | — | Historial de uploads |
| GET | `/admin` | Cookie sesión | Panel CRM (requiere login) |
| GET | `/admin/login` | — | Login del panel |
| GET | `/admin/leads` | Cookie sesión | CRM de leads |
| GET | `/admin/leads/{id}` | Cookie sesión | Detalle de lead |
| GET | `/informe` | — | Documento informativo Auris (HTML estilizado) |
| GET | `/docs` | — | Swagger UI |

---

## Deploy en EasyPanel

- **Servicio:** `gabi-project` → `agente`
- **URL:** `https://gabi-project-agente.rr4srb.easypanel.host`
- **Branch:** `main`
- **Dockerfile:** en raíz del repo
- **Puerto interno:** 8000 (HTTP)
- **Protocolo destino EasyPanel:** HTTP (no HTTPS)
- **"Webhook by Events"** en Evolution API: **DESACTIVADO**

Para redesplegar: push a `main` → EasyPanel redeploy automático. Si no se activa, hacer clic en **Implementar** manualmente.

---

## Configuración de Evolution API

- Evolution API en el mismo VPS que EasyPanel
- Webhook: `https://gabi-project-agente.rr4srb.easypanel.host/webhook/evolution`
- **"Webhook by Events"** debe estar **OFF**
- `AGENT_PHONE` formato: `549264XXXXXXX` (sin `+`)

---

## Errores conocidos y sus soluciones

| Error | Causa | Solución |
|---|---|---|
| Agente muestra solo 6 propiedades | Límite hardcodeado en `_build_catalog_context` | Corregido: ahora usa `CATALOG_CONTEXT_LIMIT` (default 50) |
| Agente omite propiedades del catálogo | Claude filtraba por relevancia + `max_tokens` bajo | Corregido: propiedades numeradas, regla en prompt, `max_tokens=2048` |
| Agente se llama "Jarvis" | Nombre viejo en `prompts.py` | Corregido: ahora dice "Auris" |
| Scorer marcaba HOT con score 6 | Umbrales incorrectos en `scorer.py` | Corregido: HOT≥8, WARM≥5, COLD<5 |
| Health check 503 | Destino protocolo EasyPanel en HTTPS | Cambiar a HTTP, puerto 8000 |
| Webhook no responde | "Webhook by Events" activado en Evolution | Desactivarlo |
| Email no llega | Variables Gmail no guardadas en EasyPanel | Re-ingresar y hacer clic en Save |
| Sesión admin inválida tras deploy | Cookie con `secure=True` requiere HTTPS | Acceder via URL HTTPS de EasyPanel, no HTTP local |
| GET /leads o POST /catalog/upload devuelve 401 | Falta header X-Admin-Key | Agregar header con valor de ADMIN_PASSWORD |
| EasyPanel no redeploya tras push | Auto-deploy no se activó | Hacer clic en **Implementar** manualmente en el panel |

---

## Base de datos

SQLite — archivo `leads.db` generado automáticamente al arrancar (no commitear).

| Tabla | Contenido |
|---|---|
| `leads` | Un registro por número de WhatsApp |
| `messages` | Historial completo de conversaciones |
| `properties` | Propiedades del catálogo activo |
| `catalog_uploads` | Metadatos de archivos subidos |

Para migrar a PostgreSQL en el futuro: cambiar solo `DATABASE_URL` en EasyPanel.

---

## Archivos de datos y prueba

- `sample_catalog.csv` — 10 propiedades ficticias de San Juan, Argentina para demo
- `leads.db` — SQLite generado automáticamente al arrancar (**no commitear**)

---

## Branch de desarrollo

`main` — branch de producción, EasyPanel deploya automáticamente al pushear.

Para cambios futuros: crear un branch de feature → PR → merge a `main` → EasyPanel redeploya.

---

## Resúmenes automáticos (feature desactivada — plan premium)

El código existe y está listo en `app/tasks/summaries.py` pero **el scheduler NO está activo** a propósito. Se ofrece como feature de plan superior.

- `send_daily_summary()` — busca leads WARM de las últimas 24h y los manda por WhatsApp al asesor (`AGENT_PHONE`). Correr todos los días a las 8:00 AM.
- `send_weekly_summary()` — busca leads COLD de los últimos 7 días y los manda por WhatsApp. Correr los lunes a las 8:00 AM.

**Para activar:** agregar APScheduler en el `startup` de `main.py` con cron `hour=8` para daily y `day_of_week=mon, hour=8` para weekly. El código de las funciones no necesita cambios.

**No activar** sin autorización del cliente — es una feature de diferenciación comercial.

---

## Tareas pendientes / próximas features

- [ ] Activar resúmenes automáticos (plan premium) — código listo en `summaries.py`
- [ ] CSRF tokens en formularios del panel admin
- [ ] Rate limiting en `/webhook/evolution` para evitar spam/DoS
- [ ] Soporte para imágenes de propiedades en el catálogo
- [ ] Multi-tenant: configuración por cliente (múltiples inmobiliarias)
- [ ] Webhook de Evolution para confirmación de lectura (doble check azul)
