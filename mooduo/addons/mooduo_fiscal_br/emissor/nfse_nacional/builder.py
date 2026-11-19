"""Montagem da DPS (Declaração de Prestação de Serviço) da NFS-e Nacional, leiaute 1.01.

Ordem e ocorrência seguem o XSD oficial (``SNNFSe_1.01/DPS_v1.01.xsd``); o resultado só vale depois de passar por
``nucleo.xsd.validar(..., "nfse_nacional", "dps")``. Escopo desta versão: prestador/tomador nacionais
(CNPJ/CPF), serviço com ISSQN no município (``tribISSQN`` 1 a 4) e totais de tributos por indicador.
Ficam de fora, com ``NotImplementedError``: serviço no exterior, obra, evento, dedução/redução, benefício
municipal, exigibilidade suspensa, PIS/COFINS federal, substituição e o grupo IBSCBS da RTC.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

from lxml import etree

NS = "http://www.sped.fazenda.gov.br/nfse"
CENT = Decimal("0.01")


def d(v) -> Decimal:
    return v if isinstance(v, Decimal) else Decimal(str(v))


def dinheiro(v) -> str:
    return str(d(v).quantize(CENT, ROUND_HALF_UP))


def id_dps(cod_mun: str, cnpj_cpf: str, serie: int, numero: int) -> str:
    """"DPS" + município(7) + tipo de inscrição(1: 1 CPF, 2 CNPJ) + inscrição(14) + série(5) + número(15) = 45."""
    tipo = "2" if len(cnpj_cpf) == 14 else "1"
    r = f"DPS{cod_mun}{tipo}{cnpj_cpf.zfill(14)}{serie:05d}{numero:015d}"
    assert len(r) == 45, r
    return r


@dataclass
class Pessoa:
    documento: str               # CNPJ (14) ou CPF (11)
    nome: str
    cod_municipio: str = ""
    cep: str = ""
    logradouro: str = ""
    numero: str = ""
    bairro: str = ""
    complemento: str = ""
    im: str = ""
    fone: str = ""
    email: str = ""


@dataclass
class Servico:
    codigo_tributacao_nacional: str   # cTribNac, 6 dígitos (item/subitem/desdobro da LC 116)
    descricao: str
    valor: Decimal
    municipio_prestacao: str          # cLocPrestacao (IBGE, 7 dígitos)
    codigo_tributacao_municipal: str = ""
    nbs: str = ""


@dataclass
class DPS:
    prestador: Pessoa
    servico: Servico
    numero: int
    serie: int = 1
    ambiente: int = 2                 # 1 produção · 2 homologação
    tomador: Pessoa | None = None
    emissao: dt.datetime | None = None
    competencia: dt.date | None = None
    municipio_emissor: str = ""       # cLocEmi (padrão: município do prestador)
    tp_emit: int = 1                  # 1 prestador · 2 tomador · 3 intermediário
    op_simp_nac: int = 1              # 1 não optante · 2 MEI · 3 ME/EPP
    reg_ap_trib_sn: int | None = None  # só para optante (opSimpNac=3)
    reg_esp_trib: int = 0             # 0 nenhum
    trib_issqn: int = 1               # 1 tributável · 2 imunidade · 3 exportação · 4 não incidência
    tp_ret_issqn: int = 1             # 1 não retido · 2 retido pelo tomador · 3 retido pelo intermediário
    aliquota_issqn: Decimal | None = None   # pAliq (%), quando o município não usa a do cadastro
    ind_tot_trib: int = 0             # indTotTrib: 0 = não informar valor aproximado de tributos
    ver_aplic: str = "mooduo-1.0"
    info_complementar: str = ""


def _el(pai, nome, texto=None, **at):
    e = etree.SubElement(pai, f"{{{NS}}}{nome}")
    if texto is not None:
        e.text = str(texto)
    for k, v in at.items():
        e.set(k, str(v))
    return e


def _pessoa(pai, nome, p: Pessoa, *, obrigatorio_nome: bool):
    e = _el(pai, nome)
    _el(e, "CNPJ" if len(p.documento) == 14 else "CPF", p.documento)
    if p.im:
        _el(e, "IM", p.im)
    if p.nome and (obrigatorio_nome or nome != "prest"):
        _el(e, "xNome", p.nome)
    if p.logradouro:
        end = _el(e, "end")
        nac = _el(end, "endNac")
        _el(nac, "cMun", p.cod_municipio)
        _el(nac, "CEP", "".join(c for c in p.cep if c.isdigit()))
        _el(end, "xLgr", p.logradouro)
        _el(end, "nro", p.numero or "S/N")
        if p.complemento:
            _el(end, "xCpl", p.complemento)
        _el(end, "xBairro", p.bairro)
    if p.fone:
        _el(e, "fone", "".join(c for c in p.fone if c.isdigit()))
    if p.email:
        _el(e, "email", p.email)
    return e


def montar(dps: DPS) -> tuple[etree._Element, str]:
    """Devolve ``(elemento DPS sem assinatura, Id da DPS)``."""
    if dps.trib_issqn not in (1, 2, 3, 4):
        raise NotImplementedError(f"tribISSQN {dps.trib_issqn}")
    emissao = dps.emissao or dt.datetime.now().astimezone()
    mun = dps.municipio_emissor or dps.prestador.cod_municipio
    ident = id_dps(mun, dps.prestador.documento, dps.serie, dps.numero)

    raiz = etree.Element(f"{{{NS}}}DPS", nsmap={None: NS}, versao="1.01")
    inf = _el(raiz, "infDPS", Id=ident)
    _el(inf, "tpAmb", dps.ambiente)
    _el(inf, "dhEmi", emissao.replace(microsecond=0).isoformat())
    _el(inf, "verAplic", dps.ver_aplic)
    _el(inf, "serie", dps.serie)
    _el(inf, "nDPS", dps.numero)
    _el(inf, "dCompet", (dps.competencia or emissao.date()).isoformat())
    _el(inf, "tpEmit", dps.tp_emit)
    _el(inf, "cLocEmi", mun)

    prest = _pessoa(inf, "prest", dps.prestador, obrigatorio_nome=False)
    # regTrib é o último filho de prest (depois de end/fone/email)
    rt = _el(prest, "regTrib")
    _el(rt, "opSimpNac", dps.op_simp_nac)
    if dps.reg_ap_trib_sn is not None:
        _el(rt, "regApTribSN", dps.reg_ap_trib_sn)
    _el(rt, "regEspTrib", dps.reg_esp_trib)
    if dps.tomador:
        _pessoa(inf, "toma", dps.tomador, obrigatorio_nome=True)

    s = dps.servico
    serv = _el(inf, "serv")
    loc = _el(serv, "locPrest")
    _el(loc, "cLocPrestacao", s.municipio_prestacao)
    cs = _el(serv, "cServ")
    _el(cs, "cTribNac", s.codigo_tributacao_nacional)
    if s.codigo_tributacao_municipal:
        _el(cs, "cTribMun", s.codigo_tributacao_municipal)
    _el(cs, "xDescServ", s.descricao)
    if s.nbs:
        _el(cs, "cNBS", s.nbs)
    if dps.info_complementar:
        ic = _el(serv, "infoCompl")
        _el(ic, "xInfComp", dps.info_complementar)

    val = _el(inf, "valores")
    vsp = _el(val, "vServPrest")
    _el(vsp, "vServ", dinheiro(s.valor))
    trib = _el(val, "trib")
    tm = _el(trib, "tribMun")
    _el(tm, "tribISSQN", dps.trib_issqn)
    _el(tm, "tpRetISSQN", dps.tp_ret_issqn)
    if dps.aliquota_issqn is not None:
        _el(tm, "pAliq", dinheiro(dps.aliquota_issqn))
    tt = _el(trib, "totTrib")
    _el(tt, "indTotTrib", dps.ind_tot_trib)
    return raiz, ident
