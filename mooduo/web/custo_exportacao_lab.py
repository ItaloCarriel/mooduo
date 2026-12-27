"""Exportação parcial: política de campos e origem, sem alterar cálculos internos."""
from ..orm import AccessError, fields as F, Filter
from ..orm.politica_custo import Classe, classe_produto
from ..orm.custo_compras_lab import MODELOS as COMPRAS
from ..orm.custo_entrada_lab import MODELOS as ENTRADAS
from .custo_lista_lab import permitido


def caminho_permitido(env, cls, path):
    nome, sep, _sub = path.partition("/")
    fld = cls._fields.get(nome)
    if not fld:
        return False
    if cls._name == "estoque.movimento" or cls._name in COMPRAS | ENTRADAS:
        return False  # Exportação do livro ainda não revisada.
    if cls._name == "core.produto":
        # Relações e seus rótulos precisam de revisão própria.
        return (not sep and not isinstance(fld, (F.Many2one, F.Many2many, F.One2many))
                and permitido(env, cls, nome, "exportar"))
    # Não contornar a política exportando por uma relação de outro cadastro.
    # O nome nativo do produto continua permitido na própria relação.
    if isinstance(fld, (F.Many2one, F.Many2many, F.One2many)) and fld.comodel in ENTRADAS:
        return False
    if isinstance(fld, F.Many2one) and fld.comodel in COMPRAS:
        return False
    return not (sep and isinstance(fld, F.Many2one) and fld.comodel in ("core.produto", "estoque.movimento"))


def validar_caminhos(pedidos, idx, limite):
    if not isinstance(pedidos, (list, tuple)) or not pedidos or len(pedidos) > limite:
        raise ValueError(f"Escolha de 1 a {limite} campos para exportar.")
    if any(not isinstance(p, str) or p not in idx for p in pedidos):
        raise AccessError("Você não tem permissão para exportar esse campo ou relação.")
    if len(set(pedidos)) != len(pedidos):
        raise ValueError("Não repita campos na exportação.")
    return list(pedidos)


def economico(cls, paths):
    return cls._name == "core.produto" and any(classe_produto(p) is not Classe.COMUM for p in paths)


def escopar_dom(env, cls, dom, paths):
    if economico(cls, paths):
        return Filter.and_(dom, Filter.eq("company_id", env.company_id))
    return dom


def linhas_produto(env, cls, recs, paths):
    rows = recs.read()
    if economico(cls, paths) and any(
        row.get("company_id") != env.company_id or any(p not in row for p in paths)
        for row in rows
    ):
        raise AccessError("Exporte valores econômicos somente de produtos da empresa ativa.")
    return rows
