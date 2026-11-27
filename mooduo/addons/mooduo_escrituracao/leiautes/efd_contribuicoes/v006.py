"""Guia Prático 1.35, COD_VER 006. Blocos 0, A, C, D, F, I, M, P, 1 e 9.

CBS, IBS e IS não são somados em PIS nem em COFINS. A partir de 2027 o serviço recusa fato gerador novo.
"""

from __future__ import annotations

from decimal import Decimal

from ..comum import Linha, bloco_9, c100, c170, fechar, sem_movimento
from ..registro import data, dinheiro, numero

COD_VER = "006"
GUIA = "EFD Contribuições Guia Prático 1.35"
VIGENCIA = (2020, 2026)


def _digitos(valor: str) -> str:
    return "".join(ch for ch in (valor or "") if ch.isdigit())


def _nat_pj_atividade(empresa) -> str:
    if (empresa.escrituracao_atividade or "1") == "0":
        return "0"
    segmento = getattr(empresa, "segmento", "") or ""
    if segmento in ("varejo", "vestuario"):       # vestuário é comércio varejista: "2" (decisão do contador pode mudar)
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


def _bloco_c(docs) -> list[Linha]:
    miolo = []
    for doc in docs:
        if doc.modelo not in ("55", "65") or doc.so_reforma:
            continue
        miolo.append(c100(doc))
        for it in doc.itens:
            gerado = c170(doc, it, "A")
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


def _apuracao(codigo_m: str, codigo_det: str, cod_cont: str, base: Decimal, aliq: Decimal, valor: Decimal,
              creditos: Decimal, cumulativo: bool) -> list[Linha]:
    if cumulativo:
        m = Linha("M", codigo_m, [
            dinheiro(0), dinheiro(0), dinheiro(0), dinheiro(0), dinheiro(0), dinheiro(0), dinheiro(0),
            dinheiro(valor), dinheiro(0), dinheiro(0), dinheiro(valor), dinheiro(valor),
        ])
    else:
        usar = min(creditos, valor)
        rec = valor - usar
        m = Linha("M", codigo_m, [
            dinheiro(valor), dinheiro(usar), dinheiro(0), dinheiro(0), dinheiro(0), dinheiro(0), dinheiro(rec),
            dinheiro(0), dinheiro(0), dinheiro(0), dinheiro(0), dinheiro(rec),
        ])
    det = Linha("M", codigo_det, [
        cod_cont, dinheiro(base), dinheiro(base), dinheiro(aliq), "", "", dinheiro(valor),
        dinheiro(0), dinheiro(0), dinheiro(0), dinheiro(0), dinheiro(valor),
    ])
    return [m, det]


def _bloco_m(docs, regime: str) -> list[Linha]:
    vivos = [d for d in docs if d.situacao == "autorizada" and not d.so_reforma]
    if not vivos:
        return sem_movimento("M")
    base = sum((d.vl_doc for d in vivos), Decimal("0"))
    pis = sum((d.vl_pis for d in vivos), Decimal("0"))
    cofins = sum((d.vl_cofins for d in vivos), Decimal("0"))
    cred_pis = sum((it.pis for d in vivos if d.ind_oper == "0" for it in d.itens), Decimal("0")) if regime == "real" else Decimal("0")
    cred_cof = sum((it.cofins for d in vivos if d.ind_oper == "0" for it in d.itens), Decimal("0")) if regime == "real" else Decimal("0")
    aliq_pis = (pis / base * 100) if base else Decimal("0")
    aliq_cof = (cofins / base * 100) if base else Decimal("0")
    cumulativo = regime != "real"
    cod = "51" if cumulativo else "01"
    miolo = []
    if regime == "real" and (cred_pis or cred_cof):
        miolo.append(Linha("M", "M100", [
            "101", "0", dinheiro(base), dinheiro(aliq_pis), "", "", dinheiro(cred_pis), dinheiro(0), dinheiro(0),
            dinheiro(0), dinheiro(cred_pis), "1" if cred_pis <= pis else "0", dinheiro(min(cred_pis, pis)),
            dinheiro(max(cred_pis - pis, 0)),
        ]))
    miolo += _apuracao("M200", "M210", cod, base, aliq_pis, pis, cred_pis, cumulativo)
    if regime == "real" and cred_cof:
        miolo.append(Linha("M", "M500", [
            "101", "0", dinheiro(base), dinheiro(aliq_cof), "", "", dinheiro(cred_cof), dinheiro(0), dinheiro(0),
            dinheiro(0), dinheiro(cred_cof), "1" if cred_cof <= cofins else "0", dinheiro(min(cred_cof, cofins)),
            dinheiro(max(cred_cof - cofins, 0)),
        ]))
    miolo += _apuracao("M600", "M610", cod, base, aliq_cof, cofins, cred_cof, cumulativo)
    return fechar("M", miolo, "0")


def montar(empresa, cont, docs, *, finalidade: str, ini, fim, regime: str, incluir_ibs: bool = False) -> list[Linha]:
    del incluir_ibs  # o leiaute 006 não tem campo; o valor continua só no documento fiscal
    anteriores = [
        *_bloco_0(empresa, cont, docs, finalidade, ini, fim, regime),
        *_bloco_a(docs),
        *_bloco_c(docs),
        *_bloco_d(docs),
        *sem_movimento("F"),
        *sem_movimento("I"),
        *_bloco_m(docs, regime),
        *sem_movimento("P"),
        *sem_movimento("1"),
    ]
    return anteriores + bloco_9(anteriores)
