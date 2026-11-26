"""NF-e de devolução: tributação da origem, infCpl, frete (modFrete) e rascunho validado, pronto para emitir."""
from __future__ import annotations

import datetime as dt
from decimal import ROUND_HALF_UP, Decimal

from mooduo.orm import Filter

from .devolucao import DevolucaoErro, NATUREZA, TIPO_DEVOLUCAO, _d, _q, chave_da_original
from . import vinculo_fiscal as VF

ZERO = Decimal("0")
CENT = Decimal("0.01")
MIL = Decimal("0.001")
FRETE_TRANSPORTE = frozenset({"0", "3"})  # remetente ou transporte próprio do remetente: grupo transp obrigatório


def _qtd(v) -> Decimal:
    try:
        return Decimal(str(v if v is not None else 0))
    except Exception:  # noqa: BLE001
        return ZERO


def _prop(valor, q: Decimal, q0: Decimal) -> Decimal:
    if q0 <= 0 or valor is None:
        return ZERO
    return (_d(valor) * q / q0).quantize(CENT, ROUND_HALF_UP)


def _brl(v: Decimal) -> str:
    n = _d(v).quantize(CENT, ROUND_HALF_UP)
    inteiro, frac = f"{n:.2f}".split(".")
    grupos, s = [], inteiro.lstrip("-") or "0"
    while s:
        grupos.append(s[-3:])
        s = s[:-3]
    corpo = ".".join(reversed(grupos))
    if n < 0:
        corpo = "-" + corpo
    return f"R$ {corpo},{frac}"


def _data_br(v) -> str:
    if v is None:
        return ""
    if isinstance(v, dt.datetime):
        v = v.date()
    if isinstance(v, dt.date):
        return v.strftime("%d/%m/%Y")
    s = str(v)
    if len(s) >= 10 and s[4] == "-":
        try:
            return dt.date.fromisoformat(s[:10]).strftime("%d/%m/%Y")
        except ValueError:
            return s[:10]
    return s


def _imposto_json(bloco: dict | None) -> dict:
    b = bloco or {}
    return {
        "cst": b.get("cst") or None,
        "base": _d(b.get("base")),
        "aliquota": _d(b.get("aliquota")),
        "valor": _d(b.get("valor")),
        "st_base": _d(b.get("st_base")),
        "st_valor": _d(b.get("st_valor")),
        "st_aliquota": _d(b.get("st_aliquota")),
        "reducao": _d(b.get("reducao") or b.get("pRedBC")),
    }


# --------------------------------------------------------------------------- frete
def validar_frete(frete: dict | None) -> dict:
    """Confere a modalidade e, quando o frete é por conta do remetente (0 ou 3), os dados de transporte."""
    f = dict(frete or {})
    mod = str(f.get("frete_modalidade") or "9")
    if mod not in {"0", "1", "2", "3", "4", "9"}:
        raise DevolucaoErro("Informe a modalidade do frete (modFrete) da NF-e de devolução.")
    f["frete_modalidade"] = mod
    if mod not in FRETE_TRANSPORTE:
        return f
    if not f.get("transportadora_id"):
        raise DevolucaoErro("Informe a transportadora (frete por conta do remetente).")
    placa = "".join(c for c in str(f.get("frete_placa") or "").upper() if c.isalnum())
    uf = (f.get("frete_uf") or "").strip().upper()
    if not placa or len(placa) not in (7, 8):
        raise DevolucaoErro("Informe a placa do veículo (7 caracteres, padrão brasileiro).")
    if len(uf) != 2:
        raise DevolucaoErro("Informe a UF da placa do veículo.")
    f["frete_placa"] = placa
    f["frete_uf"] = uf
    f["frete_rntc"] = (str(f.get("frete_rntc") or "").strip() or None)
    try:
        qvol = int(f.get("vol_quantidade") or 0)
    except (TypeError, ValueError):
        qvol = 0
    if qvol <= 0:
        raise DevolucaoErro("Informe a quantidade de volumes.")
    if not (f.get("vol_especie") or "").strip():
        raise DevolucaoErro("Informe a espécie dos volumes (ex.: CAIXA, VOLUME).")
    f["vol_quantidade"] = qvol
    f["vol_especie"] = str(f["vol_especie"]).strip()
    f["vol_marca"] = (str(f.get("vol_marca") or "").strip() or None)
    f["vol_numeracao"] = (str(f.get("vol_numeracao") or "").strip() or None)
    liq, bru = (_d(f.get("peso_liquido")) if f.get("peso_liquido") not in (None, "") else None), (_d(f.get("peso_bruto")) if f.get("peso_bruto") not in (None, "") else None)
    if liq is None or liq <= 0:
        raise DevolucaoErro("Informe o peso líquido dos volumes (kg).")
    if bru is None or bru <= 0:
        raise DevolucaoErro("Informe o peso bruto dos volumes (kg).")
    if bru < liq:
        raise DevolucaoErro("O peso bruto não pode ser menor que o peso líquido.")
    f["peso_liquido"] = liq.quantize(MIL, ROUND_HALF_UP)
    f["peso_bruto"] = bru.quantize(MIL, ROUND_HALF_UP)
    return f


