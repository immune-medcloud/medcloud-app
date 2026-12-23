"""Configuración 12-factor: todo llega por variables de entorno.

Así la misma imagen corre en AKS (ConfigMap + Secret / Key Vault CSI)
y en ECS (environment + secrets de Secrets Manager) sin recompilar.
"""
import os
from functools import lru_cache
from urllib.parse import quote_plus


class Settings:
    def __init__(self) -> None:
        self.app_name = os.getenv("APP_NAME", "medcloud-api")
        self.app_version = os.getenv("APP_VERSION", "0.1.0")
        # Para demostrar el failover: qué nube/región está sirviendo
        self.cloud_provider = os.getenv("CLOUD_PROVIDER", "local")
        self.cloud_region = os.getenv("CLOUD_REGION", "local")
        self.log_level = os.getenv("LOG_LEVEL", "INFO")
        self.cors_origins = [
            o.strip() for o in os.getenv("CORS_ORIGINS", "").split(",") if o.strip()
        ]
        self.seed_data = os.getenv("SEED_DATA", "true").lower() == "true"
        self.database_url = self._build_database_url()

    @staticmethod
    def _build_database_url() -> str:
        # Opción 1: URL completa (cómoda en local)
        url = os.getenv("DATABASE_URL")
        if url:
            return url
        # Opción 2: piezas separadas (lo habitual con secretos gestionados:
        # Key Vault / Secrets Manager inyectan DB_PASSWORD por separado)
        host = os.getenv("DB_HOST")
        if not host:
            return "sqlite:///./medcloud.db"
        user = os.getenv("DB_USER", "medcloud")
        password = quote_plus(os.getenv("DB_PASSWORD", ""))
        port = os.getenv("DB_PORT", "5432")
        name = os.getenv("DB_NAME", "medcloud")
        sslmode = os.getenv("DB_SSLMODE", "require")
        return (
            f"postgresql+psycopg://{user}:{password}@{host}:{port}/{name}"
            f"?sslmode={sslmode}"
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()
