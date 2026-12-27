"""Guia Prático 1.35, COD_VER 006. Blocos 0, A, C, D, F, I, M, P, 1 e 9.

CBS, IBS e IS não são somados em PIS nem em COFINS. A partir de 01/03/2027 o serviço recusa fato gerador novo; janeiro/fevereiro permanecem no regime anterior.
"""

from __future__ import annotations

from dataclasses import replace
from decimal import Decimal

from . import apuracao
from ..comum import Linha, bloco_9, c100, c170, fechar, sem_movimento
from ..registro import data, dinheiro, numero

COD_VER = "006"
GUIA = "EFD Contribuições Guia Prático 1.35"
VIGENCIA = (2020, 2027)  # Apuração regular até 28/02/2027; a guarda mensal fica em validacao.py.


def _digitos(valor: str) -> str:
    return "".join(ch for ch in (valor or "") if ch.isdigit())


def _nat_pj_atividade(empresa) -> str:
    if (empresa.escrituracao_atividade or "1") == "0":
        return "0"
    segmento = getattr(empresa, "segmento", "") or ""
    if segmento == "varejo":
        return "2"
    if segmento in ("servicos", "restaurante"):
        return "1"
    return "9"


def _bloco_0(empresa, cont, docs, finalidade, ini, fim, regime: str) -> list[Linha]:
    tipo_escrit = "1" if finalidade == "retificadora" else "0"
    l0000 = Linha("0", "0000", [
        COD_VER, tipo_escrit, "", "", data(ini), data(fim), empresa.razao_social, _digitos(empresa.cnpj),
        empresa.uf, _digitos(empresa.municipio_ibge), "", "00", _nat_pj_atividade(empresa),
    ])
    mun = cont.municipio_ibge or empresa.municipio_ibge
    l0100 = Linha("0", "0100", [
        cont.nome, _digitos(cont.cpf), cont.crc, _digitos(cont.cnpj), _digitos(cont.cep or empresa.cep),
        cont.logradouro or empresa.logradouro or "", cont.numero or empresa.numero or "", cont.complemento or "",
        cont.bairro or empresa.bairro or "", _digitos(cont.fone or empresa.telefone), "", cont.email or "",
        _digitos(mun),
    ])
    cumulativo = regime != "real"
    if cumulativo:
        l0110 = Linha("0", "0110", ["2", "", "", "9" if docs else "2"])
    else:
        l0110 = Linha("0", "0110", ["1", empresa.escrituracao_ind_apro_cred or "1", "1", ""])
    l0140 = Linha("0", "0140", [
        _digitos(empresa.cnpj), empresa.razao_social, _digitos(empresa.cnpj), empresa.uf,
        empresa.inscricao_estadual or "", _digitos(empresa.municipio_ibge), empresa.inscricao_municipal or "", "",
    ])
    partes, unidades, itens = {}, {}, {}
    for doc in docs:
        if doc.participante and doc.participante.cod and doc.situacao == "autorizada" and not doc.so_reforma:
            partes.setdefault(doc.participante.cod, doc.participante)
        if doc.so_reforma or doc.situacao != "autorizada":
            continue
        for it in doc.itens:
            unidades.setdefault(it.unid or "UN", it.unid or "UN")
            itens.setdefault(it.cod, it)
    miolo = [l0100, l0110, l0140]
    miolo += [Linha("0", "0150", [
        p.cod, p.nome, "1058", p.cnpj, p.cpf, p.ie, p.cod_mun, "", p.endereco, p.numero, p.compl, p.bairro,
    ]) for p in partes.values()]
    miolo += [Linha("0", "0190", [cod, cod]) for cod in unidades]
    miolo += [Linha("0", "0200", [
        it.cod, it.descr, "", "", it.unid or "UN", "09" if doc_servico(it) else "00", it.ncm, "", it.ncm[:2], "",
        dinheiro(it.aliq_icms),
    ]) for it in itens.values()]
    abre = Linha("0", "0001", ["0"])
    corpo = [l0000, abre, *miolo]
    corpo.append(Linha("0", "0990", [numero(len(corpo) + 1, 0)]))
    return corpo


