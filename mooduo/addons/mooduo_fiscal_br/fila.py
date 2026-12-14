"""Fila de transmissão da NFC-e emitida em contingência offline (tpEmis 9).

Plano do PDV, etapa E6, e parecer do Fiscal Mooduo (orientacao-pdv-exe.md, itens 1.2, 3.1 e 4.3):

* Estados: ``contingencia`` → ``transmitindo`` → ``autorizada`` | ``rejeitada`` | ``denegada`` | ``duplicada`` |
  ``ocorrencia``. A situação do documento (``fiscal.emitido``) continua ``contingencia`` até a autorização.
* **Idempotência pela chave:** antes de cada envio a chave é consultada (``NfeConsultaProtocolo``). Se a SEFAZ já
  tem a nota (o retorno de uma tentativa anterior se perdeu, ou o servidor reiniciou no meio da fila), o protocolo é
  adotado e nada é reenviado. Por isso reiniciar no meio da fila não duplica nem perde nota.
* **539** (mesmo número com outra chave) para a nota: ``ocorrencia``, nunca reenviar nem renumerar sem o Fiscal.
  **204** (duplicidade) é resolvida pela consulta (adota). **108/109** (serviço paralisado) e falha de rede: a nota
  continua em contingência, com espera crescente, e a fila para nesta passagem.
* **Ordem:** número crescente dentro de cada série; uma rejeição não trava as outras notas.
* **Prazo interno: 24 h da emissão** (cStat 150 depois disso), com **alerta a partir de 12 h** sem autorização.
* **Cancelamento** de NFC-e em contingência não existe antes da autorização: o pedido fica na fila e o evento só é
  enviado depois da autorização, dentro de 30 min (no AM, contados da emissão; nas outras UFs, da autorização).
  Fora da janela, vai para a conciliação do gerente.
"""

from __future__ import annotations

import datetime as dt
import logging

from lxml import etree

from .emissor.nfe import transmitter as nfe_transmitter

from mooduo import clock
from mooduo.orm import Filter

from . import cancelamento
from .emissor.nucleo.erros import ErroFiscal, ErroRejeicao, ErroSchema, ErroTransporte
from .emissor.nucleo.matriz import momento_transmissao

log = logging.getLogger("mooduo.fiscal.fila")

PRAZO = dt.timedelta(hours=24)
ALERTA = dt.timedelta(hours=12)
JANELA_CANCELAMENTO = dt.timedelta(minutes=30)
PENDENTES = ("contingencia", "transmitindo")
SEM_AUTORIZACAO = ("contingencia", "transmitindo", "rejeitada", "ocorrencia")
SERVICO_PARALISADO = {108, 109}
DUPLICIDADE_OUTRA_CHAVE = {539}
LIMITE_POR_PASSAGEM = 30


def disponivel(env) -> bool:
    return "fiscal.fila_nfce" in env


def _espera(tentativas: int) -> dt.timedelta:
    """Espera crescente entre tentativas: 1, 2, 4, 8... minutos, no máximo 30."""
    return dt.timedelta(minutes=min(30, 2 ** max(0, tentativas - 1)))


def _do_documento(env, chave: str):
    return env["fiscal.fila_nfce"].search(Filter.eq("chave", chave), limit=1)


def enfileirar(env, doc, *, dh_emi: dt.datetime, dh_cont: dt.datetime | None):
    """Põe (ou devolve) a NFC-e em contingência na fila. A mesma chave nunca vira dois itens.

    Uma nota rejeitada que foi corrigida e reassinada com a mesma chave volta para ``contingencia``."""
    if not disponivel(env):
        return None
    item = _do_documento(env, doc.chave)
    agora = clock.now()
    if item:
        if item.estado in ("rejeitada", "ocorrencia"):
            item.write({"estado": "contingencia", "proxima_tentativa_em": None, "atualizado_em": agora})
        return item
    return env["fiscal.fila_nfce"].create({
        "emitido_id": doc.id, "chave": doc.chave, "serie": doc.serie, "numero": doc.numero, "dh_emi": dh_emi,
        "dh_cont": dh_cont, "estado": "contingencia", "tentativas": 0, "criado_em": agora, "atualizado_em": agora})


