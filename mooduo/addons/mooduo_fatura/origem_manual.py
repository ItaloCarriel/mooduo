"""Origem informada na tela de emissão da NF-e de devolução, inclusive sem XML vinculado.

Regras da SEFAZ para finNFe=4 (devolução), avaliadas contra o XSD PL_010h:

* O grupo NFref é opcional no leiaute (minOccurs=0). Na prática a SEFAZ costuma
  rejeitar com o código 269 se a finalidade é 4 e não há documento referenciado.
* NF-e/NFC-e (modelos 55/65): use a chave de 44 dígitos em refNFe. O grupo refNF
  do XSD só aceita modelos 01 e 02 (NF em papel); não dá para “simular” uma
  NF-e só com série e número.
* NF modelo 01/02: informe UF, data, CNPJ do emitente, modelo, série e número
  (grupo refNF).
* Neste sistema a referência continua opcional: a devolução e o rascunho são
  gerados mesmo sem ela. A tela avisa o que a SEFAZ deve exigir na autorização.
"""
from __future__ import annotations

import datetime as dt
import re
from decimal import ROUND_HALF_UP, Decimal

from mooduo.orm import Filter

from .devolucao import TIPO_DEVOLUCAO, _d, chave_da_original
from .nfe_devolucao import (
    ZERO, CENT, chave_nfe_valida, montar_infcpl, _fmt_brl, _fmt_aliq, _fmt_qtd,
)

MOD_REFNF = frozenset({"01", "1", "02", "2"})


def _dec(v) -> Decimal:
    return _d(v)


def _prop(valor, q_dev: Decimal, q_orig: Decimal) -> Decimal:
    base = _dec(valor)
    if not q_dev:
        return ZERO
    den = q_orig if q_orig else q_dev
    return (base * q_dev / den).quantize(CENT, ROUND_HALF_UP)


def _so_digitos(v) -> str:
    return "".join(c for c in str(v or "") if c.isdigit())


def calcular_tributos_devolucao(origem: dict, q_dev, q_orig, *, preco_unitario=0) -> dict:
    """A partir das bases/alíquotas da origem e da qtd devolvida, calcula vBC, vICMS, ST, IPI, PIS e COFINS."""
    q = _dec(q_dev)
    q0 = _dec(q_orig) or q
    preco = _dec(preco_unitario)
    vprod = (q * preco).quantize(CENT, ROUND_HALF_UP)

    p_icms = _dec(origem.get("origem_icms_aliquota") or origem.get("icms_aliquota") or 0)
    vbc_orig = _dec(origem.get("origem_icms_base") or origem.get("icms_base") or 0)
    vbc = _prop(vbc_orig, q, q0) if vbc_orig else (vprod if p_icms else ZERO)
    vicms = (vbc * p_icms / Decimal("100")).quantize(CENT, ROUND_HALF_UP)

    p_st = _dec(origem.get("origem_icms_st_aliquota") or origem.get("icms_st_aliquota") or 0)
    mva = _dec(origem.get("origem_mva") or origem.get("mva") or 0)
    vbcst_orig = _dec(origem.get("origem_icms_st_base") or origem.get("icms_st_base") or 0)
    if vbcst_orig:
        vbcst = _prop(vbcst_orig, q, q0)
    elif mva and (vbc or vprod):
        vbcst = ((vbc or vprod) * (1 + mva / Decimal("100"))).quantize(CENT, ROUND_HALF_UP)
    else:
        vbcst = ZERO
    vst_orig = _dec(origem.get("origem_icms_st_valor") or origem.get("icms_st_valor") or 0)
    if p_st and vbcst:
        vst = (vbcst * p_st / Decimal("100") - vicms).quantize(CENT, ROUND_HALF_UP)
        if vst < 0:
            vst = ZERO
    elif vst_orig:
        vst = _prop(vst_orig, q, q0)
    else:
        vst = ZERO

    p_ipi = _dec(origem.get("origem_ipi_aliquota") or origem.get("ipi_aliquota") or 0)
    ipi_base_orig = _dec(origem.get("origem_ipi_base") or origem.get("ipi_base") or 0)
    ipi_base = _prop(ipi_base_orig, q, q0) if ipi_base_orig else (vprod if p_ipi else ZERO)
    vipi_orig = _dec(origem.get("origem_ipi_valor") or origem.get("ipi_valor") or 0)
    vipi = (ipi_base * p_ipi / Decimal("100")).quantize(CENT, ROUND_HALF_UP) if p_ipi else _prop(vipi_orig, q, q0)

    p_pis = _dec(origem.get("origem_pis_aliquota") or origem.get("pis_aliquota") or 0)
    pis_base_orig = _dec(origem.get("origem_pis_base") or origem.get("pis_base") or 0)
    pis_base = _prop(pis_base_orig, q, q0) if pis_base_orig else (vprod if p_pis else ZERO)
    vpis = (pis_base * p_pis / Decimal("100")).quantize(CENT, ROUND_HALF_UP)

    p_cof = _dec(origem.get("origem_cofins_aliquota") or origem.get("cofins_aliquota") or 0)
    cof_base_orig = _dec(origem.get("origem_cofins_base") or origem.get("cofins_base") or 0)
    cof_base = _prop(cof_base_orig, q, q0) if cof_base_orig else (vprod if p_cof else ZERO)
    vcof = (cof_base * p_cof / Decimal("100")).quantize(CENT, ROUND_HALF_UP)

    return {
        "icms_base": vbc, "icms_aliquota": p_icms, "icms_valor": vicms,
        "icms_st_base": vbcst, "icms_st_aliquota": p_st, "icms_st_valor": vst,
        "ipi_base": ipi_base, "ipi_aliquota": p_ipi, "ipi_valor": vipi,
        "pis_base": pis_base, "pis_aliquota": p_pis, "pis_valor": vpis,
        "cofins_base": cof_base, "cofins_aliquota": p_cof, "cofins_valor": vcof,
    }


