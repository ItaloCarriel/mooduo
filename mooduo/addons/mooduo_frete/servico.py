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
LIBERA = {"estado", "mdfe_chave", "mdfe_protocolo", "mdfe_situacao", "mdfe_motivo", "ciot_estado",
          "ciot_verificador", "ciot_protocolo", "ciot_aviso", "ciot_motivo"}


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

            vals["nome"] = _seq.proximo(env, "frete.viagem", company_id=vals.get("company_id"))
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
                if valor not in (None, "") and not vals.get(campo) and campo in model._fields:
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
    if vals.get("cidade_id"):                       # a cidade escolhida manda: código IBGE e nome saem dela
        cidade = _reg(env, "clientes.cidade", vals["cidade_id"])
        if cidade:
            vals["cod_municipio"], vals["municipio"] = _digitos(cidade.get("codigo_ibge")), cidade.get("nome")
            estado = _reg(env, "clientes.estado", cidade.get("estado_id"))
            if estado and estado.get("codigo") and "uf" in model._fields:
                vals["uf"] = estado["codigo"]
    elif vals.get("cod_municipio") and "cidade_id" in model._fields and not (rec and rec.cidade_id):
        achada = env["clientes.cidade"].search(Filter.eq("codigo_ibge", vals["cod_municipio"]), limit=1)
        if achada:                                   # documento autorizado traz só o código: acha a cidade
            vals["cidade_id"] = achada.id
            estado = _reg(env, "clientes.estado", dict(achada._records[0]).get("estado_id"))
            if estado and estado.get("codigo") and "uf" in model._fields:
                vals["uf"] = estado["codigo"]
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
    from .models import placa_valida

    if not placa_valida(v["placa"]):
        raise FreteErro(f"A placa do veículo cadastrado está incompleta ou errada ({v['placa']!r}). Corrija na Frota: "
                        "7 caracteres, como ABC1234 ou ABC1D23.")
    return B.Veiculo(v["placa"], int(v["tara"] or 0), cap_kg=int(v.get("cap_kg") or 0), cap_m3=int(v.get("cap_m3") or 0),
                     renavam=v.get("renavam") or "", uf=v.get("uf") or "", tp_car=v.get("tp_car") or "00",
                     tp_rod=(v.get("tp_rod") or "03") if tracao else "03", interno=v.get("interno") or "", proprietario=prop)


def montar_mdfe(env, viagem_id, *, emissao: dt.datetime | None = None):
    """Monta o ``MDFe`` da viagem; qualquer dado que falta vira ``FreteErro`` com a mensagem para a tela."""
    from mooduo.addons.mooduo_fiscal_br import faturamento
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
    hoje = data or clock.hoje(env)
    cstat, motivo, nprot, xml = E.encerrar(soap, ctx.assinador, ambiente=ctx.ambiente, documento=_digitos(env.company.cnpj),
                                          chave=v["mdfe_chave"], protocolo=v["mdfe_protocolo"], data=hoje,
                                          cod_municipio=_digitos(cod_municipio), confirmado=True, em=em)
    repo.registrar_evento(v["mdfe_chave"], E.TP_ENCERRAMENTO, cstat=cstat, motivo=motivo, protocolo=nprot, xml=xml)
    _atualizar(env, viagem_id, estado="encerrada", mdfe_situacao="encerrada", mdfe_motivo=f"{cstat}: {motivo}"[:500])
    return cstat, motivo


