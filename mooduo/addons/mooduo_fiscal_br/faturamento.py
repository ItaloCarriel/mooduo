"""Da fatura de cliente (ou do pedido de venda) à NF-e: monta a nota com os dados fiscais do cadastro e calcula IBS/CBS.

Fontes (nada digitado de novo):
* emitente: cadastro da empresa; destinatário: cadastro do cliente (``core.parceiro``);
* itens: produto (NCM, CEST, CFOP de saída, origem, CST/alíquota de ICMS, CST/alíquota de PIS e COFINS);
* IBS/CBS: CST e cClassTrib do produto, CBS do produto, **alíquota do IBS do estado e do município de destino**
  (Cadastros › Estados/Cidades) e as reduções do produto.

Regras desta versão (levantam erro explícito quando não cobertas, em vez de adivinhar):
* IBS/CBS é OBRIGATÓRIO quando o pacote vigente na data de emissão tem leiaute da Reforma Tributária
  (``nivel_rtc >= 1`` na matriz de versões: PL_010h, PL_010i e os seguintes; nunca pelo NOME do pacote) e o emitente é
  CRT 3: item sem CST/cClassTrib/CBS, ou estado/município sem alíquota de IBS cadastrada, bloqueia a emissão. Para
  CRT 1/2 o grupo não é gerado (o Simples usa grupo próprio, ainda não suportado).
* O destino do IBS é o município do cliente (``municipio_ibge``); sem isso, o da empresa.
* Venda interestadual: CFOP 5xxx vira 6xxx, ``idDest`` 2 e ICMS 00 usa a alíquota interestadual do estado de destino;
  consumidor final não contribuinte (DIFAL) NÃO é suportado.
* Redução da base do ICMS (regime normal): CST 20 com ``pRedBC``, base reduzida e ICMS sobre ela, só em operação INTERNA
  (a redução do Anexo II do RICMS/RO é da operação interna; na interestadual a nota sai em CST 00 pela alíquota
  interestadual cheia). CST 00 com percentual de redução no produto sai como 20. CST 20 sem percentual trava a emissão.
  No Simples (CRT 1/2/4) a redução não existe: o CSOSN fica 102 (20 → 102, ver ``cst_csosn.py``). CST 70/10 (ST) segue
  não suportado, como antes.
* Fatura: só as linhas de produto entram na NF-e (o desconto já é o efetivo da linha). Pedido: o desconto do pedido
  compõe com o do item, como na fatura.
"""

from __future__ import annotations

import datetime as dt
import logging
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from mooduo import clock
from mooduo.addons.mooduo_settings.models import get_values
from mooduo.addons.mooduo_settings.pagamento import CODIGO_NFE
from mooduo.orm import Filter

from .emissor.nfe import builder as B
from .emissor.nucleo.erros import ErroConfiguracao, ErroFiscal
from .emissor.nucleo.matriz import NIVEL_RTC_IBSCBS, inicio_ibscbs, pacote_vigente

log = logging.getLogger(__name__)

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


# IBS/CBS obrigatórios em produção para o CRT 3 (início do PL_010h). Rede de segurança da guarda abaixo: mesmo que
# uma matriz trocada não tenha nenhum pacote com nivel_rtc >= 1, depois desta data o CRT 3 não sai sem o grupo.
INICIO_IBSCBS_CRT3 = dt.date(2026, 8, 3)


def _ibscbs_ligado(crt, dia: dt.date, documento: str = "nfe") -> bool:
    """CRT 3 + pacote vigente DO DOCUMENTO (``nfe`` ou ``nfce``) com leiaute da RTC (``nivel_rtc >= NIVEL_RTC_IBSCBS``).
    Se o CRT é 3, a data já passou do início do IBS/CBS e o pacote vigente NÃO tem o leiaute, levanta
    :class:`ErroConfiguracao` (erro alto) em vez de emitir a nota sem o grupo IBS/CBS em silêncio. A NFC-e pergunta
    o pacote de ``nfce`` (a carga da matriz garante que nfe e nfce viram no mesmo dia e nível)."""
    if int(crt) != 3:
        return False
    if documento not in ("nfe", "nfce"):
        raise ErroConfiguracao(f"guarda do IBS/CBS só vale para nfe/nfce, não {documento!r}")
    p = pacote_vigente(documento, dia)
    if (p.nivel_rtc or 0) >= NIVEL_RTC_IBSCBS:
        return True
    inicio = min(filter(None, (inicio_ibscbs(documento), INICIO_IBSCBS_CRT3)))
    if dia >= inicio:
        raise ErroConfiguracao(
            f"pacote vigente sem leiaute IBS/CBS: em {dia:%d/%m/%Y} a matriz de versões aponta {p.id} "
            f"(nivel_rtc={p.nivel_rtc}) e o emitente é CRT 3, que precisa do grupo IBS/CBS desde "
            f"{inicio:%d/%m/%Y}. Corrija a matriz (emissor/config/matriz_versoes.yaml ou MOODUO_FISCAL_MATRIZ); "
            "a nota não foi emitida.")
    return False


def ibscbs_obrigatorio(crt: int, dia: dt.date, documento: str = "nfe") -> bool:
    return _ibscbs_ligado(crt, dia, documento)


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
    proximo = int(row[0]) + 1
    inicial = _SERIE_DO_PDV["numero_inicial"]
    if documento == "nfce" and inicial is not None:         # o caixa dono da série pode ter começado em outro número
        proximo = max(proximo, inicial(env, serie))
    return proximo


_SERIE_DO_PDV: dict = {"da_venda": None, "numero_inicial": None}


def registrar_serie_pdv(da_venda, numero_inicial) -> None:
    """O PDV diz em que série cada venda sai (a do caixa) e em que número a série começa.
    O fiscal não conhece o PDV: é o PDV quem se registra aqui quando está carregado."""
    _SERIE_DO_PDV.update(da_venda=da_venda, numero_inicial=numero_inicial)


def serie_padrao(env, documento: str) -> int:
    if documento == "nfce":
        from mooduo.addons.mooduo_settings.models import get_values

        return int(get_values(env, ["fiscal.serie_nfce"])["fiscal.serie_nfce"] or 1)
    return 1


def numero_da_origem(env, origem: tuple[str, str], documento: str, serie: int) -> tuple[int, int]:
    """Uma fatura (ou pedido) guarda o número na primeira tentativa; rejeição reutiliza, não pega o próximo.

    Como no Odoo: o documento fiscal nasce com a sequência e o erro não consome outro número. NF-e e NFC-e
    têm séries independentes."""
    from .models import DOCUMENTOS

    recs = env["fiscal.emitido"].search(Filter.and_(
        Filter.eq("origem_modelo", origem[0]), Filter.eq("origem_id", origem[1]),
        Filter.eq("documento", documento)))
    candidatos = []
    for rec in recs:
        d = dict(rec._records[0])
        if d["situacao"] == "autorizada":
            nome = dict(DOCUMENTOS).get(documento, documento)
            raise ErroFiscal(
                f"Já existe a {nome} {d['serie']}/{d['numero']} autorizada para este documento (chave {d['chave']}).")
        if d.get("numero") and d["situacao"] != "retorno_desconhecido":
            candidatos.append(d)
    # R3-d (Fiscal): a contingência (tpEmis 9) tem número próprio, diferente do da normal transmitida sem retorno
    # (AS 19/16 cl. 11ª §2º I). Quem reaproveita o número é a contingência rejeitada, e a normal que nunca saiu.
    reservado = next((d for d in candidatos if (d.get("tp_emis") or 1) == 9), None) or (candidatos[0] if candidatos else None)
    if reservado:
        return int(reservado["numero"]), int(reservado.get("serie") or serie)
    return proximo_numero(env, documento, serie), serie


