"""Montagem do XML da NF-e/NFC-e 4.00 (inclui os grupos da Reforma Tributária: IBSCBS por item e IBSCBSTot).

A ORDEM e a OCORRÊNCIA dos elementos seguem o XSD oficial do pacote vigente (``PL_010h``); o resultado só é
considerado bom depois de passar por ``nfe.validator.validar``. Nada é validado aqui "de cabeça": se o XSD
recusar, o erro é dele.

Escopo desta versão (o que o Mooduo emite hoje: venda de mercadoria, contribuinte ou consumidor final):
  ICMS  00 · 20 (redução da base, pRedBC) · 40/41/50 · 60 · SN 102 · SN 500
  PIS/COFINS  alíquota (01/02) · não tributado (04-09) · outras operações (49-99, por alíquota)
  IBS/CBS  gIBSCBS (UF, município, CBS) com alíquota cheia ou ``gRed``/``gDif`` informados pelo chamador.
O que fica de fora levanta ``NotImplementedError`` com o nome do grupo (ST, monofásico, crédito presumido,
compra governamental, importação/exportação, combustíveis, medicamentos, veículos...): entra por nova versão.
"""

from __future__ import annotations

import datetime as dt
import random
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

from lxml import etree

NS = "http://www.portalfiscal.inf.br/nfe"
CENT = Decimal("0.01")
ZERO = Decimal("0")

CODIGO_UF = {
    "RO": 11, "AC": 12, "AM": 13, "RR": 14, "PA": 15, "AP": 16, "TO": 17, "MA": 21, "PI": 22, "CE": 23,
    "RN": 24, "PB": 25, "PE": 26, "AL": 27, "SE": 28, "BA": 29, "MG": 31, "ES": 32, "RJ": 33, "SP": 35,
    "PR": 41, "SC": 42, "RS": 43, "MS": 50, "MT": 51, "GO": 52, "DF": 53,
}


# --------------------------------------------------------------------------- números e chave
def d(v) -> Decimal:
    return v if isinstance(v, Decimal) else Decimal(str(v if v not in (None, "") else 0))


def dinheiro(v) -> str:
    return str(d(v).quantize(CENT, ROUND_HALF_UP))


def quant(v, casas: int = 4) -> str:
    """Quantidade/preço com até ``casas`` decimais, sem zeros à direita desnecessários (padrão ``TDec_..v``)."""
    s = format(d(v).quantize(Decimal(1).scaleb(-casas), ROUND_HALF_UP), "f")
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return s or "0"


def percentual(v, casas: int = 4) -> str:
    """Alíquota com 2 a 4 casas (``TDec_0302_04RTC``)."""
    s = format(d(v).quantize(Decimal(1).scaleb(-casas), ROUND_HALF_UP), "f")
    inteiro, _, frac = s.partition(".")
    frac = frac.rstrip("0").ljust(2, "0")
    return f"{inteiro}.{frac}"


def digito_verificador(chave43: str) -> int:
    """Módulo 11 da chave de acesso (pesos 2 a 9 da direita para a esquerda). Aceita CNPJ alfanumérico
    (NT 2026.004): cada caractere vale ``ord(c) - 48``."""
    soma = 0
    for i, c in enumerate(reversed(chave43)):
        soma += (ord(c) - 48) * (2 + i % 8)
    resto = soma % 11
    return 0 if resto in (0, 1) else 11 - resto


def chave_acesso(uf: str, emissao: dt.datetime, cnpj: str, modelo: int, serie: int, numero: int, tp_emis: int,
                 codigo_numerico: int) -> str:
    base = (f"{CODIGO_UF[uf]:02d}{emissao:%y%m}{cnpj.zfill(14)}{modelo:02d}{serie:03d}{numero:09d}"
            f"{tp_emis}{codigo_numerico:08d}")
    assert len(base) == 43, base
    return base + str(digito_verificador(base))


# --------------------------------------------------------------------------- modelo de entrada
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
class Emitente:
    cnpj: str
    razao_social: str
    endereco: Endereco
    ie: str = ""
    crt: int = 3                 # 1 Simples · 2 Simples (excesso) · 3 Regime normal
    fantasia: str = ""
    im: str = ""
    cnae: str = ""
    tp_regime_ibscbs: str = ""   # NT 2025.002; vazio = não informa


@dataclass
class Destinatario:
    documento: str               # CNPJ (14) ou CPF (11), só dígitos
    nome: str
    endereco: Endereco | None = None
    ind_ie: int = 9              # 1 contribuinte · 2 isento · 9 não contribuinte
    ie: str = ""
    email: str = ""