def cancelar_viagem(env, viagem_id, justificativa: str, *, em=None):
    from mooduo.addons.mooduo_fiscal_br import cancelamento as Canc
    from mooduo.addons.mooduo_fiscal_br.emissor.mdfe import events as E
    from mooduo.addons.mooduo_fiscal_br.repositorio import InstanteSemFuso, XmlIlegivel, instante_cancelamento

    v, ctx, soap, repo = _contexto_evento(env, viagem_id)
    cstat, motivo, nprot, xml = E.cancelar(soap, ctx.assinador, ambiente=ctx.ambiente, documento=_digitos(env.company.cnpj),
                                          chave=v["mdfe_chave"], protocolo=v["mdfe_protocolo"],
                                          justificativa=justificativa, confirmado=True, em=em)
    doc = repo._achar(v["mdfe_chave"])
    try:
        instante = instante_cancelamento("mdfe", xml)
        datas = Canc.campos(doc, instante, "retorno" if instante else "estimada") if doc else {}
    except (InstanteSemFuso, XmlIlegivel, Canc.AntesDaEmissao) as exc:
        raise FreteErro(f"Cancelamento registrado na SEFAZ, mas o retorno veio sem data válida ({exc}). "
                        "Nada foi gravado: consulte a viagem e tente de novo.") from None
    repo.registrar_evento(v["mdfe_chave"], E.TP_CANCELAMENTO, cstat=cstat, motivo=motivo, protocolo=nprot, xml=xml)
    repo.gravar(v["mdfe_chave"], situacao="cancelada", cstat=cstat, motivo=motivo, **datas)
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


# --------------------------------------------------------------------------- CT-e (ficha de frete da fatura)
def preparar_conhecimento(model, vals, rec):
    env = model.env
    if rec and getattr(rec, "estado", "rascunho") != "rascunho" and not set(vals) <= {
            "estado", "cte_chave", "cte_protocolo", "cte_situacao", "cte_motivo"}:
        raise FreteErro("Este CT-e já foi emitido: a ficha não pode mais ser alterada. Cancele o CT-e para refazer.")
    if not rec and not vals.get("nome"):
        from mooduo.addons.mooduo_settings import sequencia as _seq

        vals["nome"] = _seq.proximo(env, "frete.conhecimento", company_id=vals.get("company_id"))
    return vals


def ficha_da_fatura(env, movimento_id):
    """A ficha de frete da fatura de cliente: a existente (não cancelada) ou uma nova, já com os dados da fatura."""
    mov = _reg(env, "fin.movimento", movimento_id)
    if not mov or mov.get("tipo") != "venda":
        raise FreteErro("O CT-e sai de uma fatura de cliente (venda).")
    achadas = [dict(r._records[0]) for r in env["frete.conhecimento"].search(Filter.eq("movimento_id", movimento_id),
                                                                              order="nome desc")]
    vivas = [a for a in achadas if a["estado"] != "cancelado"]
    if vivas:
        return env["frete.conhecimento"].browse([vivas[0]["id"]])
    return env["frete.conhecimento"].create({
        "movimento_id": movimento_id, "remetente_id": mov.get("parceiro_id"), "tomador": "0",
        "valor_frete": mov.get("valor_total"), "natureza": "PRESTACAO DE SERVICO DE TRANSPORTE"})


def ficha_do_carrinho(env, carrinho_id):
    """A ficha de frete (CT-e) do carrinho de uma venda: a existente (não cancelada) ou uma nova.

    Já nasce com o cliente como destinatário, o valor do frete do carrinho e a fatura mais recente do pedido."""
    car = _reg(env, "ped.carrinho", carrinho_id)
    if not car or car.get("tipo") != "entrega":
        raise FreteErro("O CT-e sai do carrinho de uma venda (entrega).")
    if car.get("estado") == "cancelado":
        raise FreteErro("Carrinho cancelado. Reabra antes de abrir a ficha de frete.")
    achadas = [dict(r._records[0]) for r in env["frete.conhecimento"].search(Filter.eq("carrinho_id", carrinho_id),
                                                                              order="nome desc")]
    vivas = [a for a in achadas if a["estado"] != "cancelado"]
    if vivas:
        return env["frete.conhecimento"].browse([vivas[0]["id"]])
    mov = None
    if car.get("venda_id"):
        faturas = [dict(r._records[0]) for r in env["fin.movimento"].search(
            Filter.and_(Filter.eq("venda_id", car["venda_id"]), Filter.not_in("estado", ["cancelado"])), order="data desc")]
        mov = faturas[0] if faturas else None
    return env["frete.conhecimento"].create({
        "carrinho_id": carrinho_id, "movimento_id": mov["id"] if mov else None,
        "destinatario_id": car.get("parceiro_id"), "tomador": "0",
        "valor_frete": car.get("frete_valor") or (mov or {}).get("valor_total"),
        "natureza": "PRESTACAO DE SERVICO DE TRANSPORTE"})


