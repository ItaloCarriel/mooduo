"""Linha de comando: ``python -m mooduo {serve,migrate,relay,logs,contabil}``.

Erros recentes (no Docker)::

    docker compose exec app python -m mooduo logs --since 6h            # texto
    docker compose exec app python -m mooduo logs --since 6h --json     # JSON
    docker compose exec app python -m mooduo logs --since 2026-11-17T08:00 --json --arquivos
"""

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
        from .addons.mooduo_studio.regras_contas import garantir as garantir_contas_cliente

        garantir_contas_cliente(conn)
        from .addons.mooduo_studio.regras_conta_bancaria import garantir as garantir_contas_bancarias

        garantir_contas_bancarias(conn)
        if settings.seed_demo:
            seed(conn)
        from .addons.mooduo_clientes.localidades import garantir as garantir_localidades

        garantir_localidades(conn)
        from .addons.mooduo_clientes.aliquotas_estado import garantir as garantir_aliquotas

        garantir_aliquotas(conn)
        from .addons.mooduo_catalogo.fiscal_dados import garantir as garantir_fiscal

        garantir_fiscal(conn)
        from .addons.mooduo_fatura.sincronizacao import garantir as garantir_sincronizacao_financeiro

        garantir_sincronizacao_financeiro(conn)
        from .segredos import garantir as garantir_segredos

        garantir_segredos(conn)       # limpa segredos do outbox/inbox do nó (eventos antigos; só contagens no log)
    return order


def logs_cmd(a) -> int:
    import json

    from .applog import file_entries, format_text, parse_since, pending_summary, recent_errors

    try:
        since = parse_since("tudo" if getattr(a, "pendentes", False) else a.since)
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 2
    errs: list = []
    pendentes: dict | None = None
    db_error = None
    try:
        with db.connect(settings) as conn:
            situacao = None if (a.todas or a.situacao == "todas") else a.situacao   # padrão: só as novas (pendentes)
            errs = recent_errors(conn, since, situacao=situacao, nivel=a.nivel, origem=a.origem,
                                 limit=a.limite)
            pendentes = pending_summary(conn, since)
    except Exception as exc:  # noqa: BLE001 — banco fora do ar: ainda dá para ler os arquivos
        db_error = f"{type(exc).__name__}: {exc}"
    lines = file_entries(since, min_level=a.nivel_arquivo) if (a.arquivos or db_error) else []
    if a.json:
        out = {"desde": since.isoformat(timespec="seconds"), "erros": errs}
        if pendentes is not None:
            out["pendentes"] = pendentes
        if a.arquivos or db_error:
            out["linhas"] = lines
        if db_error:
            out["erro_banco"] = db_error
        print(json.dumps(out, ensure_ascii=False, indent=2, default=str))
    else:
        if db_error:
            print(f"(banco indisponível: {db_error}; mostrando só os arquivos)")
        print(f"desde {since.isoformat(timespec='seconds')}")
        if pendentes and pendentes["novas_fora_da_janela"]:
            print(f"atenção: {pendentes['novas_total']} erro(s) novo(s) pendente(s) no total; "
                  f"{pendentes['novas_fora_da_janela']} fora desta janela (use --pendentes para ver todos)")
        print(format_text(errs, lines))
    return 0


def apurar_cmd(a) -> int:
    """Apura o mês em todas as empresas deste nó (idempotente: rodar de novo não duplica)."""
    from .addons.mooduo_sync.models import node_company_ids
    from .modules.installer import import_models

    try:
        ano, mes = (int(x) for x in a.mes.split("-"))
    except ValueError:
        print("--mes inválido: use AAAA-MM, ex.: 2026-11", file=sys.stderr)
        return 2
    with db.connect(settings) as conn:
        from .modules.installer import instalados

        from .modules.manifest import load_manifests, resolve_order

        # na ordem de dependência: o catálogo estende core.produto, que precisa estar registrado antes
        manifests = load_manifests(settings.addons_path)
        import_models(resolve_order(manifests, sorted(m for m in instalados(conn) if m in manifests)))
        from .addons.mooduo_financeiro.apuracao import apurar_mes

        for cid in node_company_ids(conn):
            with db.env_transaction(conn, user_id=None, company_id=cid, company_ids=[cid]) as env:
                for r in apurar_mes(env, ano, mes, das_real=a.das_real):
                    if r["compensado"] or r["guia"]:
                        print(f"{cid} {r['imposto']}: compensado {r['compensado']} · guia {r['guia']}")
    return 0