def doc_servico(item) -> bool:
    return (item.unid or "") == "SV"


def _a100(doc) -> Linha:
    sit = "02" if doc.situacao == "cancelada" else "00"
    part = "" if sit != "00" or doc.participante is None else doc.participante.cod
    campos = [doc.ind_oper, doc.ind_emit, part, sit, doc.serie, "", doc.numero, doc.chave, data(doc.data), data(doc.data)]
    if sit != "00":
        campos += [""] * 9
    else:
        campos += [
            dinheiro(doc.vl_doc), doc.ind_pgto or "0", dinheiro(doc.vl_desc), dinheiro(doc.vl_pis and doc.vl_doc or 0),
            dinheiro(doc.vl_pis), dinheiro(doc.vl_cofins and doc.vl_doc or 0), dinheiro(doc.vl_cofins),
            dinheiro(0), dinheiro(0), dinheiro(doc.vl_iss),
        ]
    return Linha("A", "A100", campos)


def _bloco_a(docs) -> list[Linha]:
    miolo = [_a100(d) for d in docs if d.modelo == "nfse"]
    return fechar("A", miolo, "0" if miolo else "1")


def _item_c170(doc, it):
    """Na entrada o C170 leva o CST do adquirente e o crédito dele, não o CST e o PIS destacados pelo fornecedor."""
    if doc.ind_oper != "0" or not it.cst_pis_entrada:
        return it
    credito = it.cst_pis_entrada in apuracao.CST_CREDITO
    base = max(it.vl - it.desc - it.icms, Decimal("0")) if credito else Decimal("0")
    return replace(
        it, cst_pis=it.cst_pis_entrada, cst_cofins=it.cst_cofins_entrada or it.cst_pis_entrada,
        bc_pis=base, bc_cofins=base,
        aliq_pis=(it.credito_pis * 100 / base).quantize(Decimal("0.0001")) if credito and base else Decimal("0"),
        aliq_cofins=(it.credito_cofins * 100 / base).quantize(Decimal("0.0001")) if credito and base else Decimal("0"),
        pis=it.credito_pis if credito else Decimal("0"), cofins=it.credito_cofins if credito else Decimal("0"))


def _bloco_c(docs) -> list[Linha]:
    miolo = []
    for doc in docs:
        if doc.modelo not in ("55", "65") or doc.so_reforma:
            continue
        miolo.append(c100(doc))
        for it in doc.itens:
            gerado = c170(doc, _item_c170(doc, it), "A")
            if gerado:
                miolo.append(gerado)
    return fechar("C", miolo, "0" if miolo else "1")


def _bloco_d(docs) -> list[Linha]:
    miolo = []
    for doc in docs:
        if doc.modelo != "57" or doc.situacao != "autorizada":
            continue
        miolo.append(Linha("D", "D100", [
            doc.ind_oper, doc.ind_emit, doc.participante.cod if doc.participante else "", "57", "00", doc.serie, "",
            doc.numero, doc.chave, data(doc.data), data(doc.data), doc.tp_cte or "0", "", dinheiro(doc.vl_doc),
            dinheiro(doc.vl_desc), doc.ind_frt or "9", dinheiro(doc.vl_serv or doc.vl_doc), dinheiro(doc.vl_bc),
            dinheiro(doc.vl_icms), dinheiro(doc.vl_nt), "", "",
        ]))
    return fechar("D", miolo, "0" if miolo else "1")


def _m100(cod: str, cred: apuracao.Credito, usado: Decimal) -> Linha:
    disp = cred.valor
    return Linha("M", cod, [
        cred.cod_cred, "0", dinheiro(cred.bc), numero(cred.aliq, 4), "", "", dinheiro(cred.valor), dinheiro(0),
        dinheiro(0), dinheiro(0), dinheiro(disp), "0" if usado == disp else "1", dinheiro(usado), dinheiro(disp - usado),
    ])


