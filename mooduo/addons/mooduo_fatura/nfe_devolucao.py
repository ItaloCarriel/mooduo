"""NF-e de devolução: tributação da origem, infCpl, frete (modFrete) e rascunho validado, pronto para emitir."""
from __future__ import annotations

import datetime as dt
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from mooduo.orm import Filter

from .devolucao import DevolucaoErro, NATUREZA, TIPO_DEVOLUCAO, _d, chave_da_original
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
        return _frete_sem_transporte(f)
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


def _frete_sem_transporte(f: dict) -> dict:
    """Fora de 0/3 os dados de transporte são opcionais: o que vier vazio da tela ('') vira None e o
    número vira número (o banco recusa '' em coluna numeric/integer/uuid)."""
    for k in ("transportadora_id", "frete_veiculo_id", "frete_placa", "frete_uf", "frete_rntc",
              "vol_especie", "vol_marca", "vol_numeracao"):
        if k in f:
            v = f[k]
            f[k] = (v.strip() or None) if isinstance(v, str) else v
    if "vol_quantidade" in f:
        try:
            q = int(Decimal(str(f["vol_quantidade"]).strip().replace(",", "."))) if str(f["vol_quantidade"] or "").strip() else None
        except (InvalidOperation, ValueError):
            q = None
        f["vol_quantidade"] = q if q and q > 0 else None
    for k in ("peso_liquido", "peso_bruto"):
        if k in f:
            v = f[k]
            if v is None or str(v).strip() == "":
                f[k] = None
                continue
            d = _d(str(v).strip().replace(",", "."))
            f[k] = d.quantize(MIL, ROUND_HALF_UP) if d > 0 else None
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



def _ibscbs_da_linha(env, ln, qtd, preco):
    """Grupo IBSCBS do item da devolução, a partir do que foi informado na tela ou no produto."""
    from .origem_manual import calcular_ibscbs_item
    q0 = getattr(ln, "origem_qtd", None) or qtd
    origem = {
        "origem_ibs_cbs_cst": getattr(ln, "ibs_cbs_cst", None) or getattr(ln, "origem_ibs_cbs_cst", None),
        "origem_ibs_cbs_classe": getattr(ln, "ibs_cbs_classe", None) or getattr(ln, "origem_ibs_cbs_classe", None),
        "origem_ibs_base": getattr(ln, "ibs_base", None) or getattr(ln, "origem_ibs_base", None),
        "origem_ibs_uf_aliquota": getattr(ln, "ibs_uf_aliquota", None) or getattr(ln, "origem_ibs_uf_aliquota", None),
        "origem_ibs_mun_aliquota": getattr(ln, "ibs_mun_aliquota", None) or getattr(ln, "origem_ibs_mun_aliquota", None),
        "origem_cbs_aliquota": getattr(ln, "cbs_aliquota", None) or getattr(ln, "origem_cbs_aliquota", None),
        "origem_ibs_uf_reducao": getattr(ln, "ibs_uf_reducao", None) or getattr(ln, "origem_ibs_uf_reducao", None),
        "origem_ibs_mun_reducao": getattr(ln, "ibs_mun_reducao", None) or getattr(ln, "origem_ibs_mun_reducao", None),
        "origem_cbs_reducao": getattr(ln, "cbs_reducao", None) or getattr(ln, "origem_cbs_reducao", None),
        "origem_cbs_diferimento": getattr(ln, "cbs_diferimento", None) or getattr(ln, "origem_cbs_diferimento", None),
    }
    if not any(origem.values()):
        return None
    calc = calcular_ibscbs_item(origem, qtd, q0, _d(qtd) * _d(preco))
    return calc.get("ibscbs")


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
        ncm = (ln.ncm or "") or ""
        if not ncm and prod:
            from .origem_manual import ncm_do_produto
            ncm = ncm_do_produto(env, ln.produto_id) or (
                FT._reg(env, "fiscal.ncm", prod.get("ncm_id")).get("codigo") if prod.get("ncm_id") else "") or ""
        cfop = str(ln.cfop or "")
        if not cfop:
            from .devolucao import cfop_devolucao, _e_st, _uf
            fatura = env["fin.movimento"].browse([mov.get("devolucao_de_id")]) if mov.get("devolucao_de_id") else None
            emp, par = _uf(env, mov.get("parceiro_id"))
            mesma = not emp or not par or emp == par
            cfop = str(cfop_devolucao(modo, mesma, _e_st(modo, ln) if fatura else False, None, env) or "")
        if not ncm or not cfop:
            raise DadoFiscalAusente(
                f"O item {nome} precisa de NCM e CFOP. Informe-os na tela de emissão "
                "(não é obrigatório ter a NF-e de origem vinculada).")
        qtd, preco = _d(ln.quantidade), _d(ln.preco_unitario)
        itens.append(B.Item(
            codigo=str((prod or {}).get("sku") or (prod or {}).get("codigo_interno") or ln.produto_id or "ITEM"),
            descricao=nome, ncm="".join(c for c in ncm if c.isdigit()), cfop=cfop,
            unidade=((prod or {}).get("uom") or "UN").upper()[:6], quantidade=qtd, valor_unitario=preco,
            cest="".join(c for c in str(ln.cest or "") if c.isdigit()),
            ean="".join(c for c in str((prod or {}).get("gtin") or "") if c.isdigit()) or "SEM GTIN",
            desconto=ZERO,
            icms=_icms_da_linha(ln, prod, int(emit.crt), modo),
            pis=_pis_cofins_da_linha(ln, "pis", prod, int(emit.crt)),
            cofins=_pis_cofins_da_linha(ln, "cofins", prod, int(emit.crt)),
            ipi=_ipi_da_linha(ln),
            ibscbs=_ibscbs_da_linha(env, ln, qtd, preco) or _ibscbs_opcional(env, prod, qtd, preco),
        ))

    from .origem_manual import refs_para_nfe
    refs = refs_para_nfe(mov, linhas)
    chaves = refs["chaves"]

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
        docs_referenciados=refs.get("refnf") or [],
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


