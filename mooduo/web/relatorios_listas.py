"""Relatórios das listas (botão Imprimir): venda, compra, catálogo, estoque, financeiro e serviços.

Cada relatório é registrado por modelo (``RELATORIOS`` ou ``registrar``) e recebe uma ``Selecao``: as linhas marcadas
na lista (campo ``ids``), as do filtro atual da lista ou o registro aberto no formulário.
"Imprimir" abre uma página de impressão no layout da empresa (logo e cores), com "Imprimir" (navegador) e
"Baixar PDF" (o mesmo documento em PDF, gerado no servidor). Tudo roda no ``env`` da sessão: empresa ativa e RLS.
"""

from __future__ import annotations

import html
import re
import uuid
from decimal import Decimal

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, Response

from mooduo.orm import AccessError, Filter
from mooduo.orm.custo_entrada_lab import MODELOS_FINANCEIROS_RESTRITOS
from mooduo.orm.operacoes import modo_lab, leitura_economica_parcial_no_lab
from mooduo.orm.politica_custo import VER_CUSTO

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


LIMITE = 5000


class Selecao(list):
    """Ids que o relatório usa, com a origem: ``selecao`` (marcados na lista), ``filtro`` (o que a lista mostra),
    ``registro`` (o formulário) ou ``cadastro`` (tudo). Selecao explícita vazia é "nenhum registro", não "tudo"."""

    def __init__(self, ids=(), origem: str = "selecao", total: int | None = None):
        super().__init__(str(i) for i in ids)
        self.origem = origem
        self.total = total if total is not None else len(self)

    @property
    def explicita(self) -> bool:
        return self.origem != "cadastro"


def _registros(env, model: str, ids: list[str], ordem: str | None = None) -> list:
    cls = env[model]
    uuids = _ids_validos(ids)
    compra_lab = model == "compra.pedido" and modo_lab(env.conn)
    if compra_lab:
        _exigir_custo(env)
        if ids and (len(uuids) != len(ids) or len(set(uuids)) != len(ids) or len(ids) > LIMITE):
            raise AccessError("Seleção inválida para relatório de compras.")
    if uuids or getattr(ids, "explicita", False):
        dom = Filter.in_("id", uuids)
    else:
        dom = Filter.TRUE
    recs = list(cls.search(dom, order=ordem or None, limit=LIMITE))
    if compra_lab:
        if uuids and len(recs) != len(uuids):
            raise AccessError("Alguma compra está fora do recorte permitido.")
        if any(r.company_id != env.company_id for r in recs):
            raise AccessError("Relatório de compras somente da empresa ativa.")
    return recs


_ORIGENS = {"selecao": "selecionados na lista", "filtro": "conforme o filtro da lista", "registro": "este registro",
            "cadastro": "todo o cadastro"}


def _marcado(ids: list[str]) -> str:
    origem = getattr(ids, "origem", None)
    if origem in _ORIGENS:
        return _ORIGENS[origem]
    return "selecionados na lista" if ids else "todo o cadastro"


def _exigir_custo(env):
    if modo_lab(env.conn) and not leitura_economica_parcial_no_lab(env, VER_CUSTO):
        raise AccessError("Este relatório contém custos. Solicite a permissão de consulta de custo.")


def _linha_custo(env, produto):
    """Cálculo nativo só depois de verificar origem persistida e leitura atual."""
    if modo_lab(env.conn):
        _exigir_custo(env)
        if not produto:
            raise AccessError("Produto indisponível para relatório de custo.")
        row = produto.read()[0]
        if row.get("company_id") != env.company_id or "valor_compra" not in row:
            raise AccessError("Relatório de custo disponível apenas para produtos da empresa de origem ativa.")
    return produto._records[0]


# --------------------------------------------------------------------------- vendas e compras
def _itens_documento(env, item_model, pedido):
    dom = Filter.eq("pedido_id", pedido.id)
    if item_model != "compra.item" or not modo_lab(env.conn):
        return env[item_model].search(dom, limit=5000)
    _exigir_custo(env)
    if pedido.company_id != env.company_id:
        raise AccessError("Relatório de compras somente da empresa ativa.")
    itens = env[item_model].search(dom, limit=5001)
    # Uma grade mascarada por ACL, de outra origem ou truncada não deve
    # virar um total aparentemente correto.
    total = env.conn.execute(
        "SELECT count(*) FROM compra_item WHERE pedido_id=%s", (pedido.id,)).fetchone()[0]
    if len(itens) != total or total > 5000 or any(it.company_id != env.company_id for it in itens):
        raise AccessError("Itens da compra fora do recorte autorizado.")
    return itens


