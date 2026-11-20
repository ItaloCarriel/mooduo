"""Regras da viagem: numeração, preenchimento do documento transportado, montagem do MDF-e e as ações fiscais
(emitir, encerrar, cancelar).

A viagem só vira MDF-e pelo emissor fiscal (``mooduo_fiscal_br``), que aplica as travas de sempre: empresa
habilitada no cadastro, certificado A1 válido, ambiente da configuração e produção só com ``permitir_producao``.
"""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal

from lxml import etree

from mooduo import clock
from mooduo.orm import Filter

CEM = Decimal("100")
ZERO = Decimal("0")
LIBERA = {"estado", "mdfe_chave", "mdfe_protocolo", "mdfe_situacao", "mdfe_motivo"}


class FreteErro(ValueError):
    """Dado que falta ou impede a ação; a mensagem já vai para a tela."""


def _digitos(v) -> str:
    return "".join(c for c in str(v or "") if c.isdigit())


def _d(v) -> Decimal:
    try:
        return Decimal(str(v)) if v not in (None, "") else ZERO
    except Exception:  # noqa: BLE001
        return ZERO


def _reg(env, modelo: str, rid) -> dict:
    if not rid:
        return {}
    rec = env[modelo].browse([rid])
    return dict(rec._records[0]) if rec else {}


# --------------------------------------------------------------------------- ganchos de gravação
def preparar_viagem(model, vals, rec):
    env = model.env
    if rec and getattr(rec, "estado", "rascunho") != "rascunho" and not set(vals) <= LIBERA:
        raise FreteErro("Esta viagem já tem MDF-e emitido: ela não pode mais ser alterada. Para mudar algo, cancele "
                        "(até 24 h) ou encerre o MDF-e.")
    if not rec:
        if not vals.get("nome"):
            from mooduo.addons.mooduo_settings import sequencia as _seq

            vals["nome"] = _seq.proximo(env, "frete.viagem")
        if not vals.get("uf_ini"):
            vals["uf_ini"] = env.company.uf
        if not vals.get("tp_emit"):
            vals["tp_emit"] = "2"
    tp = vals.get("tp_emit") or (rec.tp_emit if rec else "2")
    if tp == "2" and "tp_emit" in vals:
        vals["tp_transp"] = None               # carga própria não informa o tipo de transportador
    return vals


def dados_do_documento(xml: str, tipo: str) -> dict:
    """Valor, peso e município de descarga lidos do XML autorizado (nada digitado de novo)."""
    if not xml:
        return {}
    raiz = etree.fromstring(xml.encode("utf-8") if isinstance(xml, str) else xml)

    def q(caminho: str):
        r = raiz.xpath(caminho)
        return (r[0].text or "").strip() if r and hasattr(r[0], "text") else None

    if tipo == "nfe":
        pesos = [_d(x.text) for x in raiz.xpath("//*[local-name()='transp']//*[local-name()='vol']/*[local-name()='pesoB']")]
        return {"valor": q("//*[local-name()='total']//*[local-name()='vNF']"), "peso": sum(pesos, ZERO) or None,
                "cod_municipio": q("//*[local-name()='dest']/*[local-name()='enderDest']/*[local-name()='cMun']"),
                "municipio": q("//*[local-name()='dest']/*[local-name()='enderDest']/*[local-name()='xMun']")}
    return {"valor": q("//*[local-name()='infCarga']/*[local-name()='vCarga']"),
            "cod_municipio": q("//*[local-name()='dest']/*[local-name()='enderDest']/*[local-name()='cMun']"),
            "municipio": q("//*[local-name()='dest']/*[local-name()='enderDest']/*[local-name()='xMun']")}


def preparar_doc(model, vals, rec):
    env = model.env
    if vals.get("emitido_id"):
        e = _reg(env, "fiscal.emitido", vals["emitido_id"])
        if e:
            if e.get("documento") not in ("nfe", "cte"):
                raise FreteErro("O MDF-e manifesta NF-e (modelo 55) e CT-e. Escolha um destes documentos autorizados.")
            vals["chave"], vals["tipo"] = e["chave"], e["documento"]
            for campo, valor in dados_do_documento(e.get("xml_autorizado"), e["documento"]).items():
                if valor not in (None, "") and not vals.get(campo):
                    vals[campo] = valor
    if vals.get("chave"):
        chave = _digitos(vals["chave"])
        vals["chave"] = chave
        if len(chave) == 44:
            modelo = chave[20:22]
            if modelo == "65":
                raise FreteErro("NFC-e não entra no MDF-e (só NF-e modelo 55 e CT-e).")
            if modelo in ("55", "57"):
                vals["tipo"] = "nfe" if modelo == "55" else "cte"
    if vals.get("cod_municipio"):
        vals["cod_municipio"] = _digitos(vals["cod_municipio"])
    return vals


