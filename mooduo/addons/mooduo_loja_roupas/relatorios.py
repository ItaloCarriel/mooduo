"""Loja de roupas (Fase C): histórico de compras do cliente, vendas por variação e curva ABC.

Nada aqui grava: tudo é consulta sobre as faturas de venda (``fin.movimento`` tipo ``venda``) da empresa ativa, que é onde
caem tanto a venda do PDV (``mooduo_pos_retail.servico._registrar_fatura``) quanto a fatura do pedido de venda. A linha
de produto (``fin.movimento_linha``) aponta para o ``core.produto`` da variação; dele se chega a ``loja.variacao``.

Venda que não conta: fatura cancelada (rascunho cancelado) e fatura estornada (lançada e desfeita: continua ``lancado``,
com ``estornado`` marcado e um documento de devolução ao lado). O ``situacao_abc`` do produto é uma classificação manual
do cadastro, sem período; a curva daqui é do período escolhido, então é calculada na consulta e não grava nada.
"""

from __future__ import annotations

import datetime as dt
from decimal import ROUND_HALF_UP, Decimal

ZERO = Decimal("0")
CEM = Decimal("100")
LIMITE_A, LIMITE_B = Decimal("80"), Decimal("95")

# Fatura de venda que vale: da empresa ativa, nem cancelada nem estornada.
_VENDA_VALIDA = "m.company_id = %s AND m.tipo = 'venda' AND m.estado <> 'cancelado' AND NOT m.estornado"


class RelatorioErro(ValueError):
    pass


def _empresa(env):
    if env.company_id is None:
        raise RelatorioErro("Escolha a empresa: as vendas e o estoque são de cada empresa.")
    return env.company_id


def nome_da_empresa(env) -> str:
    r = env.conn.execute("SELECT coalesce(nome_fantasia, razao_social) FROM core_company WHERE id = %s",
                         (_empresa(env),)).fetchone()
    return (r[0] if r else "") or ""


def periodo_padrao(hoje: dt.date | None = None) -> tuple[dt.date, dt.date]:
    """Do primeiro dia do mês até hoje."""
    hoje = hoje or dt.date.today()
    return hoje.replace(day=1), hoje


def ler_periodo(inicio, fim) -> tuple[dt.date, dt.date]:
    """Datas da URL (AAAA-MM-DD); vazio vira o mês corrente. Início depois do fim é trocado de lugar."""
    padrao_i, padrao_f = periodo_padrao()

    def _data(v, padrao):
        if not v:
            return padrao
        if isinstance(v, dt.date):
            return v
        try:
            return dt.date.fromisoformat(str(v).strip())
        except ValueError:
            raise RelatorioErro(f"Data inválida: {v}. Use o formato AAAA-MM-DD.") from None

    i, f = _data(inicio, padrao_i), _data(fim, padrao_f)
    return (f, i) if i > f else (i, f)


# --------------------------------------------------------------------------- clientes e histórico
def clientes_com_compras(env, q: str = "", limite: int = 500) -> list[dict]:
    """Clientes com pelo menos uma venda válida na empresa ativa, do que comprou por último para o primeiro."""
    cid = _empresa(env)
    termo = f"%{' '.join(str(q or '').split())}%"
    rows = env.conn.execute(
        f"""SELECT p.id, p.nome, p.cpf_cnpj, count(*), coalesce(sum(m.valor_total), 0), max(m.data)
              FROM fin_movimento m JOIN core_parceiro p ON p.id = m.parceiro_id
             WHERE {_VENDA_VALIDA} AND (p.nome ILIKE %s OR coalesce(p.cpf_cnpj, '') ILIKE %s)
             GROUP BY p.id, p.nome, p.cpf_cnpj
             ORDER BY max(m.data) DESC NULLS LAST, p.nome
             LIMIT %s""", (cid, termo, termo, limite)).fetchall()
    return [{"id": r[0], "nome": r[1], "cpf_cnpj": r[2], "vendas": r[3], "total": Decimal(r[4]), "ultima": r[5]}
            for r in rows]