def _total_documento(env, item_model: str, pedido) -> Decimal:
    """Total do pedido: itens (quantidade × preço, com desconto do item) com o desconto do pedido."""
    total = ZERO
    for it in _itens_documento(env, item_model, pedido):
        bruto = Decimal(str(it.quantidade or 0)) * Decimal(str(it.preco_unitario or 0))
        total += bruto * (UM - Decimal(str(it.desconto or 0)) / CEM)
    desc = Decimal(str(_campo(pedido, "desconto_percentual") or 0))
    return total * (UM - desc / CEM)


def _linhas_documento(env, item_model: str, pedido) -> list[tuple]:
    out = []
    for it in _itens_documento(env, item_model, pedido):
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

    _exigir_custo(env)
    recs = _registros(env, "compra.pedido", ids)
    agreg: dict = {}
    for p in recs:
        for it in _itens_documento(env, "compra.item", p):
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
        row = _linha_custo(env, prod)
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

    _exigir_custo(env)
    recs = _produtos(env, ids)
    linhas = []
    for p in recs:
        row = _linha_custo(env, p)
        linhas.append([p.sku or "", p.nome or "", (_campo(p, "uom") or "").upper(),
                       _brl(preco_venda_atual(row)), _brl(calc_custo(row))])
    return _tabela(["Código", "Produto", "UN", "Preço de venda", "Custo"], linhas, None, {3, 4}), len(recs)


def _cat_cadastro(env, ids):
    if modo_lab(env.conn):
        raise AccessError("Relatório cadastral indisponível enquanto os campos relacionados são revisados no laboratório.")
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

    from ..orm.custo_estoque_lab import exigir_valorizacao

    exigir_valorizacao(env)
    recs = _produtos(env, ids)
    linhas, total = [], ZERO
    for p in recs:
        saldo = _saldo(env, p.id)
        if saldo == ZERO:
            continue
        custo = Decimal(str(calc_custo(_linha_custo(env, p))))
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

def _registrar_modulos() -> None:
    """Relatórios que moram em arquivos próprios (serviços); a comissão do salão continua registrada acima."""
    from .relatorios_servicos import registrar_todos

    registrar_todos()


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


def registrar(model: str, chave: str, rotulo: str, construtor) -> None:
    """Registra (ou troca) um relatório do menu Imprimir do modelo. ``construtor(env, ids) -> (tabela_html, qtd)``;
    ``ids`` é uma ``Selecao``. Módulos chamam ao carregar; a mesma chave substitui a anterior."""
    lista = RELATORIOS.setdefault(model, [])
    for n, item in enumerate(lista):
        if item[0] == chave:
            lista[n] = (chave, rotulo, construtor)
            return
    lista.append((chave, rotulo, construtor))


def relatorios_do_modelo(model: str) -> list:
    return list(RELATORIOS.get(model, []))


def _rotulo(model: str, chave: str, rotulo: str, ramo: str) -> str:
    return ROTULOS_RAMO.get(ramo or "", {}).get((model, chave), rotulo)


def opcoes_lista(model: str, ramo: str = "", *, env=None) -> list[tuple[str, str]]:
    """(endereço, rótulo) dos relatórios do modelo, para o menu Imprimir da lista (com os termos do ramo da empresa)."""
    return [(f"/relatorios/lista/{model}/{chave}", _rotulo(model, chave, rotulo, ramo))
            for chave, rotulo, _f in RELATORIOS.get(model, []) if _oferecer(env, model, chave)]


def _oferecer(env, model, chave):
    if env is None or not modo_lab(env.conn):
        return True
    if model in MODELOS_FINANCEIROS_RESTRITOS:
        # O relatório legado lê registros íntegros e relações, não a projeção
        # econômica autorizada. O direito agregado de saldos não reabre detalhes.
        return False
    if model == "core.produto":
        if chave == "cadastro" or chave not in {"precos", "minimo"}:
            return False
    if (model, chave) == ("estoque", "inventario"):
        from ..orm.custo_estoque_lab import permite_valorizacao

        return permite_valorizacao(env)
    if model == "compra.pedido":
        # Relatórios nativos de totais auditados; fichas/customizados não.
        return chave in {"pedidos", "por_fornecedor", "produtos"} and leitura_economica_parcial_no_lab(env, VER_CUSTO)
    if (model, chave) == ("core.produto", "precos"):
        return leitura_economica_parcial_no_lab(env, VER_CUSTO)
    return True