# --------------------------------------------------------------------------- montagem do MDF-e
def _veiculo(env, rid, *, tracao: bool):
    from mooduo.addons.mooduo_fiscal_br.emissor.mdfe import builder as B

    v = _reg(env, "frete.veiculo", rid)
    if not v:
        return None
    prop = None
    if not v.get("proprio"):
        p = _reg(env, "core.parceiro", v.get("prop_parceiro_id"))
        faltam = [rot for rot, ok in (("o proprietário", bool(p)), ("o RNTRC do proprietário", bool(v.get("prop_rntrc")))) if not ok]
        if faltam:
            raise FreteErro(f"O veículo {v['placa']} não é da empresa: informe {' e '.join(faltam)} no cadastro do veículo.")
        ie = (p.get("inscricao_estadual") or "ISENTO").strip() or "ISENTO"
        prop = B.Proprietario(_digitos(p.get("cpf_cnpj")), v["prop_rntrc"], p["nome"], ie,
                              (p.get("estado") or v.get("uf") or "").upper(), v.get("prop_tipo") or "2")
    return B.Veiculo(v["placa"], int(v["tara"] or 0), cap_kg=int(v.get("cap_kg") or 0), cap_m3=int(v.get("cap_m3") or 0),
                     renavam=v.get("renavam") or "", uf=v.get("uf") or "", tp_car=v.get("tp_car") or "00",
                     tp_rod=(v.get("tp_rod") or "03") if tracao else "03", interno=v.get("interno") or "", proprietario=prop)