def modulos_segmento_cmd(a) -> int:
    from .addons.mooduo_core import segmentos as S

    with db.connect(settings) as conn:
        planos = S.backfill(conn, aplicar=a.aplicar)
    for pl in planos:
        if pl["ja_configurada"]:
            print(f"{pl['empresa']}: já configurada (ramo {pl['ramo']}), nada muda")
            continue
        print(f"{pl['empresa']}: ramo {pl['ramo']} · liga {S.rotulos(pl['ligar']) or '-'}"
              f" · mantém por uso {S.rotulos(pl['por_uso']) or '-'} · desliga {S.rotulos(pl['desligar']) or '-'}")
    print("gravado" if a.aplicar else "só o plano: rode com --aplicar para gravar")
    return 0


def desativar_demo_cmd(a) -> int:
    """Produção: desativa ana, bruno e carla que ainda entram com a senha pública do repositório (nunca apaga)."""
    from .config import em_producao
    from .security import verify_password
    from .seed import LOGINS_DEMO, SENHA_PUBLICA_ANTIGA, desativar_usuarios_demo_com_senha_publica

    if not em_producao():
        print("MOODUO_AMBIENTE nao e producao: nada a fazer (no desenvolvimento local a senha de demonstracao e a esperada).")
        return 0
    if not a.aplicar:
        with db.connect(settings) as conn:
            linhas = conn.execute("SELECT login, password_hash, ativo FROM core_user WHERE login = ANY(%s) ORDER BY login",
                                  (list(LOGINS_DEMO),)).fetchall()
        for login, ph, ativo in linhas:
            publica = bool(ph and verify_password(SENHA_PUBLICA_ANTIGA, ph))
            alvo = " -> seria desativado" if publica and ativo else ""
            print(login + ": " + ("ativo" if ativo else "inativo") + "; senha publica: " + ("sim" if publica else "nao") + alvo)
        print("so o plano: rode com --aplicar para desativar")
        return 0
    with db.connect(settings) as conn:
        feitos = desativar_usuarios_demo_com_senha_publica(conn)
    print("desativados: " + (", ".join(feitos) if feitos else "nenhum"))
    return 0


def reset_2fa_cmd(a) -> int:
    """Quem perdeu o celular e os códigos de recuperação volta a entrar só com a senha (e ativa de novo)."""
    with db.connect(settings) as conn:
        r = conn.execute("SELECT id FROM core_user WHERE login=%s", (a.login.strip().lower(),)).fetchone()
        if not r:
            print(f"usuário {a.login!r} não existe")
            return 1
        conn.execute("DELETE FROM core_user_2fa_recuperacao WHERE user_id=%s", (r[0],))
        n = conn.execute("DELETE FROM core_user_2fa WHERE user_id=%s", (r[0],)).rowcount
        conn.commit()
    print("verificação em duas etapas desativada" if n else "o usuário não tinha verificação em duas etapas")
    return 0