def _ibge_do_cliente(env, parceiro: dict, uf: str) -> str:
    """Código IBGE da cidade do cliente: campo próprio; senão a relação Cidade; senão a cidade escrita + UF (só se for única)."""
    ibge = _digitos(parceiro.get("municipio_ibge"))
    if len(ibge) == 7:
        return ibge
    if parceiro.get("cidade_id"):
        c = _reg(env, "clientes.cidade", parceiro["cidade_id"])
        if len(_digitos(c.get("codigo_ibge"))) == 7:
            return _digitos(c["codigo_ibge"])
    nome = (parceiro.get("cidade") or "").strip()
    if nome and uf:
        est = env["clientes.estado"].search(Filter.eq("codigo", uf), limit=1)
        if est:
            achadas = list(env["clientes.cidade"].search(Filter.and_(Filter.eq("estado_id", est._records[0]["id"]),
                                                                      Filter.ilike("nome", nome))))
            exatas = [c for c in achadas if str(dict(c._records[0])["nome"]).strip().lower() == nome.lower()]
            if len(exatas) == 1:
                return _digitos(dict(exatas[0]._records[0]).get("codigo_ibge"))
    return ""


def _documento_nfce_valido(doc: str) -> bool:
    """CPF (11) ou CNPJ (14) com o dígito verificador certo; o consumidor padrão 000.000.000-00 não conta."""
    from mooduo.addons.mooduo_core.documentos import cnpj_valido, cpf_valido

    return bool(doc.strip("0")) and ((len(doc) == 11 and cpf_valido(doc)) or (len(doc) == 14 and cnpj_valido(doc)))


def _conferir_documento_nfce(doc: str, nome=None) -> None:
    """CPF/CNPJ que vai no dest da NFC-e precisa ter o dígito verificador certo (a SEFAZ rejeita o resto)."""
    if not _documento_nfce_valido(doc):
        quem = f" do cliente {nome}" if nome else ""
        raise DadoFiscalAusente(f"O CPF/CNPJ{quem} é inválido (dígito verificador): corrija antes de emitir a NFC-e.")


def _destinatario(env, parceiro: dict, empresa_uf: str, modelo: int = 55,
                  emit_doc: str = "") -> tuple[B.Destinatario | None, str, str]:
    """(destinatário, UF de destino, município IBGE de destino). Na NF-e o endereço é OBRIGATÓRIO (rejeição 726); na
    NFC-e o consumidor é opcional e só identifica CPF/CNPJ e nome.

    NFC-e: o documento digitado no caixa já chega conferido (montar_nota_do_pdv). CPF/CNPJ inválido no CADASTRO do
    cliente não derruba a nota de venda já paga: a nota sai sem dest (o caixa avisa para corrigir o cadastro; acima do
    limite de identificação a montagem já barrou). Sem nome, o xNome é omitido (nunca um nome inventado)."""
    if modelo == 65:
        p = parceiro or {}
        doc = _digitos(p.get("cpf_cnpj"))
        if not (len(doc) in (11, 14) and _documento_nfce_valido(doc)):   # 000.000.000-00 / inválido: sem dest
            return None, empresa_uf, ""
        if emit_doc and doc == emit_doc:
            raise DadoFiscalAusente("O CNPJ do comprador é o mesmo da loja que emite a nota (a SEFAZ rejeita: 220). "
                                    "Corrija o documento da venda.")
        nome = (p.get("nome") or "").strip()
        if "*" in nome:                            # nome de cadastro automático com o documento mascarado: não é nome
            nome = ""
        return B.Destinatario(doc, nome, None, ind_ie=9), empresa_uf, ""
    if not parceiro:
        return None, empresa_uf, ""
    nome = parceiro.get("nome")
    doc = _digitos(parceiro.get("cpf_cnpj"))
    if len(doc) not in (11, 14):
        raise DadoFiscalAusente(f"O cliente {nome} precisa de CPF ou CNPJ válido para a NF-e.")
    uf = (parceiro.get("estado") or "").upper()
    mun = _ibge_do_cliente(env, parceiro, uf)
    cep = _digitos(parceiro.get("cep"))
    faltam = [r for r, v in (("Endereço", parceiro.get("logradouro")), ("Bairro", parceiro.get("bairro")),
                             ("Estado", uf), ("Cidade (com código IBGE)", mun), ("CEP", cep)) if not v]
    if faltam:
        raise DadoFiscalAusente(f"O cadastro do cliente {nome} está incompleto para a NF-e: falta " + ", ".join(faltam)
                                + " (Clientes › aba Endereço).")
    ie = (parceiro.get("inscricao_estadual") or "").strip().upper()
    if len(doc) == 14 and ie and ie != "ISENTO":
        ind, ie_num = 1, _digitos(ie)
    elif len(doc) == 14 and ie == "ISENTO":
        ind, ie_num = 2, ""
    else:
        ind, ie_num = 9, ""
    end = B.Endereco(parceiro["logradouro"], parceiro.get("numero") or "S/N", parceiro["bairro"], mun,
                     parceiro.get("cidade") or "", uf, cep, parceiro.get("complemento") or "")
    return B.Destinatario(doc, nome, end, ind_ie=ind, ie=ie_num, email=parceiro.get("email") or ""), uf, mun


def _alinhar_icms_ao_crt(env, prod: dict, crt: int) -> dict:
    """Converte CST ↔ CSOSN conforme o CRT da empresa. Se não houver equivalência, trava com mensagem clara."""
    from mooduo.addons.mooduo_catalogo.cst_csosn import alinhar_cst_csosn, familia_compativel, mensagem_incompativel

    cst = str(prod.get("icms_cst_csosn") or "")
    if not cst:
        return prod
    novo = alinhar_cst_csosn(cst, crt)
    if novo and novo != cst:
        if prod.get("id") and "core.produto" in env:
            env["core.produto"].browse([prod["id"]]).write({"icms_cst_csosn": novo})
        prod = dict(prod)
        prod["icms_cst_csosn"] = novo
    elif novo is None and not familia_compativel(cst, crt):
        raise DadoFiscalAusente(mensagem_incompativel(cst, crt, prod.get("nome")))
    return prod


