"""Lançamentos automáticos das regras contábeis nos pontos onde o movimento já existe no sistema.

Cada lançamento é um ``fin.movimento`` do tipo ``lancamento`` com ``origem = "regra_contabil"`` e ``ref`` =
``auto:<regra>:<chave do documento>``. A ``ref`` é a trava de idempotência: reemissão, sincronização ou um segundo
gatilho do mesmo documento encontram o lançamento já feito e não duplicam. Nada aqui reescreve lançamento antigo:
o gancho só age em registro criado ou alterado daqui em diante.

Pontos ligados (ver ``docs/contas_por_movimentacao.md``):

* caixa do PDV: suprimento, sangria e quebra (falta/sobra) do dinheiro no fechamento;
* estoque manual: ajuste de inventário (sobra/falta) e perda, pelo custo do produto;
* impostos da venda: a **provisão dos tributos da nota** (não da fatura) — ICMS próprio, PIS/COFINS, IBS e CBS
  (valores do XML autorizado), ISS e DIFAL, mais o ICMS-ST e o IPI cobrados do cliente, do documento fiscal
  autorizado em produção, na data de competência do documento e ligados a ele (``emitido_id``), com estorno quando
  o documento é cancelado. No Simples Nacional não há provisão separada de ICMS, PIS, COFINS, IBS e CBS: o imposto
  é o DAS estimado sobre a receita da nota (DIFAL e ICMS-ST retido ficam fora do DAS e provisionam à parte).

Falha aqui não derruba a operação de origem (venda, fechamento, emissão): fica registrada no log e o lançamento pode
ser refeito pelo mesmo gatilho.
"""
from __future__ import annotations

import logging
import re
from decimal import ROUND_HALF_UP, Decimal

from mooduo.orm import Filter

from . import regras_contabeis as regras

log = logging.getLogger(__name__)

ORIGEM = "regra_contabil"
CENT = Decimal("0.01")
ZERO = Decimal("0")

# estoque.movimento manual: (tipo, motivo do ajuste) -> (regra, estorna o crédito de imposto da entrada)
REGRA_AJUSTE = {
    ("saida", "erro_contagem"): ("inventario_falta", False),
    ("entrada", "erro_contagem"): ("inventario_sobra", False),
    ("entrada", "sobra"): ("inventario_sobra", False),
    ("saida", "perda_quebra"): ("perda_avaria_validade", True),
    ("saida", "vencimento"): ("perda_vencimento", True),
    ("saida", "roubo_furto"): ("perda_roubo_furto", True),
    ("saida", "consumo_interno"): ("consumo_interno", False),
}
# lançamentos de antes do motivo do ajuste (sem estorno de crédito, como era)
REGRA_ESTOQUE = {
    ("entrada", "ajuste"): ("inventario_sobra", False),
    ("saida", "ajuste"): ("inventario_falta", False),
    ("saida", "perda"): ("perda_avaria_validade", False),
}
REGRA_CAIXA = {"suprimento": "pdv_suprimento", "sangria": "pdv_sangria"}


def _d(v) -> Decimal:
    try:
        return Decimal(str(v or 0)).quantize(CENT, ROUND_HALF_UP)
    except Exception:  # noqa: BLE001
        return ZERO


def _descricao(codigo: str) -> str:
    return next((r.nome for r in regras.REGRAS if r.codigo == codigo), codigo)


def _sob_demanda(env, codigo: str | None):
    """Conta do padrão que só existe depois do primeiro uso (cliente, banco): o mesmo caminho do ``servico.conta``."""
    from ..mooduo_fatura import servico as F

    for papel, (cod, _nome, _tipo) in F.CONTAS.items():
        if cod == codigo:
            return F.conta(env, papel)
    return None


def contas(env, codigo: str):
    """(débito, crédito) da regra; conta que ainda não existe no plano (banco, clientes) é criada no primeiro uso."""
    d, c = regras.contas_da_regra(env, codigo)
    if d is None or c is None:
        padrao = next((x for x in regras.REGRAS if x.codigo == codigo), None)
        if padrao is not None:
            d = d or _sob_demanda(env, padrao.debito)
            c = c or _sob_demanda(env, padrao.credito)
    return d, c


def referencia(codigo: str, chave) -> str:
    return f"auto:{codigo}:{chave}"


def _existente(env, ref: str):
    from mooduo.orm.caixa_registro_lab import referencia_abertura_validada

    if referencia_abertura_validada(env, ref):
        # Exatamente a abertura recém-gerada pelo serviço, não uma busca por
        # referências do livro contábil escolhidas pelo operador.
        rows = env.conn.execute("""SELECT id FROM fin_movimento WHERE company_id=%s
            AND ref=%s AND origem=%s AND estado<>'cancelado'""",
                                (env.company_id, ref, ORIGEM)).fetchall()
        if len(rows) > 1:
            raise ValueError("Referência da abertura duplicada.")
        return env["fin.movimento"].browse([rows[0][0]]) if rows else None
    achou = env["fin.movimento"].search(
        Filter.and_(Filter.eq("ref", ref), Filter.eq("origem", ORIGEM), Filter.ne("estado", "cancelado")), limit=1)
    return achou if achou else None