def contingencia_desde(env) -> dt.datetime | None:
    """Quando a empresa entrou na contingência atual: o ``dhCont`` mais antigo das notas ainda não transmitidas.

    Notas da mesma queda saem com o mesmo ``dhCont``; quando a fila esvazia, a próxima queda começa outra data."""
    if not disponivel(env):
        return None
    itens = env["fiscal.fila_nfce"].search(Filter.and_(Filter.in_("estado", list(PENDENTES)), Filter.not_null("dh_cont")),
                                            order="dh_cont", limit=1)
    return itens.dh_cont if itens else None


def pedir_cancelamento(env, doc, justificativa: str, *, usuario_id=None, agora: dt.datetime | None = None):
    """Cancelamento de uma NFC-e em contingência ainda não autorizada: fica pedido na fila.

    A nota já impressa existe (AS 19/16 cl. 11 §3º) e segue para a SEFAZ; o evento de cancelamento vai depois da
    autorização, se ainda couber na janela de 30 min. Nada é baixado só localmente."""
    texto = " ".join(str(justificativa or "").split())
    if not 15 <= len(texto) <= 255:
        raise ErroFiscal("A justificativa do cancelamento precisa ter entre 15 e 255 caracteres.")
    agora = agora or clock.now()
    item = _do_documento(env, doc.chave)
    if not item:
        item = enfileirar(env, doc, dh_emi=_dh_emi_do_xml(doc) or doc.criado_em or agora, dh_cont=None)
    item.write({"cancelar_justificativa": texto, "cancelar_pedido_em": agora,
                "cancelar_pedido_por": usuario_id or env.user_id, "cancelamento_estado": "pendente",
                "atualizado_em": agora})
    doc.write({"motivo": "Cancelamento pedido. A NFC-e será transmitida e cancelada logo depois da autorização."})
    return item


def _dh_emi_do_xml(doc) -> dt.datetime | None:
    import re

    achado = re.search(r"<(?:\w+:)?dhEmi>([^<]+)<", doc.xml_assinado or "")
    if not achado:
        return None
    try:
        return dt.datetime.fromisoformat(achado.group(1).strip())
    except ValueError:
        return None


def dh_recbto_do_protocolo(doc) -> dt.datetime | None:
    """O ``dhRecbto`` do protocolo de autorização (``protNFe``) no XML autorizado: a hora em que a SEFAZ autorizou."""
    import re

    xml = (doc.xml_autorizado or "") if doc else ""
    if isinstance(xml, bytes):
        xml = xml.decode("utf-8", "replace")
    prot = re.search(r"<(?:\w+:)?protNFe\b.*?</(?:\w+:)?protNFe>", xml, re.S)
    achado = re.search(r"<(?:\w+:)?dhRecbto>([^<]+)<", prot.group(0) if prot else "")
    if not achado:
        return None
    try:
        return dt.datetime.fromisoformat(achado.group(1).strip())
    except ValueError:
        return None


def _inicio_janela_cancelamento(env, item, agora: dt.datetime) -> dt.datetime:
    """30 min contados da autorização (AS 19/16 cl. 15); no AM, da emissão (Decreto 34.459/2014 art. 7º II)."""
    if (env.company.uf or "").upper() == "AM":
        return item.dh_emi
    # N3 (Fiscal): fora do AM, 30 min da autorização de uso (AS 19/16 cl. 15) = dhRecbto do protocolo, não a hora em
    # que o servidor processou a fila (a autorização pode ter vindo de uma tentativa cuja resposta se perdeu).
    doc = env["fiscal.emitido"].browse([item.emitido_id])
    recebida = dh_recbto_do_protocolo(doc)
    if recebida is not None and item.dh_emi is not None and recebida < item.dh_emi:
        recebida = None                           # protocolo incoerente: usa a hora registrada pela fila
    return recebida or item.autorizada_em or agora