def _parte(env, parceiro_id, rotulo: str):
    from mooduo.addons.mooduo_fiscal_br import faturamento
    from mooduo.addons.mooduo_fiscal_br.emissor.cte import builder as B

    p = _reg(env, "core.parceiro", parceiro_id)
    if not p:
        raise FreteErro(f"Informe o {rotulo}.")
    uf = (p.get("estado") or "").upper()
    ibge = faturamento._ibge_do_cliente(env, p, uf)
    doc = _digitos(p.get("cpf_cnpj"))
    faltam = [n for n, ok in (("CPF/CNPJ", len(doc) in (11, 14)), ("logradouro", bool(p.get("logradouro"))),
                              ("bairro", bool(p.get("bairro"))), ("UF", bool(uf)), ("cidade (código IBGE)", len(ibge) == 7))
              if not ok]
    if faltam:
        raise FreteErro(f"O cadastro do {rotulo} ({p['nome']}) está incompleto para o CT-e: {', '.join(faltam)}.")
    cidade = p.get("cidade") or ibge
    ie = "" if (p.get("inscricao_estadual") or "").strip().upper() in ("", "ISENTO") else _digitos(p.get("inscricao_estadual"))
    end = B.Endereco(p["logradouro"], p.get("numero") or "S/N", p["bairro"], ibge, cidade, uf, _digitos(p.get("cep")),
                     p.get("complemento") or "")
    return B.Parte(doc, p["nome"], end, ie=ie, fone=_digitos(p.get("telefone")), email=p.get("email") or ""), (ibge, cidade, uf)