def _icms_da_linha(ln, prod: dict, crt: int = 3, modo: str = "venda") -> dict:
    """ICMS do item da NF-e de devolução, na família do EMITENTE (CST no CRT 3, CSOSN nos CRT 1/2/4).

    O CST/CSOSN copiado da nota de origem pode ser do outro regime (ex.: devolução de compra de fornecedor do
    regime normal, CST 00/10/60): quem converte é o ``builder.icms_do_regime`` com a tabela central
    ``mooduo_catalogo/cst_csosn.py`` (rejeição 590). Exceção pedida pelo fiscal: devolução de COMPRA emitida por
    empresa do Simples com ICMS na nota de origem sai com CSOSN 900 e a base, a alíquota e o ICMS (e a ST)
    proporcionais da origem, para o fornecedor estornar o crédito. Devolução de venda segue só a conversão.
    """
    from mooduo.addons.mooduo_catalogo.cst_csosn import grupo_regime, normalizar

    cst = normalizar(ln.cst_icms or (prod or {}).get("icms_cst_csosn") or "00") or "00"
    orig = str((prod or {}).get("origem_mercadoria") or "0")
    if grupo_regime(crt) == "simples" and modo == "compra" and cst not in ("60", "61", "500"):
        base, valor = _d(ln.icms_base), _d(ln.icms_valor)
        st_v, st_b = _d(ln.icms_st_valor), _d(getattr(ln, "icms_st_base", 0))
        if valor > 0 or st_v > 0:
            out = {"cst": "900", "orig": orig}
            if valor > 0 or base > 0:
                out.update({"base": base, "aliquota": _d(ln.icms_aliquota), "valor": valor})
                red = _d(getattr(ln, "icms_reducao_base", 0))
                if red > 0:
                    out["reducao_base"] = red
            if st_v > 0 or st_b > 0:
                out.update({"st_base": st_b, "st_valor": st_v, "st_aliquota": _d(getattr(ln, "icms_st_aliquota", 0))})
                mva = _d(getattr(ln, "icms_mva", 0) or getattr(ln, "origem_mva", 0))
                if mva > 0:
                    out["p_mva_st"] = mva
                red_st = _d(getattr(ln, "icms_st_reducao", 0) or getattr(ln, "origem_pred_bc_st", 0))
                if red_st > 0:
                    out["reducao_base_st"] = red_st
                mod_st = getattr(ln, "icms_mod_bc_st", None) or getattr(ln, "origem_mod_bc_st", None)
                if mod_st:
                    out["mod_bc_st"] = str(mod_st)
            mod_bc = getattr(ln, "icms_mod_bc", None) or getattr(ln, "origem_mod_bc", None)
            if mod_bc:
                out["mod_bc"] = str(mod_bc)
            return out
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
    return {"cst": str(getattr(ln, "ipi_cst", None) or getattr(ln, "origem_ipi_cst", None) or getattr(ln, "cst_ipi", None) or "50"),
            "enq": str(getattr(ln, "ipi_cenq", None) or getattr(ln, "origem_ipi_cenq", None) or "999"),
            "base": _d(getattr(ln, "ipi_base", 0)) or valor,
            "aliquota": _d(getattr(ln, "ipi_aliquota", 0)), "valor": valor}


