"""Relatórios das listas (botão Imprimir): venda, compra, catálogo, estoque, financeiro e serviços.

Cada relatório recebe as linhas marcadas na lista (campo ``ids``) ou, sem marcação, o cadastro inteiro.
A página sai no layout da empresa (logo e cores) e imprime pelo navegador (Ctrl+P → Salvar como PDF).
"""

from __future__ import annotations

import html
import re
import uuid
from decimal import Decimal

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, Response

from mooduo.orm import Filter

from ..addons.mooduo_settings.relatorio import artigo, css_pagina, layout_efetivo, ler_folha
from .app import env_of, load_context

router = APIRouter()
ZERO = Decimal("0")
UM = Decimal("1")
CEM = Decimal("100")


# --------------------------------------------------------------------------- formatação
_ESTILO_TABELA = (
    ".rel-tab{width:100%;border-collapse:collapse;font-size:11px}"
    ".rel-tab th,.rel-tab td{border-bottom:1px solid #d9d9d9;padding:5px 9px;text-align:left;vertical-align:top}"
    ".rel-tab th{font-weight:600;background:#f2f2f2;white-space:nowrap}"
    ".rel-tab .num{text-align:right;white-space:nowrap}"
    ".rel-tab tfoot th{border-top:2px solid #333;font-weight:700}"
    ".rel-resumo{font-size:11px;color:#555;margin:4px 0 10px}"
)


def _e(v) -> str:
    return html.escape("" if v is None else str(v))


def _brl(v) -> str:
    return "R$ " + f"{Decimal(str(v or 0)):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _qtd(v) -> str:
    txt = f"{Decimal(str(v or 0)):,.3f}".rstrip("0").rstrip(".")
    return txt.replace(",", "X").replace(".", ",").replace("X", ".")


def _data(d) -> str:
    return d.strftime("%d/%m/%Y") if d else ""


def _campo(rec, nome: str):
    """Valor de um campo do registro, ou None se o cadastro não tem esse campo."""
    return getattr(rec, nome) if nome in type(rec)._fields else None


def _nome(rec) -> str:
    return rec.display_name if rec else ""


def _ref(env, rec, campo: str) -> str:
    """Nome do registro ligado por um campo de relação (many2one) do registro."""
    cid = _campo(rec, campo)
    f = type(rec)._fields.get(campo)
    if not cid or f is None:
        return ""
    return env[f.comodel].browse([cid]).display_name


def _tabela(cabecalho: list[str], linhas: list[list], totais: list | None = None, alinhar_direita: set[int] = frozenset()) -> str:
    def celula(i, v, tag="td"):
        classe = ' class="num"' if i in alinhar_direita else ""
        return f"<{tag}{classe}>{_e(v)}</{tag}>"

    cab = "".join(f'<th{" class=num" if i in alinhar_direita else ""}>{_e(c)}</th>' for i, c in enumerate(cabecalho))
    corpo = "".join("<tr>" + "".join(celula(i, v) for i, v in enumerate(linha)) + "</tr>" for linha in linhas)
    if not linhas:
        corpo = f'<tr><td colspan="{len(cabecalho)}">Nenhum registro.</td></tr>'
    rodape = ""
    if totais:
        rodape = "<tfoot><tr>" + "".join(celula(i, v, "th") for i, v in enumerate(totais)) + "</tr></tfoot>"
    return f'<table class="rel-tab"><thead><tr>{cab}</tr></thead><tbody>{corpo}</tbody>{rodape}</table>'


def _resumo(linhas: int, cadastro: str) -> str:
    return f'<p class="rel-resumo">{linhas} registro(s) · {_e(cadastro)}</p>'


# --------------------------------------------------------------------------- seleção
def _ids_validos(ids: list[str]) -> list[uuid.UUID]:
    out = []
    for i in ids:
        try:
            out.append(uuid.UUID(str(i)))
        except ValueError:
            continue
    return out


