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
    forn = P.create(vals)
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
    return item


def desfazer_vinculo(env, nota, item):
    _so_rascunho(nota)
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


def cadastrar_produto_do_item(env, nota, item, *, sku: str | None = None):
    """Cria o produto a partir do item da nota e já liga."""
    _so_rascunho(nota)
    P = env["core.produto"]
    vals = {"sku": (sku or item.codigo_fornecedor or f"NFE-{nota.numero}-{item.n}").strip().upper(),
            "nome": (item.descricao or "").strip() or f"Item {item.n}", "gtin": item.gtin or None}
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
    vals = {k: v for k, v in vals.items() if v is not None and k in P._fields}
    prod = P.create(vals)
    return vincular_produto(env, nota, item, prod.id)


def cadastrar_todos_os_produtos(env, nota) -> dict:
    """Cadastra de uma vez todos os itens sem produto. Devolve {criados, vinculados, erros}."""
    _so_rascunho(nota)
    P = env["core.produto"]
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
            sku = (it.codigo_fornecedor or f"NFE-{nota.numero}-{it.n}").strip().upper()
            if P.search(Filter.eq("sku", sku), limit=1):
                sku = f"NFE-{nota.numero}-{it.n}"
            if P.search(Filter.eq("sku", sku), limit=1):
                res["erros"].append(f"Item {it.n}: já existe um produto com o código {sku}.")
                continue
            cadastrar_produto_do_item(env, nota, it, sku=sku)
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
    return item


def recalcular_item(env, nota, item) -> None:
    """Quantidade do estoque, custo unitário (com IPI, ST e rateios) e preços sugeridos."""
    item = env["entrada.item"].browse([item.id])
    mult = _d(item.qtd_embalagem, Decimal("1")) if item.conversao == "multiplicar" else Decimal("1")
    qtd = _d(item.qtd_comprada) * mult
    imp = item.impostos or {}
    ipi = _d(((imp.get("ipi") or {}).get("valor")))
    st = _d(((imp.get("icms") or {}).get("st_valor")))
    total = _d(item.valor_total) - _d(item.desconto) + ipi + st + _d(item.frete_rateado) + _d(item.outras_rateado)
    custo = (total / qtd) if qtd > 0 else None
    vals = {"qtd_estoque": qtd, "custo_unitario": custo}
    prod = env["core.produto"].browse([item.produto_id]) if item.produto_id else None
    if prod and custo is not None:
        if item.preco_recalculado and (item.margem_varejo is not None or item.margem_atacado is not None):
            vals.update(_precos_pelas_margens(prod, custo, item.margem_varejo, item.margem_atacado))
        else:
            vals.update(_sugerir(prod, custo))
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


def _sugerir(prod, custo: Decimal) -> dict:
    """Preço de venda sugerido: custo × (1 + margem). Sem margem cadastrada, mantém o preço de hoje."""
    row = prod._records[0]
    out = {}
    for tipo, margem_campo, atual, alvo in (("varejo", "margem_varejo", "preco_base", "varejo_sugerido"),
                                            ("atacado", "margem_atacado", "preco_atacado", "atacado_sugerido")):
        margem = _d(row.get(margem_campo))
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
    """CFOP de entrada do CFOP do fornecedor: a regra cadastrada, ou 5→1, 6→2, 7→3."""
    codigo = _cfop4(cfop_xml)
    if not codigo:
        return None
    if "entrada.cfop_regra" in env:
        regras = [r for r in env["entrada.cfop_regra"].search(Filter.and_(
            Filter.eq("cfop_saida", codigo), Filter.eq("ativo", True))) if r.cfop_entrada]
        propria = next((r for r in regras if r.company_id == env.company_id), None)
        compartilhada = next((r for r in regras if r.company_id is None), None)
        escolha = propria or compartilhada
        if escolha:
            return _cfop4(escolha.cfop_entrada)
    troca = {"5": "1", "6": "2", "7": "3"}
    if codigo[0] in troca:
        return troca[codigo[0]] + codigo[1:]
    return None


