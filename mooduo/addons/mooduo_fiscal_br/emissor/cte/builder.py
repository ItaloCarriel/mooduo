"""Montagem do XML do CT-e 4.00 (modelo 57, modal rodoviário, serviço normal) — Conhecimento de Transporte Eletrônico.

A ORDEM e a ocorrência dos elementos seguem o XSD oficial do pacote ``PL_CTe_400``; o resultado só vale depois de
passar por ``validator.validar_cte``. Escopo desta versão: CT-e **normal rodoviário** com NF-e transportadas, ICMS
(00, 40/41/51, 90 outra UF não, SN) e IBS/CBS opcional (``gIBSCBS`` pelo mesmo cálculo da NF-e). Complemento,
substituição, anulação, CT-e OS, simplificado, GTV-e e os demais modais levantam ``NotImplementedError``.

Tomador: ``toma3`` (um dos participantes: remetente, expedidor, recebedor ou destinatário) ou ``toma4`` (terceiro).
"""

from __future__ import annotations

import datetime as dt
import random
from dataclasses import dataclass, field
from decimal import Decimal

from lxml import etree

from ..nfe.builder import CODIGO_UF, calcular_ibscbs, chave_acesso, d, dinheiro, percentual  # noqa: F401

NS = "http://www.portalfiscal.inf.br/cte"
VERSAO = "4.00"
MODELO = 57
VER_PROC = "mooduo-cte-1.0"
TOMADOR = {0: "Remetente", 1: "Expedidor", 2: "Recebedor", 3: "Destinatário", 4: "Outro (terceiro)"}
TP_MED = "PESO BRUTO"


def _digitos(v) -> str:
    return "".join(c for c in str(v or "") if c.isdigit())


@dataclass
class Endereco:
    logradouro: str
    numero: str
    bairro: str
    cod_municipio: str
    municipio: str
    uf: str
    cep: str = ""
    complemento: str = ""
    fone: str = ""


@dataclass
class Parte:
    """Remetente, destinatário, expedidor, recebedor ou tomador terceiro."""
    documento: str                  # CNPJ/CPF — só dígitos
    nome: str
    endereco: Endereco
    ie: str = ""
    fone: str = ""
    email: str = ""
    fantasia: str = ""


@dataclass
class EmitenteCTe:
    cnpj: str
    nome: str
    endereco: Endereco
    ie: str
    crt: int = 3
    fantasia: str = ""


@dataclass
class CTe:
    emitente: EmitenteCTe
    numero: int
    cfop: str
    natureza: str
    remetente: Parte
    destinatario: Parte
    valor_prestacao: Decimal
    carga_valor: Decimal
    carga_peso: Decimal
    produto: str
    chaves_nfe: list[str]
    mun_ini: tuple[str, str, str]   # (cMun, xMun, UF) de início da prestação
    mun_fim: tuple[str, str, str]
    rntrc: str
    tomador: int = 0                # 0 rem | 1 exp | 2 receb | 3 dest | 4 outro
    tomador_outro: Parte | None = None
    expedidor: Parte | None = None
    recebedor: Parte | None = None
    serie: int = 1
    ambiente: int = 2
    emissao: dt.datetime | None = None
    icms: dict = field(default_factory=dict)    # cst, base, aliquota, valor (00) | cst 40/41/51 | simples
    ibscbs: dict | None = None                  # saída de nfe.builder.calcular_ibscbs
    componentes: list[tuple[str, Decimal]] = field(default_factory=list)   # (nome, valor), ex.: Frete peso, Pedágio
    unidade: str = "01"                         # 01 KG | 02 TON
    observacao: str = ""
    ind_ie_toma: int = 9                        # 1 contribuinte | 2 isento | 9 não contribuinte
    retira: int = 1                             # 1 = não retira
    autorizados: list[str] = field(default_factory=list)
    codigo_numerico: int | None = None
    modal: str = "01"
    tp_cte: int = 0
    tp_serv: int = 0