def montar_mdfe(env, viagem_id, *, emissao: dt.datetime | None = None):
    """Monta o ``MDFe`` da viagem; qualquer dado que falta vira ``FreteErro`` com a mensagem para a tela."""
    from mooduo.addons.mooduo_fiscal_br import faturamento
    from mooduo.addons.mooduo_fiscal_br import servico as fiscal
    from mooduo.addons.mooduo_fiscal_br.emissor.mdfe import builder as B

    v = _reg(env, "frete.viagem", viagem_id)
    if not v:
        raise FreteErro("Viagem não encontrada nesta empresa.")
    if v["estado"] != "rascunho":
        raise FreteErro("Esta viagem já foi emitida.")
    tp_emit = int(v["tp_emit"] or 2)
    tp_transp = int(v["tp_transp"]) if v.get("tp_transp") else None
    if tp_emit in (1, 3) and not tp_transp:
        raise FreteErro("Informe o tipo de transportador (ETC, TAC ou CTC): prestador de serviço de transporte exige.")
    for campo, rotulo in (("uf_ini", "a UF de início"), ("uf_fim", "a UF de fim"), ("cidade_carga_id",
                          "o município de carregamento"), ("veiculo_id", "o veículo de tração"),
                          ("condutor_id", "o condutor")):
        if not v.get(campo):
            raise FreteErro(f"Informe {rotulo} da viagem.")
    cidade = _reg(env, "clientes.cidade", v["cidade_carga_id"])
    if len(_digitos(cidade.get("codigo_ibge"))) != 7:
        raise FreteErro("A cidade de carregamento não tem o código IBGE (7 números) no cadastro de Cidades.")

    docs = list(env["frete.viagem_doc"].search(Filter.eq("viagem_id", viagem_id), order="sequencia, id"))
    if not docs:
        raise FreteErro("Inclua ao menos um documento transportado (NF-e ou CT-e autorizado).")
    grupos: dict[str, B.Descarga] = {}
    total_valor, total_peso = ZERO, ZERO
    for d in (dict(x._records[0]) for x in docs):
        if len(_digitos(d.get("chave"))) != 44:
            raise FreteErro("Há documento sem chave de acesso de 44 números na viagem.")
        ibge = _digitos(d.get("cod_municipio"))
        if len(ibge) != 7:
            raise FreteErro(f"O documento {d['chave'][-9:]} está sem o município de descarga (código IBGE).")
        g = grupos.setdefault(ibge, B.Descarga(B.Local(ibge, d.get("municipio") or ibge), []))
        g.docs.append(B.DocTransportado(d["chave"], d["tipo"]))
        total_valor += _d(d.get("valor"))
        total_peso += _d(d.get("peso"))
    valor_carga = _d(v.get("valor_carga")) or total_valor
    peso_carga = _d(v.get("peso_carga")) or total_peso
    if valor_carga <= 0 or peso_carga <= 0:
        raise FreteErro("Informe o valor e o peso da carga (ou o valor e o peso em cada documento).")

    c = env.company
    cnpj = _digitos(c.cnpj)
    end = B.EnderecoEmit(c.logradouro or "", c.numero or "S/N", c.bairro or "", c.municipio_ibge or "", c.municipio or "",
                         c.uf, _digitos(c.cep), c.complemento or "", _digitos(c.telefone), c.email or "")
    emitente = B.EmitenteMdfe(cnpj, c.razao_social, end, ie=_digitos(c.inscricao_estadual), fantasia=c.nome_fantasia or "")
    if not (end.logradouro and end.bairro and len(_digitos(end.cod_municipio)) == 7):
        raise FreteErro("O cadastro da empresa está incompleto para o MDF-e (endereço, bairro e código IBGE da cidade).")

    tracao = _veiculo(env, v["veiculo_id"], tracao=True)
    reboques = [r for r in (_veiculo(env, v.get(k), tracao=False) for k in ("reboque_id", "reboque2_id", "reboque3_id")) if r]
    condutores = []
    for k in ("condutor_id", "condutor2_id"):
        cd = _reg(env, "frete.condutor", v.get(k))
        if cd:
            condutores.append(B.Condutor(cd["nome"], cd["cpf"]))

    m = B.MDFe(emitente=emitente, numero=0, uf_ini=v["uf_ini"], uf_fim=v["uf_fim"], tp_emit=tp_emit, tp_transp=tp_transp,
               carregamentos=[B.Local(_digitos(cidade["codigo_ibge"]), cidade["nome"])], descargas=list(grupos.values()),
               tracao=tracao, reboques=reboques, condutores=condutores, valor_carga=valor_carga, peso_carga=peso_carga,
               unidade=v.get("unidade") or "01", rntrc=v.get("rntrc") or "", categoria_veiculo=_reg(
                   env, "frete.veiculo", v["veiculo_id"]).get("eixos") or "", emissao=emissao,
               inicio_viagem=v.get("inicio_viagem"), info_complementar=v.get("observacao") or "",
               codigo_numerico=uuid.UUID(str(viagem_id)).int % 100_000_000)
    if v.get("produto"):
        m.produto = {"tp_carga": v.get("tp_carga") or "05", "descricao": v["produto"], "ncm": v.get("ncm") or ""}

    if tp_emit in (1, 3):
        if not _digitos(v.get("rntrc")):
            raise FreteErro("Prestador de serviço de transporte: informe o RNTRC do transportador (8 números).")
        if not (v.get("ciot") or v.get("ciot_dispensado")):
            raise FreteErro("Informe o CIOT, gerado ANTES da viagem. Sem ele a SEFAZ rejeita o MDF-e do prestador de "
                            "serviço (rejeição 684, a partir de 23/11/2026). Só se a operação estiver nas dispensas da "
                            "Portaria SUROC 6/2026 (art. 29) marque \"CIOT dispensado\".")
    if v.get("ciot"):
        m.ciots = [B.Ciot(_digitos(v["ciot"]), _digitos(v.get("ciot_responsavel")) or cnpj)]
    if _d(v.get("vale_valor")) > 0:
        if len(_digitos(v.get("vale_fornecedor"))) != 14:
            raise FreteErro("Vale-pedágio: informe o CNPJ da fornecedora (14 números).")
        m.vales = [B.ValePedagio(_digitos(v["vale_fornecedor"]), _d(v["vale_valor"]), cnpj_pagador=cnpj,
                                 n_compra=v.get("vale_numero") or "", tipo=v.get("vale_tipo") or "")]
    ct = _reg(env, "core.parceiro", v.get("contratante_id"))
    if ct:
        m.contratantes = [B.Contratante(_digitos(ct.get("cpf_cnpj")), ct["nome"])]
    if _d(v.get("valor_frete")) > 0:
        pg = _reg(env, "core.parceiro", v.get("contratado_id"))
        if not pg:
            raise FreteErro("Informe o transportador contratado (quem recebe o frete).")
        if not (v.get("pix") or "").strip():
            raise FreteErro("Informe a chave PIX do transportador contratado (forma de recebimento do frete).")
        comps = [B.ComponenteFrete("04", _d(v["valor_frete"]))]
        if _d(v.get("vale_valor")) > 0:
            comps.append(B.ComponenteFrete("01", _d(v["vale_valor"])))
        total = sum((x.valor for x in comps), ZERO)
        parcelas = []
        if v.get("a_prazo"):
            if not v.get("vencimento"):
                raise FreteErro("Pagamento a prazo: informe o vencimento.")
            parcelas = [B.Parcela("1", v["vencimento"], total - _d(v.get("adiantamento")))]
        m.pagamentos = [B.PagamentoFrete(_digitos(pg.get("cpf_cnpj")), pg["nome"], comps, total, a_prazo=bool(v.get("a_prazo")),
                                         adiantamento=_d(v["adiantamento"]) if v.get("adiantamento") else None,
                                         parcelas=parcelas, pix=v["pix"].strip())]
    if v.get("seguradora") or v.get("apolice"):
        m.seguros = [B.Seguro(1, seguradora=v.get("seguradora") or "", seguradora_cnpj=_digitos(v.get("seguradora_cnpj")),
                              apolice=v.get("apolice") or "", averbacoes=[v["averbacao"]] if v.get("averbacao") else [])]
    # número e série: a rejeição reaproveita o número já reservado, o erro não consome outro
    origem = ("frete.viagem", str(viagem_id))
    m.numero, m.serie = faturamento.numero_da_origem(env, origem, "mdfe", 1)
    return m


