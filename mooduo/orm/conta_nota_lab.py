"""Recorte de campo: notas internas, somente laboratório.

Não concede ou redesenha manutenção da estrutura do plano de contas.
Criação, demais mutações, reclassificação e CLI mantêm ACL nativa.
"""
from contextlib import contextmanager
from contextvars import ContextVar

from .env import AccessError
from .operacoes import editar_observacao_conta_no_lab

_NOTA = ContextVar("fin_conta_nota", default=None)
_NEGADO = "Você não tem permissão para editar esta nota da conta na empresa ativa."
_MISTURA = "Você não tem permissão para alterar outros campos junto com a nota interna da conta."
_DERIVADO = "Não foi possível editar a nota: a conta precisa de revisão da estrutura contábil."
_DERIVADOS = frozenset({"grupo_id", "grupo_interno", "traz_saldo_inicial", "conciliavel"})
_COLUNAS = ("company_id", "codigo", "nome", "tipo", "conciliavel", "obsoleta",
            "nao_comercial", "observacao", "grupo_id", "grupo_interno", "traz_saldo_inicial", "deleted_at")


def precisa_proteger(vals):
    # Um hook reentrante também não pode ampliar a autoridade durante a nota.
    return "observacao" in vals or _NOTA.get() is not None


def _snapshot(model):
    env = model.env
    # ORM já aplicou ACL/RLS e travou a linha. Somente empresa ativa, nunca
    # conta compartilhada ou arquivada, nem outra empresa da sessão.
    if not env.company_id or len(model.ids) != 1:
        raise AccessError(_NEGADO)
    linha = env.conn.execute(
        """SELECT company_id,codigo,nome,tipo,conciliavel,obsoleta,nao_comercial,
                  observacao,grupo_id,grupo_interno,traz_saldo_inicial,deleted_at
           FROM fin_conta WHERE id=%s AND company_id=%s AND deleted_at IS NULL""",
        (model.ids[0], env.company_id),
    ).fetchone()
    if linha is None:
        raise AccessError(_NEGADO)
    return dict(zip(_COLUNAS, linha))


def _direito(env):
    # Um usuário inexistente ou acesso.sistema não equivale a um direito humano.
    return bool(env.user_id and not env.acesso._sistema and editar_observacao_conta_no_lab(env))


@contextmanager
def editar(model, vals):
    """Entrada de write normal; deve executar sob o lock do ORM."""
    if model._name != "fin.conta" or _NOTA.get() is not None or not _direito(model.env):
        raise AccessError(_NEGADO)
    if set(vals) != {"observacao"}:
        raise AccessError(_MISTURA)
    if vals["observacao"] is not None and not isinstance(vals["observacao"], str):
        raise ValueError("Informe um texto para as notas internas.")
    antes = _snapshot(model)
    token = _NOTA.set((model.env, tuple(model.ids), vals["observacao"], antes))
    try:
        yield
    finally:
        _NOTA.reset(token)


def validar_saida(model, vals, perm, action):
    """Antes e depois dos pre_write_hooks, sob o mesmo savepoint.

    Conta deriva grupo/classificação via gancho. Permitir somente derivações
    comprovadamente iguais ao estado persistido; se o cadastro precisar de
    ajuste estrutural, essa autorização não o faz implicitamente.
    """
    origem = _NOTA.get()
    if origem is None:
        if "observacao" in vals:
            raise AccessError(_NEGADO)
        return                          # demais mutações: contrato nativo
    env, ids, observacao, antes = origem
    if (model._name != "fin.conta" or model.env is not env or tuple(model.ids) != ids
            or perm != "write" or action != "alterado" or not _direito(env)):
        raise AccessError(_NEGADO)
    if "observacao" not in vals or vals["observacao"] != observacao or set(vals) - (_DERIVADOS | {"observacao"}):
        raise AccessError(_MISTURA)
    if _snapshot(model) != antes or any(vals[k] != antes[k] for k in set(vals) & _DERIVADOS):
        raise AccessError(_DERIVADO)