def _el(pai, nome, texto=None, **atributos):
    e = etree.SubElement(pai, f"{{{NS}}}{nome}")
    if texto is not None:
        e.text = str(texto)
    for k, v in atributos.items():
        e.set(k, str(v))
    return e


def _t(v, limite=60) -> str:
    return " ".join(str(v or "").split())[:limite]


def _doc(pai, documento: str):
    doc = _digitos(documento)
    return _el(pai, "CNPJ" if len(doc) == 14 else "CPF", doc)


def _endereco(pai, nome: str, e: Endereco, *, emitente: bool = False):
    x = _el(pai, nome)
    _el(x, "xLgr", _t(e.logradouro))
    _el(x, "nro", _t(e.numero or "S/N"))
    if e.complemento:
        _el(x, "xCpl", _t(e.complemento))
    _el(x, "xBairro", _t(e.bairro))
    _el(x, "cMun", e.cod_municipio)
    _el(x, "xMun", _t(e.municipio))
    if e.cep:
        _el(x, "CEP", _digitos(e.cep))
    _el(x, "UF", e.uf)
    if emitente and e.fone:
        _el(x, "fone", _digitos(e.fone))
    elif not emitente:
        _el(x, "cPais", "1058")
        _el(x, "xPais", "Brasil")


XNOME_HOMOLOGACAO = "CTE EMITIDO EM AMBIENTE DE HOMOLOGACAO - SEM VALOR FISCAL"


def _parte(pai, nome: str, p: Parte, ender: str, ambiente: int = 1):
    x = _el(pai, nome)
    _doc(x, p.documento)
    if p.ie and p.ie.upper() != "ISENTO" and _digitos(p.ie):
        _el(x, "IE", _digitos(p.ie))
    # rejeição 646: em homologação a SEFAZ exige este texto na razão social do remetente
    _el(x, "xNome", XNOME_HOMOLOGACAO if (nome == "rem" and ambiente == 2) else _t(p.nome))
    if nome == "rem" and p.fantasia:
        _el(x, "xFant", _t(p.fantasia))
    if p.fone:
        _el(x, "fone", _digitos(p.fone))
    _endereco(x, ender, p.endereco)
    if p.email:
        _el(x, "email", p.email)
    return x


def _icms(pai, g: dict):
    e = _el(pai, "ICMS")
    cst = str(g.get("cst") or "")
    if g.get("simples"):
        x = _el(e, "ICMSSN")
        _el(x, "CST", "90")
        _el(x, "indSN", "1")
    elif cst == "00":
        x = _el(e, "ICMS00")
        _el(x, "CST", "00")
        _el(x, "vBC", dinheiro(g["base"]))
        _el(x, "pICMS", percentual(g["aliquota"], 2))
        _el(x, "vICMS", dinheiro(g["valor"]))
    elif cst in ("40", "41", "51"):
        x = _el(e, "ICMS45")
        _el(x, "CST", cst)
    else:
        raise NotImplementedError(f"ICMS CST {cst!r} no CT-e: só 00, 40/41/51 e Simples Nacional nesta versão")


def _ibscbs(pai, g: dict):
    e = _el(pai, "IBSCBS")
    _el(e, "CST", g["cst"])
    _el(e, "cClassTrib", g["c_class_trib"])
    gi = _el(e, "gIBSCBS")
    _el(gi, "vBC", dinheiro(g["base"]))
    for nome, cp, cv, sub in (("gIBSUF", "pIBSUF", "vIBSUF", g["ibs_uf"]), ("gIBSMun", "pIBSMun", "vIBSMun", g["ibs_mun"])):
        x = _el(gi, nome)
        _el(x, cp, percentual(sub["p"], 4))
        if sub.get("red"):
            r = _el(x, "gRed")
            _el(r, "pRedAliq", percentual(sub["red"]["p_red"], 4))
            _el(r, "pAliqEfet", percentual(sub["red"]["p_efet"], 4))
        _el(x, cv, dinheiro(sub["v"]))
    _el(gi, "vIBS", dinheiro(g["v_ibs"]))
    x = _el(gi, "gCBS")
    sub = g["cbs"]
    _el(x, "pCBS", percentual(sub["p"], 4))
    if sub.get("red"):
        r = _el(x, "gRed")
        _el(r, "pRedAliq", percentual(sub["red"]["p_red"], 4))
        _el(r, "pAliqEfet", percentual(sub["red"]["p_efet"], 4))
    _el(x, "vCBS", dinheiro(sub["v"]))