def lancar_partidas(env, ref: str, partidas: list[tuple], *, data=None, narracao: str | None = None,
                    parceiro_id=None, titulo: dict | None = None, emitido_id=None):
    """Lança ``partidas`` [(conta, débito, crédito, nome)] uma única vez por ``ref``. Devolve o movimento (novo ou o
    que já existia) ou ``None`` se não há valor a lançar.

    ``titulo = {"indice": n, "vencimento": data}`` transforma a partida ``n`` em título (linha a receber ou a pagar com
    parcela em aberto), que se baixa como qualquer outro: guia de imposto, ICMS-ST e IPI cobrados do cliente."""
    if "fin.movimento" not in env:
        return None
    ja = _existente(env, ref)
    if ja is not None:
        return ja
    linhas, seq, alvo = [], 10, None
    for n, (conta, deb, cred, nome) in enumerate(partidas):
        deb, cred = _d(deb), _d(cred)
        if deb == 0 and cred == 0:
            continue
        if conta is None:
            log.warning("lançamento automático %s: partida de %s sem conta no plano (nada lançado)", ref, deb or cred)
            return None
        e_titulo = bool(titulo) and n == titulo.get("indice")
        linhas.append({"conta_id": conta.id, "debito": deb, "credito": cred, "nome": nome[:250],
                       "tipo_linha": "contrapartida" if e_titulo else "lancamento", "sequencia": seq,
                       "parceiro_id": parceiro_id})
        if e_titulo:
            alvo = linhas[-1]
            alvo["vencimento"] = titulo.get("vencimento")
        seq += 10
    if not linhas:
        return None
    if sum(x["debito"] for x in linhas) != sum(x["credito"] for x in linhas):
        log.warning("lançamento automático %s não fecha (débito x crédito): nada lançado", ref)
        return None
    from ..mooduo_fatura import servico as F

    vals = {"tipo": "lancamento", "diario_id": F.diario(env, "lancamento").id, "data": data or F._hoje(env),
            "ref": ref, "origem": ORIGEM, "narracao": narracao or ref, "parceiro_id": parceiro_id}
    if emitido_id and "emitido_id" in env["fin.movimento"]._fields:
        vals["emitido_id"] = emitido_id          # vínculo com a nota que provisionou o imposto
    mov = env["fin.movimento"].create(vals)
    mov.write({"linha_ids": [("create", ln) for ln in linhas]})
    if alvo is not None and "fin.parcela" in env:
        valor = alvo["debito"] or alvo["credito"]
        parcela = env["fin.parcela"].create({
            "movimento_id": mov.id, "numero": 1, "valor": valor,
            "vencimento": alvo.get("vencimento") or data or F._hoje(env)})
        # A conta da parcela é só de leitura (o cadastro põe a do parceiro); o título fica na conta da partida.
        env.conn.execute("UPDATE fin_parcela SET conta_id = %s WHERE id = %s", (alvo["conta_id"], parcela.id))
        for ln in F._linhas(env, mov):
            if ln.tipo_linha == "contrapartida":
                ln.write({"parcela_id": parcela.id})
    return F.lancar(env, mov)


def lancar_regra(env, codigo: str, valor, chave, *, debito=None, credito=None, inverter: bool = False,
                 data=None, nome: str | None = None, parceiro_id=None, codigo_ref: str | None = None):
    """Lança ``valor`` nas contas da regra ``codigo`` da empresa (débito/crédito podem ser trocados por conta própria,
    p. ex. o estoque do tipo do produto). ``None`` se a regra não se aplica ao regime ou não tem as duas contas."""
    valor = _d(valor)
    if valor <= 0:
        return None
    d, c = contas(env, codigo)
    d, c = debito or d, credito or c
    if d is None or c is None:
        return None
    if inverter:
        d, c = c, d
    rotulo = nome or _descricao(codigo)
    return lancar_partidas(env, referencia(codigo_ref or codigo, chave), [(d, valor, ZERO, rotulo), (c, ZERO, valor, rotulo)],
                           data=data, narracao=rotulo, parceiro_id=parceiro_id)


def estornar(env, ref: str, *, data=None):
    """Estorna o lançamento automático ``ref`` (uma vez só), na ``data`` contábil dada (padrão: hoje)."""
    mov = _existente(env, ref)
    if mov is None or mov.estornado or mov.estado != "lancado":
        return None
    from ..mooduo_fatura import servico as F

    return F.estornar_movimento(env, mov, data=data)


# --------------------------------------------------------------------------- caixa do PDV
def lancar_caixa(env, mov) -> None:
    codigo = REGRA_CAIXA.get(mov.tipo or "")
    if codigo:
        lancar_regra(env, codigo, mov.valor, mov.id, nome=f"{_descricao(codigo)}"
                     f"{' — ' + mov.motivo if mov.motivo else ''}")


def lancar_abertura(env, sessao) -> None:
    """Fundo de troco: o dinheiro sai do caixa geral para a gaveta (o mesmo de um suprimento)."""
    fundo = _d(sessao.fundo_troco)
    if fundo > 0:
        lancar_regra(env, "pdv_suprimento", fundo, sessao.id,
                     nome="Fundo de troco na abertura do caixa", codigo_ref="pdv_abertura")


def lancar_quebra(env, conf) -> None:
    """Fechamento do caixa, só o dinheiro (cartão e PIX se conciliam com a operadora/banco, não são quebra):
    a diferença contada vira quebra (falta ou sobra) e o que foi contado é recolhido da gaveta para o caixa geral."""
    forma = env["pgto.forma"].browse([conf.forma_id]) if conf.forma_id else None
    if not forma or (forma.tipo or "") != "dinheiro":
        return
    dif = _d(conf.valor_contado) - _d(conf.valor_sistema)
    if dif < 0:
        lancar_regra(env, "pdv_quebra_falta", -dif, conf.id)
    elif dif > 0:
        lancar_regra(env, "pdv_quebra_sobra", dif, conf.id)
    lancar_regra(env, "pdv_recolhimento_fechamento", conf.valor_contado, conf.id)


