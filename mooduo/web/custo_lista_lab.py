"""Fronteira de saída da lista e do Kanban de produtos, somente no laboratório.

A arquitetura resolvida é podada por requisição, não modifica XML persistido.
Os registros para o template são cópias projetadas; nem o grupo nem a
formatação recebem os custos da origem de outra empresa. Não é uma política
completa da ficha, de exportação, painel, Studio ou relatórios.
"""
from types import SimpleNamespace

from ..orm import AccessError
from ..orm.custo_consulta_lab import escopar_consulta
from ..orm.operacoes import leitura_economica_parcial_no_lab
from ..orm.politica_custo import Classe, classe_produto, pode_campo_produto
from ..orm.safe_api import parse_domain


def permitido(env, cls, nome, acao="ler"):
    fld = cls._fields.get(nome)
    return bool(fld and pode_campo_produto(
        nome, acao, lambda c: leitura_economica_parcial_no_lab(env, c), customizado=fld.custom))


def grupo_permitido(cls, campo):
    # O agrupamento da lista é em Python. Não deixar um grupo econômico
    # inferir valores/frequências de origens que a consulta não restringiu.
    if campo in ("empresa", "nuvem"):
        return True
    fld = cls._fields.get(campo)
    return bool(fld and fld.column and classe_produto(campo, customizado=fld.custom) is Classe.COMUM)


def limitar_busca(env, spec):
    cls = spec.cls
    spec.campos = [item for item in spec.campos if permitido(env, cls, item[0], "filtrar")]
    spec.text_fields = [item for item in spec.text_fields if permitido(env, cls, item[0], "filtrar")]
    spec.groups = {g: l for g, l in spec.groups.items() if grupo_permitido(cls, g)}
    for chave, (_, _, dom) in list(spec.filters.items()):
        try:
            escopar_consulta(env[cls._name], parse_domain(dom, env, cls))
        except (AccessError, ValueError):
            spec.filters.pop(chave)
    spec.padroes = [f for f in spec.padroes if f in spec.filters]


def validar_busca(env, spec, filtros, s, c, g):
    """URL forjada não vira um filtro ignorado nem consulta econômica indireta."""
    def negar():
        raise AccessError("Você não tem permissão para usar esse filtro ou agrupamento de produto.")
    if any(f not in spec.filters and f != "arquivados" for f in filtros):
        negar()
    campos = {n for n, _, _ in spec.campos}
    if any(v.partition(":")[0] not in campos for v in s):
        negar()
    if any(not permitido(env, spec.cls, v.partition("|")[0], "filtrar") for v in c):
        negar()
    if g and (not grupo_permitido(spec.cls, g) or (g not in spec.groups and g not in campos)):
        negar()


def campos_ocultos(env, cls):
    return {n for n in cls._fields if not permitido(env, cls, n, "filtrar")}


_WIDGETS = frozenset(("", "link", "price_uom", "company_label", "company_tag", "cloud_state", "cloud_dot",
                      "badge", "phone", "email"))


def podar_arq(env, cls, root):
    if root is None:
        return
    def podar(no):
        for el in list(no):
            if el.tag == "field":
                nome = el.get("name")
                if not permitido(env, cls, nome) or (el.get("widget") or "") not in _WIDGETS:
                    no.remove(el)
                    continue
                # Uma soma econômica da página de empresas mistas não é
                # uma soma completa; mantenha somente a célula autorizada.
                if classe_produto(nome) is not Classe.COMUM:
                    el.attrib.pop("sum", None)
            elif el.tag in ("templates", "t", "footer", "div", "span", "b", "small"):
                podar(el)
                if not len(el):
                    no.remove(el)
            else:
                no.remove(el)
    podar(root)


def projetar_registros(recs, saldos=None):
    """Objeto só de apresentação, sem atributos de acesso ao snapshot original."""
    saldos = saldos or {}
    itens = []
    for row in recs.read():
        d = dict(row)
        if str(d.get("id")) in saldos:
            d["estoque_atual"] = saldos[str(d["id"])]
        itens.append(SimpleNamespace(id=d["id"], display_name=d.get("display_name") or d.get("nome"), _records=[d]))
    return itens