def _cancelar_depois_da_autorizacao(env, item, *, permitir_producao: bool, agora: dt.datetime) -> None:
    from . import servico

    doc = env["fiscal.emitido"].browse([item.emitido_id])
    if not doc or doc.situacao == "cancelada":
        item.write({"cancelamento_estado": "feito", "atualizado_em": agora})
        return
    if agora - _inicio_janela_cancelamento(env, item, agora) > JANELA_CANCELAMENTO:
        item.write({"cancelamento_estado": "conciliacao", "atualizado_em": agora,
                    "ultimo_erro": "Janela de 30 min do cancelamento fechada: precisa da conciliação do gerente "
                                   "(cancelamento extemporâneo ou substituição, conforme a UF)."})
        log.warning("NFC-e %s autorizada fora da janela de cancelamento: conciliação do gerente", item.chave)
        return
    try:
        servico.cancelar_documento(env, doc, item.cancelar_justificativa, permitir_producao=permitir_producao)
    except ErroTransporte:
        return                                    # tenta de novo na próxima passagem, se ainda couber na janela
    except ErroFiscal as exc:
        item.write({"cancelamento_estado": "conciliacao", "ultimo_erro": str(exc)[:255], "atualizado_em": agora})
        return
    item.write({"cancelamento_estado": "feito", "atualizado_em": agora})


def _cancelamentos_pendentes(env, *, permitir_producao: bool, agora: dt.datetime) -> None:
    itens = env["fiscal.fila_nfce"].search(Filter.and_(
        Filter.eq("estado", "autorizada"), Filter.eq("cancelamento_estado", "pendente")), order="serie, numero", limit=30)
    for item in itens:
        _cancelar_depois_da_autorizacao(env, item, permitir_producao=permitir_producao, agora=agora)


