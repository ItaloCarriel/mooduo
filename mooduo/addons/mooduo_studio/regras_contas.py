"""Regra de automação que abre as contas do cliente.

Quando um ``core.parceiro`` é criado, a ação do servidor abaixo cria, nesta empresa:

* conta de recebimento em ``1.1.02.001`` (grupo CLIENTES A RECEBER), tipo a receber;
* conta de pagamento em ``2.1.01.001`` (grupo FORNECEDORES), tipo a pagar.

As duas usam o mesmo sufixo, o próximo número livre **desta empresa**. Conta de
outra empresa não entra na conta. O grupo sai do prefixo, no gancho do plano de
contas. Se o cadastro já trouxe a conta, a regra não troca.
"""

from __future__ import annotations

import logging

log = logging.getLogger("mooduo.studio.contas")

MODULO = "mooduo_x_contas_cliente"
ACAO = "Abrir contas de recebimento e pagamento"
REGRA = "Ao criar cliente, abrir as contas"

# O texto é o que a tela de Automação executa. Versão no comentário: se mudar, a subida regrava a ação.
CODIGO = """\
# v1 — recebimento em 1.1.02.001, pagamento em 2.1.01.001, mesmo sufixo, só desta empresa
for pessoa in records:
    if pessoa.conta_recebimento_id and pessoa.conta_pagamento_id:
        continue
    empresa = pessoa.company_id.id if pessoa.company_id else env.company_id
    if not empresa:
        log("Sem empresa para abrir as contas.")
        continue
    nome = (pessoa.razao_social or pessoa.nome or "CLIENTE").strip().upper()
    if not nome:
        nome = "CLIENTE"
    maior = 0
    for prefixo in ["1.1.02.001", "2.1.01.001"]:
        achadas = env["fin.conta"].search([["company_id", "=", empresa], ["codigo", "contém", prefixo + "."]], limit=1000)
        for conta in achadas:
            codigo = conta.codigo or ""
            if codigo.startswith(prefixo + "."):
                pedaco = codigo.split(".")[-1]
                if pedaco.isdigit():
                    maior = max(maior, int(pedaco))
    sufixo = str(maior + 1).zfill(4)
    gravar = {}
    if not pessoa.conta_recebimento_id:
        criada = env["fin.conta"].create({"company_id": empresa, "codigo": "1.1.02.001." + sufixo, "nome": nome, "tipo": "asset_receivable"})
        gravar["conta_recebimento_id"] = criada
    if not pessoa.conta_pagamento_id:
        criada = env["fin.conta"].create({"company_id": empresa, "codigo": "2.1.01.001." + sufixo, "nome": nome, "tipo": "liability_payable"})
        gravar["conta_pagamento_id"] = criada
    if gravar:
        pessoa.write(gravar)
        log(nome, sufixo)
"""


def garantir(conn) -> None:
    """Cria o módulo, a ação e a regra se ainda não existirem. Atualiza o código quando a versão muda."""
    from mooduo.orm.registry import registry

    pessoa = registry.get("core.parceiro")
    if pessoa is None or "conta_recebimento_id" not in pessoa._fields or "fin.conta" not in registry:
        return
    from mooduo.db import env_transaction

    from .models import installed_set

    if "mooduo_studio" not in installed_set(conn):
        return
    ids = [r[0] for r in conn.execute("SELECT id FROM core_company").fetchall()]
    with env_transaction(conn, user_id=None, company_id=ids[0] if ids else None, company_ids=ids) as env:
        _sincronizar(env)
    log.info("regra de contas do cliente conferida")


def _sincronizar(env) -> None:
    from . import actions as A
    from . import automacao as AU
    from .models import create_module

    conn = env.conn
    if not conn.execute("SELECT 1 FROM studio_module WHERE name=%s", (MODULO,)).fetchone():
        create_module(
            env, name=MODULO, display_name="Contas do cliente",
            summary="Abre a conta de recebimento e a de pagamento quando um cliente é criado.",
            icon="users", depends=["mooduo_core", "mooduo_financeiro"])
        conn.execute("UPDATE studio_module SET application = false WHERE name=%s", (MODULO,))
    acao = conn.execute("SELECT id, code FROM studio_action WHERE module=%s AND name=%s", (MODULO, ACAO)).fetchone()
    if acao is None:
        acao_id = A.save_action(
            env, module=MODULO, name=ACAO, model="core.parceiro", kind="codigo",
            code=CODIGO, binding=False, active=True)
    else:
        acao_id = acao[0]
        if (acao[1] or "").strip() != CODIGO.strip():
            A.save_action(
                env, module=MODULO, name=ACAO, model="core.parceiro", kind="codigo",
                code=CODIGO, binding=False, active=True, action_id=acao_id)
    regra = conn.execute(
        "SELECT id, trigger, active FROM studio_automation WHERE module=%s AND name=%s", (MODULO, REGRA)).fetchone()
    ligada = regra and conn.execute(
        "SELECT 1 FROM studio_automation_action WHERE automation_id=%s AND action_id=%s",
        (regra[0], acao_id)).fetchone()
    if regra is None or not ligada or regra[1] != "ao_criar" or not regra[2]:
        AU.save_automation(
            env, module=MODULO, name=REGRA, model="core.parceiro", trigger="ao_criar",
            action_ids=[acao_id], active=True, automation_id=regra[0] if regra else None)
    n = preencher_existentes(env)
    if n:
        log.info("%s clientes existentes receberam contas", n)


def preencher_existentes(env) -> int:
    """Roda a mesma regra em quem já estava cadastrado sem conta de recebimento ou de pagamento."""
    from mooduo.orm import Filter

    from .automacao import automations, run_automation

    auto = next((a for a in automations(env.conn) if a["module"] == MODULO and a["name"] == REGRA), None)
    if auto is None:
        return 0
    pessoas = env["core.parceiro"].search(Filter.or_(
        Filter.is_null("conta_recebimento_id"), Filter.is_null("conta_pagamento_id")))
    ids = pessoas.ids
    total = 0
    for i in range(0, len(ids), 20):
        total += run_automation(env, auto, pessoas.browse(ids[i:i + 20]), origem="clientes existentes")
    return total