def montar_cte(env, conhecimento_id, *, emissao: dt.datetime | None = None):
    from mooduo.addons.mooduo_fiscal_br import faturamento
    from mooduo.addons.mooduo_fiscal_br.emissor.cte import builder as B

    f = _reg(env, "frete.conhecimento", conhecimento_id)
    if not f:
        raise FreteErro("Ficha de frete não encontrada nesta empresa.")
    if f["estado"] != "rascunho":
        raise FreteErro("Este CT-e já foi emitido.")
    rem, loc_rem = _parte(env, f.get("remetente_id"), "remetente")
    dest, loc_dest = _parte(env, f.get("destinatario_id"), "destinatário")
    docs = [dict(x._records[0]) for x in env["frete.conhecimento_doc"].search(Filter.eq("conhecimento_id", conhecimento_id),
                                                                               order="sequencia, id")]
    if not docs:
        raise FreteErro("Inclua ao menos uma NF-e transportada.")
    mov = _reg(env, "fin.movimento", f.get("movimento_id"))
    valor = _d(f.get("valor_frete")) or _d(mov.get("valor_total"))
    carga_valor = _d(f.get("carga_valor")) or sum((_d(x.get("valor")) for x in docs), ZERO)
    carga_peso = _d(f.get("carga_peso")) or sum((_d(x.get("peso")) for x in docs), ZERO)
    if valor <= 0:
        raise FreteErro("Informe o valor do frete (ou use uma fatura com total).")
    if carga_valor <= 0 or carga_peso <= 0:
        raise FreteErro("Informe o valor e o peso da carga (ou o valor e o peso em cada NF-e).")
    if len(_digitos(f.get("rntrc"))) != 8:
        raise FreteErro("Informe o RNTRC do transportador (8 números).")
    cfop = _digitos(_reg(env, "entrada.cfop", f.get("cfop_id")).get("codigo"))
    if len(cfop) != 4:
        raise FreteErro("Informe o CFOP do frete (4 números): 5353 dentro do estado, 6353 para outro estado.")
    c = env.company
    end = B.Endereco(c.logradouro or "", c.numero or "S/N", c.bairro or "", c.municipio_ibge or "", c.municipio or "",
                     c.uf, _digitos(c.cep), c.complemento or "", _digitos(c.telefone))
    if not (end.logradouro and end.bairro and len(_digitos(end.cod_municipio)) == 7):
        raise FreteErro("O cadastro da empresa está incompleto para o CT-e (endereço, bairro e código IBGE da cidade).")
    emitente = B.EmitenteCTe(_digitos(c.cnpj), c.razao_social, end, _digitos(c.inscricao_estadual),
                             crt=int(c.crt or 3), fantasia=c.nome_fantasia or "")
    tomador = int(f.get("tomador") or 0)
    parte_toma = rem if tomador == 0 else dest
    if (c.regime_tributario or "") == "simples":
        icms = {"simples": True}
    elif f["icms_cst"] == "00":
        if _d(f.get("icms_aliquota")) <= 0:
            raise FreteErro("Informe a alíquota do ICMS do frete (ou escolha isento/não tributado).")
        icms = {"cst": "00", "base": valor, "aliquota": _d(f["icms_aliquota"]),
                "valor": (valor * _d(f["icms_aliquota"]) / CEM).quantize(Decimal("0.01"))}
    else:
        icms = {"cst": f["icms_cst"]}
    comps = [("Frete valor", valor - _d(f.get("pedagio")))]
    if _d(f.get("pedagio")) > 0:
        comps.append(("Pedagio", _d(f["pedagio"])))
    cte = B.CTe(emitente=emitente, numero=0, cfop=cfop,
                natureza=f.get("natureza") or "PRESTACAO DE SERVICO DE TRANSPORTE", remetente=rem, destinatario=dest,
                valor_prestacao=valor, carga_valor=carga_valor, carga_peso=carga_peso,
                produto=f.get("produto") or "CARGA GERAL", chaves_nfe=[x["chave"] for x in docs],
                mun_ini=(loc_rem[0], loc_rem[1], loc_rem[2]), mun_fim=(loc_dest[0], loc_dest[1], loc_dest[2]),
                rntrc=f["rntrc"], tomador=tomador, icms=icms, componentes=comps, unidade=f.get("unidade") or "01",
                observacao=f.get("observacao") or "", emissao=emissao, ind_ie_toma=1 if parte_toma.ie else 9,
                codigo_numerico=uuid.UUID(str(conhecimento_id)).int % 100_000_000)
    cte.numero, cte.serie = faturamento.numero_da_origem(env, ("frete.conhecimento", str(conhecimento_id)), "cte", 1)
    return cte


def emitir_conhecimento(env, conhecimento_id, *, permitir_producao: bool = False, em=None):
    from mooduo.addons.mooduo_fiscal_br import servico as fiscal
    from mooduo.addons.mooduo_fiscal_br.emissor.cte import transmitter as T
    from mooduo.addons.mooduo_fiscal_br.emissor.nucleo.erros import ErroFiscal, ErroRejeicao
    from mooduo.addons.mooduo_fiscal_br.emissor.nucleo.transporte import ClienteSoap
    from mooduo.addons.mooduo_fiscal_br.repositorio import RepositorioBanco

    ctx = fiscal.contexto_emissao(env, "cte")
    c = montar_cte(env, conhecimento_id)
    if c.emitente.cnpj != _digitos(env.company.cnpj):
        raise ErroFiscal("o emitente do CT-e não é a empresa ativa")
    c.ambiente = ctx.ambiente
    repo = RepositorioBanco(env, "cte", origem=("frete.conhecimento", str(conhecimento_id)))
    ficha = env["frete.conhecimento"].browse([conhecimento_id])
    try:
        r = T.emitir(c, ctx.assinador, ClienteSoap(ctx.sessao), repo, permitir_producao=permitir_producao, em=em)
    except ErroRejeicao as erro:
        ficha.write({"cte_situacao": "rejeitada", "cte_motivo": f"{erro.cstat}: {erro.motivo}"[:500]})
        raise
    ficha.write({"estado": "emitido", "cte_chave": r.chave, "cte_protocolo": r.protocolo, "cte_situacao": r.situacao,
                 "cte_motivo": f"{r.cstat}: {r.motivo}"[:500]})
    return r


