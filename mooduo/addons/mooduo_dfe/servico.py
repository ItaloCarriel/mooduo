"""Ciclo de busca na SEFAZ: por empresa e por serviço, pedir, gravar e registrar.

Ciclo de um CNPJ num serviço (``nfe`` ou ``cte``):

1. o ponteiro (``ultNSU``) vem do banco;
2. pede-se o lote seguinte (até 50 documentos);
3. cada documento é gravado (duplicados são ignorados);
4. o ponteiro avança e, enquanto ``ultNSU < maxNSU``, repete-se;
5. com ``cStat 137`` (nada novo) a próxima consulta fica para daqui a ~1 hora: insistir antes
   disso bloqueia o CNPJ por consumo indevido (656).

O ponteiro só avança **depois** de o lote estar tratado, mas avança mesmo que um documento
tenha falhado: o que falhou vai para ``dfe.erro`` (com o conteúdo, para reprocessar sem
falar de novo com a SEFAZ). Se o ponteiro parasse no primeiro documento ruim, o CNPJ deixava
de receber todo o resto.

Cada passo grava numa transação própria (``abrir()``): a reserva de "próxima consulta" feita
antes do pedido precisa sobreviver a uma queda do processo, ou o reinício repetiria o mesmo NSU.
"""

from __future__ import annotations

import base64
import contextlib
import datetime as dt
import logging
import time
from dataclasses import dataclass
from typing import Callable, ContextManager

from mooduo import clock
from mooduo.config import ambiente_fiscal_travado
from mooduo.addons.mooduo_settings.models import get_values
from mooduo.orm import AccessError, Filter

from .models import TIPOS_DOCUMENTO  # noqa: F401  (registra os modelos)
from .sefaz import distribuicao, manifestacao, resposta
from .sefaz.certificado import Certificado, ErroCertificado

log = logging.getLogger("mooduo.dfe")

MAX_LOTES_POR_EXECUCAO = 20
PAUSA_ENTRE_LOTES = 1.0          # segundos
TIMEOUT = 60
ESPERA_APOS_BLOQUEIO = 3600      # segundos
ESPERA_MINIMA = 3600             # a SEFAZ bloqueia consultas em intervalo menor que 1 hora
PAUSA_MANIFESTACAO = 1.0
PRAZO_MANIFESTACAO_DIAS = 90
SERVICOS = ("nfe", "cte")
ZERO = "0" * 15
CHAVES = ("dfe.ambiente", "dfe.intervalo", "dfe.ciencia_automatica")

Abrir = Callable[[], ContextManager]


@dataclass
class Resumo:
    empresa: str
    servico: str
    novos: int = 0
    duplicados: int = 0
    erros: int = 0
    lotes: int = 0
    cstat: int | None = None
    motivo: str = ""
    ignorada: str = ""

    @property
    def etiqueta(self) -> str:
        return distribuicao.SERVICOS[self.servico]["etiqueta"]

    def __str__(self) -> str:
        if self.ignorada:
            return f"{self.empresa} [{self.etiqueta}]: {self.ignorada}"
        return (f"{self.empresa} [{self.etiqueta}]: {self.novos} novos, {self.duplicados} repetidos, "
                f"{self.erros} erros ({self.lotes} lotes, cStat {self.cstat})")


# --------------------------------------------------------------------------- configuração
def configuracao(env) -> dict:
    v = get_values(env, list(CHAVES))
    ambiente = 2 if ambiente_fiscal_travado() else int(v["dfe.ambiente"] or 1)       # trava da instalação (demo)
    return {"ambiente": ambiente, "intervalo": max(ESPERA_MINIMA, int(v["dfe.intervalo"] or 70) * 60),
            "ciencia_automatica": bool(v["dfe.ciencia_automatica"])}


def _certificado_guardado(env):
    """``(pfx, senha_cifrada)`` da empresa ativa ou da matriz mais próxima que tenha certificado (sem RLS: core_company)."""
    from mooduo.addons.mooduo_core.models import ancestors

    for cid in [env.company_id, *[a for a, _n in ancestors(env.conn, env.company_id)]]:
        row = env.conn.execute("SELECT cert_pfx, cert_senha_enc FROM core_company WHERE id=%s", (cid,)).fetchone()
        if row and row[0] and row[1]:
            return bytes(row[0]), row[1]
    return None