def lancar_taxa_servico(env, comanda_id, partes, *, nome: str | None = None, data=None):
    """Taxa de serviço da comanda recebida no caixa de comandas: a forma (gaveta, banco ou operadora) contra a receita
    da taxa (regra ``taxa_servico_comanda``), separada da venda. ``partes`` = [(tipo da forma, valor)]. Uma vez por
    comanda (``auto:taxa_servico_comanda:<comanda>``); sem conta de receita na regra, nada é lançado."""
    codigo = "taxa_servico_comanda"
    receita = contas(env, codigo)[1]
    rotulo = nome or _descricao(codigo)
    partidas, total = [], ZERO
    for tipo, valor in partes:
        valor = _d(valor)
        if valor <= 0:
            continue
        debito = contas(env, RECEBIMENTO_PDV.get(tipo or "", "recebimento_banco"))[0]
        partidas.append((debito, valor, ZERO, rotulo))
        total += valor
    if total <= 0 or receita is None:
        return None
    partidas.append((receita, ZERO, total, rotulo))
    return lancar_partidas(env, referencia(codigo, comanda_id), partidas, data=data, narracao=rotulo)


# --------------------------------------------------------------------------- estoque manual
def _contas_estorno(env, codigo: str):
    d, c = regras.contas_da_regra(env, codigo)
    if c is None:                                   # empresa "normal" antiga: as regras de PIS/COFINS são as do Real
        d, c = regras.contas_da_regra(env, codigo, "real")
    return d, c


def lancar_estoque(env, mov) -> None:
    """Ajuste manual de estoque, pelo custo médio. Menos: despesa contra estoque. Mais: estoque contra ganho.
    Perda, vencimento e roubo também estornam o crédito de ICMS da entrada (e de PIS/COFINS no Lucro Real)."""
    if (mov.origem or "") != "manual":
        return
    if mov.tipo == "entrada" and (mov.motivo or "") == "compra" and not mov.motivo_ajuste:
        _lancar_compra_manual(env, mov)
        return
    chave = (mov.tipo or "", mov.motivo_ajuste) if mov.motivo_ajuste else (mov.tipo or "", mov.motivo or "")
    alvo = REGRA_AJUSTE.get(chave) or REGRA_ESTOQUE.get(chave)
    if not alvo or not mov.produto_id:
        return
    codigo, estorna = alvo
    if regras.tipo_sem_estoque(env, mov.produto_id):
        return                                       # uso e consumo, serviço e outras não têm estoque a ajustar
    from ..mooduo_fatura import servico as F
    from .custo import credito_por_unidade, custo_medio

    qtd = abs(Decimal(str(mov.quantidade or 0)))
    custo = Decimal(str(mov.custo_unitario)) if mov.custo_unitario is not None else custo_medio(env, mov.produto_id)
    valor = (qtd * custo).quantize(CENT, ROUND_HALF_UP)
    if valor <= 0:
        log.warning("ajuste de estoque %s sem custo: nada lançado na contabilidade (cadastre o custo do item)", mov.id)
        return
    d, c = regras.contas_da_regra(env, codigo)
    estoque = F._conta_do_tipo(env, mov.produto_id, "estoque")        # o estoque do tipo do produto, se houver
    if mov.tipo == "entrada":
        d = estoque or d
    else:
        c = estoque or c
    if d is None or c is None:
        return
    prod = env["core.produto"].browse([mov.produto_id])
    rotulo = f"{_descricao(codigo)} — {prod.display_name}"
    partidas = [(d, valor, ZERO, rotulo), (c, ZERO, valor, rotulo)]
    if estorna and mov.tipo == "saida":
        por_un = credito_por_unidade(env, mov.produto_id)
        pedidos = []
        if regras.tem_credito_icms(env):
            pedidos.append(("estorno_credito_icms", por_un["icms"], "ICMS"))
        if regras.tem_credito_pis_cofins(env):
            pedidos += [("estorno_credito_pis", por_un["pis"], "PIS"), ("estorno_credito_cofins", por_un["cofins"], "COFINS")]
        for regra_est, un, nome in pedidos:
            v = (qtd * un).quantize(CENT, ROUND_HALF_UP)
            _dd, cc = _contas_estorno(env, regra_est)
            if v > 0 and cc is not None:
                partidas += [(d, v, ZERO, f"Estorno do crédito de {nome} — {prod.display_name}"),
                             (cc, ZERO, v, f"Estorno do crédito de {nome} — {prod.display_name}")]
    lancar_partidas(env, referencia(codigo, mov.id), partidas, narracao=rotulo, parceiro_id=None)


def _lancar_compra_manual(env, mov) -> None:
    """Entrada manual por compra: estoque contra fornecedores, pelo custo informado (ou o custo médio).

    Sem documento fiscal não há crédito de ICMS, PIS ou COFINS (o direito nasce da NF-e de entrada): o valor inteiro
    vai para o custo. Se a compra tiver nota, o caminho certo é a entrada da NF-e."""
    if not mov.produto_id or regras.tipo_sem_estoque(env, mov.produto_id):
        return
    from ..mooduo_fatura import servico as F
    from .custo import custo_medio

    qtd = abs(Decimal(str(mov.quantidade or 0)))
    custo = Decimal(str(mov.custo_unitario)) if mov.custo_unitario is not None else custo_medio(env, mov.produto_id)
    valor = (qtd * custo).quantize(CENT, ROUND_HALF_UP)
    if valor <= 0:
        log.warning("entrada manual por compra %s sem custo: nada lançado (informe o custo unitário)", mov.id)
        return
    d, c = regras.contas_da_regra(env, "compra_mercadoria")
    estoque = F._conta_do_tipo(env, mov.produto_id, "estoque") or d
    fornecedor = F.conta_do_parceiro(env, mov.parceiro_id, "pagar") if mov.parceiro_id else c
    if estoque is None or fornecedor is None:
        return
    prod = env["core.produto"].browse([mov.produto_id])
    rotulo = f"Compra manual — {prod.display_name}"
    if mov.parceiro_id and _compra_manual_com_titulo(env, mov, qtd, valor, rotulo):
        return
    lancar_partidas(env, referencia("compra_manual", mov.id),
                    [(estoque, valor, ZERO, rotulo), (fornecedor, ZERO, valor, rotulo)],
                    narracao=rotulo, parceiro_id=mov.parceiro_id)


