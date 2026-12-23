"""Guia Prático 3.2.2, COD_VER 020. Blocos 0, B, C, D, E, G, H, K, 1 e 9, nesta ordem.

Documento só com IBS/CBS/IS não entra no C100. O ponto ``registros_reforma`` existe e não escreve linha.
"""

from __future__ import annotations

from decimal import Decimal

from ..comum import Linha, bloco_9, c100, c170, c190, fechar, registros_reforma, sem_movimento
from ..registro import data, dinheiro, numero, texto

COD_VER = "020"
GUIA = "EFD ICMS/IPI Guia Prático 3.2.2"
VIGENCIA = (2026, 2026)


def _digitos(valor: str) -> str:
    return "".join(ch for ch in (valor or "") if ch.isdigit())


def _nat(valor: str) -> str:
    return "".join(ch for ch in (valor or "").upper() if ch.isalnum())[:10]


def _participantes(docs) -> list[Linha]:
    vistos = {}
    for doc in docs:
        p = doc.participante
        if p is None or not p.cod or doc.situacao != "autorizada" or doc.so_reforma:
            continue
        vistos.setdefault(p.cod, p)
    return [Linha("0", "0150", [
        p.cod, p.nome, "1058", p.cnpj, p.cpf, p.ie, p.cod_mun, "", p.endereco, p.numero, p.compl, p.bairro,
    ]) for p in vistos.values()]


def _itens(docs) -> tuple[list[Linha], list[Linha]]:
    unidades, itens = {}, {}
    for doc in docs:
        if doc.situacao != "autorizada" or doc.so_reforma or doc.modelo not in ("55", "65"):
            continue
        for it in doc.itens:
            unidades.setdefault(it.unid or "UN", it.unid or "UN")
            itens.setdefault(it.cod, it)
    u = [Linha("0", "0190", [cod, cod]) for cod in unidades]
    i = [Linha("0", "0200", [
        it.cod, it.descr, "", "", it.unid or "UN", "00", it.ncm, "", it.ncm[:2], "", dinheiro(it.aliq_icms), it.cest,
    ]) for it in itens.values()]
    return u, i


def _natureza(docs) -> list[Linha]:
    vistos = {}
    for doc in docs:
        if doc.so_reforma:
            continue
        for it in doc.itens:
            cod = _nat(it.nat)
            if cod:
                vistos.setdefault(cod, it.nat)
    return [Linha("0", "0400", [cod, descr]) for cod, descr in vistos.items()]


def _bloco_0(empresa, cont, docs, finalidade: str, ini, fim) -> list[Linha]:
    cod_fin = "1" if finalidade == "retificadora" else "0"
    mun = cont.municipio_ibge or empresa.municipio_ibge
    l0000 = Linha("0", "0000", [
        COD_VER, cod_fin, data(ini), data(fim), empresa.razao_social, _digitos(empresa.cnpj), "",
        empresa.uf, texto(empresa.inscricao_estadual, 14), _digitos(empresa.municipio_ibge),
        texto(empresa.inscricao_municipal, 15), "", empresa.escrituracao_perfil, empresa.escrituracao_atividade or "1",
    ])
    l0005 = Linha("0", "0005", [
        empresa.nome_fantasia or empresa.razao_social, _digitos(empresa.cep), empresa.logradouro or "",
        empresa.numero or "", empresa.complemento or "", empresa.bairro or "", _digitos(empresa.telefone), "",
        empresa.email or "",
    ])
    l0100 = Linha("0", "0100", [
        cont.nome, _digitos(cont.cpf), cont.crc, _digitos(cont.cnpj), _digitos(cont.cep or empresa.cep),
        cont.logradouro or empresa.logradouro or "", cont.numero or empresa.numero or "",
        cont.complemento or "", cont.bairro or empresa.bairro or "", _digitos(cont.fone or empresa.telefone), "",
        cont.email or "", _digitos(mun),
    ])
    unid, itens = _itens(docs)
    miolo = [l0005, l0100, *_participantes(docs), *unid, *itens, *_natureza(docs)]
    abre = Linha("0", "0001", ["0"])
    corpo = [l0000, abre, *miolo]
    corpo.append(Linha("0", "0990", [numero(len(corpo) + 1, 0)]))
    return corpo