def _pis_cofins_da_linha(ln, tributo: str, prod: dict, crt: int = 3) -> dict:
    """PIS/COFINS do item. Emitente do Simples (CRT 1/2/4) não destaca PIS/COFINS na devolução (aprovado pelo Italo,
    t63u): CST 49 (outras operações de saída), grupo PISOutr/COFINSOutr com vBC, alíquota e valor zerados."""
    from mooduo.addons.mooduo_catalogo.cst_csosn import grupo_regime

    if grupo_regime(crt) == "simples":
        return {"cst": "49", "base": ZERO, "aliquota": ZERO, "valor": ZERO}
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
    from mooduo.addons.mooduo_fiscal_br.emissor.nucleo.matriz import momento_transmissao, pacote_vigente
    from mooduo.addons.mooduo_fiscal_br.servico import ambiente_configurado

    dev = env["fin.movimento"].browse([dev_id])
    if not dev or dev.tipo not in TIPO_DEVOLUCAO.values():
        raise DevolucaoErro("Devolução não encontrada.")
    origem = ("fin.movimento", str(dev.id))
    serie = FT.serie_padrao(env, "nfe")
    numero, serie = FT.numero_da_origem(env, origem, "nfe", serie)
    nf = montar_nota_da_devolucao(env, dev.id, serie=serie, modelo=55, numero=numero)
    # Ajuste SINIEF 32/25 cl. 3ª §9º: a devolução de compra (tpNF=1) não pode referenciar NFC-e nem usar 5929/6929;
    # a devolução de venda (tpNF=0) que referencia a NFC-e do cliente segue normal
    from mooduo.addons.mooduo_fiscal_br.sinief_32_25 import exigir_permitida
    exigir_permitida(nf, momento_transmissao(env))
    nf.ambiente = ambiente_configurado(env)
    nfe, chave = B.montar(nf)
    # pacote da matriz no momento de agora, no fuso da empresa (não o dhEmi), nunca um nome fixo. É rascunho: na
    # emissão o transmissor valida e regrava o pacote vigente no momento da TRANSMISSÃO.
    pacote = pacote_vigente("nfe", momento_transmissao(env)).id
    # valida contra o XSD oficial (a mesma trava do emissor); se o pacote não estiver no ambiente, segue o XML montado
    try:
        V.validar_nfe(nfe, modelo=55, pacote=pacote)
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
        "pacote_xsd": pacote,
    }
    # Nao sobrescreve autorizada/rejeitada/cancelada: reusa so rascunho/assinada (o vinculado, se houver).
    reutilizaveis = ("rascunho", "assinada")
    prefer_id = getattr(dev, "emitido_id", None)
    rec = None
    if prefer_id:
        rec = next((r for r in recs if r.id == prefer_id and r.situacao in reutilizaveis), None)
    if rec is None:
        rec = next((r for r in recs if r.situacao in reutilizaveis), None)
    if rec:
        rec.write({k: v for k, v in vals.items() if k != "chave"} | {"chave": chave})
        emitido = rec
    else:
        emitido = env["fiscal.emitido"].create({"company_id": env.company_id, **vals})
    VF.apos_emitir(env, dev.id, emitido.id)
    return emitido

def _pis_cofins_exibido(ln, tributo: str, crt: int) -> dict:
    """O mesmo PIS/COFINS que vai no XML, com valores preenchidos para a tela."""
    g = _pis_cofins_da_linha(ln, tributo, {}, crt)
    return {"cst": g["cst"], "base": g.get("base", getattr(ln, f"{tributo}_base", 0)),
            "aliquota": g.get("aliquota", getattr(ln, f"{tributo}_aliquota", 0)),
            "valor": g.get("valor", getattr(ln, f"{tributo}_valor", 0))}