PRAZO_PADRAO_COMPRA_MANUAL = 30                    # dias, quando a entrada manual não traz vencimento


def _compra_manual_com_titulo(env, mov, qtd, valor, rotulo) -> bool:
    """Entrada manual por compra com fornecedor: nasce a fatura de fornecedor (estoque contra fornecedores) com o título a
    pagar, que se paga e se concilia como qualquer outro. A entrada física já foi feita pelo Estoque; a fatura leva a
    origem ``ESTOQUE:<movimento>`` para o estoque não somar duas vezes. Falha aqui não perde a entrada: cai no lançamento
    simples. Devolve ``True`` se a fatura existe."""
    from datetime import timedelta

    from ..mooduo_fatura import servico as F
    from ..mooduo_fatura.estoque import ORIGEM_MANUAL

    origem = f"{ORIGEM_MANUAL}{mov.id}"
    if env["fin.movimento"].search_count(Filter.eq("origem", origem)):
        return True
    hoje = F._hoje(env)
    vencimento = mov.vencimento or (hoje + timedelta(days=PRAZO_PADRAO_COMPRA_MANUAL))
    try:
        with env.conn.transaction():
            qtd_l, preco_l = F._preco(qtd, valor)
            fat = env["fin.movimento"].create({
                "tipo": "compra", "parceiro_id": mov.parceiro_id, "data": hoje, "data_vencimento": vencimento,
                "ref": "Entrada manual de estoque", "origem": origem, "valor_total": valor, "narracao": rotulo})
            fat.write({"linha_ids": [("create", {
                "sequencia": 10, "tipo_linha": "produto", "produto_id": mov.produto_id, "nome": rotulo.replace("Compra manual — ", ""),
                "quantidade": qtd_l, "preco_unitario": preco_l})]})
            env["fin.parcela"].create({"movimento_id": fat.id, "numero": 1, "vencimento": vencimento, "valor": valor})
            F.lancar(env, env["fin.movimento"].browse([fat.id]))
    except Exception:  # noqa: BLE001 — a entrada de estoque não pode se perder por causa do título
        log.exception("compra manual %s: não foi possível criar o título a pagar; lançado sem título", mov.id)
        return False
    return True


# --------------------------------------------------------------------------- venda do PDV
RECEBIMENTO_PDV = {"dinheiro": "pdv_recebimento_dinheiro", "pix": "pdv_recebimento_pix",
                   "cartao_credito": "recebimento_cartao_credito", "cartao_debito": "recebimento_cartao_debito",
                   "boleto": "recebimento_boleto"}


def lancar_venda_pdv(env, venda) -> None:
    """Venda paga do PDV: recebimento por forma contra a receita (e o CMV contra o estoque, pelo custo médio).

    Quando a venda do PDV já vira fatura (``pos.venda.movimento_id``), a receita e o CMV vêm da fatura e este lançamento
    não se aplica. O cancelamento estorna o lançamento uma vez."""
    if "movimento_id" in type(venda)._fields:
        _receber_venda_pdv_faturada(env, venda)
        return
    ref = referencia("pdv_venda", venda.id)
    if venda.estado == "cancelada":
        estornar(env, ref)
        return
    if venda.estado != "paga" or _existente(env, ref) is not None:
        return
    from ..mooduo_fatura import servico as F
    from .custo import custo_medio

    itens = list(env["pos.venda_item"].search(Filter.eq("venda_id", venda.id), order="sequencia", limit=5000))
    pagos = list(env["pos.pagamento"].search(Filter.eq("venda_id", venda.id), limit=500))
    total = _d(venda.total_liquido) or sum((_d(p.valor) for p in pagos), ZERO)
    base = sum((_d(i.subtotal) for i in itens), ZERO)
    if total <= 0 or base <= 0 or not pagos:
        return
    nome = f"Venda PDV {venda.numero or ''}".strip()
    partidas, restante = [], total
    for p in pagos:                                                 # débito: onde o dinheiro entrou
        valor = _d(p.valor)
        forma = env["pgto.forma"].browse([p.forma_id])
        tipo = forma.tipo or "outros"
        if tipo == "crediario":
            conta = F.conta_do_parceiro(env, venda.cliente_id, "receber")
        else:
            conta = contas(env, RECEBIMENTO_PDV.get(tipo, "recebimento_banco"))[0]
        partidas.append((conta, valor, ZERO, f"{nome} — {forma.nome}"))
    for n, i in enumerate(itens):                                   # crédito: receita por item, com o desconto do total rateado
        receita = restante if n == len(itens) - 1 else (total * _d(i.subtotal) / base).quantize(CENT, ROUND_HALF_UP)
        restante -= receita
        partidas.append((F.conta_do_item(env, "venda", i.produto_id), ZERO, receita, f"{nome} — {i.descricao}"))
        if regras.tipo_sem_estoque(env, i.produto_id):
            continue
        custo = (Decimal(str(i.quantidade or 0)) * custo_medio(env, i.produto_id)).quantize(CENT, ROUND_HALF_UP)
        if custo > 0:
            cmv = F._conta_do_tipo(env, i.produto_id, "cmv") or F.conta(env, "cmv")
            est = F._conta_do_tipo(env, i.produto_id, "estoque") or F.conta(env, "estoque")
            partidas += [(cmv, custo, ZERO, f"Custo {i.descricao}"), (est, ZERO, custo, f"Custo {i.descricao}")]
    lancar_partidas(env, ref, partidas, narracao=nome, parceiro_id=venda.cliente_id or None)