def _registros(env, model: str, ids: list[str], ordem: str | None = None) -> list:
    cls = env[model]
    uuids = _ids_validos(ids)
    if uuids:
        dom = Filter.in_("id", uuids)
    else:
        dom = Filter.TRUE
    return list(cls.search(dom, order=ordem or None, limit=5000))


def _marcado(ids: list[str]) -> str:
    return "selecionados na lista" if ids else "todo o cadastro"


# --------------------------------------------------------------------------- vendas e compras
def _total_documento(env, item_model: str, pedido) -> Decimal:
    """Total do pedido: itens (quantidade × preço, com desconto do item) com o desconto do pedido."""
    total = ZERO
    for it in env[item_model].search(Filter.eq("pedido_id", pedido.id), limit=5000):
        bruto = Decimal(str(it.quantidade or 0)) * Decimal(str(it.preco_unitario or 0))
        total += bruto * (UM - Decimal(str(it.desconto or 0)) / CEM)
    desc = Decimal(str(_campo(pedido, "desconto_percentual") or 0))
    return total * (UM - desc / CEM)


def _linhas_documento(env, item_model: str, pedido) -> list[tuple]:
    out = []
    for it in env[item_model].search(Filter.eq("pedido_id", pedido.id), limit=5000):
        bruto = Decimal(str(it.quantidade or 0)) * Decimal(str(it.preco_unitario or 0))
        liq = bruto * (UM - Decimal(str(it.desconto or 0)) / CEM)
        produto = _nome(it.produto_id and env["core.produto"].browse([it.produto_id])) if it.produto_id else (it.descricao or "")
        out.append((produto, Decimal(str(it.quantidade or 0)), liq))
    return out


def _doc_pedidos(env, model: str, item_model: str, titulo_pessoa: str, ids, pessoa_campo: str):
    recs = _registros(env, model, ids, "data desc, nome")
    linhas, total = [], ZERO
    for p in recs:
        t = _total_documento(env, item_model, p)
        total += t
        linhas.append([p.nome or "", _data(_campo(p, "data")), _ref(env, p, pessoa_campo),
                       _ref(env, p, "vendedor_id") if model == "venda.pedido" else _ref(env, p, "comprador_id"),
                       _campo(p, "estado") or "", _brl(t)])
    cab = ["Número", "Data", titulo_pessoa, "Vendedor" if model == "venda.pedido" else "Comprador", "Situação", "Total"]
    return _tabela(cab, linhas, ["", "", "", "", f"{len(recs)} pedido(s)", _brl(total)], {5}), len(recs)


def _doc_por_pessoa(env, model: str, item_model: str, pessoa_campo: str, rotulo: str, ids):
    recs = _registros(env, model, ids)
    grupos: dict[str, list] = {}
    for p in recs:
        grupos.setdefault(_ref(env, p, pessoa_campo) or "(sem " + rotulo.lower() + ")", []).append(p)
    linhas, total_geral, total_qtd = [], ZERO, 0
    for nome, peds in sorted(grupos.items(), key=lambda kv: -sum((_total_documento(env, item_model, x) for x in kv[1]), ZERO)):
        t = sum((_total_documento(env, item_model, x) for x in peds), ZERO)
        total_geral += t
        total_qtd += len(peds)
        linhas.append([nome, len(peds), _brl(t)])
    return _tabela([rotulo, "Pedidos", "Total"], linhas, ["Total geral", total_qtd, _brl(total_geral)], {1, 2}), len(recs)


def _doc_por_produto(env, item_model: str, ids, model: str):
    recs = _registros(env, model, ids)
    agreg: dict[str, list] = {}
    for p in recs:
        for produto, qtd, valor in _linhas_documento(env, item_model, p):
            a = agreg.setdefault(produto or "(sem produto)", [ZERO, ZERO])
            a[0] += qtd
            a[1] += valor
    linhas = [[k, _qtd(v[0]), _brl(v[1])] for k, v in sorted(agreg.items(), key=lambda kv: -kv[1][1])]
    total = sum((v[1] for v in agreg.values()), ZERO)
    return _tabela(["Produto", "Quantidade", "Valor"], linhas, ["Total", "", _brl(total)], {1, 2}), len(recs)