def tem_certificado(env) -> bool:
    return _certificado_guardado(env) is not None


def carregar_certificado(env) -> Certificado:
    """Abre o certificado do cadastro da empresa (ou da matriz) e confere se a raiz do CNPJ bate (a SEFAZ valida a raiz)."""
    from . import cripto

    guardado = _certificado_guardado(env)
    if guardado is None:
        raise ErroCertificado("Esta empresa ainda não tem certificado digital. Envie o arquivo .pfx na aba "
                              "Certificado digital do cadastro da empresa.")
    cert = Certificado("", cripto.decifrar(guardado[1]), bruto=guardado[0])
    cert.validar()
    cnpj = env.company.cnpj
    if cert.cnpj and cert.cnpj[:8] != cnpj[:8]:
        raise ErroCertificado(f"o certificado é do CNPJ {cert.cnpj}, que não tem a mesma raiz de {cnpj}")
    return cert


# --------------------------------------------------------------------------- estado
def _agora() -> dt.datetime:
    return clock.now()


def mais_tarde(segundos: float) -> dt.datetime:
    return _agora() + dt.timedelta(seconds=segundos)


def ponteiro(env, servico: str):
    rec = env["dfe.ponteiro"].search(Filter.eq("servico", servico), limit=1)
    return rec or env["dfe.ponteiro"].create({"servico": servico})


def gravar_estado(env, servico: str, *, ult_nsu=None, max_nsu=None, cstat=None, motivo=None, proxima=None) -> None:
    vals: dict = {"ultima_consulta": _agora()}
    if ult_nsu is not None:
        vals["ult_nsu"] = ult_nsu
    if max_nsu is not None:
        vals["max_nsu"] = max_nsu
    if cstat is not None:
        vals["ultimo_cstat"] = cstat
    if motivo is not None:
        vals["ultimo_motivo"] = motivo
    if proxima is not None:
        vals["proxima_consulta"] = proxima
    ponteiro(env, servico).write(vals)


def pode_consultar(env, servico: str) -> bool:
    prox = ponteiro(env, servico).proxima_consulta
    return prox is None or prox <= _agora()


def registrar_erro(env, etapa: str, mensagem: str, *, nsu=None, chave=None, detalhe=None, conteudo=None) -> None:
    env["dfe.erro"].create({"etapa": etapa, "mensagem": mensagem[:500], "nsu": nsu, "chave": chave,
                            "detalhe": detalhe, "conteudo": conteudo, "momento": _agora()})


def _maior_nsu(atual, novo) -> str:
    """O maior dos dois NSU, como texto de 15 dígitos."""
    try:
        return str(max(int(atual or 0), int(novo or 0))).zfill(15)
    except (TypeError, ValueError):
        return str(atual or 0).zfill(15)


def _quantos_por_tras(da_sefaz, nosso) -> int:
    try:
        return max(0, int(da_sefaz or 0) - int(nosso or 0))
    except (TypeError, ValueError):
        return 0


def _ja_existe(env, servico: str, doc) -> bool:
    D = env["dfe.documento"]
    if D.search_count(Filter.and_(Filter.eq("servico", servico), Filter.eq("nsu", doc.nsu))):
        return True
    # o mesmo documento por outro NSU (a SEFAZ redistribui eventos)
    return bool(doc.chave and D.search_count(Filter.and_(
        Filter.eq("chave", doc.chave), Filter.eq("tipo", doc.tipo),
        Filter.eq("tp_evento", doc.tp_evento or ""), Filter.eq("n_seq_evento", doc.n_seq_evento or ""))))