def opcoes_estoque(env=None) -> list[tuple[str, str]]:
    return [(f"/relatorios/estoque/{chave}", rotulo) for chave, rotulo, _f in ESTOQUE if _oferecer(env, "estoque", chave)]


def _nome_arquivo(titulo: str) -> str:
    """Nome do PDF sem acento nem barra, ex.: 'Pedidos de compra' → 'Pedidos_de_compra.pdf'."""
    import unicodedata

    base = unicodedata.normalize("NFKD", titulo).encode("ascii", "ignore").decode()
    base = re.sub(r"[^A-Za-z0-9]+", "_", base).strip("_") or "relatorio"
    return base + ".pdf"


def _folha() -> dict:
    """A4 paisagem (cabem as colunas), margens de relatório."""
    folha = dict(ler_folha(None))
    folha["width"], folha["height"] = folha["height"], folha["width"]
    folha["margins"] = {"top": 12, "right": 12, "bottom": 14, "left": 12}
    return folha


def _documento_pdf(lay: dict, corpo: str, titulo: str) -> str:
    """HTML completo do relatório para o PDF: página A4 paisagem, CSS do layout embutido (o WeasyPrint não lê /static)."""
    import html as _html
    from pathlib import Path

    folha = _folha()
    css_layout = (Path(__file__).resolve().parent / "static" / "relatorio.css").read_text(encoding="utf-8")
    return ('<!doctype html><html lang="pt-BR"><head><meta charset="utf-8">'
            f'<title>{_html.escape(titulo)}</title>'
            f'<style>{css_layout}</style><style>{css_pagina(folha)}</style>'
            f'<style>{_ESTILO_TABELA}</style></head><body>{artigo(lay, corpo, folha)}</body></html>')


def _aviso_limite(sel) -> str:
    total = getattr(sel, "total", 0) or 0
    if total > LIMITE:
        return (f'<p class="rel-resumo"><b>Atenção:</b> o filtro tem {total} registros; o relatório mostra os primeiros '
                f'{LIMITE}. Filtre mais a lista para ver todos.</p>')
    return ""


def montar_corpo(env, titulo: str, construtor, sel) -> str:
    """Corpo do relatório (título, resumo, aviso de limite e a tabela) para a página e para o PDF."""
    tabela, quantidade = construtor(env, sel)
    return f"<h2>{_e(titulo)}</h2>" + _resumo(quantidade, _marcado(sel)) + _aviso_limite(sel) + tabela


def _pdf(lay: dict, corpo: str, titulo: str) -> Response:
    from weasyprint import HTML

    pdf = HTML(string=_documento_pdf(lay, corpo, titulo)).write_pdf()
    return Response(pdf, media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{_nome_arquivo(titulo)}"',
                             "Cache-Control": "private, no-store"})


def _volta(valor, padrao: str) -> str:
    """Endereço de volta só dentro do sistema (caminho absoluto, sem outro domínio)."""
    v = str(valor or "")
    return v if v.startswith("/") and not v.startswith("//") and "\\" not in v else padrao


def _achar(lista, chave: str):
    return next((x for x in lista if x[0] == chave), None)


def _cfg_lista(model: str) -> dict | None:
    """Config da lista do modelo (quem imprime é quem vê a lista). Modelo sem lista não imprime."""
    from ..orm import registry
    from .records import CONFIG, config_for

    if model not in registry or (model not in CONFIG and not model.startswith("x_")):
        return None
    return config_for(model)


def _bloqueio(request: Request, ctx: dict, cfg: dict):
    from .records import _admin_block

    return _admin_block(request, ctx, cfg)