def _validar(c: CTe) -> None:
    if c.modal != "01" or c.tp_cte != 0 or c.tp_serv != 0:
        raise NotImplementedError("CT-e: só o normal rodoviário está implementado (complemento, substituição, anulação, "
                                  "OS, simplificado, GTV-e e demais modais entram por nova versão)")
    if c.tomador not in TOMADOR:
        raise ValueError(f"tomador inválido: {c.tomador!r}")
    if c.tomador == 4 and not c.tomador_outro:
        raise ValueError("tomador terceiro exige os dados do tomador")
    if c.tomador == 1 and not c.expedidor or c.tomador == 2 and not c.recebedor:
        raise ValueError("o tomador escolhido (expedidor/recebedor) não foi informado")
    if not c.chaves_nfe:
        raise ValueError("o CT-e precisa de ao menos uma NF-e transportada")
    vistos = set()
    for ch in c.chaves_nfe:
        ch = _digitos(ch)
        if len(ch) != 44 or ch in vistos:
            raise ValueError(f"chave de NF-e inválida ou repetida: {ch!r}")
        vistos.add(ch)
    if len(_digitos(c.rntrc)) != 8:
        raise ValueError("RNTRC do transportador: 8 números")
    if d(c.valor_prestacao) <= 0 or d(c.carga_valor) <= 0 or d(c.carga_peso) <= 0:
        raise ValueError("valor do frete, valor e peso da carga precisam ser maiores que zero")
    if len(_digitos(c.cfop)) != 4:
        raise ValueError("CFOP do frete: 4 números")