def processar(env, *, permitir_producao: bool | None = None, em=None, agora: dt.datetime | None = None,
              limite: int = LIMITE_POR_PASSAGEM) -> list:
    """Transmite as NFC-e da fila (número crescente por série). Devolve os resultados autorizados/denegados.

    Uma passagem por empresa de cada vez (trava consultiva na transação): outra tela que pedir a fila ao mesmo tempo
    simplesmente não faz nada."""
    from .emissor.nfe import transmitter as nfe_transmitter
    from .repositorio import RepositorioBanco
    from . import servico

    if not disponivel(env) or not servico.habilitado(env, "nfce"):
        return []
    agora = agora or clock.now()
    pendentes = Filter.and_(Filter.in_("estado", list(PENDENTES)),
                            Filter.or_(Filter.is_null("proxima_tentativa_em"), Filter.le("proxima_tentativa_em", agora)))
    if not env["fiscal.fila_nfce"].search_count(pendentes) and not env["fiscal.fila_nfce"].search_count(Filter.and_(
            Filter.eq("estado", "autorizada"), Filter.eq("cancelamento_estado", "pendente"))) and not (
            _tem_coluna_normal(env) and env["fiscal.fila_nfce"].search_count(
                Filter.eq("normal_conferencia", "pendente"))):
        return []
    got = env.conn.execute("SELECT pg_try_advisory_xact_lock(hashtext(%s))",
                           ("fiscal.fila_nfce:" + str(env.company_id),)).fetchone()[0]
    if not got:
        return []
    if permitir_producao is None:
        permitir_producao = servico.ambiente_configurado(env) == 1
    ctx = servico.contexto_emissao(env, "nfce")
    soap = servico.ClienteSoap(ctx.sessao)
    repo = RepositorioBanco(env, "nfce")
    uf = env.company.uf
    # NT 2026.005: o pacote XSD é o do momento da TRANSMISSÃO no fuso da empresa, não o do dhEmi nem o do processo
    em = em if em is not None else momento_transmissao(env)
    feitos = []
    for item in env["fiscal.fila_nfce"].search(pendentes, order="serie, numero", limit=limite):
        doc = env["fiscal.emitido"].browse([item.emitido_id])
        if doc and doc.situacao in ("autorizada", "denegada"):
            item.write({"estado": doc.situacao, "autorizada_em": item.autorizada_em or agora, "atualizado_em": agora})
            continue
        if not doc or not doc.xml_assinado:
            item.write({"estado": "ocorrencia", "ultimo_erro": "Documento sem XML assinado: confira com o Fiscal.",
                        "atualizado_em": agora})
            continue
        if _tem_coluna_normal(env) and item.normal_conferencia == "pendente":
            # R2-1 (Fiscal, rodada 2 do #205; AS 19/16 cl. 11 §2º I e II e §3º): a NFC-e normal desta venda ficou sem
            # retorno. Ela é consultada ANTES de transmitir a contingência: se já estiver autorizada, a contingência não
            # vai à SEFAZ (voltaria 539) e o item vai para a conciliação do gerente; sem rede, nada sai nesta passagem.
            try:
                if _normal_impede_envio(env, item, doc, soap, repo, uf=uf, em=em, agora=agora):
                    continue
            except ErroTransporte as exc:
                _voltar_para_contingencia(item, f"Sem conexão com a SEFAZ para conferir a NFC-e normal: {exc}", agora)
                servico._abrir_janela(env.company_id)
                break
        ambiente = int(doc.ambiente)
        item.write({"estado": "transmitindo", "tentativas": (item.tentativas or 0) + 1, "transmitindo_desde": agora,
                    "atualizado_em": agora})
        try:
            r = nfe_transmitter.adotar_da_consulta(doc.xml_assinado, soap, repo, uf=uf, ambiente=ambiente, em=em)
            if r is None:
                r = nfe_transmitter.autorizar_xml(doc.xml_assinado, soap, repo, uf=uf, ambiente=ambiente, modelo=65,
                                                  permitir_producao=permitir_producao or ambiente != 1, em=em)
        except ErroTransporte as exc:
            _voltar_para_contingencia(item, f"Sem conexão com a SEFAZ: {exc}", agora)
            servico._abrir_janela(env.company_id)
            break
        except ErroRejeicao as exc:
            cstat = int(getattr(exc, "cstat", 0) or 0)
            motivo = getattr(exc, "motivo", None) or str(exc)
            if cstat in SERVICO_PARALISADO:
                _voltar_para_contingencia(item, f"SEFAZ paralisada ({cstat}): {motivo}", agora, cstat=cstat)
                servico._abrir_janela(env.company_id)
                break
            if cstat in DUPLICIDADE_OUTRA_CHAVE or cstat in nfe_transmitter.CANCELADA_NA_SEFAZ:
                item.write({"estado": "ocorrencia", "ultimo_cstat": cstat, "ultimo_erro": motivo[:255],
                            "transmitindo_desde": None, "atualizado_em": agora})
                log.error("NFC-e %s parada na fila (cStat %s): %s", item.chave, cstat, motivo)
                continue
            item.write({"estado": "rejeitada", "ultimo_cstat": cstat or None, "ultimo_erro": motivo[:255],
                        "transmitindo_desde": None, "atualizado_em": agora})
            if doc.situacao == "contingencia":
                doc.write({"situacao": "rejeitada", "cstat": cstat or None, "motivo": motivo[:255]})
            log.warning("NFC-e %s rejeitada na transmissão da contingência (cStat %s): %s", item.chave, cstat, motivo)
            continue
        except ErroSchema as exc:
            if _e_janela_virada(exc):
                # #232 (NT 2026.005 rodada 2): na janela de uma virada estrita o XML passa no pacote vigente mas não no
                # outro. É passageiro: a nota e o item voltam para a contingência e a próxima tentativa fica para
                # depois do fim da janela (não é rejeição). dhEmi e XML não mudam.
                fim = _fim_da_janela_de_virada(em)
                _voltar_para_contingencia(item, str(exc), agora, nao_antes=fim)
                log.warning("NFC-e %s em contingência parada na janela de virada estrita; nova tentativa depois de %s",
                            item.chave, fim)
                continue
            # NT 2026.005 (main #197): o pacote XSD é o do momento da TRANSMISSÃO (``em``, fuso da empresa). Uma
            # contingência transmitida depois valida no pacote dessa hora; se ele recusar, nada foi à rede: a nota e o
            # item da fila continuam pendentes (contingencia), com o erro no motivo, e o dhEmi e o XML ficam como
            # foram assinados. A espera crescente evita revalidar a cada passagem.
            _voltar_para_contingencia(item, str(exc), agora)
            log.warning("NFC-e %s em contingência recusada pelo pacote da transmissão: %s", item.chave, exc)
            continue
        except ErroFiscal as exc:                     # schema, configuração: corrigir o emissor, a nota fica parada
            item.write({"estado": "rejeitada", "ultimo_erro": str(exc)[:255], "transmitindo_desde": None,
                        "atualizado_em": agora})
            log.warning("NFC-e %s não transmitida: %s", item.chave, exc)
            continue
        servico._fechar_janela(env.company_id)
        estado = "autorizada" if r.situacao == "autorizada" else "denegada"
        item.write({"estado": estado, "ultimo_cstat": r.cstat, "ultimo_erro": None, "transmitindo_desde": None,
                    "autorizada_em": agora, "atualizado_em": agora})
        feitos.append(r)
        if estado == "autorizada" and item.cancelamento_estado == "pendente":
            _cancelar_depois_da_autorizacao(env, env["fiscal.fila_nfce"].browse([item.id]),
                                            permitir_producao=permitir_producao, agora=agora)
    _cancelamentos_pendentes(env, permitir_producao=permitir_producao, agora=agora)
    conferir_normais_desconhecidas(env, soap, repo, uf=uf, em=em, agora=agora)
    return feitos