def _selecao(request: Request, env, model: str, ids: list[str]) -> Selecao:
    """Marcados na lista; sem marcação, o que a lista mostra: a mesma busca, filtros, período e recortes da tela
    (``records.consulta_da_lista``, a mesma da exportação), lidos da query string que a lista manda."""
    validos = _ids_validos(ids)
    if ids and model in {"core.produto", "compra.pedido"} and modo_lab(env.conn):
        if len(validos) != len(ids) or len(set(validos)) != len(ids) or len(ids) > LIMITE:
            raise AccessError("Seleção inválida para o relatório.")
        from .records import consulta_da_lista

        qp = request.query_params
        dom, _spec = consulta_da_lista(request, env, model, qp.get("q") or "", list(qp.getlist("f")))
        if env[model].search_count(Filter.and_(dom, Filter.in_("id", validos))) != len(validos):
            raise AccessError("Algum registro marcado está fora do recorte permitido.")
    if validos:
        return Selecao(validos, "selecao")
    from .records import consulta_da_lista

    qp = request.query_params
    dom, _spec = consulta_da_lista(request, env, model, qp.get("q") or "", list(qp.getlist("f")))
    total = env[model].search_count(dom)
    return Selecao([r.id for r in env[model].search(dom, limit=LIMITE)], "filtro", total)


def _render_pagina(request: Request, ctx: dict, *, titulo: str, lay: dict, corpo: str, acao_pdf: str, ids: list,
                   rotulo: str, voltar: str, outras: list | None = None) -> HTMLResponse:
    from .app import render

    folha = _folha()
    resposta = render(request, "relatorio_lista_pagina.html", ctx, titulo=titulo, rotulo=rotulo, voltar=voltar,
                  folha_html=artigo(lay, corpo, folha), css_pagina=css_pagina(folha) + _ESTILO_TABELA,
                  acao_pdf=acao_pdf, ids=[str(i) for i in ids], outras=outras or [])
    resposta.headers["Cache-Control"] = "private, no-store"
    return resposta


def _proibido(exc):
    return HTMLResponse(_e(str(exc)), status_code=403, headers={"Cache-Control": "private, no-store"})


def _erro(request: Request, exc: Exception, destino: str):
    from fastapi.responses import RedirectResponse

    from .app import friendly_error, toast

    toast(request, "error", friendly_error(exc))
    return RedirectResponse(destino, status_code=303)


def _qs(request: Request) -> str:
    return ("?" + request.url.query) if request.url.query else ""


def _relatorio_lista(request: Request, model: str, chave: str, ids: list[str], back: str | None, pdf: bool):
    from fastapi.responses import RedirectResponse

    from .app import toast

    item = _achar(RELATORIOS.get(model, []), chave)
    cfg = _cfg_lista(model)
    if item is None or cfg is None:
        return HTMLResponse("Relatório não existe para este cadastro.", status_code=404)
    ctx = load_context(request)
    bloqueado = _bloqueio(request, ctx, cfg)
    if bloqueado is not None:
        return bloqueado
    voltar = _volta(back, cfg["base"])
    lab = False
    try:
        with env_of(ctx) as env:
            from ..views import ramo_do_env

            lab = modo_lab(env.conn)
            if lab and not _oferecer(env, model, chave):
                raise AccessError("Você não tem permissão para imprimir este relatório.")
            if cfg.get("antes_lista"):
                cfg["antes_lista"](env)
            titulo = _rotulo(model, chave, item[1], ramo_do_env(env))
            sel = _selecao(request, env, model, ids)
            if sel.origem == "selecao" and len(_registros(env, model, sel)) != len(sel):
                toast(request, "error", "Algum registro marcado não está mais disponível nesta empresa.")
                return RedirectResponse(voltar, status_code=303)
            corpo = montar_corpo(env, titulo, item[2], sel)
            lay = layout_efetivo(env)
    except AccessError as exc:
        return _proibido(exc) if lab else _erro(request, exc, voltar)
    except Exception as exc:  # noqa: BLE001 — erro do relatório vira aviso na lista, não página quebrada
        return _erro(request, exc, voltar)
    if pdf:
        return _pdf(lay, corpo, titulo)
    ids_pdf = list(sel) if sel.origem == "selecao" else []
    return _render_pagina(request, ctx, titulo=titulo, lay=lay, corpo=corpo,
                          acao_pdf=f"/relatorios/lista/{model}/{chave}.pdf" + _qs(request), ids=ids_pdf,
                          rotulo=cfg["title"], voltar=voltar)


@router.post("/relatorios/lista/{model}/{chave}.pdf")
async def relatorio_lista_pdf(request: Request, model: str, chave: str):
    form = await request.form()
    return _relatorio_lista(request, model, chave, [str(i) for i in form.getlist("ids")], form.get("back"), True)


