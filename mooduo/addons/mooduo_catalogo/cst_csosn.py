"""Equivalência CST (regime normal, CRT 3) ↔ CSOSN (Simples Nacional e MEI, CRT 1, 2 e 4).

Um só lugar do módulo fiscal. Quem copia a regra para o produto, quem muda o regime
da empresa, quem grava o produto e quem emite a NF-e/NFC-e passa por aqui.

Âncora pedida pelo Italo: 00 ↔ 102 (tributada integralmente no normal vira Simples
sem permissão de crédito, e o contrário). O restante segue o uso de mercado e o
Manual de Orientação do Contribuinte (MOC) da NF-e, documentado em docs/cst_csosn.md.

A conversão não inventa crédito do Simples (101/201): o padrão é o par sem crédito
(102/202), coerente com 00 ↔ 102. Passe credito=True quando a empresa tiver direito.
"""

from __future__ import annotations

# CST do regime normal (2 dígitos) → CSOSN do Simples, sem crédito.
# Com crédito: 00 e 20 viram 101; 10 e 70 viram 201 (ver para_csosn).
CST_PARA_CSOSN = {
    "00": "102",  # âncora: tributada integralmente → SN sem crédito
    "20": "102",  # redução de base: o SN não tem CSOSN próprio; usa o mesmo 102
    "40": "400",  # isenta → não tributada pelo SN
    "41": "300",  # não tributada / imune → imune (livros, CF/88 art. 150, VI, d)
    "50": "400",  # suspensão: o mais próximo no SN é 400
    "51": "900",  # diferimento → outras
    "60": "500",  # ICMS cobrado antes por ST
    "61": "500",  # monofásico cobrado anteriormente (combustível)
    "10": "202",  # tributada com ST, sem crédito (com crédito: 201)
    "70": "202",  # redução de base e ST, sem crédito (com crédito: 201)
    "30": "203",  # isenta ou não tributada, com ST
    "90": "900",  # outras
}

# CSOSN → CST do regime normal. 101/102/103 voltam para 00 (âncora 102 ↔ 00).
CSOSN_PARA_CST = {
    "101": "00",
    "102": "00",
    "103": "00",
    "201": "10",
    "202": "10",
    "203": "30",
    "300": "41",
    "400": "40",
    "500": "60",
    "900": "90",
}

CSOSN = frozenset(CSOSN_PARA_CST)
CST = frozenset(CST_PARA_CSOSN)
SIMPLES = frozenset({"simples", "simples_excesso", "mei"})


def normalizar(codigo) -> str:
    return "".join(ch for ch in str(codigo or "") if ch.isdigit())


def grupo_regime(regime_ou_crt) -> str:
    """'simples' (CRT 1, 2 ou 4) ou 'normal' (CRT 3 e demais)."""
    if isinstance(regime_ou_crt, int) or (isinstance(regime_ou_crt, str) and str(regime_ou_crt).isdigit()):
        return "simples" if int(regime_ou_crt) in (1, 2, 4) else "normal"
    return "simples" if (regime_ou_crt or "") in SIMPLES else "normal"


def eh_csosn(codigo) -> bool:
    c = normalizar(codigo)
    return c in CSOSN or len(c) == 3


def eh_cst(codigo) -> bool:
    c = normalizar(codigo)
    return c in CST or (len(c) == 2 and c not in CSOSN)


def familia_compativel(codigo, regime_ou_crt) -> bool:
    """O código já é da família exigida pelo regime (CST no normal, CSOSN no Simples)?"""
    c = normalizar(codigo)
    if not c:
        return True
    return eh_csosn(c) if grupo_regime(regime_ou_crt) == "simples" else eh_cst(c)


def para_csosn(cst, *, credito: bool = False) -> str | None:
    """CST do regime normal → CSOSN. None se não houver equivalência."""
    c = normalizar(cst)
    if c in CSOSN:
        return c
    if credito and c in ("00", "20"):
        return "101"
    if credito and c in ("10", "70"):
        return "201"
    return CST_PARA_CSOSN.get(c)


def para_cst(csosn) -> str | None:
    """CSOSN → CST do regime normal. None se não houver equivalência."""
    c = normalizar(csosn)
    if c in CST:
        return c
    return CSOSN_PARA_CST.get(c)