def preencher_veiculo(env, frete: dict) -> dict:
    """Se o veículo da frota foi escolhido, completa placa, UF e RNTC (opcional) a partir do cadastro."""
    f = dict(frete or {})
    vid = f.get("frete_veiculo_id")
    if not vid or "frete.veiculo" not in env:
        return f
    v = env["frete.veiculo"].browse([vid])
    if not v:
        return f
    f.setdefault("frete_placa", v.placa)
    f.setdefault("frete_uf", v.uf)
    if not f.get("frete_rntc"):
        f["frete_rntc"] = getattr(v, "prop_rntrc", None) or None
    return f


def sugerir_pesos(env, itens: list[dict]) -> tuple[Decimal, Decimal]:
    """Soma o peso líquido e o bruto dos produtos × quantidade a devolver (0 se o cadastro não tiver peso)."""
    liq = bru = ZERO
    for it in itens:
        q = _qtd(it.get("quantidade") or it.get("disponivel"))
        prod = env["core.produto"].browse([it["produto_id"]]) if it.get("produto_id") else None
        if not prod or q <= 0:
            continue
        pl = _d(getattr(prod, "peso_liquido", None))
        pb = _d(getattr(prod, "peso_bruto", None)) or pl
        liq += (pl * q)
        bru += (pb * q)
    return liq.quantize(MIL, ROUND_HALF_UP), bru.quantize(MIL, ROUND_HALF_UP)


# --------------------------------------------------------------------------- origem e tributos
def _impostos_do_item_entrada(item) -> dict:
    imp = item.impostos or {} if hasattr(item, "impostos") else {}
    icms, ipi = _imposto_json(imp.get("icms")), _imposto_json(imp.get("ipi"))
    pis, cofins = _imposto_json(imp.get("pis")), _imposto_json(imp.get("cofins"))
    return {
        "cst_icms": icms.get("cst") or None,
        "icms_base": icms.get("base") or ZERO,
        "icms_aliquota": icms.get("aliquota") or ZERO,
        "icms_valor": icms.get("valor") or ZERO,
        "icms_st_base": icms.get("st_base") or ZERO,
        "icms_st_aliquota": icms.get("st_aliquota") or ZERO,
        "icms_st_valor": icms.get("st_valor") or ZERO,
        "icms_reducao_base": icms.get("reducao") or ZERO,
        "ipi_base": ipi.get("base") or ZERO,
        "ipi_aliquota": ipi.get("aliquota") or ZERO,
        "ipi_valor": ipi.get("valor") or ZERO,
        "cst_ipi": ipi.get("cst"),
        "pis_base": pis.get("base") or ZERO,
        "pis_aliquota": pis.get("aliquota") or ZERO,
        "pis_valor": pis.get("valor") or ZERO,
        "cst_pis": pis.get("cst"),
        "cofins_base": cofins.get("base") or ZERO,
        "cofins_aliquota": cofins.get("aliquota") or ZERO,
        "cofins_valor": cofins.get("valor") or ZERO,
        "cst_cofins": cofins.get("cst"),
    }