@router.get("/relatorios/lista/{model}/{chave}.pdf")
def relatorio_lista_pdf_get(request: Request, model: str, chave: str):
    return _relatorio_lista(request, model, chave, [], None, True)


@router.post("/relatorios/lista/{model}/{chave}", response_class=HTMLResponse)
async def relatorio_lista_selecionados(request: Request, model: str, chave: str):
    form = await request.form()
    return _relatorio_lista(request, model, chave, [str(i) for i in form.getlist("ids")], form.get("back"), False)


@router.get("/relatorios/lista/{model}/{chave}", response_class=HTMLResponse)
def relatorio_lista(request: Request, model: str, chave: str):
    return _relatorio_lista(request, model, chave, [], request.query_params.get("back"), False)


def _relatorio_estoque(request: Request, chave: str, pdf: bool):
    item = _achar(ESTOQUE, chave)
    if item is None:
        return HTMLResponse("Relatório não existe.", status_code=404)
    ctx = load_context(request)
    lab = False
    try:
        with env_of(ctx) as env:
            lab = modo_lab(env.conn)
            if lab and not _oferecer(env, "estoque", chave):
                raise AccessError("Você não tem permissão para imprimir este relatório.")
            corpo = montar_corpo(env, item[1], item[2], Selecao((), "cadastro"))
            lay = layout_efetivo(env)
    except AccessError as exc:
        return _proibido(exc) if lab else _erro(request, exc, "/estoque")
    except Exception as exc:  # noqa: BLE001
        return _erro(request, exc, "/estoque")
    if pdf:
        return _pdf(lay, corpo, item[1])
    return _render_pagina(request, ctx, titulo=item[1], lay=lay, corpo=corpo,
                          acao_pdf=f"/relatorios/estoque/{chave}.pdf", ids=[], rotulo="Estoque", voltar="/estoque")


@router.api_route("/relatorios/estoque/{chave}.pdf", methods=["GET", "POST"])
def relatorio_estoque_pdf(request: Request, chave: str):
    return _relatorio_estoque(request, chave, True)


@router.post("/relatorios/estoque/{chave}", response_class=HTMLResponse)
def relatorio_estoque(request: Request, chave: str):
    return _relatorio_estoque(request, chave, False)


@router.get("/relatorios/estoque/{chave}", response_class=HTMLResponse)
def relatorio_estoque_get(request: Request, chave: str):
    return _relatorio_estoque(request, chave, False)


# --------------------------------------------------------------------------- formulário: Imprimir do registro
def botao_imprimir_registro(model: str, rec, botoes: list) -> list:
    """Botão "Imprimir" no formulário (``flow_buttons``). Quem já tem o seu (pedido, OS, DANFE…) fica com ele."""
    if rec is None or any(str(b.get("label") or "").startswith("Imprimir") for b in botoes):
        return botoes
    return [*botoes, {"url": f"/relatorios/registro/{model}/{rec.id}", "label": "Imprimir", "method": "get"}]


def _invisivel(el) -> bool:
    return (el.get("invisible") or "").strip().lower() in ("1", "true")


def _ficha(model: str):
    """Ficha do registro a partir da visão de formulário (a mesma que a pessoa vê): rótulo e valor de cada campo,
    separados pelas abas. Grades (itens) e arquivos ficam de fora; campo vazio não entra."""

    def construir(env, sel):
        from ..orm import fields as F
        from .records import _visao
        from .renderer import ListHelper, nested_fields

        recs = _registros(env, model, sel)
        if not recs:
            return _tabela(["Campo", "Valor"], []), 0
        root, _p, _e = _visao(env, model, "form")
        cls = type(recs[0])
        L = ListHelper(env, cls, names={}, active_company="")
        lab = model == "core.produto" and modo_lab(env.conn)
        partes = []
        for rec in recs:
            if lab:
                from copy import deepcopy
                from .custo_form_lab import preparar

                raiz = deepcopy(root)
                row, _ = preparar(env, cls, raiz, rec=rec)
            else:
                raiz, row = root, rec._records[0]
            aninhados = nested_fields(raiz)
            linhas, vistos = [], set()

            def andar(el, aba):
                for filho in list(el):
                    if _invisivel(filho):
                        continue
                    if filho.tag == "page":
                        andar(filho, filho.get("string") or aba)
                        continue
                    if filho.tag == "field" and filho not in aninhados:
                        nome = filho.get("name")
                        fld = cls._fields.get(nome)
                        if (fld is None or nome in vistos or isinstance(fld, (F.One2many, F.Binary))
                                or nome in ("id", "company_id")):
                            continue
                        vistos.add(nome)
                        valor = L.display(row, nome, filho.get("widget"))
                        if valor not in ("", None):
                            linhas.append((aba, filho.get("string") or fld.string or nome, valor))
                        continue
                    andar(filho, aba)

            andar(raiz, "")
            corpo, aba_atual = [], None
            for aba, rotulo, valor in linhas:
                if aba and aba != aba_atual:
                    corpo.append([f"— {aba} —", ""])
                    aba_atual = aba
                corpo.append([rotulo, valor])
            if len(recs) > 1:
                partes.append(f"<h3>{_e(rec.display_name)}</h3>")
            partes.append(_tabela(["Campo", "Valor"], corpo))
        return "".join(partes), len(recs)

    return construir


