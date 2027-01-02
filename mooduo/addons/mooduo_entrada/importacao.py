"""Importação da NF-e de entrada: do XML recebido até estoque, preço, conferência e contas a pagar.

Fluxo: ``abrir_de_documento`` (lê a nota, acha o fornecedor e liga os itens aos produtos) → o operador acerta vínculos,
conversões, preços e rateios (``recalcular_nota``) → ``pendencias`` lista o que falta → ``confirmar`` grava tudo numa
única transação (quem chama controla a transação). A confirmação também gera o pedido de compra e, se a fatura não
foi adiada, a fatura de fornecedor ligada a ele.
"""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import ROUND_HALF_UP, Decimal

from mooduo import clock
from mooduo.addons.mooduo_core.documentos import gtin_valido
from mooduo.orm import Filter

from . import xml_entrada
from .models import ESTADOS_NOTA  # noqa: F401  (registra os modelos)

ZERO = Decimal("0")
CENT = Decimal("0.01")


class EntradaErro(ValueError):
    pass


class NotaJaLancada(EntradaErro):
    def __init__(self, nota):
        super().__init__(f"A NF-e {nota.numero} (chave {nota.chave}) já foi lançada.")
        self.nota = nota


def _d(v, omissao=ZERO) -> Decimal:
    if v in (None, ""):
        return omissao
    return v if isinstance(v, Decimal) else Decimal(str(v))


def _q2(v: Decimal) -> Decimal:
    return v.quantize(CENT, rounding=ROUND_HALF_UP)


def _tem(modelo, campo: str) -> bool:
    return campo in type(modelo)._fields


# --------------------------------------------------------------------------- estoque (mínimo)
def ponto_padrao(env):
    pontos = env["estoque.ponto"]
    p = pontos.search(Filter.and_(Filter.eq("padrao", True), Filter.eq("ativo", True)), limit=1)
    if p:
        return p
    p = pontos.search(Filter.eq("ativo", True), limit=1)
    return p or pontos.create({"nome": "Principal", "padrao": True})


def saldo(env, produto_id, ponto_id=None) -> Decimal:
    cond = [Filter.eq("produto_id", produto_id)]
    if ponto_id:
        cond.append(Filter.eq("ponto_id", ponto_id))
    return sum((_d(m.quantidade) for m in env["estoque.movimento"].search(Filter.and_(*cond), limit=100000)), ZERO)


# --------------------------------------------------------------------------- fornecedor
def achar_fornecedor(env, documento: str):
    doc = "".join(c for c in (documento or "") if c.isdigit())
    if not doc:
        return env["core.parceiro"].browse([])
    P = env["core.parceiro"]
    achado = P.search(Filter.eq("cpf_cnpj", doc), limit=1)
    if not achado and len(doc) == 14:
        mascarado = f"{doc[:2]}.{doc[2:5]}.{doc[5:8]}/{doc[8:12]}-{doc[12:]}"
        achado = P.search(Filter.eq("cpf_cnpj", mascarado), limit=1)
    return achado


def criar_fornecedor(env, nota):
    """Cadastra o emitente como fornecedor sem sair da importação e liga à nota."""
    P = env["core.parceiro"]
    doc = "".join(c for c in (nota.emit_cnpj or "") if c.isdigit())
    if not doc:
        raise EntradaErro("O XML não traz o CNPJ/CPF do emitente: cadastre o fornecedor à mão e vincule.")
    existente = achar_fornecedor(env, doc)
    if existente:
        return vincular_fornecedor(env, nota, existente.id)
    dados = xml_entrada.ler_nfe(nota.xml)["emitente"]
    vals = {"nome": dados["nome"] or dados["fantasia"], "cpf_cnpj": doc,
            "tipo_pessoa": "juridica" if len(doc) == 14 else "fisica", "eh_fornecedor": True,
            "razao_social": dados["nome"], "nome_fantasia": dados["fantasia"], "inscricao_estadual": dados["ie"],
            "telefone": dados["fone"], "cep": dados["cep"], "logradouro": dados["logradouro"], "numero": dados["numero"],
            "bairro": dados["bairro"], "cidade": dados["cidade"], "estado": dados["uf"]}
    vals = {k: v for k, v in vals.items() if v and k in P._fields}
    from mooduo.addons.mooduo_clientes.models import DOCUMENTO_DE_FONTE_FISCAL

    token = DOCUMENTO_DE_FONTE_FISCAL.set(True)      # o CNPJ veio da nota fiscal: a importação não trava por ele
    try:
        forn = P.create(vals)
    finally:
        DOCUMENTO_DE_FONTE_FISCAL.reset(token)
    return vincular_fornecedor(env, nota, forn.id)


def vincular_fornecedor(env, nota, parceiro_id):
    if not env["core.parceiro"].browse([parceiro_id]):
        raise EntradaErro("Fornecedor não encontrado.")
    _so_rascunho(nota)
    nota.write({"fornecedor_id": parceiro_id})
    for it in env["entrada.item"].search(Filter.eq("nota_id", nota.id)):
        if not it.produto_id:
            _ligar_automatico(env, nota, it)
    recalcular_nota(env, nota)
    return nota


def _so_rascunho(nota):
    if nota.estado != "rascunho":
        raise EntradaErro("Esta nota já foi confirmada: não dá mais para mudar os itens.")


# --------------------------------------------------------------------------- vínculo de produtos
def procurar_produto(env, fornecedor_id, item) -> tuple[uuid.UUID | None, object | None]:
    """Código do fornecedor → código de barras do produto → código de barras do grupo (produto semelhante)."""
    ref = None
    if fornecedor_id and item.codigo_fornecedor and "catalogo.produto_referencia_fornecedor" in env:
        ref = env["catalogo.produto_referencia_fornecedor"].search(Filter.and_(
            Filter.eq("fornecedor_id", fornecedor_id), Filter.eq("referencia", item.codigo_fornecedor)), limit=1)
        if ref:
            return ref.produto_id, ref
    gtin = "".join(c for c in (item.gtin or "") if c.isdigit())
    if gtin:
        p = env["core.produto"].search(Filter.eq("gtin", gtin), limit=1)
        if p:
            return p.id, None
        if "catalogo.produto_semelhante" in env:
            s = env["catalogo.produto_semelhante"].search(Filter.eq("codigo_barras", gtin), limit=1)
            if s:
                return s.produto_id, None
    return None, None


def _ligar_automatico(env, nota, item) -> None:
    pid, ref = procurar_produto(env, nota.fornecedor_id, item)
    if pid:
        vincular_produto(env, nota, item, pid, ref)


def vincular_produto(env, nota, item, produto_id, ref=None):
    _so_rascunho(nota)
    prod = env["core.produto"].browse([produto_id])
    if not prod:
        raise EntradaErro("Produto não encontrado.")
    vals = {"produto_id": produto_id}
    if ref is None and nota.fornecedor_id and "catalogo.produto_referencia_fornecedor" in env:
        ref = env["catalogo.produto_referencia_fornecedor"].search(Filter.and_(
            Filter.eq("produto_id", produto_id), Filter.eq("fornecedor_id", nota.fornecedor_id),
            Filter.eq("referencia", item.codigo_fornecedor or "")), limit=1) or None
    if ref:
        fator = _d(ref.fator_conversao, Decimal("1"))
        if fator > 1:
            vals.update(conversao="multiplicar", qtd_embalagem=fator)
    item.write(vals)
    _atualizar_precos_atuais(item, prod)
    recalcular_item(env, nota, item)
    _preencher_cfop_item(env, env["entrada.item"].browse([item.id]))
    sincronizar_cadastro(env, nota, env["entrada.item"].browse([item.id]), prod)
    return item