def _icms(prod: dict, base: Decimal, crt: int, interestadual: bool, aliq_inter: Decimal | None) -> dict:
    cst = str(prod.get("icms_cst_csosn") or "")
    orig = str(prod.get("origem_mercadoria") or "0")
    nome = prod.get("nome")
    if not cst:
        raise DadoFiscalAusente(f"O produto {nome} não tem CST/CSOSN do ICMS de saída (Produto › Tributação de Saída).")
    if cst in ("00", "20"):
        red = _d(prod.get("icms_reducao_base_percentual"), ZERO)
        if cst == "20" and red <= 0:
            raise DadoFiscalAusente(f"O produto {nome} tem CST 20 (redução da base do ICMS), mas não tem o percentual de "
                                    "redução (Produto › Tributação de Saída › Redução da base de cálculo do ICMS).")
        if red >= CEM:
            raise DadoFiscalAusente(f"O produto {nome}: a redução da base do ICMS vai de 0 a menos de 100%.")
        aliq = aliq_inter if interestadual else _d(prod.get("icms_aliquota"), None)
        if aliq is None:
            raise DadoFiscalAusente(f"O produto {nome} (ICMS {cst}) não tem a alíquota do ICMS"
                                    + (" interestadual do estado de destino." if interestadual else "."))
        if red <= 0 or interestadual:      # sem redução, ou operação interestadual: a redução é só da operação interna
            return {"cst": "00", "orig": orig, "base": base, "aliquota": aliq,
                    "valor": (base * aliq / CEM).quantize(CENT, ROUND_HALF_UP)}
        base_red = (base * (1 - red / CEM)).quantize(CENT, ROUND_HALF_UP)
        out = {"cst": "20", "orig": orig, "base": base_red, "base_cheia": base, "reducao_base": red, "aliquota": aliq,
               "valor": (base_red * aliq / CEM).quantize(CENT, ROUND_HALF_UP)}
        motivo = str(prod.get("desoneracao_motivo") or "")
        if motivo:                         # opcional: o motivo só sai se o produto o tiver cadastrado (Desoneração)
            if motivo not in ("3", "9", "12"):
                raise DadoFiscalAusente(f"O produto {nome}: o motivo da desoneração {motivo} não vale para o CST 20 "
                                        "(só 3, 9 ou 12).")
            out["valor_desonerado"] = max(ZERO, (base * aliq / CEM).quantize(CENT, ROUND_HALF_UP) - out["valor"])
            out["motivo_desoneracao"] = motivo
        return out
    if cst in ("40", "41", "50", "60", "101", "102", "103", "201", "202", "203", "300", "400", "500", "900"):
        return {"cst": cst, "orig": orig}
    raise NotImplementedError(f"ICMS CST/CSOSN {cst} do produto {nome}: ainda não suportado pelo emissor")


def _pis_cofins(prod: dict, base: Decimal, tributo: str) -> dict:
    cst = str(prod.get(f"{tributo}_cst_saida") or "")
    if not cst:
        raise DadoFiscalAusente(f"O produto {prod.get('nome')} não tem o CST do {tributo.upper()} de saída.")
    if cst == "03":            # por unidade de medida: falta o grupo PISQtde/COFINSQtde no XML
        raise DadoFiscalAusente(
            f"O produto {prod.get('nome')} está com CST 03 de {tributo.upper()} (alíquota por unidade de medida). "
            "O Mooduo ainda não emite nota com esse CST. Ajuste o cadastro ou fale com o Fiscal antes de emitir.")
    if cst in ("01", "02") or ("49" <= cst <= "99"):
        aliq = _d(prod.get(f"{tributo}_percentual_saida"))
        return {"cst": cst, "base": base, "aliquota": aliq, "valor": (base * aliq / CEM).quantize(CENT, ROUND_HALF_UP)}
    return {"cst": cst}


def _desconto_efetivo(item_pct, pedido_pct) -> Decimal:
    """Desconto do item composto com o do pedido (como a fatura faz)."""
    return (CEM * (1 - (1 - _d(item_pct) / CEM) * (1 - _d(pedido_pct) / CEM))).quantize(Decimal("0.0001"))


def montar_nota_da_venda(env, pedido_id, **kw) -> B.NotaFiscal:
    """NF-e a partir do pedido de venda (sem passar pela fatura)."""
    pedido = _reg(env, "venda.pedido", pedido_id)
    if not pedido:
        raise DadoFiscalAusente("Pedido de venda não encontrado.")
    linhas = []
    for it in env["venda.item"].search(Filter.eq("pedido_id", pedido_id), order="sequencia"):
        i = dict(it._records[0])
        linhas.append({"produto_id": i.get("produto_id"), "descricao": i.get("descricao"),
                       "quantidade": i.get("quantidade"), "preco_unitario": i.get("preco_unitario"),
                       "desconto": _desconto_efetivo(i.get("desconto"), pedido.get("desconto_percentual"))})
    return _montar(env, pedido.get("parceiro_id"), pedido.get("forma_pagamento_id"), linhas, pedido.get("observacao"), **kw)


def _eh_servico(env, produto_id) -> bool:
    """Produto de tipo "Serviço" (código 09 do SPED): vai para a NFS-e, não para a NF-e/NFC-e."""
    prod = _reg(env, "core.produto", produto_id)
    return _reg(env, "catalogo.tipo_produto", prod.get("tipo_produto")).get("codigo") == "09" if prod else False


def _linhas_da_fatura(env, movimento_id, *, servicos: bool) -> list[dict]:
    out = []
    for ln in env["fin.movimento_linha"].search(Filter.and_(Filter.eq("movimento_id", movimento_id),
                                                            Filter.eq("tipo_linha", "produto")), order="sequencia"):
        i = dict(ln._records[0])
        if _eh_servico(env, i.get("produto_id")) == servicos:
            out.append({"produto_id": i.get("produto_id"), "descricao": i.get("nome"), "quantidade": i.get("quantidade"),
                        "preco_unitario": i.get("preco_unitario"), "desconto": i.get("desconto")})
    return out



def _ligar_emitido(env, movimento_id) -> None:
    """Grava na fatura o documento fiscal recém-gravado (autorizado de preferência, senão o último)."""
    if "fiscal.emitido" not in env or "fin.movimento" not in env:
        return
    recs = list(env["fiscal.emitido"].search(Filter.and_(
        Filter.eq("origem_modelo", "fin.movimento"), Filter.eq("origem_id", str(movimento_id))), limit=20))
    if not recs:
        return
    aut = next((r for r in recs if r.situacao == "autorizada"), recs[0])
    try:
        from mooduo.addons.mooduo_fatura import vinculo_fiscal as VF
        VF.apos_emitir(env, movimento_id, aut.id)
    except Exception:  # noqa: BLE001
        pass


def montar_nota_da_fatura(env, movimento_id, **kw) -> B.NotaFiscal:
    """NF-e/NFC-e a partir da fatura de cliente: só as linhas de PRODUTO entram (serviço é NFS-e).

    Devolução de venda ou de compra: monta a nota de finalidade 4 com a tributação da origem.
    """
    mov = _reg(env, "fin.movimento", movimento_id)
    if mov and mov.get("tipo") in ("devolucao_venda", "devolucao_compra"):
        from mooduo.addons.mooduo_fatura.nfe_devolucao import montar_nota_da_devolucao
        return montar_nota_da_devolucao(env, movimento_id, **kw)
    if not mov or mov.get("tipo") != "venda":
        raise DadoFiscalAusente("A NF-e sai de uma fatura de cliente (venda).")
    linhas = _linhas_da_fatura(env, movimento_id, servicos=False)
    if not linhas:
        raise DadoFiscalAusente("A fatura não tem produto (só serviço?): para serviço emita a NFS-e.")
    return _montar(env, mov.get("parceiro_id"), mov.get("forma_pagamento_id"), linhas, mov.get("narracao"), **kw)