def cancelar_conhecimento(env, conhecimento_id, justificativa: str, *, em=None):
    from mooduo.addons.mooduo_fiscal_br import cancelamento as Canc
    from mooduo.addons.mooduo_fiscal_br import servico as fiscal
    from mooduo.addons.mooduo_fiscal_br.emissor.cte import transmitter as T
    from mooduo.addons.mooduo_fiscal_br.emissor.nucleo.transporte import ClienteSoap
    from mooduo.addons.mooduo_fiscal_br.repositorio import InstanteSemFuso, RepositorioBanco, XmlIlegivel, instante_cancelamento

    f = _reg(env, "frete.conhecimento", conhecimento_id)
    if not f or f["estado"] != "emitido" or not f.get("cte_chave"):
        raise FreteErro("Só um CT-e autorizado pode ser cancelado.")
    ctx = fiscal.contexto_emissao(env, "cte")
    repo = RepositorioBanco(env, "cte", origem=("frete.conhecimento", str(conhecimento_id)))
    cstat, motivo, nprot, xml = T.cancelar(ClienteSoap(ctx.sessao), ctx.assinador, uf=env.company.uf, ambiente=ctx.ambiente,
                                           documento=_digitos(env.company.cnpj), chave=f["cte_chave"],
                                           protocolo=f["cte_protocolo"], justificativa=justificativa, confirmado=True, em=em)
    doc = repo._achar(f["cte_chave"])
    try:
        instante = instante_cancelamento("cte", xml)
        datas = Canc.campos(doc, instante, "retorno" if instante else "estimada") if doc else {}
    except (InstanteSemFuso, XmlIlegivel, Canc.AntesDaEmissao) as exc:
        raise FreteErro(f"Cancelamento registrado na SEFAZ, mas o retorno veio sem data válida ({exc}). "
                        "Nada foi gravado: consulte o conhecimento e tente de novo.") from None
    repo.registrar_evento(f["cte_chave"], T.TP_CANCELAMENTO, cstat=cstat, motivo=motivo, protocolo=nprot, xml=xml)
    repo.gravar(f["cte_chave"], situacao="cancelada", cstat=cstat, motivo=motivo, **datas)
    env["frete.conhecimento"].browse([conhecimento_id]).write(
        {"estado": "cancelado", "cte_situacao": "cancelada", "cte_motivo": f"{cstat}: {motivo}"[:500]})
    return cstat, motivo


# --------------------------------------------------------------------------- CIOT (API da ANTT)
def _cliente_antt(env, viagem_id, *, permitir_producao: bool):
    from mooduo.addons.mooduo_fiscal_br import servico as fiscal

    from . import ciot as C

    ctx = fiscal.contexto_emissao(env, "mdfe")          # habilitação, certificado e ambiente (mTLS com o da empresa)
    return C.ClienteAntt(ctx.sessao, ctx.ambiente, permitir_producao=permitir_producao)