def sincronizar_cadastro(env, nota, item, prod) -> None:
    """Ao ligar o item ao produto, o cadastro aprende o que a nota trouxe:

    * o código de barras: vira o do produto se ele não tem; se tem outro, entra como código de barras semelhante;
    * o código do fornecedor: vira a referência do produto naquele fornecedor, com a conversão da embalagem."""
    gtin = "".join(c for c in (item.gtin or "") if c.isdigit())
    if gtin_valido(gtin):                       # GTIN com dígito errado na nota não vai para o cadastro
        if not prod.gtin:
            prod.write({"gtin": gtin})
        elif prod.gtin != gtin and "catalogo.produto_semelhante" in env:
            S = env["catalogo.produto_semelhante"]
            if not S.search(Filter.and_(Filter.eq("produto_id", prod.id), Filter.eq("codigo_barras", gtin)), limit=1):
                S.create({"produto_id": prod.id, "codigo_barras": gtin, "descricao": item.descricao})
    if nota.fornecedor_id and item.codigo_fornecedor:
        _gravar_vinculo_fornecedor(env, nota, env["entrada.item"].browse([item.id]))


def dessincronizar_cadastro(env, nota, item) -> None:
    """Ao desligar o item do produto, a referência do fornecedor que esta nota criou sai do cadastro do produto."""
    if "catalogo.produto_referencia_fornecedor" not in env or not item.produto_id or not nota.fornecedor_id             or not item.codigo_fornecedor:
        return
    for ref in env["catalogo.produto_referencia_fornecedor"].search(Filter.and_(
            Filter.eq("produto_id", item.produto_id), Filter.eq("fornecedor_id", nota.fornecedor_id),
            Filter.eq("referencia", item.codigo_fornecedor))):
        ref.unlink()


def desfazer_vinculo(env, nota, item):
    _so_rascunho(nota)
    dessincronizar_cadastro(env, nota, item)
    item.write({"produto_id": None, "conversao": "nenhuma", "qtd_embalagem": Decimal("1"), "preco_recalculado": False,
                "varejo_atual": None, "varejo_sugerido": None, "margem_varejo": None,
                "atacado_atual": None, "atacado_sugerido": None, "margem_atacado": None})
    recalcular_item(env, nota, item)
    return item


def _achar_ou_criar_ncm(env, codigo):
    """O NCM da nota vira cadastro na hora se ainda não existir (a descrição se completa depois)."""
    cod = "".join(c for c in str(codigo or "") if c.isdigit())
    if len(cod) != 8:
        return None
    N = env["fiscal.ncm"]
    return N.search(Filter.eq("codigo", cod), limit=1) or N.create({"codigo": cod, "descricao": "Importado da NF-e (completar)"})


def _achar_ou_criar_cest(env, codigo, ncm=None):
    cod = "".join(c for c in str(codigo or "") if c.isdigit())
    if len(cod) != 7:
        return None
    C = env["fiscal.cest"]
    achado = C.search(Filter.eq("codigo", cod), limit=1)
    if achado:
        return achado
    vals = {"codigo": cod, "descricao": "Importado da NF-e (completar)"}
    if ncm:
        vals["ncm_id"] = ncm.id
    return C.create(vals)


def tipo_produto_da_nota(env, nota):
    """Tipo de produto do cadastro conforme o tipo da NF-e: Normal = revenda (00), Uso e Consumo (07), Imobilizado (08)."""
    from .models import TIPO_PRODUTO_POR_NOTA

    if "catalogo.tipo_produto" not in env:
        return None
    codigo = TIPO_PRODUTO_POR_NOTA.get(nota.tipo_nota or "normal", "00")
    achado = env["catalogo.tipo_produto"].search(Filter.and_(Filter.eq("codigo", codigo), Filter.is_null("company_id")), limit=1)
    return achado.id if achado else None


def cadastrar_produto_do_item(env, nota, item, *, sku: str | None = None):
    """Cria o produto a partir do item da nota e já liga."""
    _so_rascunho(nota)
    P = env["core.produto"]
    # o SKU não é o código do fornecedor: nasce provisório e vira o código interno (a nossa sequência) logo abaixo;
    # o código do fornecedor fica na referência do produto naquele fornecedor
    vals = {"sku": (sku or f"TMP-{uuid.uuid4().hex[:10]}").strip().upper(),
            "nome": (item.descricao or "").strip() or f"Item {item.n}", "gtin": item.gtin if gtin_valido(item.gtin) else None}
    un = (item.unidade or "").strip().lower()
    if un and _tem(P, "uom") and un in {k for k, _ in P._fields["uom"].selection}:
        vals["uom"] = un
    ncm = None
    if item.ncm and _tem(P, "ncm_id") and "fiscal.ncm" in env:
        ncm = _achar_ou_criar_ncm(env, item.ncm)
        if ncm:
            vals["ncm_id"] = ncm.id
    if item.cest and _tem(P, "cest_id") and "fiscal.cest" in env:
        cest = _achar_ou_criar_cest(env, item.cest, ncm)
        if cest:
            vals["cest_id"] = cest.id
    if _tem(P, "tipo_produto"):
        vals["tipo_produto"] = tipo_produto_da_nota(env, nota)
    vals = {k: v for k, v in vals.items() if v is not None and k in P._fields}
    prod = P.create(vals)
    if not sku and getattr(prod, "codigo_interno", None):
        prod.write({"sku": str(prod.codigo_interno)})
    return vincular_produto(env, nota, item, prod.id)


def cadastrar_todos_os_produtos(env, nota) -> dict:
    """Cadastra de uma vez todos os itens sem produto. Devolve {criados, vinculados, erros}."""
    _so_rascunho(nota)
    res = {"criados": 0, "vinculados": 0, "erros": []}
    for it in list(env["entrada.item"].search(Filter.eq("nota_id", nota.id), order="n")):
        if it.produto_id:
            continue
        try:
            pid, ref = procurar_produto(env, nota.fornecedor_id, it)
            if pid:
                vincular_produto(env, nota, it, pid, ref)
                res["vinculados"] += 1
                continue
            cadastrar_produto_do_item(env, nota, it)
            res["criados"] += 1
        except EntradaErro as e:
            res["erros"].append(f"Item {it.n}: {e}")
    recalcular_nota(env, env["entrada.nota"].browse([nota.id]))
    return res


# --------------------------------------------------------------------------- conversão, custo, preço
def _atualizar_precos_atuais(item, prod) -> None:
    item.write({"varejo_atual": prod.preco_base if _tem(prod, "preco_base") else None,
                "atacado_atual": prod.preco_atacado if _tem(prod, "preco_atacado") else None})


def converter_unidade(env, nota, item, *, qtd_embalagem: Decimal | None):
    """Embalagem com vários: a quantidade comprada × a da embalagem vira a quantidade do estoque."""
    _so_rascunho(nota)
    if qtd_embalagem in (None, "", 0) or _d(qtd_embalagem) <= 0:
        item.write({"conversao": "nenhuma", "qtd_embalagem": Decimal("1")})
    else:
        item.write({"conversao": "multiplicar", "qtd_embalagem": _d(qtd_embalagem)})
    recalcular_item(env, nota, item)
    if item.produto_id and nota.fornecedor_id and item.codigo_fornecedor:
        _gravar_vinculo_fornecedor(env, nota, env["entrada.item"].browse([item.id]))
    return item


