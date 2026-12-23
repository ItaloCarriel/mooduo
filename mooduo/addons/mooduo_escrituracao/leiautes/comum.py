"""Peças usadas pelos dois leiautes: linha, blocos sem movimento e o fechamento do arquivo."""

from __future__ import annotations

from collections import Counter

from .registro import dinheiro, linha, numero, texto


class Linha:
    def __init__(self, bloco: str, codigo: str, campos: list[str]):
        self.bloco = bloco
        self.codigo = codigo
        self.campos = [texto(c) for c in campos]
        self.texto = linha(codigo, *self.campos)


def sem_movimento(bloco: str) -> list[Linha]:
    """Abre e fecha. Indicador 1 = sem dados."""
    abre = Linha(bloco, f"{bloco}001", ["1"])
    fecha = Linha(bloco, f"{bloco}990", [numero(2, 0)])
    return [abre, fecha]


def fechar(bloco: str, miolo: list[Linha], indicador: str) -> list[Linha]:
    abre = Linha(bloco, f"{bloco}001", [indicador])
    qtd = 2 + len(miolo)
    fecha = Linha(bloco, f"{bloco}990", [numero(qtd, 0)])
    return [abre, *miolo, fecha]


def bloco_9(anteriores: list[Linha]) -> list[Linha]:
    cont = Counter(ln.codigo for ln in anteriores)
    ordem = []
    for ln in anteriores:
        if ln.codigo not in ordem:
            ordem.append(ln.codigo)
    for cod in ("9001", "9900", "9990", "9999"):
        if cod not in ordem:
            ordem.append(cod)
    cont["9001"] = 1
    cont["9900"] = len(ordem)
    cont["9990"] = 1
    cont["9999"] = 1
    out = [Linha("9", "9001", ["0"])]
    out += [Linha("9", "9900", [cod, numero(cont[cod], 0)]) for cod in ordem]
    out.append(Linha("9", "9990", [numero(1 + len(ordem) + 1, 0)]))
    out.append(Linha("9", "9999", [numero(len(anteriores) + len(out) + 1, 0)]))
    return out


def escrituravel(doc) -> bool:
    """Denegada e inutilizada não vão ao arquivo desde 2023 (códigos 04 e 05 descontinuados)."""
    return doc.situacao not in ("denegada", "inutilizada")


def c100(doc) -> Linha:
    sit = {"autorizada": "00", "cancelada": "02"}.get(doc.situacao, "00")
    curta = sit in {"02", "03"}
    part = "" if curta or doc.participante is None else doc.participante.cod
    campos = [doc.ind_oper, doc.ind_emit, part, doc.modelo, sit, doc.serie, doc.numero, doc.chave]
    if curta:
        campos += [""] * 20
    else:
        from .registro import data

        campos += [
            data(doc.data), data(doc.entrada or doc.data), dinheiro(doc.vl_doc), doc.ind_pgto or "0", dinheiro(doc.vl_desc),
            dinheiro(0), dinheiro(doc.vl_merc), doc.ind_frt or "9", dinheiro(doc.vl_frt), dinheiro(doc.vl_seg),
            dinheiro(doc.vl_out), dinheiro(doc.vl_bc), dinheiro(doc.vl_icms), dinheiro(doc.vl_bc_st),
            dinheiro(doc.vl_st), dinheiro(doc.vl_ipi), dinheiro(doc.vl_pis), dinheiro(doc.vl_cofins),
            dinheiro(0), dinheiro(0),
        ]
    return Linha("C", "C100", campos)


def c170(doc, item, perfil: str) -> Linha | None:
    if doc.modelo == "65" or doc.situacao != "autorizada" or perfil == "C":
        return None
    from .registro import numero as num

    return Linha("C", "C170", [
        numero(item.num, 0), item.cod, item.descr, num(item.qtd, 3), item.unid, dinheiro(item.vl),
        dinheiro(item.desc), "0", item.cst_icms, item.cfop, item.nat and _nat(item.nat) or "",
        dinheiro(item.bc_icms), dinheiro(item.aliq_icms), dinheiro(item.icms), dinheiro(item.bc_st),
        dinheiro(item.aliq_st), dinheiro(item.icms_st), "0", item.cst_ipi, "", dinheiro(item.ipi and item.vl or 0),
        dinheiro(0), dinheiro(item.ipi), item.cst_pis, dinheiro(item.bc_pis), dinheiro(item.aliq_pis),
        "", "", dinheiro(item.pis), item.cst_cofins, dinheiro(item.bc_cofins), dinheiro(item.aliq_cofins),
        "", "", dinheiro(item.cofins), "", dinheiro(0),
    ])


def _nat(valor: str) -> str:
    return "".join(ch for ch in valor.upper() if ch.isalnum())[:10]


def c190(doc) -> list[Linha]:
    if doc.situacao != "autorizada":
        return []
    grupos: dict[tuple, list] = {}
    for it in doc.itens:
        grupos.setdefault((it.cst_icms, it.cfop, dinheiro(it.aliq_icms)), []).append(it)
    out = []
    for (cst, cfop, aliq), itens in grupos.items():
        opr = sum((it.vl + it.icms_st + it.ipi - it.desc for it in itens), 0)
        out.append(Linha("C", "C190", [
            cst, cfop, aliq, dinheiro(opr), dinheiro(sum(it.bc_icms for it in itens)),
            dinheiro(sum(it.icms for it in itens)), dinheiro(sum(it.bc_st for it in itens)),
            dinheiro(sum(it.icms_st for it in itens)), dinheiro(0), dinheiro(sum(it.ipi for it in itens)), "",
        ]))
    return out


def registros_reforma(doc) -> list[Linha]:
    """Ponto em que IBS, CBS e IS entrariam. O guia vigente não tem o registro, então não sai linha."""
    return []
