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
              limite: int = LIMITE_POR_PASSAGEM, forcar: bool = False) -> list:
    """Transmite as NFC-e da fila (número crescente por série). Devolve os resultados autorizados/denegados.

    Uma passagem por empresa de cada vez (trava consultiva na transação): outra tela que pedir a fila ao mesmo tempo
    simplesmente não faz nada. ``forcar`` (botão manual da tela de pendentes) ignora a espera crescente entre
    tentativas; a passagem automática respeita a espera."""
    from .emissor.nfe import transmitter as nfe_transmitter
    from .repositorio import RepositorioBanco
    from . import servico

    if not disponivel(env) or not servico.habilitado(env, "nfce"):
        return []
    agora = agora or clock.now()
    pendentes = Filter.in_("estado", list(PENDENTES)) if forcar else Filter.and_(
        Filter.in_("estado", list(PENDENTES)),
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
        # R3-d (Fiscal): a contingência impressa SEMPRE é transmitida (AS 19/16 cl. 11ª §1º IV "a" e §2º II). Ela tem
        # número próprio, diferente do da normal sem retorno, então não há 539. A normal só é conferida depois do
        # envio (``conferir_normais_desconhecidas``): autorizada = cancelada por substituição; não consta = inutilizada.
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
    conferir_normais_desconhecidas(env, soap, repo, uf=uf, em=em, agora=agora, assinador=ctx.assinador,
                                   permitir_producao=permitir_producao)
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
    """``autorizada`` | ``denegada`` | ``cancelada`` | ``nao_consta`` | ``indefinida`` para a chave do XML (consulta,
    sem enviar). R4-a (Fiscal): ``nao_consta`` só com cStat 217; qualquer outro retorno sem protocolo de autorização ou
    denegação (108, 109, 999...) é ``indefinida`` e nada é decidido."""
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
        return "nao_consta" if cstat == NAO_CONSTA else "indefinida"
    pcst, _m, _p = nfe_transmitter._interpretar_protocolo(pc[0], chave)
    if pcst in nfe_transmitter.AUTORIZADA:
        return "autorizada"
    if pcst in nfe_transmitter.DENEGADA:
        return "denegada"
    return "indefinida"


NAO_CONSTA = 217                                     # "NF-e não consta na base de dados da SEFAZ"
PRAZO_SUBSTITUICAO = dt.timedelta(hours=168)        # AS 19/16 cl. 15ª-A; AM Dec. 34.459 art. 10 §1º
# Ato Conjunto RFB/CGIBS 12, art. 22: a normal sem resposta coberta por contingência da mesma operação pode ser
# cancelada em até 168 h, com a chave da contingência no pedido (110112, chNFeRef). Parâmetro por UF, 168 por padrão.
PRAZO_SUBSTITUICAO_HORAS_POR_UF: dict[str, int] = {}


def prazo_substituicao(env) -> dt.timedelta:
    """Prazo do cancelamento por substituição (110112) da normal, pela UF da empresa (padrão 168 h)."""
    uf = (getattr(env.company, "uf", "") or "").upper()
    horas = PRAZO_SUBSTITUICAO_HORAS_POR_UF.get(uf)
    return dt.timedelta(hours=int(horas)) if horas else PRAZO_SUBSTITUICAO


_MOTIVO_SUBSTITUICAO = "Cancelamento por substituicao: NFC-e emitida em contingencia offline com novo numero"
_MOTIVO_INUTILIZACAO = "Numero da NFC-e normal sem retorno, substituida por NFC-e emitida em contingencia offline"


def _consultar_normal(normal, soap, repo, *, uf, em) -> str:
    """``autorizada`` | ``denegada`` | ``cancelada`` | ``nao_consta`` | ``indefinida`` para a NFC-e normal sem retorno.
    Autorizada ou denegada: o protocolo é adotado (grava o procNFe e o ``nProt`` para o evento). R4-a: ``nao_consta``
    (que leva à inutilização) só com cStat 217; 108, 109, 999 ou qualquer outro retorno sem protocolo = ``indefinida``."""
    retorno: dict = {}
    try:
        r = nfe_transmitter.adotar_da_consulta(normal.xml_assinado, soap, repo, uf=uf, ambiente=int(normal.ambiente or 2),
                                               em=em, retorno=retorno)
    except ErroRejeicao:
        return "cancelada"
    if r is not None:
        return r.situacao
    return "nao_consta" if retorno.get("cstat") == NAO_CONSTA else "indefinida"


def _com_fuso(valor: dt.datetime | None, ref: dt.datetime) -> dt.datetime | None:
    if valor is not None and valor.tzinfo is None:
        return valor.replace(tzinfo=ref.tzinfo)
    return valor


def _substituir_normal(env, item, normal, cont, soap, repo, *, uf, em, agora, assinador, permitir_producao):
    """Normal autorizada e contingência autorizada: evento 110112 na normal, em até 168 h da autorização dela.

    Devolve ``(normal_conferencia, mensagem)`` ou ``None`` quando fica para a próxima passagem (produção sem
    autorização). Fora do prazo ou recusado pela SEFAZ: conciliação do gerente. Sem rede: ``ErroTransporte``."""
    from . import servico
    from .emissor.nfe import events

    if assinador is None or (int(normal.ambiente or 2) == 1 and not permitir_producao):
        return None
    recebida = _com_fuso(dh_recbto_do_protocolo(normal), agora) or _com_fuso(normal.criado_em, agora)
    prazo = prazo_substituicao(env)
    if recebida is not None and agora - recebida > prazo:
        horas = int(prazo.total_seconds() // 3600)
        return "conciliacao", (f"A NFC-e normal desta venda foi autorizada há mais de {horas} h e a de contingência também: "
                               "conciliação do gerente (cancelamento extemporâneo, conforme a UF).")[:255]
    cnpj = "".join(x for x in env.company.cnpj if x.isalnum())
    try:
        cstat, motivo, nprot, xml = events.cancelar_por_substituicao(
            soap, assinador, uf=uf, ambiente=int(normal.ambiente or 2), cnpj=cnpj, chave=normal.chave,
            protocolo=normal.protocolo, chave_substituta=cont.chave, justificativa=_MOTIVO_SUBSTITUICAO,
            confirmado=True, em=em)
    except ErroRejeicao as exc:
        if int(getattr(exc, "cstat", 0) or 0) not in servico._EVENTO_JA_REGISTRADO:
            return "conciliacao", (f"A SEFAZ recusou o cancelamento por substituição (110112) da NFC-e normal: "
                                   f"{getattr(exc, 'cstat', '')} {getattr(exc, 'motivo', exc)}. Conciliação do "
                                   f"gerente.")[:255]
        cstat, motivo, nprot, xml = exc.cstat, exc.motivo, normal.protocolo, ""
    normal.write({"situacao": "cancelada", "cstat": cstat, "motivo": (motivo or _MOTIVO_SUBSTITUICAO)[:255]})
    repo.registrar_evento(normal.chave, "110112", cstat=cstat, motivo=motivo, protocolo=nprot or "", xml=xml)
    log.warning("NFC-e normal %s cancelada por substituição (110112) pela contingência %s", normal.chave, cont.chave)
    return "so_contingencia", None


def _limite_inutilizacao(emitida: dt.datetime) -> dt.datetime:
    """Até o dia 10 do mês seguinte ao da emissão (AM Dec. 34.459 art. 10 §2º)."""
    mes = emitida.month % 12 + 1
    ano = emitida.year + (1 if emitida.month == 12 else 0)
    return dt.datetime(ano, mes, 10, 23, 59, 59, tzinfo=emitida.tzinfo)


def _inutilizar_normal(env, normal, soap, repo, *, uf, em, agora, assinador, permitir_producao):
    """A SEFAZ não tem a normal: o número dela é inutilizado, dentro do prazo. Mesmo retorno de ``_substituir_normal``."""
    from . import servico

    if assinador is None or (int(normal.ambiente or 2) == 1 and not permitir_producao):
        return None
    emitida = _com_fuso(_dh_emi_do_xml(normal) or normal.criado_em or agora, agora)
    if agora > _limite_inutilizacao(emitida):
        # R4-e (Fiscal): prazo vencido é rótulo de conciliação; a situação fiscal da normal não muda
        return "conciliacao", ("O número da NFC-e normal sem retorno não foi inutilizado no prazo (dia 10 do mês "
                               "seguinte): conciliação do gerente. A situação da normal não foi alterada.")
    try:
        cstat, motivo, _nprot = servico.inutilizar_numero(
            env, soap, assinador, documento="nfce", uf=uf, ambiente=int(normal.ambiente or 2), ano=emitida.year,
            serie=int(normal.serie), numero=int(normal.numero), justificativa=_MOTIVO_INUTILIZACAO, em=em,
            nao_consta_id=normal.id)
    except ErroTransporte:
        raise
    except ErroRejeicao as exc:
        # R4-a (Fiscal): recusa da SEFAZ (ex.: 241, número já usado) não reescreve a situação da normal
        return "conciliacao", (f"A SEFAZ recusou a inutilização do número da NFC-e normal: "
                               f"{getattr(exc, 'cstat', '')} {getattr(exc, 'motivo', exc)}. A situação da normal não "
                               f"foi alterada. Conciliação do gerente.")[:255]
    except ErroFiscal as exc:                    # CA5 (dentro do serviço): número usado nunca é inutilizado
        return "conciliacao", f"Inutilização recusada: {exc} Conciliação do gerente."[:255]
    normal.write({"situacao": "inutilizada", "cstat": cstat, "motivo": (motivo or _MOTIVO_INUTILIZACAO)[:255]})
    repo.registrar_tentativa(normal.chave, "inutilizacao", cstat=cstat, motivo=motivo, http=1)
    log.warning("Número %s/%s da NFC-e normal sem retorno inutilizado", normal.serie, normal.numero)
    return "so_contingencia", None


def conferir_normais_desconhecidas(env, soap, repo, *, uf, em=None, agora: dt.datetime | None = None, assinador=None,
                                   permitir_producao: bool = False) -> None:
    """R3-d (Fiscal): a contingência gerada depois de uma normal sem retorno tem número próprio (a normal fica
    ``retorno_desconhecido``/``assinada``). Quando a rede volta e a contingência já saiu da fila, consulta a normal:

    * autorizada (e a contingência autorizada): cancela a normal por substituição, evento 110112, em até 168 h da
      autorização dela; passado o prazo ou recusado, ``normal_conferencia = conciliacao`` (gerente);
    * não consta na SEFAZ: inutiliza o número dela, até o dia 10 do mês seguinte;
    * autorizada e a contingência não (rejeitada/ocorrência): ``so_normal``, a normal é o documento válido, gerente;
    * contingência ainda na fila: nada a decidir; sem rede, continua pendente."""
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
            s_normal = _consultar_normal(normal, soap, repo, uf=uf, em=em)
            normal = env["fiscal.emitido"].browse([normal.id])
            if cont.situacao in ("autorizada", "denegada"):
                s_cont = cont.situacao
            elif cont.situacao == "contingencia" or item.estado in PENDENTES:
                s_cont = _situacao_na_sefaz(cont.xml_assinado, soap, repo, uf=uf, ambiente=int(cont.ambiente or 2), em=em)
            else:
                s_cont = "nao_consta"
        except ErroTransporte:
            return                                   # ainda sem rede: tenta na próxima passagem
        cont_ok = s_cont in ("autorizada", "denegada")
        vals = {"normal_conferida_em": agora, "atualizado_em": agora}
        if item.estado in PENDENTES and not cont_ok:
            item.write(vals)                         # a contingência ainda vai ser transmitida
            continue
        try:
            if s_normal == "cancelada":
                if normal.situacao != "cancelada":
                    normal.write({"situacao": "cancelada"})
                acao = ("so_contingencia" if cont_ok else "nenhuma", None)
            elif s_normal == "indefinida":
                acao = None                      # R4-a: só o 217 leva à inutilização; o resto continua pendente
            elif s_normal in ("autorizada", "denegada"):
                if s_normal == "autorizada" and s_cont == "autorizada":
                    acao = _substituir_normal(env, item, normal, cont, soap, repo, uf=uf, em=em, agora=agora,
                                              assinador=assinador, permitir_producao=permitir_producao)
                elif cont_ok:
                    acao = "conciliacao", ("A NFC-e normal e a de contingência desta venda estão autorizadas/denegadas "
                                           "na SEFAZ: conciliação do gerente.")
                else:
                    acao = "so_normal", ("A NFC-e normal desta venda está autorizada e a contingência não foi "
                                         "autorizada: a normal é o documento válido. Conciliação do gerente.")
            else:
                acao = _inutilizar_normal(env, normal, soap, repo, uf=uf, em=em, agora=agora, assinador=assinador,
                                          permitir_producao=permitir_producao)
        except ErroTransporte:
            return
        if acao is None:
            item.write(vals)
            continue
        vals["normal_conferencia"], mensagem = acao
        if mensagem:
            vals["ultimo_erro"] = mensagem[:255]
        elif item.estado == "autorizada":
            vals["ultimo_erro"] = None
        item.write(vals)