# --------------------------------------------------------------------------- ações fiscais
def _atualizar(env, viagem_id, **vals):
    env["frete.viagem"].browse([viagem_id]).write(vals)


def emitir_viagem(env, viagem_id, *, permitir_producao: bool = False, em=None):
    """Emite o MDF-e da viagem. Rejeição fica gravada na viagem e no histórico fiscal (e sobe como ErroRejeicao)."""
    from mooduo.addons.mooduo_fiscal_br import servico as fiscal
    from mooduo.addons.mooduo_fiscal_br.emissor.mdfe import transmitter as T
    from mooduo.addons.mooduo_fiscal_br.emissor.nucleo.erros import ErroFiscal, ErroRejeicao
    from mooduo.addons.mooduo_fiscal_br.emissor.nucleo.transporte import ClienteSoap
    from mooduo.addons.mooduo_fiscal_br.repositorio import RepositorioBanco

    ctx = fiscal.contexto_emissao(env, "mdfe")            # habilitação, certificado e ambiente
    m = montar_mdfe(env, viagem_id)
    if "".join(c for c in m.emitente.documento if c.isalnum()) != "".join(c for c in env.company.cnpj if c.isalnum()):
        raise ErroFiscal("o emitente do MDF-e não é a empresa ativa")
    m.ambiente = ctx.ambiente
    repo = RepositorioBanco(env, "mdfe", origem=("frete.viagem", str(viagem_id)))
    try:
        r = T.emitir(m, ctx.assinador, ClienteSoap(ctx.sessao), repo, permitir_producao=permitir_producao, em=em)
    except ErroRejeicao as erro:
        _atualizar(env, viagem_id, mdfe_situacao="rejeitada", mdfe_motivo=f"{erro.cstat}: {erro.motivo}"[:500])
        raise
    _atualizar(env, viagem_id, estado="emitida", mdfe_chave=r.chave, mdfe_protocolo=r.protocolo,
               mdfe_situacao=r.situacao, mdfe_motivo=f"{r.cstat}: {r.motivo}"[:500])
    return r