def gravar_documento(env, servico: str, doc) -> str:
    """Grava um documento. Devolve ``novo`` ou ``duplicado``."""
    if _ja_existe(env, servico, doc):
        return "duplicado"
    pdf = _pdf_ou_nada(doc.tipo, doc.xml, doc.chave)
    env["dfe.documento"].create({
        "servico": servico, "nsu": doc.nsu, "schema": doc.schema, "tipo": doc.tipo, "chave": doc.chave or "",
        "cnpj_emitente": doc.cnpj_emitente, "nome_emitente": doc.nome_emitente, "numero": doc.numero,
        "serie": doc.serie, "valor": doc.valor, "data_documento": doc.data, "tp_evento": doc.tp_evento or "",
        "n_seq_evento": doc.n_seq_evento or "", "situacao": _situacao(doc), "xml": doc.xml.decode("utf-8", "replace"),
        "sha256": doc.sha256, "baixado_em": _agora(), "pdf": pdf, "pdf_em": _agora() if pdf else None,
    })
    return "novo"


def _situacao(doc) -> str:
    from . import leitura

    try:
        return leitura.situacao_fiscal(doc.tipo, doc.xml) or (doc.situacao or "")
    except Exception:  # noqa: BLE001 — XML fora do padrão: guarda o que veio
        return doc.situacao or ""


def _pdf_ou_nada(tipo: str, xml: bytes | str, chave: str = "") -> bytes | None:
    """DANFE/DACTE junto com o XML. Se a biblioteca não cobrir esta variação, a nota entra sem PDF:
    um PDF não pode impedir a nota de chegar (a ficha tenta de novo quando for aberta)."""
    from . import impressao

    if tipo not in impressao.IMPRIMIVEIS:
        return None
    try:
        return impressao.gerar(tipo, xml)
    except impressao.ErroImpressao as erro:
        log.warning("sem PDF para %s: %s", chave or tipo, erro)
        return None


def pdf_do_documento(env, rid) -> tuple[bytes, str]:
    """Gera o auxiliar fiscal no momento da impressão, com rodapé atual."""
    from . import impressao

    doc = env["dfe.documento"].browse([rid])
    if not doc:
        raise impressao.ErroImpressao("documento não encontrado")
    cancelada = (doc.situacao or "").lower() == "cancelada"
    if doc.pdf and doc.tipo not in impressao.EMITIDOS_IMPRIMIVEIS and not cancelada:
        return bytes(doc.pdf), impressao.nome_arquivo(doc.tipo, doc.chave or doc.nsu)
    # Todo auxiliar fiscal leva o horário e a versão atuais no rodapé;
    # não sirva PDF histórico (inclusive DACTE já armazenado).
    pdf = impressao.gerar(doc.tipo, doc.xml, env, situacao="cancelada") if cancelada else impressao.gerar(doc.tipo, doc.xml, env)
    if env.acesso.pode("dfe.documento", "write"):
        doc.write({"pdf": pdf, "pdf_em": _agora()})
    return pdf, impressao.nome_arquivo(doc.tipo, doc.chave or doc.nsu)