CST_CREDITO = ("00", "10", "20", "70")      # CST em que o ICMS próprio destacado gera crédito
CST_CREDITO_PIS_COFINS = ("50", "51", "52", "53", "54", "55", "56", "60", "61", "62", "63", "64", "65", "66")  # CST de entrada com crédito
# alíquota interna de ICMS por UF (modelo geral; a da tabela Estados, quando preenchida, vale mais)
ALIQUOTA_INTERNA_PADRAO = {
    "AC": 19, "AL": 19, "AM": 20, "AP": 18, "BA": 20.5, "CE": 20, "DF": 20, "ES": 17, "GO": 19, "MA": 22, "MG": 18,
    "MS": 17, "MT": 17, "PA": 19, "PB": 20, "PE": 20.5, "PI": 21, "PR": 19.5, "RJ": 20, "RN": 18, "RO": 19.5,
    "RR": 20, "RS": 17, "SC": 17, "SE": 19, "SP": 18, "TO": 20,
}


def _aliquota_interna(env, uf: str) -> Decimal:
    uf = (uf or "").upper()
    if "clientes.estado" in env:
        est = env["clientes.estado"].search(Filter.eq("codigo", uf), limit=5)
        for e in est:
            if e.aliquota_interna is not None and _d(e.aliquota_interna) > 0:
                return _d(e.aliquota_interna)
    return _d(ALIQUOTA_INTERNA_PADRAO.get(uf, 0))


def conferencia_habilitada(env) -> bool:
    from mooduo.addons.mooduo_settings.models import get_value

    try:
        return bool(get_value(env, "entrada.habilitar_conferencia"))
    except Exception:  # noqa: BLE001
        return True


def conferencia_habilitada_ctx(ctx) -> bool:
    """Mesma pergunta, para quem tem só o contexto da tela."""
    from mooduo.web.app import env_of

    with env_of(ctx) as env:
        return conferencia_habilitada(env)


def fonte_ncm_cest(env, item):
    """Tributação do NCM e do CEST do item no estado da empresa (a do CEST por cima da do NCM), ou None.

    Devolve um objeto com os campos de tributação (CST, alíquotas, PIS/COFINS, MVA, apuração) já ajustados ao regime."""
    from types import SimpleNamespace

    from mooduo.addons.mooduo_catalogo.models import dados_fiscais, fmt_cest, fmt_ncm

    if "fiscal.tributacao" not in env:
        return None
    ncm = env["fiscal.ncm"].search(Filter.eq("codigo", item.ncm), limit=1) if item.ncm else None
    cest = env["fiscal.cest"].search(Filter.eq("codigo", item.cest), limit=1) if item.cest else None
    dados, achou = dados_fiscais(env, ncm.id if ncm else None, cest.id if cest else None)
    if not achou:
        return None
    partes = ([f"CEST {fmt_cest(item.cest)}"] if cest else []) + ([f"NCM {fmt_ncm(item.ncm)}"] if ncm else [])
    return SimpleNamespace(id=None, nome=" + ".join(partes), **dados)


def grupo_do_item(env, item, prod):
    """(fonte, vínculo) de tributação do item: a do NCM/CEST no estado da empresa; senão o grupo de tributação.

    Grupo: o do produto, ou o que vincula o CEST ou o NCM da nota (vale para a UF e o regime da empresa).
    Sem nenhum, não há imposto cadastrado."""
    fonte = fonte_ncm_cest(env, item)
    if fonte is not None:
        return fonte, fonte
    if "fiscal.grupo_tributacao" not in env:
        return None, None
    gid = getattr(prod, "grupo_tributacao_id", None) if prod else None
    if "catalogo.grupo_vinculo" not in env:
        return (env["fiscal.grupo_tributacao"].browse([gid]), None) if gid else (None, None)
    from mooduo.addons.mooduo_catalogo.models import contexto_fiscal

    uf, regime_grupo = contexto_fiscal(env)
    for campo, modelo, cod in (("cest_id", "fiscal.cest", item.cest), ("ncm_id", "fiscal.ncm", item.ncm)):
        if not cod or modelo not in env:
            continue
        ref = env[modelo].search(Filter.eq("codigo", cod), limit=1)
        if not ref:
            continue
        conds = [Filter.eq(campo, ref.id)] + ([Filter.is_null("cest_id")] if campo == "ncm_id" else [])
        if gid:                                              # grupo do produto: só o vínculo dele (traz o MVA)
            achou = env["catalogo.grupo_vinculo"].search(Filter.and_(Filter.eq("grupo_id", gid), *conds), limit=1)
            if achou:
                return env["fiscal.grupo_tributacao"].browse([gid]), achou
            continue
        for v in env["catalogo.grupo_vinculo"].search(Filter.and_(*conds), limit=10):
            g = env["fiscal.grupo_tributacao"].browse([v.grupo_id])
            if g and (g.uf or "").upper() in ("", uf) and (g.regime or "") in ("", regime_grupo):
                return g, v
    if gid:
        return env["fiscal.grupo_tributacao"].browse([gid]), None
    return None, None


def mva_do_item(vinculo, grupo, aliq_nf) -> Decimal:
    """MVA que vale para a compra: a do NCM/CEST pela alíquota interestadual da nota (4, 7 ou 12), ou a original."""
    if vinculo is not None:
        campo = {4: "mva_4", 7: "mva_7", 12: "mva_12"}.get(int(round(float(aliq_nf or 0))), "mva_original")
        v = _d(getattr(vinculo, campo, None))
        if v <= 0:
            v = _d(getattr(vinculo, "mva_original", None))
        if v > 0:
            return v
    return _d(getattr(grupo, "mva_percentual", 0)) if grupo else Decimal("0")


def produto_tributado_no_estado(prod) -> bool:
    """Produto tributado no estado: CST de saída 00, 20 ou 51 e alíquota numérica maior que zero.

    FF (substituição tributária), II (isento) e NN (não tributado) não contam. A antecipação (AT) só vale para ele."""
    if not prod:
        return False
    cst = str(getattr(prod, "icms_cst_csosn", "") or "").strip()
    aliq = str(getattr(prod, "icms_aliquota", "") or "").strip().replace(",", ".")
    try:
        return cst in ("00", "20", "51") and float(aliq) > 0
    except ValueError:
        return False


def _modo_apuracao(env, nota, grupo) -> str | None:
    """Qual apuração vale para o item: a empresa pode apurar ST, AT e DIFAL ao mesmo tempo.

    * nota de uso e consumo ou imobilizado → DIFAL (se ligado);
    * nota normal (revenda) → o que o grupo de tributação manda (ST ou AT), se a empresa apura aquele;
      grupo sem escolha: vale o único ligado, ou o ICMS ST quando os dois estão ligados."""
    from mooduo.addons.mooduo_settings.models import get_value

    ligado = {k: bool(get_value(env, f"entrada.apurar_{k_}")) for k, k_ in
              (("st", "st"), ("antecipacao", "antecipacao"), ("difal", "difal"))}
    if (nota.tipo_nota or "normal") != "normal":
        return "difal" if ligado["difal"] else None
    escolha = getattr(grupo, "apuracao_icms", None) if grupo else None
    if escolha:
        return escolha if ligado.get(escolha) else None
    if ligado["st"]:
        return "st"
    return "antecipacao" if ligado["antecipacao"] else None