def _mod(v) -> str:
    d = _so_digitos(v)
    return d.zfill(2) if d else ""


def refs_para_nfe(doc: dict, linhas=None) -> dict:
    """Separa refNFe (chave 44) de refNF (modelo 01/02 com cUF/AAMM/CNPJ/série/número)."""
    chaves, papers = [], []
    chave = _so_digitos(doc.get("chave_referenciada") or doc.get("origem_chave") or "")
    if len(chave) == 44:
        chaves.append(chave)
    if linhas:
        for ln in linhas:
            ch = _so_digitos(getattr(ln, "origem_chave", None) if not isinstance(ln, dict) else ln.get("origem_chave"))
            if len(ch) == 44 and ch not in chaves:
                chaves.append(ch)
    # dados em papel só entram no XML se não houver chave e o modelo for 01/02
    if not chaves:
        modelo = _mod(doc.get("origem_modelo") or doc.get("modelo"))
        serie = str(doc.get("origem_serie") or doc.get("serie") or "").strip()
        numero = _so_digitos(doc.get("origem_numero") or doc.get("numero") or "")
        cnpj = _so_digitos(doc.get("origem_cnpj") or doc.get("cnpj") or "")
        uf = (doc.get("origem_uf") or doc.get("uf") or "").strip().upper()
        emissao = doc.get("origem_emissao") or doc.get("emissao")
        if modelo in {"01", "02"} and numero and cnpj and len(cnpj) == 14 and uf and emissao:
            if isinstance(emissao, str):
                try:
                    emissao = dt.date.fromisoformat(emissao[:10])
                except ValueError:
                    emissao = None
            elif isinstance(emissao, dt.datetime):
                emissao = emissao.date()
            if emissao:
                from mooduo.addons.mooduo_fiscal_br.emissor.nfe.builder import CODIGO_UF
                cuf = CODIGO_UF.get(uf)
                if cuf:
                    papers.append({
                        "cuf": f"{cuf:02d}", "aamm": f"{emissao:%y%m}", "cnpj": cnpj,
                        "mod": modelo, "serie": serie or "0", "numero": str(int(numero)),
                    })
    return {"chaves": chaves, "refnf": papers, "modelo": _mod(doc.get("origem_modelo") or doc.get("modelo"))}


