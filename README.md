# El Filtro de Oro — Agente de Cualificación Inmobiliaria

MVP de agente IA para inmobiliarias. Responde en WhatsApp 24/7, cualifica leads de forma conversacional y notifica al vendedor solo cuando el prospecto es caliente.

**Stack:** Python · FastAPI · Claude API · Evolution API · SQLite

---

## Flujo

```
WhatsApp del prospecto → Evolution API → /webhook/evolution → Jarvis (Claude) → scoring → notificación al vendedor
```

**Scoring Hot/Warm/Cold:**
| Puntos | Categoría | Acción |
|--------|-----------|--------|
| 8-10   | HOT       | Notificación inmediata al vendedor |
| 5-7    | WARM      | Resumen diario (8 AM) |
| 1-4    | COLD      | Resumen semanal (lunes 8 AM) |

---

## Instalación

```bash
# 1. Clonar y entrar al proyecto
git clone <repo> && cd Agencia

# 2. Crear entorno virtual
python -m venv .venv && source .venv/bin/activate

# 3. Instalar dependencias
pip install -r requirements.txt

# 4. Configurar variables de entorno
cp .env.example .env
# Editar .env con tus claves

# 5. Levantar el servidor
uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

---

## Configuración de Evolution API

En tu instancia de Evolution API, configura el webhook apuntando a:

```
https://TU_DOMINIO/webhook/evolution
```

Eventos a escuchar: `messages.upsert`

---

## Endpoints

| Método | Ruta | Descripcion |
|--------|------|-------------|
| POST | `/webhook/evolution` | Recibe mensajes de WhatsApp |
| GET  | `/leads` | Lista leads (filtros: `category`, `status`, `date_from`, `date_to`) |
| GET  | `/leads/{id}` | Detalle del lead con historial de conversacion |
| GET  | `/leads/export` | Descarga CSV de todos los leads |
| GET  | `/health` | Health check |

### Ejemplo: exportar leads HOT

```bash
curl http://localhost:8000/leads/export?category=hot --output leads_hot.csv
```

---

## Probar localmente

```bash
# Simular un mensaje entrante de WhatsApp
curl -X POST http://localhost:8000/webhook/evolution \
  -H "Content-Type: application/json" \
  -d '{
    "event": "messages.upsert",
    "data": {
      "key": {
        "fromMe": false,
        "remoteJid": "5491112345678@s.whatsapp.net"
      },
      "message": {
        "conversation": "Hola, estoy buscando un departamento para comprar"
      }
    }
  }'
```

---

## Variables de entorno

Ver `.env.example` para la lista completa.