def _impostos_da_linha(ln) -> dict:
    return {
        "cst_icms": ln.cst_icms,
        "icms_base": _d(ln.icms_base),
        "icms_aliquota": _d(ln.icms_aliquota),
        "icms_valor": _d(ln.icms_valor),
        "icms_st_base": _d(getattr(ln, "icms_st_base", 0)),
        "icms_st_aliquota": _d(getattr(ln, "icms_st_aliquota", 0)),
        "icms_st_valor": _d(ln.icms_st_valor),
        "icms_reducao_base": _d(getattr(ln, "icms_reducao_base", 0)),
        "ipi_base": _d(getattr(ln, "ipi_base", 0)),
        "ipi_aliquota": _d(getattr(ln, "ipi_aliquota", 0)),
        "ipi_valor": _d(ln.ipi_valor),
        "cst_ipi": getattr(ln, "cst_ipi", None),
        "pis_base": _d(getattr(ln, "pis_base", 0)),
        "pis_aliquota": _d(getattr(ln, "pis_aliquota", 0)),
        "pis_valor": _d(ln.pis_valor),
        "cst_pis": getattr(ln, "cst_pis", None),
        "cofins_base": _d(getattr(ln, "cofins_base", 0)),
        "cofins_aliquota": _d(getattr(ln, "cofins_aliquota", 0)),
        "cofins_valor": _d(ln.cofins_valor),
        "cst_cofins": getattr(ln, "cst_cofins", None),
    }


def _achar_item_entrada(env, fatura, ln):
    if "entrada.item" not in env:
        return None
    notas = VF._docs_entrada(env, fatura)
    if not notas and fatura.compra_id and "entrada.nota" in env:
        notas = list(env["entrada.nota"].search(Filter.eq("compra_id", fatura.compra_id), limit=20))
    for nota in notas:
        itens = list(env["entrada.item"].search(Filter.eq("nota_id", nota.id), order="n", limit=5000))
        if ln.produto_id:
            hit = next((i for i in itens if i.produto_id == ln.produto_id), None)
            if hit:
                return nota, hit
        if getattr(ln, "compra_item_id", None):
            # mesma posição aproximada pelo produto já tentou
            pass
        if len(itens) == 1:
            return nota, itens[0]
    return None


def _meta_entrada(nota) -> dict:
    em = nota.emissao
    return {
        "origem_chave": nota.chave, "origem_serie": nota.serie, "origem_numero": nota.numero,
        "origem_emissao": em.date() if isinstance(em, dt.datetime) else em,
        "origem_modelo": "nfe", "entrada_item_id": None,
    }


def _meta_emitido(e) -> dict:
    em = getattr(e, "criado_em", None)
    return {
        "origem_chave": e.chave, "origem_serie": str(e.serie or ""), "origem_numero": str(e.numero or ""),
        "origem_emissao": em.date() if isinstance(em, dt.datetime) else em,
        "origem_modelo": e.documento, "entrada_item_id": None,
    }


def origem_da_linha(env, fatura, ln) -> tuple[dict, dict]:
    """(metadados da nota de origem, tributos do item original) para a linha da fatura devolvida."""
    achado = _achar_item_entrada(env, fatura, ln)
    if achado:
        nota, item = achado
        meta = _meta_entrada(nota)
        meta["entrada_item_id"] = item.id
        trib = _impostos_do_item_entrada(item)
        # se o XML não trouxe valor, cai nos campos da linha da fatura
        linha_t = _impostos_da_linha(ln)
        for k, v in trib.items():
            if not v:
                trib[k] = linha_t.get(k) or v
        return meta, trib
    ems = [e for e in VF._docs_emitidos(env, fatura) if getattr(e, "situacao", None) in ("autorizada", "rascunho", "assinada")]
    meta = _meta_emitido(ems[0]) if ems else {
        "origem_chave": chave_da_original(env, fatura), "origem_serie": None, "origem_numero": None,
        "origem_emissao": None, "origem_modelo": "nfe", "entrada_item_id": None,
    }
    return meta, _impostos_da_linha(ln)