# --------------------------------------------------------------------------- ciclo de busca
def sincronizar(abrir: Abrir, sessao, servico: str = "nfe", *, forcar: bool = False) -> Resumo:
    """Traz tudo o que houver de novo para a empresa do ``env`` aberto por ``abrir``, num serviço."""
    with abrir() as env:
        company = env.company
        cnpj, nome, uf = company.cnpj, company.nome_fantasia or company.razao_social, company.uf
        cfg = configuracao(env)
        resumo = Resumo(nome, servico)
        if not forcar and not pode_consultar(env, servico):
            resumo.ignorada = f"em espera até {ponteiro(env, servico).proxima_consulta:%d/%m %H:%M}"
            return resumo
        cuf = distribuicao.CODIGO_UF.get(uf or "", 0)
        if not cuf:
            resumo.ignorada = f"UF {uf!r} desconhecida"
            registrar_erro(env, "consulta", resumo.ignorada)
            return resumo
        ult_nsu = ponteiro(env, servico).ult_nsu or ZERO
    url = distribuicao.url_distribuicao(servico, cfg["ambiente"])

    while resumo.lotes < MAX_LOTES_POR_EXECUCAO:
        # Se o processo cair depois de a SEFAZ receber o pedido, o reinício não pode repetir o mesmo NSU na hora.
        with abrir() as env:
            gravar_estado(env, servico, proxima=mais_tarde(max(ESPERA_MINIMA, cfg["intervalo"])))
        try:
            retorno = resposta.analisar(distribuicao.consultar_por_nsu(
                sessao, url, cfg["ambiente"], cuf, cnpj, ult_nsu, nome_servico=servico, timeout=TIMEOUT))
        except (distribuicao.ErroComunicacao, resposta.ErroResposta) as erro:
            log.error("%s [%s]: falha na consulta (ultNSU %s): %s", cnpj, servico, ult_nsu, erro)
            with abrir() as env:
                registrar_erro(env, "consulta", f"[{servico}] {erro}", nsu=ult_nsu)
            resumo.erros += 1
            return resumo  # a reserva continua: um timeout não prova que o servidor não processou

        resumo.lotes += 1
        resumo.cstat, resumo.motivo = retorno.cstat, retorno.motivo
        log.info("%s [%s] lote %s: cStat %s (%s) ultNSU %s / maxNSU %s, %s documentos", cnpj, servico, resumo.lotes,
                 retorno.cstat, retorno.motivo, retorno.ult_nsu, retorno.max_nsu, len(retorno.documentos))

        if retorno.cstat == resposta.CONSUMO_INDEVIDO:
            # Bloqueio de 1 hora: insistir só prolonga. A NT 2014.002 manda, no distNSU, usar o ultNSU devolvido;
            # esse intervalo NÃO foi entregue, então fica registrado para conferência.
            novo_nsu = None
            if (servico == "nfe" and "deve ser utilizado o ultnsu" in retorno.motivo.lower()
                    and _quantos_por_tras(retorno.ult_nsu, ult_nsu)):
                novo_nsu = _maior_nsu(ult_nsu, retorno.ult_nsu)
            with abrir() as env:
                if novo_nsu:
                    inicio = str(int(ult_nsu) + 1).zfill(15)
                    registrar_erro(env, "recuperacao", f"[nfe] conferir NSU {inicio} a {novo_nsu}: a SEFAZ exigiu "
                                   "avançar o ponteiro no 656; esta resposta não entregou os XML desse intervalo.",
                                   nsu=inicio)
                registrar_erro(env, "consulta", f"[{servico}] consumo indevido (656): {retorno.motivo}")
                gravar_estado(env, servico, ult_nsu=novo_nsu, cstat=retorno.cstat, motivo=retorno.motivo,
                              proxima=mais_tarde(max(ESPERA_APOS_BLOQUEIO, ESPERA_MINIMA)))
            resumo.erros += 1
            return resumo

        if retorno.cstat == resposta.NSU_ACIMA_DO_MAXIMO:
            # O ponteiro ficou à frente da SEFAZ (base antiga restaurada, troca de ambiente): realinha.
            with abrir() as env:
                gravar_estado(env, servico, ult_nsu=retorno.max_nsu, max_nsu=retorno.max_nsu, cstat=retorno.cstat,
                              motivo=retorno.motivo, proxima=mais_tarde(cfg["intervalo"]))
            return resumo

        if retorno.cstat not in (resposta.SEM_DOCUMENTOS, resposta.COM_DOCUMENTOS):
            with abrir() as env:
                registrar_erro(env, "consulta", f"[{servico}] cStat {retorno.cstat}: {retorno.motivo}", nsu=ult_nsu)
                gravar_estado(env, servico, cstat=retorno.cstat, motivo=retorno.motivo,
                              proxima=mais_tarde(cfg["intervalo"]))
            resumo.erros += 1
            return resumo

        anterior = ult_nsu
        ult_nsu = _maior_nsu(ult_nsu, retorno.ult_nsu)  # o ponteiro nunca anda para trás
        with abrir() as env:
            for doc in retorno.documentos:
                try:
                    with env.conn.transaction():  # savepoint: um documento ruim não aborta o lote
                        estado = gravar_documento(env, servico, doc)
                except AccessError:
                    raise
                except Exception as erro:  # noqa: BLE001
                    # Um documento que não grava não pode derrubar o lote nem prender o ponteiro.
                    registrar_erro(env, "gravacao", f"não consegui gravar o XML: {erro}", nsu=doc.nsu, chave=doc.chave,
                                   conteudo=base64.b64encode(doc.xml).decode())
                    resumo.erros += 1
                    continue
                if estado == "novo":
                    resumo.novos += 1
                else:
                    resumo.duplicados += 1
            for nsu, schema, conteudo, erro in retorno.brutos:
                registrar_erro(env, "documento", f"docZip ilegível ({schema}): {erro}", nsu=nsu,
                               conteudo=base64.b64encode(conteudo).decode(), detalhe=schema)
                resumo.erros += 1
            if retorno.ha_mais and int(ult_nsu) <= int(anterior):
                registrar_erro(env, "consulta", f"[{servico}] lote sem avanço de NSU")
                resumo.erros += 1
                return resumo
            gravar_estado(env, servico, ult_nsu=ult_nsu, max_nsu=retorno.max_nsu, cstat=retorno.cstat,
                          motivo=retorno.motivo)
            if retorno.cstat == resposta.SEM_DOCUMENTOS or not retorno.ha_mais:
                gravar_estado(env, servico, proxima=mais_tarde(cfg["intervalo"]))
                return resumo
        time.sleep(PAUSA_ENTRE_LOTES)

    log.info("%s [%s]: limite de %s lotes atingido; continua na próxima execução", cnpj, servico, MAX_LOTES_POR_EXECUCAO)
    with abrir() as env:
        gravar_estado(env, servico, proxima=mais_tarde(cfg["intervalo"]))
    return resumo