def _voltar_para_contingencia(item, erro: str, agora: dt.datetime, *, cstat: int | None = None,
                             nao_antes: dt.datetime | None = None) -> None:
    proxima = agora + _espera(item.tentativas or 1)
    if nao_antes is not None and nao_antes > proxima:
        proxima = nao_antes
    item.write({"estado": "contingencia", "ultimo_erro": erro[:255], "ultimo_cstat": cstat,
                "proxima_tentativa_em": proxima, "transmitindo_desde": None,
                "atualizado_em": agora})


def _e_janela_virada(exc: BaseException) -> bool:
    """``ErroJanelaVirada`` (#232) sem depender dele: é o ``ErroSchema`` com ``codigo == "janela_virada"``."""
    return getattr(exc, "codigo", "") == "janela_virada"


def _fim_da_janela_de_virada(em) -> dt.datetime | None:
    """Fim da janela de virada em que ``em`` (momento da transmissão, fuso da empresa) está, mais 1 minuto.

    A janela vai das 22h da véspera às 2h do dia em que um pacote novo de NFC-e começa, no fuso do próprio ``em`` (o
    da empresa) ou no de Brasília (``matriz.FUSO_SEFAZ``, #232). Se os dois fusos põem ``em`` na janela, vale o fim
    mais tarde. ``None`` se ``em`` não está em janela nenhuma. Não depende de ``matriz.janela_virada`` (só existe a
    partir do #232)."""
    from zoneinfo import ZoneInfo

    from .emissor.nucleo import matriz

    if not isinstance(em, dt.datetime) or em.tzinfo is None:
        return None
    fusos = [em.tzinfo, getattr(matriz, "FUSO_SEFAZ", None) or ZoneInfo("America/Sao_Paulo")]
    fins = []
    for p in matriz.pacotes("nfce"):
        if p.vigencia_inicio is None:
            continue
        for fuso in fusos:
            virada = dt.datetime.combine(p.vigencia_inicio, dt.time(0), fuso)
            if virada - matriz.JANELA_VIRADA_ANTES <= em < virada + matriz.JANELA_VIRADA_DEPOIS:
                fins.append(virada + matriz.JANELA_VIRADA_DEPOIS)
    if not fins:
        return None
    return max(fins) + dt.timedelta(minutes=1)