def historico_do_cliente(env, parceiro_id, limite: int = 500) -> dict:
    """Vendas do cliente na empresa ativa (canceladas e estornadas de fora), com os itens e a variação de cada um.

    Item sem variação (produto comum vendido junto) aparece com a descrição do produto e sem modelo, cor e tamanho."""
    cid = _empresa(env)
    p = env.conn.execute("SELECT id, nome, cpf_cnpj FROM core_parceiro WHERE id = %s", (parceiro_id,)).fetchone()
    if not p:
        raise RelatorioErro("Cliente não encontrado.")
    vendas = env.conn.execute(
        f"""SELECT m.id, m.data, m.nome, m.ref, m.valor_total, m.estado
              FROM fin_movimento m
             WHERE {_VENDA_VALIDA} AND m.parceiro_id = %s
             ORDER BY m.data DESC NULLS LAST, m.nome DESC
             LIMIT %s""", (cid, parceiro_id, limite)).fetchall()
    ids = [v[0] for v in vendas]
    itens: dict = {i: [] for i in ids}
    if ids:
        for r in env.conn.execute(
                """SELECT l.movimento_id, coalesce(l.nome, pr.nome), pr.sku, md.nome, v.cor, v.tamanho,
                          l.quantidade, l.preco_unitario, l.total, v.id
                     FROM fin_movimento_linha l
                     LEFT JOIN core_produto pr ON pr.id = l.produto_id
                     LEFT JOIN loja_variacao v ON v.produto_id = l.produto_id AND v.company_id = l.company_id
                                              AND v.deleted_at IS NULL
                     LEFT JOIN loja_modelo md ON md.id = v.modelo_id
                    WHERE l.movimento_id = ANY(%s::uuid[]) AND l.tipo_linha = 'produto'
                    ORDER BY l.sequencia, l.id""", ([str(i) for i in ids],)).fetchall():
            itens[r[0]].append({"descricao": r[1], "sku": r[2], "modelo": r[3], "cor": r[4], "tamanho": r[5],
                                "quantidade": Decimal(r[6] or 0), "preco_unitario": Decimal(r[7] or 0),
                                "total": Decimal(r[8] or 0), "variacao_id": r[9]})
    out = []
    for vid, data, nome, ref, valor_total, estado in vendas:
        linhas = itens[vid]
        out.append({"id": vid, "data": data, "numero": nome or ref or "Rascunho", "estado": estado,
                    "itens": linhas, "quantidade": sum((i["quantidade"] for i in linhas), ZERO),
                    "total": Decimal(valor_total or 0) or sum((i["total"] for i in linhas), ZERO)})
    return {"cliente": {"id": p[0], "nome": p[1], "cpf_cnpj": p[2]}, "vendas": out,
            "total": sum((v["total"] for v in out), ZERO), "quantidade": sum((v["quantidade"] for v in out), ZERO)}


# --------------------------------------------------------------------------- vendas por variação e curva ABC
def vendas_por_variacao(env, inicio, fim, modelo_id=None) -> list[dict]:
    """Quantidade e valor vendidos de cada variação da empresa ativa no período (data da fatura), do maior valor ao menor."""
    cid = _empresa(env)
    inicio, fim = ler_periodo(inicio, fim)
    filtro_modelo, args = "", [cid, inicio, fim]
    if modelo_id:
        filtro_modelo = " AND v.modelo_id = %s"
        args.append(modelo_id)
    rows = env.conn.execute(
        f"""SELECT v.id, md.id, md.nome, md.referencia, v.cor, v.tamanho, pr.sku, pr.situacao_abc,
                   coalesce(sum(l.quantidade), 0), coalesce(sum(l.total), 0), count(DISTINCT m.id)
              FROM fin_movimento m
              JOIN fin_movimento_linha l ON l.movimento_id = m.id AND l.tipo_linha = 'produto'
              JOIN loja_variacao v ON v.produto_id = l.produto_id AND v.company_id = m.company_id AND v.deleted_at IS NULL
              JOIN loja_modelo md ON md.id = v.modelo_id
              JOIN core_produto pr ON pr.id = v.produto_id
             WHERE {_VENDA_VALIDA} AND m.data BETWEEN %s AND %s{filtro_modelo}
             GROUP BY v.id, md.id, md.nome, md.referencia, v.cor, v.tamanho, pr.sku, pr.situacao_abc
             ORDER BY 10 DESC, pr.sku""", tuple(args)).fetchall()
    return [{"variacao_id": r[0], "modelo_id": r[1], "modelo": r[2], "referencia": r[3], "cor": r[4], "tamanho": r[5],
             "sku": r[6], "abc_cadastro": r[7], "quantidade": Decimal(r[8]), "valor": Decimal(r[9]), "vendas": r[10]}
            for r in rows]