def aviso_nfref(doc: dict, refs: dict | None = None) -> dict | None:
    """Aviso para a tela: o que falta para a SEFAZ aceitar o NFref na finalidade 4."""
    refs = refs or refs_para_nfe(doc)
    if refs["chaves"] or refs["refnf"]:
        chave = refs["chaves"][0] if refs["chaves"] else ""
        if chave and not chave_nfe_valida(chave):
            return {
                "codigo": "chave",
                "titulo": "Chave de acesso referenciada inválida",
                "texto": (
                    f"A chave {chave} não confere o dígito verificador. Corrija-a antes de autorizar a NF-e."
                ),
            }
        return None
    modelo = refs.get("modelo") or _mod(doc.get("origem_modelo"))
    if modelo in {"55", "65"}:
        return {
            "codigo": "refnfe",
            "titulo": "Informe a chave de acesso da NF-e de origem",
            "texto": (
                "A finalidade desta nota é devolução (finNFe=4). Para NF-e ou NFC-e (modelos 55 e 65) a SEFAZ "
                "exige a chave de 44 dígitos no grupo refNFe. O grupo refNF do leiaute só vale para NF modelo "
                "01 ou 02 (papel). Sem a chave, a autorização tende a ser rejeitada (código 269). "
                "A devolução e o rascunho podem ser gravados assim mesmo."
            ),
        }
    if modelo in {"01", "02"}:
        return {
            "codigo": "refnf",
            "titulo": "Complete os dados da NF de origem (modelo 01/02)",
            "texto": (
                "Para referenciar uma NF em papel informe UF, data de emissão, CNPJ do emitente, modelo "
                "(01 ou 02), série e número. Sem isso, a SEFAZ tende a rejeitar a devolução com o código 269. "
                "A devolução e o rascunho podem ser gravados assim mesmo."
            ),
        }
    return {
        "codigo": "269",
        "titulo": "Documento de origem ainda não informado",
        "texto": (
            "Não há NF-e vinculada a esta fatura. Você pode devolver e emitir mesmo assim: informe a chave "
            "de acesso (NF-e/NFC-e) ou, se a origem for NF modelo 01/02, o modelo, a série, o número, a data, "
            "o CNPJ do emitente e a UF. A referência é opcional neste sistema; na autorização a SEFAZ costuma "
            "exigir o grupo NFref quando a finalidade é 4 (rejeição 269)."
        ),
    }


def ncm_do_produto(env, produto_id) -> str:
    if not produto_id or "core.produto" not in env:
        return ""
    prod = env["core.produto"].browse([produto_id])
    if not prod:
        return ""
    nid = getattr(prod, "ncm_id", None)
    if nid and "fiscal.ncm" in env:
        n = env["fiscal.ncm"].browse([nid])
        if n and getattr(n, "codigo", None):
            return "".join(c for c in str(n.codigo) if c.isdigit())
    return ""


def sugerir_documento_origem(env, dev) -> dict:
    """Chave, se houver; senão, CNPJ/UF do emitente original (fornecedor na compra, a empresa na venda)."""
    chave = (getattr(dev, "chave_referenciada", None) or "").strip()
    if not chave and dev.devolucao_de_id:
        orig = env["fin.movimento"].browse([dev.devolucao_de_id])
        if orig:
            chave = (chave_da_original(env, orig) or "").strip()
    modelo = getattr(dev, "origem_modelo", None) or ""
    serie = getattr(dev, "origem_serie", None) or ""
    numero = getattr(dev, "origem_numero", None) or ""
    emissao = getattr(dev, "origem_emissao", None)
    cnpj = _so_digitos(getattr(dev, "origem_cnpj", None))
    uf = (getattr(dev, "origem_uf", None) or "").upper()
    # primeira linha pode já ter os dados
    if not (chave or numero or cnpj):
        lns = [ln for ln in env["fin.movimento_linha"].search(
            Filter.eq("movimento_id", dev.id), limit=20) if (ln.tipo_linha or "") == "produto"]
        if lns:
            ln = lns[0]
            chave = chave or (getattr(ln, "origem_chave", None) or "")
            modelo = modelo or (getattr(ln, "origem_modelo", None) or "")
            serie = serie or (getattr(ln, "origem_serie", None) or "")
            numero = numero or (getattr(ln, "origem_numero", None) or "")
            emissao = emissao or getattr(ln, "origem_emissao", None)
            cnpj = cnpj or _so_digitos(getattr(ln, "origem_cnpj", None))
            uf = uf or (getattr(ln, "origem_uf", None) or "").upper()
    if not cnpj or not uf:
        if dev.tipo == "devolucao_compra" and dev.parceiro_id and "core.parceiro" in env:
            p = env["core.parceiro"].browse([dev.parceiro_id])
            if p:
                cnpj = cnpj or _so_digitos(getattr(p, "cpf_cnpj", None))
                uf = uf or (getattr(p, "estado", None) or "").upper()
        else:
            c = env.company
            cnpj = cnpj or _so_digitos(getattr(c, "cnpj", None))
            uf = uf or (getattr(c, "uf", None) or "").upper()
    if chave and not modelo:
        modelo = "55"
    emissao_iso = ""
    if emissao:
        emissao_iso = emissao.isoformat() if hasattr(emissao, "isoformat") else str(emissao)[:10]
    return {
        "chave_referenciada": chave or "",
        "origem_modelo": modelo or "",
        "origem_serie": serie or "",
        "origem_numero": numero or "",
        "origem_emissao": emissao_iso,
        "origem_cnpj": cnpj or "",
        "origem_uf": uf or "",
    }