def _receber_venda_pdv_faturada(env, venda) -> None:
    """Venda do PDV que virou fatura: o que foi pago no caixa (dinheiro, PIX, cartão, boleto) baixa o título do cliente
    na hora (gaveta, banco ou operadora contra clientes). Só o crediário fica em aberto. Uma vez por venda
    (ref ``auto:pdv_recebimento:<venda>``); o cancelamento da venda estorna junto com a fatura."""
    ref = referencia("pdv_recebimento", venda.id)
    if venda.estado == "cancelada":
        estornar(env, ref)
        return
    if venda.estado != "paga" or not venda.movimento_id or _existente(env, ref) is not None:
        return
    from ..mooduo_fatura import servico as F

    fatura = env["fin.movimento"].browse([venda.movimento_id])
    if not fatura or fatura.estado != "lancado" or fatura.estornado:
        return
    pagos = []
    for p in env["pos.pagamento"].search(Filter.eq("venda_id", venda.id), limit=500):
        forma = env["pgto.forma"].browse([p.forma_id])
        if (forma.tipo or "") == "crediario":
            continue                                    # o crediário fica em aberto na parcela
        if _d(p.valor) > 0:
            pagos.append((p, forma))
    total = sum((_d(p.valor) for p, _f in pagos), ZERO)
    contras = [ln for ln in F._linhas(env, fatura) if ln.tipo_linha == "contrapartida"]
    if total <= 0 or not contras:
        return
    contra = contras[0]
    abertas = F._parcelas_abertas(env, fatura)
    total = min(total, sum((_d(p.saldo) for p in abertas), ZERO))
    if total <= 0:
        return
    nome = f"Recebimento PDV {venda.numero or ''}".strip()
    cliente = env["fin.conta"].browse([contra.conta_id])
    partidas, restante = [], total
    for n, (p, forma) in enumerate(pagos):
        valor = restante if n == len(pagos) - 1 else min(_d(p.valor), restante)
        restante -= valor
        conta = contas(env, RECEBIMENTO_PDV.get(forma.tipo or "", "recebimento_banco"))[0]
        partidas.append((conta, valor, ZERO, f"{nome} — {forma.nome}"))
    partidas.append((cliente, ZERO, total, f"{nome} — {fatura.nome or ''}".strip()))
    mov = lancar_partidas(env, ref, partidas, narracao=nome, parceiro_id=fatura.parceiro_id)
    if mov is None:
        return
    # O que foi pago no caixa é baixa da parcela (aumenta ``pago`` e grava ``fin.parcela_baixa``), também quando o resto
    # vai para o crediário: o valor original do título não muda e o crediário fica com o saldo em aberto.
    sobra = total
    for parcela in abertas:
        if sobra <= 0:
            break
        usado = min(sobra, _d(parcela.saldo))
        novo_pago = _d(parcela.pago) + usado
        parcela.write({"pago": novo_pago, "situacao": "paga"} if _d(parcela.saldo) - usado <= 0 else {"pago": novo_pago})
        if "fin.parcela_baixa" in env:
            ligada = next((ln.id for ln in contras if ln.parcela_id == parcela.id), contra.id)
            env["fin.parcela_baixa"].create({"parcela_id": parcela.id, "pagamento_id": mov.id, "linha_id": ligada,
                                             "valor": usado})
        sobra -= usado
    if F.residual_da_linha(env, env["fin.movimento_linha"].browse([contra.id]), fatura) <= 0:
        contra.write({"pagamento_id": mov.id})


def regularizar_recebimentos_pdv(env) -> int:
    """Vendas do PDV já faturadas antes desta regra, com o título ainda em aberto: baixa o que foi pago no caixa."""
    if "movimento_id" not in env["pos.venda"]._fields:
        return 0
    feitas = 0
    for venda in env["pos.venda"].search(Filter.and_(Filter.eq("estado", "paga"), Filter.not_null("movimento_id")),
                                         limit=100000):
        antes = _existente(env, referencia("pdv_recebimento", venda.id))
        _receber_venda_pdv_faturada(env, venda)
        if antes is None and _existente(env, referencia("pdv_recebimento", venda.id)) is not None:
            feitas += 1
    return feitas


# --------------------------------------------------------------------------- impostos da venda (documento fiscal)
def _tag(xml: str, nome: str, dentro: str | None = None) -> Decimal:
    if dentro:
        bloco = re.search(rf"<{dentro}\b[^>]*>(.*?)</{dentro}>", xml, re.S)
        xml = bloco.group(1) if bloco else ""
    m = re.search(rf"<{nome}>([\d.]+)</{nome}>", xml)
    return _d(m.group(1)) if m else ZERO


