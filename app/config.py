from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    # AI — usar anthropic_api_key (Claude) o gemini_api_key (Gemini)
    anthropic_api_key: str = ""
    gemini_api_key: str = ""

    evolution_api_url: str
    evolution_api_key: str
    evolution_instance: str
    agent_phone: str  # número del vendedor, ej: 5491112345678
    database_url: str = "sqlite:////app/data/leads.db"
    agency_name: str = "Inmobiliaria"

    # Gmail SMTP
    gmail_sender: str = ""
    gmail_app_password: str = ""
    notification_email: str = ""

    # Admin panel
    admin_password: str = "filtro2024"  # CAMBIAR en producción via env var ADMIN_PASSWORD

    # Catálogo — máximo de propiedades que el agente muestra por mensaje
    catalog_context_limit: int = 50

    # Personalización por cliente
    agent_name: str = "Auris"  # nombre del asistente virtual
    agent_extra_instructions: str = ""  # instrucciones adicionales específicas del cliente

    model_config = {"env_file": ".env", "env_file_encoding": "utf-8"}


settings = Settings()
