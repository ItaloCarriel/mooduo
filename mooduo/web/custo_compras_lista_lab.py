"""Projeção estritamente operacional das listas de compras no laboratório."""
from types import SimpleNamespace

from ..orm import AccessError, Filter
from ..orm.custo_compras_lab import COMUNS
from ..orm.custo_consulta_lab import _campos_dominio
from ..orm.safe_api import parse_domain

_WIDGETS = frozenset(("", "link", "badge", "company_tag", "company_label"))


def permitido(cls, nome):
    fld = cls._fields.get(nome)
    return bool(fld and fld.column and not fld.custom and nome in COMUNS[cls._name])


def grupo_permitido(cls, nome):
    return nome == "empresa" or permitido(cls, nome)


def limitar_busca(env, spec):
    cls = spec.cls
    spec.campos = [x for x in spec.campos if permitido(cls, x[0])]
    spec.text_fields = [x for x in spec.text_fields if permitido(cls, x[0])]
    spec.groups = {g: l for g, l in spec.groups.items() if grupo_permitido(cls, g)}
    for k, (_, _, dom) in list(spec.filters.items()):
        try:
            if any(not permitido(cls, c) for c in _campos_dominio(parse_domain(dom, env, cls))):
                del spec.filters[k]
        except (AccessError, ValueError):
            del spec.filters[k]
    spec.padroes = [f for f in spec.padroes if f in spec.filters]


def validar_busca(spec, filtros, s, c, g):
    campos = {n for n, _, _ in spec.campos}
    if (any(f not in spec.filters for f in filtros)
            or any(v.partition(":")[0] not in campos for v in s)
            or any(not permitido(spec.cls, v.partition("|")[0]) for v in c)
            or (g and (not grupo_permitido(spec.cls, g) or (g not in spec.groups and g not in campos)))):
        raise AccessError("Filtro ou agrupamento de compra não disponível neste recorte.")


def podar_arq(cls, root):
    if root is None:
        return
    for el in list(root):
        if el.tag == "field":
            if not permitido(cls, el.get("name")) or (el.get("widget") or "") not in _WIDGETS:
                root.remove(el)
            else:
                el.attrib.pop("sum", None)
        elif el.tag in ("templates", "t", "footer"):
            podar_arq(cls, el)
            if not len(el):
                root.remove(el)
        else:
            root.remove(el)


def projetar(recs):
    """Relê pelas ACL/RLS e não calcula nem divulga totais nesta visualização.

    Campos comuns preservam a identidade/estado/fornecedor, sem as colunas
    econômicas de um XML personalizado nem conteúdo de snapshot interno.
    """
    if not recs.ids:
        return []
    rows = {r["id"]: r for r in recs._select(Filter.in_("id", recs.ids), "id", None, None)}
    itens = []
    for rid in recs.ids:
        if rid not in rows:
            raise AccessError("Registro de compra não disponível.")
        d = {n: v for n, v in rows[rid].items() if permitido(type(recs), n)}
        itens.append(SimpleNamespace(id=rid, display_name=d.get("nome") or str(rid), _records=[d]))
    return itens