@dataclass
class Item:
    codigo: str
    descricao: str
    ncm: str
    cfop: str
    unidade: str
    quantidade: Decimal
    valor_unitario: Decimal
    cest: str = ""
    ean: str = "SEM GTIN"
    frete: Decimal = ZERO
    seguro: Decimal = ZERO
    desconto: Decimal = ZERO
    outras: Decimal = ZERO
    icms: dict = field(default_factory=lambda: {"cst": "00"})
    pis: dict = field(default_factory=lambda: {"cst": "01"})
    cofins: dict = field(default_factory=lambda: {"cst": "01"})
    ibscbs: dict | None = None   # ver ``_ibscbs``; None = item sem grupo IBS/CBS
    ipi: dict | None = None      # {cst, base, aliquota, valor}; None = item sem IPI
    informacao_adicional: str = ""

    @property
    def valor_produto(self) -> Decimal:
        return (d(self.quantidade) * d(self.valor_unitario)).quantize(CENT, ROUND_HALF_UP)


TPAG_COM_CARD = ("03", "04", "17")        # cartão de crédito, cartão de débito e PIX pedem o grupo card


@dataclass
class Pagamento:
    forma: str                   # tPag: 01 dinheiro, 03 cartão crédito, 15 boleto, 17 PIX, 90 sem pagamento, 99 outros
    valor: Decimal
    descricao: str = ""          # xPag, obrigatório quando forma = 99


@dataclass
class NotaFiscal:
    emitente: Emitente
    itens: list[Item]
    pagamentos: list[Pagamento]
    numero: int
    serie: int = 1
    modelo: int = 55             # 55 NF-e · 65 NFC-e
    ambiente: int = 2            # 1 produção · 2 homologação
    natureza: str = "VENDA DE MERCADORIA"
    destinatario: Destinatario | None = None
    emissao: dt.datetime | None = None
    tp_nf: int = 1               # 0 entrada · 1 saída
    id_dest: int = 1             # 1 interna · 2 interestadual · 3 exterior
    fin_nfe: int = 1             # 1 normal
    ind_final: int = 1
    ind_pres: int = 1
    tp_emis: int = 1             # 1 normal · 6/7 SVC-AN/SVC-RS · 9 offline NFC-e
    codigo_numerico: int | None = None
    ver_proc: str = "mooduo-1.0"
    contingencia_em: dt.datetime | None = None
    contingencia_motivo: str = ""
    informacao_complementar: str = ""
    cod_municipio_ibs: str = ""  # cMunFGIBS (RTC)
    ind_pag_a_vista: bool = True
    modalidade_frete: int = 9    # 9 sem frete
    chaves_referenciadas: list[str] = field(default_factory=list)  # refNFe (finalidade 4)
    docs_referenciados: list[dict] = field(default_factory=list)  # refNF modelo 01/02: cuf,aamm,cnpj,mod,serie,numero
    transporte: dict | None = None  # {transporta, veiculo, volume} quando modFrete 0 ou 3
    responsavel_tecnico: dict | None = None  # {cnpj, contato, email, fone}
    troco: Decimal = Decimal("0")            # vTroco: quanto o cliente recebeu de volta (pagamento em dinheiro acima do total)
    fuso: dt.tzinfo | None = None            # fuso fiscal da empresa emitente: dhEmi e dhCont saem com este offset


# --------------------------------------------------------------------------- XML
def _el(pai, nome, texto=None, **atributos):
    e = etree.SubElement(pai, f"{{{NS}}}{nome}")
    if texto is not None:
        e.text = str(texto)
    for k, v in atributos.items():
        e.set(k, str(v))
    return e


def _endereco(pai, nome, end: Endereco, *, emitente: bool):
    e = _el(pai, nome)
    _el(e, "xLgr", end.logradouro)
    _el(e, "nro", end.numero or "S/N")
    if end.complemento:
        _el(e, "xCpl", end.complemento)
    _el(e, "xBairro", end.bairro)
    _el(e, "cMun", end.cod_municipio)
    _el(e, "xMun", end.municipio)
    _el(e, "UF", end.uf)
    if end.cep:
        _el(e, "CEP", "".join(c for c in end.cep if c.isdigit()))
    if emitente or end.cep:
        _el(e, "cPais", "1058")
        _el(e, "xPais", "Brasil")
    if end.fone:
        _el(e, "fone", "".join(c for c in end.fone if c.isdigit()))


CST_COM_VALOR = ("00", "10", "20", "70", "90")


