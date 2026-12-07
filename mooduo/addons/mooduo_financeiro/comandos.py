"""Comandos ``python -m mooduo contabil <acao> --empresa <id>`` (plano contábil, seção 5.1, regra 5).

Cada ação abre só a empresa pedida. Sem ``--aplicar`` nada é gravado: o resultado sai em
``var/contabil/<acao>-<empresa>-<data>.json``. Nunca roda na subida do sistema.
"""

from __future__ import annotations

import sys
import uuid


def _carregar_modelos(conn) -> None:
    from mooduo.modules.installer import import_models, instalados
    from mooduo.modules.manifest import load_manifests, resolve_order
    from mooduo.config import settings

    manifests = load_manifests(settings.addons_path)
    import_models(resolve_order(manifests, sorted(m for m in instalados(conn) if m in manifests)))


def executar(a) -> int:
    from mooduo import db
    from mooduo.config import settings

    try:
        cid = uuid.UUID(a.empresa)
    except ValueError:
        print("--empresa inválido: use o id (uuid) da empresa", file=sys.stderr)
        return 2
    if a.aplicar and a.acao in SO_LEITURA:
        print(f"{a.acao} é só leitura: não aceita --aplicar", file=sys.stderr)
        return 2
    if a.aplicar and not a.por:
        print("--aplicar exige --por <usuário que autorizou>", file=sys.stderr)
        return 2
    with db.connect(settings) as conn:
        _carregar_modelos(conn)
        if not conn.execute("SELECT 1 FROM core_company WHERE id = %s", (cid,)).fetchone():
            print(f"empresa {cid} não encontrada", file=sys.stderr)
            return 2
        acao = ACOES.get(a.acao)
        if acao is None:
            print(f"ação desconhecida: {a.acao}", file=sys.stderr)
            return 2
        with db.env_transaction(conn, user_id=None, company_id=cid, company_ids=[cid]) as env:
            doc = acao(env, cid, a)
        from .diagnostico import gravar

        caminho = gravar(doc, a.saida, a.acao)
    print(f"{a.acao}: {'gravado' if a.aplicar else 'simulação, nada gravado'} · {caminho}")
    return 0


def _diagnostico(env, cid, a) -> dict:
    from .diagnostico import diagnosticar

    return diagnosticar(env, cid)


ACOES = {"diagnostico": _diagnostico}
SO_LEITURA = {"diagnostico"}


def registrar(sub) -> None:
    c = sub.add_parser("contabil", help="comandos do plano contábil por empresa (sem --aplicar só simula)")
    c.add_argument("acao", choices=sorted(ACOES))
    c.add_argument("--empresa", required=True, help="id (uuid) da empresa")
    c.add_argument("--aplicar", action="store_true", help="grava (sem isto só simula)")
    c.add_argument("--por", help="quem autorizou a aplicação (obrigatório com --aplicar)")
    c.add_argument("--saida", default="var/contabil", help="pasta do JSON (padrão var/contabil)")
