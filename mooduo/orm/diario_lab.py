"""Manutenção humana limitada do diário existente; somente laboratório.

Criação mantém a ACL nativa (fatura, pagamentos e PDV criam sob demanda).
Não confundir nome administrativo com configuração de contas, numeração,
liquidação ou a publicação técnica original de um registro sem HLC.
"""
from contextvars import ContextVar

from .env import AccessError
from .operacoes import modo_lab, renomear_diario_no_lab

_REPUBLICACAO = ContextVar("republicacao_diario_legado", default=None)
_NEGADO = "Você não tem permissão para renomear este diário na empresa ativa."
_ESTRUTURA = "Você não tem permissão para alterar a estrutura do diário. Ajuste somente o nome."


def republicar_legado(rec):
    """Entrada exclusiva da garantia nativa de sincronização de diário sem HLC.

    Não recebe valores arbitrários; não concede a autoridade do grupo humano.
    O escopo só vale para o ambiente e o registro exatos, durante write({}).
    """
    env = rec.env
    if not modo_lab(env.conn):
        return rec.write({})
    if (rec._name != "fin.diario" or env.user_id is not None or len(rec.ids) != 1
            or _REPUBLICACAO.get() is not None):
        raise AccessError(_NEGADO)
    token = _REPUBLICACAO.set((env, tuple(rec.ids)))
    try:
        return rec.write({})
    finally:
        _REPUBLICACAO.reset(token)


def validar_mutacao(model, vals, perm, action):
    """Executada sob a ACL/RLS e bloqueio do ORM, antes dos efeitos e do SQL.

    Mesmo dentro de acesso.sistema(), um ator humano não recebe liberação.
    O único caminho técnico deste recorte é a republicação do diário legado,
    sem campos de negócio, vinculada ao registro e ao escopo de origem.
    """
    env = model.env
    ids = set(model.ids)
    if model._name != "fin.diario" or not ids or perm != "write" or action != "alterado":
        raise AccessError(_NEGADO)
    origem = _REPUBLICACAO.get()
    if env.user_id is None:
        if (origem is None or origem[0] is not env or set(origem[1]) != ids or vals
                or len(ids) != 1 or not env.company_ids):
            raise AccessError(_NEGADO)
        # O HLC é relido na transação que já travou a linha pelo ORM.
        autorizados = {r[0] for r in env.conn.execute(
            "SELECT id FROM fin_diario WHERE id=ANY(%s::uuid[]) AND company_id=ANY(%s::uuid[]) AND hlc=''",
            (list(ids), list(env.company_ids)),
        ).fetchall()}
        if autorizados != ids:
            raise AccessError(_NEGADO)
        return
    if origem is not None or env.acesso._sistema or not renomear_diario_no_lab(env):
        raise AccessError(_NEGADO)
    if set(vals) != {"nome"}:
        raise AccessError(_ESTRUTURA)
    if not isinstance(vals["nome"], str) or not vals["nome"].strip():
        raise ValueError("Preencha o nome do diário.")
    if not env.company_id:
        raise AccessError(_NEGADO)
    autorizados = {r[0] for r in env.conn.execute(
        "SELECT id FROM fin_diario WHERE company_id=%s AND id=ANY(%s::uuid[])",
        (env.company_id, list(ids)),
    ).fetchall()}
    if autorizados != ids:
        raise AccessError(_NEGADO)
