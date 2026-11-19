"""Do pedido de venda à NF-e: monta a nota com os dados fiscais do cadastro e calcula IBS/CBS.

Fontes (nada digitado de novo):
* emitente: cadastro da empresa; destinatário: cadastro do cliente (``core.parceiro``);
* itens: produto (NCM, CEST, CFOP de saída, origem, CST/alíquota de ICMS, CST/alíquota de PIS e COFINS);
* IBS/CBS: CST e cClassTrib do produto, CBS do produto, **alíquota do IBS do estado e do município de destino**
  (Cadastros › Estados/Cidades) e as reduções do produto.

Regras desta versão (levantam erro explícito quando não cobertas, em vez de adivinhar):
* IBS/CBS é OBRIGATÓRIO quando o pacote vigente é o da Reforma Tributária (PL_010h, matriz de versões) e o emitente é
  CRT 3: item sem CST/cClassTrib/CBS, ou estado/município sem alíquota de IBS cadastrada, bloqueia a emissão. Para
  CRT 1/2 o grupo não é gerado (o Simples usa grupo próprio, ainda não suportado).
* O destino do IBS é o município do cliente (``municipio_ibge``); sem isso, o da empresa.
* Venda interestadual: CFOP 5xxx vira 6xxx, ``idDest`` 2 e ICMS 00 usa a alíquota interestadual do estado de destino;
  consumidor final não contribuinte (DIFAL) NÃO é suportado.
* Desconto do pedido é rateado nos itens (compõe com o desconto do item).
"""

from __future__ import annotations

import datetime as dt
from decimal import ROUND_HALF_UP, Decimal

from mooduo.addons.mooduo_settings.pagamento import CODIGO_NFE
from mooduo.orm import Filter

from .emissor.nfe import builder as B
from .emissor.nucleo.erros import ErroFiscal
from .emissor.nucleo.matriz import pacote_vigente

ZERO = Decimal("0")
CEM = Decimal("100")
CENT = Decimal("0.01")


class DadoFiscalAusente(ErroFiscal):
    """Falta cadastro para emitir (produto sem CST, estado sem IBS...). A mensagem diz onde corrigir."""
    codigo = "dado_fiscal_ausente"


def _d(v, padrao=ZERO) -> Decimal:
    """Decimal tolerante ao texto do cadastro: "17,5", "17.5%", " 12 "."""
    if v in (None, ""):
        return padrao
    if isinstance(v, Decimal):
        return v
    s = str(v).strip().replace("%", "").replace(",", ".")
    try:
        return Decimal(s)
    except ArithmeticError:
        raise DadoFiscalAusente(f"valor numérico inválido no cadastro fiscal: {v!r}") from None


def _digitos(v) -> str:
    return "".join(c for c in str(v or "") if c.isdigit())


def _reg(env, modelo: str, rid):
    if not rid:
        return {}
    rec = env[modelo].browse([rid])
    return dict(rec._records[0]) if rec else {}


def ibscbs_obrigatorio(crt: int, dia: dt.date) -> bool:
    return int(crt) == 3 and pacote_vigente("nfe", dia).id == "PL_010h"


def aliquotas_ibs(env, uf: str, municipio_ibge: str) -> tuple[Decimal, Decimal]:
    """(IBS estadual %, IBS municipal %) do destino; levanta se o cadastro não tem a alíquota."""
    est = env["clientes.estado"].search(Filter.eq("codigo", uf), limit=1)
    p_uf = dict(est._records[0]).get("ibs_aliquota") if est else None
    if p_uf is None:
        raise DadoFiscalAusente(f"O estado {uf} não tem a alíquota do IBS estadual cadastrada "
                                "(Cadastros › Estados › Alíquota do IBS estadual).")
    cid = env["clientes.cidade"].search(Filter.eq("codigo_ibge", municipio_ibge), limit=1)
    p_mun = dict(cid._records[0]).get("ibs_aliquota") if cid else None
    if p_mun is None:
        raise DadoFiscalAusente(f"O município {municipio_ibge} não tem a alíquota do IBS municipal cadastrada "
                                "(Cadastros › Cidades › Alíquota do IBS municipal).")
    return _d(p_uf), _d(p_mun)


