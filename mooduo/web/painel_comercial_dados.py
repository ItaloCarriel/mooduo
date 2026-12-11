"""Agregados do Comercial sobre os mesmos registros visíveis na Lista."""

from collections import Counter
from decimal import ROUND_HALF_UP, Decimal

from ..addons.mooduo_fatura.models import ESTADOS_PEDIDO
from ..orm import Filter

_CONFIG = {
    "venda.pedido": ("venda.item", "vendedor_id", "Vendedores"),
    "compra.pedido": ("compra.item", "comprador_id", "Compradores"),
}
_TONS = {"rascunho": "muted", "confirmado": "info", "faturado": "ok", "cancelado": "err"}
_LOTE = 250
_ZERO = Decimal(0)
_CEM = Decimal(100)
_CENT = Decimal("0.01")


def _lotes(modelo, recorte):
    """A seleção bruta do ORM mantém domínio base e ACL, sem computar extras por pedido."""
    anterior = None
    while True:
        filtro = Filter.and_(recorte, Filter.gt("id", anterior)) if anterior is not None else recorte
        lote = modelo._select(filtro, "id", _LOTE, None)
        if not lote:
            return
        yield lote
        if len(lote) < _LOTE:
            return
        anterior = lote[-1]["id"]


def _decimal(valor):
    return Decimal(str(valor or 0))


def _valores(env, item, pedidos):
    if not pedidos:
        return {}
    soma = {}
    # A mesma leitura interna de itens embutidos do ORM; só IDs de pedidos já autorizados.
    # A seleção continua sob as regras de empresa do modelo e RLS do banco.
    with env.acesso.interno():
        for linhas in _lotes(env[item], Filter.in_("pedido_id", [p["id"] for p in pedidos])):
            for linha in linhas:
                base = _decimal(linha["quantidade"]) * _decimal(linha["preco_unitario"])
                desconto = base * _decimal(linha["desconto"]) / _CEM
                bruto, desc_itens = soma.get(linha["pedido_id"], (_ZERO, _ZERO))
                soma[linha["pedido_id"]] = (bruto + base, desc_itens + desconto)
    valores = {}
    for p in pedidos:
        bruto, desc_itens = soma.get(p["id"], (_ZERO, _ZERO))
        liquido = bruto - desc_itens
        desconto_pedido = liquido * _decimal(p["desconto_percentual"]) / _CEM
        # Igual a totais_do_pedido: arredonda 1x por pedido (não por item, nem só no total geral).
        valores[p["id"]] = (liquido - desconto_pedido).quantize(_CENT, ROUND_HALF_UP)
    return valores


def _cartao(titulo, valor, sub, href, tom, *, formato=None):
    d = {"titulo": titulo, "valor": valor, "sub": sub, "href": href, "tom": tom}
    if formato:
        d["formato"] = formato
    return d


def _ponto(rotulo, numero, base, href):
    return {"rotulo": rotulo, "valor": numero, "numero": numero,
            "pct": (numero * 100 / base) if base else 0, "href": href}


def dados(env, model, recorte, link):
    """Somente dados do domínio recebido; links usam o mesmo período e escopo da lista."""
    if model not in _CONFIG:
        raise ValueError("Modelo não suportado no painel comercial.")
    mod_item, campo_resp, grupo = _CONFIG[model]
    estados, dias, responsaveis = Counter(), Counter(), Counter()
    valores = {"confirmado": _ZERO, "faturado": _ZERO}
    for lote in _lotes(env[model], recorte):
        ativos = [p for p in lote if p["estado"] in valores]
        totais = _valores(env, mod_item, ativos)
        for p in lote:
            estados[p["estado"]] += 1
            if p["data"]:
                dias[p["data"]] += 1
            if p[campo_resp]:
                responsaveis[p[campo_resp]] += 1
            if p["estado"] in valores:
                valores[p["estado"]] += totais[p["id"]]
    quantidade = sum(estados.values())
    cards = [
        _cartao("Pedidos no recorte", quantidade, "Inclui todos os estados selecionados.", link(), "info"),
        _cartao("Em rascunho", estados["rascunho"], "Pedidos ainda não confirmados.",
                link(estado="rascunho") if estados["rascunho"] else None, "muted"),
        _cartao("Valor dos confirmados", valores["confirmado"],
                f'{estados["confirmado"]} pedido(s), pelo valor final com descontos. Não representa caixa.',
                link(estado="confirmado") if estados["confirmado"] else None, "info", formato="brl"),
        _cartao("Valor dos faturados", valores["faturado"],
                f'{estados["faturado"]} pedido(s), pelo valor final com descontos. Não é o total das faturas.',
                link(estado="faturado") if estados["faturado"] else None, "ok", formato="brl"),
    ]
    por_estado = [
        {**_ponto(rotulo, estados[estado], quantidade, link(estado=estado) if estados[estado] else None),
         "tom": _TONS[estado]} for estado, rotulo in ESTADOS_PEDIDO
    ]
    recentes = sorted(dias)[-14:]
    maior_dia = max((dias[d] for d in recentes), default=0)
    por_dia = [_ponto(d.strftime("%d/%m/%Y"), dias[d], maior_dia, link(dia=d.isoformat())) for d in recentes]

    top = sorted(responsaveis, key=lambda r: (-responsaveis[r], str(r)))[:8]
    # Não exponha nome de parceiro que a própria sessão não pode ler.
    nomes = {}
    if top:
        from ..orm import AccessError

        try:
            nomes = {r["id"]: r["nome"] for r in env["core.parceiro"]._select(Filter.in_("id", top), None, None, None)}
        except AccessError:
            pass
    maior_resp = max((responsaveis[r] for r in top), default=0)
    por_resp = [_ponto(nomes.get(r) or "Responsável sem acesso", responsaveis[r], maior_resp,
                       link(responsavel=str(r)) if r in nomes else None) for r in top]
    return {
        "cards": cards,
        "graficos": [
            {"titulo": "Pedidos por situação", "tipo": "pizza", "itens": por_estado if quantidade else []},
            {"titulo": "Pedidos por dia • últimos 14 dias com movimento", "tipo": "linha", "itens": por_dia},
            {"titulo": f"{grupo} por volume de pedidos • até 8", "tipo": "barra", "itens": por_resp},
        ],
    }