def alinhar_cst_csosn(codigo, regime_ou_crt, *, credito: bool = False) -> str | None:
    """Devolve o código já na família do regime. Se já estiver certo, devolve ele mesmo.

    None só quando o código existe mas não tem par conhecido (ex.: CST 02, 15, 53).
    Código vazio devolve vazio.
    """
    c = normalizar(codigo)
    if not c:
        return c
    if grupo_regime(regime_ou_crt) == "simples":
        return c if eh_csosn(c) else para_csosn(c, credito=credito)
    return c if eh_cst(c) else para_cst(c)


def mensagem_incompativel(codigo, regime_ou_crt, nome: str | None = None) -> str:
    c = normalizar(codigo) or "(vazio)"
    prod = f"O produto {nome} tem" if nome else "Há"
    if grupo_regime(regime_ou_crt) == "simples":
        return (f"{prod} CST {c}, mas a empresa está no Simples Nacional (ou é MEI) e a NF-e/NFC-e "
                f"exige CSOSN. Não há equivalência cadastrada para o código {c}. "
                "Corrija em Produto › Tributação de Saída.")
    return (f"{prod} CSOSN {c}, mas a empresa está no regime normal (CRT 3) e a NF-e/NFC-e "
            f"exige CST. Não há equivalência cadastrada para o código {c}. "
            "Corrija em Produto › Tributação de Saída.")


def _escrever_codigo(rec, novo: str) -> bool:
    atual = normalizar(getattr(rec, "icms_cst_csosn", None))
    if not novo or novo == atual:
        return False
    rec.write({"icms_cst_csosn": novo})
    return True


def converter_empresa(env, company_id) -> dict:
    """Converte os cadastros da empresa para o regime dela.

    Mexe em produtos e grupos com company_id desta empresa, e nas regras de
    tributação dos NCM/CEST cadastrados só para ela. Não altera cadastro
    compartilhado (company_id vazio): a regra-fonte continua em CST e a
    conversão acontece na cópia para o produto.
    """
    from mooduo.orm import Filter

    emp = env["core.company"].browse([company_id])
    if not emp:
        return {"produtos": 0, "grupos": 0, "regras": 0, "sem_equivalencia": []}
    regime = grupo_regime(emp.regime_tributario)
    out = {"produtos": 0, "grupos": 0, "regras": 0, "sem_equivalencia": []}

    def aplicar(recs, chave):
        for r in recs:
            atual = normalizar(getattr(r, "icms_cst_csosn", None))
            if not atual:
                continue
            novo = alinhar_cst_csosn(atual, regime)
            if novo is None:
                out["sem_equivalencia"].append(
                    {"tipo": chave, "id": str(r.id), "codigo": atual,
                     "nome": getattr(r, "nome", None) or getattr(r, "sku", None)})
                continue
            if _escrever_codigo(r, novo):
                out[chave] += 1

    if "core.produto" in env:
        aplicar(env["core.produto"].search(Filter.eq("company_id", company_id), limit=100000), "produtos")
    if "fiscal.grupo_tributacao" in env:
        aplicar(env["fiscal.grupo_tributacao"].search(Filter.eq("company_id", company_id), limit=100000), "grupos")
    if "fiscal.tributacao" in env:
        trib = []
        if "fiscal.ncm" in env:
            for n in env["fiscal.ncm"].search(Filter.eq("company_id", company_id), limit=100000):
                trib.extend(env["fiscal.tributacao"].search(Filter.eq("ncm_id", n.id), limit=1000))
        if "fiscal.cest" in env:
            for c in env["fiscal.cest"].search(Filter.eq("company_id", company_id), limit=100000):
                trib.extend(env["fiscal.tributacao"].search(Filter.eq("cest_id", c.id), limit=1000))
        aplicar(trib, "regras")
    return out


def wrap_company_write() -> None:
    """Depois que o regime da empresa muda de grupo (Simples ↔ normal), converte os cadastros dela."""
    from mooduo.addons.mooduo_core.models import Company

    if getattr(Company.write, "_cst_csosn_wrapped", False):
        return
    orig = Company.write

    def write(self, vals):
        mudou = "regime_tributario" in vals
        antes = {r.id: grupo_regime(r.regime_tributario) for r in self} if mudou else {}
        res = orig(self, vals)
        if mudou:
            for r in self:
                if antes.get(r.id) != grupo_regime(r.regime_tributario):
                    converter_empresa(self.env, r.id)
        return res

    write._cst_csosn_wrapped = True  # type: ignore[attr-defined]
    Company.write = write
