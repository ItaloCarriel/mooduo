"""Direito de crédito cadastral em laboratório, sem liberar venda ou saldo."""
from decimal import Decimal, InvalidOperation

from .env import AccessError
from .operacoes import credito_cliente_no_lab, modo_lab

CAMPOS = frozenset({"credito_autorizado", "limite_credito", "solicitar_autorizacao_venda", "carencia_dias"})
PADRAO = {"credito_autorizado": False, "limite_credito": None,
          "solicitar_autorizacao_venda": False, "carencia_dias": None}
BOOLEANOS = frozenset({"credito_autorizado", "solicitar_autorizacao_venda"})


def canonico(campo, valor):
    if campo in BOOLEANOS:
        # Do not interpret arbitrary truthy strings as permission-free defaults.
        if type(valor) is not bool:
            raise ValueError("Informe um valor booleano para crédito.")
        return valor
    if valor is None or valor == "":
        return None
    if isinstance(valor, bool):
        raise ValueError("Informe um número válido para crédito.")
    try:
        d = Decimal(str(valor))
    except (InvalidOperation, ValueError) as e:
        raise ValueError("Informe um número válido para crédito.") from e
    if not d.is_finite():
        raise ValueError("Informe um número finito para crédito.")
    if campo == "carencia_dias" and d != d.to_integral_value():
        raise ValueError("A carência deve ser um número inteiro.")
    # No rounding before authorization: the SQL column rounds to its own scale.
    return d


def atualizacao(antes, vals, empresa_ativa, direito, *, sistema=False):
    """A guard to run under native ACL/RLS and a lock, before and after hooks.

    A metadata-only update can proceed, regardless of credit rights. Changing a
    protected value requires the active owner's right; sharing/reassignment of
    a configured partner is not part of this permission. No implicit system bypass.
    """
    mudados = {k for k in CAMPOS & vals.keys() if canonico(k, vals[k]) != canonico(k, antes.get(k, PADRAO[k]))}
    origem = antes.get("company_id")
    destino = vals.get("company_id", origem)
    configurado = any(canonico(k, antes.get(k, PADRAO[k])) != v for k, v in PADRAO.items())
    if origem != destino and (configurado or mudados):
        raise AccessError("A mudança de empresa de um cadastro com crédito exige revisão separada.")
    if mudados and (sistema or not direito or not empresa_ativa or origem != empresa_ativa or destino != empresa_ativa):
        raise AccessError("Você não tem permissão para alterar o crédito deste cliente na empresa ativa.")
    return mudados


def criacao(vals, empresa_ativa, direito, *, sistema=False):
    mudados = {k for k in CAMPOS & vals.keys() if canonico(k, vals[k]) != PADRAO[k]}
    origem = None if vals.get("shared") else vals.get("company_id", empresa_ativa)
    if mudados and (sistema or not direito or not empresa_ativa or origem != empresa_ativa):
        raise AccessError("Você não tem permissão para configurar crédito neste cadastro.")
    return mudados


def ativo(model):
    return model._name == "core.parceiro" and CAMPOS <= set(model._fields) and modo_lab(model.env.conn)


def _direito(model):
    env = model.env
    return bool(env.user_id and not env.acesso._sistema and credito_cliente_no_lab(env))


def validar_criacao(model, rows):
    if not ativo(model):
        return
    env = model.env
    for row in rows:
        if CAMPOS & row.keys():
            criacao(row, env.company_id, _direito(model), sistema=bool(env.acesso._sistema))


def validar_mutacao(model, vals, perm="write", action="alterado"):
    if not ativo(model) or not (CAMPOS | {"company_id"}) & vals.keys():
        return
    if perm != "write" or action != "alterado":
        raise AccessError("A alteração de crédito não pertence ao arquivamento.")
    # Sob a transação externa: regra nativa de registro/RLS antes do lock,
    # e estado persistido relido (não confiar na ficha aberta há minutos).
    model.env.acesso.exigir(model._name, "read")
    model._travar_regra_mutacao_lab(perm)
    env = model.env
    cols = ("company_id", "credito_autorizado", "limite_credito", "solicitar_autorizacao_venda", "carencia_dias")
    for rid in model.ids:
        row = env.conn.execute(
            """SELECT company_id,credito_autorizado,limite_credito,solicitar_autorizacao_venda,carencia_dias
                 FROM core_parceiro WHERE id=%s AND deleted_at IS NULL""", (rid,),
        ).fetchone()
        if row is None:
            raise AccessError("Cliente inacessível para alteração de crédito.")
        atualizacao(dict(zip(cols, row)), vals, env.company_id, _direito(model), sistema=bool(env.acesso._sistema))
