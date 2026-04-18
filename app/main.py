import logging
import os

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse
from starlette.middleware.base import BaseHTTPMiddleware

from app.config import settings
from app.database.db import init_db
from app.routers import admin, catalog, leads, webhook

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)

logger = logging.getLogger(__name__)

app = FastAPI(
    title="Auris — Agente de Cualificación Inmobiliaria",
    description="MVP: Lead qualification agent for real estate agencies via WhatsApp",
    version="1.0.0",
)


class _SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-XSS-Protection", "1; mode=block")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        return response


app.add_middleware(_SecurityHeadersMiddleware)

app.include_router(webhook.router)
app.include_router(leads.router)
app.include_router(catalog.router)
app.include_router(admin.router)


@app.on_event("startup")
async def startup():
    init_db()
    _seed_sample_catalog()
    if settings.admin_password == "filtro2024":
        logger.warning(
            "SEGURIDAD: Se está usando la contraseña de admin por defecto. "
            "Establecé ADMIN_PASSWORD en las variables de entorno antes de usar en producción."
        )


def _seed_sample_catalog() -> None:
    """Auto-load sample_catalog.csv on first boot if no active catalog exists."""
    from app.database.db import SessionLocal
    from app.integrations.catalog_parser import parse_catalog
    from app.models.property import CatalogUpload, Property

    db = SessionLocal()
    try:
        if db.query(CatalogUpload).filter(CatalogUpload.is_active == True).first():
            return  # catalog already loaded

        sample_path = os.path.join(os.path.dirname(__file__), "..", "sample_catalog.csv")
        if not os.path.exists(sample_path):
            logger.warning("sample_catalog.csv not found — skipping auto-seed")
            return

        with open(sample_path, "rb") as f:
            content = f.read()

        file_format, properties = parse_catalog("sample_catalog.csv", content)
        if not properties:
            logger.warning("sample_catalog.csv parsed 0 properties — skipping auto-seed")
            return

        upload = CatalogUpload(
            filename="sample_catalog.csv (demo)",
            file_format=file_format,
            total_properties=len(properties),
            is_active=True,
        )
        db.add(upload)
        db.commit()
        db.refresh(upload)

        for prop_data in properties:
            raw = prop_data.pop("raw_data", None)
            prop = Property(catalog_id=upload.id, raw_data=raw, **prop_data)
            db.add(prop)
        db.commit()

        logger.info("Auto-seeded demo catalog: %d properties loaded", len(properties))
    except Exception as exc:
        logger.error("Failed to auto-seed catalog: %s", exc)
    finally:
        db.close()


@app.on_event("shutdown")
async def shutdown():
    pass  # no scheduler running


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/informe", response_class=HTMLResponse, include_in_schema=False)
def informe():
    path = os.path.join(os.path.dirname(__file__), "..", "docs", "auris-informe.html")
    with open(path, "r", encoding="utf-8") as f:
        return HTMLResponse(content=f.read())