def declarar_ciot(env, viagem_id, *, permitir_producao: bool = False, agora: dt.datetime | None = None):
    """Declara a operação à ANTT (carga lotação) e guarda o código verificador e o protocolo na viagem.
    Só para a ETC que ela mesma transporta; contratação de TAC/terceiro é pela instituição de pagamento."""
    from . import ciot as C

    v = _reg(env, "frete.viagem", viagem_id)
    if not v:
        raise FreteErro("Viagem não encontrada nesta empresa.")
    if v["estado"] != "rascunho":
        raise FreteErro("O CIOT se declara antes de emitir o MDF-e (a viagem ainda precisa estar em rascunho).")
    if v.get("ciot_estado") == "declarado":
        raise FreteErro("O CIOT desta viagem já foi declarado à ANTT.")
    if len(_digitos(v.get("ciot"))) != 12:
        raise FreteErro("Informe o identificador do CIOT (12 números), gerado com o GeradorCIOT da ANTT.")
    cnpj = _digitos(env.company.cnpj)
    contratado = _reg(env, "core.parceiro", v.get("contratado_id"))
    if contratado and _digitos(contratado.get("cpf_cnpj")) != cnpj:
        raise FreteErro("Transportador autônomo ou de terceiro: o CIOT é gerado pela instituição de pagamento. Informe o "
                        "código na viagem; a API da ANTT serve só para a transportadora que ela mesma transporta.")
    faltam = [r for r, ok in (("o RNTRC do transportador", len(_digitos(v.get("rntrc"))) >= 8),
                              ("o contratante do frete", bool(v.get("contratante_id"))),
                              ("o CPF/CNPJ do destinatário da carga", len(_digitos(v.get("ciot_destinatario"))) in (11, 14)),
                              ("o valor do frete", _d(v.get("valor_frete")) > 0),
                              ("a chave PIX do transportador", bool((v.get("pix") or "").strip())),
                              ("a distância percorrida (km)", int(v.get("ciot_distancia") or 0) > 0),
                              ("o código da natureza da carga", bool(_digitos(v.get("ciot_natureza")))),
                              ("a data prevista de fim da viagem", bool(v.get("ciot_fim_viagem"))),
                              ("o início da viagem", bool(v.get("inicio_viagem"))),
                              ("o veículo de tração", bool(v.get("veiculo_id"))),
                              ("o município de carregamento", bool(v.get("cidade_carga_id")))) if not ok]
    if faltam:
        raise FreteErro("Para declarar o CIOT informe " + ", ".join(faltam) + ".")
    docs = [dict(x._records[0]) for x in env["frete.viagem_doc"].search(Filter.eq("viagem_id", viagem_id),
                                                                         order="sequencia desc, id desc", limit=1)]
    destino = _digitos(docs[0].get("cod_municipio")) if docs else ""
    if len(destino) != 7:
        raise FreteErro("Inclua o documento com o município de descarga (destino da operação).")
    cidade = _reg(env, "clientes.cidade", v["cidade_carga_id"])
    rntrc = _digitos(v["rntrc"])
    veiculos = []
    for k in ("veiculo_id", "reboque_id", "reboque2_id", "reboque3_id"):
        ve = _reg(env, "frete.veiculo", v.get(k))
        if not ve:
            continue
        if not int(ve.get("n_eixos") or 0):
            raise FreteErro(f"Informe o número de eixos do veículo {ve['placa']} (cadastro da frota).")
        veiculos.append({"Placa": ve["placa"], "RNTRCVeiculo": rntrc.zfill(9), "NumeroEixos": int(ve["n_eixos"])})
    cliente = _cliente_antt(env, viagem_id, permitir_producao=permitir_producao)
    placas = [x["Placa"] for x in veiculos]
    frota = cliente.consultar_frota(cnpj, cnpj, rntrc, placas)           # pré-checagem: o veículo é da frota da ETC?
    for item in frota.get("Frota") or []:
        if str(item.get("SituacaoVeiculoFrotaTransportador")).lower() in ("false", "0"):
            raise FreteErro(f"O veículo {item.get('PlacaVeiculo')} não pertence à frota desta empresa no RNTRC: o CIOT "
                            "tem de ser gerado pela instituição de pagamento.")
    ct = _reg(env, "core.parceiro", v["contratante_id"])
    peso = _d(v.get("peso_carga")) or sum((_d(x.get("peso")) for x in (dict(y._records[0]) for y in env[
        "frete.viagem_doc"].search(Filter.eq("viagem_id", viagem_id)))), ZERO)
    if (v.get("unidade") or "01") == "02":
        peso *= 1000                                                     # TON -> kg (unidade a conferir na homologação)
    if peso <= 0:
        raise FreteErro("Informe o peso da carga.")
    ini = v["inicio_viagem"]
    total = _d(v["valor_frete"])
    corpo = C.montar_declaracao(
        id_operacao=v["ciot"], contratado=cnpj, rntrc_contratado=rntrc, contratante=ct.get("cpf_cnpj"),
        destinatario=v["ciot_destinatario"], valor_frete=total, agora=agora or clock.now(), inicio=ini.date() if hasattr(ini, "date") else ini,
        fim=v["ciot_fim_viagem"], veiculos=veiculos, origem_ibge=_digitos(cidade.get("codigo_ibge")), destino_ibge=destino,
        distancia_km=int(v["ciot_distancia"]), natureza=v["ciot_natureza"], peso_kg=peso, tipo_carga=int(v.get("tp_carga") or 5),
        pagamento=C.montar_pagamento(creditado=cnpj, pix=v["pix"].strip(), a_prazo=bool(v.get("a_prazo")),
                                     parcelas=[(1, v["vencimento"], total - _d(v.get("adiantamento")))] if v.get("a_prazo") and v.get("vencimento") else []),
        composicao=bool(len(veiculos) > 1))
    resposta = cliente.declarar(corpo)
    ver = _digitos(resposta.get("CodigoVerificador"))
    _atualizar(env, viagem_id, ciot_estado="declarado", ciot_verificador=ver, ciot_protocolo=str(resposta.get("Protocolo") or ""),
               ciot_aviso=str(resposta.get("AvisoTransportador") or ""), ciot_motivo=str(resposta.get("Mensagem") or "")[:300])
    return resposta


