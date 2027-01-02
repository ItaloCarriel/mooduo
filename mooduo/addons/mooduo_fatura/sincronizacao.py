"""Financeiro na nuvem.

* A fatura publica o conjunto (linhas e parcelas dentro do evento). Quando só uma linha ou parcela muda, a fatura é
  marcada e publicada uma vez no fim da transação, em vez de uma vez por linha.
* O PDF do boleto é um registro à parte (só vai quando muda) e viaja em base64.
* Registro antigo (sem hlc) é reenviado uma vez na subida.
"""

from __future__ import annotations

import logging

from mooduo.orm import Filter
from mooduo.orm.registry import env_close_hooks, post_write_hooks

log = logging.getLogger("mooduo.fatura.sync")

FILHOS = {"fin.movimento_linha": "movimento_id", "fin.parcela": "movimento_id"}
PUBLICADOS = ("fin.banco", "fin.conta_bancaria", "fin.conexao_bancaria", "fin.cobranca_pix",
              "fin.evento_webhook_bancario", "fin.extrato_bancario", "fin.conciliacao_bancaria",
              "fin.diario", "fin.movimento", "fin.parcela_boleto")


def _marcar_fatura(records, action) -> None:
    campo = FILHOS.get(records._name)
    if not campo or not records:
        return
    pendentes = records.env.__dict__.setdefault("_sync_faturas", set())
    for r in records._records:
        if r.get(campo):
            pendentes.add(r[campo])


def _publicar_faturas(env) -> None:
    pendentes = env.__dict__.get("_sync_faturas")
    while pendentes:
        ids = sorted(pendentes, key=str)
        pendentes.clear()
        for mid in ids:
            mov = env["fin.movimento"].browse([mid])
            if mov:
                mov.write({})            # sobe a versão e enfileira o evento com as linhas e parcelas atuais


if _marcar_fatura not in post_write_hooks:
    post_write_hooks.append(_marcar_fatura)
if _publicar_faturas not in env_close_hooks:
    env_close_hooks.append(_publicar_faturas)


def garantir(conn) -> None:
    """Reenvia uma vez o que já existia antes da sincronização do financeiro (hlc ainda vazio)."""
    from mooduo.db import env_transaction
    from mooduo.orm import AccessError
    from mooduo.orm.custo_entrada_lab import MODELOS_FINANCEIROS_RESTRITOS
    from mooduo.orm.operacoes import modo_lab
    from mooduo.orm.registry import registry
    from psycopg import sql

    if "fin.movimento" not in registry:
        return
    ids = [r[0] for r in conn.execute("SELECT id FROM core_company").fetchall()]
    if not ids:
        return
    total = 0
    with env_transaction(conn, user_id=None, company_id=ids[0], company_ids=ids) as env:
        restritos = set()
        if modo_lab(conn):
            # A inicialização sem ator só verifica a EXISTÊNCIA de legado
            # pendente. Não libera HLC no ORM, não carrega documentos e não
            # republica registros restritos. Verifica todos antes de escrever.
            restritos = set(PUBLICADOS) & MODELOS_FINANCEIROS_RESTRITOS
            for modelo in sorted(restritos):
                consulta = sql.SQL(
                    "SELECT 1 FROM {} WHERE company_id=ANY(%s::uuid[]) AND hlc='' LIMIT 1"
                ).format(sql.Identifier(registry[modelo]._table))
                if conn.execute(consulta, (list(env.company_ids),)).fetchone():
                    raise AccessError("Há pendências de sincronização financeira; "
                                      "a republicação automática ainda não foi revisada neste laboratório.")
        for modelo in PUBLICADOS:
            if modelo in restritos:
                continue
            for rec in env[modelo].search(Filter.eq("hlc", ""), limit=1_000_000):
                if modelo == "fin.diario":
                    from mooduo.orm.diario_lab import republicar_legado

                    republicar_legado(rec)
                else:
                    rec.write({})
                total += 1
    if total:
        log.info("financeiro: %s registros antigos enfileirados para a nuvem", total)