def classificar_abc(linhas: list[dict], campo: str = "valor") -> list[dict]:
    """Curva ABC: ordena pelo ``campo`` (maior primeiro), acumula o percentual sobre o total e classifica.

    A: acumulado até 80%; B: até 95%; C: o resto. O acumulado inclui a própria linha. Empate de valor desempata pelo SKU,
    para a mesma entrada dar sempre a mesma curva. Linha sem valor (zero) fica em C. Devolve cópias com ``percentual``,
    ``acumulado`` (0–100, duas casas) e ``classe``; não altera nem grava nada."""
    ordem = sorted(linhas, key=lambda r: (-Decimal(r.get(campo) or 0), str(r.get("sku") or "")))
    total = sum((Decimal(r.get(campo) or 0) for r in ordem), ZERO)
    acumulado, out = ZERO, []
    for r in ordem:
        valor = Decimal(r.get(campo) or 0)
        acumulado += valor
        pct = (valor * CEM / total) if total else ZERO
        acum_pct = (acumulado * CEM / total) if total else ZERO
        if valor <= ZERO:
            classe = "C"
        elif acum_pct <= LIMITE_A:
            classe = "A"
        elif acum_pct <= LIMITE_B:
            classe = "B"
        else:
            classe = "C"
        out.append({**r, "percentual": pct.quantize(Decimal("0.01"), ROUND_HALF_UP),
                    "acumulado": acum_pct.quantize(Decimal("0.01"), ROUND_HALF_UP), "classe": classe})
    return out


def resumo_vendas(env, inicio, fim, modelo_id=None) -> dict:
    """Tudo o que a tela de relatórios mostra: período, empresa, totais, linhas por variação já com a classe ABC."""
    inicio, fim = ler_periodo(inicio, fim)
    linhas = classificar_abc(vendas_por_variacao(env, inicio, fim, modelo_id))
    por_classe = {c: {"variacoes": 0, "valor": ZERO} for c in "ABC"}
    for r in linhas:
        por_classe[r["classe"]]["variacoes"] += 1
        por_classe[r["classe"]]["valor"] += r["valor"]
    n_vendas = _documentos_vendidos(env, inicio, fim, modelo_id, contar=True)
    return {"inicio": inicio, "fim": fim, "empresa": nome_da_empresa(env), "linhas": linhas,
            "total_valor": sum((r["valor"] for r in linhas), ZERO),
            "total_quantidade": sum((r["quantidade"] for r in linhas), ZERO),
            "vendas": n_vendas, "por_classe": por_classe}


def _documentos_vendidos(env, inicio, fim, modelo_id, *, contar=False):
    """Mesmo recorte do indicador e da lista de documentos; sem somar linhas de outros modelos."""
    from ...orm import Filter
    from ...orm.domain import compile_domain

    fatura = env["fin.movimento"]
    # As telas Loja têm uma permissão própria para o relatório, não a de abrir a fatura contábil.
    # Em ambas ainda se aplicam as regras de registro, empresa e exclusão lógica do modelo fonte.
    permitido, parametros = compile_domain(
        Filter.and_(fatura._rule_domain(), fatura._base_domain(), env.acesso.dominio(fatura, "read")),
        fatura._column_types(), alias="m",
    )
    campos = "count(*)" if contar else "m.id, m.nome, m.data"
    ordem = "" if contar else " ORDER BY m.data DESC, m.nome, m.id"
    cid = _empresa(env)
    args = [cid, inicio, fim]
    filtro_modelo = ""
    if modelo_id:
        filtro_modelo = (" AND EXISTS (SELECT 1 FROM fin_movimento_linha l JOIN loja_variacao v ON v.produto_id = l.produto_id"
                         " AND v.company_id = m.company_id WHERE l.movimento_id = m.id AND v.modelo_id = %s)")
        args.append(modelo_id)
    cur = env.conn.execute(
        f"SELECT {campos} FROM fin_movimento m WHERE {_VENDA_VALIDA} AND m.data BETWEEN %s AND %s{filtro_modelo} AND ({permitido})"
        " AND EXISTS (SELECT 1 FROM fin_movimento_linha l JOIN loja_variacao v ON v.produto_id = l.produto_id"
        " AND v.company_id = m.company_id WHERE l.movimento_id = m.id)" + ordem, (*args, *parametros))
    return cur.fetchone()[0] if contar else cur.fetchall()