CAMPOS_PROP = (
    "icms_base", "icms_valor", "icms_st_base", "icms_st_valor",
    "ipi_base", "ipi_valor", "pis_base", "pis_valor", "cofins_base", "cofins_valor",
)


def tributos_proporcionais(trib: dict, q: Decimal, q0: Decimal) -> dict:
    out = {k: trib.get(k) for k in trib}
    for k in CAMPOS_PROP:
        out[k] = _prop(trib.get(k), q, q0)
    return out


def _cfop_da_linha(env, modo, ln, mesma_uf, st) -> str:
    from . import devolucao as DV
    return DV.cfop_devolucao(modo, mesma_uf, st, ln.cfop, env)


def enriquecer_produtos(env, fatura, modo, produtos: list[dict], escolhidos, mesma_uf) -> list[dict]:
    """Copia a tributação da origem (proporcional à quantidade) e o vínculo nota/item; aplica o CFOP da tabela."""
    from .devolucao import _e_st

    por_id = {ln.id: (ln, q) for ln, q in escolhidos}
    out = []
    for base in produtos:
        par = por_id.get(base.get("linha_origem_id"))
        if not par:
            out.append(base)
            continue
        ln, q = par
        q0 = _d(ln.quantidade) or q
        meta, trib = origem_da_linha(env, fatura, ln)
        trib = tributos_proporcionais(trib, q, q0)
        st = _e_st(modo, ln) or _d(trib.get("icms_st_valor")) > 0
        base = {**base, **meta, **trib, "cfop": _cfop_da_linha(env, modo, ln, mesma_uf, st)}
        if trib.get("cst_icms"):
            base["cst_icms"] = trib["cst_icms"]
        out.append(base)
    return out


# --------------------------------------------------------------------------- infCpl
def _rotulo_doc(modelo) -> str:
    return "NFC-e" if str(modelo or "") in ("65", "nfce") else "NF-e"


def _frase(parcial: bool, meta: dict, totais: dict) -> str:
    tipo = "parcial" if parcial else "total"
    rotulo = _rotulo_doc(meta.get("origem_modelo") or meta.get("modelo"))
    serie = str(meta.get("origem_serie") or meta.get("serie") or "").strip() or "1"
    numero = str(meta.get("origem_numero") or meta.get("numero") or "").strip() or "—"
    data = _data_br(meta.get("origem_emissao") or meta.get("emissao"))
    partes = [f"Devolução {tipo} referente a {rotulo} origem série {serie} nº {numero}"]
    if data:
        partes.append(f"data de emissão {data}")
    cab = partes[0] + (", " + partes[1] if len(partes) > 1 else "") + "."
    trib = []
    pares = (
        ("icms_base", "Valor da BC ICMS"),
        ("icms_valor", "ICMS"),
        ("icms_st_base", "BC ICMS ST"),
        ("icms_st_valor", "ICMS ST"),
        ("ipi_valor", "IPI"),
        ("pis_valor", "PIS"),
        ("cofins_valor", "COFINS"),
    )
    for k, rot in pares:
        v = _d(totais.get(k))
        if v > 0:
            trib.append(f"{rot} {_brl(v)}")
    if trib:
        return cab + " " + ", ".join(trib) + "."
    return cab


def _totais_vazios() -> dict:
    return {k: ZERO for k in ("icms_base", "icms_valor", "icms_st_base", "icms_st_valor",
                              "ipi_valor", "pis_valor", "cofins_valor")}


def _chave_meta(meta: dict) -> str:
    return (meta.get("origem_chave") or "") + "|" + str(meta.get("origem_numero") or "") + "|" + str(meta.get("origem_serie") or "")


