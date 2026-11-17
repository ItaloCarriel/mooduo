"""Configuração lida de variáveis de ambiente (ver .env.example)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


def _bool(name: str, default: bool) -> bool:
    v = os.getenv(name)
    if v is None:
        return default
    return v.strip().lower() in {"1", "true", "yes", "sim", "on"}


@dataclass
class Settings:
    # Conexão administrativa (superusuário) — usada SÓ para criar o papel e o banco.
    admin_database_url: str = field(
        default_factory=lambda: os.getenv(
            "MOODUO_ADMIN_DATABASE_URL", "postgresql://postgres:postgres@localhost:5432/postgres"
        )
    )
    db_host: str = field(default_factory=lambda: os.getenv("MOODUO_DB_HOST", "localhost"))
    db_port: int = field(default_factory=lambda: int(os.getenv("MOODUO_DB_PORT", "5432")))
    db_name: str = field(default_factory=lambda: os.getenv("MOODUO_DB_NAME", "mooduo"))
    # Papel da aplicação: NOSUPERUSER NOBYPASSRLS (RLS vale de verdade para ele).
    db_user: str = field(default_factory=lambda: os.getenv("MOODUO_DB_USER", "mooduo_app"))
    db_password: str = field(default_factory=lambda: os.getenv("MOODUO_DB_PASSWORD", "mooduo_app"))
    secret_key: str = field(default_factory=lambda: os.getenv("MOODUO_SECRET_KEY", "dev-inseguro-troque"))
    node_name: str = field(default_factory=lambda: os.getenv("MOODUO_NODE_NAME", "Nó local de demonstração"))
    cloud_url: str = field(default_factory=lambda: os.getenv("MOODUO_CLOUD_URL", "http://localhost:8090"))
    relay_interval_seconds: int = field(
        default_factory=lambda: int(os.getenv("MOODUO_RELAY_INTERVAL_SECONDS", "0"))
    )
    # Agendador de ações programadas e regras por tempo (0 desliga). Roda dentro do servidor web.
    scheduler_interval_seconds: int = field(
        default_factory=lambda: int(os.getenv("MOODUO_SCHEDULER_INTERVAL_SECONDS", "30"))
    )
    seed_demo: bool = field(default_factory=lambda: _bool("MOODUO_SEED_DEMO", True))
    addons_path: Path = field(
        default_factory=lambda: Path(os.getenv("MOODUO_ADDONS_PATH", str(Path(__file__).parent / "addons")))
    )

    @property
    def app_dsn(self) -> str:
        return (
            f"host={self.db_host} port={self.db_port} dbname={self.db_name} "
            f"user={self.db_user} password={self.db_password}"
        )


settings = Settings()