def icms_do_regime(g: dict, crt) -> dict:
    """Põe o ICMS do item na família do emitente: CRT 1, 2 e 4 só emitem CSOSN, CRT 3 só emite CST.

    Rejeição 590 da SEFAZ ("Informado CST para emissor do Simples Nacional") nasce quando o item chega com CST.
    A equivalência é a tabela central ``mooduo_catalogo/cst_csosn.py`` (00 ↔ 102, 60 ↔ 500…); qualquer origem do
    item (produto, nota de origem copiada na devolução, PDV) passa por aqui antes do XML. Código sem par na
    tabela trava com mensagem clara, em vez de seguir para a SEFAZ.
    """
    from mooduo.addons.mooduo_catalogo.cst_csosn import (
        alinhar_cst_csosn, grupo_regime, mensagem_incompativel, normalizar)

    cod = normalizar(g.get("cst") or g.get("csosn") or "00")
    alvo = alinhar_cst_csosn(cod, crt)
    if alvo is None:
        raise ValueError(mensagem_incompativel(cod, crt))
    if alvo == cod:
        return g
    novo = dict(g)
    novo["cst"] = alvo
    if grupo_regime(crt) == "normal" and alvo in CST_COM_VALOR and not (novo.get("base") or novo.get("valor")):
        # CSOSN sem valor de ICMS (ex.: 102 da nota de origem) não vira CST tributado sem base: sai 41 (não tributada)
        novo["cst"] = "41"
    return novo


def _icms(pai, g: dict):
    cst = str(g.get("cst") or g.get("csosn") or "00")
    orig = str(g.get("orig", "0"))
    grupos = etree.SubElement(pai, f"{{{NS}}}ICMS")
    if cst == "00":
        e = _el(grupos, "ICMS00")
        _el(e, "orig", orig)
        _el(e, "CST", "00")
        _el(e, "modBC", g.get("mod_bc", "3"))
        _el(e, "vBC", dinheiro(g["base"]))
        _el(e, "pICMS", percentual(g["aliquota"], 4))
        _el(e, "vICMS", dinheiro(g["valor"]))
    elif cst == "20":
        e = _el(grupos, "ICMS20")
        _el(e, "orig", orig)
        _el(e, "CST", "20")
        _el(e, "modBC", g.get("mod_bc", "3"))
        _el(e, "pRedBC", percentual(g["reducao_base"], 4))
        _el(e, "vBC", dinheiro(g["base"]))
        _el(e, "pICMS", percentual(g["aliquota"], 4))
        _el(e, "vICMS", dinheiro(g["valor"]))
        if g.get("valor_desonerado") is not None:
            _el(e, "vICMSDeson", dinheiro(g["valor_desonerado"]))
            _el(e, "motDesICMS", str(g["motivo_desoneracao"]))
    elif cst in ("40", "41", "50"):
        e = _el(grupos, "ICMS40")
        _el(e, "orig", orig)
        _el(e, "CST", cst)
    elif cst == "60":
        e = _el(grupos, "ICMS60")
        _el(e, "orig", orig)
        _el(e, "CST", "60")
        if g.get("base_st_retido") is not None:
            _el(e, "vBCSTRet", dinheiro(g["base_st_retido"]))
            _el(e, "pST", percentual(g["aliquota_st"], 4))
            _el(e, "vICMSSubstituto", dinheiro(g.get("valor_substituto", 0)))
            _el(e, "vICMSSTRet", dinheiro(g["valor_st_retido"]))
    elif cst == "90":
        e = _el(grupos, "ICMS90")
        _el(e, "orig", orig)
        _el(e, "CST", "90")
        _el(e, "modBC", g.get("mod_bc", "3"))
        _el(e, "vBC", dinheiro(g["base"]))
        if g.get("reducao_base"):
            _el(e, "pRedBC", percentual(g["reducao_base"], 4))
        _el(e, "pICMS", percentual(g["aliquota"], 4))
        _el(e, "vICMS", dinheiro(g["valor"]))
    elif cst in ("102", "103", "300", "400"):
        e = _el(grupos, "ICMSSN102")
        _el(e, "orig", orig)
        _el(e, "CSOSN", cst)
    elif cst == "500":
        e = _el(grupos, "ICMSSN500")
        _el(e, "orig", orig)
        _el(e, "CSOSN", "500")
        if g.get("base_st_retido") is not None:
            _el(e, "vBCSTRet", dinheiro(g["base_st_retido"]))
            _el(e, "pST", percentual(g["aliquota_st"], 4))
            _el(e, "vICMSSubstituto", dinheiro(g.get("valor_substituto", 0)))
            _el(e, "vICMSSTRet", dinheiro(g["valor_st_retido"]))
    elif cst in ("202", "203"):
        e = _el(grupos, "ICMSSN202")
        _el(e, "orig", orig)
        _el(e, "CSOSN", cst)
        _el(e, "modBCST", g.get("mod_bc_st", "4"))
        if g.get("p_mva_st"):
            _el(e, "pMVAST", percentual(g["p_mva_st"], 4))
        if g.get("reducao_base_st"):
            _el(e, "pRedBCST", percentual(g["reducao_base_st"], 4))
        _el(e, "vBCST", dinheiro(g.get("st_base", 0)))
        _el(e, "pICMSST", percentual(g.get("st_aliquota", 0), 4))
        _el(e, "vICMSST", dinheiro(g.get("st_valor", 0)))
    elif cst == "900":
        # outras operações do Simples: na devolução de compra leva a base, a alíquota e o ICMS (e a ST) da nota de
        # origem, para o fornecedor do regime normal estornar o crédito
        e = _el(grupos, "ICMSSN900")
        _el(e, "orig", orig)
        _el(e, "CSOSN", "900")
        if g.get("base") is not None:
            _el(e, "modBC", g.get("mod_bc", "3"))
            _el(e, "vBC", dinheiro(g["base"]))
            if g.get("reducao_base"):
                _el(e, "pRedBC", percentual(g["reducao_base"], 4))
            _el(e, "pICMS", percentual(g.get("aliquota", 0), 4))
            _el(e, "vICMS", dinheiro(g.get("valor", 0)))
        if g.get("st_valor") or g.get("st_base"):
            _el(e, "modBCST", g.get("mod_bc_st", "4"))
            if g.get("p_mva_st"):
                _el(e, "pMVAST", percentual(g["p_mva_st"], 4))
            if g.get("reducao_base_st"):
                _el(e, "pRedBCST", percentual(g["reducao_base_st"], 4))
            _el(e, "vBCST", dinheiro(g.get("st_base", 0)))
            _el(e, "pICMSST", percentual(g.get("st_aliquota", 0), 4))
            _el(e, "vICMSST", dinheiro(g.get("st_valor", 0)))
    else:
        raise NotImplementedError(f"ICMS CST/CSOSN {cst}: grupo ainda não suportado pelo builder")