def sugerir_origem_item(env, dev, ln) -> dict:
    """Valores sugeridos da fatura original e do produto, ou o que já foi gravado na linha."""
    orig = env["fin.movimento_linha"].browse([ln.linha_origem_id]) if ln.linha_origem_id else None
    prod = env["core.produto"].browse([ln.produto_id]) if ln.produto_id and "core.produto" in env else None

    def _g(campo, *alts, default=""):
        for src, name in ((ln, campo), *((orig, a) for a in alts or (campo,))):
            if src is None:
                continue
            v = getattr(src, name, None)
            if v not in (None, ""):
                return v
        if prod is not None:
            for a in alts:
                v = getattr(prod, a, None)
                if v not in (None, ""):
                    return v
        return default

    q_orig = getattr(ln, "origem_qtd", None)
    if q_orig in (None, 0, "0"):
        q_orig = orig.quantidade if orig is not None else ln.quantidade
    cst = _g("origem_cst", "cst_icms", "icms_cst_csosn")
    if not cst and prod is not None:
        cst = getattr(prod, "icms_cst_csosn", None) or ""
    aliq = _g("origem_icms_aliquota", "icms_aliquota")
    if aliq in (None, "", 0, "0") and prod is not None:
        aliq = getattr(prod, "icms_aliquota", None) or 0
    return {
        "linha_id": str(ln.id),
        "origem_cfop": _g("origem_cfop", "cfop") or "",
        "origem_cst": cst or "",
        "origem_qtd": q_orig,
        "origem_icms_base": _g("origem_icms_base", "icms_base") or 0,
        "origem_icms_aliquota": aliq or 0,
        "origem_icms_st_base": _g("origem_icms_st_base", "icms_st_base") or 0,
        "origem_icms_st_aliquota": _g("origem_icms_st_aliquota", "icms_st_aliquota") or 0,
        "origem_mva": _g("origem_mva") or 0,
        "origem_ipi_aliquota": _g("origem_ipi_aliquota", "ipi_aliquota") or 0,
        "origem_ipi_base": _g("origem_ipi_base", "ipi_base") or 0,
        "origem_pis_cst": _g("origem_pis_cst", "cst_pis", "pis_cst_saida") or "",
        "origem_pis_aliquota": _g("origem_pis_aliquota", "pis_aliquota") or 0,
        "origem_cofins_cst": _g("origem_cofins_cst", "cst_cofins", "cofins_cst_saida") or "",
        "origem_cofins_aliquota": _g("origem_cofins_aliquota", "cofins_aliquota") or 0,
        "ncm": ln.ncm or ncm_do_produto(env, ln.produto_id) or "",
        "cfop": ln.cfop or "",
    }