def _pendencias(env, linhas: list[dict], exige_ibscbs: bool) -> list[str]:
    """Tudo o que falta no cadastro dos produtos da nota, de uma vez (um item por linha da lista devolvida)."""
    out, vistos = [], set()
    for i in linhas:
        prod = _reg(env, "core.produto", i.get("produto_id"))
        if not prod:
            out.append(f"{i.get('descricao') or 'item'}: sem produto cadastrado")
            continue
        if prod["id"] in vistos:
            continue
        vistos.add(prod["id"])
        f = []
        if not _reg(env, "fiscal.ncm", prod.get("ncm_id")).get("codigo"):
            f.append("NCM")
        if not prod.get("cfop_saida"):
            f.append("CFOP de saída")
        cst = str(prod.get("icms_cst_csosn") or "")
        if not cst:
            f.append("CST/CSOSN do ICMS")
        elif cst in ("00", "20") and _d(prod.get("icms_aliquota"), None) is None:
            f.append("alíquota do ICMS")
        if cst in ("20", "70") and _d(prod.get("icms_reducao_base_percentual"), ZERO) <= 0:
            f.append("percentual de redução da base do ICMS (CST 20)")
        if not prod.get("pis_cst_saida"):
            f.append("CST do PIS")
        if not prod.get("cofins_cst_saida"):
            f.append("CST da COFINS")
        if exige_ibscbs:
            ib = _ibs_cbs_do_produto(env, prod)
            if not (ib["cst"] and ib["classe"]) or ib["cbs"] is None:
                f.append("IBS/CBS (CST, cClassTrib e CBS)")
        if f:
            out.append(f"{prod.get('nome')}: " + ", ".join(f))
    return out


def _montar(env, parceiro_id, forma_id, linhas: list[dict], observacao, *, serie: int = 1, modelo: int = 55,
            emissao: dt.datetime | None = None, numero: int | None = None, pagamentos: list | None = None,
            troco: Decimal | None = None, consumidor: dict | None = None) -> B.NotaFiscal:
    from .servico import emitente_da_empresa

    emissao = emissao or clock.now().astimezone(clock.fuso(env))      # fuso fiscal da empresa, não o do processo
    emit = emitente_da_empresa(env)
    faltam = [r for r, v in (("Endereço", emit.endereco.logradouro), ("Bairro", emit.endereco.bairro),
                             ("CEP", emit.endereco.cep), ("Código IBGE da cidade", emit.endereco.cod_municipio),
                             ("Cidade", emit.endereco.municipio), ("CNPJ", emit.cnpj)) if not v]
    if faltam:
        raise DadoFiscalAusente("O cadastro da empresa está incompleto para a NF-e: falta " + ", ".join(faltam)
                                + " (Configurações › Empresas).")
    emit_uf = emit.endereco.uf
    parceiro = consumidor or _reg(env, "core.parceiro", parceiro_id)     # consumidor: CPF digitado no caixa, sem cadastro
    dest, uf_dest, mun_dest = _destinatario(env, parceiro, emit_uf, modelo, emit_doc=_digitos(emit.cnpj))
    interestadual = uf_dest != emit_uf
    mun_dest = mun_dest or emit.endereco.cod_municipio

    obrigatorio = ibscbs_obrigatorio(emit.crt, emissao.date(), "nfce" if int(modelo) == 65 else "nfe")
    gera_ibscbs = obrigatorio          # a mesma regra (CRT 3 + nivel_rtc >= 1); antes era a condição repetida
    p_uf = p_mun = None
    if gera_ibscbs:
        p_uf, p_mun = aliquotas_ibs(env, uf_dest, mun_dest)

    aliq_inter = None
    if interestadual:
        est = env["clientes.estado"].search(Filter.eq("codigo", uf_dest), limit=1)
        aliq_inter = _d(dict(est._records[0]).get("aliquota_interestadual"), None) if est else None
        if dest and dest.ind_ie == 9:
            raise NotImplementedError("venda interestadual a consumidor final não contribuinte (DIFAL) ainda não é suportada")

    if not linhas:
        raise DadoFiscalAusente("Não há itens de produto para a NF-e.")
    for i in linhas:
        if i.get("produto_id"):
            pr = _reg(env, "core.produto", i.get("produto_id"))
            if pr:
                _alinhar_icms_ao_crt(env, dict(pr), int(emit.crt))
    pend = _pendencias(env, linhas, gera_ibscbs and obrigatorio)
    if pend:
        raise DadoFiscalAusente(
            "Faltam dados fiscais no cadastro dos produtos. Complete em Produto › Tributação de Saída (ou vincule um "
            "Grupo de tributação): " + " | ".join(pend))
    out: list[B.Item] = []
    for i in linhas:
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
        if i.get("desconto_valor") is not None:          # PDV: o desconto já é um valor em reais, sem arredondar de novo
            desconto = min(bruto, _d(i["desconto_valor"]).quantize(CENT, ROUND_HALF_UP))
            liquido = bruto - desconto
        else:
            fator = 1 - _d(i.get("desconto")) / CEM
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
    if pagamentos:                                       # PDV: uma ou mais formas, com o valor entregue pelo cliente
        pags = []
        for fid, valor in pagamentos:
            t = CODIGO_NFE.get(_reg(env, "pgto.forma", fid).get("tipo") or "outros", "99")
            pags.append(B.Pagamento(t, _d(valor), "OUTROS" if t == "99" else ""))
    else:
        forma = _reg(env, "pgto.forma", forma_id)
        t_pag = CODIGO_NFE.get(forma.get("tipo") or "outros", "99")
        pags = [B.Pagamento(t_pag, total, "OUTROS" if t_pag == "99" else "")]
    nfce = modelo == 65
    return B.NotaFiscal(
        emitente=emit, itens=out, pagamentos=pags, troco=_d(troco) if troco else ZERO,
        numero=numero or proximo_numero(env, "nfce" if nfce else "nfe", serie), serie=serie, modelo=modelo,
        destinatario=dest, emissao=emissao, id_dest=2 if interestadual else 1,
        natureza="VENDA AO CONSUMIDOR" if nfce else "VENDA DE MERCADORIA",
        ind_final=1 if nfce or not dest or dest.ind_ie == 9 else 0, ind_pres=1,
        cod_municipio_ibs=mun_dest if gera_ibscbs else "",
        informacao_complementar=(observacao or "")[:2000])


def _linhas_do_pdv(env, venda: dict) -> list[dict]:
    """Itens da venda do PDV com o desconto final de cada um (do item + a parte do desconto no total, rateada)."""
    itens = [dict(i._records[0]) for i in env["pos.venda_item"].search(
        Filter.eq("venda_id", venda["id"]), order="sequencia", limit=5000)]
    desc_itens = sum((_d(i.get("desconto")) for i in itens), ZERO)
    desc_total = max(ZERO, _d(venda.get("desconto")) - desc_itens)
    liquidos = [_d(i.get("subtotal")) for i in itens]
    base = sum(liquidos, ZERO)
    restante, linhas = desc_total, []
    for n, i in enumerate(itens):
        rateio = restante if n == len(itens) - 1 else (desc_total * liquidos[n] / base).quantize(CENT, ROUND_HALF_UP) if base else ZERO
        rateio = min(rateio, liquidos[n], restante)
        restante -= rateio
        linhas.append({"produto_id": i["produto_id"], "descricao": i.get("descricao"), "quantidade": i["quantidade"],
                       "preco_unitario": i["preco_unitario"], "desconto_valor": _d(i.get("desconto")) + rateio})
    return linhas