def fiscal_do_item(env, nota, item, prod) -> dict:
    """Grupo, créditos e ICMS apurado do item, conforme o regime da empresa e as configurações.

    Sem imposto cadastrado para o NCM/CEST (nenhum grupo de tributação) nada é calculado.
    Crédito de ICMS: regime normal + opção ligada + CST 00/10/20/70 com ICMS destacado → o custo cai no ICMS.
    Simples Nacional e MEI nunca aproveitam. ICMS ST que veio na nota já está no valor da mercadoria.
    Apuração (ST, AT ou DIFAL) só em compra interestadual sem ST na nota. O passo a passo vai em ``calculo``."""
    from mooduo.addons.mooduo_settings.models import get_value

    imp = item.impostos or {}
    icms = (imp.get("icms") if isinstance(imp, dict) else None) or {}
    cst = str(icms.get("cst") or "")
    base = _d(icms.get("base")) or (_d(item.valor_total) - _d(item.desconto))
    aliq = _d(icms.get("aliquota"))
    proprio = _d(icms.get("valor"))
    st = _d(icms.get("st_valor"))
    zero = Decimal("0")
    grupo, vinculo = grupo_do_item(env, item, prod)
    out = {"grupo_tributacao_id": grupo.id if grupo else None, "icms_credito": zero, "icms_apurado": zero,
           "custo_adicional": zero, "apuracao": None, "pis_credito": zero, "cofins_credito": zero}
    calc = {"grupo": grupo.nome if grupo else None, "modo": None, "base": str(base), "aliq_nf": str(aliq), "icms_proprio": str(proprio),
            "interestadual": str(item.cfop_xml or "").startswith("6"), "motivo": ""}
    out["calculo"] = calc
    if not grupo:
        calc["motivo"] = "Sem imposto cadastrado para o NCM/CEST deste item: nada é calculado."
        return out
    from mooduo.addons.mooduo_financeiro import regras_contabeis as regras

    empresa = env["core.company"].browse([env.company_id]) if env.company_id else None
    # ICMS: Lucro Presumido e Real aproveitam; PIS/COFINS: só o não cumulativo (Lucro Real), o Presumido é cumulativo
    if get_value(env, "entrada.aproveitar_credito_icms") and regras.tem_credito_icms(env) and cst in CST_CREDITO and proprio > 0:
        out["icms_credito"] = proprio
    if get_value(env, "entrada.aproveitar_credito_pis_cofins") and regras.tem_credito_pis_cofins(env):
        liquido = _d(item.valor_total) - _d(item.desconto) - proprio            # sem o ICMS destacado na base
        if liquido > 0:
            if str(getattr(grupo, "pis_cst_entrada", "") or "") in CST_CREDITO_PIS_COFINS:
                out["pis_credito"] = (liquido * _d(getattr(grupo, "pis_percentual_entrada", 0)) / 100).quantize(
                    Decimal("0.01"), ROUND_HALF_UP)
            if str(getattr(grupo, "cofins_cst_entrada", "") or "") in CST_CREDITO_PIS_COFINS:
                out["cofins_credito"] = (liquido * _d(getattr(grupo, "cofins_percentual_entrada", 0)) / 100).quantize(
                    Decimal("0.01"), ROUND_HALF_UP)
    if not calc["interestadual"]:
        calc["motivo"] = "Compra do mesmo estado: não há ICMS ST, AT nem DIFAL a apurar."
        return out
    if st > 0:
        calc["motivo"] = "O ICMS ST veio na nota: já está no valor da mercadoria, nada a apurar."
        return out
    modo = _modo_apuracao(env, nota, grupo)
    if not modo:
        calc["motivo"] = "Apuração desligada para este tipo de nota (Configurações › Entrada de NF-e)."
        return out
    if modo == "antecipacao":
        fonte = grupo if getattr(grupo, "icms_cst_csosn", None) else prod
        if not produto_tributado_no_estado(fonte):
            calc["modo"], calc["motivo"] = modo, "Produto não tributado no estado: a antecipação (AT) não se aplica."
            return out
    if base <= 0 or not empresa:
        return out
    interna = _aliquota_interna(env, getattr(empresa, "uf", ""))
    if interna <= 0:
        calc["motivo"] = "Sem alíquota interna cadastrada para o estado da empresa."
        return out
    mva = mva_do_item(vinculo, grupo, aliq) if modo in ("st", "antecipacao") else zero
    if modo in ("st", "antecipacao") and mva <= 0:
        calc["modo"], calc["motivo"] = modo, "Sem MVA cadastrado para o NCM/CEST (grupo de tributação): a apuração não é calculada."
        return out
    base_mva = base * (1 + mva / 100)
    if modo in ("st", "antecipacao"):
        cheio = base_mva * interna / 100
        devido = cheio - proprio
    else:                                                      # difal
        cheio = base * interna / 100
        devido = cheio - base * aliq / 100
    calc.update(modo=modo, mva=str(mva), base_mva=str(base_mva.quantize(Decimal("0.01"))), aliq_interna=str(interna),
                icms_cheio=str(cheio.quantize(Decimal("0.01"))))
    devido = max(devido, zero).quantize(Decimal("0.01"), ROUND_HALF_UP)
    calc["devido"] = str(devido)
    if devido > 0:
        out["icms_apurado"], out["apuracao"] = devido, modo
        out["custo_adicional"] = devido if modo in ("st", "difal") else zero
    else:
        calc["motivo"] = "O ICMS próprio da nota já cobre o ICMS devido: nada a apurar."
    return out


def recalcular_item(env, nota, item) -> None:
    """Quantidade do estoque, custo unitário (com IPI, ST e rateios) e preços sugeridos."""
    item = env["entrada.item"].browse([item.id])
    mult = _d(item.qtd_embalagem, Decimal("1")) if item.conversao == "multiplicar" else Decimal("1")
    qtd = _d(item.qtd_comprada) * mult
    imp = item.impostos or {}
    ipi = _d(((imp.get("ipi") or {}).get("valor")))
    st = _d(((imp.get("icms") or {}).get("st_valor")))
    prod = env["core.produto"].browse([item.produto_id]) if item.produto_id else None
    fisc = fiscal_do_item(env, nota, item, prod)
    total = (_d(item.valor_total) - _d(item.desconto) + ipi + st + _d(item.frete_rateado) + _d(item.outras_rateado)
             - fisc["icms_credito"] - fisc["pis_credito"] - fisc["cofins_credito"]
             + fisc["custo_adicional"])               # crédito reduz o custo; ST/DIFAL apurados aumentam
    custo = (total / qtd) if qtd > 0 else None
    vals = {"qtd_estoque": qtd, "custo_unitario": custo, **fisc}
    if prod and custo is not None:
        if item.preco_recalculado and (item.margem_varejo is not None or item.margem_atacado is not None):
            vals.update(_precos_pelas_margens(prod, custo, item.margem_varejo, item.margem_atacado))
        else:
            vals.update(_sugerir(prod, custo, env))
    elif not prod:
        vals.update(varejo_sugerido=None, atacado_sugerido=None, margem_varejo=None, margem_atacado=None)
    item.write(vals)


def _base_custo(prod, custo: Decimal, tipo: str) -> Decimal:
    """Custo de formação (compra + percentuais do produto). É a base da margem."""
    from mooduo.addons.mooduo_catalogo.campos import calc_custo

    row = dict(prod._records[0])
    row["valor_compra"] = custo
    try:
        return calc_custo(row, tipo)
    except Exception:  # noqa: BLE001 — produto sem os campos de custo
        return _q2(custo)


def margem_padrao(env, tipo: str) -> Decimal:
    """Formação de preço padrão da empresa (Configurações › Entrada de NF-e): margem de varejo ou de atacado."""
    try:
        from mooduo.addons.mooduo_settings.models import get_value

        return _d(get_value(env, f"entrada.margem_{tipo}_padrao"))
    except Exception:  # noqa: BLE001 — sem a configuração, vale só a margem do produto
        return Decimal("0")