def no_codigo_cmd(a) -> int:
    """Mostra ou redefine o código de numeração deste nó (Etapa 11a). Só redefine se nenhum lançamento
    confirmado usa o código de agora: o número já emitido não muda."""
    import re

    novo = None
    with db.connect(settings) as conn:
        with conn.transaction():
            conn.execute("SELECT set_config('mooduo.allowed_company_ids', coalesce((SELECT '{' || "
                         "string_agg(id::text, ',') || '}' FROM core_company), '{}'), true)")
            node_id, atual = conn.execute(
                "SELECT id, codigo_numeracao FROM core_node ORDER BY criado_em LIMIT 1").fetchone()
            if not a.definir:
                print(atual or "(sem código)")
                return 0
            novo = a.definir.strip().upper()
            if not re.fullmatch(r"[A-Z2-7]{4}", novo):
                print("código inválido: 4 caracteres de A a Z ou de 2 a 7 (base32), ex.: K7QM")
                return 2
            if atual and conn.execute("SELECT to_regclass('fin_movimento')").fetchone()[0] is not None:
                usado = conn.execute(
                    "SELECT 1 FROM fin_movimento WHERE estado <> 'rascunho' AND nome LIKE %s LIMIT 1",
                    (f"%/{atual}/%",)).fetchone()
                if usado:
                    print(f"o código {atual} já está em lançamento confirmado: não pode ser trocado")
                    return 1
            conn.execute("UPDATE core_node SET codigo_numeracao=%s WHERE id=%s", (novo, node_id))
    db.esquecer_codigo_numeracao()
    print(f"código de numeração deste nó: {novo}")
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="mooduo")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("serve", help="migra, popula e sobe o servidor web")
    s.add_argument("--host", default="0.0.0.0")
    s.add_argument("--port", type=int, default=8080)
    sub.add_parser("migrate", help="cria banco/papel e instala módulos")
    sub.add_parser("relay", help="envia um lote da outbox para a nuvem")
    sub.add_parser("cron", help="roda as ações programadas vencidas e as regras de automação por tempo")
    sub.add_parser("dfe", help="busca na SEFAZ as NF-e/CT-e recebidas (empresas com certificado configurado)")
    ap = sub.add_parser("apurar-impostos", help="apuração mensal: compensa créditos e gera as guias de imposto a pagar")
    ap.add_argument("--mes", required=True, help="competência AAAA-MM, ex.: 2026-11")
    ap.add_argument("--das-real", default=None, help="Simples: valor do DAS calculado no PGDAS, para acertar o estimado")
    dd = sub.add_parser("desativar-demo-senha-publica",
                        help="producao: desativa ana, bruno e carla que ainda usam a senha publica do repositorio")
    dd.add_argument("--aplicar", action="store_true", help="grava (sem isto so mostra quem seria desativado)")
    r2 = sub.add_parser("reset-2fa", help="desativa a verificação em duas etapas de um usuário (perdeu o celular e os códigos)")
    r2.add_argument("login", help="login do usuário")
    ms = sub.add_parser("modulos-segmento", help="liga os módulos de cada empresa pelo ramo dela (backfill), sem desligar o que tem dados")
    ms.add_argument("--aplicar", action="store_true", help="grava (sem isto só mostra o plano)")
    from .addons.mooduo_financeiro.comandos import registrar as registrar_contabil

    registrar_contabil(sub)
    no = sub.add_parser("no", help="este computador (nó): código de numeração dos lançamentos")
    no.add_argument("acao", choices=["codigo"])
    no.add_argument("--definir", help="novo código (4 caracteres A-Z/2-7); só antes do primeiro lançamento com o atual")
    lg = sub.add_parser("logs", help="erros recentes (tabela mooduo_log_erro e arquivos em logs/)")
    lg.add_argument("--since", default="6h", help="6h, 30m, 2d, 1w ou 2026-11-17T08:00 (padrão 6h)")
    lg.add_argument("--json", action="store_true", help="saída em JSON")
    lg.add_argument("--pendentes", action="store_true",
                    help="toda a fila de Novos, sem janela de tempo (= --since tudo; o que a tela mostra)")
    lg.add_argument("--todas", action="store_true", help="inclui corrigidos e ignorados (= --situacao todas)")
    lg.add_argument("--situacao", choices=["nova", "corrigida", "ignorado", "todas"], default="nova",
                    help="nova = pendente de revisão (padrão); ignorado não é pendente")
    lg.add_argument("--nivel", choices=["error", "warning"], help="só erros ou só avisos")
    lg.add_argument("--origem", choices=["server", "client", "relay", "cloud"])
    lg.add_argument("--arquivos", action="store_true", help="inclui as linhas WARNING+ dos arquivos de log")
    lg.add_argument("--nivel-arquivo", default="WARNING", choices=["INFO", "WARNING", "ERROR"])
    lg.add_argument("--limite", type=int, default=500)
    a = p.parse_args(argv)
    if a.cmd == "logs":
        logging.basicConfig(level=logging.WARNING)
        return logs_cmd(a)
    from .applog import setup_logging

    setup_logging("relay" if a.cmd == "relay" else "app")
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
    elif a.cmd == "cron":
        from .modules.installer import import_models

        import_models(["mooduo_core", "mooduo_sync", "mooduo_settings", "mooduo_catalogo", "mooduo_clientes",
                       "mooduo_studio"])
        from .addons.mooduo_studio.automacao import tick
        from .addons.mooduo_studio.models import load

        with db.connect(settings) as conn:
            load(conn)
            print(tick(conn))
    elif a.cmd == "dfe":
        from .modules.installer import import_models

        import_models(["mooduo_core", "mooduo_sync", "mooduo_settings", "mooduo_dfe"])
        from .addons.mooduo_dfe.servico import executar

        with db.connect(settings) as conn:
            resumos = executar(conn)
        print(chr(10).join(str(r) for r in resumos) or "nenhuma empresa com certificado configurado")
    elif a.cmd == "apurar-impostos":
        return apurar_cmd(a)
    elif a.cmd == "desativar-demo-senha-publica":
        return desativar_demo_cmd(a)
    elif a.cmd == "reset-2fa":
        return reset_2fa_cmd(a)
    elif a.cmd == "modulos-segmento":
        return modulos_segmento_cmd(a)
    elif a.cmd == "no":
        return no_codigo_cmd(a)
    elif a.cmd == "contabil":
        from .addons.mooduo_financeiro.comandos import executar as contabil_cmd

        return contabil_cmd(a)
    elif a.cmd == "serve":
        import uvicorn

        migrate()
        uvicorn.run("mooduo.web.app:app", host=a.host, port=a.port, proxy_headers=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
