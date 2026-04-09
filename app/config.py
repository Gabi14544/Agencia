from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    anthropic_api_key: str
    evolution_api_url: str
    evolution_api_key: str
    evolution_instance: str
    agent_phone: str  # número del vendedor, ej: 5491112345678
    database_url: str = "sqlite:///./leads.db"
    agency_name: str = "Inmobiliaria"

    model_config = {"env_file": ".env", "env_file_encoding": "utf-8"}


settings = Settings()