def _reais_br(v) -> str:
    return f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _conferir_vedacao_nfce(env, venda: dict, em: dt.date | None = None) -> None:
    """NFC-e vedada a partir do valor de fiscal_parametro (``nfce_vedada_valor``, com vigência, >=); sem parâmetro, não barra."""
    from . import parametros

    vedada = parametros.valor(env, parametros.CHAVE_VEDADA, company_id=venda.get("company_id"), em=em)
    total = _d(venda.get("total_liquido"))
    if vedada is not None and total >= vedada:
        raise DadoFiscalAusente(f"A NFC-e não pode ser usada em venda de R$ {_reais_br(vedada)} ou mais. "
                                "Esta venda precisa de NF-e (modelo 55).")


def _conferir_identificacao_nfce(env, venda: dict, em: dt.date | None = None) -> None:
    """Sem CPF/CNPJ válido, a NFC-e a partir de ``nfce_identificacao_valor`` (>=) não é montada: vira pendência fiscal
    (a venda já está paga e continua paga; o caixa nunca recusa). A SEFAZ rejeitaria (750)."""
    from . import parametros

    limite = parametros.valor(env, parametros.CHAVE_IDENTIFICACAO, company_id=venda.get("company_id"), em=em)
    if limite is not None and _d(venda.get("total_liquido")) >= limite:
        raise DadoFiscalAusente(f"Venda de R$ {_reais_br(limite)} ou mais: a NFC-e precisa do CPF ou CNPJ do comprador. "
                                "Complete o documento da venda e emita de novo.")


def montar_nota_do_pdv(env, venda_id, *, serie: int = 1, numero: int | None = None,
                       emissao: dt.datetime | None = None, regerar_cancelada: bool = False,
                       reenvio_contingencia: bool = False) -> B.NotaFiscal:
    """NFC-e a partir da venda paga no PDV: itens com o desconto rateado, as formas de pagamento e o troco.

    ``regerar_cancelada``: só para regerar a contingência impressa e rejeitada de uma venda já cancelada (CA1).
    ``reenvio_contingencia``: a contingência já impressa e rejeitada é corrigida e transmitida de novo (mesmo número e
    dhEmi). Nesses dois casos as barreiras do CPF-1 (vedação, identificação, documento inválido) não se aplicam: a nota
    já existe. Os limites são lidos na data da emissão (``emissao``), não na de hoje."""
    venda = _reg(env, "pos.venda", venda_id)
    if not venda:
        raise DadoFiscalAusente("A venda não existe nesta loja.")
    if venda.get("estado") != "paga" and not (regerar_cancelada and venda.get("estado") == "cancelada"):
        raise DadoFiscalAusente("A NFC-e sai de uma venda paga. Finalize a venda no caixa primeiro.")
    reenvio = bool(regerar_cancelada or reenvio_contingencia)
    dia = emissao.date() if emissao is not None else None
    if not reenvio:
        _conferir_vedacao_nfce(env, venda, em=dia)
    pags = [dict(p._records[0]) for p in env["pos.pagamento"].search(Filter.eq("venda_id", venda["id"]), order="criado_em", limit=50)]
    pagamentos, troco = [], ZERO
    for p in pags:
        tipo = _reg(env, "pgto.forma", p["forma_id"]).get("tipo")
        pagamentos.append((p["forma_id"], p["valor_recebido"] if tipo == "dinheiro" else p["valor"]))
        troco += _d(p.get("troco"))
    doc = _digitos(venda.get("cliente_documento"))
    if not doc.strip("0"):                          # vazio ou 000.000.000-00: nada digitado
        doc = ""
    if doc and not _documento_nfce_valido(doc):
        if not reenvio:
            _conferir_documento_nfce(doc)           # o digitado inválido nunca vai para a nota
        doc = ""
    cadastro = (_reg(env, "core.parceiro", venda.get("cliente_id")) or {}) if venda.get("cliente_id") else {}
    doc_cadastro = _digitos(cadastro.get("cpf_cnpj"))
    consumidor = None
    if doc:                                         # o CPF/CNPJ digitado no caixa vai no dest, com ou sem cliente escolhido
        # O nome só acompanha quando é do dono do documento: cliente escolhido com o mesmo CPF/CNPJ (nunca o nome de
        # outra pessoa) ou o nome digitado sem cliente. Sem nome, o xNome sai omitido; nunca "CONSUMIDOR".
        nome = (venda.get("cliente_nome") or "").strip()
        if venda.get("cliente_id") and doc != doc_cadastro:
            nome = ""
        if nome.upper().startswith("CONSUMIDOR"):
            nome = ""
        consumidor = {"cpf_cnpj": doc, "nome": nome}
    elif not reenvio and not _documento_nfce_valido(doc_cadastro):
        _conferir_identificacao_nfce(env, venda, em=dia)
    linhas = _linhas_do_pdv(env, venda)
    return _montar(env, venda.get("cliente_id"), None, linhas, f"Venda {venda.get('numero') or ''} - PDV".strip(),
                   serie=serie, modelo=65, emissao=emissao, numero=numero, pagamentos=pagamentos, troco=troco,
                   consumidor=consumidor)


def _contingencia_rejeitada(env, origem: tuple[str, str]):
    """A última NFC-e de contingência (tpEmis 9) desta venda que a SEFAZ rejeitou depois, se houver."""
    docs = env["fiscal.emitido"].search(Filter.and_(
        Filter.eq("documento", "nfce"), Filter.eq("origem_modelo", origem[0]), Filter.eq("origem_id", origem[1]),
        Filter.eq("situacao", "rejeitada"), Filter.eq("tp_emis", 9)), order="criado_em desc", limit=1)
    return docs or None


def _data_do_xml(xml: str, tag: str) -> dt.datetime | None:
    import re

    achado = re.search(rf"<(?:\w+:)?{tag}>([^<]+)<", xml or "")
    if not achado:
        return None
    try:
        return dt.datetime.fromisoformat(achado.group(1).strip())
    except ValueError:
        return None


def venda_recuperada(env, venda_id) -> bool:
    """A venda veio do caixa sem conexão e chegou depois pela sincronização (tem ``uuid_local``/``vendida_em``)."""
    venda = env["pos.venda"].browse([venda_id])
    if not venda:
        return False
    campos = venda._fields
    return bool(("uuid_local" in campos and venda.uuid_local) or ("vendida_em" in campos and venda.vendida_em))


