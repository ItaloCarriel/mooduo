"""Leitura da NF-e do fornecedor para a entrada de mercadoria: cabeçalho, emitente, itens (com impostos e dados de
rastreio), totais, duplicatas, pagamento e transporte. Procura por *local-name* (a SEFAZ varia namespaces)."""

from __future__ import annotations

import datetime as dt
import re
from decimal import Decimal, InvalidOperation

from lxml import etree


class XmlInvalido(ValueError):
    pass


def _f(no, nome):
    if no is None:
        return None
    for e in no:
        if isinstance(e.tag, str) and etree.QName(e).localname == nome:
            return e
    return None


def _fs(no, nome):
    return [] if no is None else [e for e in no if isinstance(e.tag, str) and etree.QName(e).localname == nome]


def _d(no, nome):
    if no is None:
        return None
    r = no.xpath(f".//*[local-name()='{nome}']")
    return r[0] if r else None


def _t(no, nome) -> str:
    e = _f(no, nome)
    return "" if e is None or e.text is None else e.text.strip()


def _dec(v, omissao="0") -> Decimal:
    try:
        return Decimal(str(v).replace(",", ".")) if str(v).strip() else Decimal(omissao)
    except InvalidOperation:
        return Decimal(omissao)


def _data(v):
    try:
        return dt.datetime.fromisoformat((v or "").strip())
    except ValueError:
        return None


def _date(v):
    try:
        return dt.date.fromisoformat((v or "").strip()[:10])
    except ValueError:
        return None


def _digitos(v) -> str:
    return re.sub(r"\D", "", v or "")


def _imposto(det, grupo: str) -> dict:
    """Primeiro filho do grupo (ICMS00, ICMSSN102, PISAliq…) com CST/CSOSN, base, alíquota e valor."""
    g = _d(_f(det, "imposto"), grupo)
    inner = None
    if g is not None:
        for e in g:
            if isinstance(e.tag, str):
                inner = e
                break
    if inner is None:
        return {}
    return {"cst": _t(inner, "CST") or _t(inner, "CSOSN"), "origem": _t(inner, "orig"), "base": _t(inner, "vBC"),
            "aliquota": _t(inner, "pICMS") or _t(inner, "pIPI") or _t(inner, "pPIS") or _t(inner, "pCOFINS"),
            "valor": _t(inner, "vICMS") or _t(inner, "vIPI") or _t(inner, "vPIS") or _t(inner, "vCOFINS"),
            "st_valor": _t(inner, "vICMSST"), "st_base": _t(inner, "vBCST"),
            "st_aliquota": _t(inner, "pICMSST"), "reducao": _t(inner, "pRedBC")}


def _item(det) -> dict:
    p = _f(det, "prod")
    ean = _t(p, "cEAN")
    gtin = ean if ean.isdigit() else ""
    rastro = _f(p, "rastro")
    med, comb, veic = _f(p, "med"), _f(p, "comb"), _f(p, "veicProd")
    adicionais = {}
    if rastro is not None:
        adicionais.update(lote=_t(rastro, "nLote"), fabricacao=_t(rastro, "dFab"), validade=_t(rastro, "dVal"))
    if med is not None:
        adicionais["anvisa"] = _t(med, "cProdANVISA")
    if comb is not None:
        adicionais.update(anp=_t(comb, "cProdANP"), glp=_t(comb, "pGLP") or _t(comb, "descANP"))
    if veic is not None:
        adicionais["veiculo"] = {"chassi": _t(veic, "chassi"), "cor": _t(veic, "xCor"), "ano_modelo": _t(veic, "anoMod"),
                                 "ano_fabricacao": _t(veic, "anoFab")}
    icms = _imposto(det, "ICMS")
    return {
        "n": int(det.get("nItem") or 0), "codigo": _t(p, "cProd"), "gtin": gtin, "descricao": _t(p, "xProd"),
        "ncm": _t(p, "NCM"), "cest": _t(p, "CEST"), "cfop": _t(p, "CFOP"), "unidade": _t(p, "uCom"),
        "qtd": _dec(_t(p, "qCom")), "valor_unitario": _dec(_t(p, "vUnCom")), "valor_total": _dec(_t(p, "vProd")),
        "desconto": _dec(_t(p, "vDesc")), "frete": _dec(_t(p, "vFrete")), "seguro": _dec(_t(p, "vSeg")),
        "outras": _dec(_t(p, "vOutro")), "origem": icms.get("origem", ""),
        "impostos": {"icms": icms, "ipi": _imposto(det, "IPI"), "pis": _imposto(det, "PIS"),
                     "cofins": _imposto(det, "COFINS")},
        "adicionais": {k: v for k, v in adicionais.items() if v},
    }