def _opc(v) -> Decimal | None:
    """Percentual opcional: vazio ou zero = sem redução."""
    d = _d(v, None)
    return d if d else None


def _ibs_cbs_do_produto(env, prod: dict) -> dict:
    """Dados de IBS/CBS do produto; o que o produto não tem vem do NCM (o produto só os herda do grupo de tributação).

    No NCM a redução do IBS é única (vale para o estado e para o município)."""
    ncm = _reg(env, "fiscal.ncm", prod.get("ncm_id"))

    def pega(campo, campo_ncm=None):
        v = prod.get(campo)
        return v if v not in (None, "") else ncm.get(campo_ncm or campo)

    red_ibs_ncm = ncm.get("ibs_reducao_percentual")
    return {"cst": pega("ibs_cbs_cst"), "classe": pega("ibs_cbs_classe_tributaria"),
            "cbs": _d(pega("cbs_percentual"), None), "red_cbs": _opc(pega("cbs_reducao_percentual")),
            "red_uf": _opc(prod.get("ibs_uf_reducao_percentual") or red_ibs_ncm),
            "red_mun": _opc(prod.get("ibs_municipio_reducao_percentual") or red_ibs_ncm)}


def proximo_numero(env, documento: str, serie: int) -> int:
    """Próximo número da série (sob trava, para duas emissões simultâneas não pegarem o mesmo)."""
    env.conn.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (f"fiscal:{env.company_id}:{documento}:{serie}",))
    row = env.conn.execute("SELECT COALESCE(MAX(numero), 0) FROM fiscal_emitido WHERE company_id=%s AND documento=%s "
                           "AND serie=%s", (env.company_id, documento, serie)).fetchone()
    return int(row[0]) + 1


def _destinatario(parceiro: dict, empresa_uf: str) -> tuple[B.Destinatario | None, str, str]:
    """(destinatário, UF de destino, município IBGE de destino)."""
    if not parceiro:
        return None, empresa_uf, ""
    doc = _digitos(parceiro.get("cpf_cnpj"))
    if len(doc) not in (11, 14):
        raise DadoFiscalAusente(f"O cliente {parceiro.get('nome')} precisa de CPF ou CNPJ válido para a NF-e.")
    uf = (parceiro.get("estado") or empresa_uf or "").upper()
    ie = (parceiro.get("inscricao_estadual") or "").strip().upper()
    if len(doc) == 14 and ie and ie != "ISENTO":
        ind, ie_num = 1, _digitos(ie)
    elif len(doc) == 14 and ie == "ISENTO":
        ind, ie_num = 2, ""
    else:
        ind, ie_num = 9, ""
    mun = _digitos(parceiro.get("municipio_ibge"))
    end = None
    if parceiro.get("logradouro") and mun:
        end = B.Endereco(parceiro["logradouro"], parceiro.get("numero") or "S/N", parceiro.get("bairro") or "",
                         mun, parceiro.get("cidade") or "", uf, _digitos(parceiro.get("cep")),
                         parceiro.get("complemento") or "")
    return B.Destinatario(doc, parceiro["nome"], end, ind_ie=ind, ie=ie_num, email=parceiro.get("email") or ""), uf, mun


def _icms(prod: dict, base: Decimal, crt: int, interestadual: bool, aliq_inter: Decimal | None) -> dict:
    cst = str(prod.get("icms_cst_csosn") or "")
    orig = str(prod.get("origem_mercadoria") or "0")
    nome = prod.get("nome")
    if not cst:
        raise DadoFiscalAusente(f"O produto {nome} não tem CST/CSOSN do ICMS de saída (Produto › Tributação de Saída).")
    if cst == "00":
        aliq = aliq_inter if interestadual else _d(prod.get("icms_aliquota"), None)
        if aliq is None:
            raise DadoFiscalAusente(f"O produto {nome} (ICMS 00) não tem a alíquota do ICMS"
                                    + (" interestadual do estado de destino." if interestadual else "."))
        return {"cst": "00", "orig": orig, "base": base, "aliquota": aliq,
                "valor": (base * aliq / CEM).quantize(CENT, ROUND_HALF_UP)}
    if cst in ("40", "41", "50", "60", "102", "500"):
        return {"cst": cst, "orig": orig}
    raise NotImplementedError(f"ICMS CST/CSOSN {cst} do produto {nome}: ainda não suportado pelo emissor")