def _relatorio_registro(request: Request, model: str, rid: str, chave: str, pdf: bool):
    from fastapi.responses import RedirectResponse

    from .app import toast

    cfg = _cfg_lista(model)
    validos = _ids_validos([rid])
    if cfg is None or not validos:
        return HTMLResponse("Registro não encontrado.", status_code=404)
    item = ("ficha", "Ficha", _ficha(model)) if chave == "ficha" else _achar(RELATORIOS.get(model, []), chave)
    if item is None:
        return HTMLResponse("Relatório não existe para este cadastro.", status_code=404)
    ctx = load_context(request)
    bloqueado = _bloqueio(request, ctx, cfg)
    if bloqueado is not None:
        return bloqueado
    destino = f"{cfg['base']}/{validos[0]}"
    sel = Selecao(validos, "registro")
    lab = False
    try:
        with env_of(ctx) as env:
            from ..views import ramo_do_env

            lab = modo_lab(env.conn)
            if lab and (chave != "ficha" or model == "compra.pedido") and not _oferecer(env, model, chave):
                raise AccessError("Você não tem permissão para imprimir este relatório.")
            recs = _registros(env, model, sel)
            if not recs:
                toast(request, "error", "Registro não encontrado nesta empresa.")
                return RedirectResponse(cfg["base"], status_code=303)
            nome = recs[0].display_name
            ramo = ramo_do_env(env)
            titulo = f"{(cfg.get('one') or 'registro').capitalize()} {nome}" if chave == "ficha" else \
                f"{_rotulo(model, chave, item[1], ramo)} · {nome}"
            corpo = montar_corpo(env, titulo, item[2], sel)
            lay = layout_efetivo(env)
            outras_opcoes = [(c, r) for c, r, _f in RELATORIOS.get(model, [])
                              if c != chave and _oferecer(env, model, c)]
    except AccessError as exc:
        return _proibido(exc) if lab else _erro(request, exc, destino)
    except Exception as exc:  # noqa: BLE001
        return _erro(request, exc, destino)
    if pdf:
        return _pdf(lay, corpo, titulo)
    base = f"/relatorios/registro/{model}/{validos[0]}"
    outras = [(f"{base}/ficha", "Ficha")] if chave != "ficha" and not (lab and model == "compra.pedido") else []
    outras += [(f"{base}/{c}", _rotulo(model, c, r, ramo)) for c, r in outras_opcoes]
    return _render_pagina(request, ctx, titulo=titulo, lay=lay, corpo=corpo, acao_pdf=f"{base}/{chave}.pdf", ids=[],
                          rotulo=nome, voltar=destino, outras=outras)


@router.api_route("/relatorios/registro/{model}/{rid}/{chave}.pdf", methods=["GET", "POST"])
def relatorio_registro_pdf(request: Request, model: str, rid: str, chave: str):
    return _relatorio_registro(request, model, rid, chave, True)


@router.get("/relatorios/registro/{model}/{rid}/{chave}", response_class=HTMLResponse)
def relatorio_registro_outro(request: Request, model: str, rid: str, chave: str):
    return _relatorio_registro(request, model, rid, chave, False)


@router.get("/relatorios/registro/{model}/{rid}", response_class=HTMLResponse)
def relatorio_registro(request: Request, model: str, rid: str):
    return _relatorio_registro(request, model, rid, "ficha", False)


_registrar_modulos()