def _compra_produtos_precos(env, ids):
    """Itens comprados por produto, com os preços do cadastro: compra, custo, venda varejo e atacado."""
    from ..addons.mooduo_catalogo.campos import calc_custo

    recs = _registros(env, "compra.pedido", ids)
    agreg: dict = {}
    for p in recs:
        for it in env["compra.item"].search(Filter.eq("pedido_id", p.id), limit=5000):
            if not it.produto_id:
                continue
            a = agreg.setdefault(it.produto_id, [ZERO, ZERO])
            qtd = Decimal(str(it.quantidade or 0))
            bruto = qtd * Decimal(str(it.preco_unitario or 0))
            a[0] += qtd
            a[1] += bruto * (UM - Decimal(str(it.desconto or 0)) / CEM)
    linhas, total = [], ZERO
    for pid, (qtd, valor) in sorted(agreg.items(), key=lambda kv: -kv[1][1]):
        prod = env["core.produto"].browse([pid])
        row = prod._records[0]
        total += valor
        linhas.append([
            prod.sku or "", prod.nome or "", _qtd(qtd),
            _brl(_campo(prod, "valor_compra")),
            _brl(calc_custo(row)),
            _brl(_campo(prod, "preco_base")),
            _brl(_campo(prod, "preco_atacado")),
            _brl(valor),
        ])
    cab = ["Código", "Produto", "Qtd. comprada", "Valor de compra", "Custo", "Venda varejo", "Venda atacado", "Total comprado"]
    return _tabela(cab, linhas, ["", "Total", "", "", "", "", "", _brl(total)], {2, 3, 4, 5, 6, 7}), len(linhas)


def _venda_comissoes(env, ids):
    recs = _registros(env, "venda.pedido", ids)
    grupos: dict[str, list] = {}
    for p in recs:
        grupos.setdefault(_ref(env, p, "vendedor_id") or "(sem vendedor)", []).append(p)
    linhas, tv, tc = [], ZERO, ZERO
    for nome, peds in sorted(grupos.items()):
        vendido = sum((_total_documento(env, "venda.item", x) for x in peds), ZERO)
        comissao = sum((Decimal(str(_campo(x, "comissao_valor") or 0)) for x in peds), ZERO)
        tv += vendido
        tc += comissao
        linhas.append([nome, len(peds), _brl(vendido), _brl(comissao)])
    return _tabela(["Vendedor", "Pedidos", "Vendido", "Comissão"], linhas, ["Total", "", _brl(tv), _brl(tc)], {1, 2, 3}), len(recs)


# --------------------------------------------------------------------------- catálogo e estoque
def _saldo(env, produto_id) -> Decimal:
    from ..addons.mooduo_estoque.servico import saldo

    return Decimal(str(saldo(env, produto_id)))


def _produtos(env, ids):
    return _registros(env, "core.produto", ids, "nome")


def _cat_precos(env, ids):
    from ..addons.mooduo_catalogo.campos import calc_custo
    from ..addons.mooduo_catalogo.models import preco_venda_atual

    recs = _produtos(env, ids)
    linhas = []
    for p in recs:
        row = p._records[0]
        linhas.append([p.sku or "", p.nome or "", (_campo(p, "uom") or "").upper(),
                       _brl(preco_venda_atual(row)), _brl(calc_custo(row))])
    return _tabela(["Código", "Produto", "UN", "Preço de venda", "Custo"], linhas, None, {3, 4}), len(recs)


def _cat_cadastro(env, ids):
    recs = _produtos(env, ids)
    linhas = []
    for p in recs:
        linhas.append([p.sku or "", p.nome or "", _ref(env, p, "marca_id"), _ref(env, p, "linha_id"),
                       _ref(env, p, "sublinha_id"), _ref(env, p, "categoria_id"), _campo(p, "localizacao") or ""])
    return _tabela(["Código", "Produto", "Marca", "Linha", "Sublinha", "Categoria", "Localização"], linhas), len(recs)