def _pis_cofins(pai, nome: str, g: dict):
    cst = str(g.get("cst", "01")).zfill(2)
    raiz = _el(pai, nome)
    tag_base = "PIS" if nome == "PIS" else "COFINS"
    if cst in ("01", "02"):
        e = _el(raiz, f"{tag_base}Aliq")
        _el(e, "CST", cst)
        _el(e, "vBC", dinheiro(g["base"]))
        _el(e, f"p{tag_base}", percentual(g["aliquota"], 4))
        _el(e, f"v{tag_base}", dinheiro(g["valor"]))
    elif cst in ("04", "05", "06", "07", "08", "09"):
        e = _el(raiz, f"{tag_base}NT")
        _el(e, "CST", cst)
    elif cst == "49" or "50" <= cst <= "99":
        e = _el(raiz, f"{tag_base}Outr")
        _el(e, "CST", cst)
        _el(e, "vBC", dinheiro(g.get("base", 0)))
        _el(e, f"p{tag_base}", percentual(g.get("aliquota", 0), 4))
        _el(e, f"v{tag_base}", dinheiro(g.get("valor", 0)))
    else:
        raise NotImplementedError(f"{nome} CST {cst}: grupo ainda não suportado pelo builder")


def calcular_ibscbs(base: Decimal, p_ibs_uf: Decimal, p_ibs_mun: Decimal, p_cbs: Decimal, *, cst: str,
                    c_class_trib: str, red_aliq: Decimal | None = None, red_uf: Decimal | None = None,
                    red_mun: Decimal | None = None, red_cbs: Decimal | None = None) -> dict:
    """Valores do grupo ``gIBSCBS`` para o caso base: alíquota cheia, ou com redução de alíquota (``gRed``) —
    ``red_aliq`` vale para os três entes; ``red_uf``/``red_mun``/``red_cbs`` valem para um só.

    NÃO calcula diferimento, devolução tributária, regimes especiais nem monofasia: essas regras são do
    ``cClassTrib`` (tabela IT 2025.002) e o chamador informa os valores já apurados em ``ibscbs`` do item."""
    base = d(base)
    g = {"cst": cst, "c_class_trib": c_class_trib, "base": base}
    for chave, p, red in (("ibs_uf", p_ibs_uf, red_uf if red_uf is not None else red_aliq),
                          ("ibs_mun", p_ibs_mun, red_mun if red_mun is not None else red_aliq),
                          ("cbs", p_cbs, red_cbs if red_cbs is not None else red_aliq)):
        fator = (Decimal(1) - d(red) / 100) if red else Decimal(1)
        g[chave] = {"p": d(p), "v": (base * d(p) * fator / 100).quantize(CENT, ROUND_HALF_UP)}
        if red:
            g[chave]["red"] = {"p_red": d(red), "p_efet": (d(p) * fator).quantize(Decimal("0.0001"), ROUND_HALF_UP)}
    g["v_ibs"] = g["ibs_uf"]["v"] + g["ibs_mun"]["v"]
    return g