def _pis_cofins(prod: dict, base: Decimal, tributo: str) -> dict:
    cst = str(prod.get(f"{tributo}_cst_saida") or "")
    if not cst:
        raise DadoFiscalAusente(f"O produto {prod.get('nome')} não tem o CST do {tributo.upper()} de saída.")
    if cst in ("01", "02") or ("49" <= cst <= "99"):
        aliq = _d(prod.get(f"{tributo}_percentual_saida"))
        return {"cst": cst, "base": base, "aliquota": aliq, "valor": (base * aliq / CEM).quantize(CENT, ROUND_HALF_UP)}
    return {"cst": cst}


def montar_nota_da_venda(env, pedido_id, *, serie: int = 1, modelo: int = 55, emissao: dt.datetime | None = None,
                         numero: int | None = None) -> B.NotaFiscal:
    from .servico import emitente_da_empresa

    pedido = _reg(env, "venda.pedido", pedido_id)
    if not pedido:
        raise DadoFiscalAusente("Pedido de venda não encontrado.")
    emissao = emissao or dt.datetime.now().astimezone()
    emit = emitente_da_empresa(env)
    faltam = [r for r, v in (("Endereço", emit.endereco.logradouro), ("Bairro", emit.endereco.bairro),
                             ("CEP", emit.endereco.cep), ("Código IBGE da cidade", emit.endereco.cod_municipio),
                             ("Cidade", emit.endereco.municipio), ("CNPJ", emit.cnpj)) if not v]
    if faltam:
        raise DadoFiscalAusente("O cadastro da empresa está incompleto para a NF-e: falta " + ", ".join(faltam)
                                + " (Configurações › Empresas).")
    emit_uf = emit.endereco.uf
    parceiro = _reg(env, "core.parceiro", pedido.get("parceiro_id"))
    dest, uf_dest, mun_dest = _destinatario(parceiro, emit_uf)
    interestadual = uf_dest != emit_uf
    mun_dest = mun_dest or emit.endereco.cod_municipio

    obrigatorio = ibscbs_obrigatorio(emit.crt, emissao.date())
    gera_ibscbs = int(emit.crt) == 3 and pacote_vigente("nfe", emissao.date()).id == "PL_010h"
    p_uf = p_mun = None
    if gera_ibscbs:
        p_uf, p_mun = aliquotas_ibs(env, uf_dest, mun_dest)

    aliq_inter = None
    if interestadual:
        est = env["clientes.estado"].search(Filter.eq("codigo", uf_dest), limit=1)
        aliq_inter = _d(dict(est._records[0]).get("aliquota_interestadual"), None) if est else None
        if dest and dest.ind_ie == 9:
            raise NotImplementedError("venda interestadual a consumidor final não contribuinte (DIFAL) ainda não é suportada")

    itens = list(env["venda.item"].search(Filter.eq("pedido_id", pedido_id), order="sequencia"))
    if not itens:
        raise DadoFiscalAusente("O pedido não tem itens.")
    desc_pedido = _d(pedido.get("desconto_percentual"))
    out: list[B.Item] = []
    for it in itens:
        i = dict(it._records[0])
        prod = _reg(env, "core.produto", i.get("produto_id"))
        if not prod:
            raise DadoFiscalAusente(f"O item {i.get('descricao')!r} não tem produto cadastrado: a NF-e exige NCM e CFOP.")
        nome = prod.get("nome")
        ncm = _reg(env, "fiscal.ncm", prod.get("ncm_id")).get("codigo")
        if not ncm:
            raise DadoFiscalAusente(f"O produto {nome} não tem NCM.")
        cfop = str(prod.get("cfop_saida") or "")
        if not cfop:
            raise DadoFiscalAusente(f"O produto {nome} não tem o CFOP de saída.")
        if interestadual and cfop.startswith("5"):
            cfop = "6" + cfop[1:]
        qtd, preco = _d(i.get("quantidade")), _d(i.get("preco_unitario"))
        bruto = (qtd * preco).quantize(CENT, ROUND_HALF_UP)
        fator = (1 - _d(i.get("desconto")) / CEM) * (1 - desc_pedido / CEM)
        liquido = (bruto * fator).quantize(CENT, ROUND_HALF_UP)
        desconto = bruto - liquido
        cest = _reg(env, "fiscal.cest", prod.get("cest_id")).get("codigo") or ""

        ib = None
        if gera_ibscbs:
            f = _ibs_cbs_do_produto(env, prod)
            if not (f["cst"] and f["classe"]) or f["cbs"] is None:
                if obrigatorio:
                    raise DadoFiscalAusente(
                        f"O produto {nome} não tem CST, cClassTrib e alíquota da CBS do IBS/CBS; a NF-e exige esses "
                        "dados (Produto › Reforma tributária, ou o NCM/grupo de tributação).")
            else:
                ib = B.calcular_ibscbs(liquido, p_uf, p_mun, f["cbs"], cst=str(f["cst"]), c_class_trib=str(f["classe"]),
                                       red_uf=f["red_uf"], red_mun=f["red_mun"], red_cbs=f["red_cbs"])
        out.append(B.Item(
            codigo=str(prod.get("sku") or prod.get("codigo_interno") or prod["id"]), descricao=i.get("descricao") or nome,
            ncm=_digitos(ncm), cfop=cfop, unidade=(prod.get("uom") or "UN").upper()[:6], quantidade=qtd,
            valor_unitario=preco, cest=_digitos(cest), ean=_digitos(prod.get("gtin")) or "SEM GTIN", desconto=desconto,
            icms=_icms(prod, liquido, int(emit.crt), interestadual, aliq_inter),
            pis=_pis_cofins(prod, liquido, "pis"), cofins=_pis_cofins(prod, liquido, "cofins"), ibscbs=ib))

    total = sum((it.valor_produto - it.desconto for it in out), ZERO)
    forma = _reg(env, "pgto.forma", pedido.get("forma_pagamento_id"))
    t_pag = CODIGO_NFE.get(forma.get("tipo") or "outros", "99")
    return B.NotaFiscal(
        emitente=emit, itens=out, pagamentos=[B.Pagamento(t_pag, total, "OUTROS" if t_pag == "99" else "")],
        numero=numero or proximo_numero(env, "nfce" if modelo == 65 else "nfe", serie), serie=serie, modelo=modelo,
        destinatario=dest, emissao=emissao, id_dest=2 if interestadual else 1,
        ind_final=1 if (not dest or dest.ind_ie == 9) else 0, cod_municipio_ibs=mun_dest if gera_ibscbs else "",
        informacao_complementar=(pedido.get("observacao") or "")[:2000])


def emitir_venda(env, pedido_id, *, serie: int = 1, permitir_producao: bool = False, em=None):
    """Emite a NF-e do pedido de venda (habilitação, certificado e ambiente pelas travas do ``servico``).

    Não emite duas vezes o mesmo pedido: se já há NF-e autorizada ligada a ele, devolve a existente."""
    from . import servico
    from .repositorio import RepositorioBanco

    servico.exigir_habilitado(env, "nfe")
    existente = env["fiscal.emitido"].search(Filter.and_(Filter.eq("origem_modelo", "venda.pedido"),
                                                         Filter.eq("origem_id", str(pedido_id)),
                                                         Filter.eq("situacao", "autorizada")), limit=1)
    if existente:
        r = dict(existente._records[0])
        raise ErroFiscal(f"O pedido já tem a NF-e {r['serie']}/{r['numero']} autorizada (chave {r['chave']}).")
    nf = montar_nota_da_venda(env, pedido_id, serie=serie, modelo=55,
                              emissao=dt.datetime.combine(em, dt.time(12), tzinfo=dt.timezone.utc) if em else None)
    resultado = servico.emitir_nfe(env, nf, permitir_producao=permitir_producao, em=em,
                                   origem=("venda.pedido", str(pedido_id)))
    return resultado