def _bloco_c(docs, perfil: str, incluir_ibs: bool) -> list[Linha]:
    miolo = []
    for doc in docs:
        if doc.modelo not in ("55", "65") or doc.so_reforma or doc.situacao in ("denegada", "inutilizada"):
            continue
        miolo.append(c100(doc))
        if incluir_ibs:
            miolo += registros_reforma(doc)
        for it in doc.itens:
            gerado = c170(doc, it, perfil)
            if gerado:
                miolo.append(gerado)
        miolo += c190(doc)
    return fechar("C", miolo, "0" if miolo else "1")


def _d100(doc) -> Linha:
    sit = {"autorizada": "00", "cancelada": "02"}.get(doc.situacao, "00")
    part = "" if sit != "00" or doc.participante is None else doc.participante.cod
    campos = [doc.ind_oper, doc.ind_emit, part, "57", sit, doc.serie, "", doc.numero, doc.chave]
    if sit != "00":
        campos += [""] * 15
    else:
        campos += [
            data(doc.data), data(doc.entrada or doc.data), doc.tp_cte or "0", "", dinheiro(doc.vl_doc), dinheiro(doc.vl_desc),
            doc.ind_frt or "9", dinheiro(doc.vl_serv or doc.vl_doc), dinheiro(doc.vl_bc), dinheiro(doc.vl_icms),
            dinheiro(doc.vl_nt), "", "", doc.mun_orig, doc.mun_dest,
        ]
    return Linha("D", "D100", campos)


def _bloco_d(docs) -> list[Linha]:
    miolo = []
    for doc in docs:
        if doc.modelo != "57" or doc.situacao in ("denegada", "inutilizada"):
            continue
        miolo.append(_d100(doc))
        if doc.situacao == "autorizada" and doc.itens:
            it = doc.itens[0]
            miolo.append(Linha("D", "D190", [
                it.cst_icms, it.cfop, dinheiro(it.aliq_icms), dinheiro(doc.vl_doc), dinheiro(doc.vl_bc),
                dinheiro(doc.vl_icms), dinheiro(0), "",
            ]))
    return fechar("D", miolo, "0" if miolo else "1")


def _bloco_e(docs, ini, fim, uf: str) -> list[Linha]:
    vivos = [d for d in docs if d.situacao == "autorizada" and not d.so_reforma and d.modelo in ("55", "65", "57")]
    if not vivos:
        return sem_movimento("E")
    debitos = sum((d.vl_icms for d in vivos if d.ind_oper == "1"), Decimal("0"))
    creditos = sum((d.vl_icms for d in vivos if d.ind_oper == "0"), Decimal("0"))
    saldo = debitos - creditos
    apurado = saldo if saldo > 0 else Decimal("0")
    credor = -saldo if saldo < 0 else Decimal("0")
    miolo = [
        Linha("E", "E100", [data(ini), data(fim)]),
        Linha("E", "E110", [
            dinheiro(debitos), dinheiro(0), dinheiro(0), dinheiro(0), dinheiro(creditos), dinheiro(0), dinheiro(0),
            dinheiro(0), dinheiro(0), dinheiro(apurado), dinheiro(0), dinheiro(apurado), dinheiro(credor), dinheiro(0),
        ]),
    ]
    st_deb = sum((d.vl_st for d in vivos if d.ind_oper == "1"), Decimal("0"))
    st_cred = sum((d.vl_st for d in vivos if d.ind_oper == "0"), Decimal("0"))
    if st_deb or st_cred:
        saldo_st = st_deb - st_cred
        miolo += [
            Linha("E", "E200", [uf, data(ini), data(fim)]),
            Linha("E", "E210", [
                "1", dinheiro(0), dinheiro(0), dinheiro(0), dinheiro(st_cred), dinheiro(0), dinheiro(st_deb),
                dinheiro(0), dinheiro(0), dinheiro(0), dinheiro(saldo_st if saldo_st > 0 else 0),
                dinheiro(-saldo_st if saldo_st < 0 else 0), dinheiro(0),
            ]),
        ]
    return fechar("E", miolo, "0")


def montar(empresa, cont, docs, *, finalidade: str, ini, fim, incluir_ibs: bool = False) -> list[Linha]:
    perfil = empresa.escrituracao_perfil or "A"
    anteriores = [
        *_bloco_0(empresa, cont, docs, finalidade, ini, fim),
        *sem_movimento("B"),
        *_bloco_c(docs, perfil, incluir_ibs),
        *_bloco_d(docs),
        *_bloco_e(docs, ini, fim, empresa.uf or ""),
        *sem_movimento("G"),
        *sem_movimento("H"),
        *sem_movimento("K"),
        *sem_movimento("1"),
    ]
    return anteriores + bloco_9(anteriores)