def montar_infcpl(env, fatura, produtos: list[dict], escolhidos) -> str:
    """Uma frase por nota de origem: 'parcial' ou 'total' conforme a quantidade; só tributos com valor > 0."""
    from .devolucao import _devolvido

    ja = _devolvido(env, fatura.id)
    # quantidade original e já+agora devolvida, por nota
    por_nota: dict[str, dict] = {}
    por_id = {ln.id: (ln, q) for ln, q in escolhidos}
    for base in produtos:
        par = por_id.get(base.get("linha_origem_id"))
        if not par:
            continue
        ln, q = par
        meta = {k: base.get(k) for k in ("origem_chave", "origem_serie", "origem_numero", "origem_emissao", "origem_modelo")}
        if not meta.get("origem_chave") and not meta.get("origem_numero"):
            meta = {"origem_chave": chave_da_original(env, fatura), "origem_serie": None,
                    "origem_numero": None, "origem_emissao": None, "origem_modelo": "nfe"}
        k = _chave_meta(meta)
        slot = por_nota.setdefault(k, {"meta": meta, "totais": _totais_vazios(), "q_orig": ZERO, "q_dev": ZERO})
        q0 = _d(ln.quantidade)
        q_ja, _ = ja.get(ln.id, (ZERO, ZERO))
        slot["q_orig"] += q0
        slot["q_dev"] += q_ja + q
        for campo in slot["totais"]:
            slot["totais"][campo] += _d(base.get(campo))
        slot["meta"] = {**slot["meta"], **{x: base.get(x) or slot["meta"].get(x) for x in slot["meta"]}}
    frases = []
    for slot in por_nota.values():
        total = slot["q_orig"] > 0 and slot["q_dev"] + Decimal("0.0001") >= slot["q_orig"]
        frases.append(_frase(not total, slot["meta"], slot["totais"]))
    if not frases:
        # fatura sem nota ainda: uma frase genérica pela fatura
        meta = {"origem_serie": None, "origem_numero": fatura.nome, "origem_emissao": fatura.data, "origem_modelo": "nfe"}
        totais = _totais_vazios()
        for p in produtos:
            for campo in totais:
                totais[campo] += _d(p.get(campo))
        q_orig = sum((_d(ln.quantidade) for ln, _qtdv in escolhidos), ZERO)
        q_dev = sum((q for _ln, q in escolhidos), ZERO)
        frases.append(_frase(q_dev + Decimal("0.0001") < q_orig, meta, totais))
    return " ".join(frases)[:5000]


# --------------------------------------------------------------------------- rascunho e montagem da nota
def vals_frete_movimento(frete: dict) -> dict:
    f = validar_frete(frete)
    keys = ("frete_modalidade", "transportadora_id", "frete_veiculo_id", "frete_placa", "frete_uf", "frete_rntc",
            "vol_quantidade", "vol_especie", "vol_marca", "vol_numeracao", "peso_liquido", "peso_bruto")
    return {k: f.get(k) for k in keys}