def _cst_final(ln, prod: dict, crt: int, modo: str) -> str:
    """CST/CSOSN que sai no XML: o mesmo caminho da montagem (regra da devolução + tabela central por CRT)."""
    from mooduo.addons.mooduo_fiscal_br.emissor.nfe import builder as B

    try:
        return B.icms_do_regime(_icms_da_linha(ln, prod, crt, modo), crt)["cst"]
    except ValueError:
        return str(ln.cst_icms or "")


def _fmt_data(v) -> str:
    if v is None or v == "":
        return ""
    if hasattr(v, "strftime"):
        return v.strftime("%d/%m/%Y")
    s = str(v)
    if len(s) >= 10 and s[4] == "-":
        return f"{s[8:10]}/{s[5:7]}/{s[0:4]}"
    return s


def _fmt_qtd(v) -> str:
    q = _d(v)
    t = f"{q:.4f}".rstrip("0").rstrip(".")
    return t.replace(".", ",") or "0"


def _fmt_brl(v) -> str:
    q = _d(v).quantize(CENT, ROUND_HALF_UP)
    sinal, txt = ("-", f"{abs(q):.2f}") if q < 0 else ("", f"{q:.2f}")
    inteiro, frac = txt.split(".")
    grupos = []
    while inteiro:
        grupos.append(inteiro[-3:])
        inteiro = inteiro[:-3]
    return f"{sinal}R$ {'.'.join(reversed(grupos))},{frac}"


def _fmt_aliq(v) -> str:
    q = _d(v)
    if q == 0:
        return "—"
    t = f"{q:.4f}".rstrip("0").rstrip(".")
    return t.replace(".", ",") + " %"


def _imposto_entrada(item, grupo: str, campo: str):
    dados = getattr(item, "impostos", None) or {}
    if not isinstance(dados, dict):
        return None
    g = dados.get(grupo) or {}
    v = g.get(campo)
    if v in (None, ""):
        return None
    return v