def _minimo(env, ids):
    recs = _produtos(env, ids)
    linhas = []
    for p in recs:
        minimo = Decimal(str(_campo(p, "estoque_minimo") or 0))
        if minimo <= ZERO:
            continue
        saldo = _saldo(env, p.id)
        if saldo <= minimo:
            linhas.append([p.sku or "", p.nome or "", _qtd(saldo), _qtd(minimo)])
    return _tabela(["Código", "Produto", "Saldo", "Mínimo"], linhas, None, {2, 3}), len(linhas)


def _estoque_inventario(env, ids):
    from ..addons.mooduo_catalogo.campos import calc_custo

    recs = _produtos(env, ids)
    linhas, total = [], ZERO
    for p in recs:
        saldo = _saldo(env, p.id)
        if saldo == ZERO:
            continue
        custo = Decimal(str(calc_custo(p._records[0])))
        valor = saldo * custo
        total += valor
        linhas.append([p.sku or "", p.nome or "", (_campo(p, "uom") or "").upper(), _qtd(saldo), _brl(custo), _brl(valor)])
    return _tabela(["Código", "Produto", "UN", "Saldo", "Custo unit.", "Valor"], linhas,
                   ["Total", "", "", "", "", _brl(total)], {3, 4, 5}), len(linhas)


# --------------------------------------------------------------------------- financeiro e serviços
def _fin_faturas(env, ids):
    recs = _registros(env, "fin.movimento", ids, "data desc, nome")
    linhas, total = [], ZERO
    for m in recs:
        v = Decimal(str(_campo(m, "valor_total") or 0))
        total += v
        linhas.append([m.nome or "", _campo(m, "tipo") or "", _ref(env, m, "parceiro_id"),
                       _data(_campo(m, "data")), _data(_campo(m, "data_vencimento")), _campo(m, "estado") or "", _brl(v)])
    return _tabela(["Documento", "Tipo", "Parceiro", "Data", "Vencimento", "Situação", "Valor"],
                   linhas, ["", "", "", "", "", f"{len(recs)} documento(s)", _brl(total)], {6}), len(recs)


def _fin_por_parceiro(env, ids):
    recs = _registros(env, "fin.movimento", ids)
    grupos: dict[str, list] = {}
    for m in recs:
        grupos.setdefault(_ref(env, m, "parceiro_id") or "(sem parceiro)", []).append(m)
    linhas, total = [], ZERO
    for nome, docs in sorted(grupos.items()):
        v = sum((Decimal(str(_campo(d, "valor_total") or 0)) for d in docs), ZERO)
        total += v
        linhas.append([nome, len(docs), _brl(v)])
    return _tabela(["Parceiro", "Documentos", "Valor"], linhas, ["Total", "", _brl(total)], {1, 2}), len(recs)


# Rótulos dos relatórios por ramo de serviços da empresa: (modelo, chave) → rótulo. Pet shop: "atendimento" e "tutor".
ROTULOS_RAMO: dict[str, dict[tuple[str, str], str]] = {
    "petshop": {("svc.ordem", "ordens"): "Atendimentos", ("svc.ordem", "por_cliente"): "Atendimentos por tutor"},
}


def _pet(env) -> bool:
    from ..views import ramo_do_env

    return ramo_do_env(env) == "petshop"


def _svc_ordens(env, ids):
    recs = _registros(env, "svc.ordem", ids, "data_entrada desc, nome")
    linhas = []
    for o in recs:
        cliente = _ref(env, o, "parceiro_id") or (_campo(o, "cliente_nome") or "")
        linhas.append([o.nome or "", cliente, _data(_campo(o, "data_entrada")), _data(_campo(o, "previsao_entrega")),
                       _ref(env, o, "situacao_id") or (_campo(o, "estado") or "")])
    return _tabela(["Número", "Tutor" if _pet(env) else "Cliente", "Entrada", "Previsão", "Situação"], linhas), len(recs)


