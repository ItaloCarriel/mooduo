"""Linha de comando: ``python -m mooduo {serve,migrate,seed,relay}``."""

from __future__ import annotations

import argparse
import logging
import sys

from . import db
from .config import settings


def migrate() -> list[str]:
    from .modules.installer import install_all

    db.bootstrap(settings)
    with db.connect(settings) as conn:
        order = install_all(conn, settings.addons_path)
        from .seed import ensure_node, seed

        ensure_node(conn)
        if settings.seed_demo:
            seed(conn)
    return order


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    p = argparse.ArgumentParser(prog="mooduo")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("serve", help="migra, popula e sobe o servidor web")
    s.add_argument("--host", default="0.0.0.0")
    s.add_argument("--port", type=int, default=8080)
    sub.add_parser("migrate", help="cria banco/papel e instala módulos")
    sub.add_parser("relay", help="envia um lote da outbox para a nuvem")
    sub.add_parser("dfe", help="busca na SEFAZ as NF-e/CT-e recebidas (empresas com certificado configurado)")
    a = p.parse_args(argv)
    if a.cmd == "migrate":
        print("ordem de instalação:", " → ".join(migrate()))
    elif a.cmd == "relay":
        from .modules.installer import import_models

        import_models(["mooduo_core", "mooduo_sync", "mooduo_settings", "mooduo_catalogo", "mooduo_clientes",
                        "mooduo_studio"])
        from .addons.mooduo_settings.models import sync_config
        from .addons.mooduo_sync.models import relay_once

        with db.connect(settings) as conn:
            cfg = sync_config(conn)  # Configurações › Sincronização (ou a instalação)
            print(relay_once(conn, cfg["cloud_url"], batch_size=cfg["lote"]))
    elif a.cmd == "dfe":
        from .modules.installer import import_models

        import_models(["mooduo_core", "mooduo_sync", "mooduo_settings", "mooduo_dfe"])
        from .addons.mooduo_dfe.servico import executar

        with db.connect(settings) as conn:
            resumos = executar(conn)
        print(chr(10).join(str(r) for r in resumos) or "nenhuma empresa com certificado configurado")
    elif a.cmd == "serve":
        import uvicorn

        migrate()
        uvicorn.run("mooduo.web.app:app", host=a.host, port=a.port, proxy_headers=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