def quadro_itens_da_devolucao(env, dev_id) -> list[dict]:
    """Para a tela de emissão: cada produto com os dados da nota de origem (somente leitura) ao lado da devolução."""
    from .devolucao import _devolvido, TIPO_DEVOLUCAO

    dev = env["fin.movimento"].browse([dev_id])
    if not dev or dev.tipo not in TIPO_DEVOLUCAO.values():
        return []
    original = env["fin.movimento"].browse([dev.devolucao_de_id]) if dev.devolucao_de_id else None
    ja = _devolvido(env, dev.devolucao_de_id) if dev.devolucao_de_id else {}
    nota = None
    if "entrada.nota" in env:
        nid = getattr(dev, "entrada_nota_id", None) or (getattr(original, "entrada_nota_id", None) if original else None)
        if nid:
            nota = env["entrada.nota"].browse([nid])
        if not nota and original:
            achadas = env["entrada.nota"].search(Filter.eq("movimento_id", original.id), limit=1)
            nota = next(iter(achadas), None)
        if not nota and dev.chave_referenciada:
            achadas = env["entrada.nota"].search(Filter.eq("chave", dev.chave_referenciada), limit=1)
            nota = next(iter(achadas), None)
    itens_entrada = {}
    if nota and "entrada.item" in env:
        for it in env["entrada.item"].search(Filter.eq("nota_id", nota.id), order="n, id", limit=500):
            if it.produto_id:
                itens_entrada.setdefault(it.produto_id, it)
    quadro = []
    linhas = [ln for ln in env["fin.movimento_linha"].search(
        Filter.eq("movimento_id", dev.id), order="sequencia, id", limit=5000)
        if (ln.tipo_linha or "") == "produto"]
    crt = None
    try:
        from mooduo.addons.mooduo_fiscal_br.servico import emitente_da_empresa
        emit = emitente_da_empresa(env)
        crt = int(getattr(emit, "crt", 3) or 3)
    except Exception:  # noqa: BLE001
        crt = None
    for ln in linhas:
        orig = env["fin.movimento_linha"].browse([ln.linha_origem_id]) if ln.linha_origem_id else None
        ent = None
        if getattr(ln, "entrada_item_id", None) and "entrada.item" in env:
            ent = env["entrada.item"].browse([ln.entrada_item_id])
        if not ent and ln.produto_id:
            ent = itens_entrada.get(ln.produto_id)
        q_orig = _d(orig.quantidade) if orig else _d(getattr(ent, "qtd_comprada", 0) if ent else 0)
        q_ja, _val = ja.get(ln.linha_origem_id, (ZERO, ZERO)) if ln.linha_origem_id else (ZERO, ZERO)

        def _o(campo, grupo=None, chave=None):
            if orig is not None:
                v = getattr(orig, campo, None)
                if campo.startswith("cst") and v not in (None, ""):
                    return v
                if v not in (None, "") and _d(v) != 0:
                    return v
            if ent is not None and grupo:
                return _imposto_entrada(ent, grupo, chave or "")
            return getattr(orig, campo, None) if orig is not None else None

        cfop_orig = ((orig.cfop if orig and orig.cfop else None)
                     or (getattr(ent, "cfop_entrada", None) if ent else None)
                     or (getattr(ent, "cfop_xml", None) if ent else None))
        cst_orig = (orig.cst_icms if orig and orig.cst_icms else None) or _imposto_entrada(ent, "icms", "cst")
        chave = getattr(ln, "origem_chave", None) or (nota.chave if nota else None) or dev.chave_referenciada
        serie = getattr(ln, "origem_serie", None) or (str(nota.serie) if nota and nota.serie is not None else None)
        numero = getattr(ln, "origem_numero", None) or (str(nota.numero) if nota and nota.numero is not None else None)
        emissao = getattr(ln, "origem_emissao", None) or (nota.emissao if nota else None)
        item_n = getattr(ent, "n", None) if ent else None
        pu_orig = orig.preco_unitario if orig is not None else (getattr(ent, "valor_unitario", None) if ent else None)
        cst_dev = ln.cst_icms
        if crt:
            cst_dev = _cst_final(ln, {}, crt, "compra" if dev.tipo == "devolucao_compra" else "venda")
        pis_dev, cofins_dev = (_pis_cofins_exibido(ln, t, crt or 3) for t in ("pis", "cofins"))
        total_dev = ln.total if _d(getattr(ln, "total", 0)) else _d(ln.quantidade) * _d(ln.preco_unitario)
        quadro.append({
            "dev": {
                "nome": ln.nome or "",
                "codigo": ln.codigo or "",
                "ncm": ln.ncm or (getattr(ent, "ncm", None) if ent else "") or "",
                "cfop": ln.cfop or "",
                "unidade": (getattr(ent, "unidade", None) if ent else "") or "",
                "quantidade": ln.quantidade,
                "quantidade_fmt": _fmt_qtd(ln.quantidade),
                "valor_unitario_fmt": _fmt_brl(ln.preco_unitario),
                "total_fmt": _fmt_brl(total_dev),
                "cst": cst_dev or "",
                "icms_base_fmt": _fmt_brl(ln.icms_base),
                "icms_aliquota_fmt": _fmt_aliq(ln.icms_aliquota),
                "icms_valor_fmt": _fmt_brl(ln.icms_valor),
                "icms_st_base_fmt": _fmt_brl(getattr(ln, "icms_st_base", 0)),
                "icms_st_valor_fmt": _fmt_brl(ln.icms_st_valor),
                "ipi_base_fmt": _fmt_brl(getattr(ln, "ipi_base", 0)),
                "ipi_valor_fmt": _fmt_brl(ln.ipi_valor),
                "pis_cst": pis_dev["cst"],
                "pis_base_fmt": _fmt_brl(pis_dev["base"]),
                "pis_aliquota_fmt": _fmt_aliq(pis_dev["aliquota"]),
                "pis_valor_fmt": _fmt_brl(pis_dev["valor"]),
                "cofins_cst": cofins_dev["cst"],
                "cofins_base_fmt": _fmt_brl(cofins_dev["base"]),
                "cofins_aliquota_fmt": _fmt_aliq(cofins_dev["aliquota"]),
                "cofins_valor_fmt": _fmt_brl(cofins_dev["valor"]),
            },
            "origem": {
                "chave": chave or "",
                "serie": serie or "",
                "numero": numero or "",
                "emissao_fmt": _fmt_data(emissao),
                "item_n": item_n if item_n is not None else "",
                "qtd_original_fmt": _fmt_qtd(q_orig) if q_orig else "—",
                "qtd_devolvida_fmt": _fmt_qtd(q_ja),
                "valor_unitario_fmt": _fmt_brl(pu_orig) if pu_orig is not None else "—",
                "cfop": cfop_orig or "",
                "cst": cst_orig or "",
                "icms_base_fmt": _fmt_brl(_o("icms_base", "icms", "base")),
                "icms_aliquota_fmt": _fmt_aliq(_o("icms_aliquota", "icms", "aliquota")),
                "icms_valor_fmt": _fmt_brl(_o("icms_valor", "icms", "valor")),
                "icms_st_base_fmt": _fmt_brl(_o("icms_st_base", "icms", "st_base")),
                "icms_st_valor_fmt": _fmt_brl(_o("icms_st_valor", "icms", "st_valor")),
                "ipi_base_fmt": _fmt_brl(_o("ipi_base", "ipi", "base")),
                "ipi_valor_fmt": _fmt_brl(_o("ipi_valor", "ipi", "valor")),
                "pis_base_fmt": _fmt_brl(_o("pis_base", "pis", "base")),
                "pis_aliquota_fmt": _fmt_aliq(_o("pis_aliquota", "pis", "aliquota")),
                "pis_valor_fmt": _fmt_brl(_o("pis_valor", "pis", "valor")),
                "cofins_base_fmt": _fmt_brl(_o("cofins_base", "cofins", "base")),
                "cofins_aliquota_fmt": _fmt_aliq(_o("cofins_aliquota", "cofins", "aliquota")),
                "cofins_valor_fmt": _fmt_brl(_o("cofins_valor", "cofins", "valor")),
            },
        })
    return quadro


