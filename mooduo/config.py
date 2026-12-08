"""Configuração lida de variáveis de ambiente (ver .env.example)."""

from __future__ import annotations

import logging
import os
import secrets
from dataclasses import dataclass, field
from pathlib import Path

log = logging.getLogger("mooduo.config")

# Valores de exemplo que já circularam no repositório (.env.example, docker-compose e o padrão antigo daqui).
# Não servem de segredo: qualquer um que leu o repositório conhece.
CHAVES_DE_EXEMPLO = frozenset({"dev-inseguro-troque", "troque-esta-chave-em-producao"})
AMBIENTES_PRODUCAO = frozenset({"producao", "produção", "production", "prod"})


def _diretorio_de_dados() -> Path:
    """Onde o nó guarda o que precisa sobreviver a um restart: ``MOODUO_DATA_DIR``, ``/app/data`` (volume do
    Docker) ou ``~/.mooduo``."""
    if os.getenv("MOODUO_DATA_DIR"):
        return Path(os.environ["MOODUO_DATA_DIR"])
    if Path("/app/data").is_dir():
        return Path("/app/data")
    return Path.home() / ".mooduo"


def em_producao() -> bool:
    return os.getenv("MOODUO_AMBIENTE", "desenvolvimento").strip().lower() in AMBIENTES_PRODUCAO


MENSAGEM_TRAVA_FISCAL = ("Ambiente fiscal travado em homologação pela instalação (MOODUO_AMBIENTE_FISCAL=homologacao): "
                         "nada é emitido nem consultado em produção.")


def ambiente_fiscal_travado() -> bool:
    """``MOODUO_AMBIENTE_FISCAL=homologacao``: a instalação (demonstração, testes) nunca fala com a SEFAZ/ADN de
    produção, seja qual for o que estiver gravado no banco ou na empresa. Vazio = sem trava (comportamento de sempre).
    Qualquer outro valor é erro de configuração: o servidor não sobe (``Settings`` lê na partida)."""
    v = os.getenv("MOODUO_AMBIENTE_FISCAL", "").strip().lower().replace("ç", "c").replace("ã", "a")
    if not v:
        return False
    if v == "homologacao":
        return True
    raise RuntimeError(f"MOODUO_AMBIENTE_FISCAL={v!r} não é válida: deixe vazia ou use homologacao.")


def resolver_chave_secreta() -> str:
    """Chave que assina o cookie de sessão e cifra a senha do certificado (mooduo_dfe/cripto.py).

    * ``MOODUO_SECRET_KEY`` definida com um valor próprio: é ela.
    * Valor de exemplo do repositório: em produção (``MOODUO_AMBIENTE=producao``) o servidor não sobe; fora dela
      continua valendo, com aviso no log, porque trocar a chave desloga todo mundo e obriga a informar de novo
      a senha do certificado guardada.
    * Vazia: em produção o servidor não sobe; fora dela, gera uma chave forte uma vez e guarda em
      ``<diretório de dados>/secret_key`` (lida de novo nos próximos starts).
    """
    valor = (os.getenv("MOODUO_SECRET_KEY") or "").strip()
    if valor and valor not in CHAVES_DE_EXEMPLO:
        return valor
    if em_producao():
        raise RuntimeError(
            "MOODUO_SECRET_KEY " + ("está com o valor de exemplo" if valor else "não foi definida")
            + " e MOODUO_AMBIENTE=producao. Gere uma com: python -c \"import secrets; print(secrets.token_urlsafe(48))\""
            " e ponha no .env.")
    if valor:
        log.warning("MOODUO_SECRET_KEY está com o valor de exemplo do repositório. Troque no .env antes de usar em "
                    "produção (a senha do certificado guardada precisará ser informada de novo).")
        return valor
    arquivo = _diretorio_de_dados() / "secret_key"
    try:
        guardada = arquivo.read_text(encoding="utf-8").strip()
        if guardada:
            return guardada
    except OSError:
        pass
    nova = secrets.token_urlsafe(48)
    try:
        arquivo.parent.mkdir(parents=True, exist_ok=True)
        arquivo.write_text(nova + "\n", encoding="utf-8")
        arquivo.chmod(0o600)
        log.warning("MOODUO_SECRET_KEY não definida: gerei uma chave e guardei em %s. Para fixar, ponha-a no .env.",
                    arquivo)
    except OSError as exc:
        log.warning("MOODUO_SECRET_KEY não definida e não consegui guardar a chave gerada em %s (%s): ela vale só "
                    "até o próximo restart.", arquivo, exc)
    return nova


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
    secret_key: str = field(default_factory=resolver_chave_secreta)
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
    # Trava de homologação da instalação (valida o valor já na partida; a regra lê ambiente_fiscal_travado())
    ambiente_fiscal_travado: bool = field(default_factory=ambiente_fiscal_travado)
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
