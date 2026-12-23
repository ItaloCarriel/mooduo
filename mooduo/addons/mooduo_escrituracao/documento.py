"""Documento fiscal já normalizado, lido do XML guardado. IBS/CBS/IS não entram nos campos de ICMS, PIS ou COFINS."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if tag else ""


def _dec(valor) -> Decimal:
    if valor is None or str(valor).strip() == "":
        return Decimal("0")
    return Decimal(str(valor).strip().replace(",", "."))


def _txt(el: ET.Element | None, nome: str) -> str:
    if el is None:
        return ""
    for filho in el:
        if _local(filho.tag) == nome and (filho.text or "").strip():
            return filho.text.strip()
    return ""


def _primeiro(raiz: ET.Element, nome: str) -> ET.Element | None:
    for el in raiz.iter():
        if _local(el.tag) == nome:
            return el
    return None


def _filhos(el: ET.Element, nome: str) -> list[ET.Element]:
    return [f for f in el if _local(f.tag) == nome]


def _data(valor: str) -> date | None:
    s = (valor or "").strip()[:10]
    if len(s) == 10 and s[4] == "-":
        return date.fromisoformat(s)
    return None


def _digitos(valor: str) -> str:
    return "".join(ch for ch in (valor or "") if ch.isdigit())


@dataclass
class Participante:
    cod: str
    nome: str
    cnpj: str = ""
    cpf: str = ""
    ie: str = ""
    cod_mun: str = ""
    endereco: str = ""
    numero: str = ""
    compl: str = ""
    bairro: str = ""


@dataclass
class Item:
    num: int
    cod: str
    descr: str
    ncm: str = ""
    cest: str = ""
    cfop: str = ""
    unid: str = "UN"
    qtd: Decimal = Decimal("0")
    vl: Decimal = Decimal("0")
    desc: Decimal = Decimal("0")
    cst_icms: str = ""
    aliq_icms: Decimal = Decimal("0")
    bc_icms: Decimal = Decimal("0")
    icms: Decimal = Decimal("0")
    bc_st: Decimal = Decimal("0")
    aliq_st: Decimal = Decimal("0")
    icms_st: Decimal = Decimal("0")
    ipi: Decimal = Decimal("0")
    cst_ipi: str = ""
    cst_pis: str = ""
    bc_pis: Decimal = Decimal("0")
    aliq_pis: Decimal = Decimal("0")
    pis: Decimal = Decimal("0")
    cst_cofins: str = ""
    bc_cofins: Decimal = Decimal("0")
    aliq_cofins: Decimal = Decimal("0")
    cofins: Decimal = Decimal("0")
    nat: str = ""
    ibs: Decimal = Decimal("0")
    cbs: Decimal = Decimal("0")
    imposto_seletivo: Decimal = Decimal("0")
    # EFD Contribuições: preenchidos pela coleta a partir do cadastro e da Entrada, nunca do XML do fornecedor
    nat_rec: str = ""                       # natureza da receita (tabelas 4.3.10+) da saída sem contribuição
    cst_pis_entrada: str = ""               # CST de entrada do adquirente (50–99), não o CST do fornecedor
    cst_cofins_entrada: str = ""
    credito_pis: Decimal = Decimal("0")     # crédito gravado pela Entrada (ICMS fora da base)
    credito_cofins: Decimal = Decimal("0")


@dataclass
class Documento:
    chave: str
    modelo: str
    serie: str
    numero: str
    situacao: str
    ind_oper: str
    ind_emit: str
    data: date
    entrada: date | None = None          # DT_E_S da entrada; vazio usa a data do documento
    participante: Participante | None = None
    itens: list[Item] = field(default_factory=list)
    vl_doc: Decimal = Decimal("0")
    vl_desc: Decimal = Decimal("0")
    vl_merc: Decimal = Decimal("0")
    vl_frt: Decimal = Decimal("0")
    vl_seg: Decimal = Decimal("0")
    vl_out: Decimal = Decimal("0")
    vl_bc: Decimal = Decimal("0")
    vl_icms: Decimal = Decimal("0")
    vl_bc_st: Decimal = Decimal("0")
    vl_st: Decimal = Decimal("0")
    vl_ipi: Decimal = Decimal("0")
    vl_pis: Decimal = Decimal("0")
    vl_cofins: Decimal = Decimal("0")
    ind_pgto: str = "0"
    ind_frt: str = "9"
    nat: str = ""
    so_reforma: bool = False
    movimento_id: str | None = None
    tp_cte: str = "0"
    mun_orig: str = ""
    mun_dest: str = ""
    vl_serv: Decimal = Decimal("0")
    vl_nt: Decimal = Decimal("0")
    vl_iss: Decimal = Decimal("0")


def _participante(bloco: ET.Element | None, endereco_tag: str) -> Participante | None:
    if bloco is None:
        return None
    cnpj = _digitos(_txt(bloco, "CNPJ"))
    cpf = _digitos(_txt(bloco, "CPF"))
    cod = cnpj or cpf
    if not cod and not _txt(bloco, "xNome"):
        return None
    end = _primeiro(bloco, endereco_tag) or _primeiro(bloco, "ender") or _primeiro(bloco, "end")
    return Participante(
        cod=cod or "SEMDOC", nome=_txt(bloco, "xNome") or _txt(bloco, "xFant") or cod,
        cnpj=cnpj, cpf=cpf, ie=_txt(bloco, "IE"),
        cod_mun=_digitos(_txt(end, "cMun")) if end is not None else "",
        endereco=_txt(end, "xLgr") if end is not None else "",
        numero=_txt(end, "nro") if end is not None else "",
        compl=_txt(end, "xCpl") if end is not None else "",
        bairro=_txt(end, "xBairro") if end is not None else "",
    )


def _grupo_imposto(det: ET.Element, nomes: set[str]) -> ET.Element | None:
    imp = _primeiro(det, "imposto")
    if imp is None:
        return None
    for el in imp.iter():
        if _local(el.tag) in nomes:
            return el
    return None


def _item_nfe(det: ET.Element, nat: str) -> Item:
    prod = _primeiro(det, "prod") or det
    icms = _grupo_imposto(det, {"ICMS00", "ICMS10", "ICMS20", "ICMS30", "ICMS40", "ICMS41", "ICMS50", "ICMS51",
                                "ICMS60", "ICMS70", "ICMS90", "ICMSSN101", "ICMSSN102", "ICMSSN201", "ICMSSN202",
                                "ICMSSN500", "ICMSSN900"})
    ipi = _grupo_imposto(det, {"IPITrib", "IPINT"})
    pis = _grupo_imposto(det, {"PISAliq", "PISQtde", "PISNT", "PISOutr"})
    cofins = _grupo_imposto(det, {"COFINSAliq", "COFINSQtde", "COFINSNT", "COFINSOutr"})
    ibs = _dec(_txt(_primeiro(det, "IBSCBS"), "vIBS")) + _dec(_txt(_primeiro(det, "gIBS"), "vIBS"))
    cbs = _dec(_txt(_primeiro(det, "IBSCBS"), "vCBS")) + _dec(_txt(_primeiro(det, "gCBS"), "vCBS"))
    seletivo = _dec(_txt(_primeiro(det, "IS"), "vIS"))
    orig = _txt(icms, "orig")
    cst = _txt(icms, "CST") or _txt(icms, "CSOSN")
    cst_icms = f"{orig}{cst}" if orig or cst else ""
    num = det.get("nItem") or _txt(det, "nItem") or "1"
    return Item(
        num=int(num or 1), cod=(_txt(prod, "cProd") or "ITEM")[:60], descr=_txt(prod, "xProd"),
        ncm=_digitos(_txt(prod, "NCM")), cest=_digitos(_txt(prod, "CEST")),
        cfop=_digitos(_txt(prod, "CFOP")), unid=(_txt(prod, "uCom") or "UN")[:6],
        qtd=_dec(_txt(prod, "qCom")), vl=_dec(_txt(prod, "vProd")), desc=_dec(_txt(prod, "vDesc")),
        cst_icms=cst_icms[:3], aliq_icms=_dec(_txt(icms, "pICMS")), bc_icms=_dec(_txt(icms, "vBC")),
        icms=_dec(_txt(icms, "vICMS")), bc_st=_dec(_txt(icms, "vBCST")), aliq_st=_dec(_txt(icms, "pICMSST")),
        icms_st=_dec(_txt(icms, "vICMSST")), ipi=_dec(_txt(ipi, "vIPI")), cst_ipi=_txt(ipi, "CST"),
        cst_pis=_txt(pis, "CST"), bc_pis=_dec(_txt(pis, "vBC")), aliq_pis=_dec(_txt(pis, "pPIS")),
        pis=_dec(_txt(pis, "vPIS")), cst_cofins=_txt(cofins, "CST"), bc_cofins=_dec(_txt(cofins, "vBC")),
        aliq_cofins=_dec(_txt(cofins, "pCOFINS")), cofins=_dec(_txt(cofins, "vCOFINS")), nat=nat,
        ibs=ibs, cbs=cbs, imposto_seletivo=seletivo,
    )


def _so_reforma(raiz: ET.Element, doc: Documento) -> bool:
    tem = doc.vl_ipi == 0 and doc.vl_icms == 0 and doc.vl_bc == 0
    if not tem:
        return False
    for el in raiz.iter():
        if _local(el.tag) in {"IBSCBS", "IBSCBSTot", "IS", "gIBS", "gCBS"}:
            return True
    return any(it.ibs or it.cbs or it.imposto_seletivo for it in doc.itens)


def ler_nfe(xml: str, *, situacao: str, ind_emit: str, movimento_id=None) -> Documento | None:
    if not xml or not xml.strip():
        return None
    raiz = ET.fromstring(xml)
    inf = _primeiro(raiz, "infNFe")
    if inf is None:
        return None
    ide = _primeiro(inf, "ide")
    chave = (inf.get("Id") or "").replace("NFe", "")
    if len(chave) != 44:
        prot = _primeiro(raiz, "chNFe")
        chave = (prot.text or "").strip() if prot is not None else chave
    dia = _data(_txt(ide, "dhEmi") or _txt(ide, "dEmi"))
    if dia is None:
        return None
    nat = _txt(ide, "natOp")
    tot = _primeiro(raiz, "ICMSTot")
    dest = _participante(_primeiro(inf, "dest"), "enderDest")
    doc = Documento(
        chave=chave, modelo=_txt(ide, "mod") or "55", serie=_txt(ide, "serie"), numero=_txt(ide, "nNF"),
        situacao=situacao, ind_oper="0" if _txt(ide, "tpNF") == "0" else "1", ind_emit=ind_emit, data=dia,
        participante=dest, nat=nat, movimento_id=movimento_id,
        vl_doc=_dec(_txt(tot, "vNF")), vl_desc=_dec(_txt(tot, "vDesc")), vl_merc=_dec(_txt(tot, "vProd")),
        vl_frt=_dec(_txt(tot, "vFrete")), vl_seg=_dec(_txt(tot, "vSeg")), vl_out=_dec(_txt(tot, "vOutro")),
        vl_bc=_dec(_txt(tot, "vBC")), vl_icms=_dec(_txt(tot, "vICMS")), vl_bc_st=_dec(_txt(tot, "vBCST")),
        vl_st=_dec(_txt(tot, "vST")), vl_ipi=_dec(_txt(tot, "vIPI")), vl_pis=_dec(_txt(tot, "vPIS")),
        vl_cofins=_dec(_txt(tot, "vCOFINS")),
        ind_pgto="1" if _primeiro(raiz, "dup") is not None else (_txt(ide, "indPag") or "0"),
        ind_frt=_txt(_primeiro(raiz, "transp"), "modFrete") or "9",
    )
    if situacao == "autorizada":
        for det in inf.iter():
            if _local(det.tag) == "det":
                doc.itens.append(_item_nfe(det, nat))
    doc.so_reforma = _so_reforma(raiz, doc)
    if ind_emit == "1" and doc.ind_oper == "1":
        doc.ind_oper = "0"   # XML de terceiro recebido: para quem recebe, é entrada
    return doc


def ler_cte(xml: str, *, situacao: str, ind_emit: str, movimento_id=None) -> Documento | None:
    if not xml or not xml.strip():
        return None
    raiz = ET.fromstring(xml)
    inf = _primeiro(raiz, "infCte")
    if inf is None:
        return None
    ide = _primeiro(inf, "ide")
    chave = (inf.get("Id") or "").replace("CTe", "")
    dia = _data(_txt(ide, "dhEmi"))
    if dia is None:
        return None
    vprest = _primeiro(inf, "vPrest")
    icms = _primeiro(inf, "ICMS")
    part = _participante(_primeiro(inf, "dest"), "enderDest") or _participante(_primeiro(inf, "rem"), "enderReme")
    if ind_emit == "1":
        part = _participante(_primeiro(inf, "emit"), "enderEmit") or part
    doc = Documento(
        chave=chave, modelo="57", serie=_txt(ide, "serie"), numero=_txt(ide, "nCT"),
        situacao=situacao, ind_oper="1" if ind_emit == "0" else "0", ind_emit=ind_emit, data=dia,
        participante=part, movimento_id=movimento_id, tp_cte=_txt(ide, "tpCTe") or "0",
        mun_orig=_digitos(_txt(ide, "cMunIni")), mun_dest=_digitos(_txt(ide, "cMunFim")),
        vl_doc=_dec(_txt(vprest, "vTPrest")), vl_serv=_dec(_txt(vprest, "vTPrest")),
        vl_bc=_dec(_txt(icms, "vBC")), vl_icms=_dec(_txt(icms, "vICMS")),
        nat=_txt(ide, "natOp"),
    )
    if situacao == "autorizada" and icms is not None:
        cfop = _digitos(_txt(ide, "CFOP"))
        cst = (_txt(icms, "CST") or "00")
        doc.itens.append(Item(
            num=1, cod=f"CTE{doc.numero or chave[-6:]}", descr=doc.nat or "Frete", cfop=cfop, unid="UN",
            qtd=Decimal("1"), vl=doc.vl_doc, cst_icms=("0" + cst)[:3], aliq_icms=_dec(_txt(icms, "pICMS")),
            bc_icms=doc.vl_bc, icms=doc.vl_icms, nat=doc.nat,
        ))
    return doc


def ler_nfse(xml: str, *, situacao: str, movimento_id=None) -> Documento | None:
    if not xml or not xml.strip():
        return None
    raiz = ET.fromstring(xml)
    inf = _primeiro(raiz, "infDPS") or _primeiro(raiz, "infNFSe") or raiz
    dia = _data(_txt(inf, "dhEmi") or _txt(inf, "dCompet"))
    if dia is None:
        return None
    toma = _participante(_primeiro(inf, "toma"), "end")
    ident = (inf.get("Id") or _txt(inf, "nDPS") or _txt(inf, "nNFSe") or "")
    doc = Documento(
        chave=ident, modelo="nfse", serie=_txt(inf, "serie"), numero=_txt(inf, "nDPS") or _txt(inf, "nNFSe"),
        situacao=situacao, ind_oper="1", ind_emit="0", data=dia, participante=toma, movimento_id=movimento_id,
        vl_doc=_dec(_txt(inf, "vServ") or _txt(inf, "vLiq")), vl_iss=_dec(_txt(inf, "vISSQN")),
        vl_pis=_dec(_txt(inf, "vPis")), vl_cofins=_dec(_txt(inf, "vCofins")),
        nat=_txt(inf, "xDescServ") or "Serviço",
    )
    if situacao == "autorizada":
        doc.itens.append(Item(
            num=1, cod=f"NFSE{doc.numero or '1'}", descr=doc.nat, unid="SV", qtd=Decimal("1"), vl=doc.vl_doc,
            cst_pis=_txt(inf, "CST") or "", pis=doc.vl_pis, cofins=doc.vl_cofins, nat=doc.nat,
        ))
    return doc