# --------------------------------------------------------------------------- recuperação
def buscar_chave(abrir: Abrir, sessao, servico: str, chave: str) -> int:
    """Pede por chave o documento (usado depois da ciência: o XML completo chega na hora, sem esperar o NSU)."""
    with abrir() as env:
        cnpj, uf = env.company.cnpj, env.company.uf
        cfg = configuracao(env)
    cuf = distribuicao.CODIGO_UF.get(uf or "", 0)
    url = distribuicao.url_distribuicao(servico, cfg["ambiente"])
    try:
        retorno = resposta.analisar(distribuicao.consultar_chave(
            sessao, url, cfg["ambiente"], cuf, cnpj, chave, nome_servico=servico, timeout=TIMEOUT))
    except (distribuicao.ErroComunicacao, resposta.ErroResposta) as erro:
        with abrir() as env:
            registrar_erro(env, "consulta", f"[{servico}] consulta por chave: {erro}", chave=chave)
        return 0
    novos = 0
    with abrir() as env:
        for doc in retorno.documentos:
            novos += gravar_documento(env, servico, doc) == "novo"
        if retorno.cstat not in (resposta.COM_DOCUMENTOS, resposta.SEM_DOCUMENTOS):
            registrar_erro(env, "consulta", f"[{servico}] consulta por chave: cStat {retorno.cstat}: {retorno.motivo}",
                           chave=chave)
    return novos


def reprocessar_quarentena(abrir: Abrir) -> int:
    """Tenta interpretar de novo os docZip que ficaram guardados em ``dfe.erro``, sem falar com a SEFAZ."""
    recuperados = 0
    with abrir() as env:
        pend = env["dfe.erro"].search(Filter.and_(Filter.eq("etapa", "documento"), Filter.eq("resolvido", False)),
                                      limit=500)
        for e in pend:
            if not e.conteudo or not e.nsu:
                continue
            try:
                doc = resposta.Documento(e.nsu, e.detalhe or "", base64.b64decode(e.conteudo))
            except Exception:  # noqa: BLE001
                continue
            servico = "cte" if doc.tipo.endswith("cte") else "nfe"
            gravar_documento(env, servico, doc)
            e.write({"resolvido": True})
            recuperados += 1
    return recuperados