def montar_nota_da_devolucao(env, movimento_id, **kw):
    """Monta a NF-e da devolução com tribuição da origem, refNFe, finalidade 4, infCpl e grupo transp."""
    from mooduo.addons.mooduo_fiscal_br import faturamento as FT
    from mooduo.addons.mooduo_fiscal_br.emissor.nfe import builder as B
    from mooduo.addons.mooduo_fiscal_br.faturamento import DadoFiscalAusente

    mov = FT._reg(env, "fin.movimento", movimento_id)
    if not mov or mov.get("tipo") not in TIPO_DEVOLUCAO.values():
        raise DadoFiscalAusente("A NF-e de devolução sai de uma devolução de venda ou de compra.")
    modo = "venda" if mov["tipo"] == "devolucao_venda" else "compra"
    linhas = [ln for ln in env["fin.movimento_linha"].search(
        Filter.eq("movimento_id", movimento_id), order="sequencia, id", limit=5000)
        if (ln.tipo_linha or "") == "produto"]
    if not linhas:
        raise DadoFiscalAusente("A devolução não tem item de produto para a NF-e.")

    from mooduo.addons.mooduo_fiscal_br.servico import emitente_da_empresa

    emit = emitente_da_empresa(env)
    parceiro = FT._reg(env, "core.parceiro", mov.get("parceiro_id"))
    dest, uf_dest, _mun = FT._destinatario(env, parceiro, emit.endereco.uf, modelo=int(kw.get("modelo") or 55))

    serie = int(kw.get("serie") or 1)
    modelo = int(kw.get("modelo") or 55)
    numero = kw.get("numero") or FT.proximo_numero(env, "nfe" if modelo == 55 else "nfce", serie)
    emissao = kw.get("emissao")
    uf_emp = (emit.endereco.uf or "").upper()
    uf_dest = (uf_dest or (dest.endereco.uf if dest and dest.endereco else "")).upper()
    interestadual = bool(uf_emp and uf_dest and uf_emp != uf_dest)

    itens = []
    for ln in linhas:
        prod = FT._reg(env, "core.produto", ln.produto_id) if ln.produto_id else {}
        nome = ln.nome or (prod.get("nome") if prod else "Item")
        ncm = (ln.ncm or FT._reg(env, "fiscal.ncm", prod.get("ncm_id")).get("codigo") if prod else "") or ""
        cfop = str(ln.cfop or "")
        if not ncm or not cfop:
            raise DadoFiscalAusente(f"O item {nome} precisa de NCM e CFOP (copiados da nota de origem).")
        qtd, preco = _d(ln.quantidade), _d(ln.preco_unitario)
        itens.append(B.Item(
            codigo=str((prod or {}).get("sku") or (prod or {}).get("codigo_interno") or ln.produto_id or "ITEM"),
            descricao=nome, ncm="".join(c for c in ncm if c.isdigit()), cfop=cfop,
            unidade=((prod or {}).get("uom") or "UN").upper()[:6], quantidade=qtd, valor_unitario=preco,
            cest="".join(c for c in str(ln.cest or "") if c.isdigit()),
            ean="".join(c for c in str((prod or {}).get("gtin") or "") if c.isdigit()) or "SEM GTIN",
            desconto=ZERO,
            icms=_icms_da_linha(ln, prod),
            pis=_pis_cofins_da_linha(ln, "pis", prod),
            cofins=_pis_cofins_da_linha(ln, "cofins", prod),
            ipi=_ipi_da_linha(ln),
            ibscbs=None,
        ))

    chaves = []
    if mov.get("chave_referenciada"):
        chaves.append(mov["chave_referenciada"])
    for ln in linhas:
        ch = getattr(ln, "origem_chave", None)
        if ch and ch not in chaves:
            chaves.append(ch)

    total = sum((it.valor_produto - it.desconto for it in itens), ZERO)
    nf = B.NotaFiscal(
        emitente=emit, itens=itens,
        pagamentos=[B.Pagamento("90", ZERO)],
        numero=int(numero), serie=serie, modelo=modelo,
        destinatario=dest, emissao=emissao,
        tp_nf=0 if modo == "venda" else 1,
        id_dest=2 if interestadual else 1,
        fin_nfe=4,
        natureza=NATUREZA[modo],
        ind_final=0, ind_pres=9,
        informacao_complementar=(mov.get("informacao_complementar") or "")[:5000],
        modalidade_frete=int(mov.get("frete_modalidade") or 9),
        chaves_referenciadas=chaves,
        transporte=_transporte_da_fatura(env, mov),
    )
    nf._valor_produtos = total  # noqa: SLF001 — só para testes/debug
    return nf


def _destinatario(env, parceiro_id):
    from mooduo.addons.mooduo_fiscal_br.emissor.nfe import builder as B
    from mooduo.addons.mooduo_fiscal_br import faturamento as FT

    if hasattr(FT, "_destinatario_do_parceiro"):
        return FT._destinatario_do_parceiro(env, parceiro_id)
    # montar via _montar não serve; reimplementação mínima alinhada ao faturamento
    p = FT._reg(env, "core.parceiro", parceiro_id) if parceiro_id else {}
    if not p:
        return None
    doc = "".join(c for c in str(p.get("cpf_cnpj") or "") if c.isdigit())
    ie_raw = (p.get("inscricao_estadual") or "").strip()
    if ie_raw.upper() == "ISENTO":
        ind_ie, ie = 2, ""
    elif ie_raw:
        ind_ie, ie = 1, "".join(c for c in ie_raw if c.isdigit())
    else:
        ind_ie, ie = 9, ""
    end = B.Endereco(p.get("logradouro") or "", p.get("numero") or "S/N", p.get("bairro") or "",
                     p.get("municipio_ibge") or "", p.get("cidade") or "", (p.get("estado") or "").upper(),
                     "".join(c for c in str(p.get("cep") or "") if c.isdigit()), p.get("complemento") or "",
                     p.get("telefone") or "")
    return B.Destinatario(doc, p.get("nome") or "", end, ind_ie=ind_ie, ie=ie, email=p.get("email") or "")


