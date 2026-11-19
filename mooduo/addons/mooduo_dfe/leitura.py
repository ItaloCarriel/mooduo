"""Leitura do XML de NF-e e CT-e para a ficha do documento (emitente, itens, totais, cobrança, protocolo…).

Procura por *local-name*: a SEFAZ varia namespaces e versões do schema. Valores monetários viram
``Decimal``; o que não existe no XML vem vazio, nunca levanta erro por falta de um campo opcional.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal, InvalidOperation

from lxml import etree

FORMAS_PAGAMENTO = {
    "01": "Dinheiro", "02": "Cheque", "03": "Cartão de crédito", "04": "Cartão de débito", "05": "Crédito loja",
    "10": "Vale alimentação", "11": "Vale refeição", "12": "Vale presente", "13": "Vale combustível",
    "15": "Boleto bancário", "16": "Depósito bancário", "17": "PIX", "18": "Transferência", "19": "Programa de fidelidade",
    "90": "Sem pagamento", "99": "Outros",
}
MODALIDADE_FRETE = {"0": "Por conta do emitente", "1": "Por conta do destinatário", "2": "Por conta de terceiros",
                    "3": "Próprio do remetente", "4": "Próprio do destinatário", "9": "Sem frete"}
TIPO_OPERACAO = {"0": "Entrada", "1": "Saída"}
FINALIDADE = {"1": "Normal", "2": "Complementar", "3": "Ajuste", "4": "Devolução"}


def _filho(no, nome):
    if no is None:
        return None
    for e in no:
        if isinstance(e.tag, str) and etree.QName(e).localname == nome:
            return e
    return None


def _filhos(no, nome) -> list:
    return [] if no is None else [e for e in no if isinstance(e.tag, str) and etree.QName(e).localname == nome]


def _desc(no, nome):
    if no is None:
        return None
    achados = no.xpath(f".//*[local-name()='{nome}']")
    return achados[0] if achados else None


def _caminho(no, *nomes):
    for n in nomes:
        no = _filho(no, n)
        if no is None:
            return None
    return no


def _t(no, nome: str) -> str:
    e = _filho(no, nome)
    return "" if e is None or e.text is None else e.text.strip()


def _dec(valor: str):
    try:
        return Decimal(str(valor).replace(",", "."))
    except (InvalidOperation, ValueError):
        return None


def _data(valor: str):
    try:
        return dt.datetime.fromisoformat((valor or "").strip())
    except ValueError:
        return None


def _parte(bloco) -> dict:
    if bloco is None:
        return {}
    end = None
    for n in ("enderEmit", "enderDest", "enderReme", "enderExped", "enderReceb", "enderToma"):
        end = _filho(bloco, n)
        if end is not None:
            break
    d = {"nome": _t(bloco, "xNome"), "fantasia": _t(bloco, "xFant"), "documento": _t(bloco, "CNPJ") or _t(bloco, "CPF"),
         "ie": _t(bloco, "IE"), "telefone": _t(end, "fone") or _t(bloco, "fone"), "email": _t(bloco, "email"),
         "endereco": "", "cidade": "", "cep": ""}
    if end is not None:
        d["endereco"] = ", ".join(p for p in (_t(end, "xLgr"), _t(end, "nro"), _t(end, "xCpl"), _t(end, "xBairro")) if p)
        d["cidade"] = " / ".join(p for p in (_t(end, "xMun"), _t(end, "UF")) if p)
        d["cep"] = _t(end, "CEP")
    return d


def _protocolo(arvore) -> dict:
    p = _desc(arvore, "infProt")
    if p is None:
        return {}
    return {"numero": _t(p, "nProt"), "cstat": _t(p, "cStat"), "motivo": _t(p, "xMotivo"),
            "recebido_em": _data(_t(p, "dhRecbto"))}


def _nfe(inf, arvore) -> dict:
    ide, total = _filho(inf, "ide"), _caminho(inf, "total", "ICMSTot")
    itens = []
    for det in _filhos(inf, "det"):
        prod = _filho(det, "prod")
        if prod is None:
            continue
        itens.append({"n": det.get("nItem") or "", "codigo": _t(prod, "cProd"), "descricao": _t(prod, "xProd"),
                      "ncm": _t(prod, "NCM"), "cfop": _t(prod, "CFOP"), "unidade": _t(prod, "uCom"),
                      "quantidade": _dec(_t(prod, "qCom")), "unitario": _dec(_t(prod, "vUnCom")),
                      "desconto": _dec(_t(prod, "vDesc")), "total": _dec(_t(prod, "vProd")), "gtin": _t(prod, "cEAN")})
    cobr = _filho(inf, "cobr")
    duplicatas = [{"numero": _t(d, "nDup"), "vencimento": _t(d, "dVenc"), "valor": _dec(_t(d, "vDup"))}
                  for d in _filhos(cobr, "dup")]
    pagamentos = [{"forma": FORMAS_PAGAMENTO.get(_t(p, "tPag"), _t(p, "tPag")), "valor": _dec(_t(p, "vPag"))}
                  for p in inf.xpath(".//*[local-name()='detPag']")]
    transp = _filho(inf, "transp")
    transportadora = _filho(transp, "transporta")
    vol = _filho(transp, "vol")
    totais = {}
    if total is not None:
        for rotulo, campo in (("Produtos", "vProd"), ("Frete", "vFrete"), ("Seguro", "vSeg"), ("Desconto", "vDesc"),
                              ("Outras despesas", "vOutro"), ("Base ICMS", "vBC"), ("ICMS", "vICMS"),
                              ("ICMS ST", "vST"), ("IPI", "vIPI"), ("PIS", "vPIS"), ("COFINS", "vCOFINS"),
                              ("Total da nota", "vNF")):
            totais[rotulo] = _dec(_t(total, campo))
    return {
        "natureza": _t(ide, "natOp"), "modelo": _t(ide, "mod"), "serie": _t(ide, "serie"), "numero": _t(ide, "nNF"),
        "emissao": _data(_t(ide, "dhEmi")), "saida": _data(_t(ide, "dhSaiEnt")),
        "tipo_operacao": TIPO_OPERACAO.get(_t(ide, "tpNF"), ""), "finalidade": FINALIDADE.get(_t(ide, "finNFe"), ""),
        "emitente": _parte(_filho(inf, "emit")), "destinatario": _parte(_filho(inf, "dest")),
        "itens": itens, "duplicatas": duplicatas, "pagamentos": pagamentos, "totais": totais,
        "frete": MODALIDADE_FRETE.get(_t(transp, "modFrete"), ""),
        "transportadora": _t(transportadora, "xNome"),
        "volumes": " · ".join(p for p in (_t(vol, "qVol"), _t(vol, "esp"), (_t(vol, "pesoB") + " kg bruto") if _t(vol, "pesoB") else "") if p),
        "protocolo": _protocolo(arvore),
        "informacoes": _t(_filho(inf, "infAdic"), "infCpl"),
    }


def _cte(inf, arvore) -> dict:
    ide, prest = _filho(inf, "ide"), _filho(inf, "vPrest")
    componentes = [{"descricao": _t(c, "xNome"), "total": _dec(_t(c, "vComp"))} for c in _filhos(prest, "Comp")]
    notas = [_t(n, "chave") for n in inf.xpath(".//*[local-name()='infNFe']")]
    return {
        "natureza": _t(ide, "natOp"), "modelo": _t(ide, "mod"), "serie": _t(ide, "serie"), "numero": _t(ide, "nCT"),
        "emissao": _data(_t(ide, "dhEmi")), "saida": None, "tipo_operacao": "", "finalidade": "",
        "percurso": f"{_t(ide, 'xMunIni')}/{_t(ide, 'UFIni')} → {_t(ide, 'xMunFim')}/{_t(ide, 'UFFim')}",
        "emitente": _parte(_filho(inf, "emit")), "destinatario": _parte(_filho(inf, "dest")),
        "remetente": _parte(_filho(inf, "rem")), "tomador": _parte(_filho(inf, "toma3") or _filho(inf, "toma4")),
        "itens": [], "componentes": componentes, "notas_ligadas": [c for c in notas if c],
        "duplicatas": [], "pagamentos": [],
        "totais": {"Valor da prestação": _dec(_t(prest, "vTPrest")), "A receber": _dec(_t(prest, "vRec"))},
        "frete": "", "transportadora": "", "volumes": "", "protocolo": _protocolo(arvore), "informacoes": "",
    }


SITUACAO_POR_CSTAT = {"100": "Autorizada", "150": "Autorizada", "101": "Cancelada", "151": "Cancelada",
                      "155": "Cancelada", "110": "Denegada", "301": "Denegada", "302": "Denegada"}


def situacao_fiscal(tipo: str, xml: str | bytes) -> str:
    """Situação na SEFAZ em texto: nota/CT-e completo pelo protocolo; resumo pela situação que ele traz."""
    if tipo in ("nfe", "cte"):
        d = ler(xml)
        cstat = (d.get("protocolo") or {}).get("cstat", "")
        return SITUACAO_POR_CSTAT.get(cstat, "Autorizada")
    if tipo == "resumo_nfe":
        return ler_resumo(xml).get("situacao") or ""
    return ""


def ler(xml: str | bytes) -> dict:
    """Dados da ficha. Devolve ``{"erro": …}`` se o XML não for uma NF-e/CT-e completa."""
    try:
        arvore = etree.fromstring(xml.encode("utf-8") if isinstance(xml, str) else xml)
    except etree.XMLSyntaxError as erro:
        return {"erro": f"o XML não pôde ser lido: {erro}"}
    inf = _desc(arvore, "infCte") or _desc(arvore, "infCTe")     # primeiro o CT-e: ele também traz <infNFe> (as notas que leva)
    if inf is not None:
        return _cte(inf, arvore)
    inf = _desc(arvore, "infNFe")
    if inf is not None:
        return _nfe(inf, arvore)
    return {"erro": "este documento não é uma NF-e ou CT-e completa (resumos e eventos não têm itens nem totais)."}


def ler_resumo(xml: str | bytes) -> dict:
    """Dados do resumo (resNFe): o pouco que a SEFAZ entrega antes da manifestação."""
    try:
        r = etree.fromstring(xml.encode("utf-8") if isinstance(xml, str) else xml)
    except etree.XMLSyntaxError:
        return {}
    SIT = {"1": "Autorizada", "2": "Denegada", "3": "Cancelada"}
    t = lambda n: (_desc(r, n).text or "").strip() if _desc(r, n) is not None else ""  # noqa: E731
    return {"situacao": SIT.get(t("cSitNFe"), t("cSitNFe")), "protocolo": t("nProt"), "emissao": _data(t("dhEmi")),
            "valor": _dec(t("vNF"))}