def chave_nfe_valida(chave: str) -> bool:
    """True se a chave tem 44 dígitos e o dígito verificador (módulo 11) confere."""
    c = "".join(ch for ch in str(chave or "") if ch.isdigit())
    if len(c) != 44:
        return False
    from mooduo.addons.mooduo_fiscal_br.emissor.nfe.builder import digito_verificador
    return int(c[-1]) == int(digito_verificador(c[:-1]))


def tp_amb_da_chave_origem(env, chave: str) -> int | None:
    """tpAmb do XML de entrada importado com essa chave, se houver."""
    import re
    if not chave or "entrada.nota" not in env:
        return None
    notas = env["entrada.nota"].search(Filter.eq("chave", chave), limit=1)
    nota = next(iter(notas), None)
    xml = getattr(nota, "xml", None) if nota else None
    if not xml:
        return None
    m = re.search(r"<tpAmb>([12])</tpAmb>", xml)
    return int(m.group(1)) if m else None


def aviso_refnfe_de_ambientes(ambiente_emissao, origem_tpamb, chave, *, chave_ok=True) -> dict | None:
    """Aviso de tela (sem opção de desligar a validação da SEFAZ) quando os ambientes não batem."""
    chave = "".join(ch for ch in str(chave or "") if ch.isdigit())
    if not chave:
        return None
    if not chave_ok:
        return {
            "codigo": "chave",
            "chave": chave,
            "origem_tpamb": origem_tpamb,
            "emissao_tpamb": ambiente_emissao,
            "titulo": "Chave de acesso referenciada inválida",
            "texto": (
                f"A chave de acesso referenciada {chave} não confere o dígito verificador. "
                "Corrija a chave da nota de origem antes de emitir."
            ),
        }
    if origem_tpamb is None and ambiente_emissao == 2:
        return {
            "codigo": "267",
            "chave": chave,
            "origem_tpamb": origem_tpamb,
            "emissao_tpamb": 2,
            "titulo": "Homologação pode rejeitar a chave referenciada (267)",
            "texto": (
                f"Esta emissão está em homologação (tpAmb=2) e referencia a NF-e {chave}. "
                "A SEFAZ de homologação não conhece chaves de NF-e de produção e tende a rejeitar "
                "com o código 267 (Chave de Acesso referenciada inexistente). Isso é esperado em teste; "
                "em produção, a mesma chave deve ser aceita. Não há como desligar essa validação da SEFAZ."
            ),
        }
    if origem_tpamb is None or ambiente_emissao == origem_tpamb:
        return None
    if ambiente_emissao == 2 and origem_tpamb == 1:
        return {
            "codigo": "267",
            "chave": chave,
            "origem_tpamb": 1,
            "emissao_tpamb": 2,
            "titulo": "A SEFAZ de homologação não conhece esta chave de produção",
            "texto": (
                f"A chave de acesso referenciada {chave} pertence a uma NF-e de produção (tpAmb=1), "
                "conferida no XML de entrada (dígito verificador ok). Esta emissão está em homologação "
                "(tpAmb=2). A SEFAZ de homologação não possui essa chave e rejeita com o código 267 "
                "(Chave de Acesso referenciada inexistente). Isso é esperado em teste. Em produção, "
                "a mesma chave deve ser aceita. Não há como desligar essa validação da SEFAZ."
            ),
        }
    if ambiente_emissao == 1 and origem_tpamb == 2:
        return {
            "codigo": "267",
            "chave": chave,
            "origem_tpamb": 2,
            "emissao_tpamb": 1,
            "titulo": "A chave referenciada é de homologação, mas a emissão é em produção",
            "texto": (
                f"A chave de acesso referenciada {chave} veio de uma NF-e de homologação (tpAmb=2), "
                "mas esta emissão está em produção (tpAmb=1). A SEFAZ de produção não conhece essa chave "
                "e tende a rejeitar com o código 267. Corrija a origem ou emita em homologação."
            ),
        }
    return None


