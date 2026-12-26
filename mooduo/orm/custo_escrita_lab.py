"""Fronteira parcial de entrada explícita do produto, somente no laboratório.

A permissão não é inferida pelo modo interno de hooks. Derivação de margem
pelo cálculo nativo não é pedido explícito do usuário. SQL/sync, grades
externas, ações automáticas, outras superfícies e formação de preço fora
deste ponto precisam de revisão própria antes da ativação.
"""
from .env import AccessError
from .operacoes import alterar_custo_parcial_no_lab, leitura_economica_parcial_no_lab
from .politica_custo import ALTERAR_CUSTO, Classe, classe_produto, requisitos_produto


def _negar():
    raise AccessError("Você não tem permissão para alterar esse campo econômico ou não revisado.")


def _origem(model, vals):
    env = model.env
    if (not env.company_id or env.company_id not in env.company_ids
            or ("company_id" in vals and str(vals["company_id"]) != str(env.company_id))
            or vals.get("shared")):
        raise AccessError("A alteração de produto no laboratório exige a empresa de origem ativa.")


def _possui(model, codigo):
    if codigo == ALTERAR_CUSTO:
        return alterar_custo_parcial_no_lab(model.env)
    return leitura_economica_parcial_no_lab(model.env, codigo)


def validar_entrada(model, vals):
    _origem(model, vals)
    for campo in vals:
        f = model._fields.get(campo)
        if not f:
            _negar()
        requisitos = requisitos_produto(campo, "alterar", customizado=f.custom)
        if requisitos is None or not all(_possui(model, c) for c in requisitos):
            _negar()


def validar_resultado_cost_inputs(model, vals, anterior=None):
    """Não permitir que hooks introduzam alterações de custo sem o direito.

    O preço de venda normal pode recalcular margem automaticamente. O
    campo calculado de custo não pode ser enviado explicitamente; seu
    cálculo nativo ocorre depois da gravação de valores de entrada.
    """
    _origem(model, vals)
    anterior = anterior or {}
    if any(classe_produto(campo) is Classe.CUSTO and valor != anterior.get(campo)
           for campo, valor in vals.items()):
        if not alterar_custo_parcial_no_lab(model.env):
            _negar()


def travar_reler(model):
    """Lock determinístico de toda a seleção; relê o snapshot antes de hooks."""
    ids = model.ids
    env = model.env
    rows = env.conn.execute(
        """SELECT id FROM core_produto WHERE company_id=%s AND deleted_at IS NULL
           AND id=ANY(%s::uuid[]) ORDER BY id FOR UPDATE""", (env.company_id, ids)
    ).fetchall()
    if {r[0] for r in rows} != set(ids):
        raise AccessError("A alteração de produto no laboratório exige a empresa de origem ativa.")
    atual = model.browse(ids)
    if set(atual.ids) != set(ids):
        raise AccessError("Produto inacessível para alteração.")
    return atual