def _parse_data(v):
    if not v:
        return None
    if isinstance(v, dt.datetime):
        return v.date()
    if isinstance(v, dt.date):
        return v
    s = str(v).strip()[:10]
    for fmt in ("%Y-%m-%d", "%d/%m/%Y"):
        try:
            return dt.datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def aplicar_origem_manual(env, dev_id, payload: dict) -> dict:
    """Grava documento e itens informados na tela, recalcula os tributos da devolução e o infCpl."""
    dev = env["fin.movimento"].browse([dev_id])
    if not dev or dev.tipo not in TIPO_DEVOLUCAO.values():
        raise ValueError("Devolução não encontrada.")
    doc = payload.get("documento") or payload
    chave = _so_digitos(doc.get("chave_referenciada") or doc.get("origem_chave") or "") or None
    vals_mov = {
        "chave_referenciada": chave,
        "origem_modelo": (_mod(doc.get("origem_modelo")) or None),
        "origem_serie": (str(doc.get("origem_serie") or "").strip() or None),
        "origem_numero": (str(doc.get("origem_numero") or "").strip() or None),
        "origem_emissao": _parse_data(doc.get("origem_emissao")),
        "origem_cnpj": (_so_digitos(doc.get("origem_cnpj")) or None),
        "origem_uf": ((doc.get("origem_uf") or "").strip().upper() or None),
    }
    dev.write(vals_mov)
    dev = env["fin.movimento"].browse([dev_id])

    itens_in = payload.get("itens") or []
    por_id = {}
    for raw in itens_in:
        lid = raw.get("linha_id") or raw.get("id")
        if lid:
            por_id[str(lid)] = raw

    linhas = [ln for ln in env["fin.movimento_linha"].search(
        Filter.eq("movimento_id", dev.id), order="sequencia, id", limit=5000)
        if (ln.tipo_linha or "") == "produto"]
    produtos_infcpl = []
    escolhidos = []
    for ln in linhas:
        raw = por_id.get(str(ln.id), {})
        sug = sugerir_origem_item(env, dev, ln)
        origem = {**sug, **{k: v for k, v in raw.items() if v not in (None, "")}}
        q0 = _dec(origem.get("origem_qtd") or ln.quantidade)
        calc = calcular_tributos_devolucao(origem, ln.quantidade, q0, preco_unitario=ln.preco_unitario)
        cst = (origem.get("origem_cst") or ln.cst_icms or "") or None
        cfop_orig = (origem.get("origem_cfop") or "") or None
        cfop_dev = (raw.get("cfop") or ln.cfop or "") or None
        ncm = (raw.get("ncm") or ln.ncm or sug.get("ncm") or "") or None
        ln.write({
            "origem_chave": chave,
            "origem_modelo": vals_mov["origem_modelo"],
            "origem_serie": vals_mov["origem_serie"],
            "origem_numero": vals_mov["origem_numero"],
            "origem_emissao": vals_mov["origem_emissao"],
            "origem_cnpj": vals_mov["origem_cnpj"],
            "origem_uf": vals_mov["origem_uf"],
            "origem_cfop": cfop_orig,
            "origem_cst": cst,
            "origem_qtd": q0 or None,
            "origem_icms_base": _dec(origem.get("origem_icms_base") or 0),
            "origem_icms_aliquota": _dec(origem.get("origem_icms_aliquota") or 0),
            "origem_icms_valor": _dec(origem.get("origem_icms_valor") or 0),
            "origem_icms_st_base": _dec(origem.get("origem_icms_st_base") or 0),
            "origem_icms_st_aliquota": _dec(origem.get("origem_icms_st_aliquota") or 0),
            "origem_mva": _dec(origem.get("origem_mva") or 0),
            "origem_icms_st_valor": _dec(origem.get("origem_icms_st_valor") or 0),
            "origem_ipi_base": _dec(origem.get("origem_ipi_base") or 0),
            "origem_ipi_aliquota": _dec(origem.get("origem_ipi_aliquota") or 0),
            "origem_ipi_valor": _dec(origem.get("origem_ipi_valor") or 0),
            "origem_pis_cst": origem.get("origem_pis_cst") or None,
            "origem_pis_base": _dec(origem.get("origem_pis_base") or 0),
            "origem_pis_aliquota": _dec(origem.get("origem_pis_aliquota") or 0),
            "origem_pis_valor": _dec(origem.get("origem_pis_valor") or 0),
            "origem_cofins_cst": origem.get("origem_cofins_cst") or None,
            "origem_cofins_base": _dec(origem.get("origem_cofins_base") or 0),
            "origem_cofins_aliquota": _dec(origem.get("origem_cofins_aliquota") or 0),
            "origem_cofins_valor": _dec(origem.get("origem_cofins_valor") or 0),
            "origem_manual": True,
            "cst_icms": cst,
            "cfop": cfop_dev,
            "ncm": ncm,
            **calc,
        })
        produtos_infcpl.append({
            "linha_origem_id": ln.linha_origem_id,
            "origem_chave": chave,
            "origem_serie": vals_mov["origem_serie"],
            "origem_numero": vals_mov["origem_numero"],
            "origem_emissao": vals_mov["origem_emissao"],
            "origem_modelo": vals_mov["origem_modelo"],
            **calc,
        })
        escolhidos.append((ln, _dec(ln.quantidade)))

    original = env["fin.movimento"].browse([dev.devolucao_de_id]) if dev.devolucao_de_id else dev
    if produtos_infcpl:
        inf = montar_infcpl(env, original, produtos_infcpl, escolhidos)
        if inf:
            dev.write({"informacao_complementar": inf})
    return {"ok": True, "aviso": aviso_nfref({**vals_mov, "chave_referenciada": chave})}


def enriquecer_quadro(env, dev, quadro: list[dict]) -> list[dict]:
    """Completa o quadro da tela com id da linha, sugestões e valores numéricos para o recálculo."""
    linhas = [ln for ln in env["fin.movimento_linha"].search(
        Filter.eq("movimento_id", dev.id), order="sequencia, id", limit=5000)
        if (ln.tipo_linha or "") == "produto"]
    for row, ln in zip(quadro, linhas):
        row["linha_id"] = str(ln.id)
        row["sugestao"] = sugerir_origem_item(env, dev, ln)
        row["dev"]["preco"] = str(ln.preco_unitario or 0)
        row["dev"]["quantidade"] = str(ln.quantidade or 0)
    return quadro