def _parte(bloco) -> dict:
    if bloco is None:
        return {}
    end = _f(bloco, "enderEmit")
    if end is None:
        end = _f(bloco, "enderDest")
    return {"documento": _digitos(_t(bloco, "CNPJ") or _t(bloco, "CPF")), "nome": _t(bloco, "xNome"),
            "fantasia": _t(bloco, "xFant"), "ie": _t(bloco, "IE"), "fone": _digitos(_t(end, "fone")),
            "logradouro": _t(end, "xLgr"), "numero": _t(end, "nro"), "bairro": _t(end, "xBairro"),
            "cidade": _t(end, "xMun"), "uf": _t(end, "UF"), "cep": _digitos(_t(end, "CEP")),
            "endereco": ", ".join(x for x in (_t(end, "xLgr"), _t(end, "nro"), _t(end, "xBairro"), _t(end, "xMun"),
                                              _t(end, "UF")) if x)}


TOTAIS = (("icms_base", "vBC"), ("icms", "vICMS"), ("icms_st_base", "vBCST"), ("icms_st", "vST"), ("produtos", "vProd"),
          ("frete", "vFrete"), ("seguro", "vSeg"), ("ipi", "vIPI"), ("outras", "vOutro"), ("desconto", "vDesc"),
          ("pis", "vPIS"), ("cofins", "vCOFINS"), ("icms_desonerado", "vICMSDeson"),
          ("icms_monofasico_retido", "vICMSMonoRet"), ("nota", "vNF"))


def ler_nfe(xml: str | bytes) -> dict:
    """Dados da NF-e completa. Levanta ``XmlInvalido`` se não for uma nota completa."""
    try:
        raiz = etree.fromstring(xml.encode("utf-8") if isinstance(xml, str) else xml)
    except etree.XMLSyntaxError as erro:
        raise XmlInvalido(f"O XML não pôde ser lido: {erro}") from None
    inf = _d(raiz, "infNFe")
    if inf is None:
        raise XmlInvalido("Este XML não é uma NF-e completa (resumos e eventos não têm itens nem totais).")
    ide, total = _f(inf, "ide"), None
    tot = _d(inf, "ICMSTot")
    total = {k: str(_dec(_t(tot, c))) for k, c in TOTAIS}
    itens = [_item(d) for d in _fs(inf, "det")]
    chave = re.findall(r"\d{44}", inf.get("Id") or "")
    transp = _f(inf, "transp")
    vol = _f(transp, "vol")
    return {
        "chave": chave[0] if chave else "", "numero": _t(ide, "nNF"), "serie": _t(ide, "serie"),
        "emissao": _data(_t(ide, "dhEmi")), "natureza": _t(ide, "natOp"),
        "cfop": itens[0]["cfop"] if itens else "", "emitente": _parte(_f(inf, "emit")),
        "destinatario": _parte(_f(inf, "dest")), "itens": itens, "totais": total,
        "duplicatas": [{"numero": _t(d, "nDup"), "vencimento": _t(d, "dVenc"), "valor": str(_dec(_t(d, "vDup")))}
                       for d in _fs(_f(inf, "cobr"), "dup")],
        "pagamentos": [{"forma": _t(p, "tPag"), "valor": str(_dec(_t(p, "vPag")))}
                       for p in inf.xpath(".//*[local-name()='detPag']")],
        "transporte": {"frete": _t(transp, "modFrete"), "transportadora": _t(_f(transp, "transporta"), "xNome"),
                       "volumes": _t(vol, "qVol"), "especie": _t(vol, "esp"), "peso_bruto": _t(vol, "pesoB")},
        "informacoes": _t(_f(inf, "infAdic"), "infCpl"),
    }
