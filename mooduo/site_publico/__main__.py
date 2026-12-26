"""Linha de comando do site público.

    python -m mooduo.site_publico publicar --empresa <uuid> --url-base https://mooduo.com.br --por "Nome"
    python -m mooduo.site_publico servir --host 0.0.0.0 --port 8080

``publicar`` roda na base central, para a empresa informada; ``servir`` só lê a pasta da publicação atual.
"""

from __future__ import annotations

import argparse
import os
import pathlib
import sys
import uuid


def _publicar(args) -> int:
    from mooduo import db
    from mooduo.addons.mooduo_institucional import servico
    from mooduo.addons.mooduo_institucional.models import InstErro

    diretorio = pathlib.Path(args.dir or os.environ.get("MOODUO_SITE_SNAPSHOT_DIR", "/app/data/site"))
    cid = str(args.empresa)
    try:
        with db.pooled_env(user_id=None, company_id=cid, company_ids=[cid]) as env:
            numero = servico.publicar(env, diretorio=diretorio, url_base=args.url_base, criado_por=args.por)
    except InstErro as e:
        print(e, file=sys.stderr)
        return 1
    print(f"Publicação {numero} em {diretorio / str(numero)}")
    return 0


def _servir(args) -> int:
    import uvicorn

    uvicorn.run("mooduo.site_publico.app:app", host=args.host, port=args.port, proxy_headers=True)
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="mooduo.site_publico")
    sub = p.add_subparsers(dest="comando", required=True)
    pub = sub.add_parser("publicar", help="publica o snapshot da empresa (base central)")
    pub.add_argument("--empresa", required=True, type=uuid.UUID, help="id da empresa na base central")
    pub.add_argument("--url-base", required=True, help="endereço público do site, ex.: https://mooduo.com.br")
    pub.add_argument("--por", default=None, help="quem publicou (nome)")
    pub.add_argument("--dir", default=None, help="pasta do snapshot (padrão: MOODUO_SITE_SNAPSHOT_DIR)")
    pub.set_defaults(func=_publicar)
    srv = sub.add_parser("servir", help="serve a publicação atual")
    srv.add_argument("--host", default="0.0.0.0")
    srv.add_argument("--port", type=int, default=8080)
    srv.set_defaults(func=_servir)
    args = p.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