def emitir_venda_pdv(env, venda_id, *, permitir_producao: bool = False, em=None, contingencia: bool = False,
                     venda_offline_em: dt.datetime | None = None, relogio_divergente: str | None = None,
                     sem_contingencia: bool = False, somente_contingencia: bool = False):
    """Emite a NFC-e da venda do PDV e liga o documento à venda. O número reservado é reaproveitado na rejeição.

    O ``dhEmi`` é sempre o momento da emissão (no fuso da empresa). ``contingencia=True`` emite direto offline
    (tpEmis 9), ainda com a hora atual.

    Venda **recuperada** (o caixa vendeu sem conexão e a venda chegou depois, sem NFC-e gerada no momento da venda):
    orientação do Fiscal Mooduo, nunca dhEmi retroativo (rejeição 704). Sai NFC-e normal com a data e hora atuais e
    a data original da venda (``venda_offline_em``) vai no ``infCpl``; ``relogio_divergente`` avisa que essa hora
    veio de um relógio de caixa que não confere.

    NFC-e de contingência (tpEmis 9) gerada de fato no momento da venda e rejeitada depois que o cliente saiu é
    corrigida e transmitida de novo com o **mesmo número, a mesma série, o mesmo dhEmi e a mesma chave**
    (AS 19/16 cl. 11 §1º III). Nunca vira nota nova. Só nesse caso o dhEmi é anterior ao envio.
    """
    from . import servico

    venda_atual = env["pos.venda"].browse([venda_id])
    origem = ("pos.venda", str(venda_id))
    venda_cancelada = bool(venda_atual and venda_atual.estado == "cancelada")
    if venda_cancelada and (sem_contingencia or _contingencia_rejeitada(env, origem) is None):
        # N4 (Fiscal, #205): venda cancelada não emite NFC-e nova. A exceção (CA1, plano do Arquiteto rev 1.1) é a
        # contingência IMPRESSA e rejeitada de venda cancelada antes desta trava: ela é corrigida e transmitida (mesmo
        # número, série e dhEmi) e o cancelamento por evento fica pedido logo em seguida.
        raise ErroFiscal("A venda está cancelada: a NFC-e não é emitida nem transmitida de novo. Conciliação do "
                         "gerente.")
    emissao: dt.datetime | None = None
    contingencia_desde: dt.datetime | None = None
    if not sem_contingencia and venda_recuperada(env, venda_id):
        sem_contingencia = True                   # B1: venda recuperada nunca vira tpEmis 9 gerada pelo servidor
        if venda_offline_em is None and "vendida_em" in env["pos.venda"]._fields:
            venda_offline_em = env["pos.venda"].browse([venda_id]).vendida_em
    recuperada_relogio = relogio_divergente
    if em:
        emissao = dt.datetime.combine(em, dt.time(12), tzinfo=clock.fuso(env))
    codigo_numerico = None
    anterior = _contingencia_rejeitada(env, origem)
    if anterior is not None and not sem_contingencia:
        emissao = _data_do_xml(anterior.xml_assinado, "dhEmi") or emissao
        contingencia_desde = _data_do_xml(anterior.xml_assinado, "dhCont") or contingencia_desde
        chave = anterior.chave or ""
        codigo_numerico = int(chave[35:43]) if len(chave) == 44 and chave[35:43].isdigit() else None
        contingencia = True

    def montar(e):
        if somente_contingencia:
            if sem_contingencia or not servico._na_janela(e.company_id):
                raise ErroFiscal("A janela de contingência encerrou ou não está disponível.")
            tentativa = e["fiscal.emitido"].search(Filter.and_(
                Filter.eq("documento", "nfce"), Filter.eq("origem_modelo", origem[0]),
                Filter.eq("origem_id", origem[1])), limit=1)
            if tentativa:
                raise ErroFiscal("Já existe tentativa fiscal para esta venda. Confira a nota antes de tentar novamente.")
        da_venda = _SERIE_DO_PDV["da_venda"]
        serie = (da_venda(e, venda_id) if da_venda is not None else None) or serie_padrao(e, "nfce")
        numero, serie = numero_da_origem(e, origem, "nfce", serie)
        nf = montar_nota_do_pdv(e, venda_id, serie=serie, numero=numero, emissao=emissao,
                                **({"regerar_cancelada": True} if venda_cancelada else {}),
                                **({"reenvio_contingencia": True} if anterior is not None and not sem_contingencia else {}))
        if nf.emissao is None:                    # o mesmo instante vira o dhEmi (servico._fixar_data_e_responsavel)
            nf.fuso = nf.fuso or clock.fuso(e)
            nf.emissao = clock.now().astimezone(nf.fuso).replace(microsecond=0)
        if contingencia_desde is not None:
            nf.contingencia_em = contingencia_desde
        if codigo_numerico is not None:
            nf.codigo_numerico = codigo_numerico
        if venda_offline_em:
            complemento = texto_venda_offline(e, venda_offline_em, recuperada_relogio, emitida_em=nf.emissao)
            if complemento not in (nf.informacao_complementar or ""):
                nf.informacao_complementar = " ".join(
                    x for x in (nf.informacao_complementar, complemento) if x)[:2000]
        return nf

    r = _emitir(env, "nfce", origem, montar,
                lambda e, nf, origem, permitir_producao: servico.emitir_nfe(
                    e, nf, permitir_producao=permitir_producao, em=em, origem=origem, contingencia=contingencia,
                    permitir_contingencia=not sem_contingencia,
                    **({"somente_contingencia": True} if somente_contingencia else {})),
                permitir_producao=permitir_producao)
    doc = env["fiscal.emitido"].search(Filter.and_(Filter.eq("documento", "nfce"), Filter.eq("chave", r.chave)), limit=1)
    if doc:
        env["pos.venda"].browse([venda_id]).write({"documento_fiscal_id": doc.id})
        if venda_cancelada:
            _cancelar_regerada_de_venda_cancelada(env, doc, venda_atual, permitir_producao=permitir_producao)
    return r


_MOTIVO_VENDA_CANCELADA = "Venda cancelada no PDV antes da autorizacao da NFC-e emitida em contingencia"


def _cancelar_regerada_de_venda_cancelada(env, doc, venda, *, permitir_producao: bool) -> None:
    """A contingência impressa de uma venda já cancelada foi regerada: depois de transmitida ela é cancelada por evento
    (110111). Em contingência, o pedido fica na fila (``fila.pedir_cancelamento``); já autorizada, o evento vai agora.
    Recusa da SEFAZ fica para a conciliação do gerente, sem desfazer a regeração."""
    from . import fila, servico

    texto = " ".join(str(getattr(venda, "justificativa", "") or "").split())
    if not 15 <= len(texto) <= 255:
        texto = _MOTIVO_VENDA_CANCELADA
    doc = env["fiscal.emitido"].browse([doc.id])
    try:
        if doc.situacao == "contingencia":
            fila.pedir_cancelamento(env, doc, texto)
        elif doc.situacao == "autorizada":
            servico.cancelar_documento(env, doc, texto, permitir_producao=permitir_producao)
    except ErroFiscal as exc:
        log.error("NFC-e %s da venda cancelada %s não foi cancelada: %s (conciliação do gerente)", doc.chave,
                  getattr(venda, "id", ""), exc)


def texto_venda_offline(env, vendida_em: dt.datetime, relogio_divergente: str | None = None,
                        emitida_em: dt.datetime | None = None) -> str:
    """O ``infCpl`` da NFC-e da venda recuperada (modelo da orientação do Fiscal, N7): a data original da venda feita
    sem conexão e a hora em que a NFC-e foi emitida (dhEmi)."""
    fuso = clock.fuso(env)
    quando = vendida_em.astimezone(fuso)
    emissao = (emitida_em or clock.now()).astimezone(fuso)
    texto = (f"Venda realizada em {quando:%d/%m/%Y %H:%M} (horario local); "
             f"NFC-e emitida em {emissao:%d/%m/%Y %H:%M} por falha de conexao do caixa")
    if relogio_divergente:
        texto += " (hora da venda informada pelo caixa, com relogio divergente do servidor)"
    return texto + "."