def _svc_por_cliente(env, ids):
    recs = _registros(env, "svc.ordem", ids)
    grupos: dict[str, int] = {}
    for o in recs:
        nome = _ref(env, o, "parceiro_id") or (_campo(o, "cliente_nome") or ("(sem tutor)" if _pet(env) else "(sem cliente)"))
        grupos[nome] = grupos.get(nome, 0) + 1
    linhas = [[nome, n] for nome, n in sorted(grupos.items(), key=lambda kv: -kv[1])]
    pet = _pet(env)
    return _tabela(["Tutor" if pet else "Cliente", "Atendimentos" if pet else "Ordens"], linhas, ["Total", len(recs)], {1}), len(recs)


def _svc_comissao_profissional(env, ids):
    from .relatorios_salao import comissao_por_profissional

    return comissao_por_profissional(env, ids)


# --------------------------------------------------------------------------- registro dos relatórios
# modelo -> [(chave, rótulo, construtor(env, ids) -> (tabela_html, quantidade))]
RELATORIOS: dict[str, list] = {
    "venda.pedido": [
        ("pedidos", "Pedidos de venda", lambda env, ids: _doc_pedidos(env, "venda.pedido", "venda.item", "Cliente", ids, "parceiro_id")),
        ("por_cliente", "Vendas por cliente", lambda env, ids: _doc_por_pessoa(env, "venda.pedido", "venda.item", "parceiro_id", "Cliente", ids)),
        ("comissoes", "Comissões por vendedor", _venda_comissoes),
        ("produtos", "Itens vendidos por produto", lambda env, ids: _doc_por_produto(env, "venda.item", ids, "venda.pedido")),
    ],
    "compra.pedido": [
        ("pedidos", "Pedidos de compra", lambda env, ids: _doc_pedidos(env, "compra.pedido", "compra.item", "Fornecedor", ids, "parceiro_id")),
        ("por_fornecedor", "Compras por fornecedor", lambda env, ids: _doc_por_pessoa(env, "compra.pedido", "compra.item", "parceiro_id", "Fornecedor", ids)),
        ("produtos", "Itens comprados com preços de compra, custo e venda", _compra_produtos_precos),
    ],
    "core.produto": [
        ("precos", "Tabela de preços (venda e custo)", _cat_precos),
        ("cadastro", "Cadastro resumido (marca, linha, localização)", _cat_cadastro),
        ("minimo", "Produtos abaixo do estoque mínimo", _minimo),
    ],
    "fin.movimento": [
        ("faturas", "Faturas e lançamentos", _fin_faturas),
        ("por_parceiro", "Valores por parceiro", _fin_por_parceiro),
    ],
    "svc.ordem": [
        ("ordens", "Ordens de serviço", _svc_ordens),
        ("por_cliente", "Ordens por cliente", _svc_por_cliente),
        ("comissao_profissional", "Comissão e faturamento por profissional", _svc_comissao_profissional),
    ],
}

# estoque não é uma lista de registros: o relatório é do saldo inteiro
ESTOQUE: list = [
    ("inventario", "Inventário (saldo e valor)", _estoque_inventario),
    ("minimo", "Estoque baixo", lambda env, ids: _minimo(env, [])),
]

TITULOS = {
    "pedidos": "Pedidos", "por_cliente": "Vendas por cliente", "comissoes": "Comissões por vendedor",
    "produtos": "Itens por produto", "por_fornecedor": "Compras por fornecedor", "precos": "Tabela de preços",
    "cadastro": "Cadastro resumido", "minimo": "Estoque mínimo", "faturas": "Faturas e lançamentos",
    "por_parceiro": "Valores por parceiro", "ordens": "Ordens de serviço", "por_cliente_os": "Ordens por cliente",
    "inventario": "Inventário",
}


def opcoes_lista(model: str, ramo: str = "") -> list[tuple[str, str]]:
    """(endereço, rótulo) dos relatórios do modelo, para o menu Imprimir da lista (com os termos do ramo da empresa)."""
    trocas = ROTULOS_RAMO.get(ramo or "", {})
    return [(f"/relatorios/lista/{model}/{chave}", trocas.get((model, chave), rotulo))
            for chave, rotulo, _f in RELATORIOS.get(model, [])]