def _sugerir(prod, custo: Decimal, env=None) -> dict:
    """Preço de venda sugerido: custo × (1 + margem). Sem margem no produto vale a margem padrão da empresa;
    sem nenhuma das duas, mantém o preço de hoje."""
    row = prod._records[0]
    out = {}
    for tipo, margem_campo, atual, alvo in (("varejo", "margem_varejo", "preco_base", "varejo_sugerido"),
                                            ("atacado", "margem_atacado", "preco_atacado", "atacado_sugerido")):
        margem = _d(row.get(margem_campo))
        if margem <= 0 and env is not None:
            margem = margem_padrao(env, tipo)
        base = _base_custo(prod, custo, tipo)
        out[alvo] = _q2(base * (1 + margem / 100)) if margem > 0 else (_d(row.get(atual)) if row.get(atual) is not None else None)
    return out


def _num(v) -> Decimal | None:
    if v in (None, ""):
        return None
    t = str(v).strip().replace(" ", "")
    if not t:
        return None
    if "," in t:
        t = t.replace(".", "").replace(",", ".")
    try:
        return Decimal(t)
    except Exception as exc:  # noqa: BLE001
        raise EntradaErro("Informe a margem e o preço com números. Ex.: 35,00 ou 12,90.") from exc


def formacao_preco(env, item) -> dict | None:
    """O que a tela de formação mostra: base, margem e preço de varejo e de atacado."""
    if not item.produto_id or item.custo_unitario is None:
        return None
    prod = env["core.produto"].browse([item.produto_id])
    if not prod:
        return None
    row = item._records[0]
    prod_row = prod._records[0]
    out = {}
    for tipo, margem_item, preco_item, margem_prod in (
            ("varejo", "margem_varejo", "varejo_sugerido", "margem_varejo"),
            ("atacado", "margem_atacado", "atacado_sugerido", "margem_atacado")):
        margem = row.get(margem_item)
        if margem is None:
            margem = prod_row.get(margem_prod)
        if not margem or _d(margem) <= 0:                     # sem margem no produto: vale a formação de preço padrão
            padrao = margem_padrao(env, tipo)
            margem = padrao if padrao > 0 else margem
        out[tipo] = {"base": _base_custo(prod, item.custo_unitario, tipo),
                     "margem": margem, "preco": row.get(preco_item)}
    return out


def _precos_pelas_margens(prod, custo, margem_varejo, margem_atacado) -> dict:
    """Mantém a margem escolhida e refaz o preço quando o custo muda (frete, conversão)."""
    out = {}
    for tipo, margem, campo in (("varejo", margem_varejo, "varejo_sugerido"),
                                ("atacado", margem_atacado, "atacado_sugerido")):
        if margem is None:
            continue
        base = _base_custo(prod, custo, tipo)
        if base > 0:
            out[campo] = _q2(base * (1 + _d(margem) / 100))
    return out


def _cfop4(v) -> str | None:
    d = "".join(c for c in str(v or "") if c.isdigit())
    return d if len(d) == 4 else None


def cfop_de_entrada(env, cfop_xml) -> str | None:
    """CFOP de entrada do CFOP do fornecedor: a tabela de padronização, ou 5→1, 6→2, 7→3."""
    from .cfop_padrao import USO_ENTRADA, cfop_destino
    return cfop_destino(env, cfop_xml, USO_ENTRADA)


def _preencher_cfop_item(env, item) -> None:
    """Completa o que a ação automática não preencheu.

    O produto manda quando ele tem CFOP de entrada. Senão, se o item ainda está vazio,
    vale a regra (ou 5→1, 6→2, 7→3). A ação do Studio roda antes e usa a mesma regra.
    """
    item = env["entrada.item"].browse([item.id])
    if not item:
        return
    if item.produto_id:
        prod = env["core.produto"].browse([item.produto_id])
        do_produto = _cfop4(prod.cfop_entrada) if prod and _tem(prod, "cfop_entrada") else None
        if do_produto:
            if (item.cfop_entrada or "").strip() != do_produto:
                item.write({"cfop_entrada": do_produto})
            return
    if (item.cfop_entrada or "").strip():
        return
    destino = cfop_de_entrada(env, item.cfop_xml)
    if destino:
        item.write({"cfop_entrada": destino})


def aplicar_cfop(env, nota) -> None:
    """Preenche o CFOP de entrada da nota e dos itens que a ação automática deixou vazios."""
    nota = env["entrada.nota"].browse([nota.id])
    if not nota or nota.estado != "rascunho":
        return
    for it in env["entrada.item"].search(Filter.eq("nota_id", nota.id), order="n"):
        _preencher_cfop_item(env, it)
    nota = env["entrada.nota"].browse([nota.id])
    if (nota.cfop_entrada or "").strip():
        return
    primeiro = next((it.cfop_entrada for it in env["entrada.item"].search(
        Filter.eq("nota_id", nota.id), order="n") if it.cfop_entrada), None)
    if primeiro:
        nota.write({"cfop_entrada": primeiro})


def formar_precos_todos(env, nota) -> dict:
    """Formação em massa: cada item com produto e custo recebe a margem padrão da empresa (varejo e atacado).

    Itens sem produto ou sem custo ficam de fora e são contados. Só na nota em rascunho.
    """
    _so_rascunho(nota)
    margem_v = margem_padrao(env, "varejo")
    margem_a = margem_padrao(env, "atacado")
    if not margem_v and not margem_a:
        raise EntradaErro("Não há margem padrão de formação de preço. Cadastre em Configurações › Entrada de NF-e.")
    formados, pulados = 0, 0
    for it in env["entrada.item"].search(Filter.eq("nota_id", nota.id), order="n", limit=5000):
        if not it.produto_id or it.custo_unitario is None:
            pulados += 1
            continue
        formar_preco(env, nota, it, margem_varejo=str(margem_v) if margem_v else None,
                     margem_atacado=str(margem_a) if margem_a else None)
        formados += 1
    return {"formados": formados, "pulados": pulados}


def formar_preco(env, nota, item, **dados):
    """Grava margem e preço. Margem recalcula o preço; preço recalcula a margem. A confirmação leva os dois ao produto."""
    _so_rascunho(nota)
    if not item.produto_id:
        raise EntradaErro("Ligue o item a um produto antes de formar o preço.")
    prod = env["core.produto"].browse([item.produto_id])
    custo = item.custo_unitario
    if custo is None:
        raise EntradaErro("O item ainda não tem custo. Confira a quantidade.")
    vals = {"preco_recalculado": True}
    for tipo, margem_nome, preco_nome, campo_preco, campo_margem in (
            ("varejo", "margem_varejo", "varejo", "varejo_sugerido", "margem_varejo"),
            ("atacado", "margem_atacado", "atacado", "atacado_sugerido", "margem_atacado")):
        if margem_nome not in dados and preco_nome not in dados:
            continue
        margem = _num(dados.get(margem_nome))
        preco = _num(dados.get(preco_nome))
        if margem is None and preco is None:
            continue
        base = _base_custo(prod, custo, tipo)
        if base <= 0:
            raise EntradaErro("O custo de formação está zerado. Não dá para calcular a margem.")
        if (dados.get(f"ancora_{tipo}") or "").strip() == "margem" and margem is not None:
            preco = _q2(base * (1 + margem / 100))
        elif preco is not None:
            margem = _q2((preco / base - 1) * 100)
            preco = _q2(preco)
        else:
            preco = _q2(base * (1 + margem / 100))
        if preco < 0:
            raise EntradaErro("O preço não pode ser negativo.")
        vals[campo_preco] = preco
        vals[campo_margem] = _q2(margem)
    item.write(vals)
    return env["entrada.item"].browse([item.id])


