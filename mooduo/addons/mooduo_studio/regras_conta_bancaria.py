"""Regra de automação que abre a conta contábil da conta bancária.

Quando um ``fin.conta_bancaria`` é criado, a ação do servidor abaixo cria, nesta empresa, uma conta no plano com o
**mesmo nome** da conta bancária:

* conta bancária ou de pagamento em ``1.1.01.002`` (grupo BANCOS CONTA MOVIMENTO);
* caixa em ``1.1.01.001`` (grupo CAIXA GERAL).

O sufixo é o próximo número livre **desta empresa**; o grupo sai do prefixo, no gancho do plano de contas. Se o cadastro
já trouxe a conta contábil, a regra não troca. Mesmo molde da regra que abre as contas do cliente.
"""

from __future__ import annotations

import logging

log = logging.getLogger("mooduo.studio.contas_bancarias")

MODULO = "mooduo_x_contas_bancarias"
ACAO = "Abrir a conta contábil da conta bancária"
REGRA = "Ao criar conta bancária, abrir a conta contábil"

# O texto é o que a tela de Automação executa. Versão no comentário: se mudar, a subida regrava a ação.
CODIGO = """\
# v1 — mesmo nome da conta bancária, em 1.1.01.002 (bancos) ou 1.1.01.001 (caixa), só desta empresa
for cb in records:
    if cb.conta_id:
        continue
    empresa = cb.company_id.id if cb.company_id else env.company_id
    if not empresa:
        log("Sem empresa para abrir a conta contábil.")
        continue
    nome = (cb.nome or "Conta bancária").strip()
    prefixo = "1.1.01.002"
    if cb.tipo_conta == "caixa":
        prefixo = "1.1.01.001"
    maior = 0
    achadas = env["fin.conta"].search([["company_id", "=", empresa], ["codigo", "contém", prefixo + "."]], limit=1000)
    for conta in achadas:
        codigo = conta.codigo or ""
        if codigo.startswith(prefixo + "."):
            pedaco = codigo.split(".")[-1]
            if pedaco.isdigit():
                maior = max(maior, int(pedaco))
    sufixo = str(maior + 1).zfill(3)
    criada = env["fin.conta"].create({"company_id": empresa, "codigo": prefixo + "." + sufixo, "nome": nome, "tipo": "asset_cash"})
    cb.write({"conta_id": criada})
    log(nome, prefixo + "." + sufixo)
"""


def garantir(conn) -> None:
    """Cria o módulo, a ação e a regra se ainda não existirem. Atualiza o código quando a versão muda."""
    from mooduo.orm.registry import registry

    cb = registry.get("fin.conta_bancaria")
    if cb is None or "conta_id" not in cb._fields or "fin.conta" not in registry:
        return
    from mooduo.db import env_transaction

    from .models import installed_set

    if "mooduo_studio" not in installed_set(conn):
        return
    ids = [r[0] for r in conn.execute("SELECT id FROM core_company").fetchall()]
    with env_transaction(conn, user_id=None, company_id=ids[0] if ids else None, company_ids=ids) as env:
        _sincronizar(env)
    log.info("regra da conta contábil da conta bancária conferida")


def _sincronizar(env) -> None:
    from . import actions as A
    from . import automacao as AU
    from .models import create_module

    conn = env.conn
    if not conn.execute("SELECT 1 FROM studio_module WHERE name=%s", (MODULO,)).fetchone():
        create_module(
            env, name=MODULO, display_name="Contas bancárias",
            summary="Abre a conta contábil, com o mesmo nome, quando uma conta bancária é criada.",
            icon="wallet", depends=["mooduo_core", "mooduo_financeiro"])
        conn.execute("UPDATE studio_module SET application = false WHERE name=%s", (MODULO,))
    acao = conn.execute("SELECT id, code FROM studio_action WHERE module=%s AND name=%s", (MODULO, ACAO)).fetchone()
    if acao is None:
        acao_id = A.save_action(
            env, module=MODULO, name=ACAO, model="fin.conta_bancaria", kind="codigo",
            code=CODIGO, binding=False, active=True)
    else:
        acao_id = acao[0]
        if (acao[1] or "").strip() != CODIGO.strip():
            A.save_action(
                env, module=MODULO, name=ACAO, model="fin.conta_bancaria", kind="codigo",
                code=CODIGO, binding=False, active=True, action_id=acao_id)
    regra = conn.execute(
        "SELECT id, trigger, active FROM studio_automation WHERE module=%s AND name=%s", (MODULO, REGRA)).fetchone()
    ligada = regra and conn.execute(
        "SELECT 1 FROM studio_automation_action WHERE automation_id=%s AND action_id=%s",
        (regra[0], acao_id)).fetchone()
    if regra is None or not ligada or regra[1] != "ao_criar" or not regra[2]:
        AU.save_automation(
            env, module=MODULO, name=REGRA, model="fin.conta_bancaria", trigger="ao_criar",
            action_ids=[acao_id], active=True, automation_id=regra[0] if regra else None)
    n = preencher_existentes(env)
    if n:
        log.info("%s contas bancárias existentes receberam conta contábil", n)


def preencher_existentes(env) -> int:
    """Roda a mesma regra nas contas bancárias que já estavam cadastradas sem conta contábil."""
    from mooduo.orm import AccessError, Filter
    from mooduo.orm.operacoes import modo_lab

    from .automacao import automations, run_automation

    auto = next((a for a in automations(env.conn) if a["module"] == MODULO and a["name"] == REGRA), None)
    if auto is None:
        return 0
    if env.user_id is None and modo_lab(env.conn):
        # Na subida de uma base limpa não há trabalho. O único dado
        # consultado é a existência de uma pendência, no escopo da RLS.
        # Não liberar conta_id no ORM/Studio nem executar a regra ainda
        # não revisada em uma base com contas sem vínculo.
        if env.company_ids and env.conn.execute(
            "SELECT 1 FROM fin_conta_bancaria WHERE company_id=ANY(%s::uuid[]) "
            "AND conta_id IS NULL LIMIT 1", (list(env.company_ids),)).fetchone():
            raise AccessError("Há pendências bancárias de vínculo contábil; "
                              "a manutenção automática ainda não foi revisada neste laboratório.")
        return 0
    contas = env["fin.conta_bancaria"].search(Filter.is_null("conta_id"))
    ids = contas.ids
    total = 0
    for i in range(0, len(ids), 20):
        total += run_automation(env, auto, contas.browse(ids[i:i + 20]), origem="contas bancárias existentes")
    return total