def _ibscbs(pai, g: dict):
    for nao in ("monofasia", "compra_governamental", "credito_presumido", "transferencia_credito", "estorno_credito",
                "ajuste_competencia"):
        if g.get(nao):
            raise NotImplementedError(f"IBSCBS/{nao}: grupo ainda não suportado pelo builder")
    e = _el(pai, "IBSCBS")
    _el(e, "CST", g["cst"])
    _el(e, "cClassTrib", g["c_class_trib"])
    gi = _el(e, "gIBSCBS")
    _el(gi, "vBC", dinheiro(g["base"]))

    def ente(nome, chave_p, chave_v, sub):
        x = _el(gi, nome)
        _el(x, chave_p, percentual(sub["p"], 4))
        if sub.get("dif"):
            dif = _el(x, "gDif")
            _el(dif, "pDif", percentual(sub["dif"]["p"], 4))
            _el(dif, "vDif", dinheiro(sub["dif"]["v"]))
        if sub.get("red"):
            red = _el(x, "gRed")
            _el(red, "pRedAliq", percentual(sub["red"]["p_red"], 4))
            _el(red, "pAliqEfet", percentual(sub["red"]["p_efet"], 4))
        _el(x, chave_v, dinheiro(sub["v"]))
        return x

    ente("gIBSUF", "pIBSUF", "vIBSUF", g["ibs_uf"])
    ente("gIBSMun", "pIBSMun", "vIBSMun", g["ibs_mun"])
    _el(gi, "vIBS", dinheiro(g["v_ibs"]))
    ente("gCBS", "pCBS", "vCBS", g["cbs"])


def _soma_ibscbs(itens: list[Item]) -> dict | None:
    gs = [i.ibscbs for i in itens if i.ibscbs]
    if not gs:
        return None
    s = lambda f: sum((f(g) for g in gs), ZERO)  # noqa: E731
    return {
        "base": s(lambda g: d(g["base"])),
        "ibs_uf": s(lambda g: d(g["ibs_uf"]["v"])), "ibs_mun": s(lambda g: d(g["ibs_mun"]["v"])),
        "ibs": s(lambda g: d(g["v_ibs"])), "cbs": s(lambda g: d(g["cbs"]["v"])),
    }



def _ipi(pai, g: dict):
    cst = str(g.get("cst") or "00").zfill(2)
    raiz = _el(pai, "IPI")
    _el(raiz, "cEnq", str(g.get("enq") or "999"))
    if cst in ("00", "49", "50", "99"):
        e = _el(raiz, "IPITrib")
        _el(e, "CST", cst)
        _el(e, "vBC", dinheiro(g.get("base", 0)))
        _el(e, "pIPI", percentual(g.get("aliquota", 0), 4))
        _el(e, "vIPI", dinheiro(g.get("valor", 0)))
    else:
        e = _el(raiz, "IPINT")
        _el(e, "CST", cst)


def _transporte(transp, nf: NotaFiscal):
    """transporta / veicTransp / vol, quando o frete é por conta do remetente (modFrete 0 ou 3)."""
    dados = nf.transporte or {}
    tr = dados.get("transporta") or {}
    if tr.get("documento") or tr.get("nome"):
        t = _el(transp, "transporta")
        doc = "".join(c for c in str(tr.get("documento") or "") if c.isdigit())
        if len(doc) == 14:
            _el(t, "CNPJ", doc)
        elif len(doc) == 11:
            _el(t, "CPF", doc)
        if tr.get("nome"):
            _el(t, "xNome", str(tr["nome"])[:60])
        if tr.get("ie"):
            _el(t, "IE", tr["ie"])
        if tr.get("endereco"):
            _el(t, "xEnder", str(tr["endereco"])[:60])
        if tr.get("municipio"):
            _el(t, "xMun", str(tr["municipio"])[:60])
        if tr.get("uf"):
            _el(t, "UF", str(tr["uf"]).upper())
    veic = dados.get("veiculo") or {}
    if veic.get("placa"):
        v = _el(transp, "veicTransp")
        _el(v, "placa", str(veic["placa"]).upper())
        if veic.get("uf"):
            _el(v, "UF", str(veic["uf"]).upper())
        if veic.get("rntc"):
            _el(v, "RNTC", str(veic["rntc"]))
    vol = dados.get("volume") or {}
    if vol.get("quantidade") or vol.get("especie") or vol.get("peso_bruto") or vol.get("peso_liquido"):
        o = _el(transp, "vol")
        if vol.get("quantidade"):
            _el(o, "qVol", int(vol["quantidade"]))
        if vol.get("especie"):
            _el(o, "esp", str(vol["especie"])[:60])
        if vol.get("marca"):
            _el(o, "marca", str(vol["marca"])[:60])
        if vol.get("numeracao"):
            _el(o, "nVol", str(vol["numeracao"])[:60])
        if vol.get("peso_liquido") is not None:
            _el(o, "pesoL", f"{d(vol['peso_liquido']):.3f}")
        if vol.get("peso_bruto") is not None:
            _el(o, "pesoB", f"{d(vol['peso_bruto']):.3f}")