def editar_item(env, nota, item, *, cfop_entrada=None, gtin=None, ncm=None, cest=None):
    """Cadastro do item: o que não é valor da nota. Quantidades, valores e descontos da NF-e não mudam aqui."""
    _so_rascunho(nota)

    def so_digitos(v, n, rotulo):
        d = "".join(c for c in str(v or "") if c.isdigit())
        if d and n and len(d) != n:
            raise EntradaErro(f"{rotulo} precisa ter {n} números.")
        return d or None

    item.write({"cfop_entrada": so_digitos(cfop_entrada, 4, "O CFOP"), "gtin": so_digitos(gtin, 0, "O código de barras"),
                "ncm": so_digitos(ncm, 8, "O NCM") or item.ncm, "cest": so_digitos(cest, 7, "O CEST")})
    return item


def estado_item(item) -> tuple[str, str]:
    """(chave, rótulo) do estado visível da linha."""
    if not item.produto_id:
        return "sem_produto", "Sem produto"
    conv = item.conversao == "multiplicar"
    if conv and item.preco_recalculado:
        return "conversao_preco", "Conversão e preço recalculado"
    if conv:
        return "conversao", "Com conversão de unidade"
    if item.preco_recalculado:
        return "preco", "Preço recalculado"
    return "vinculado", "Vinculado"


def informar_adicionais(env, nota, item, **dados):
    _so_rascunho(nota)
    atual = dict(item.adicionais or {})
    atual.update({k: v for k, v in dados.items() if v not in (None, "")})
    item.write({"adicionais": atual})
    return item


# --------------------------------------------------------------------------- rateio de frete e outras despesas
def ratear(valor: Decimal, base: list[Decimal], modo: str) -> list[Decimal]:
    """Reparte ``valor`` entre as linhas: em valor (proporcional à base, o resto vai para a última) ou percentual."""
    if modo == "percentual":
        return [_q2(b * valor / 100) for b in base]
    soma = sum(base, ZERO)
    if soma <= 0 or valor == 0:
        return [ZERO for _ in base]
    partes = [_q2(valor * b / soma) for b in base]
    partes[-1] += _q2(valor) - sum(partes, ZERO)
    return partes


def recalcular_nota(env, nota) -> None:
    nota = env["entrada.nota"].browse([nota.id])
    itens = list(env["entrada.item"].search(Filter.eq("nota_id", nota.id), order="n"))
    base = [_d(i.valor_total) - _d(i.desconto) for i in itens]
    fretes = ratear(_d(nota.rateio_frete), base, nota.rateio_frete_modo or "valor") if itens else []
    outras = ratear(_d(nota.rateio_outras), base, nota.rateio_outras_modo or "valor") if itens else []
    for it, f, o in zip(itens, fretes, outras):
        it.write({"frete_rateado": f, "outras_rateado": o})
    for it in itens:
        recalcular_item(env, nota, it)


def configurar(env, nota, **opcoes):
    """Grava as escolhas da tela (rateios, o que atualizar, CFOP/natureza, ponto…) e recalcula."""
    _so_rascunho(nota)
    permitido = {"cfop_entrada", "natureza_entrada", "tipo_nota", "forma_pgto_sped", "data_entrega", "responsavel",
                 "tipo_conta", "grupo_despesa", "subgrupo_despesa", "ponto_id", "responsavel_id", "rateio_frete_modo", "rateio_frete",
                 "rateio_outras_modo", "rateio_outras", "atualizar_cadastro", "atualizar_ncm", "atualizar_cest",
                 "atualizar_precos", "fatura_adiada", "frete_conferido"}
    ruim = set(opcoes) - permitido
    if "tipo_nota" in opcoes:
        tn = (opcoes["tipo_nota"] or "normal").strip().lower().replace(" e ", "_").replace(" ", "_")
        if tn not in ("normal", "uso_consumo", "imobilizado"):
            raise EntradaErro("Tipo da NF-e: escolha Normal, Uso e Consumo ou Imobilizado.")
        opcoes["tipo_nota"] = tn
    if ruim:
        raise EntradaErro(f"Opção desconhecida: {', '.join(sorted(ruim))}")
    antes = nota.cfop_entrada or None
    if "responsavel_id" in opcoes:                           # o texto acompanha o comprador escolhido
        comprador = env["core.parceiro"].browse([opcoes["responsavel_id"]]) if opcoes["responsavel_id"] else None
        if comprador is not None and not comprador:
            raise EntradaErro("Comprador não encontrado.")
        opcoes["responsavel"] = comprador.display_name if comprador else None
    nota.write(opcoes)
    if "cfop_entrada" in opcoes and (opcoes["cfop_entrada"] or None) != antes:
        env["entrada.item"].search(Filter.eq("nota_id", nota.id)).write({"cfop_entrada": opcoes["cfop_entrada"] or None})
    recalcular_nota(env, nota)
    return env["entrada.nota"].browse([nota.id])


# --------------------------------------------------------------------------- abrir a nota
def abrir_de_documento(env, documento_id):
    """Lê a NF-e já baixada em Notas recebidas e monta a entrada (ou reabre o rascunho). Recusa chave já lançada."""
    doc = env["dfe.documento"].browse([documento_id])
    if not doc:
        raise EntradaErro("Documento não encontrado.")
    if doc.tipo != "nfe":
        raise EntradaErro("Só a NF-e completa pode dar entrada. Para um resumo, manifeste e baixe o XML completo antes.")
    return abrir_de_xml(env, doc.xml, documento_id=doc.id)


def abrir_de_xml(env, xml, *, documento_id=None):
    d = xml_entrada.ler_nfe(xml)
    if len(d["chave"]) != 44:
        raise EntradaErro("O XML não traz a chave de acesso de 44 números.")
    existente = env["entrada.nota"].search(Filter.and_(
        Filter.eq("chave", d["chave"]), Filter.in_("estado", ["rascunho", "confirmada"])), limit=1)
    if existente:
        if existente.estado == "confirmada":
            raise NotaJaLancada(existente)
        return existente
    emit = d["emitente"]
    forn = achar_fornecedor(env, emit.get("documento"))
    ponto = ponto_padrao(env)
    nota = env["entrada.nota"].create({
        "documento_id": documento_id, "chave": d["chave"], "numero": d["numero"], "serie": d["serie"],
        "emissao": d["emissao"], "natureza_xml": d["natureza"], "cfop_xml": d["cfop"],
        "emit_cnpj": emit.get("documento"), "emit_nome": emit.get("nome"), "emit_fantasia": emit.get("fantasia"),
        "emit_ie": emit.get("ie"), "emit_endereco": emit.get("endereco"), "emit_fone": emit.get("fone"),
        "fornecedor_id": forn.id if forn else None, "totais": d["totais"], "duplicatas": d["duplicatas"],
        "pagamentos": d["pagamentos"], "transporte": d["transporte"], "xml": xml if isinstance(xml, str) else xml.decode("utf-8"),
        "ponto_id": ponto.id, "criado_em": clock.now(),
        "rateio_frete": _d(d["totais"].get("frete")), "rateio_outras": _d(d["totais"].get("outras")),
        "data_entrega": dt.date.today(),
    })
    linhas = [{"nota_id": nota.id, "n": it["n"], "codigo_fornecedor": it["codigo"], "gtin": it["gtin"] or None,
               "descricao": it["descricao"], "ncm": it["ncm"], "cest": it["cest"] or None, "cfop_xml": it["cfop"],
               "origem": it["origem"] or None, "unidade": it["unidade"], "qtd_comprada": it["qtd"],
               "valor_unitario": it["valor_unitario"], "valor_total": it["valor_total"], "desconto": it["desconto"],
               "qtd_estoque": it["qtd"], "impostos": _json(it["impostos"]), "adicionais": it["adicionais"]}
              for it in d["itens"]]
    itens = env["entrada.item"].create_batch(linhas) if linhas else env["entrada.item"].browse([])
    if forn:
        for it in itens:
            _ligar_automatico(env, nota, it)
        recalcular_nota(env, nota)
    else:
        # o fornecedor é cadastrado na hora (sem duplicar: criar_fornecedor procura pelo CNPJ antes)
        try:
            criar_fornecedor(env, env["entrada.nota"].browse([nota.id]))
        except EntradaErro:
            recalcular_nota(env, nota)
    aplicar_cfop(env, env["entrada.nota"].browse([nota.id]))
    return env["entrada.nota"].browse([nota.id])


