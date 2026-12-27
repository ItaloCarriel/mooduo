"""Fronteira temporária dos documentos de entrada, apenas em laboratório.

Os itens contêm custo, formação de preço, impostos e JSON do cálculo.
Não conceder acesso via atalhos não revisados, mesmo ao grupo de custo.
A projeção read() e os filtros tipados são independentes da linha íntegra
usada pelo serviço interno de importação/cálculo.
"""
from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from .domain import Filter
from .env import AccessError
from .operacoes import leitura_economica_parcial_no_lab, modo_lab
from .politica_custo import VER_CUSTO, VER_MARGEM

MODELOS_ENTRADA = frozenset({
    "entrada.nota", "entrada.item", "entrada.parcela",
    "entrada.conferencia", "entrada.conferencia_item",
})
MODELOS_DFE = frozenset({"dfe.documento", "dfe.erro", "dfe.ponteiro"})
MODELOS_FINANCEIRO = frozenset({
    "fin.movimento", "fin.movimento_linha", "fin.parcela",
    "fin.parcela_boleto", "fin.parcela_baixa",
})
MODELOS = MODELOS_ENTRADA | MODELOS_DFE | MODELOS_FINANCEIRO
MENSAGEM_FINANCEIRO = "Documentos financeiros em revisão de permissões neste laboratório."
MENSAGEM_DFE = "Documentos fiscais recebidos em revisão de permissões neste laboratório."
MENSAGEM = "Entrada de mercadoria em revisão de permissões neste laboratório."


def modelo_relacionado(cls, nome):
    """A compra guarda o vínculo de entrada como UUID legado, sem comodel."""
    if cls._name == "compra.pedido" and nome == "nota_entrada_id":
        return "entrada.nota"
    if cls._name == "entrada.nota" and nome == "documento_id":
        return "dfe.documento"
    return getattr(cls._fields.get(nome), "comodel", None)


def mensagem(*modelos):
    if any(m in MODELOS_DFE for m in modelos):
        return MENSAGEM_DFE
    if any(m in MODELOS_ENTRADA for m in modelos):
        return MENSAGEM
    return MENSAGEM_FINANCEIRO


def exigir_web(env, *modelos):
    if any(model in MODELOS for model in modelos) and modo_lab(env.conn):
        raise AccessError(mensagem(*modelos))

# Campo conhecido não significa campo público. Não incluir XML, totais JSON,
# duplicatas, pagamentos, tributos, parcelas financeiras ou extensões Studio
# sem revisão separada do canal e da permissão correspondente.
_IDENTIDADE = frozenset({"id", "company_id"})
_COMUNS = {
    # Compra, venda, estorno e lançamentos mistos: são apenas metadados
    # operacionais. Nem o grupo custo nem o de margem autorizam o livro.
    "fin.movimento": frozenset({"tipo", "estado", "data", "data_vencimento", "estornado"}),
    "fin.movimento_linha": frozenset({"sequencia", "tipo_linha", "data", "vencimento"}),
    "fin.parcela": frozenset({"numero", "vencimento", "situacao"}),
    "fin.parcela_boleto": frozenset(),
    "fin.parcela_baixa": frozenset({"estornada"}),
    "dfe.documento": frozenset({"servico", "nsu", "tipo", "chave", "cnpj_emitente",
        "nome_emitente", "numero", "serie", "data_documento", "tp_evento", "n_seq_evento",
        "baixado_em", "manifestado_em", "manifestacao", "pdf_em"}),
    "dfe.erro": frozenset({"momento", "etapa", "nsu", "chave", "resolvido"}),
    "dfe.ponteiro": frozenset({"servico", "ult_nsu", "max_nsu", "ultima_consulta",
        "proxima_consulta", "ultimo_cstat"}),
    "entrada.nota": frozenset({"chave", "numero", "serie", "emissao", "emit_nome",
        "emit_fantasia", "emit_cnpj", "fornecedor_id", "estado", "tipo_nota", "data_entrega",
        "responsavel_id", "ponto_id", "criado_em", "confirmado_em"}),
    "entrada.item": frozenset({"nota_id", "n", "codigo_fornecedor", "gtin", "descricao",
        "ncm", "cest", "cfop_xml", "cfop_entrada", "origem", "unidade", "qtd_comprada",
        "produto_id", "conversao", "qtd_embalagem", "qtd_estoque"}),
    "entrada.parcela": frozenset({"nota_id", "chave", "numero", "vencimento",
        "fornecedor_id", "situacao", "criado_em"}),
    "entrada.conferencia": frozenset({"nota_id", "chave", "numero", "fornecedor_nome",
        "estado", "criado_em", "conferida_em"}),
    "entrada.conferencia_item": frozenset({"conferencia_id", "item_id", "codigo",
        "descricao", "unidade", "qtd_nota", "qtd_contada"}),
}
# Somente vínculos estruturais usados por serviços nativos. Não os serializar.
_FILTROS_INTERNOS = {
    "fin.movimento": frozenset({"venda_id", "compra_id", "entrada_nota_id", "emitido_id",
                                "estorno_de", "devolucao_de_id"}),
    "fin.movimento_linha": frozenset({"movimento_id", "parcela_id", "pagamento_id"}),
    "fin.parcela": frozenset({"movimento_id"}),
    "fin.parcela_boleto": frozenset({"parcela_id"}),
    "fin.parcela_baixa": frozenset({"parcela_id", "pagamento_id"}),
    "entrada.nota": frozenset({"documento_id", "compra_id", "movimento_id"}),
    "entrada.parcela": frozenset({"fin_parcela_id"}),
}
_CUSTO = frozenset({"valor_unitario", "valor_total", "desconto", "custo_unitario",
                    "frete_rateado", "outras_rateado"})