def aplicar_ajustes(nf: B.NotaFiscal, ajustes: dict | None) -> B.NotaFiscal:
    """O que a pessoa alterou na tela da NF-e, antes de autorizar. Natureza, informação complementar,
    descrição e CFOP de cada item. O resto continua vindo do cadastro e da fatura."""
    if not ajustes:
        return nf
    natureza = (ajustes.get("natureza") or "").strip()
    if natureza:
        nf.natureza = natureza[:60]
    if ajustes.get("informacao") is not None:
        nf.informacao_complementar = str(ajustes.get("informacao") or "").strip()[:2000]
    itens = ajustes.get("itens") or []
    for i, item in enumerate(nf.itens):
        if i >= len(itens) or not itens[i]:
            continue
        cfop = "".join(c for c in str(itens[i].get("cfop") or "") if c.isdigit())
        if cfop and len(cfop) != 4:
            raise DadoFiscalAusente(f"O CFOP do item {i + 1} precisa ter 4 dígitos.")
    for i, item in enumerate(nf.itens):
        if i >= len(itens) or not itens[i]:
            continue
        desc = (itens[i].get("descricao") or "").strip()
        if desc:
            item.descricao = desc[:120]
        cfop = "".join(c for c in str(itens[i].get("cfop") or "") if c.isdigit())
        if cfop:
            item.cfop = cfop
    aplicar_tributos(nf, ajustes)
    return nf


def _so_digitos(valor, n_min: int, n_max: int, nome: str) -> str:
    v = "".join(c for c in str(valor or "") if c.isdigit())
    if not (n_min <= len(v) <= n_max):
        faixa = f"{n_min}" if n_min == n_max else f"{n_min} a {n_max}"
        raise DadoFiscalAusente(f"{nome} precisa ter {faixa} dígitos.")
    return v


def _aliquota_ajustada(valor, nome: str) -> Decimal:
    try:
        a = Decimal(str(valor).strip().replace(",", "."))
    except InvalidOperation:
        raise DadoFiscalAusente(f"{nome}: alíquota inválida.") from None
    if not (ZERO <= a <= Decimal("100")):
        raise DadoFiscalAusente(f"{nome}: a alíquota precisa estar entre 0 e 100.")
    return a


def _recalcula_imposto(grupo: dict) -> None:
    """Se o grupo tem base e alíquota, o valor do imposto segue a alteração (base × alíquota)."""
    if grupo.get("base") is not None and grupo.get("aliquota") is not None:
        base = Decimal(str(grupo["base"]))
        grupo["valor"] = (base * Decimal(str(grupo["aliquota"])) / Decimal("100")).quantize(CENT, ROUND_HALF_UP)


def aplicar_tributos(nf: B.NotaFiscal, ajustes: dict | None) -> None:
    """Tributação alterada na tela da NF-e, por item: CST/CSOSN, origem, alíquota de ICMS, PIS, COFINS e IBS/CBS.
    Só o que foi preenchido muda; o resto continua vindo do cadastro e da fatura."""
    itens = (ajustes or {}).get("itens") or []
    for i, item in enumerate(nf.itens):
        if i >= len(itens) or not itens[i]:
            continue
        t = itens[i]
        rotulo = f"O item {i + 1}"
        if t.get("icms_cst"):
            chave = "csosn" if "csosn" in item.icms else "cst"
            item.icms[chave] = _so_digitos(t["icms_cst"], 2, 3, f"O CST/CSOSN do {rotulo.lower()}")
        if t.get("icms_orig"):
            origem = _so_digitos(t["icms_orig"], 1, 1, f"A origem do {rotulo.lower()}")
            if int(origem) > 8:
                raise DadoFiscalAusente(f"A origem do {rotulo.lower()} vai de 0 a 8.")
            item.icms["orig"] = origem
        if t.get("icms_aliq"):
            item.icms["aliquota"] = _aliquota_ajustada(t["icms_aliq"], f"ICMS do {rotulo.lower()}")
            _recalcula_imposto(item.icms)
        for grupo, pref in ((item.pis, "pis"), (item.cofins, "cofins")):
            if t.get(f"{pref}_cst"):
                grupo["cst"] = _so_digitos(t[f"{pref}_cst"], 2, 2, f"O CST de {pref.upper()} do {rotulo.lower()}")
            if t.get(f"{pref}_aliq"):
                grupo["aliquota"] = _aliquota_ajustada(t[f"{pref}_aliq"], f"{pref.upper()} do {rotulo.lower()}")
                _recalcula_imposto(grupo)
        if item.ibscbs is not None:
            if t.get("ibs_cst"):
                item.ibscbs["cst"] = _so_digitos(t["ibs_cst"], 3, 3, f"O CST do IBS/CBS do {rotulo.lower()}")
            if t.get("ibs_classe"):
                item.ibscbs["c_class_trib"] = _so_digitos(t["ibs_classe"], 6, 6, f"A classe tributária do {rotulo.lower()}")


def travar_emissao_nfce(env, origem: tuple[str, str]) -> None:
    """Serializa a emissão pelo documento de origem antes de consultar notas autorizadas."""
    env.conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                     (f"fiscal:nfce:{env.company_id}:{origem[0]}:{origem[1]}",))


def _emitir(env, documento: str, origem: tuple[str, str], montar, emitir, *, permitir_producao: bool):
    from . import servico

    servico.exigir_habilitado(env, documento)
    if documento == "nfce":
        travar_emissao_nfce(env, origem)
    existente = env["fiscal.emitido"].search(Filter.and_(
        Filter.eq("documento", documento), Filter.eq("origem_modelo", origem[0]), Filter.eq("origem_id", origem[1]),
        Filter.eq("situacao", "autorizada")), limit=1)
    if existente:
        r = dict(existente._records[0])
        raise ErroFiscal(f"Já existe a {servico.ROTULO[documento]} {r['serie']}/{r['numero']} autorizada para este "
                         f"documento (chave {r['chave']}).")
    return emitir(env, montar(env), origem=origem, permitir_producao=permitir_producao)


def emitir_fatura(env, movimento_id, *, documento: str = "nfe", serie: int | None = None, permitir_producao: bool = False,
                  em=None, ajustes: dict | None = None):
    """Emite o documento fiscal da fatura de cliente. TODA emissão é por fatura. ``documento``: ``nfe``, ``nfce`` ou
    ``nfse_nacional``. Habilitação, certificado e ambiente pelas travas do ``servico``; o documento fica ligado à fatura
    e a fatura não gera dois autorizados do mesmo tipo. ``ajustes`` são as alterações feitas na tela de conferência
    (natureza, informação complementar, descrição e CFOP dos itens). ``em`` só serve para os testes."""
    from . import servico

    origem = ("fin.movimento", str(movimento_id))
    emissao = dt.datetime.combine(em, dt.time(12), tzinfo=dt.timezone.utc) if em else None
    if documento in ("nfe", "nfce"):
        modelo = 65 if documento == "nfce" else 55

        def montar(e):
            s = serie or serie_padrao(e, documento)
            numero, s = numero_da_origem(e, origem, documento, s)      # a rejeição reaproveita o número reservado
            return aplicar_ajustes(montar_nota_da_fatura(e, movimento_id, serie=s, modelo=modelo, emissao=emissao,
                                                        numero=numero), ajustes)

        res = _emitir(env, documento, origem, montar,
                       lambda e, nf, origem, permitir_producao: servico.emitir_nfe(
                           e, nf, permitir_producao=permitir_producao, em=em, origem=origem),
                       permitir_producao=permitir_producao)
        _ligar_emitido(env, movimento_id)
        return res
    if documento == "nfse_nacional":
        env = env_do_documento(env, movimento_id)        # número, prestador e certificado: os da empresa da fatura
        return _emitir(env, documento, origem,
                       lambda e: montar_dps_da_fatura(e, movimento_id, serie=serie, emissao=emissao),
                       lambda e, dps, origem, permitir_producao: servico.emitir_nfse(
                           e, dps, permitir_producao=permitir_producao, em=em, origem=origem),
                       permitir_producao=permitir_producao)
    raise ErroFiscal(f"documento fiscal desconhecido: {documento!r}")