def _json(v):
    return v  # dicts de strings; o Json do ORM serializa


# --------------------------------------------------------------------------- pendências e confirmação
def ctes_da_nota(env, nota) -> list[dict]:
    """CT-e (frete) já baixados em Notas recebidas que citam a chave desta NF-e.

    Cada item: chave, número, transportadora, emissão, valor da prestação e quantas NF-e o CT-e leva."""
    if "dfe.documento" not in env or not (nota.chave or "").strip():
        return []
    from mooduo.addons.mooduo_dfe import leitura

    out = []
    docs = env["dfe.documento"].search(Filter.and_(Filter.eq("tipo", "cte"), Filter.ilike("xml", nota.chave)), limit=20)
    for d in docs:
        ficha = leitura.ler(d.xml)
        if ficha.get("erro") or nota.chave not in (ficha.get("notas_ligadas") or []):
            continue
        if (d.situacao or "").lower().startswith("cancel"):
            continue
        valor = _d((ficha.get("totais") or {}).get("Valor da prestação"))
        emit = ficha.get("emitente") or {}
        out.append({"id": d.id, "chave": d.chave, "numero": ficha.get("numero") or d.numero, "serie": ficha.get("serie") or d.serie,
                    "transportadora": (emit.get("nome") if isinstance(emit, dict) else None) or d.nome_emitente or "",
                    "emissao": d.data_documento, "valor": valor, "notas": len(ficha.get("notas_ligadas") or [])})
    return out


def frete_pendente(env, nota) -> list[dict]:
    """CT-e da NF-e quando o frete ainda não foi indicado (nem conferido como sem frete). Vazio se está tudo certo."""
    ctes = ctes_da_nota(env, nota)
    if ctes and _d(nota.rateio_frete) <= 0 and not nota.frete_conferido:
        return ctes
    return []


def indicar_frete_cte(env, nota, acao: str = "usar"):
    """Resolve o frete do CT-e: ``usar`` leva a soma dos CT-e para o frete a ratear; ``sem_frete`` confirma que não há frete."""
    _so_rascunho(nota)
    ctes = ctes_da_nota(env, nota)
    if not ctes:
        raise EntradaErro("Esta NF-e não tem CT-e baixado em Notas recebidas.")
    if acao == "sem_frete":
        return configurar(env, nota, frete_conferido=True)
    total = sum((c["valor"] for c in ctes), Decimal("0"))
    if total <= 0:
        raise EntradaErro("O CT-e não trouxe o valor do frete. Digite o valor em Opções da entrada.")
    return configurar(env, nota, rateio_frete=total, rateio_frete_modo="valor", frete_conferido=True)


def garantir_ponto(env, nota) -> None:
    """O ponto de estoque não é mais uma escolha na tela: a entrada usa o primeiro ponto ativo (o Principal)."""
    if nota.ponto_id or nota.estado != "rascunho" or "estoque.ponto" not in env:
        return
    ponto = next(iter(env["estoque.ponto"].search(Filter.eq("ativo", True), order="nome", limit=1)), None)
    if ponto is not None:
        nota.write({"ponto_id": ponto.id})


def pendencias(env, nota) -> list[str]:
    out = []
    if not nota.fornecedor_id:
        out.append("Fornecedor sem vínculo: vincule ou cadastre o emitente da nota.")
    if not (nota.cfop_entrada or "").strip():
        out.append("CFOP de entrada vazio: informe o CFOP com que a empresa lança esta nota.")
    if not nota.ponto_id:
        out.append("Ponto de estoque não escolhido.")
    cte = frete_pendente(env, nota)
    if cte:
        total = sum((c["valor"] for c in cte), Decimal("0"))
        out.append(f"Esta NF-e teve CT-e (frete de R$ {total:,.2f}): indique o frete ou confirme que não há frete."
                   .replace(",", "X").replace(".", ",").replace("X", "."))
    for it in env["entrada.item"].search(Filter.eq("nota_id", nota.id), order="n"):
        rotulo = f"Item {it.n} ({it.descricao or it.codigo_fornecedor})"
        if not it.produto_id:
            out.append(f"{rotulo}: produto sem vínculo.")
        if it.conversao == "multiplicar" and _d(it.qtd_embalagem) <= 0:
            out.append(f"{rotulo}: conversão incompleta (informe a quantidade da embalagem).")
        if _d(it.qtd_estoque) <= 0:
            out.append(f"{rotulo}: quantidade zerada.")
    return out


def confirmar(env, nota):
    """Grava a entrada numa única transação: estoque, custo e preço, vínculo do fornecedor, conferência e parcelas."""
    nota = env["entrada.nota"].browse([nota.id])
    _so_rascunho(nota)
    garantir_ponto(env, nota)
    nota = env["entrada.nota"].browse([nota.id])
    faltas = pendencias(env, nota)
    if faltas:
        raise EntradaErro("Falta resolver antes de confirmar:\n- " + "\n- ".join(faltas))
    agora = clock.now()
    itens = list(env["entrada.item"].search(Filter.eq("nota_id", nota.id), order="n"))
    movs = []
    for it in itens:
        ad = it.adicionais or {}
        movs.append({"ponto_id": nota.ponto_id, "produto_id": it.produto_id, "tipo": "entrada",
                     "quantidade": _d(it.qtd_estoque), "custo_unitario": it.custo_unitario, "lote": ad.get("lote") or None,
                     "fabricacao": _date(ad.get("fabricacao")), "validade": _date(ad.get("validade")),
                     "origem": "nfe_entrada", "origem_id": nota.id, "chave": nota.chave, "criado_em": agora})
    env["estoque.movimento"]._registrar_lote(movs)
    for it in itens:
        _atualizar_produto(env, nota, it)
        _gravar_vinculo_fornecedor(env, nota, it)
    nota.write({"estado": "confirmada", "confirmado_em": agora})
    if conferencia_habilitada(env):
        from . import conferencia

        conferencia.criar(env, nota)
    adiada = bool(nota.fatura_adiada)
    if not adiada:
        gerar_parcelas(env, nota)
    from mooduo.addons.mooduo_fatura.servico import vincular_entrada

    vincular_entrada(env, nota, lancar_fatura=not adiada)
    return env["entrada.nota"].browse([nota.id])


def _date(v):
    try:
        return dt.date.fromisoformat(str(v)[:10]) if v else None
    except ValueError:
        return None