def valores_do_xml(xml: str, documento: str) -> dict:
    """Totais do documento autorizado: base (mercadoria/serviço líquido), ICMS, ICMS UF destino, PIS, COFINS, ISS,
    ICMS-ST, IPI e IBS/CBS (do ``IBSCBSTot``, nunca somando os itens de novo)."""
    xml = xml or ""
    vazio = {"saida": True, "base": ZERO, "icms": ZERO, "difal": ZERO, "pis": ZERO, "cofins": ZERO, "iss": ZERO,
             "st": ZERO, "ipi": ZERO, "ibs": ZERO, "cbs": ZERO}
    if documento in ("nfe", "nfce"):
        tot = "ICMSTot"
        return {**vazio, "saida": (re.search(r"<tpNF>(\d)</tpNF>", xml) or [None, "1"])[1] == "1"
                and (re.search(r"<finNFe>(\d)</finNFe>", xml) or [None, "1"])[1] in ("1", "2"),
                "base": _tag(xml, "vProd", tot) - _tag(xml, "vDesc", tot),
                "icms": _tag(xml, "vICMS", tot), "difal": _tag(xml, "vICMSUFDest", tot),
                "pis": _tag(xml, "vPIS", tot), "cofins": _tag(xml, "vCOFINS", tot),
                "st": _tag(xml, "vST", tot) + _tag(xml, "vFCPST", tot), "ipi": _tag(xml, "vIPI", tot),
                "ibs": _tag(xml, "vIBS", "IBSCBSTot"), "cbs": _tag(xml, "vCBS", "IBSCBSTot")}
    if documento == "cte":                                       # frete prestado: ICMS do transporte sobre o valor da prestação
        normal = (re.search(r"<tpCTe>(\d)</tpCTe>", xml) or [None, "0"])[1] == "0"
        return {**vazio, "saida": normal, "base": _tag(xml, "vTPrest"), "icms": _tag(xml, "vICMS")}
    if documento == "nfse_nacional":                             # serviço: ISSQN da nota; sem o valor, alíquota × serviço
        base = _tag(xml, "vServ")
        iss = _tag(xml, "vISSQN")
        if iss <= 0 and base > 0 and re.search(r"<tribISSQN>1</tribISSQN>", xml):
            m = re.search(r"<pAliq(?:Aplic)?>([\d.]+)</pAliq(?:Aplic)?>", xml)
            if m:
                iss = (base * Decimal(m.group(1)) / 100).quantize(CENT, ROUND_HALF_UP)
        return {**vazio, "base": base, "iss": iss}
    return {**vazio, "saida": False}


REFS_VENDA = ("impostos_venda", "st_ipi_venda", "das_venda")


def _outras_da_origem(env, emitido) -> list:
    """As outras notas do mesmo documento e da mesma origem (a normal e a contingência da mesma venda do PDV)."""
    modelo = getattr(emitido, "origem_modelo", None)
    origem_id = getattr(emitido, "origem_id", None)
    if not modelo or not origem_id:
        return []
    docs = env["fiscal.emitido"].search(Filter.and_(
        Filter.eq("origem_modelo", modelo), Filter.eq("origem_id", str(origem_id)),
        Filter.eq("documento", emitido.documento)), limit=20)
    return [d for d in docs if d.chave and d.chave != emitido.chave]


def _imposto_ja_lancado_na_origem(env, emitido) -> bool:
    """CA4 (plano de contingência do Arquiteto 5.10 item 2; provisório até a E23, que prende o imposto à venda):
    a normal e a contingência da mesma venda autorizadas não lançam o imposto duas vezes."""
    for outra in _outras_da_origem(env, emitido):
        for codigo in REFS_VENDA:
            mov = _existente(env, referencia(codigo, outra.chave))
            if mov is not None and not mov.estornado:
                return True
    return False


def _data_competencia(env, emitido):
    """Data contábil da provisão: a competência do documento (``data_documento``, da emissão), não o dia em que a
    autorização chegou — contingência transmitida na virada do mês provisiona no mês da venda. Sem a data, hoje."""
    valor = getattr(emitido, "data_documento", None)
    if isinstance(valor, str) and valor:
        import datetime as _dt

        try:
            return _dt.date.fromisoformat(valor[:10])
        except ValueError:
            pass
    if valor:
        return valor
    from ..mooduo_fatura import servico as F

    return F._hoje(env)


def lancar_impostos_venda(env, emitido) -> None:
    """Provisão dos tributos da nota autorizada (só produção), pelos valores do XML: no regime normal, ICMS, PIS,
    COFINS, IBS e CBS como dedução da receita contra o a recolher de cada um (PIS/COFINS sem destaque na nota são
    estimados pela alíquota do regime sobre a base), ISS e DIFAL; ICMS-ST e IPI cobrados do cliente por fora do
    total da fatura viram título a receber contra o a recolher. Simples Nacional: sem provisão separada desses
    tributos (estão no DAS estimado pela alíquota efetiva); só DIFAL e ICMS-ST retido, que ficam fora do DAS.
    Idempotente pela chave (``auto:impostos_venda:<chave>`` e irmãs); o cancelamento estorna na data local oficial."""
    if (emitido.ambiente or 0) != 1 or not emitido.chave:
        return
    if getattr(emitido, "data_cancelamento_origem", None) == "local":
        # baixa local (6a): a nota nunca teve efeito fiscal, então não há imposto a lançar nem a estornar. Lançamento
        # que exista por engano fica para o Contador (diagnóstico, item 12), não é estornado em silêncio.
        return
    if emitido.situacao == "cancelada":
        if any(d.situacao == "autorizada" for d in _outras_da_origem(env, emitido)):
            return                               # CA4: 110112 / outra nota autorizada da mesma venda; nada se estorna
        if getattr(emitido, "data_cancelamento_origem", None) == "estimada":
            # 6a (parecer do Contador 7.5): a data estimada não vem do instante oficial do autorizador. O estorno do
            # imposto não sai sozinho; a nota fica listada no diagnóstico (item 11) para o Contador conferir a data.
            # Regra do estorno contábil: retorno = data local de data_cancelamento; estimada = só depois da
            # conferência do Contador; local = sem estorno de imposto.
            return
        data_estorno = None
        if getattr(emitido, "data_cancelamento_origem", None) == "retorno":
            from ..mooduo_fiscal_br import cancelamento as _canc

            data_estorno = _canc.data_local(env, emitido)
        for codigo in REFS_VENDA:
            estornar(env, referencia(codigo, emitido.chave), data=data_estorno)
        return
    if emitido.situacao != "autorizada" or not emitido.xml_autorizado:
        return
    if _imposto_ja_lancado_na_origem(env, emitido):
        return                                   # CA4: um lançamento de imposto só por venda
    v = valores_do_xml(emitido.xml_autorizado, emitido.documento)
    if not v["saida"]:
        return
    simples = regras.classe_regime(env) == "simples"
    data = _data_competencia(env, emitido)
    try:
        _lancar_st_ipi_venda(env, emitido, v, data=data)
    except Exception:  # noqa: BLE001 — um imposto não impede o outro
        log.warning("ICMS-ST/IPI da venda %s não lançados", emitido.chave, exc_info=True)
    if simples:
        try:
            _lancar_das_venda(env, emitido, v, data=data)
        except Exception:  # noqa: BLE001
            log.warning("DAS da venda %s não lançado", emitido.chave, exc_info=True)
    pis, cofins = v["pis"], v["cofins"]
    if not simples and (pis <= 0 or cofins <= 0) and v["base"] > 0:
        a_pis, a_cofins = regras.aliquotas_pis_cofins(env)
        pis = pis if pis > 0 else (v["base"] * a_pis / 100).quantize(CENT, ROUND_HALF_UP)
        cofins = cofins if cofins > 0 else (v["base"] * a_cofins / 100).quantize(CENT, ROUND_HALF_UP)
    valores = [("difal_venda", v["difal"])]
    if not simples:
        valores += [("icms_venda", v["icms"]), ("pis_venda", pis), ("cofins_venda", cofins),
                    ("ibs_venda", v["ibs"]), ("cbs_venda", v["cbs"]), ("issqn_venda", v["iss"])]
    partidas = []
    for codigo, valor in valores:
        valor = _d(valor)
        if valor <= 0:
            continue
        d, c = contas(env, codigo)
        if d is None or c is None:
            continue
        rotulo = f"{_descricao(codigo)} — {emitido.documento.upper()} {emitido.numero or ''}".strip()
        partidas += [(d, valor, ZERO, rotulo), (c, ZERO, valor, rotulo)]
    if partidas:
        lancar_partidas(env, referencia("impostos_venda", emitido.chave), partidas, data=data,
                        narracao=f"Impostos da venda — {emitido.documento.upper()} {emitido.numero or ''}".strip(),
                        emitido_id=emitido.id)