def _m105(cod: str, cred: apuracao.Credito) -> list[Linha]:
    return [Linha("M", cod, [nat, cst, dinheiro(bc), "", dinheiro(bc), dinheiro(bc), "", "", ""])
            for (nat, cst), bc in sorted(cred.detalhe.items())]


def _m210(cod: str, c: apuracao.Contribuicao) -> Linha:
    # Leiaute desde 01/2019: ajustes de base (campos 05 a 07) antes da alíquota
    return Linha("M", cod, [
        c.cod_cont, dinheiro(c.rec_brt), dinheiro(c.bc), dinheiro(0), dinheiro(0), dinheiro(c.bc), numero(c.aliq, 4),
        "", "", dinheiro(c.valor), dinheiro(0), dinheiro(0), dinheiro(0), dinheiro(0), dinheiro(c.valor),
    ])


def _tributo(ap: apuracao.Apuracao, trib: apuracao.Tributo, cods: dict[str, str]) -> tuple[list[Linha], list[Linha]]:
    """(linhas do crédito e da contribuição, linhas da receita sem contribuição) de um tributo."""
    tot = apuracao.totais(ap, trib)
    apuracao.conferir_invariantes(trib, tot)
    linhas: list[Linha] = []
    for cred, usado in tot.creditos:
        linhas.append(_m100(cods["cred"], cred, usado))
        linhas += _m105(cods["cred_det"], cred)
    linhas.append(Linha("M", cods["tot"], [dinheiro(v) for v in tot.campos]))
    linhas += [Linha("M", cods["rec"], [campo, cod, dinheiro(v)]) for campo, cod, v in tot.m205]
    linhas += [_m210(cods["det"], c) for _, c in sorted(trib.contribuicoes.items())]
    deson: list[Linha] = []
    for cst, d in sorted(trib.desoneradas.items()):
        deson.append(Linha("M", cods["nt"], [cst, dinheiro(d.total), "", ""]))
        deson += [Linha("M", cods["nt_det"], [nat, dinheiro(v), "", ""]) for nat, v in sorted(d.por_nat.items())]
    return linhas, deson


PIS = {"cred": "M100", "cred_det": "M105", "tot": "M200", "rec": "M205", "det": "M210", "nt": "M400", "nt_det": "M410"}
COFINS = {"cred": "M500", "cred_det": "M505", "tot": "M600", "rec": "M605", "det": "M610", "nt": "M800", "nt_det": "M810"}


def apurar(docs, regime: str, *, excecoes: dict[str, bool] | None = None) -> apuracao.Apuracao:
    return apuracao.agrupar(docs, regime, excecoes=excecoes)


def _bloco_m(docs, regime: str, excecoes: dict[str, bool] | None = None) -> list[Linha]:
    vivos = [d for d in docs if d.situacao == "autorizada" and not d.so_reforma]
    if not vivos:
        return sem_movimento("M")
    ap = apurar(vivos, regime, excecoes=excecoes)
    pis, pis_nt = _tributo(ap, ap.pis, PIS)
    cofins, cofins_nt = _tributo(ap, ap.cofins, COFINS)
    # ordem do Guia: M100/M105, M200/M205/M210, M400/M410, M500/M505, M600/M605/M610, M800/M810
    return fechar("M", [*pis, *pis_nt, *cofins, *cofins_nt], "0")


def montar(empresa, cont, docs, *, finalidade: str, ini, fim, regime: str, incluir_ibs: bool = False,
           excecoes_cfop: dict[str, bool] | None = None) -> list[Linha]:
    del incluir_ibs  # o leiaute 006 não tem campo; o valor continua só no documento fiscal
    anteriores = [
        *_bloco_0(empresa, cont, docs, finalidade, ini, fim, regime),
        *_bloco_a(docs),
        *_bloco_c(docs),
        *_bloco_d(docs),
        *sem_movimento("F"),
        *sem_movimento("I"),
        *_bloco_m(docs, regime, excecoes_cfop),
        *sem_movimento("P"),
        *sem_movimento("1"),
    ]
    return anteriores + bloco_9(anteriores)