def aviso_refnfe_ambiente(env, dev_id, ambiente_emissao: int | None = None) -> dict | None:
    """Monta o aviso 267 (ou de chave inválida) para a tela de emissão da NF-e de devolução."""
    from mooduo.addons.mooduo_fiscal_br.servico import ambiente_configurado
    from mooduo.config import ambiente_fiscal_travado

    dev = env["fin.movimento"].browse([dev_id])
    if not dev or dev.tipo not in TIPO_DEVOLUCAO.values():
        return None
    chave = (getattr(dev, "chave_referenciada", None) or "").strip()
    if not chave:
        chave = (chave_da_original(env, dev) or "").strip()
    if not chave:
        return None
    amb = ambiente_emissao if ambiente_emissao in (1, 2) else ambiente_configurado(env)
    if amb == 1 and ambiente_fiscal_travado():
        amb = 2
    return aviso_refnfe_de_ambientes(amb, tp_amb_da_chave_origem(env, chave), chave,
                                     chave_ok=chave_nfe_valida(chave))


def totais_da_nota(nf) -> dict:
    """Totais no mesmo critério do XML (ICMSTot): vBC, vICMS, vBCST, vST, vIPI, vPIS, vCOFINS, vProd, vNF."""
    total = {k: ZERO for k in (
        "vProd", "vFrete", "vSeg", "vDesc", "vOutro", "vBC", "vICMS",
        "vBCST", "vST", "vIPI", "vPIS", "vCOFINS", "vNF")}
    for it in (getattr(nf, "itens", None) or []):
        vprod = getattr(it, "valor_produto", None)
        if vprod is None:
            vprod = _d(getattr(it, "quantidade", 0)) * _d(getattr(it, "valor_unitario", 0))
        total["vProd"] += _d(vprod)
        total["vFrete"] += _d(getattr(it, "frete", 0))
        total["vSeg"] += _d(getattr(it, "seguro", 0))
        total["vDesc"] += _d(getattr(it, "desconto", 0))
        total["vOutro"] += _d(getattr(it, "outras", 0))
        ic = getattr(it, "icms", None) or {}
        cst = str(ic.get("cst") or ic.get("csosn") or "")
        if cst in ("00", "20", "90") or (cst == "900" and ic.get("base") is not None):
            total["vBC"] += _d(ic.get("base") or 0)
            total["vICMS"] += _d(ic.get("valor") or 0)
        elif cst and cst not in ("40", "41", "50", "400"):
            if ic.get("base") is not None:
                total["vBC"] += _d(ic.get("base") or 0)
            if ic.get("valor") is not None:
                total["vICMS"] += _d(ic.get("valor") or 0)
        total["vBCST"] += _d(ic.get("st_base") or ic.get("base_st_retido") or 0)
        total["vST"] += _d(ic.get("st_valor") or ic.get("valor_st_retido") or 0)
        ipi = getattr(it, "ipi", None) or {}
        total["vIPI"] += _d(ipi.get("valor") or 0)
        pis = getattr(it, "pis", None) or {}
        cofins = getattr(it, "cofins", None) or {}
        total["vPIS"] += _d(pis.get("valor") or 0)
        total["vCOFINS"] += _d(cofins.get("valor") or 0)
    total["vNF"] = total["vProd"] + total["vFrete"] + total["vSeg"] + total["vOutro"] - total["vDesc"]
    return {**total, "fmt": {k: _fmt_brl(v) for k, v in total.items()}}