# --------------------------------------------------------------------------- manifestação
def manifestar_documento(abrir: Abrir, sessao, certificado, documento_id, tipo: str = "ciencia",
                         justificativa: str | None = None) -> tuple[bool, int, str]:
    """Manifesta o destinatário sobre uma NF-e. Devolve ``(aceita, cstat, motivo)``.

    Só NF-e tem manifestação. Confirmar, desconhecer e "não realizada" são definitivos: quem
    chama (a tela) é quem pede a confirmação da pessoa.
    """
    with abrir() as env:
        doc = env["dfe.documento"].browse([documento_id])
        if not doc:
            raise manifestacao.ErroManifestacao("documento não encontrado")
        if doc.servico != "nfe" or doc.tipo not in ("nfe", "resumo_nfe") or not doc.chave:
            raise manifestacao.ErroManifestacao("só NF-e pode ser manifestada")
        if doc.manifestacao in manifestacao.IRREVERSIVEIS:
            raise manifestacao.ErroManifestacao(
                f"esta nota já foi manifestada como {manifestacao.TIPOS[doc.manifestacao]['rotulo']} e isso não se desfaz")
        cnpj, chave, cfg = env.company.cnpj, doc.chave, configuracao(env)
    aceita, cstat, motivo = manifestacao.manifestar(
        sessao, distribuicao.url_recepcao_evento(cfg["ambiente"]), cfg["ambiente"], cnpj, chave, certificado,
        tipo=tipo, justificativa=justificativa, timeout=TIMEOUT)
    with abrir() as env:
        if aceita:
            for d in env["dfe.documento"].search(Filter.and_(Filter.eq("chave", chave),
                                                             Filter.in_("tipo", ["nfe", "resumo_nfe"]))):
                d.write({"manifestado_em": _agora(), "manifestacao": tipo})
        else:
            registrar_erro(env, "manifestacao", f"[{tipo}] cStat {cstat}: {motivo}", chave=chave)
    return aceita, cstat, motivo


def manifestar_pendentes(abrir: Abrir, sessao, certificado) -> int:
    """Ciência da Operação nos resumos que ainda não têm XML completo (só se a empresa ligou a opção)."""
    with abrir() as env:
        if not configuracao(env)["ciencia_automatica"]:
            return 0
        limite = _agora() - dt.timedelta(days=PRAZO_MANIFESTACAO_DIAS)
        resumos = env["dfe.documento"].search(Filter.and_(
            Filter.eq("tipo", "resumo_nfe"), Filter.is_null("manifestado_em"),
            Filter.ge("data_documento", limite)), limit=200)
        chaves = [r.chave for r in resumos if r.chave]
        ids = {r.chave: r.id for r in resumos if r.chave}
    feitos = 0
    for chave in chaves:
        try:
            aceita, _c, _m = manifestar_documento(abrir, sessao, certificado, ids[chave], "ciencia")
        except manifestacao.ErroManifestacao as erro:
            with abrir() as env:
                registrar_erro(env, "manifestacao", f"[ciencia] {erro}", chave=chave, detalhe=erro.detalhe)
            continue
        feitos += bool(aceita)
        time.sleep(PAUSA_MANIFESTACAO)
    return feitos


# --------------------------------------------------------------------------- execução completa
def executar(conn, *, empresas=None, sessao_para=None) -> list[Resumo]:
    """Um ciclo para as empresas deste nó que têm certificado configurado (usado pelo CLI e pela tela).

    ``empresas`` limita a estas empresas (padrão: todas as do nó). ``sessao_para(cert)`` devolve o
    cliente HTTP; por padrão, o do próprio certificado (TLS mútuo).
    """
    from mooduo import db
    from mooduo.addons.mooduo_sync.models import node_company_ids

    resumos: list[Resumo] = []
    for cid in node_company_ids(conn):
        if empresas is not None and cid not in empresas:
            continue

        def abrir(cid=cid):
            return db.env_transaction(conn, user_id=None, company_id=cid, company_ids=[cid])

        with abrir() as env:
            nome = env.company.nome_fantasia or env.company.razao_social
            if not tem_certificado(env):
                continue
        try:
            with abrir() as env:
                cert = carregar_certificado(env)
        except ErroCertificado as erro:
            with abrir() as env:
                registrar_erro(env, "consulta", str(erro))
            r = Resumo(nome, "nfe", ignorada=str(erro))
            resumos.append(r)
            continue
        with contextlib.ExitStack() as pilha:
            sessao = pilha.enter_context(sessao_para(cert) if sessao_para else cert.sessao())
            for servico in SERVICOS:
                resumos.append(sincronizar(abrir, sessao, servico))
            manifestar_pendentes(abrir, sessao, cert)
    return resumos