def lancar_estorno_impostos_devolucao(env, dev, fatura) -> None:
    """Devolução de venda: os impostos lançados sobre a NF-e da fatura (produção) voltam na proporção devolvida.

    Uma vez só por devolução (ref ``auto:devolucao_impostos:<devolução>``). Sem NF-e autorizada em produção não houve
    imposto lançado, então não há o que devolver."""
    if "fiscal.emitido" not in env or _d(fatura.valor_total) <= 0:
        return
    ref = referencia("devolucao_impostos", dev.id)
    if _existente(env, ref) is not None:
        return
    from ..mooduo_fatura import servico as F

    for emitido in env["fiscal.emitido"].search(Filter.and_(
            Filter.eq("origem_modelo", "fin.movimento"), Filter.eq("origem_id", str(fatura.id)),
            Filter.eq("situacao", "autorizada")), limit=5):
        originais = [o for o in (_existente(env, referencia(c, emitido.chave)) for c in ("impostos_venda", "das_venda"))
                     if o is not None and not o.estornado]
        if not originais:
            continue
        fracao = min(_d(dev.valor_total) / _d(fatura.valor_total), Decimal("1"))
        partidas = []
        for ln in (ln for original in originais for ln in F._linhas(env, original)):
            deb, cred = _d(ln.debito) * fracao, _d(ln.credito) * fracao
            conta = env["fin.conta"].browse([ln.conta_id]) if ln.conta_id else None
            if conta is None or (_d(deb) <= 0 and _d(cred) <= 0):
                continue
            partidas.append((conta, _d(cred), _d(deb), f"Devolução — {ln.nome or ''}".strip()))
        if partidas:
            lancar_partidas(env, ref, partidas, data=getattr(dev, "data", None),
                            narracao=f"Impostos da devolução {dev.nome or ''} (NF-e {emitido.numero or ''})".strip(),
                            emitido_id=emitido.id)
            return


# --------------------------------------------------------------------------- gancho
_ACOES = {
    "fin.movimento_caixa": ("criado", lancar_caixa),
    "fin.sessao_forma": ("criado", lancar_quebra),
    "estoque.movimento": ("criado", lancar_estoque),
    "fiscal.emitido": (None, lancar_impostos_venda),
    "fin.sessao_caixa": ("criado", lancar_abertura),
    "pos.venda": (None, lancar_venda_pdv),
}


def _gancho(records, action) -> None:
    alvo = _ACOES.get(getattr(records, "_name", ""))
    if not alvo or not records or "fin.movimento" not in records.env:
        return
    quando, func = alvo
    if quando and action != quando:
        return
    from mooduo.orm import Environment

    env = records.env
    for rec in records:
        cid = getattr(rec, "company_id", None) or env.company_id
        e2 = env if cid == env.company_id else Environment(
            env.conn, user_id=env.user_id, company_id=cid, company_ids=list(dict.fromkeys([*env.company_ids, cid])),
            node_id=env.node_id, node_tag=env.node_tag)
        try:
            with env.conn.transaction():
                if e2 is not env:
                    e2.apply_db_context()
                func(e2, rec)
        except Exception:  # noqa: BLE001 — a contabilidade não pode travar a venda/fechamento/emissão
            log.warning("lançamento automático de %s %s não gravado", records._name, rec.id, exc_info=True)
        finally:
            if e2 is not env:
                env.apply_db_context()


def instalar_hooks() -> None:
    from mooduo.orm import post_write_hooks

    if _gancho not in post_write_hooks:
        post_write_hooks.append(_gancho)


instalar_hooks()


# --------------------------------------------------------------------------- ICMS-ST e IPI da venda
def _fatura_do_emitido(env, emitido):
    if (emitido.origem_modelo or "") != "fin.movimento" or not emitido.origem_id:
        return None
    try:
        import uuid as _uuid

        mov = env["fin.movimento"].browse([_uuid.UUID(str(emitido.origem_id))])
    except Exception:  # noqa: BLE001
        return None
    return mov or None