ROTULO_MOD_FRETE = {
    "0": "0 · Por conta do remetente (CIF)",
    "1": "1 · Por conta do destinatário (FOB)",
    "2": "2 · Por conta de terceiros",
    "3": "3 · Transporte próprio do remetente",
    "4": "4 · Transporte próprio do destinatário",
    "9": "9 · Sem frete",
}


def dados_frete_exibicao(env, dev_id) -> dict:
    """Dados de transporte já gravados na devolução, para a aba Transporte (somente leitura)."""
    dev = env["fin.movimento"].browse([dev_id])
    if not dev:
        return {"modalidade": "9", "rotulo": ROTULO_MOD_FRETE["9"], "exige_transporte": False}
    mod = str(getattr(dev, "frete_modalidade", None) or "9")
    nome_transp = ""
    tid = getattr(dev, "transportadora_id", None)
    if tid and "core.parceiro" in env:
        p = env["core.parceiro"].browse([tid])
        if p:
            nome_transp = p.nome or ""

    def _v(campo):
        v = getattr(dev, campo, None)
        return "" if v is None else v

    return {
        "modalidade": mod,
        "rotulo": ROTULO_MOD_FRETE.get(mod, mod),
        "exige_transporte": mod in FRETE_TRANSPORTE,
        "transportadora": nome_transp,
        "placa": _v("frete_placa"),
        "uf": _v("frete_uf"),
        "rntc": _v("frete_rntc"),
        "vol_quantidade": _v("vol_quantidade"),
        "vol_especie": _v("vol_especie"),
        "vol_marca": _v("vol_marca"),
        "vol_numeracao": _v("vol_numeracao"),
        "peso_liquido": _v("peso_liquido"),
        "peso_bruto": _v("peso_bruto"),
    }


def historico_emissao_devolucao(env, dev_id, documento: str = "nfe") -> dict:
    """Rascunho, rejeições, tentativas, eventos e XML para a aba XML/Eventos."""
    recs = list(env["fiscal.emitido"].search(Filter.and_(
        Filter.eq("origem_modelo", "fin.movimento"),
        Filter.eq("origem_id", str(dev_id)),
        Filter.eq("documento", documento),
    ), order="criado_em"))

    def _pack(e):
        return {
            "id": e.id,
            "situacao": e.situacao,
            "serie": e.serie,
            "numero": e.numero,
            "chave": e.chave,
            "ambiente": e.ambiente,
            "cstat": e.cstat,
            "motivo": e.motivo or "",
            "protocolo": e.protocolo or "",
            "xml": e.xml_assinado or "",
            "criado_em": e.criado_em,
        }

    packed = [_pack(e) for e in recs]
    dev = env["fin.movimento"].browse([dev_id])
    pid = getattr(dev, "emitido_id", None) if dev else None
    rascunho = next((p for p in packed if pid and p["id"] == pid and p["situacao"] in ("rascunho", "assinada")), None)
    if rascunho is None:
        rascunho = next((p for p in packed if p["situacao"] in ("rascunho", "assinada")), None)
    rejeicoes = [p for p in packed if p["situacao"] in ("rejeitada", "denegada")]
    chaves = [p["chave"] for p in packed if p["chave"] and not str(p["chave"]).startswith("REJ")]
    tentativas, eventos = [], []
    if chaves and "fiscal.tentativa" in env:
        for t in env["fiscal.tentativa"].search(Filter.in_("chave", chaves), order="momento desc", limit=50):
            tentativas.append({"momento": t.momento, "etapa": t.etapa, "cstat": t.cstat,
                               "motivo": t.motivo or "", "http": t.http, "chave": t.chave})
    if chaves and "fiscal.evento" in env:
        for ev in env["fiscal.evento"].search(Filter.in_("chave", chaves), order="momento desc", limit=50):
            eventos.append({"momento": ev.momento, "tp_evento": ev.tp_evento, "n_seq": ev.n_seq,
                            "cstat": ev.cstat, "motivo": ev.motivo or "", "protocolo": ev.protocolo or "",
                            "chave": ev.chave})
    xml = (rascunho or {}).get("xml") or ""
    return {"rascunho": rascunho, "rejeicoes": rejeicoes, "tentativas": tentativas, "eventos": eventos, "xml": xml}
