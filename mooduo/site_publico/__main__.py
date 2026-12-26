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


def _exportar_layout_cloud(args) -> int:
    from mooduo import db
    from mooduo.addons.mooduo_institucional import servico
    from mooduo.site_publico import cloud_layout

    try:
        with db.pooled_env(user_id=None, company_id=str(args.empresa), company_ids=[str(args.empresa)]) as env:
            if servico.pendencias_para_publicar(env):
                raise ValueError("Layout não atende as condições de publicação.")
            dados = servico.carregar(env)
            dados.dados["trial_cta"] = os.environ.get("MOODUO_SITE_TRIAL_PUBLIC_CTA") == "1"
            digest = cloud_layout.exportar(dados, args.layout)
    except (OSError, ValueError):
        print("Não foi possível exportar um layout aprovado.", file=sys.stderr)
        return 1
    print("SHA256 do layout:", digest)
    return 0


def _publicar_cloud(args) -> int:
    from mooduo.site_publico import cloud_conteudo, cloud_layout, cloud_publicador

    try:
        dados = cloud_layout.carregar(args.layout, args.layout_sha256)
        numero = cloud_publicador.publicar_cloud(dados, pathlib.Path(args.dir))
    except (cloud_conteudo.CloudSiteErro, OSError, ValueError, TypeError, KeyError):
        print("Publicação Cloud não alterada. Confira layout, conexão e revisão publicada.", file=sys.stderr)
        return 1
    print("Publicação Cloud vigente:", numero)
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
    exp = sub.add_parser("exportar-layout-cloud", help="exporta somente layout editorial aprovado (base central)")
    exp.add_argument("--empresa", required=True, type=uuid.UUID)
    exp.add_argument("--layout", required=True, help="arquivo privado absoluto novo")
    exp.set_defaults(func=_exportar_layout_cloud)
    cp = sub.add_parser("publicar-cloud", help="atualiza snapshot de conteúdo Cloud sem banco")
    cp.add_argument("--layout", required=True)
    cp.add_argument("--layout-sha256", required=True)
    cp.add_argument("--dir", required=True, help="volume exclusivo do site Cloud já criado")
    cp.set_defaults(func=_publicar_cloud)
    srv = sub.add_parser("servir", help="serve a publicação atual")
    srv.add_argument("--host", default="0.0.0.0")
    srv.add_argument("--port", type=int, default=8080)
    srv.set_defaults(func=_servir)
    args = p.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