def montar(c: CTe) -> tuple[etree._Element, str]:
    """Devolve ``(CTe sem assinatura, chave de acesso)``."""
    _validar(c)
    emissao = c.emissao or dt.datetime.now().astimezone()
    if emissao.tzinfo is None:
        emissao = emissao.astimezone()
    e = c.emitente
    cct = c.codigo_numerico if c.codigo_numerico is not None else random.randint(0, 99_999_999)
    uf_emit = e.endereco.uf
    chave = chave_acesso(uf_emit, emissao, _digitos(e.cnpj), MODELO, c.serie, c.numero, 1, cct)
    raiz = etree.Element(f"{{{NS}}}CTe", nsmap={None: NS})
    inf = _el(raiz, "infCte", Id=f"CTe{chave}", versao=VERSAO)

    ide = _el(inf, "ide")
    _el(ide, "cUF", f"{CODIGO_UF[uf_emit]:02d}")
    _el(ide, "cCT", f"{cct:08d}")
    _el(ide, "CFOP", _digitos(c.cfop))
    _el(ide, "natOp", _t(c.natureza))
    _el(ide, "mod", MODELO)
    _el(ide, "serie", c.serie)
    _el(ide, "nCT", c.numero)
    _el(ide, "dhEmi", emissao.replace(microsecond=0).isoformat())
    _el(ide, "tpImp", 1)
    _el(ide, "tpEmis", 1)
    _el(ide, "cDV", chave[-1])
    _el(ide, "tpAmb", c.ambiente)
    _el(ide, "tpCTe", c.tp_cte)
    _el(ide, "procEmi", 0)
    _el(ide, "verProc", VER_PROC)
    _el(ide, "cMunEnv", e.endereco.cod_municipio)
    _el(ide, "xMunEnv", _t(e.endereco.municipio))
    _el(ide, "UFEnv", uf_emit)
    _el(ide, "modal", c.modal)
    _el(ide, "tpServ", c.tp_serv)
    _el(ide, "cMunIni", c.mun_ini[0])
    _el(ide, "xMunIni", _t(c.mun_ini[1]))
    _el(ide, "UFIni", c.mun_ini[2])
    _el(ide, "cMunFim", c.mun_fim[0])
    _el(ide, "xMunFim", _t(c.mun_fim[1]))
    _el(ide, "UFFim", c.mun_fim[2])
    _el(ide, "retira", c.retira)
    _el(ide, "indIEToma", c.ind_ie_toma)
    if c.tomador == 4:
        t4 = _el(ide, "toma4")
        _el(t4, "toma", 4)
        o = c.tomador_outro
        _doc(t4, o.documento)
        if o.ie and _digitos(o.ie):
            _el(t4, "IE", _digitos(o.ie))
        _el(t4, "xNome", _t(o.nome))
        if o.fone:
            _el(t4, "fone", _digitos(o.fone))
        _endereco(t4, "enderToma", o.endereco)
        if o.email:
            _el(t4, "email", o.email)
    else:
        _el(_el(ide, "toma3"), "toma", c.tomador)

    if c.observacao:
        _el(_el(inf, "compl"), "xObs", c.observacao[:2000])

    emit = _el(inf, "emit")
    _doc(emit, e.cnpj)
    if _digitos(e.ie):
        _el(emit, "IE", _digitos(e.ie))
    _el(emit, "xNome", _t(e.nome))
    if e.fantasia:
        _el(emit, "xFant", _t(e.fantasia))
    _endereco(emit, "enderEmit", e.endereco, emitente=True)
    _el(emit, "CRT", c.emitente.crt)

    _parte(inf, "rem", c.remetente, "enderReme", c.ambiente)
    if c.expedidor:
        _parte(inf, "exped", c.expedidor, "enderExped")
    if c.recebedor:
        _parte(inf, "receb", c.recebedor, "enderReceb")
    _parte(inf, "dest", c.destinatario, "enderDest")

    vp = _el(inf, "vPrest")
    _el(vp, "vTPrest", dinheiro(c.valor_prestacao))
    _el(vp, "vRec", dinheiro(c.valor_prestacao))
    for nome, v in c.componentes:
        ce = _el(vp, "Comp")
        _el(ce, "xNome", _t(nome, 15))
        _el(ce, "vComp", dinheiro(v))

    imp = _el(inf, "imp")
    _icms(imp, c.icms)
    if c.ibscbs:
        _ibscbs(imp, c.ibscbs)

    norm = _el(inf, "infCTeNorm")
    carga = _el(norm, "infCarga")
    _el(carga, "vCarga", dinheiro(c.carga_valor))
    _el(carga, "proPred", _t(c.produto))
    q = _el(carga, "infQ")
    _el(q, "cUnid", c.unidade)
    _el(q, "tpMed", TP_MED)
    _el(q, "qCarga", f"{d(c.carga_peso).quantize(Decimal('0.0001')):f}")
    idoc = _el(norm, "infDoc")
    for ch in c.chaves_nfe:
        _el(_el(idoc, "infNFe"), "chave", _digitos(ch))
    modal = _el(norm, "infModal", versaoModal=VERSAO)
    _el(_el(modal, "rodo"), "RNTRC", _digitos(c.rntrc))

    for a in c.autorizados[:10]:
        _doc(_el(inf, "autXML"), a)
    return raiz, chave


def inf_cte_supl(cte, url_qr: str, chave: str, ambiente: int):
    """``infCTeSupl`` (QR Code) ANTES da Signature."""
    supl = etree.Element(f"{{{NS}}}infCTeSupl")
    _el(supl, "qrCodCTe").text = etree.CDATA(f"{url_qr}?chCTe={chave}&tpAmb={ambiente}")
    cte.find(f"{{{NS}}}infCte").addnext(supl)
    return supl