def _no_fuso(quando: dt.datetime, fuso: dt.tzinfo | None) -> dt.datetime:
    """Data/hora com o offset do fuso fiscal da empresa (AM/RO/MT -04:00, AC -05:00, PA -03:00).

    Sem ``fuso`` (chamadas antigas), valor sem fuso é lido no fuso do processo e valor com fuso fica como está."""
    if quando.tzinfo is None:
        quando = quando.replace(tzinfo=fuso) if fuso is not None else quando.astimezone()
    return quando.astimezone(fuso) if fuso is not None else quando


def montar(nf: NotaFiscal) -> tuple[etree._Element, str]:
    """Devolve ``(elemento NFe sem assinatura, chave de acesso)``."""
    emissao = _no_fuso(nf.emissao or dt.datetime.now().astimezone(), nf.fuso)
    cnf = nf.codigo_numerico if nf.codigo_numerico is not None else random.SystemRandom().randrange(1, 99999999)
    chave = chave_acesso(nf.emitente.endereco.uf, emissao, nf.emitente.cnpj, nf.modelo, nf.serie, nf.numero,
                         nf.tp_emis, cnf)

    nfe = etree.Element(f"{{{NS}}}NFe", nsmap={None: NS})
    inf = _el(nfe, "infNFe", Id=f"NFe{chave}", versao="4.00")
    ide = _el(inf, "ide")
    _el(ide, "cUF", CODIGO_UF[nf.emitente.endereco.uf])
    _el(ide, "cNF", f"{cnf:08d}")
    _el(ide, "natOp", nf.natureza)
    _el(ide, "mod", nf.modelo)
    _el(ide, "serie", nf.serie)
    _el(ide, "nNF", nf.numero)
    _el(ide, "dhEmi", emissao.replace(microsecond=0).isoformat())
    _el(ide, "tpNF", nf.tp_nf)
    _el(ide, "idDest", nf.id_dest)
    _el(ide, "cMunFG", nf.emitente.endereco.cod_municipio)
    if nf.cod_municipio_ibs:
        _el(ide, "cMunFGIBS", nf.cod_municipio_ibs)
    _el(ide, "tpImp", 4 if nf.modelo == 65 else 1)
    _el(ide, "tpEmis", nf.tp_emis)
    _el(ide, "cDV", chave[-1])
    _el(ide, "tpAmb", nf.ambiente)
    _el(ide, "finNFe", nf.fin_nfe)
    _el(ide, "indFinal", nf.ind_final)
    _el(ide, "indPres", nf.ind_pres)
    _el(ide, "procEmi", 0)
    _el(ide, "verProc", nf.ver_proc)
    if nf.tp_emis != 1:
        if not (nf.contingencia_em and nf.contingencia_motivo):
            raise ValueError("emissão em contingência exige a data/hora e a justificativa (15 a 256 caracteres)")
        if not 15 <= len(nf.contingencia_motivo.strip()) <= 256:
            raise ValueError("a justificativa da contingência (xJust) precisa ter de 15 a 256 caracteres")
        _el(ide, "dhCont", _no_fuso(nf.contingencia_em, nf.fuso).replace(microsecond=0).isoformat())
        _el(ide, "xJust", nf.contingencia_motivo.strip())
    for ref_chave in nf.chaves_referenciadas or []:
        ch = "".join(c for c in str(ref_chave) if c.isalnum())
        if len(ch) == 44:
            ref = _el(ide, "NFref")
            _el(ref, "refNFe", ch)
    for doc in nf.docs_referenciados or []:
        cnpj = "".join(c for c in str(doc.get("cnpj") or "") if c.isdigit())
        mod = str(doc.get("mod") or "").zfill(2)
        if mod not in ("01", "02") or len(cnpj) != 14:
            continue
        ref = _el(ide, "NFref")
        rnf = _el(ref, "refNF")
        _el(rnf, "cUF", str(doc.get("cuf") or "").zfill(2))
        _el(rnf, "AAMM", str(doc.get("aamm") or ""))
        _el(rnf, "CNPJ", cnpj)
        _el(rnf, "mod", mod)
        _el(rnf, "serie", str(doc.get("serie") or "0"))
        _el(rnf, "nNF", str(doc.get("numero") or ""))

    e = nf.emitente
    emit = _el(inf, "emit")
    _el(emit, "CNPJ", e.cnpj)
    _el(emit, "xNome", e.razao_social)
    if e.fantasia:
        _el(emit, "xFant", e.fantasia)
    _endereco(emit, "enderEmit", e.endereco, emitente=True)
    if e.ie:
        _el(emit, "IE", e.ie)
    if e.im:
        _el(emit, "IM", e.im)
        _el(emit, "CNAE", e.cnae) if e.cnae else None
    _el(emit, "CRT", e.crt)
    if e.tp_regime_ibscbs:
        _el(emit, "tpRegimeIBSCBS", e.tp_regime_ibscbs)

    if nf.destinatario:
        dd = nf.destinatario
        dest = _el(inf, "dest")
        _el(dest, "CNPJ" if len(dd.documento) == 14 else "CPF", dd.documento)
        if nf.ambiente == 2:                       # E04-20 (598): em homologação o xNome é este texto fixo
            _el(dest, "xNome", "NF-E EMITIDA EM AMBIENTE DE HOMOLOGACAO - SEM VALOR FISCAL")
        elif dd.nome:                              # sem nome (opcional na NFC-e): a tag é omitida, nunca um nome inventado
            _el(dest, "xNome", dd.nome)
        if dd.endereco:
            _endereco(dest, "enderDest", dd.endereco, emitente=False)
        _el(dest, "indIEDest", dd.ind_ie)
        if dd.ie and dd.ind_ie == 1:
            _el(dest, "IE", dd.ie)
        if dd.email:
            _el(dest, "email", dd.email)

    total = {k: ZERO for k in ("vProd", "vFrete", "vSeg", "vDesc", "vOutro", "vBC", "vICMS", "vICMSDeson", "vPIS", "vCOFINS", "vBCST", "vST", "vIPI")}
    for n, it in enumerate(nf.itens, start=1):
        det = _el(inf, "det", nItem=n)
        prod = _el(det, "prod")
        vprod = it.valor_produto
        liquido = vprod - d(it.desconto)
        _el(prod, "cProd", it.codigo)
        _el(prod, "cEAN", it.ean)
        _el(prod, "xProd", "NOTA FISCAL EMITIDA EM AMBIENTE DE HOMOLOGACAO - SEM VALOR FISCAL"
            if nf.ambiente == 2 and n == 1 else it.descricao)
        _el(prod, "NCM", it.ncm)
        if it.cest:
            _el(prod, "CEST", it.cest)
        _el(prod, "CFOP", it.cfop)
        _el(prod, "uCom", it.unidade)
        _el(prod, "qCom", quant(it.quantidade, 4))
        _el(prod, "vUnCom", quant(it.valor_unitario, 10))
        _el(prod, "vProd", dinheiro(vprod))
        _el(prod, "vUnComLiq", quant(liquido / d(it.quantidade), 10))
        _el(prod, "vProdLiq", dinheiro(liquido))
        _el(prod, "cEANTrib", it.ean)
        _el(prod, "uTrib", it.unidade)
        _el(prod, "qTrib", quant(it.quantidade, 4))
        _el(prod, "vUnTrib", quant(it.valor_unitario, 10))
        for tag, v in (("vFrete", it.frete), ("vSeg", it.seguro), ("vDesc", it.desconto), ("vOutro", it.outras)):
            if d(v):
                _el(prod, tag, dinheiro(v))
        _el(prod, "indTot", 1)

        imp = _el(det, "imposto")
        it.icms = icms_do_regime(it.icms, nf.emitente.crt)     # CRT 1/2/4 só CSOSN; CRT 3 só CST (rejeição 590)
        _icms(imp, it.icms)
        if it.ipi and d(it.ipi.get("valor", 0)):
            _ipi(imp, it.ipi)                                   # no XSD o IPI vem antes de PIS e COFINS
        _pis_cofins(imp, "PIS", it.pis)
        _pis_cofins(imp, "COFINS", it.cofins)
        if it.ibscbs:
            _ibscbs(imp, it.ibscbs)
        if it.informacao_adicional:
            _el(det, "infAdProd", it.informacao_adicional)

        total["vProd"] += vprod
        total["vFrete"] += d(it.frete)
        total["vSeg"] += d(it.seguro)
        total["vDesc"] += d(it.desconto)
        total["vOutro"] += d(it.outras)
        if str(it.icms.get("cst", "")) in ("00", "20", "90") or (
                str(it.icms.get("cst", "")) == "900" and it.icms.get("base") is not None):
            total["vBC"] += d(it.icms["base"])
            total["vICMS"] += d(it.icms.get("valor", 0))
            total["vICMSDeson"] += d(it.icms.get("valor_desonerado", 0))
        if str(it.pis.get("cst", "")).zfill(2) in ("01", "02") or str(it.pis.get("cst", "")) >= "49":
            total["vPIS"] += d(it.pis.get("valor", 0))
        if str(it.cofins.get("cst", "")).zfill(2) in ("01", "02") or str(it.cofins.get("cst", "")) >= "49":
            total["vCOFINS"] += d(it.cofins.get("valor", 0))
        total["vBCST"] = total.get("vBCST", ZERO) + d(it.icms.get("st_base") or it.icms.get("base_st_retido") or 0)
        total["vST"] = total.get("vST", ZERO) + d(it.icms.get("st_valor") or it.icms.get("valor_st_retido") or 0)
        if it.ipi:
            total["vIPI"] = total.get("vIPI", ZERO) + d(it.ipi.get("valor", 0))

    vnf = total["vProd"] + total["vFrete"] + total["vSeg"] + total["vOutro"] - total["vDesc"]
    tot = _el(inf, "total")
    liq = sum((it.valor_produto - d(it.desconto) for it in nf.itens), ZERO)
    _el(tot, "vProdLiqTot", dinheiro(liq))
    ic = _el(tot, "ICMSTot")
    _el(ic, "vBC", dinheiro(total["vBC"]))
    _el(ic, "vICMS", dinheiro(total["vICMS"]))
    _el(ic, "vICMSDeson", dinheiro(total["vICMSDeson"]))
    _el(ic, "vFCP", "0.00")
    _el(ic, "vBCST", dinheiro(total.get("vBCST", 0)))
    _el(ic, "vST", dinheiro(total.get("vST", 0)))
    _el(ic, "vFCPST", "0.00")
    _el(ic, "vFCPSTRet", "0.00")
    _el(ic, "vProd", dinheiro(total["vProd"]))
    _el(ic, "vFrete", dinheiro(total["vFrete"]))
    _el(ic, "vSeg", dinheiro(total["vSeg"]))
    _el(ic, "vDesc", dinheiro(total["vDesc"]))
    _el(ic, "vII", "0.00")
    _el(ic, "vIPI", dinheiro(total.get("vIPI", 0)))
    _el(ic, "vIPIDevol", "0.00")
    _el(ic, "vPIS", dinheiro(total["vPIS"]))
    _el(ic, "vCOFINS", dinheiro(total["vCOFINS"]))
    _el(ic, "vOutro", dinheiro(total["vOutro"]))
    _el(ic, "vNF", dinheiro(vnf))
    soma = _soma_ibscbs(nf.itens)
    if soma:
        t = _el(tot, "IBSCBSTot")
        _el(t, "vBCIBSCBS", dinheiro(soma["base"]))
        g = _el(t, "gIBS")
        u = _el(g, "gIBSUF")
        _el(u, "vDif", "0.00")
        _el(u, "vDevTrib", "0.00")
        _el(u, "vIBSUF", dinheiro(soma["ibs_uf"]))
        m = _el(g, "gIBSMun")
        _el(m, "vDif", "0.00")
        _el(m, "vDevTrib", "0.00")
        _el(m, "vIBSMun", dinheiro(soma["ibs_mun"]))
        _el(g, "vIBS", dinheiro(soma["ibs"]))
        _el(g, "vCredPres", "0.00")
        _el(g, "vCredPresCondSus", "0.00")
        c = _el(t, "gCBS")
        _el(c, "vDif", "0.00")
        _el(c, "vDevTrib", "0.00")
        _el(c, "vCBS", dinheiro(soma["cbs"]))
        _el(c, "vCredPres", "0.00")
        _el(c, "vCredPresCondSus", "0.00")

    transp = _el(inf, "transp")
    _el(transp, "modFrete", nf.modalidade_frete)
    _transporte(transp, nf)

    pag = _el(inf, "pag")
    for p in nf.pagamentos:
        dp = _el(pag, "detPag")
        _el(dp, "indPag", 0 if nf.ind_pag_a_vista else 1)
        _el(dp, "tPag", p.forma)
        if p.forma == "99":
            _el(dp, "xPag", p.descricao or "OUTROS")
        _el(dp, "vPag", dinheiro(p.valor))
        if p.forma in TPAG_COM_CARD:                  # rejeição 391: a SEFAZ exige o grupo card junto de cartão e PIX
            card = _el(dp, "card")
            _el(card, "tpIntegra", 2)                  # 2 = pagamento não integrado ao sistema da empresa

    if nf.troco and Decimal(str(nf.troco)) > 0:
        _el(pag, "vTroco", dinheiro(nf.troco))

    if nf.informacao_complementar:
        ia = _el(inf, "infAdic")
        _el(ia, "infCpl", nf.informacao_complementar)
    if nf.responsavel_tecnico:
        rt = nf.responsavel_tecnico
        r = _el(inf, "infRespTec")
        _el(r, "CNPJ", rt["cnpj"])
        _el(r, "xContato", rt["contato"])
        _el(r, "email", rt["email"])
        _el(r, "fone", rt["fone"])
    return nfe, chave