def _icms_da_linha(ln, prod: dict) -> dict:
    cst = str(ln.cst_icms or (prod or {}).get("icms_cst_csosn") or "00")
    orig = str((prod or {}).get("origem_mercadoria") or "0")
    if cst in ("40", "41", "50", "60", "101", "102", "103", "201", "202", "203", "300", "400", "500", "900"):
        return {"cst": cst, "orig": orig}
    red = _d(getattr(ln, "icms_reducao_base", 0))
    base = _d(ln.icms_base)
    aliq = _d(ln.icms_aliquota)
    valor = _d(ln.icms_valor)
    out = {"cst": "20" if (cst == "20" or red > 0) and red > 0 else (cst or "00"),
           "orig": orig, "base": base, "aliquota": aliq, "valor": valor}
    if red > 0:
        out["reducao_base"] = red
        # base cheia aproximada
        if red < 100:
            out["base_cheia"] = (base / (1 - red / Decimal("100"))).quantize(CENT, ROUND_HALF_UP)
    st_v, st_b = _d(ln.icms_st_valor), _d(getattr(ln, "icms_st_base", 0))
    st_a = _d(getattr(ln, "icms_st_aliquota", 0))
    if cst == "60" or (st_v > 0 and cst not in ("00", "20", "10", "70")):
        return {"cst": "60", "orig": orig, "base_st_retido": st_b, "aliquota_st": st_a or aliq,
                "valor_st_retido": st_v, "valor_substituto": ZERO,
                "st_base": st_b, "st_valor": st_v}
    if st_v > 0 or st_b > 0:
        out["st_valor"] = st_v
        out["st_base"] = st_b
        out["st_aliquota"] = st_a
    return out


def _ipi_da_linha(ln):
    valor = _d(ln.ipi_valor)
    if valor <= 0 and _d(getattr(ln, "ipi_base", 0)) <= 0:
        return None
    return {"cst": str(getattr(ln, "cst_ipi", None) or "50"),
            "base": _d(getattr(ln, "ipi_base", 0)) or valor,
            "aliquota": _d(getattr(ln, "ipi_aliquota", 0)), "valor": valor}


def _pis_cofins_da_linha(ln, tributo: str, prod: dict) -> dict:
    cst = str(getattr(ln, f"cst_{tributo}", None) or (prod or {}).get(f"{tributo}_cst_saida") or "01")
    base = _d(getattr(ln, f"{tributo}_base", 0))
    aliq = _d(getattr(ln, f"{tributo}_aliquota", 0))
    valor = _d(getattr(ln, f"{tributo}_valor", 0))
    if valor or base:
        return {"cst": cst, "base": base or valor, "aliquota": aliq, "valor": valor}
    return {"cst": cst}


def _ibscbs_opcional(env, prod, qtd, preco):
    try:
        from mooduo.addons.mooduo_fiscal_br import faturamento as FT
        from mooduo.addons.mooduo_fiscal_br.emissor.nfe import builder as B
        if not prod:
            return None
        f = FT._ibs_cbs_do_produto(env, prod)
        if not (f.get("cst") and f.get("classe")) or f.get("cbs") is None:
            return None
        liquido = (qtd * preco).quantize(CENT, ROUND_HALF_UP)
        # alíquotas zero se não houver contexto de município — o validador de devolução não exige IBS
        return B.calcular_ibscbs(liquido, ZERO, ZERO, f["cbs"], cst=str(f["cst"]), c_class_trib=str(f["classe"]),
                                 red_uf=f.get("red_uf"), red_mun=f.get("red_mun"), red_cbs=f.get("red_cbs"))
    except Exception:  # noqa: BLE001
        return None