def _lancar_st_ipi_venda(env, emitido, v, *, data=None) -> None:
    """ICMS-ST retido (substituto) e IPI destacado: o cliente paga junto com a nota, mas a fatura só tem o valor dos
    produtos. Nasce um título a receber do cliente (ICMS-ST + IPI) contra o ST e o IPI a recolher — é a provisão
    desses tributos, sem passar pelo resultado (não são despesa da empresa). Uma vez por chave."""
    st, ipi = _d(v.get("st")), _d(v.get("ipi"))
    if st <= 0 and ipi <= 0:
        return
    ref = referencia("st_ipi_venda", emitido.chave)
    if _existente(env, ref) is not None:
        return
    from ..mooduo_fatura import servico as F

    fatura = _fatura_do_emitido(env, emitido)
    parceiro = fatura.parceiro_id if fatura else None
    nota = f"{emitido.documento.upper()} {emitido.numero or ''}".strip()
    credito = []
    for codigo, valor in (("icms_st_venda", st), ("ipi_venda", ipi)):
        if valor <= 0:
            continue
        _dd, c = contas(env, codigo)
        if c is None:
            log.warning("venda %s: regra %s sem conta para o regime da empresa (nada lançado)", emitido.chave, codigo)
            continue
        credito.append((c, ZERO, valor, f"{_descricao(codigo)} — {nota}"))
    total = sum((x[2] for x in credito), ZERO)
    if total <= 0:
        return
    cliente = F.conta_do_parceiro(env, parceiro, "receber") if parceiro else contas(env, "icms_st_venda")[0]
    vencimento = (fatura.data_vencimento if fatura else None) or None
    partidas = [(cliente, total, ZERO, f"ICMS-ST e IPI cobrados do cliente — {nota}")] + credito
    lancar_partidas(env, ref, partidas, data=data, narracao=f"ICMS-ST e IPI da venda — {nota}", parceiro_id=parceiro,
                    titulo={"indice": 0, "vencimento": vencimento} if parceiro else None, emitido_id=emitido.id)


# --------------------------------------------------------------------------- DAS do Simples Nacional
# Anexo I (comércio) e Anexo III (serviços) da LC 123/2006: (receita bruta 12 meses até, alíquota nominal %, dedução R$)
ANEXO_I = [(180000, "4.00", 0), (360000, "7.30", 5940), (720000, "9.50", 13860), (1800000, "10.70", 22500),
           (3600000, "14.30", 87300), (4800000, "19.00", 378000)]
ANEXO_III = [(180000, "6.00", 0), (360000, "11.20", 9360), (720000, "13.50", 17640), (1800000, "16.00", 35640),
             (3600000, "21.00", 125640), (4800000, "33.00", 648000)]


def aliquota_efetiva_simples(rbt12, anexo: str = "I") -> Decimal:
    """Alíquota efetiva do DAS (%): (RBT12 × nominal − dedução) / RBT12. Sem receita nos 12 meses, a nominal da 1ª faixa."""
    tabela = ANEXO_III if anexo == "III" else ANEXO_I
    rbt12 = _d(rbt12)
    if rbt12 <= 0:
        return Decimal(tabela[0][1])
    for teto, nominal, deducao in tabela:
        if rbt12 <= teto:
            break
    efetiva = (rbt12 * Decimal(nominal) / 100 - Decimal(deducao)) / rbt12 * 100
    return efetiva.quantize(Decimal("0.0001"), ROUND_HALF_UP)


def receita_12_meses(env, ate) -> Decimal:
    """RBT12: receita bruta lançada (contas 3.1) nos 12 meses antes do mês de ``ate``."""
    inicio_mes = ate.replace(day=1)
    inicio = inicio_mes.replace(year=inicio_mes.year - 1)
    row = env.conn.execute(
        """SELECT COALESCE(SUM(l.credito - l.debito), 0) FROM fin_movimento_linha l
             JOIN fin_movimento m ON m.id = l.movimento_id JOIN fin_conta c ON c.id = l.conta_id
            WHERE m.company_id = %s AND m.estado = 'lancado' AND c.codigo LIKE '3.1.%%'
              AND m.data >= %s AND m.data < %s""", (env.company_id, inicio, inicio_mes)).fetchone()
    return _d(row[0] if row else 0)


def _lancar_das_venda(env, emitido, v, *, data=None) -> None:
    """DAS estimado sobre a receita da nota (Simples): base × alíquota efetiva do anexo (I mercadoria, III serviço),
    pela receita dos 12 meses anteriores à competência da nota. A apuração do mês acerta pelo valor real do PGDAS,
    se informado. É a única provisão de tributo próprio do Simples: ICMS, PIS, COFINS, IBS e CBS estão no DAS."""
    base = _d(v.get("base"))
    if base <= 0:
        return
    ref = referencia("das_venda", emitido.chave)
    if _existente(env, ref) is not None:
        return
    from ..mooduo_fatura import servico as F

    data = data or F._hoje(env)
    anexo = "III" if emitido.documento == "nfse_nacional" else "I"
    aliq = aliquota_efetiva_simples(receita_12_meses(env, data), anexo)
    das = (base * aliq / 100).quantize(CENT, ROUND_HALF_UP)
    d, c = contas(env, "das_venda")
    if das <= 0 or d is None or c is None:
        return
    nota = f"{emitido.documento.upper()} {emitido.numero or ''}".strip()
    rotulo = f"DAS estimado {aliq.normalize():f}% (Anexo {anexo}) — {nota}"
    lancar_partidas(env, ref, [(d, das, ZERO, rotulo), (c, ZERO, das, rotulo)], data=data, narracao=rotulo,
                    emitido_id=emitido.id)
