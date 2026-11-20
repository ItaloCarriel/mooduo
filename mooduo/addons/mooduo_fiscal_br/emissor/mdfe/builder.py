"""Montagem do XML do MDF-e 3.00 (modal rodoviário) — Manifesto Eletrônico de Documentos Fiscais, modelo 58.

A ORDEM e a ocorrência dos elementos seguem o XSD oficial do pacote ``PL_MDFe_300b`` (MOC 3.00b + NT 2025.001); o
resultado só vale depois de passar por ``validator.validar_mdfe``. Escopo desta versão: **rodoviário** (o modal que o
Mooduo opera), com CIOT, vale-pedágio, contratante, pagamento do frete, seguro, lacres e os documentos NF-e/CT-e
por município de descarga. Aéreo, aquaviário e ferroviário levantam ``NotImplementedError`` (entram por nova versão).

Quem emite o quê (MOC): ``tp_emit`` 1 = prestador de serviço de transporte (emite CT-e), 2 = carga própria (emite
NF-e), 3 = CT-e globalizado. ``tp_transp`` (1 ETC, 2 TAC, 3 CTC) só vale com ``tp_emit`` 1 ou 3.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from decimal import Decimal

from lxml import etree

from ..nfe.builder import CODIGO_UF, chave_acesso, d, dinheiro

NS = "http://www.portalfiscal.inf.br/mdfe"
VERSAO = "3.00"
MODELO = 58
VER_PROC = "mooduo-mdfe-1.0"

TP_EMIT = {1: "Prestador de serviço de transporte", 2: "Carga própria", 3: "CT-e globalizado"}
TP_TRANSP = {1: "ETC (empresa de transporte de cargas)", 2: "TAC (autônomo)", 3: "CTC (cooperativa)"}
TP_ROD = {"01": "Truck", "02": "Toco", "03": "Cavalo mecânico", "04": "VAN", "05": "Utilitário", "06": "Outros"}
TP_CAR = {"00": "Não aplicável", "01": "Aberta", "02": "Fechada/baú", "03": "Graneleira", "04": "Porta contêiner",
          "05": "Sider"}
TP_PROP = {"0": "TAC agregado", "1": "TAC independente", "2": "Outros"}
TP_CARGA = {"01": "Granel sólido", "02": "Granel líquido", "03": "Frigorificada", "04": "Conteinerizada",
            "05": "Carga geral", "06": "Neogranel", "07": "Perigosa (granel sólido)", "08": "Perigosa (granel líquido)",
            "09": "Perigosa (frigorificada)", "10": "Perigosa (conteinerizada)", "11": "Perigosa (carga geral)",
            "12": "Granel pressurizada"}
TP_VALE = {"01": "TAG", "04": "Cupom/comprovante"}
TP_COMP = {"01": "Vale-pedágio", "02": "Impostos, taxas e contribuições", "03": "Despesas (bancárias, meios de "
           "pagamento, outras)", "04": "Frete", "99": "Outros"}
RESP_SEGURO = {1: "Emitente do MDF-e", 2: "Responsável pela contratação do serviço de transporte (contratante)"}


def _digitos(v) -> str:
    return "".join(c for c in str(v or "") if c.isdigit())


# --------------------------------------------------------------------------- modelo de entrada
@dataclass
class Local:
    cod_municipio: str
    municipio: str


@dataclass
class EnderecoEmit:
    logradouro: str
    numero: str
    bairro: str
    cod_municipio: str
    municipio: str
    uf: str
    cep: str = ""
    complemento: str = ""
    fone: str = ""
    email: str = ""


@dataclass
class EmitenteMdfe:
    documento: str                 # CNPJ (14) ou CPF (11) — só dígitos
    nome: str
    endereco: EnderecoEmit
    ie: str = ""
    fantasia: str = ""


@dataclass
class Proprietario:
    """Proprietário do veículo quando NÃO é o emitente (veículo de terceiro/agregado)."""
    documento: str
    rntrc: str
    nome: str
    ie: str            # "ISENTO" ou o número
    uf: str
    tp_prop: str       # 0 TAC agregado | 1 TAC independente | 2 outros


@dataclass
class Condutor:
    nome: str
    cpf: str


@dataclass
class Veiculo:
    placa: str
    tara: int
    cap_kg: int = 0
    cap_m3: int = 0
    renavam: str = ""
    uf: str = ""
    tp_car: str = "00"
    tp_rod: str = "03"             # só do veículo de tração
    interno: str = ""              # código interno (cInt)
    proprietario: Proprietario | None = None


@dataclass
class ValePedagio:
    cnpj_fornecedor: str
    valor: Decimal
    cnpj_pagador: str = ""
    cpf_pagador: str = ""
    n_compra: str = ""
    tipo: str = ""                 # 01 TAG | 04 cupom


@dataclass
class Ciot:
    codigo: str
    responsavel: str               # CPF ou CNPJ de quem gerou o CIOT


@dataclass
class Contratante:
    documento: str                 # CPF/CNPJ (ou id estrangeiro com ``estrangeiro=True``)
    nome: str = ""
    estrangeiro: bool = False
    numero_contrato: str = ""
    valor_contrato: Decimal | None = None


@dataclass
class ComponenteFrete:
    tipo: str                      # 01 vale-pedágio | 02 impostos | 03 despesas | 04 frete | 99 outros
    valor: Decimal
    descricao: str = ""


@dataclass
class Parcela:
    numero: str
    vencimento: dt.date
    valor: Decimal


@dataclass
class PagamentoFrete:
    """``infPag``: o que é pago ao transportador contratado (obrigatório quando há contratação de terceiro)."""
    documento: str                 # CPF/CNPJ do contratado
    nome: str
    componentes: list[ComponenteFrete]
    valor_contrato: Decimal
    a_prazo: bool = False          # indPag: 0 à vista, 1 a prazo
    adiantamento: Decimal | None = None
    parcelas: list[Parcela] = field(default_factory=list)
    pix: str = ""                  # forma de recebimento: PIX, ou banco/agência, ou CNPJ da IPEF
    cod_banco: str = ""
    cod_agencia: str = ""
    cnpj_ipef: str = ""
    alto_desempenho: bool = False


@dataclass
class Seguro:
    responsavel: int               # 1 emitente | 2 contratante
    resp_documento: str = ""       # CPF/CNPJ do responsável (obrigatório quando é o contratante)
    seguradora: str = ""
    seguradora_cnpj: str = ""
    apolice: str = ""
    averbacoes: list[str] = field(default_factory=list)


@dataclass
class DocTransportado:
    chave: str                     # chave de acesso da NF-e ou do CT-e
    tipo: str = "nfe"              # nfe | cte


@dataclass
class Descarga:
    local: Local
    docs: list[DocTransportado]


@dataclass
class MDFe:
    emitente: EmitenteMdfe
    numero: int
    uf_ini: str
    uf_fim: str
    carregamentos: list[Local]
    descargas: list[Descarga]
    tracao: Veiculo
    condutores: list[Condutor]
    valor_carga: Decimal
    peso_carga: Decimal
    tp_emit: int = 2
    tp_transp: int | None = None
    serie: int = 1
    ambiente: int = 2
    emissao: dt.datetime | None = None
    inicio_viagem: dt.datetime | None = None
    percurso: list[str] = field(default_factory=list)
    unidade: str = "01"            # 01 KG | 02 TON
    reboques: list[Veiculo] = field(default_factory=list)
    rntrc: str = ""
    ciots: list[Ciot] = field(default_factory=list)
    vales: list[ValePedagio] = field(default_factory=list)
    categoria_veiculo: str = ""    # categCombVeic do vale-pedágio (02 = 2 eixos ... 14 = acima de 10)
    contratantes: list[Contratante] = field(default_factory=list)
    pagamentos: list[PagamentoFrete] = field(default_factory=list)
    seguros: list[Seguro] = field(default_factory=list)
    lacres: list[str] = field(default_factory=list)
    produto: dict = field(default_factory=dict)     # prodPred: tp_carga, descricao, ean, ncm
    autorizados: list[str] = field(default_factory=list)   # CPF/CNPJ autorizados a baixar o XML
    info_complementar: str = ""
    info_fisco: str = ""
    codigo_numerico: int | None = None
    modal: int = 1

    def docs(self) -> list[DocTransportado]:
        return [dc for g in self.descargas for dc in g.docs]


# --------------------------------------------------------------------------- XML
def _el(pai, nome, texto=None, **atributos):
    e = etree.SubElement(pai, f"{{{NS}}}{nome}")
    if texto is not None:
        e.text = str(texto)
    for k, v in atributos.items():
        e.set(k, str(v))
    return e


def _pessoa(pai, documento: str, *, opcional: bool = False):
    doc = _digitos(documento)
    if not doc:
        if opcional:
            return None
        raise ValueError("documento (CPF/CNPJ) obrigatório")
    return _el(pai, "CNPJ" if len(doc) == 14 else "CPF", doc)


def _texto(v, limite: int = 60) -> str:
    return " ".join(str(v or "").split())[:limite]


def _veiculo(pai, nome: str, v: Veiculo, *, tracao: bool, condutores: list[Condutor] | None = None):
    e = _el(pai, nome)
    if v.interno:
        _el(e, "cInt", _texto(v.interno, 10))
    _el(e, "placa", v.placa.replace("-", "").replace(" ", "").upper())
    if v.renavam:
        _el(e, "RENAVAM", _digitos(v.renavam))
    _el(e, "tara", int(v.tara))
    if tracao:
        if v.cap_kg:
            _el(e, "capKG", int(v.cap_kg))
    else:
        _el(e, "capKG", int(v.cap_kg))
    if v.cap_m3:
        _el(e, "capM3", int(v.cap_m3))
    if v.proprietario:
        p = v.proprietario
        pe = _el(e, "prop")
        _pessoa(pe, p.documento)
        _el(pe, "RNTRC", _digitos(p.rntrc).zfill(8))
        _el(pe, "xNome", _texto(p.nome))
        _el(pe, "IE", p.ie if p.ie.upper() == "ISENTO" else _digitos(p.ie))
        _el(pe, "UF", p.uf)
        _el(pe, "tpProp", p.tp_prop)
    if tracao:
        for c in condutores or []:
            ce = _el(e, "condutor")
            _el(ce, "xNome", _texto(c.nome))
            _el(ce, "CPF", _digitos(c.cpf))
        _el(e, "tpRod", v.tp_rod)
    _el(e, "tpCar", v.tp_car)
    if v.uf:
        _el(e, "UF", v.uf)
    return e


def _pagamento(pai, p: PagamentoFrete):
    e = _el(pai, "infPag")
    if p.nome:
        _el(e, "xNome", _texto(p.nome))
    _pessoa(e, p.documento)
    for c in p.componentes:
        ce = _el(e, "Comp")
        _el(ce, "tpComp", c.tipo)
        _el(ce, "vComp", dinheiro(c.valor))
        if c.tipo == "99" and c.descricao:
            _el(ce, "xComp", _texto(c.descricao))
    _el(e, "vContrato", dinheiro(p.valor_contrato))
    if p.alto_desempenho:
        _el(e, "indAltoDesemp", "1")
    _el(e, "indPag", "1" if p.a_prazo else "0")
    if p.adiantamento is not None:
        _el(e, "vAdiant", dinheiro(p.adiantamento))
    if p.a_prazo:
        for pa in p.parcelas:
            pe = _el(e, "infPrazo")
            _el(pe, "nParcela", str(pa.numero).zfill(3))
            _el(pe, "dVenc", pa.vencimento.isoformat())
            _el(pe, "vParcela", dinheiro(pa.valor))
    banc = _el(e, "infBanc")
    if p.pix:
        _el(banc, "PIX", p.pix)
    elif p.cnpj_ipef:
        _el(banc, "CNPJIPEF", _digitos(p.cnpj_ipef))
    else:
        _el(banc, "codBanco", _digitos(p.cod_banco))
        _el(banc, "codAgencia", _digitos(p.cod_agencia))


def _rodoviario(pai, m: MDFe):
    modal = _el(pai, "infModal", versaoModal=VERSAO)
    rodo = _el(modal, "rodo")
    if m.rntrc or m.ciots or m.vales or m.contratantes or m.pagamentos:
        ant = _el(rodo, "infANTT")
        if m.rntrc:
            _el(ant, "RNTRC", _digitos(m.rntrc).zfill(8))
        for c in m.ciots:
            ce = _el(ant, "infCIOT")
            _el(ce, "CIOT", _digitos(c.codigo))
            _pessoa(ce, c.responsavel)
        if m.vales:
            vp = _el(ant, "valePed")
            for v in m.vales:
                de = _el(vp, "disp")
                _el(de, "CNPJForn", _digitos(v.cnpj_fornecedor))
                if v.cnpj_pagador:
                    _el(de, "CNPJPg", _digitos(v.cnpj_pagador))
                elif v.cpf_pagador:
                    _el(de, "CPFPg", _digitos(v.cpf_pagador))
                if v.n_compra:
                    _el(de, "nCompra", _digitos(v.n_compra))
                _el(de, "vValePed", dinheiro(v.valor))
                if v.tipo:
                    _el(de, "tpValePed", v.tipo)
            if m.categoria_veiculo:
                _el(vp, "categCombVeic", m.categoria_veiculo)
        for c in m.contratantes:
            ce = _el(ant, "infContratante")
            if c.nome:
                _el(ce, "xNome", _texto(c.nome))
            if c.estrangeiro:
                _el(ce, "idEstrangeiro", _texto(c.documento, 20))
            else:
                _pessoa(ce, c.documento)
            if c.numero_contrato:
                ic = _el(ce, "infContrato")
                _el(ic, "NroContrato", _texto(c.numero_contrato, 20))
                if c.valor_contrato is not None:
                    _el(ic, "vContratoGlobal", dinheiro(c.valor_contrato))
        for p in m.pagamentos:
            _pagamento(ant, p)
    _veiculo(rodo, "veicTracao", m.tracao, tracao=True, condutores=m.condutores)
    for r in m.reboques:
        _veiculo(rodo, "veicReboque", r, tracao=False)
    for lacre in m.lacres:
        _el(_el(rodo, "lacRodo"), "nLacre", _texto(lacre, 20))


def _validar_entrada(m: MDFe) -> None:
    if m.modal != 1:
        raise NotImplementedError("MDF-e: só o modal rodoviário está implementado (aéreo, aquaviário e ferroviário "
                                  "entram por nova versão)")
    if m.tp_emit not in TP_EMIT:
        raise ValueError(f"tipo de emitente inválido: {m.tp_emit!r}")
    if m.tp_emit in (1, 3) and m.tp_transp not in TP_TRANSP:
        raise ValueError("prestador de serviço de transporte exige o tipo de transportador (ETC, TAC ou CTC)")
    if m.tp_emit == 2 and m.tp_transp is not None:
        raise ValueError("carga própria não informa o tipo de transportador")
    if m.uf_ini not in CODIGO_UF or m.uf_fim not in CODIGO_UF:
        raise ValueError("UF de início/fim inválida")
    if not m.carregamentos or len(m.carregamentos) > 50:
        raise ValueError("informe de 1 a 50 municípios de carregamento")
    if not m.descargas:
        raise ValueError("informe ao menos um município de descarga com seus documentos")
    if not m.docs():
        raise ValueError("o MDF-e precisa de ao menos um documento (NF-e ou CT-e) transportado")
    if not m.condutores or len(m.condutores) > 10:
        raise ValueError("informe de 1 a 10 condutores")
    if len(m.reboques) > 3:
        raise ValueError("no máximo 3 reboques")
    if len(m.percurso) > 25:
        raise ValueError("no máximo 25 UFs no percurso")
    vistos: set[str] = set()
    for dc in m.docs():
        ch = _digitos(dc.chave)
        if len(ch) != 44:
            raise ValueError(f"chave de acesso inválida: {dc.chave!r}")
        if ch in vistos:
            raise ValueError(f"documento repetido no manifesto: {ch}")
        vistos.add(ch)
    if m.valor_carga <= 0 or m.peso_carga <= 0:
        raise ValueError("valor e peso da carga precisam ser maiores que zero")


def montar(m: MDFe) -> tuple[etree._Element, str]:
    """Devolve ``(MDFe sem assinatura, chave de acesso)``."""
    _validar_entrada(m)
    emissao = m.emissao or dt.datetime.now().astimezone()
    if emissao.tzinfo is None:
        emissao = emissao.astimezone()
    import random

    cmdf = m.codigo_numerico if m.codigo_numerico is not None else random.randint(0, 99_999_999)
    doc_emit = _digitos(m.emitente.documento)
    chave = chave_acesso(m.uf_ini, emissao, doc_emit, MODELO, m.serie, m.numero, 1, cmdf)
    raiz = etree.Element(f"{{{NS}}}MDFe", nsmap={None: NS})
    inf = _el(raiz, "infMDFe", Id=f"MDFe{chave}", versao=VERSAO)

    ide = _el(inf, "ide")
    _el(ide, "cUF", f"{CODIGO_UF[m.uf_ini]:02d}")
    _el(ide, "tpAmb", m.ambiente)
    _el(ide, "tpEmit", m.tp_emit)
    if m.tp_transp is not None:
        _el(ide, "tpTransp", m.tp_transp)
    _el(ide, "mod", MODELO)
    _el(ide, "serie", m.serie)
    _el(ide, "nMDF", m.numero)
    _el(ide, "cMDF", f"{cmdf:08d}")
    _el(ide, "cDV", chave[-1])
    _el(ide, "modal", m.modal)
    _el(ide, "dhEmi", emissao.replace(microsecond=0).isoformat())
    _el(ide, "tpEmis", 1)
    _el(ide, "procEmi", 0)
    _el(ide, "verProc", VER_PROC)
    _el(ide, "UFIni", m.uf_ini)
    _el(ide, "UFFim", m.uf_fim)
    for loc in m.carregamentos:
        c = _el(ide, "infMunCarrega")
        _el(c, "cMunCarrega", loc.cod_municipio)
        _el(c, "xMunCarrega", _texto(loc.municipio))
    for uf in m.percurso:
        _el(_el(ide, "infPercurso"), "UFPer", uf)
    if m.inicio_viagem:
        iv = m.inicio_viagem if m.inicio_viagem.tzinfo else m.inicio_viagem.astimezone()
        _el(ide, "dhIniViagem", iv.replace(microsecond=0).isoformat())

    e = m.emitente
    emit = _el(inf, "emit")
    _pessoa(emit, e.documento)
    if e.ie and _digitos(e.ie):
        _el(emit, "IE", _digitos(e.ie))
    _el(emit, "xNome", _texto(e.nome))
    if e.fantasia:
        _el(emit, "xFant", _texto(e.fantasia))
    en = e.endereco
    ee = _el(emit, "enderEmit")
    _el(ee, "xLgr", _texto(en.logradouro))
    _el(ee, "nro", _texto(en.numero or "S/N", 60))
    if en.complemento:
        _el(ee, "xCpl", _texto(en.complemento))
    _el(ee, "xBairro", _texto(en.bairro))
    _el(ee, "cMun", en.cod_municipio)
    _el(ee, "xMun", _texto(en.municipio))
    if en.cep:
        _el(ee, "CEP", _digitos(en.cep))
    _el(ee, "UF", en.uf)
    if en.fone:
        _el(ee, "fone", _digitos(en.fone))
    if en.email:
        _el(ee, "email", en.email)

    _rodoviario(inf, m)

    doc = _el(inf, "infDoc")
    for g in m.descargas:
        mun = _el(doc, "infMunDescarga")
        _el(mun, "cMunDescarga", g.local.cod_municipio)
        _el(mun, "xMunDescarga", _texto(g.local.municipio))
        for dc in (x for x in g.docs if x.tipo == "cte"):
            _el(_el(mun, "infCTe"), "chCTe", _digitos(dc.chave))
        for dc in (x for x in g.docs if x.tipo == "nfe"):
            _el(_el(mun, "infNFe"), "chNFe", _digitos(dc.chave))

    for s in m.seguros:
        se = _el(inf, "seg")
        ir = _el(se, "infResp")
        _el(ir, "respSeg", s.responsavel)
        if s.responsavel == 2 and s.resp_documento:
            _pessoa(ir, s.resp_documento)
        if s.seguradora and s.seguradora_cnpj:
            isg = _el(se, "infSeg")
            _el(isg, "xSeg", _texto(s.seguradora))
            _el(isg, "CNPJ", _digitos(s.seguradora_cnpj))
        if s.apolice:
            _el(se, "nApol", _texto(s.apolice, 20))
        for a in s.averbacoes:
            _el(se, "nAver", _texto(a, 40))

    if m.produto:
        p = m.produto
        pe = _el(inf, "prodPred")
        _el(pe, "tpCarga", p["tp_carga"])
        _el(pe, "xProd", _texto(p["descricao"]))
        if p.get("ean"):
            _el(pe, "cEAN", _digitos(p["ean"]))
        if p.get("ncm"):
            _el(pe, "NCM", _digitos(p["ncm"]))

    docs = m.docs()
    tot = _el(inf, "tot")
    n_cte = sum(1 for x in docs if x.tipo == "cte")
    n_nfe = sum(1 for x in docs if x.tipo == "nfe")
    if n_cte:
        _el(tot, "qCTe", n_cte)
    if n_nfe:
        _el(tot, "qNFe", n_nfe)
    _el(tot, "vCarga", dinheiro(m.valor_carga))
    _el(tot, "cUnid", m.unidade)
    _el(tot, "qCarga", f"{d(m.peso_carga).quantize(Decimal('0.0001')):f}")
    for a in m.autorizados[:10]:
        _pessoa(_el(inf, "autXML"), a)
    if m.info_fisco or m.info_complementar:
        ia = _el(inf, "infAdic")
        if m.info_fisco:
            _el(ia, "infAdFisco", m.info_fisco[:2000])
        if m.info_complementar:
            _el(ia, "infCpl", m.info_complementar[:5000])
    return raiz, chave


def qrcode(chave: str, ambiente: int, url_base: str) -> str:
    """QR Code do MDF-e em emissão normal: ``<url>?chMDFe=<chave>&tpAmb=<amb>`` (portal oficial do MDF-e)."""
    return f"{url_base}?chMDFe={chave}&tpAmb={ambiente}"


def inf_mdfe_supl(mdfe, url_qr: str, chave: str, ambiente: int):
    """Acrescenta ``infMDFeSupl`` (QR Code) ANTES da Signature."""
    supl = etree.Element(f"{{{NS}}}infMDFeSupl")
    _el(supl, "qrCodMDFe").text = etree.CDATA(qrcode(chave, ambiente, url_qr))
    mdfe.find(f"{{{NS}}}infMDFe").addnext(supl)
    return supl