def opcoes_estoque() -> list[tuple[str, str]]:
    return [(f"/relatorios/estoque/{chave}", rotulo) for chave, rotulo, _f in ESTOQUE]


def _nome_arquivo(titulo: str) -> str:
    """Nome do PDF sem acento nem barra, ex.: 'Pedidos de compra' → 'Pedidos_de_compra.pdf'."""
    import unicodedata

    base = unicodedata.normalize("NFKD", titulo).encode("ascii", "ignore").decode()
    base = re.sub(r"[^A-Za-z0-9]+", "_", base).strip("_") or "relatorio"
    return base + ".pdf"


def _documento_pdf(lay: dict, corpo: str, titulo: str) -> str:
    """HTML completo do relatório para o PDF: página A4 paisagem, CSS do layout embutido (o WeasyPrint não lê /static)."""
    import html as _html
    from pathlib import Path

    folha = dict(ler_folha(None))
    folha["width"], folha["height"] = folha["height"], folha["width"]        # paisagem: cabem as colunas
    folha["margins"] = {"top": 12, "right": 12, "bottom": 14, "left": 12}
    css_layout = (Path(__file__).resolve().parent / "static" / "relatorio.css").read_text(encoding="utf-8")
    return ('<!doctype html><html lang="pt-BR"><head><meta charset="utf-8">'
            f'<title>{_html.escape(titulo)}</title>'
            f'<style>{css_layout}</style><style>{css_pagina(folha)}</style>'
            f'<style>{_ESTILO_TABELA}</style></head><body>{artigo(lay, corpo, folha)}</body></html>')


def _montar(request: Request, titulo_padrao: str, construtor, ids: list[str]) -> Response:
    """Gera o PDF no layout da empresa e devolve como anexo: o navegador baixa sem abrir nova aba."""
    from weasyprint import HTML

    ctx = load_context(request)
    with env_of(ctx) as env:
        tabela, quantidade = construtor(env, ids)
        lay = layout_efetivo(env)
        corpo = _resumo(quantidade, _marcado(ids)) + tabela
    documento = _documento_pdf(lay, corpo, titulo_padrao)
    pdf = HTML(string=documento).write_pdf()
    nome = _nome_arquivo(titulo_padrao)
    return Response(pdf, media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{nome}"'})


def _achar(lista, chave: str):
    return next((x for x in lista if x[0] == chave), None)


@router.post("/relatorios/lista/{model}/{chave}", response_class=HTMLResponse)
async def relatorio_lista_selecionados(request: Request, model: str, chave: str):
    form = await request.form()
    ids = [str(i) for i in form.getlist("ids")]
    return _relatorio_lista(request, model, chave, ids)


@router.get("/relatorios/lista/{model}/{chave}", response_class=HTMLResponse)
def relatorio_lista(request: Request, model: str, chave: str):
    return _relatorio_lista(request, model, chave, [])


def _relatorio_lista(request: Request, model: str, chave: str, ids: list[str]) -> HTMLResponse:
    item = _achar(RELATORIOS.get(model, []), chave)
    if item is None:
        return HTMLResponse("Relatório não existe para este cadastro.", status_code=404)
    with env_of(load_context(request)) as env:
        from ..views import ramo_do_env

        titulo = ROTULOS_RAMO.get(ramo_do_env(env), {}).get((model, chave), item[1])
    return _montar(request, titulo, item[2], ids)


@router.post("/relatorios/estoque/{chave}", response_class=HTMLResponse)
def relatorio_estoque(request: Request, chave: str):
    return _relatorio_estoque(request, chave)


@router.get("/relatorios/estoque/{chave}", response_class=HTMLResponse)
def relatorio_estoque_get(request: Request, chave: str):
    return _relatorio_estoque(request, chave)


def _relatorio_estoque(request: Request, chave: str) -> HTMLResponse:
    item = _achar(ESTOQUE, chave)
    if item is None:
        return HTMLResponse("Relatório não existe.", status_code=404)
    return _montar(request, item[1], item[2], [])
