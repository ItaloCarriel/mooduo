"""Projeção do livro de estoque: valores transacionais, não custo cadastral.

Os cálculos internos continuam usando as linhas íntegras. Esta etapa protege
read/consulta tipada, inventário valorizado e o preço explícito no serviço
de compra manual; não autoriza genericamente lançamento, ajuste,
fatura, XML, sincronização ou acesso irrestrito a outras superfícies.
"""
from .domain import Filter
from .env import AccessError
from .operacoes import informar_custo_estoque_parcial_no_lab, leitura_economica_parcial_no_lab, modo_lab
from .politica_custo import VER_CUSTO

VALORIZACAO = "estoque.valorizacao"
MODELO = "estoque.movimento"
COMUNS = frozenset({
    "id", "company_id", "ponto_id", "produto_id", "tipo", "quantidade", "lote",
    "fabricacao", "validade", "origem", "origem_id", "chave", "estornado_de",
    "usuario_id", "parceiro_id", "motivo", "motivo_ajuste", "vencimento", "criado_em",
})
CUSTO = "custo_unitario"


def ativo(model):
    return model._name == MODELO and modo_lab(model.env.conn)


def permite_valorizacao(env):
    return (leitura_economica_parcial_no_lab(env, VER_CUSTO)
            and leitura_economica_parcial_no_lab(env, VALORIZACAO))


def exigir_valorizacao(env):
    if modo_lab(env.conn) and not permite_valorizacao(env):
        raise AccessError("A valorização do estoque exige as permissões de consulta de custo e de valorização.")


def pode_informar_custo_manual(env):
    return not modo_lab(env.conn) or informar_custo_estoque_parcial_no_lab(env)


def exigir_custo_manual(env):
    if not pode_informar_custo_manual(env):
        raise AccessError("Você não tem permissão para informar o custo da compra manual. Peça a liberação ao administrador.")


def campo_comum(cls, campo):
    fld = cls._fields.get(campo)
    return bool(fld and fld.column and not fld.custom and campo in COMUNS)


def escopar(model, domain, *, order=None, soma=None):
    from .custo_consulta_lab import _campos_dominio

    campos = list(_campos_dominio(domain))
    if order:
        campos.extend(p.strip().split()[0] for p in order.split(",") if p.strip())
    if soma is not None:
        campos.append(soma)
    economico = False
    for campo in campos:
        if campo_comum(model, campo):
            continue
        fld = model._fields.get(campo)
        if campo != CUSTO or not fld or fld.custom or not permite_valorizacao(model.env):
            raise AccessError("Campo de movimento econômico ou não revisado: permissão insuficiente.")
        economico = True
    return Filter.and_(domain, Filter.eq("company_id", model.env.company_id)) if economico else domain


def projetar(model):
    if not model.ids:
        return []
    # Reconsultar ACL/RLS e estado persistido, inclusive recordset anterior à
    # revogação. A projeção não altera o snapshot usado pelo lançamento.
    rows = {r["id"]: r for r in model._select(Filter.in_("id", model.ids), "id", None, None)}
    permitido = permite_valorizacao(model.env)
    saida = []
    for rid in model.ids:
        if rid not in rows:
            continue
        row = rows[rid]
        dados = {n: v for n, v in row.items() if campo_comum(model, n)}
        fld = model._fields.get(CUSTO)
        if permitido and row.get("company_id") == model.env.company_id and fld and not fld.custom:
            dados[CUSTO] = row.get(CUSTO)
        saida.append(dados)
    return saida
