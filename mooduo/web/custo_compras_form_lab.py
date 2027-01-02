"""Ficha operacional de compra somente leitura no laboratório.

Reusa a arquitetura nativa e a grade, sem snapshots, totais, ações ou
caminhos de edição. A autorização de ver custo não libera este canal
até a revisão dos totais, ações e dependências.
"""
from types import SimpleNamespace

from ..orm import AccessError, Filter, fields as F
from ..orm.custo_compras_lab import ITEM, PEDIDO
from ..orm.operacoes import modo_lab
from .custo_compras_lista_lab import permitido, projetar
from .renderer import FormHelper, GridHelper

_CAB = frozenset(("nome", "parceiro_id", "comprador_id", "ref", "data",
                  "condicao_id", "forma_pagamento_id", "origem", "estado"))
_LINHAS = frozenset(("produto_id", "descricao", "quantidade"))
_RELACOES = frozenset(("core.parceiro", "core.produto", "pgto.forma", "pgto.condicao"))
_LAYOUT = frozenset(("sheet", "group", "notebook", "page", "div", "h1"))


def ativo(env, model):
    return model in (PEDIDO, ITEM) and modo_lab(env.conn)


def negar_mutacao(env, model):
    if ativo(env, model):
        raise AccessError("A ficha de compras está somente para consulta neste recorte.")


def _campo(cls, nome, permitidos):
    fld = cls._fields.get(nome)
    return (nome in permitidos and permitido(cls, nome)
            and (not isinstance(fld, (F.Many2many, F.One2many, F.Binary, F.Json)))
            and (not isinstance(fld, F.Many2one) or fld.comodel in _RELACOES))


def _atributos(el, permitidos):
    for k in list(el.attrib):
        if k not in permitidos:
            del el.attrib[k]


def _podar(pai, cls, child):
    for el in list(pai):
        nome = el.get("name")
        if el.tag == "field":
            if nome == "item_ids":
                fld = cls._fields.get(nome)
                lst = el.find("list")
                if not isinstance(fld, F.One2many) or fld.comodel != ITEM or fld.custom or lst is None:
                    pai.remove(el)
                    continue
                _atributos(el, {"name", "string"})
                el.set("readonly", "1")
                for x in list(el):
                    if x is not lst:
                        el.remove(x)
                _atributos(lst, set())
                for c in list(lst):
                    if c.tag != "field" or not _campo(child, c.get("name"), _LINHAS):
                        lst.remove(c)
                    else:
                        _atributos(c, {"name", "string"})
                        c.set("readonly", "1")
                        for x in list(c):
                            c.remove(x)
                if not len(lst):
                    pai.remove(el)
            elif _campo(cls, nome, _CAB):
                _atributos(el, {"name", "string", "help", "nolabel"})
                el.set("readonly", "1")
                for x in list(el):
                    el.remove(x)
            else:
                pai.remove(el)
        elif el.tag in _LAYOUT:
            # Não liberar conteúdo cuja visibilidade depende de campo omitido.
            if el.get("invisible") or el.get("showif") or el.get("widget"):
                pai.remove(el)
                continue
            _atributos(el, {"name", "string", "class"})
            if el.get("class") not in (None, "oe_title"):
                el.attrib.pop("class")
            _podar(el, cls, child)
            if not len(el):
                pai.remove(el)
        else:
            pai.remove(el)


def preparar(env, cls, root, rec):
    if cls._name != PEDIDO or not rec or not env.company_id or env.company_id not in env.company_ids:
        raise AccessError("Ficha de compra indisponível neste recorte.")
    row = projetar(rec)[0]._records[0]
    if row.get("company_id") != env.company_id:
        raise AccessError("Ficha de compra indisponível nesta empresa.")
    # Nova leitura por ACL/RLS e pedido/empresa explícitos. Nunca enviar
    # raw rows da grade nem aceitar IDs de linhas vindos do formulário.
    itens = env[ITEM].search(Filter.and_(Filter.eq("pedido_id", rec.id),
                                          Filter.eq("company_id", env.company_id)), limit=5001)
    total = env.conn.execute("SELECT count(*) FROM compra_item WHERE pedido_id=%s", (rec.id,)).fetchone()[0]
    if len(itens) != total or total > 5000:
        raise AccessError("Itens da compra fora do recorte autorizado.")
    linhas = [dict(i._records[0]) for i in projetar(itens)]
    child = type(env[ITEM])
    linhas = [{n: v for n, v in linha.items() if n == "id" or _campo(child, n, _LINHAS)}
              for linha in linhas]
    _podar(root, cls, child)
    row = {n: v for n, v in row.items() if n in ("id", "company_id") or _campo(cls, n, _CAB)}
    row["item_ids"] = [i["id"] for i in linhas]
    return row, linhas


class GradeConsulta(GridHelper):
    def lines(self):
        return self.R.linhas


class FichaConsulta(FormHelper):
    def grid(self, el):
        cache = self.__dict__.setdefault("_grids", {})
        nome = el.get("name")
        if nome not in cache:
            cache[nome] = GradeConsulta(self, el)
        return cache[nome]

    def rel_meta(self, model):
        # As rotas relacionadas/edição não foram aprovadas neste recorte.
        return {"novo": None}

    def readonly(self, el):
        return True


def registro_apresentacao(row):
    return SimpleNamespace(id=row["id"], estado=row.get("estado"),
                           display_name=row.get("nome") or (
                               f"Rascunho {row['ref']}" if row.get("ref") else "Rascunho"))