def _ciot16(v) -> str:
    if v.get("ciot_estado") != "declarado" or len(_digitos(v.get("ciot_verificador"))) != 4:
        raise FreteErro("Este CIOT não foi declarado por aqui (ou ainda não tem o código verificador).")
    return _digitos(v["ciot"]) + _digitos(v["ciot_verificador"])


def encerrar_ciot(env, viagem_id, *, permitir_producao: bool = False):
    v = _reg(env, "frete.viagem", viagem_id)
    if not v:
        raise FreteErro("Viagem não encontrada nesta empresa.")
    codigo = _ciot16(v)
    peso = _d(v.get("peso_carga")) or ZERO
    if (v.get("unidade") or "01") == "02":
        peso *= 1000
    if peso <= 0:
        raise FreteErro("Informe o peso da carga para encerrar o CIOT.")
    r = _cliente_antt(env, viagem_id, permitir_producao=permitir_producao).encerrar(codigo, peso)
    _atualizar(env, viagem_id, ciot_estado="encerrado", ciot_motivo=str(r.get("Mensagem") or "")[:300])
    return r


def cancelar_ciot(env, viagem_id, motivo: str, *, permitir_producao: bool = False):
    v = _reg(env, "frete.viagem", viagem_id)
    if not v:
        raise FreteErro("Viagem não encontrada nesta empresa.")
    if len(" ".join(motivo.split())) < 10:
        raise FreteErro("Informe o motivo do cancelamento do CIOT.")
    codigo = _ciot16(v)
    r = _cliente_antt(env, viagem_id, permitir_producao=permitir_producao).cancelar(codigo, " ".join(motivo.split()))
    _atualizar(env, viagem_id, ciot_estado="cancelado", ciot_motivo=str(r.get("Mensagem") or "")[:300])
    return r


