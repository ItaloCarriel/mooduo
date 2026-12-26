"""Contrato inerte de autorização de campos econômicos para o laboratório.

Não é uma ACL completa: há apenas fronteiras parciais no laboratório. O chamador
futuro deve validar ator, empresa, módulo e direito CRUD antes de avaliar
cada campo; a ausência de classificação não autoriza exposição.
"""
from __future__ import annotations

from collections.abc import Callable, Mapping
from decimal import Decimal
from enum import Enum
from uuid import UUID

VER_CUSTO = "catalogo.ver_custo"
VER_MARGEM = "catalogo.ver_margem"
ALTERAR_CUSTO = "catalogo.alterar_custo"


class Classe(Enum):
    COMUM = "comum"
    CUSTO = "custo"
    CUSTO_CALCULADO = "custo_calculado"
    MARGEM = "margem"
    NAO_REVISADO = "nao_revisado"


# Apenas os campos nativos já revisados, não todos os campos do modelo.
# Em particular, Studio, campos relacionados e expressões NÃO são seguros
# só porque não têm "custo" ou "margem" no identificador.
_PRODUTO_COMUM = frozenset({
    "id", "sku", "gtin", "nome", "display_name", "uom", "company_id", "ativo",
    "preco_base", "preco_atacado", "preco_prazo", "preco_caixa", "preco_revendedor",
    "categoria_id", "marca_id", "linha_id", "sublinha_id", "fabricante_id",
    "shared", "deleted_at", "version", "grupo_tributacao_id", "estoque_minimo",
    "tipo_produto", "ncm_id", "cest_id", "inativo", "estoque_atual", "sync_status",
})
_PRODUTO_CUSTO = frozenset({
    "valor_compra", "custo_medio_compra", "valor_compra_anterior",
    "ipi_compra_percentual", "frete_percentual", "custo_fixo_percentual",
    "custo_variavel_percentual", "comissao_varejo_percentual",
    "comissao_atacado_percentual", "comissao_geral_percentual",
    "icms_compra_percentual", "icms_venda_percentual", "fecoep_percentual",
    "icms_st_compra_valor",
})
_PRODUTO_CALCULADO = frozenset({"custo_varejo", "custo_atacado"})
_PRODUTO_MARGEM = frozenset({"margem_varejo", "margem_atacado", "margem_revenda"})


def classe_produto(campo: str, *, customizado: bool = False) -> Classe:
    if customizado:
        return Classe.NAO_REVISADO
    for classe, nomes in (
        (Classe.CUSTO, _PRODUTO_CUSTO), (Classe.CUSTO_CALCULADO, _PRODUTO_CALCULADO),
        (Classe.MARGEM, _PRODUTO_MARGEM), (Classe.COMUM, _PRODUTO_COMUM),
    ):
        if campo in nomes:
            return classe
    return Classe.NAO_REVISADO


def requisitos_produto(campo: str, acao: str, *, customizado: bool = False) -> frozenset[str] | None:
    """None significa negar; conjunto vazio não substitui ACL de modelo/registro.

    A permissão de editar custo não concede sua leitura. Margem junto com
    preço de venda permite deduzir custo; portanto exige ambas as leituras.
    Alterar margem também pode modificar preço e revelar custo por essa via,
    exigindo autorização de alteração e ambas as leituras. Controle geral de
    preço e campos readonly continua independente, não delegado a este contrato.
    """
    classe = classe_produto(campo, customizado=customizado)
    if acao in ("ler", "filtrar", "ordenar", "agrupar", "somar", "exportar"):
        if classe is Classe.COMUM:
            return frozenset()
        if classe in (Classe.CUSTO, Classe.CUSTO_CALCULADO):
            return frozenset({VER_CUSTO})
        if classe is Classe.MARGEM:
            return frozenset({VER_CUSTO, VER_MARGEM})
    elif acao == "alterar":
        if classe is Classe.COMUM:
            return frozenset()
        if classe is Classe.CUSTO:
            return frozenset({ALTERAR_CUSTO})
        if classe is Classe.MARGEM:
            return frozenset({ALTERAR_CUSTO, VER_CUSTO, VER_MARGEM})
    return None


def pode_campo_produto(campo: str, acao: str, possui: Callable[[str], bool],
                       *, customizado: bool = False) -> bool:
    direitos = requisitos_produto(campo, acao, customizado=customizado)
    return direitos is not None and all(possui(d) for d in direitos)


def projetar_produto(dados: Mapping, possui: Callable[[str], bool],
                     *, customizados: frozenset[str]) -> dict:
    """Projeção nova de saída; jamais altera a linha usada por CMV, preço ou fiscal.

    O chamador fornece a classificação Studio real e não um valor do cliente.
    Não serializa objetos relacionados: eles precisam da política do outro
    modelo antes de chegar à fronteira.
    """
    return {campo: valor for campo, valor in dados.items()
            if type(valor) in (type(None), bool, str, int, float, Decimal, UUID)
            and pode_campo_produto(campo, "ler", possui, customizado=campo in customizados)}