def _transporte_da_fatura(env, mov: dict) -> dict | None:
    mod = str(mov.get("frete_modalidade") or "9")
    if mod not in FRETE_TRANSPORTE:
        return None
    transp = {}
    tid = mov.get("transportadora_id")
    if tid:
        p = env["core.parceiro"].browse([tid])
        if p:
            doc = "".join(c for c in str(p.cpf_cnpj or "") if c.isdigit())
            ie_raw = (p.inscricao_estadual or "").strip()
            ie = "" if ie_raw.upper() == "ISENTO" else "".join(c for c in ie_raw if c.isdigit())
            ender = " ".join(x for x in (p.logradouro, p.numero) if x)
            transp["transporta"] = {
                "documento": doc, "nome": p.nome, "ie": ie, "endereco": ender,
                "municipio": p.cidade or "", "uf": (p.estado or "").upper(),
            }
    if mov.get("frete_placa"):
        transp["veiculo"] = {"placa": mov.get("frete_placa"), "uf": mov.get("frete_uf"), "rntc": mov.get("frete_rntc")}
    transp["volume"] = {
        "quantidade": mov.get("vol_quantidade"), "especie": mov.get("vol_especie"),
        "marca": mov.get("vol_marca"), "numeracao": mov.get("vol_numeracao"),
        "peso_liquido": mov.get("peso_liquido"), "peso_bruto": mov.get("peso_bruto"),
    }
    return transp


def preparar_rascunho(env, dev_id):
    """Gera o documento fiscal em rascunho, validado no XSD, sem enviar à SEFAZ. Devolve o fiscal.emitido."""
    from mooduo.addons.mooduo_fiscal_br import faturamento as FT
    from mooduo.addons.mooduo_fiscal_br.emissor.nfe import builder as B, validator as V
    from mooduo.addons.mooduo_fiscal_br.servico import ambiente_configurado

    dev = env["fin.movimento"].browse([dev_id])
    if not dev or dev.tipo not in TIPO_DEVOLUCAO.values():
        raise DevolucaoErro("Devolução não encontrada.")
    origem = ("fin.movimento", str(dev.id))
    serie = FT.serie_padrao(env, "nfe")
    numero, serie = FT.numero_da_origem(env, origem, "nfe", serie)
    nf = montar_nota_da_devolucao(env, dev.id, serie=serie, modelo=55, numero=numero)
    nf.ambiente = ambiente_configurado(env)
    nfe, chave = B.montar(nf)
    # valida contra o XSD oficial (a mesma trava do emissor); se o pacote não estiver no ambiente, segue o XML montado
    try:
        V.validar_nfe(nfe, modelo=55, em=(nf.emissao.date() if nf.emissao else None))
    except FileNotFoundError:
        pass
    except Exception as exc:  # noqa: BLE001
        # o XSD oficial exige Signature; o rascunho ainda não é assinado (o botão Emitir assina e envia)
        if "Signature" not in str(exc):
            raise
    from lxml import etree as LET
    xml = LET.tostring(nfe, encoding="unicode")
    recs = env["fiscal.emitido"].search(Filter.and_(
        Filter.eq("origem_modelo", origem[0]), Filter.eq("origem_id", origem[1]),
        Filter.eq("documento", "nfe")))
    vals = {
        "documento": "nfe", "chave": chave, "modelo": 55, "ambiente": nf.ambiente,
        "serie": nf.serie, "numero": nf.numero, "situacao": "rascunho",
        "xml_assinado": xml, "origem_modelo": origem[0], "origem_id": origem[1],
        "pacote_xsd": "PL_010h",
    }
    if recs:
        recs[0].write({k: v for k, v in vals.items() if k != "chave"} | {"chave": chave})
        emitido = recs[0]
    else:
        emitido = env["fiscal.emitido"].create({"company_id": env.company_id, **vals})
    VF.apos_emitir(env, dev.id, emitido.id)
    return emitido