def gerar_ciot_id(env, viagem_id, *, sessao=None):
    """Pede à ANTT o identificador de 12 números e grava na viagem (``ciot`` e quem gerou). Ação real no serviço da ANTT:
    a tela pede confirmação. Só para a ETC que ela mesma transporta (o documento é o da empresa)."""
    import httpx

    from mooduo.addons.mooduo_settings.models import get_values

    from . import ciot as C

    v = _reg(env, "frete.viagem", viagem_id)
    if not v:
        raise FreteErro("Viagem não encontrada nesta empresa.")
    if v["estado"] != "rascunho":
        raise FreteErro("O CIOT se gera antes de emitir o MDF-e.")
    if v.get("ciot"):
        raise FreteErro("Esta viagem já tem um CIOT.")
    if v["tp_emit"] == "2":
        raise FreteErro("Carga própria não exige CIOT.")
    chave = get_values(env, ["frete.ciot_chave_gerador"])["frete.ciot_chave_gerador"]
    cnpj = _digitos(env.company.cnpj)
    gerador = C.GeradorCiot(sessao or httpx.Client(), chave)
    codigo = gerador.gerar(cnpj)
    _atualizar(env, viagem_id, ciot=codigo, ciot_responsavel=cnpj)
    return codigo


# --------------------------------------------------------------------------- preenchimento ao selecionar
OBSERVADOS = {"frete.viagem": ["cidade_carga_id", "veiculo_id", "contratado_id", "tp_emit"],
              "frete.conhecimento": ["remetente_id", "destinatario_id"]}


def _rel(env, modelo: str, rid):
    r = _reg(env, modelo, rid)
    if not r:
        return None
    rec = env[modelo].browse([rid])
    return {"valor": str(rid), "label": rec.display_name if hasattr(rec, "display_name") else r.get("nome") or str(rid)}


def _cfop(env, codigo: str):
    """``("cfop_id", id, rótulo)`` do CFOP na tabela, ou vazio se a tabela ainda não o tem."""
    rec = env["entrada.cfop"].search(Filter.eq("codigo", codigo), limit=1)
    if not rec:
        return ("cfop_id", None)
    return ("cfop_id", str(rec.id), rec.display_name)


def sugestoes(env, modelo: str, campo: str, valor, atuais: dict) -> dict:
    """O que preencher quando ``campo`` ganha ``valor`` no formulário. Só vale para campo vazio (a tela confere):
    nunca sobrescreve o que a pessoa digitou. Cada item: ``{"valor": ..., "label": ...}`` (label só em relação)."""
    out: dict[str, dict] = {}
    if not valor:
        return out

    def poe(nome, v, label=None):
        if v not in (None, "", False):
            out[nome] = {"valor": v, **({"label": label} if label else {})}

    if modelo == "frete.viagem":
        if campo == "cidade_carga_id":
            cid = _reg(env, "clientes.cidade", valor)
            est = _reg(env, "clientes.estado", cid.get("estado_id"))
            poe("uf_ini", est.get("codigo"))
        elif campo == "veiculo_id":
            v = _reg(env, "frete.veiculo", valor)
            if v and not v.get("proprio"):                # veículo de terceiro: o dono é o contratado e traz o RNTRC
                dono = _rel(env, "core.parceiro", v.get("prop_parceiro_id"))
                if dono:
                    poe("contratado_id", dono["valor"], dono["label"])
                poe("rntrc", v.get("prop_rntrc"))
            if v and v.get("eixos"):
                pass
        elif campo == "tp_emit":
            if str(valor) in ("1", "3"):
                poe("tp_transp", "1")
    elif modelo == "frete.conhecimento":
        if campo in ("remetente_id", "destinatario_id"):
            outro = atuais.get("destinatario_id" if campo == "remetente_id" else "remetente_id")
            a, b = _reg(env, "core.parceiro", valor), _reg(env, "core.parceiro", outro)
            if a and b:
                ufs = {(a.get("estado") or "").upper(), (b.get("estado") or "").upper()}
                if len(ufs) == 1 and "" not in ufs:
                    poe(*_cfop(env, "5353"))               # dentro do estado
                elif len(ufs) == 2 and "" not in ufs:
                    poe(*_cfop(env, "6353"))               # para outro estado
    return out