def _atualizar_produto(env, nota, it) -> None:
    """Custo e preço vão para o produto quando o item foi marcado na formação, ou quando a nota pede.

    O interruptor da nota cobre o custo de todo item. O preço sugerido entra junto quando a formação
    marcou o item — a tela diz que isso vale na confirmação, mesmo com o interruptor desligado.
    """
    prod = env["core.produto"].browse([it.produto_id])
    vals = {}
    if (nota.atualizar_precos or it.preco_recalculado) and it.custo_unitario is not None:
        if _tem(prod, "valor_compra_anterior") and _tem(prod, "valor_compra"):
            vals["valor_compra_anterior"] = prod.valor_compra
        if _tem(prod, "valor_compra"):
            vals["valor_compra"] = it.custo_unitario
        if it.preco_recalculado:
            if it.varejo_sugerido is not None:
                vals["preco_base"] = it.varejo_sugerido
            if it.margem_varejo is not None and _tem(prod, "margem_varejo"):
                vals["margem_varejo"] = it.margem_varejo
            if it.atacado_sugerido is not None and _tem(prod, "preco_atacado"):
                vals["preco_atacado"] = it.atacado_sugerido
            if it.margem_atacado is not None and _tem(prod, "margem_atacado"):
                vals["margem_atacado"] = it.margem_atacado
    if nota.atualizar_ncm and it.ncm and _tem(prod, "ncm_id") and "fiscal.ncm" in env:
        n = env["fiscal.ncm"].search(Filter.eq("codigo", it.ncm), limit=1)
        if n:
            vals["ncm_id"] = n.id
    if nota.atualizar_cest and it.cest and _tem(prod, "cest_id") and "fiscal.cest" in env:
        c = env["fiscal.cest"].search(Filter.eq("codigo", it.cest), limit=1)
        if c:
            vals["cest_id"] = c.id
    if nota.atualizar_cadastro and it.gtin and not prod.gtin:
        vals["gtin"] = it.gtin
    if vals:
        prod.write(vals)


def _gravar_vinculo_fornecedor(env, nota, it) -> None:
    """O vínculo (código do fornecedor → produto, com a conversão) fica guardado para a próxima nota chegar pronta."""
    if "catalogo.produto_referencia_fornecedor" not in env or not it.codigo_fornecedor:
        return
    R = env["catalogo.produto_referencia_fornecedor"]
    fator = _d(it.qtd_embalagem, Decimal("1")) if it.conversao == "multiplicar" else Decimal("1")
    vals = {"descricao": it.descricao, "unidade_compra": it.unidade, "fator_conversao": fator}
    ref = R.search(Filter.and_(Filter.eq("produto_id", it.produto_id), Filter.eq("fornecedor_id", nota.fornecedor_id),
                               Filter.eq("referencia", it.codigo_fornecedor)), limit=1)
    if ref:
        ref.write(vals)
    else:
        R.create({"produto_id": it.produto_id, "fornecedor_id": nota.fornecedor_id, "referencia": it.codigo_fornecedor,
                  **vals})


# --------------------------------------------------------------------------- contas a pagar
def gerar_parcelas(env, nota) -> list:
    """Duplicatas do XML viram parcelas ligadas à nota (e à chave). Se a nota já tem parcelas, devolve as existentes.

    A chave e o número são únicos por empresa, então:
    * a parcela *cancelada* de uma nota estornada com a mesma chave é reaproveitada pela nova nota (senão ela
      ficaria sem contas a pagar);
    * número repetido no XML (alguns fornecedores usam o número da nota em todas as parcelas) ganha sufixo
      ``/2``, ``/3``… e cada duplicata continua sendo uma parcela."""
    P = env["entrada.parcela"]
    ja = list(P.search(Filter.eq("nota_id", nota.id), order="vencimento, numero"))
    if ja:
        return ja
    out, usados = [], set()
    for dup in nota.duplicatas or []:
        base = (dup.get("numero") or "").strip() or str(len(out) + 1)
        numero, k = base, 2
        while True:
            velha = P.search(Filter.and_(Filter.eq("chave", nota.chave), Filter.eq("numero", numero)), limit=1)
            if numero not in usados and (not velha or velha.situacao == "cancelada"):
                break
            numero, k = f"{base}/{k}", k + 1
        usados.add(numero)
        vals = {"nota_id": nota.id, "chave": nota.chave, "numero": numero,
                "vencimento": _date(dup.get("vencimento")), "valor": _d(dup.get("valor")),
                "fornecedor_id": nota.fornecedor_id, "grupo_despesa": nota.grupo_despesa,
                "subgrupo_despesa": nota.subgrupo_despesa, "tipo_conta": nota.tipo_conta, "criado_em": clock.now()}
        if velha:
            velha.write({**vals, "situacao": "aberta"})
            out.append(P.browse([velha.id]))
        else:
            out.append(P.create(vals))
    return out


def gerar_fatura_adiada(env, nota):
    """Depois de confirmar com a fatura adiada: gera as parcelas agora, sem mexer no estoque."""
    nota = env["entrada.nota"].browse([nota.id])
    if nota.estado != "confirmada":
        raise EntradaErro("Só uma nota confirmada gera a fatura.")
    from mooduo.addons.mooduo_fatura.servico import vincular_entrada

    vincular_entrada(env, nota, lancar_fatura=True)
    nota.write({"fatura_adiada": False})
    return gerar_parcelas(env, nota)


# --------------------------------------------------------------------------- estorno (desfaz estoque e parcelas)
def estornar(env, nota, justificativa: str | None = None):
    nota = env["entrada.nota"].browse([nota.id])
    if nota.estado != "confirmada":
        raise EntradaErro("Só uma nota confirmada pode ser estornada.")
    from mooduo.addons.mooduo_settings.justificativa import conferir_justificativa, registrar_justificativa

    try:
        texto = conferir_justificativa(env, ("entrada.exigir_justificativa", "financeiro.exigir_justificativa"), justificativa)
    except ValueError as exc:
        raise EntradaErro(str(exc)) from None
    agora = clock.now()
    originais = env["estoque.movimento"].search(Filter.and_(Filter.eq("origem_id", nota.id), Filter.eq("tipo", "entrada")),
                                                limit=10000)
    env["estoque.movimento"]._registrar_lote([
        {"ponto_id": m.ponto_id, "produto_id": m.produto_id, "tipo": "estorno", "quantidade": -_d(m.quantidade),
         "custo_unitario": m.custo_unitario, "lote": m.lote, "fabricacao": m.fabricacao, "validade": m.validade,
         "origem": "nfe_entrada_estorno", "origem_id": nota.id, "chave": nota.chave, "estornado_de": m.id,
         "criado_em": agora} for m in originais])
    env["entrada.parcela"].search(Filter.and_(Filter.eq("nota_id", nota.id), Filter.eq("situacao", "aberta"))).write(
        {"situacao": "cancelada"})
    from mooduo.addons.mooduo_fatura.servico import desfazer_entrada

    desfazer_entrada(env, nota, justificativa=texto)
    if texto:
        registrar_justificativa(env, modelo="entrada.nota", registro_id=nota.id, acao="estornar", texto=texto)
    if nota.movimento_id:                                  # a dívida deixou de existir: parcelas abertas não podem ser pagas
        env["fin.parcela"].search(Filter.and_(Filter.eq("movimento_id", nota.movimento_id),
                                              Filter.eq("situacao", "aberta")), limit=1000).write({"situacao": "cancelada"})
    nota.write({"estado": "estornada"})
    from . import conferencia

    conferencia.marcar(env, nota, "estornada")
    return env["entrada.nota"].browse([nota.id])
