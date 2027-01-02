"""Estoque simples: saldo por item, entrada e saída manuais, aviso de estoque mínimo.

O saldo é a soma dos ``estoque.movimento`` da empresa (entrada +, saída −): o mesmo livro que a NF-e de entrada, o PDV e
os serviços já usam. Aqui só se acrescenta; corrigir um lançamento é lançar o contrário.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal, InvalidOperation

from mooduo import clock

ZERO = Decimal("0")
MOTIVOS = {
    "entrada": [("compra", "Compra"), ("ajuste", "Ajuste de inventário")],
    "saida": [("entrega", "Entrega"), ("ajuste", "Ajuste de inventário")],
}
# Motivo do ajuste (obrigatório quando o lançamento é um ajuste) e o sentido em que cada um vale.
MOTIVOS_AJUSTE = {
    "entrada": [("sobra", "Sobra"), ("erro_contagem", "Erro de contagem")],
    "saida": [("erro_contagem", "Erro de contagem"), ("perda_quebra", "Perda ou quebra"),
              ("vencimento", "Vencimento ou deterioração"), ("roubo_furto", "Roubo ou furto"),
              ("consumo_interno", "Consumo interno")],
}


# Lançamentos que o contrato de locação faz (origem "locacao"): a retirada tira a unidade do estoque e a devolução a
# põe de volta. Não aparecem nos motivos da tela de Estoque (lá o lançamento manual não pode usá-los) e não contam como
# compra nem venda: o bem locado continua sendo do estoque, só está fora da prateleira.
MOTIVOS_LOCACAO = {"saida": "locacao", "entrada": "devolucao_locacao"}


class EstoqueErro(ValueError):
    pass


DEVOLUCAO_FORA = ("A devolução não se lança no Estoque. Use Devolução de Compra (em Compras, a partir do pedido ou da fatura) "
                  "ou Devolução de Venda (em Vendas): lá o estoque, a contabilidade e o financeiro andam juntos.")


def vencimento_informado(texto) -> dt.date | None:
    """Vencimento do título da compra (31/12/2026 ou 2026-12-31). Vazio é ``None``: vale o prazo padrão."""
    s = str(texto or "").strip()
    if not s:
        return None
    for formato in ("%d/%m/%Y", "%Y-%m-%d"):
        try:
            return dt.datetime.strptime(s, formato).date()
        except ValueError:
            continue
    raise EstoqueErro("Vencimento inválido. Use a data no formato dia/mês/ano, por exemplo 31/12/2026.")


def custo_informado(texto) -> Decimal | None:
    """Custo unitário digitado (10, 2,5, 1.250,75). Vazio é ``None``; zero ou negativo é erro."""
    s = str(texto or "").strip().replace(" ", "")
    if not s:
        return None
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    try:
        v = Decimal(s)
    except InvalidOperation:
        raise EstoqueErro("Custo unitário inválido. Use números, por exemplo 4,50.") from None
    if not v.is_finite() or v <= ZERO or v >= Decimal("10000000000") or v != v.quantize(Decimal("0.000001")):
        raise EstoqueErro("O custo unitário precisa ser maior que zero, menor que 10 bilhões e ter até 6 casas decimais.")
    return v


def quantidade(texto) -> Decimal:
    """Aceita 10, 2,5 e 1.250,75. Precisa ser maior que zero."""
    s = str(texto or "").strip().replace(" ", "")
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    try:
        q = Decimal(s)
    except InvalidOperation:
        raise EstoqueErro("Quantidade inválida. Use números, por exemplo 10 ou 2,5.") from None
    if not q.is_finite() or q <= ZERO or q != q.quantize(Decimal("0.0001")):
        raise EstoqueErro("A quantidade precisa ser maior que zero (até 4 casas decimais).")
    return q


def qtd_texto(valor) -> str:
    """Quantidade para ler: 9 (e não 9.0000), 2,5 (vírgula). Vale para as mensagens ao usuário."""
    try:
        return f"{Decimal(str(valor)).normalize():f}".replace(".", ",")
    except (InvalidOperation, ValueError):
        return str(valor)


def saldo(env, produto_id) -> Decimal:
    r = env.conn.execute("SELECT coalesce(sum(quantidade), 0) FROM estoque_movimento WHERE company_id=%s AND produto_id=%s",
                         (env.company_id, produto_id)).fetchone()
    return Decimal(r[0])


# De onde vêm o "Comprado" e o "Vendido" do cadastro do produto. Tudo sai do mesmo livro (``estoque.movimento``) e é
# líquido: o estorno e a devolução do documento entram com o sinal contrário e abatem a quantidade.
#   comprado = NF-e de entrada + fatura de fornecedor avulsa + entrada manual por compra, menos devolução de compra
#   vendido  = fatura de venda + venda do PDV + peças da ordem de serviço, menos devolução de venda
# Ajuste de inventário e saída manual (entrega, perda) não são compra nem venda e ficam de fora.
ORIGENS_COMPRADO = ("nfe_entrada", "fatura_compra", "devolucao_compra")
ORIGENS_VENDIDO = ("fatura_venda", "devolucao_venda", "pos.venda", "ordem_servico")
SUFIXOS_ESTORNO = ("_estorno", ".estorno")


def _com_estorno(origens) -> list[str]:
    return [*origens, *(o + suf for o in origens for suf in SUFIXOS_ESTORNO)]


def comprado(env, produto_id) -> Decimal:
    """Quantidade comprada (líquida de estorno e de devolução de compra): NF-e de entrada, fatura de fornecedor avulsa e
    entrada manual por compra."""
    r = env.conn.execute(
        """SELECT coalesce(sum(quantidade), 0) FROM estoque_movimento
            WHERE company_id = %s AND produto_id = %s
              AND (origem = ANY(%s) OR (origem = 'manual' AND tipo = 'entrada' AND motivo = 'compra'))""",
        (env.company_id, produto_id, _com_estorno(ORIGENS_COMPRADO))).fetchone()
    return Decimal(r[0])


def vendido(env, produto_id) -> Decimal:
    """Quantidade vendida (líquida de estorno e de devolução de venda): fatura de venda, PDV e peças da ordem de serviço."""
    r = env.conn.execute(
        """SELECT coalesce(-sum(quantidade), 0) FROM estoque_movimento
            WHERE company_id = %s AND produto_id = %s AND origem = ANY(%s)""",
        (env.company_id, produto_id, _com_estorno(ORIGENS_VENDIDO))).fetchone()
    return Decimal(r[0])


def _baixo(saldo_: Decimal, minimo: Decimal) -> bool:
    """Baixo: tem mínimo definido e o saldo chegou nele ou ficou abaixo."""
    return minimo > ZERO and saldo_ <= minimo


def listar(env, q: str = "", so_baixo: bool = False, limit: int = 300) -> list[dict]:
    termo = f"%{(q or '').strip()}%"
    com_busca = bool((q or "").strip())
    rows = env.conn.execute(
        """SELECT p.id, p.sku, p.nome, p.uom, coalesce(p.estoque_minimo, 0), coalesce(s.saldo, 0), p.controla_lote
             FROM core_produto p
             LEFT JOIN (SELECT produto_id, sum(quantidade) AS saldo FROM estoque_movimento
                         WHERE company_id = %s GROUP BY produto_id) s ON s.produto_id = p.id
            WHERE p.ativo AND (NOT %s OR p.nome ILIKE %s OR p.sku ILIKE %s)
            ORDER BY p.nome""",
        (env.company_id, com_busca, termo, termo)).fetchall()
    out = []
    for pid, sku, nome, uom, minimo, sal, lote in rows:
        minimo, sal = Decimal(minimo), Decimal(sal)
        baixo = _baixo(sal, minimo)
        if so_baixo and not baixo:
            continue
        out.append({"id": pid, "sku": sku, "nome": nome, "uom": uom, "minimo": minimo, "saldo": sal, "baixo": baixo,
                    "lote": bool(lote)})
    return out[:limit]


def contar_baixos(env) -> int:
    return len(listar(env, so_baixo=True, limit=100000))


def lancar(env, *, produto_id, tipo: str, quantidade_: Decimal, parceiro_id=None, motivo: str | None = None,
           observacao: str | None = None, motivo_ajuste: str | None = None, custo_unitario: Decimal | None = None,
           vencimento: dt.date | None = None, origem: str = "manual", origem_id=None) -> dict:
    """Entrada ou saída manual. Devolve o saldo novo e se o item ficou com estoque baixo.

    Na entrada por compra, ``custo_unitario`` é o preço pago (sem ele vale o custo médio do item): a contabilidade lança
    estoque contra fornecedores por esse valor. Com fornecedor, nasce a fatura de fornecedor com o título a pagar, vencendo
    em ``vencimento`` (ou no prazo padrão de 30 dias).

    O motivo é obrigatório. No ajuste de inventário, o motivo do ajuste também (erro de contagem, perda ou quebra,
    vencimento, roubo ou furto, consumo interno, sobra): é ele que decide a conta do lançamento contábil.

    ``origem="locacao"`` (com ``origem_id`` do contrato) é o lançamento do contrato de locação: só aceita os motivos de
    ``MOTIVOS_LOCACAO``, e o motivo de locação não é aceito no lançamento manual."""
    from mooduo.addons.mooduo_entrada.importacao import ponto_padrao
    from mooduo.addons.mooduo_financeiro.custo import custo_medio

    if tipo not in ("entrada", "saida"):
        raise EstoqueErro("Tipo de lançamento inválido.")
    if motivo == "perda" and tipo == "saida":          # nome antigo do motivo: virou ajuste por perda ou quebra
        motivo, motivo_ajuste = "ajuste", motivo_ajuste or "perda_quebra"
    if not motivo:
        raise EstoqueErro("Informe o motivo do lançamento.")
    if motivo == "devolucao":
        raise EstoqueErro(DEVOLUCAO_FORA)
    if origem == "locacao":
        if MOTIVOS_LOCACAO.get(tipo) != motivo:
            raise EstoqueErro("Motivo inválido para o lançamento de locação.")
    elif origem != "manual":
        raise EstoqueErro("Origem de lançamento inválida.")
    elif motivo in MOTIVOS_LOCACAO.values():
        raise EstoqueErro("Este motivo é do lançamento de locação: a saída e a devolução saem do contrato.")
    elif motivo not in {k for k, _ in MOTIVOS[tipo]}:
        raise EstoqueErro("Motivo inválido.")
    if motivo == "ajuste":
        if not motivo_ajuste:
            raise EstoqueErro("Informe o motivo do ajuste: erro de contagem, perda, vencimento, roubo, consumo interno ou sobra.")
        if motivo_ajuste not in {k for k, _ in MOTIVOS_AJUSTE[tipo]}:
            raise EstoqueErro("Este motivo de ajuste não vale para " + ("entrada." if tipo == "entrada" else "saída."))
    else:
        motivo_ajuste = None
    if custo_unitario is not None:
        from mooduo.orm.custo_estoque_lab import exigir_custo_manual
        from mooduo.orm.operacoes import modo_lab

        exigir_custo_manual(env)
        if not (tipo == "entrada" and motivo == "compra"):
            raise EstoqueErro("O custo unitário só se informa na entrada por compra.")
        if modo_lab(env.conn):
            if origem != "manual" or origem_id is not None:
                raise EstoqueErro("Origem inválida para informar custo de compra manual.")
            # Mesmo protocolo numérico no serviço e na tela, sem aceitar NaN,
            # valores não positivos, escala maior ou tipo não autorizado.
            custo_unitario = custo_informado(str(custo_unitario))
            if custo_unitario is None:
                raise EstoqueErro("Informe um custo unitário válido.")
            produto = env["core.produto"].browse([produto_id])
            if not produto:
                raise EstoqueErro("Item não encontrado ou inativo.")
    if vencimento is not None and not (tipo == "entrada" and motivo == "compra"):
        raise EstoqueErro("O vencimento só se informa na entrada por compra.")
    if vencimento is not None and not parceiro_id:
        raise EstoqueErro("Para gerar o título a pagar, informe o fornecedor (De quem).")
    row = env.conn.execute("SELECT nome, coalesce(estoque_minimo, 0), controla_lote, ativo FROM core_produto WHERE id=%s",
                           (produto_id,)).fetchone()
    if not row or not row[3]:
        raise EstoqueErro("Item não encontrado ou inativo.")
    nome, minimo, controla_lote, _ativo = row
    if controla_lote:
        raise EstoqueErro(f"{nome} controla lote e validade: a entrada vem pela NF-e e a saída escolhe o lote sozinha.")
    from mooduo.addons.mooduo_settings.models import get_value

    if tipo == "saida":
        env.conn.execute("SELECT id FROM core_produto WHERE id=%s FOR UPDATE", (produto_id,))
    atual = saldo(env, produto_id)
    if tipo == "saida" and get_value(env, "estoque.validar_saida") and quantidade_ > atual:
        raise EstoqueErro(f"Saldo insuficiente: {nome} tem {qtd_texto(atual)} e a saída pede {qtd_texto(quantidade_)}.")
    if parceiro_id and not env["core.parceiro"].browse([parceiro_id]):
        raise EstoqueErro("Pessoa ou empresa não encontrada.")
    custo = custo_medio(env, produto_id)               # o ajuste vale pelo custo médio do momento
    if custo_unitario is not None:
        custo = Decimal(custo_unitario)                # preço pago na compra manual
    try:
        env["estoque.movimento"]._registrar_movimento({
            "ponto_id": ponto_padrao(env).id, "produto_id": produto_id, "tipo": tipo,
            "quantidade": quantidade_ if tipo == "entrada" else -quantidade_, "origem": origem, "origem_id": origem_id,
            "usuario_id": env.user_id, "parceiro_id": parceiro_id or None, "motivo": motivo,
            "motivo_ajuste": motivo_ajuste, "custo_unitario": custo if custo > 0 else None,
            "observacao": (observacao or "").strip() or None, "vencimento": vencimento, "criado_em": clock.now()})
    except ValueError as exc:
        if str(exc).startswith("Saldo insuficiente"):
            raise EstoqueErro(str(exc)) from exc
        raise
    novo = atual + (quantidade_ if tipo == "entrada" else -quantidade_)
    return {"produto": nome, "saldo": novo, "minimo": Decimal(minimo), "baixo": _baixo(novo, Decimal(minimo))}


def movimentos(env, produto_id=None, limit: int = 200) -> list[dict]:
    cond, params = "m.company_id = %s", [env.company_id]
    if produto_id:
        cond += " AND m.produto_id = %s"
        params.append(produto_id)
    rows = env.conn.execute(
        f"""SELECT m.criado_em, p.nome, m.tipo, m.quantidade, m.motivo, m.origem, pa.nome, u.nome, m.observacao, m.motivo_ajuste
              FROM estoque_movimento m
              JOIN core_produto p ON p.id = m.produto_id
              LEFT JOIN core_parceiro pa ON pa.id = m.parceiro_id
              LEFT JOIN core_user u ON u.id = m.usuario_id
             WHERE {cond} ORDER BY m.criado_em DESC LIMIT %s""", [*params, limit]).fetchall()
    return [{"quando": r[0], "item": r[1], "tipo": r[2], "quantidade": Decimal(r[3]), "motivo": r[4], "origem": r[5],
             "parceiro": r[6], "usuario": r[7], "obs": r[8], "motivo_ajuste": r[9]} for r in rows]