def env_do_documento(env, movimento_id):
    """Ambiente na empresa DONA da fatura. A NFS-e sai com o CNPJ, a numeração, a configuração e o certificado da
    empresa do documento, não da empresa ativa na sessão (quem vê matriz e filial pode estar com outra ativa)."""
    mov = _reg(env, "fin.movimento", movimento_id)
    cid = mov.get("company_id")
    if cid and cid != env.company_id:
        return env.with_company(cid)
    return env


# regime_tributario da empresa -> (opSimpNac, regApTribSN) da DPS (XSD 1.01, tiposComplexos: TSOpSimpNac/TSRegApTribSN)
REG_AP_TRIB_SN_OPCOES = ("2", "3")


def regime_da_dps(regime: str | None, reg_ap_trib_sn=None) -> tuple[int, int | None]:
    """``mei`` -> 2 sem regApTribSN; ``simples`` -> 3 com regApTribSN 1; ``simples_excesso`` -> 3 com regApTribSN 2 ou 3,
    vindo de Configurações › Fiscal › NFS-e Nacional (sem valor não emite: o sistema não escolhe por você);
    os demais (normal, presumido, real) -> 1 sem regApTribSN. regApTribSN só existe para optante ME/EPP (E0162)."""
    r = (regime or "").strip().lower()
    if r == "mei":
        return 2, None
    if r == "simples":
        return 3, 1
    if r == "simples_excesso":
        v = _digitos(reg_ap_trib_sn)
        if v not in REG_AP_TRIB_SN_OPCOES:
            raise DadoFiscalAusente(
                "A empresa está no Simples Nacional com excesso de sublimite: informe o regime de apuração da NFS-e "
                "(2 ou 3) em Configurações › Fiscal › NFS-e Nacional. O valor vem do contador.")
        return 3, int(v)
    return 1, None


def montar_dps_da_fatura(env, movimento_id, *, serie: int | None = None, emissao: dt.datetime | None = None):
    """DPS da NFS-e Nacional a partir das linhas de SERVIÇO da fatura (a soma vira um só serviço da nota)."""
    from .emissor.nfse_nacional import builder as N
    from .servico import prestador_da_empresa

    env = env_do_documento(env, movimento_id)
    mov = _reg(env, "fin.movimento", movimento_id)
    if not mov or mov.get("tipo") != "venda":
        raise DadoFiscalAusente("A NFS-e sai de uma fatura de cliente (venda).")
    linhas = _linhas_da_fatura(env, movimento_id, servicos=True)
    if not linhas:
        raise DadoFiscalAusente("A fatura não tem serviço: marque o tipo do produto como Serviço para emitir NFS-e.")
    cfg = get_values(env, ["fiscal.nfse_serie", "fiscal.nfse_ctribnac", "fiscal.nfse_aliquota_iss",
                           "fiscal.nfse_reg_ap_trib_sn"])
    ctrib = _digitos(cfg["fiscal.nfse_ctribnac"])
    if len(ctrib) != 6:
        raise DadoFiscalAusente("Informe o código de tributação nacional do serviço (6 números) em Configurações › Fiscal › "
                                "NFS-e Nacional.")
    c = env.company
    if not (c.municipio_ibge and c.cep and c.logradouro):
        raise DadoFiscalAusente("O cadastro da empresa está incompleto para a NFS-e (endereço, CEP e código IBGE da cidade).")
    total = ZERO
    for i in linhas:
        total += (_d(i["quantidade"]) * _d(i["preco_unitario"]) * (1 - _d(i["desconto"]) / CEM)).quantize(CENT, ROUND_HALF_UP)
    descricao = "; ".join(f"{i['descricao'] or 'Serviço'} (x{_d(i['quantidade']).normalize():f})" for i in linhas)[:2000]
    parceiro = _reg(env, "core.parceiro", mov.get("parceiro_id"))
    tomador = None
    doc = _digitos(parceiro.get("cpf_cnpj"))
    if parceiro and len(doc) in (11, 14):
        ibge = _ibge_do_cliente(env, parceiro, (parceiro.get("estado") or "").upper())
        cep = _digitos(parceiro.get("cep"))
        completo = bool(parceiro.get("logradouro") and parceiro.get("bairro") and ibge and cep)
        tomador = N.Pessoa(doc, parceiro["nome"], ibge if completo else "", cep if completo else "",
                           parceiro.get("logradouro") if completo else "", parceiro.get("numero") or "S/N",
                           parceiro.get("bairro") or "", parceiro.get("complemento") or "", "", "",
                           parceiro.get("email") or "")
    op_simp_nac, reg_ap_trib_sn = regime_da_dps(c.regime_tributario, cfg.get("fiscal.nfse_reg_ap_trib_sn"))
    # pAliq: o MEI nunca informa (E0600). Nos outros regimes só vai quando a configuração está preenchida; se o
    # município de incidência já está no Sistema Nacional, a conferência avisa para deixar em branco (E0617/E0625).
    aliquota = None if op_simp_nac == 2 else _d(cfg["fiscal.nfse_aliquota_iss"], None)
    serie_dps = int(serie or cfg["fiscal.nfse_serie"] or 1)
    # a rejeição (ou o 403 do servidor) reaproveita o número já reservado desta fatura em vez de gastar outro
    numero_dps, serie_dps = numero_da_origem(env, ("fin.movimento", str(movimento_id)), "nfse_nacional", serie_dps)
    return N.DPS(prestador=prestador_da_empresa(env), servico=N.Servico(ctrib, descricao, total, c.municipio_ibge),
                 numero=numero_dps, serie=serie_dps, tomador=tomador,
                 emissao=emissao, op_simp_nac=op_simp_nac, reg_ap_trib_sn=reg_ap_trib_sn, aliquota_issqn=aliquota)


def emitir_venda(env, pedido_id, *, serie: int = 1, permitir_producao: bool = False, em=None):
    """Emite a NF-e direto do pedido de venda (sem fatura): só para uso por código; a tela emite pela fatura."""
    from . import servico

    emissao = dt.datetime.combine(em, dt.time(12), tzinfo=dt.timezone.utc) if em else None
    return _emitir(env, "nfe", ("venda.pedido", str(pedido_id)),
                   lambda e: montar_nota_da_venda(e, pedido_id, serie=serie, modelo=55, emissao=emissao),
                   lambda e, nf, origem, permitir_producao: servico.emitir_nfe(
                       e, nf, permitir_producao=permitir_producao, em=em, origem=origem),
                   permitir_producao=permitir_producao)