def _contexto_evento(env, viagem_id):
    from mooduo.addons.mooduo_fiscal_br import servico as fiscal
    from mooduo.addons.mooduo_fiscal_br.emissor.nucleo.transporte import ClienteSoap
    from mooduo.addons.mooduo_fiscal_br.repositorio import RepositorioBanco

    v = _reg(env, "frete.viagem", viagem_id)
    if not v or v["estado"] != "emitida" or not v.get("mdfe_chave"):
        raise FreteErro("Só uma viagem com MDF-e autorizado pode receber este evento.")
    ctx = fiscal.contexto_emissao(env, "mdfe")
    return v, ctx, ClienteSoap(ctx.sessao), RepositorioBanco(env, "mdfe", origem=("frete.viagem", str(viagem_id)))


def encerrar_viagem(env, viagem_id, *, cod_municipio: str | None = None, data: dt.date | None = None, em=None):
    """Encerra o MDF-e no município onde a viagem termina (por padrão, o da última descarga)."""
    from mooduo.addons.mooduo_fiscal_br.emissor.mdfe import events as E

    v, ctx, soap, repo = _contexto_evento(env, viagem_id)
    if not cod_municipio:
        docs = list(env["frete.viagem_doc"].search(Filter.eq("viagem_id", viagem_id), order="sequencia desc, id desc", limit=1))
        cod_municipio = _digitos(dict(docs[0]._records[0]).get("cod_municipio")) if docs else ""
    if len(_digitos(cod_municipio)) != 7:
        raise FreteErro("Informe o município (código IBGE) onde a viagem termina.")
    hoje = data or clock.now().date()
    cstat, motivo, nprot, xml = E.encerrar(soap, ctx.assinador, ambiente=ctx.ambiente, documento=_digitos(env.company.cnpj),
                                          chave=v["mdfe_chave"], protocolo=v["mdfe_protocolo"], data=hoje,
                                          cod_municipio=_digitos(cod_municipio), confirmado=True, em=em)
    repo.registrar_evento(v["mdfe_chave"], E.TP_ENCERRAMENTO, cstat=cstat, motivo=motivo, protocolo=nprot, xml=xml)
    _atualizar(env, viagem_id, estado="encerrada", mdfe_situacao="encerrada", mdfe_motivo=f"{cstat}: {motivo}"[:500])
    return cstat, motivo


def cancelar_viagem(env, viagem_id, justificativa: str, *, em=None):
    from mooduo.addons.mooduo_fiscal_br.emissor.mdfe import events as E

    v, ctx, soap, repo = _contexto_evento(env, viagem_id)
    cstat, motivo, nprot, xml = E.cancelar(soap, ctx.assinador, ambiente=ctx.ambiente, documento=_digitos(env.company.cnpj),
                                          chave=v["mdfe_chave"], protocolo=v["mdfe_protocolo"],
                                          justificativa=justificativa, confirmado=True, em=em)
    repo.registrar_evento(v["mdfe_chave"], E.TP_CANCELAMENTO, cstat=cstat, motivo=motivo, protocolo=nprot, xml=xml)
    repo.gravar(v["mdfe_chave"], situacao="cancelada", cstat=cstat, motivo=motivo)
    _atualizar(env, viagem_id, estado="cancelada", mdfe_situacao="cancelada", mdfe_motivo=f"{cstat}: {motivo}"[:500])
    return cstat, motivo


def incluir_condutor(env, viagem_id, condutor_id, *, em=None):
    from mooduo.addons.mooduo_fiscal_br.emissor.mdfe import events as E

    v, ctx, soap, repo = _contexto_evento(env, viagem_id)
    cd = _reg(env, "frete.condutor", condutor_id)
    if not cd:
        raise FreteErro("Condutor não encontrado.")
    n = env["fiscal.evento"].search_count(Filter.and_(Filter.eq("chave", v["mdfe_chave"]),
                                                      Filter.eq("tp_evento", E.TP_INCLUSAO_CONDUTOR))) + 1
    cstat, motivo, nprot, xml = E.incluir_condutor(soap, ctx.assinador, ambiente=ctx.ambiente,
                                                   documento=_digitos(env.company.cnpj), chave=v["mdfe_chave"],
                                                   nome=cd["nome"], cpf=cd["cpf"], seq=n, em=em)
    repo.registrar_evento(v["mdfe_chave"], E.TP_INCLUSAO_CONDUTOR, n_seq=n, cstat=cstat, motivo=motivo, protocolo=nprot, xml=xml)
    return cstat, motivo