_MARGEM = frozenset({"margem_varejo", "margem_atacado"})
_ESCALARES = (type(None), bool, str, int, float, Decimal, UUID, date, datetime)


def ativo(model):
    return model._name in MODELOS and modo_lab(model.env.conn)


def _direitos(env):
    return {c for c in (VER_CUSTO, VER_MARGEM) if leitura_economica_parcial_no_lab(env, c)}


def _requisitos(model, nome, *, filtro=False):
    fld = model._fields.get(nome)
    if not fld or not fld.column or fld.custom:
        return None
    if nome in _IDENTIDADE or nome in _COMUNS[model._name]:
        return frozenset()
    if filtro and nome in _FILTROS_INTERNOS.get(model._name, ()):
        return frozenset()
    if model._name == "entrada.item":
        if nome in _CUSTO:
            return frozenset({VER_CUSTO})
        if nome in _MARGEM:
            return frozenset({VER_CUSTO, VER_MARGEM})
    return None


def _notas_autorizadas(env, ids=None):
    # O vínculo do item nem sempre tem check_company. Validar a nota com
    # as ACL/regras e a RLS do ator, e não só a empresa declarada pelo item.
    dom = Filter.eq("company_id", env.company_id)
    if ids is not None:
        if not ids:
            return []
        dom = Filter.and_(dom, Filter.in_("id", ids))
    notas = env["entrada.nota"].search(dom, order="id", limit=5001)
    if len(notas) > 5000:
        raise AccessError("Consulta econômica de entrada excede o recorte de notas autorizado.")
    return notas.ids


def _ids_financeiros(env, modelo):
    # _select aplica ACL e RLS do ator; não usar search aqui, pois carregar
    # extras da fatura dispara buscas de filhos e causaria recursão.
    rows = env[modelo]._select(Filter.eq("company_id", env.company_id), "id", 5001, None)
    if len(rows) > 5000:
        raise AccessError("Recorte financeiro excede 5000 documentos autorizados.")
    return [r["id"] for r in rows]


def _escopo_financeiro(model, domain):
    env = model.env
    dom = Filter.and_(domain, Filter.eq("company_id", env.company_id))
    if model._name in {"fin.movimento_linha", "fin.parcela"}:
        return Filter.and_(dom, Filter.in_("movimento_id", _ids_financeiros(env, "fin.movimento")))
    if model._name in {"fin.parcela_boleto", "fin.parcela_baixa"}:
        dom = Filter.and_(dom, Filter.in_("parcela_id", _ids_financeiros(env, "fin.parcela")))
        if model._name == "fin.parcela_baixa":
            dom = Filter.and_(dom, Filter.in_("pagamento_id", _ids_financeiros(env, "fin.movimento")))
    return dom


def escopar(model, domain, *, order=None, soma=None):
    from .custo_consulta_lab import _campos_dominio

    campos = [(n, True) for n in _campos_dominio(domain)]
    if order:
        campos.extend((p.strip().split()[0], False) for p in order.split(",") if p.strip())
    if soma is not None:
        campos.append((soma, False))
    economico = False
    direitos = None
    for nome, filtro in campos:
        exige = _requisitos(model, nome, filtro=filtro)
        if exige is None:
            raise AccessError(mensagem(model._name) + " Campo econômico ou não revisado: permissão insuficiente.")
        if exige:
            if direitos is None:
                direitos = _direitos(model.env)
            if not exige <= direitos:
                raise AccessError("Campo de entrada econômico ou não revisado: permissão insuficiente.")
            economico = True
    if model._name in MODELOS_FINANCEIRO:
        return _escopo_financeiro(model, domain)
    if model._name in MODELOS_DFE:
        return Filter.and_(domain, Filter.eq("company_id", model.env.company_id))
    if economico:
        return Filter.and_(domain, Filter.eq("company_id", model.env.company_id),
                           Filter.in_("nota_id", _notas_autorizadas(model.env)))
    return domain


def projetar(model):
    if not model.ids:
        return []
    env = model.env
    # Nova leitura aplica a ACL e a RLS nativas, sem usar registro antigo
    # ou a ampliação de autoridade interna para serializar custos.
    rows = {r["id"]: r for r in model._select(Filter.in_("id", model.ids), "id", None, None)}
    direitos = _direitos(env) if model._name == "entrada.item" else set()
    notas = set()
    if VER_CUSTO in direitos:
        notas = set(_notas_autorizadas(env, {r.get("nota_id") for r in rows.values()
                                             if r.get("company_id") == env.company_id and r.get("nota_id")}))
    saida = []
    for rid in model.ids:
        row = rows.get(rid)
        if row is None or (model._name in MODELOS_DFE | MODELOS_FINANCEIRO and row.get("company_id") != env.company_id):
            continue
        grants = direitos if row.get("company_id") == env.company_id and row.get("nota_id") in notas else set()
        dados = {}
        for nome, valor in row.items():
            exige = _requisitos(model, nome)
            if exige is not None and exige <= grants and type(valor) in _ESCALARES:
                dados[nome] = valor
        saida.append(dados)
    return saida