def alerta(env, agora: dt.datetime | None = None) -> dict | None:
    """O aviso da fila para o caixa e o gerente: notas sem autorização há 12 h ou mais (alerta), vencidas (24 h) ou
    paradas (rejeitada/ocorrência). ``None`` quando não há nada a avisar."""
    if not disponivel(env):
        return None
    agora = agora or clock.now()
    itens = list(env["fiscal.fila_nfce"].search(Filter.in_("estado", list(SEM_AUTORIZACAO)), order="dh_emi", limit=500))
    if not itens:
        return None
    vencidas = [i for i in itens if agora - i.dh_emi >= PRAZO]
    em_alerta = [i for i in itens if ALERTA <= agora - i.dh_emi < PRAZO]
    paradas = [i for i in itens if i.estado in ("rejeitada", "ocorrencia")]
    for i in em_alerta + vencidas:
        if not i.alertado_em:
            i.write({"alertado_em": agora})
            log.warning("NFC-e %s em contingência há %s sem autorização (prazo interno de 24 h)", i.chave,
                        agora - i.dh_emi)
    if not (vencidas or em_alerta or paradas):
        return {"nivel": "info", "quantidade": len(itens), "vencidas": 0, "em_alerta": 0, "paradas": 0,
                "texto": f"{len(itens)} NFC-e em contingência aguardando a SEFAZ. Serão transmitidas sozinhas."}
    mais_antiga = min(i.dh_emi for i in itens)
    restam = PRAZO - (agora - mais_antiga)
    if vencidas:
        nivel = "vencida"
        texto = (f"{len(vencidas)} NFC-e em contingência passaram de 24 h sem autorização. Verifique a internet e "
                 "a fila fiscal agora: a SEFAZ autoriza fora do prazo (cStat 150) e a UF pode multar.")
    elif em_alerta:
        nivel = "alerta"
        horas = max(0, int(restam.total_seconds() // 3600))
        texto = (f"{len(em_alerta)} NFC-e em contingência há mais de 12 h. Faltam cerca de {horas} h para o prazo "
                 "de 24 h: verifique a internet do servidor.")
    else:
        nivel = "parada"
        texto = (f"{len(paradas)} NFC-e em contingência paradas (rejeição ou ocorrência). Elas precisam de correção "
                 "antes do prazo de 24 h.")
    return {"nivel": nivel, "quantidade": len(itens), "vencidas": len(vencidas), "em_alerta": len(em_alerta),
            "paradas": len(paradas), "texto": texto, "prazo_em": mais_antiga + PRAZO}


def _tem_coluna_normal(env) -> bool:
    return "normal_conferencia" in env["fiscal.fila_nfce"]._fields


def _situacao_na_sefaz(xml, soap, repo, *, uf, ambiente, em) -> str:
    """``autorizada`` | ``denegada`` | ``cancelada`` | ``nao_consta`` para a chave do XML (consulta, sem enviar)."""
    from types import SimpleNamespace

    if isinstance(xml, str):
        xml = xml.encode()
    nfe = etree.fromstring(xml)
    chave = nfe.xpath("string(//*[local-name()='infNFe']/@Id)")[3:]
    nf = SimpleNamespace(ambiente=ambiente, modelo=65, emitente=SimpleNamespace(endereco=SimpleNamespace(uf=uf)))
    c = nfe_transmitter.consultar_chave(soap, nf, chave)
    repo.registrar_tentativa(chave, "consulta", cstat=int(nfe_transmitter._q(c.corpo, "cStat") or 0),
                             motivo=nfe_transmitter._q(c.corpo, "xMotivo"), http=c.tentativas)
    cstat = int(nfe_transmitter._q(c.corpo, "cStat") or 0)
    if cstat in nfe_transmitter.CANCELADA_NA_SEFAZ:
        return "cancelada"
    pc = c.corpo.xpath(".//*[local-name()='protNFe']")
    if not pc:
        return "nao_consta"
    pcst, _m, _p = nfe_transmitter._interpretar_protocolo(pc[0], chave)
    if pcst in nfe_transmitter.AUTORIZADA:
        return "autorizada"
    if pcst in nfe_transmitter.DENEGADA:
        return "denegada"
    return "nao_consta"


def _normal_impede_envio(env, item, cont, soap, repo, *, uf, em, agora: dt.datetime) -> bool:
    """R2-1: confere a NFC-e normal sem retorno antes de transmitir a contingência da mesma venda.

    ``True`` quando a normal já está autorizada, denegada ou cancelada na SEFAZ: o número já foi usado, a contingência
    NÃO é transmitida e o item vai para ``ocorrencia`` (``normal_conferencia = so_normal``), para a conciliação do
    gerente. ``False`` quando a normal não consta: a contingência segue para a SEFAZ e a conferência das duas chaves
    termina em :func:`conferir_normais_desconhecidas`. Sem rede, ``ErroTransporte`` sobe: nada é transmitido."""
    normal = env["fiscal.emitido"].browse([item.normal_emitido_id]) if item.normal_emitido_id else None
    if not normal or not normal.xml_assinado:
        return False
    s_normal = _situacao_na_sefaz(normal.xml_assinado, soap, repo, uf=uf, ambiente=int(normal.ambiente or 2), em=em)
    if s_normal not in ("autorizada", "denegada", "cancelada"):
        return False
    if normal.situacao == "retorno_desconhecido":
        normal.write({"situacao": s_normal})
    # a tpEmis 9 só nasce na venda presencial, com o DANFE em contingência impresso no caixa (B1: a venda recuperada
    # nunca vira contingência). Não há registro de impressão por documento: o DANFE impresso é presumido.
    impressa = "o DANFE em contingência foi impresso na venda" if cont.situacao == "contingencia" else \
        f"contingência em '{cont.situacao}'"
    item.write({"estado": "ocorrencia", "normal_conferencia": "so_normal", "normal_conferida_em": agora,
                "transmitindo_desde": None, "atualizado_em": agora,
                "ultimo_erro": (f"A NFC-e normal {normal.serie}/{normal.numero} desta venda está {s_normal} na SEFAZ: a "
                                f"contingência {cont.serie}/{cont.numero} não foi transmitida ({impressa}). "
                                f"Conciliação do gerente.")[:255]})
    log.error("NFC-e %s não transmitida: a normal %s já está %s na SEFAZ (conciliação do gerente)", item.chave,
              normal.chave, s_normal)
    return True


def conferir_normais_desconhecidas(env, soap, repo, *, uf, em=None, agora: dt.datetime | None = None) -> None:
    """B2 (Fiscal, revisão do PR #205): contingência gerada sem saber se a tentativa normal foi autorizada.

    Quando a rede volta, consulta as duas chaves (a normal e a de contingência). Se as duas estiverem autorizadas,
    ``normal_conferencia = conciliacao``: a conciliação do gerente (substituição 110112 em até 168 h). Se só a normal
    estiver autorizada, a contingência não é mais transmitida (ocorrência). Sem rede, continua pendente."""
    if not _tem_coluna_normal(env):
        return
    agora = agora or clock.now()
    itens = env["fiscal.fila_nfce"].search(Filter.eq("normal_conferencia", "pendente"), order="serie, numero", limit=30)
    for item in itens:
        normal = env["fiscal.emitido"].browse([item.normal_emitido_id]) if item.normal_emitido_id else None
        cont = env["fiscal.emitido"].browse([item.emitido_id])
        if not normal or not normal.xml_assinado or not cont:
            item.write({"normal_conferencia": "nenhuma", "normal_conferida_em": agora, "atualizado_em": agora})
            continue
        try:
            s_normal = _situacao_na_sefaz(normal.xml_assinado, soap, repo, uf=uf, ambiente=int(normal.ambiente or 2),
                                         em=em)
            if cont.situacao in ("autorizada", "denegada"):
                s_cont = cont.situacao
            elif cont.situacao == "contingencia" or item.estado in PENDENTES:
                s_cont = _situacao_na_sefaz(cont.xml_assinado, soap, repo, uf=uf, ambiente=int(cont.ambiente or 2),
                                            em=em)
            else:
                s_cont = "nao_consta"
        except ErroTransporte:
            return                                   # ainda sem rede: tenta na próxima passagem
        normal_ok = s_normal in ("autorizada", "denegada")
        cont_ok = s_cont in ("autorizada", "denegada")
        vals = {"normal_conferida_em": agora, "atualizado_em": agora}
        if normal_ok and cont_ok:
            vals["normal_conferencia"] = "conciliacao"
            vals["ultimo_erro"] = ("A NFC-e normal e a de contingência desta venda estão autorizadas na SEFAZ: "
                                   "conciliação do gerente (substituição 110112 em até 168 h).")[:255]
            log.error("NFC-e %s e a normal %s autorizadas: conciliação do gerente (110112)", item.chave, normal.chave)
        elif normal_ok:
            vals["normal_conferencia"] = "so_normal"
            if item.estado in PENDENTES:
                vals.update({"estado": "ocorrencia",
                             "ultimo_erro": "A tentativa normal desta venda já está autorizada na SEFAZ: a "
                                            "contingência não é transmitida. Conferir com o Fiscal."})
        elif cont_ok:
            vals["normal_conferencia"] = "so_contingencia"
        else:
            # nenhuma autorizada ainda: se a contingência já foi transmitida e rejeitada, ou ainda está na fila,
            # continua conferindo enquanto houver algo pendente; sem nada pendente, encerra.
            if item.estado in PENDENTES:
                continue
            vals["normal_conferencia"] = "nenhuma"
        if normal.situacao == "retorno_desconhecido":
            if normal_ok:
                normal.write({"situacao": "autorizada" if s_normal == "autorizada" else "denegada"})
            elif s_normal == "cancelada":
                # CHECK cancelada <=> data (0012): a consulta não traz o instante do evento, então a data é estimada
                normal.write({"situacao": "cancelada", **cancelamento.campos(normal, None, "estimada")})
            elif vals.get("normal_conferencia") in ("so_contingencia", "nenhuma"):
                normal.write({"situacao": "rejeitada",
                              "motivo": "Envio normal interrompido; a consulta confirmou que a SEFAZ não a autorizou."})
        item.write(vals)