def _preencher_cfop_item(env, item) -> None:
    item = env["entrada.item"].browse([item.id])
    if not item or (item.cfop_entrada or "").strip():
        return
    destino = None
    if item.produto_id:
        prod = env["core.produto"].browse([item.produto_id])
        if prod and _tem(prod, "cfop_entrada"):
            destino = _cfop4(prod.cfop_entrada)
    if not destino:
        destino = cfop_de_entrada(env, item.cfop_xml)
    if destino:
        item.write({"cfop_entrada": destino})


def aplicar_cfop(env, nota) -> None:
    """Preenche o CFOP de entrada da nota e dos itens que ainda estão vazios."""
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
                 "tipo_conta", "grupo_despesa", "subgrupo_despesa", "ponto_id", "rateio_frete_modo", "rateio_frete",
                 "rateio_outras_modo", "rateio_outras", "atualizar_cadastro", "atualizar_ncm", "atualizar_cest",
                 "atualizar_precos", "fatura_adiada"}
    ruim = set(opcoes) - permitido
    if ruim:
        raise EntradaErro(f"Opção desconhecida: {', '.join(sorted(ruim))}")
    antes = nota.cfop_entrada or None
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
def pendencias(env, nota) -> list[str]:
    out = []
    if not nota.fornecedor_id:
        out.append("Fornecedor sem vínculo: vincule ou cadastre o emitente da nota.")
    if not (nota.cfop_entrada or "").strip():
        out.append("CFOP de entrada vazio: informe o CFOP com que a empresa lança esta nota.")
    if not nota.ponto_id:
        out.append("Ponto de estoque não escolhido.")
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
    env["estoque.movimento"].create_batch(movs)
    for it in itens:
        _atualizar_produto(env, nota, it)
        _gravar_vinculo_fornecedor(env, nota, it)
    nota.write({"estado": "confirmada", "confirmado_em": agora})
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
    prod = env["core.produto"].browse([it.produto_id])
    vals = {}
    if nota.atualizar_precos and it.custo_unitario is not None:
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
    """Duplicatas do XML viram parcelas ligadas à chave. Se a chave já tem parcela, devolve a existente."""
    P = env["entrada.parcela"]
    out = []
    for dup in nota.duplicatas or []:
        numero = (dup.get("numero") or "").strip() or str(len(out) + 1)
        ja = P.search(Filter.and_(Filter.eq("chave", nota.chave), Filter.eq("numero", numero)), limit=1)
        if ja:
            out.append(ja)
            continue
        out.append(P.create({"nota_id": nota.id, "chave": nota.chave, "numero": numero,
                             "vencimento": _date(dup.get("vencimento")), "valor": _d(dup.get("valor")),
                             "fornecedor_id": nota.fornecedor_id, "grupo_despesa": nota.grupo_despesa,
                             "subgrupo_despesa": nota.subgrupo_despesa, "tipo_conta": nota.tipo_conta,
                             "criado_em": clock.now()}))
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
def estornar(env, nota):
    nota = env["entrada.nota"].browse([nota.id])
    if nota.estado != "confirmada":
        raise EntradaErro("Só uma nota confirmada pode ser estornada.")
    agora = clock.now()
    originais = env["estoque.movimento"].search(Filter.and_(Filter.eq("origem_id", nota.id), Filter.eq("tipo", "entrada")),
                                                limit=10000)
    env["estoque.movimento"].create_batch([
        {"ponto_id": m.ponto_id, "produto_id": m.produto_id, "tipo": "estorno", "quantidade": -_d(m.quantidade),
         "custo_unitario": m.custo_unitario, "lote": m.lote, "fabricacao": m.fabricacao, "validade": m.validade,
         "origem": "nfe_entrada_estorno", "origem_id": nota.id, "chave": nota.chave, "estornado_de": m.id,
         "criado_em": agora} for m in originais])
    env["entrada.parcela"].search(Filter.and_(Filter.eq("nota_id", nota.id), Filter.eq("situacao", "aberta"))).write(
        {"situacao": "cancelada"})
    from mooduo.addons.mooduo_fatura.servico import desfazer_entrada

    desfazer_entrada(env, nota)
    nota.write({"estado": "estornada"})
    from . import conferencia

    conferencia.marcar(env, nota, "estornada")
    return env["entrada.nota"].browse([nota.id])
