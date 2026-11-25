"""Lançamentos automáticos das regras contábeis nos pontos onde o movimento já existe no sistema.

Cada lançamento é um ``fin.movimento`` do tipo ``lancamento`` com ``origem = "regra_contabil"`` e ``ref`` =
``auto:<regra>:<chave do documento>``. A ``ref`` é a trava de idempotência: reemissão, sincronização ou um segundo
gatilho do mesmo documento encontram o lançamento já feito e não duplicam. Nada aqui reescreve lançamento antigo:
o gancho só age em registro criado ou alterado daqui em diante.

Pontos ligados (ver ``docs/contas_por_movimentacao.md``):

* caixa do PDV: suprimento, sangria e quebra (falta/sobra) do dinheiro no fechamento;
* estoque manual: ajuste de inventário (sobra/falta) e perda, pelo custo do produto;
* impostos da venda: ICMS próprio, PIS/COFINS (pelo regime), ISS e DIFAL do documento fiscal autorizado em produção,
  com estorno quando o documento é cancelado.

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

# estoque.movimento manual: (tipo, motivo) -> regra
REGRA_ESTOQUE = {
    ("entrada", "ajuste"): "inventario_sobra",
    ("saida", "ajuste"): "inventario_falta",
    ("saida", "perda"): "perda_avaria_validade",
}
REGRA_CAIXA = {"suprimento": "pdv_suprimento", "sangria": "pdv_sangria"}


def _d(v) -> Decimal:
    try:
        return Decimal(str(v or 0)).quantize(CENT, ROUND_HALF_UP)
    except Exception:  # noqa: BLE001
        return ZERO


def _descricao(codigo: str) -> str:
    return next((r.nome for r in regras.REGRAS if r.codigo == codigo), codigo)


def referencia(codigo: str, chave) -> str:
    return f"auto:{codigo}:{chave}"


def _existente(env, ref: str):
    achou = env["fin.movimento"].search(
        Filter.and_(Filter.eq("ref", ref), Filter.eq("origem", ORIGEM), Filter.ne("estado", "cancelado")), limit=1)
    return achou if achou else None


def lancar_partidas(env, ref: str, partidas: list[tuple], *, data=None, narracao: str | None = None,
                    parceiro_id=None):
    """Lança ``partidas`` [(conta, débito, crédito, nome)] uma única vez por ``ref``. Devolve o movimento (novo ou o
    que já existia) ou ``None`` se não há valor a lançar."""
    if "fin.movimento" not in env:
        return None
    ja = _existente(env, ref)
    if ja is not None:
        return ja
    linhas, seq = [], 10
    for conta, deb, cred, nome in partidas:
        deb, cred = _d(deb), _d(cred)
        if conta is None or (deb == 0 and cred == 0):
            continue
        linhas.append({"conta_id": conta.id, "debito": deb, "credito": cred, "nome": nome[:250],
                       "tipo_linha": "lancamento", "sequencia": seq, "parceiro_id": parceiro_id})
        seq += 10
    if not linhas or sum(x["debito"] for x in linhas) != sum(x["credito"] for x in linhas):
        return None
    from ..mooduo_fatura import servico as F

    mov = env["fin.movimento"].create({
        "tipo": "lancamento", "diario_id": F.diario(env, "lancamento").id, "data": data or F._hoje(env),
        "ref": ref, "origem": ORIGEM, "narracao": narracao or ref, "parceiro_id": parceiro_id,
    })
    mov.write({"linha_ids": [("create", ln) for ln in linhas]})
    return F.lancar(env, mov)


def lancar_regra(env, codigo: str, valor, chave, *, debito=None, credito=None, inverter: bool = False,
                 data=None, nome: str | None = None, parceiro_id=None):
    """Lança ``valor`` nas contas da regra ``codigo`` da empresa (débito/crédito podem ser trocados por conta própria,
    p. ex. o estoque do tipo do produto). ``None`` se a regra não se aplica ao regime ou não tem as duas contas."""
    valor = _d(valor)
    if valor <= 0:
        return None
    d, c = regras.contas_da_regra(env, codigo)
    d, c = debito or d, credito or c
    if d is None or c is None:
        return None
    if inverter:
        d, c = c, d
    rotulo = nome or _descricao(codigo)
    return lancar_partidas(env, referencia(codigo, chave), [(d, valor, ZERO, rotulo), (c, ZERO, valor, rotulo)],
                           data=data, narracao=rotulo, parceiro_id=parceiro_id)


def estornar(env, ref: str):
    """Estorna o lançamento automático ``ref`` (uma vez só)."""
    mov = _existente(env, ref)
    if mov is None or mov.estornado or mov.estado != "lancado":
        return None
    from ..mooduo_fatura import servico as F

    return F.estornar_movimento(env, mov)


# --------------------------------------------------------------------------- caixa do PDV
def lancar_caixa(env, mov) -> None:
    codigo = REGRA_CAIXA.get(mov.tipo or "")
    if codigo:
        lancar_regra(env, codigo, mov.valor, mov.id, nome=f"{_descricao(codigo)}"
                     f"{' — ' + mov.motivo if mov.motivo else ''}")


def lancar_quebra(env, conf) -> None:
    """Quebra de caixa: só o dinheiro (cartão e PIX se conciliam com a operadora/banco, não são quebra)."""
    forma = env["pgto.forma"].browse([conf.forma_id]) if conf.forma_id else None
    if not forma or (forma.tipo or "") != "dinheiro":
        return
    dif = _d(conf.valor_contado) - _d(conf.valor_sistema)
    if dif < 0:
        lancar_regra(env, "pdv_quebra_falta", -dif, conf.id)
    elif dif > 0:
        lancar_regra(env, "pdv_quebra_sobra", dif, conf.id)


# --------------------------------------------------------------------------- estoque manual
def lancar_estoque(env, mov) -> None:
    if (mov.origem or "") != "manual":
        return
    codigo = REGRA_ESTOQUE.get((mov.tipo or "", mov.motivo or ""))
    if not codigo or not mov.produto_id or "valor_compra" not in env["core.produto"]._fields:
        return
    if regras.tipo_sem_estoque(env, mov.produto_id):
        return
    prod = env["core.produto"].browse([mov.produto_id])
    valor = (abs(Decimal(str(mov.quantidade or 0))) * Decimal(str(prod.valor_compra or 0))).quantize(CENT, ROUND_HALF_UP)
    from ..mooduo_fatura import servico as F

    estoque = F._conta_do_tipo(env, mov.produto_id, "estoque")      # o estoque do tipo do produto, se houver
    kw = {"debito": estoque} if mov.tipo == "entrada" else {"credito": estoque}
    lancar_regra(env, codigo, valor, mov.id, nome=f"{_descricao(codigo)} — {prod.display_name}",
                 **kw)


# --------------------------------------------------------------------------- impostos da venda (documento fiscal)
def _tag(xml: str, nome: str, dentro: str | None = None) -> Decimal:
    if dentro:
        bloco = re.search(rf"<{dentro}\b[^>]*>(.*?)</{dentro}>", xml, re.S)
        xml = bloco.group(1) if bloco else ""
    m = re.search(rf"<{nome}>([\d.]+)</{nome}>", xml)
    return _d(m.group(1)) if m else ZERO


def valores_do_xml(xml: str, documento: str) -> dict:
    """Totais do documento autorizado: base (mercadoria/serviço líquido), ICMS, ICMS UF destino, PIS, COFINS, ISS."""
    xml = xml or ""
    if documento in ("nfe", "nfce"):
        tot = "ICMSTot"
        return {"saida": (re.search(r"<tpNF>(\d)</tpNF>", xml) or [None, "1"])[1] == "1"
                and (re.search(r"<finNFe>(\d)</finNFe>", xml) or [None, "1"])[1] in ("1", "2"),
                "base": _tag(xml, "vProd", tot) - _tag(xml, "vDesc", tot),
                "icms": _tag(xml, "vICMS", tot), "difal": _tag(xml, "vICMSUFDest", tot),
                "pis": _tag(xml, "vPIS", tot), "cofins": _tag(xml, "vCOFINS", tot), "iss": ZERO}
    return {"saida": True, "base": _tag(xml, "vServ") or _tag(xml, "vServPrest"), "icms": ZERO, "difal": ZERO,
            "pis": ZERO, "cofins": ZERO, "iss": _tag(xml, "vISSQN")}


def lancar_impostos_venda(env, emitido) -> None:
    """ICMS, PIS/COFINS, ISS e DIFAL da venda autorizada (só produção). Simples Nacional: só DIFAL (o resto vai no DAS,
    que ainda não tem alíquota configurada)."""
    if (emitido.ambiente or 0) != 1 or not emitido.chave:
        return
    if emitido.situacao == "cancelada":
        estornar(env, referencia("impostos_venda", emitido.chave))
        return
    if emitido.situacao != "autorizada" or not emitido.xml_autorizado:
        return
    v = valores_do_xml(emitido.xml_autorizado, emitido.documento)
    if not v["saida"]:
        return
    simples = regras.classe_regime(env) == "simples"
    pis, cofins = v["pis"], v["cofins"]
    if not simples and (pis <= 0 or cofins <= 0) and v["base"] > 0:
        a_pis, a_cofins = regras.aliquotas_pis_cofins(env)
        pis = pis if pis > 0 else (v["base"] * a_pis / 100).quantize(CENT, ROUND_HALF_UP)
        cofins = cofins if cofins > 0 else (v["base"] * a_cofins / 100).quantize(CENT, ROUND_HALF_UP)
    valores = [("difal_venda", v["difal"])]
    if not simples:
        valores += [("icms_venda", v["icms"]), ("pis_venda", pis), ("cofins_venda", cofins), ("issqn_venda", v["iss"])]
    partidas = []
    for codigo, valor in valores:
        valor = _d(valor)
        if valor <= 0:
            continue
        d, c = regras.contas_da_regra(env, codigo)
        if d is None or c is None:
            continue
        rotulo = f"{_descricao(codigo)} — {emitido.documento.upper()} {emitido.numero or ''}".strip()
        partidas += [(d, valor, ZERO, rotulo), (c, ZERO, valor, rotulo)]
    if partidas:
        lancar_partidas(env, referencia("impostos_venda", emitido.chave), partidas,
                        narracao=f"Impostos da venda — {emitido.documento.upper()} {emitido.numero or ''}".strip())


# --------------------------------------------------------------------------- gancho
_ACOES = {
    "fin.movimento_caixa": ("criado", lancar_caixa),
    "fin.sessao_forma": ("criado", lancar_quebra),
    "estoque.movimento": ("criado", lancar_estoque),
    "fiscal.emitido": (None, lancar_impostos_venda),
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
