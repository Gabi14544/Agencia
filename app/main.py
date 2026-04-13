import logging

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from fastapi import FastAPI

from app.database.db import init_db
from app.routers import admin, catalog, leads, webhook

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)

app = FastAPI(
    title="El Filtro de Oro — Agente de Cualificación Inmobiliaria",
    description="MVP: Lead qualification agent for real estate agencies via WhatsApp",
    version="1.0.0",
)

app.include_router(webhook.router)
app.include_router(leads.router)
app.include_router(catalog.router)
app.include_router(admin.router)

scheduler = AsyncIOScheduler()


@app.on_event("startup")
async def startup():
    init_db()
    _start_scheduler()


@app.on_event("shutdown")
async def shutdown():
    if scheduler.running:
        scheduler.shutdown()


def _start_scheduler():
    from app.tasks.summaries import send_daily_summary, send_weekly_summary

    scheduler.add_job(send_daily_summary, "cron", hour=8, minute=0, id="daily_summary")
    scheduler.add_job(
        send_weekly_summary, "cron", day_of_week="mon", hour=8, minute=0, id="weekly_summary"
    )
    scheduler.start()


@app.get("/health")
def health():
    return {"status": "ok"}
