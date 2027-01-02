"""Fronteira parcial para consultas tipadas e read() de core.produto.

A linha de trabalho continua íntegra para cálculos internos. Não controla
atributos, _records, SQL bruto em serviços, escrita ou outras rotas; não
pode ser ativado fora do laboratório nem oferecer os direitos como completos.
"""
from .domain import And, Cond, Filter, Not, Or, TrueNode
from .env import AccessError
from .operacoes import leitura_economica_parcial_no_lab
from .politica_custo import (
    Classe, VER_CUSTO, VER_MARGEM, classe_produto, pode_campo_produto, projetar_produto,
)


def _negar():
    raise AccessError("Você não tem permissão para consultar esse campo econômico ou não revisado.")


def _campos_dominio(no):
    if isinstance(no, TrueNode):
        return
    if isinstance(no, Cond):
        yield no.field
    elif isinstance(no, (And, Or)):
        for filho in no.items:
            yield from _campos_dominio(filho)
    elif isinstance(no, Not):
        yield from _campos_dominio(no.item)
    else:
        # A regra de registro nativa é composta pelo ORM depois deste ponto.
        # Um Raw passado pelo chamador não tem campos inspecionáveis.
        _negar()


def _classe(model, campo):
    fld = model._fields.get(campo)
    if not fld or not fld.column:
        _negar()
    return classe_produto(campo, customizado=fld.custom)


def _direitos(env):
    return {c for c in (VER_CUSTO, VER_MARGEM) if leitura_economica_parcial_no_lab(env, c)}


def escopar_consulta(model, domain, *, order=None, soma=None):
    """Somente consultas econômicas autorizadas da empresa de origem ativa."""
    campos = [(n, "filtrar") for n in _campos_dominio(domain)]
    if order:
        campos.extend((parte.strip().split()[0], "ordenar") for parte in order.split(",") if parte.strip())
    if soma is not None:
        campos.append((soma, "somar"))
    economico = False
    direitos = None
    for campo, acao in campos:
        classe = _classe(model, campo)
        if classe is Classe.COMUM:
            continue
        if classe is Classe.NAO_REVISADO:
            _negar()
        if direitos is None:
            direitos = _direitos(model.env)
        if not pode_campo_produto(campo, acao, direitos.__contains__):
            _negar()
        economico = True
    if economico:
        # Não deixar a ordenação/contagem/soma revelar o custo de produto
        # compartilhado ou global, nem quando o usuário possui o grupo.
        return Filter.and_(domain, Filter.eq("company_id", model.env.company_id))
    return domain


def projetar_leitura(model):
    env = model.env
    direitos = _direitos(env)
    origens = set()
    if VER_CUSTO in direitos and model.ids:
        # Revalidar a origem persistida mesmo para um recordset antigo.
        # A ACL de origem continua independente, e a RLS permanece ativa.
        origens = {r[0] for r in env.conn.execute(
            "SELECT id FROM core_produto WHERE company_id=%s AND deleted_at IS NULL AND id=ANY(%s::uuid[])",
            (env.company_id, model.ids),
        )}
    customizados = frozenset(n for n, f in model._fields.items() if f.custom)
    return [projetar_produto(row, (direitos if row.get("id") in origens and
                                  row.get("company_id") == env.company_id else set()).__contains__,
                             customizados=customizados) for row in model._records]
