"""Porta de entrada da emissão fiscal dentro do Mooduo.

Toda emissão passa por aqui, nunca direto pelo motor em ``emissor/``. As travas, nesta ordem:

1. a empresa precisa estar **habilitada no cadastro** para o documento (Configurações › Empresas › Fiscal);
2. a empresa (ou a matriz) precisa ter **certificado digital A1 válido** (o do cadastro; ``mooduo_dfe``);
3. o CNPJ do certificado precisa ter a mesma raiz do CNPJ da empresa;
4. o ambiente vem da configuração ``fiscal.ambiente`` da empresa; **produção** exige, além disso,
   ``permitir_producao=True`` (decisão explícita de quem chama, depois de confirmação do responsável).

O que sai daqui é gravado em ``fiscal.emitido`` (um registro por chave: idempotente), com o rastro de cada
tentativa em ``fiscal.tentativa``.
"""

from __future__ import annotations

import datetime as dt
import time
from dataclasses import dataclass

import httpx

from mooduo import clock
from mooduo.addons.mooduo_dfe import servico as dfe_servico
from mooduo.config import ambiente_fiscal_travado
from mooduo.addons.mooduo_settings.models import get_values
from mooduo.orm import Filter

from .emissor.nfe import builder as nfe_builder
from .emissor.nfe import transmitter as nfe_transmitter
from .emissor.nucleo import assinatura, confianca, roteamento
from .emissor.nucleo.erros import ErroConfiguracao, ErroFiscal, ErroRejeicao, ErroTransporte
from .emissor.nucleo.matriz import momento_transmissao
from .emissor.nfse_nacional import builder as nfse_builder
from .emissor.nfse_nacional import transmitter as nfse_transmitter
from .emissor.nucleo.transporte import ClienteSoap
from . import cancelamento
from .models import HABILITACOES
from .repositorio import InstanteSemFuso, RepositorioBanco, XmlIlegivel, instante_cancelamento

CAMPO = {doc: campo for doc, campo, _ in HABILITACOES}
ROTULO = {doc: rotulo for doc, _, rotulo in HABILITACOES}


class EmissaoNaoHabilitada(ErroFiscal):
    codigo = "nao_habilitada"


def habilitado(env, documento: str) -> bool:
    campo = CAMPO.get(documento)
    if campo is None:
        raise ErroFiscal(f"documento fiscal desconhecido: {documento!r}")
    row = env.conn.execute(f"SELECT {campo} FROM core_company WHERE id=%s", (env.company_id,)).fetchone()
    return bool(row and row[0])


def exigir_habilitado(env, documento: str) -> None:
    if not habilitado(env, documento):
        raise EmissaoNaoHabilitada(
            f"A empresa {env.company.razao_social} não está habilitada para emitir {ROTULO[documento]}. "
            "Marque a opção na aba Fiscal do cadastro da empresa (Configurações › Empresas).")


def ambiente_configurado(env) -> int:
    if ambiente_fiscal_travado():          # trava da instalação (demo): vale mais que a configuração da empresa
        return 2
    return 1 if get_values(env, ["fiscal.ambiente"])["fiscal.ambiente"] == "producao" else 2


@dataclass
class Contexto:
    assinador: assinatura.AssinadorA1
    sessao: object          # httpx.Client com mTLS
    ambiente: int
    certificado: object


def contexto_emissao(env, documento: str) -> Contexto:
    """Aplica as travas 1 a 3 e devolve o que o motor precisa (assinador, sessão mTLS, ambiente)."""
    exigir_habilitado(env, documento)
    cert = dfe_servico.carregar_certificado(env)       # ErroCertificado: ausente, senha errada, vencido, raiz diferente
    # mTLS com o certificado da empresa + cadeias ICP-Brasil dos autorizadores (o servidor continua sendo verificado)
    sessao = httpx.Client(verify=confianca.aplicar(cert.contexto_ssl()), headers={"User-Agent": "mooduo-fiscal/0.1"})
    return Contexto(assinatura.AssinadorA1.de_certificado(cert), sessao, ambiente_configurado(env), cert)


def emitente_da_empresa(env) -> nfe_builder.Emitente:
    """Dados do emitente vindos do cadastro da empresa (nada digitado de novo)."""
    c = env.company
    end = nfe_builder.Endereco(c.logradouro or "", c.numero or "S/N", c.bairro or "", c.municipio_ibge or "",
                               c.municipio or "", c.uf, "".join(x for x in (c.cep or "") if x.isdigit()),
                               c.complemento or "", c.telefone or "")
    ie = "" if (c.inscricao_estadual or "").upper() == "ISENTO" else "".join(x for x in (c.inscricao_estadual or "")
                                                                          if x.isdigit())
    return nfe_builder.Emitente("".join(x for x in c.cnpj if x.isalnum()), c.razao_social, end, ie=ie,
                                crt=int(c.crt or 3), fantasia=c.nome_fantasia or "",
                                im=c.inscricao_municipal or "")


def credenciais_nfce(env, uf: str, ambiente: int) -> tuple[str, str, str, str]:
    """CSC, idToken e URLs de QR/consulta da UF. Sem CSC a SEFAZ recusa o cupom."""
    v = get_values(env, ["fiscal.nfce_csc", "fiscal.nfce_id_csc"])
    csc = (v.get("fiscal.nfce_csc") or "").strip()
    if not csc:
        raise ErroConfiguracao(
            "A NFC-e exige o CSC da empresa (Configurações › Fiscal › CSC da NFC-e), obtido no credenciamento "
            "da SEFAZ. Homologação usa o CSC de teste.")
    urls = roteamento.urls_qrcode("nfce", uf, ambiente)
    return csc, str(int(v.get("fiscal.nfce_id_csc") or 1)), urls.qr, urls.consulta


# Enquanto a SEFAZ não responde, as próximas NFC-e saem em contingência sem esperar novo timeout.
_JANELA_OFFLINE = 180.0
_OFFLINE_ATE: dict[str, float] = {}
MOTIVO_CONTINGENCIA = "SEFAZ indisponivel no momento da venda"
_EVENTO_JA_REGISTRADO = {573, 580}          # duplicidade de evento: o cancelamento já está na SEFAZ


def _na_janela(company_id) -> bool:
    return time.monotonic() < _OFFLINE_ATE.get(str(company_id), 0)


def _abrir_janela(company_id) -> None:
    _OFFLINE_ATE[str(company_id)] = time.monotonic() + _JANELA_OFFLINE


def _fechar_janela(company_id) -> None:
    _OFFLINE_ATE.pop(str(company_id), None)


def _preparar_contingencia(env, nf: nfe_builder.NotaFiscal) -> None:
    """tpEmis 9 com ``dhCont`` = entrada na contingência (o mesmo para a mesma queda) e ``xJust`` de 15+ caracteres.

    ``dhEmi`` não muda aqui: é a hora real da venda, já fixada em :func:`emitir_nfe`."""
    from . import fila

    nf.tp_emis = 9
    quando = nf.contingencia_em or fila.contingencia_desde(env) or nf.emissao or clock.now()
    if quando.tzinfo is None:
        quando = quando.replace(tzinfo=nf.fuso or dt.timezone.utc)
    if nf.emissao is not None and quando > nf.emissao:
        quando = nf.emissao                       # a contingência não pode começar depois da própria venda
    nf.contingencia_em = quando
    motivo = (nf.contingencia_motivo or MOTIVO_CONTINGENCIA).strip()
    nf.contingencia_motivo = motivo if len(motivo) >= 15 else MOTIVO_CONTINGENCIA


def responsavel_tecnico(env) -> dict | None:
    """``infRespTec``: a software house (Mooduo), não o lojista. Vem de Configurações › Fiscal › Responsável técnico.

    Sem CNPJ, contato, e-mail e telefone completos o grupo não vai (como antes). AM valida o CNPJ (rej. 972/974)."""
    try:
        v = get_values(env, ["fiscal.resp_tec_cnpj", "fiscal.resp_tec_contato", "fiscal.resp_tec_email",
                             "fiscal.resp_tec_fone"])
    except Exception:  # noqa: BLE001 — configuração ainda não migrada
        return None
    cnpj = "".join(x for x in str(v.get("fiscal.resp_tec_cnpj") or "") if x.isalnum()).upper()
    fone = "".join(x for x in str(v.get("fiscal.resp_tec_fone") or "") if x.isdigit())
    contato = " ".join(str(v.get("fiscal.resp_tec_contato") or "").split())
    email = str(v.get("fiscal.resp_tec_email") or "").strip()
    if len(cnpj) != 14 or not contato or "@" not in email or not 6 <= len(fone) <= 14:
        return None
    return {"cnpj": cnpj, "contato": contato[:60], "email": email[:60], "fone": fone}


def _fixar_data_e_responsavel(env, nf: nfe_builder.NotaFiscal) -> None:
    """dhEmi/dhCont no fuso fiscal da empresa (nunca UTC nem o TZ do processo) e o mesmo dhEmi nas duas tentativas
    (normal e, se a SEFAZ não responder, contingência)."""
    nf.fuso = nf.fuso or clock.fuso(env)
    if nf.emissao is None:
        nf.emissao = clock.now().astimezone(nf.fuso).replace(microsecond=0)
    elif nf.emissao.tzinfo is None:
        nf.emissao = nf.emissao.replace(tzinfo=nf.fuso)
    else:
        nf.emissao = nf.emissao.astimezone(nf.fuso)
    if nf.responsavel_tecnico is None:
        nf.responsavel_tecnico = responsavel_tecnico(env)


def _emitir_contingencia(env, nf, ctx, repo, *, permitir_producao: bool, em, extra: dict):
    """Monta, assina e GRAVA a NFC-e de contingência e a põe na fila de transmissão (antes de qualquer impressão)."""
    from . import fila

    _preparar_contingencia(env, nf)
    r = nfe_transmitter.emitir_contingencia(nf, ctx.assinador, repo, permitir_producao=permitir_producao, em=em, **extra)
    doc = env["fiscal.emitido"].search(Filter.and_(Filter.eq("documento", "nfce"), Filter.eq("chave", r.chave)), limit=1)
    if doc and doc.situacao == "contingencia":
        fila.enfileirar(env, doc, dh_emi=nf.emissao, dh_cont=nf.contingencia_em)
    return r


def _normais_interrompidas(env, origem):
    """As tentativas normais (tpEmis 1) desta origem que ficaram só "assinadas" (enviadas sem retorno) ou já marcadas
    "retorno desconhecido"."""
    if not origem:
        return []
    return list(env["fiscal.emitido"].search(Filter.and_(
        Filter.eq("origem_modelo", origem[0]), Filter.eq("origem_id", str(origem[1])),
        Filter.in_("situacao", ["assinada", "retorno_desconhecido"]),
        Filter.or_(Filter.is_null("tp_emis"), Filter.eq("tp_emis", 1))), limit=5))


def _consultar_antes_da_contingencia(env, origem, soap, repo, *, uf, ambiente, em):
    """Fiscal (revisão do PR #205, B2): antes de gerar a contingência depois de um envio normal interrompido (rede ou
    108/109), consulta a chave da tentativa normal. Timeout ou queda depois do envio não quer dizer que a SEFAZ não
    autorizou.

    Devolve ``(resultado_adotado, normais_desconhecidas)``:
    * ``resultado_adotado``: a normal já está autorizada (ou denegada) na SEFAZ; foi adotada e NÃO se gera contingência;
    * ``normais_desconhecidas``: a consulta também falhou (sem rede) ou a normal está cancelada na SEFAZ; gera a
      contingência, mas a normal fica "retorno desconhecido" e é conferida quando a rede voltar
      (``fila.conferir_normais_desconhecidas``).
    Consulta que responde "não consta" (217): a normal não foi autorizada; fica como estava ("assinada")."""
    adotada = None
    desconhecidas = []
    for doc in _normais_interrompidas(env, origem):
        if not doc.xml_assinado:
            continue
        try:
            r = nfe_transmitter.adotar_da_consulta(doc.xml_assinado, soap, repo, uf=uf, ambiente=int(doc.ambiente or ambiente),
                                                   em=em)
        except ErroTransporte:
            if doc.situacao != "retorno_desconhecido":
                doc.write({"situacao": "retorno_desconhecido",
                           "motivo": "Envio normal interrompido e sem rede para consultar a chave: retorno desconhecido. "
                                     "Será conferida quando a conexão voltar."})
            desconhecidas.append(doc)
            continue
        except ErroRejeicao as exc:                 # cancelada na SEFAZ: alguém mexeu na nota por fora
            doc.write({"situacao": "retorno_desconhecido",
                       "motivo": f"Normal cancelada na SEFAZ (cStat {getattr(exc, 'cstat', '')}): conferir."[:255]})
            desconhecidas.append(doc)
            continue
        if r is not None:
            adotada = r
    return adotada, desconhecidas


def _ligar_normal_desconhecida(env, resultado_contingencia, normais) -> None:
    """A contingência gerada depois de um envio normal sem retorno: a fila guarda a normal (``normal_emitido_id``).

    Quando a rede voltar, a normal é consultada: autorizada = cancelada por substituição (110112, até 168 h); não
    consta = o número dela é inutilizado (``fila.conferir_normais_desconhecidas``)."""
    from . import fila

    if not normais or getattr(resultado_contingencia, "situacao", "") != "contingencia":
        return
    item = fila._do_documento(env, resultado_contingencia.chave)
    if item:
        item.write({"normal_emitido_id": normais[0].id, "normal_conferencia": "pendente",
                    "atualizado_em": clock.now()})


SEFAZ_PARALISADA = {108, 109}


class SefazIndisponivel(ErroTransporte):
    """A SEFAZ não respondeu e esta emissão não pode sair em contingência (venda recuperada, B1). A venda fica
    pendente de documento fiscal e a NFC-e normal (tpEmis 1) sai quando a SEFAZ voltar."""


def emitir_nfe(env, nf: nfe_builder.NotaFiscal, *, permitir_producao: bool = False, em=None, origem=None,
               contingencia: bool = False, permitir_contingencia: bool = True, somente_contingencia: bool = False):
    """NF-e/NFC-e: trava de habilitação + certificado, ambiente da configuração, gravação no banco.

    NFC-e com a SEFAZ fora do ar sai em contingência (tpEmis 9) na hora. ``contingencia=True`` é a venda
    que já nasceu offline: o XML é de contingência e, se a SEFAZ responder, é autorizado em seguida.

    ``permitir_contingencia=False`` é a venda **recuperada** (offline, sincronizada depois, sem NFC-e nem DANFE na
    hora da venda): o servidor NUNCA gera tpEmis 9 para ela (Fiscal, revisão do PR #205, B1). Sem SEFAZ (rede,
    108/109 ou janela de 180 s) levanta :class:`SefazIndisponivel` e a venda fica pendente de documento fiscal.
    """
    documento = "nfce" if nf.modelo == 65 else "nfe"
    ctx = contexto_emissao(env, documento)
    # pacote XSD = o do momento da transmissão no fuso da empresa (não o dhEmi nem o fuso do processo)
    em = em if em is not None else momento_transmissao(env)
    cnpj_empresa = "".join(x for x in env.company.cnpj if x.isalnum())
    if nf.emitente.cnpj != cnpj_empresa:
        raise ErroFiscal(f"o emitente da nota ({nf.emitente.cnpj}) não é a empresa ativa ({cnpj_empresa})")
    nf.ambiente = ctx.ambiente                       # o ambiente é da configuração, não de quem monta a nota
    _fixar_data_e_responsavel(env, nf)
    extra = {}
    if nf.modelo == 65:
        csc, token, url_qr, url_chave = credenciais_nfce(env, nf.emitente.endereco.uf, nf.ambiente)
        extra = {"csc": csc, "id_token": token, "url_qr": url_qr, "url_chave": url_chave}
    repo = RepositorioBanco(env, documento, origem=origem)
    soap = ClienteSoap(ctx.sessao)
    if somente_contingencia:
        if nf.modelo != 65 or not permitir_contingencia or not _na_janela(env.company_id):
            raise ErroFiscal("A janela de contingência encerrou ou não está disponível. Confira o cupom antes de tentar novamente.")
        return _emitir_contingencia(env, nf, ctx, repo, permitir_producao=permitir_producao, em=em, extra=extra)
    if nf.modelo == 65 and not permitir_contingencia:
        contingencia = False                      # venda recuperada: nunca tpEmis 9 gerada pelo servidor
        # a janela de 180 s não vale aqui: a normal é tentada e, sem resposta, a venda fica pendente
    elif nf.modelo == 65 and (contingencia or _na_janela(env.company_id)):
        r = _emitir_contingencia(env, nf, ctx, repo, permitir_producao=permitir_producao, em=em, extra=extra)
        if contingencia:
            return _autorizar_esta(env, r, permitir_producao=permitir_producao, em=em)
        return r
    try:
        r = nfe_transmitter.emitir(nf, ctx.assinador, soap, repo, permitir_producao=permitir_producao, em=em, **extra)
    except ErroTransporte as exc:
        if nf.modelo != 65:
            raise
        _abrir_janela(env.company_id)
        return _apos_envio_normal_interrompido(env, nf, ctx, repo, soap, origem, permitir_producao=permitir_producao,
                                               em=em, extra=extra, permitir_contingencia=permitir_contingencia,
                                               causa=f"Sem conexão com a SEFAZ: {exc}")
    except ErroRejeicao as exc:
        # SEFAZ paralisada (108/109): a nota não foi processada. Plano do PDV rev 2.10: tenta a contingência offline
        # antes de deixar a venda "pendente de documento fiscal" (a pendência só vale quando nem a contingência dá).
        if nf.modelo != 65 or int(getattr(exc, "cstat", 0) or 0) not in SEFAZ_PARALISADA:
            raise
        _abrir_janela(env.company_id)
        return _apos_envio_normal_interrompido(env, nf, ctx, repo, soap, origem, permitir_producao=permitir_producao,
                                               em=em, extra=extra, permitir_contingencia=permitir_contingencia,
                                               causa=f"SEFAZ paralisada ({exc.cstat})")
    _fechar_janela(env.company_id)
    autorizar_contingencias(env, permitir_producao=permitir_producao, em=em)
    return r


def _apos_envio_normal_interrompido(env, nf, ctx, repo, soap, origem, *, permitir_producao, em, extra,
                                    permitir_contingencia: bool, causa: str):
    """O envio normal da NFC-e não teve retorno. Consulta a chave da normal antes de qualquer contingência (B2)."""
    adotada, desconhecidas = _consultar_antes_da_contingencia(env, origem, soap, repo, uf=nf.emitente.endereco.uf,
                                                             ambiente=nf.ambiente, em=em)
    if adotada is not None:
        _fechar_janela(env.company_id)
        return adotada
    if not permitir_contingencia:
        raise SefazIndisponivel(causa)
    # R3-d (Fiscal, errata da rodada 3; AS 19/16 cl. 11ª §2º I e Dec. AM 34.459 art. 8º §1º): o número da normal que foi
    # TRANSMITIDA sem retorno não volta em contingência. A tpEmis 9 pega o próximo número da série e a normal fica
    # "retorno desconhecido" (ou "assinada" se a consulta disse que não consta) até ser cancelada ou inutilizada.
    interrompidas = _normais_interrompidas(env, origem)
    if interrompidas:
        from .faturamento import proximo_numero

        nf.numero = proximo_numero(env, "nfce", int(nf.serie))
    r = _emitir_contingencia(env, nf, ctx, repo, permitir_producao=permitir_producao, em=em, extra=extra)
    _ligar_normal_desconhecida(env, r, interrompidas)
    return r


def _autorizar_esta(env, resultado, *, permitir_producao: bool, em=None):
    """Venda que voltou do caixa offline: tenta autorizar na hora. Se a SEFAZ não responder, fica em contingência."""
    if getattr(resultado, "situacao", "") != "contingencia":
        return resultado
    try:
        autorizar_contingencias(env, permitir_producao=permitir_producao, em=em)
    except ErroTransporte:
        _abrir_janela(env.company_id)
        return resultado
    doc = env["fiscal.emitido"].search(Filter.and_(
        Filter.eq("documento", "nfce"), Filter.eq("chave", resultado.chave)), limit=1)
    if doc and doc.situacao == "autorizada":
        return nfe_transmitter.Resultado(doc.chave, "autorizada", doc.cstat or 100, doc.motivo or "", doc.protocolo or "",
                                         (doc.xml_autorizado or "").encode())
    return resultado


def autorizar_contingencias(env, *, permitir_producao: bool | None = None, em=None) -> list:
    """Transmite a fila de NFC-e em contingência (``fila.processar``): consulta a chave antes de cada envio, adota o
    protocolo que já existir, para a passagem na falha de rede e deixa a rejeição registrada na nota e na fila."""
    if "fiscal.emitido" not in env:
        return []
    from . import fila

    # contingência: o pacote é o da TRANSMISSÃO (agora, fuso da empresa); recusa = fica pendente com motivo
    return fila.processar(env, permitir_producao=permitir_producao,
                          em=em if em is not None else momento_transmissao(env))


MOTIVOS_CANCELAMENTO_NFSE = {"1": "Erro na emissão", "2": "Serviço não prestado", "9": "Outros"}   # TSCodJustCanc


_SEM_AUTORIZACAO_CONTINGENCIA = ("rejeitada", "retorno_desconhecido", "assinada")


def _recusar_baixa_local(doc) -> None:
    """CA1 (plano de contingência do Arquiteto, 5.2 e 5.10 item 3; divergência 2): quem chama
    :func:``cancelar_documento`` (``pos_retail.cancelar``) estorna fatura, caixa e estoque quando ele devolve ``None``.
    Isso só pode acontecer quando não existe documento fiscal a preservar. A NFC-e de contingência (tpEmis 9) é emitida
    na impressão do DANFE (AS 19/16 cl. 11ª §1º IV "a"): rejeitada ou sem retorno, ela precisa ser corrigida e
    transmitida (mesmo número, série e dhEmi; CA6) e só depois cancelada por evento. A normal transmitida sem retorno
    também não é baixada: primeiro a consulta. Levanta :class:`ErroFiscal`; a venda continua paga."""
    if int(doc.tp_emis or 1) == 9 and doc.situacao in _SEM_AUTORIZACAO_CONTINGENCIA:
        raise ErroFiscal(
            f"A NFC-e de contingência {doc.serie}/{doc.numero} foi impressa e ainda não está autorizada "
            f"({doc.situacao}): ela precisa ser corrigida e transmitida antes de qualquer cancelamento. A venda não "
            f"foi cancelada nem estornada. Conciliação do gerente.")
    if doc.situacao == "retorno_desconhecido":
        raise ErroFiscal(
            f"A NFC-e {doc.serie}/{doc.numero} foi transmitida e a SEFAZ não respondeu: confira a situação dela antes "
            f"de cancelar a venda. A venda não foi cancelada nem estornada.")


def exigir_numero_inutilizavel(env, documento: str, serie: int, numero: int, *, nao_consta_id=None) -> None:
    """CA5 (plano de contingência do Arquiteto, 5.5): guarda de todo pedido de inutilização de número.

    Recusa (:class:`ErroFiscal`) o número que tenha documento de contingência (tpEmis 9, impressa = emitida; AS 19/16
    cl. 11ª §2º II) ou documento em ``contingencia``, ``autorizada``, ``denegada``, ``cancelada`` ou
    ``retorno_desconhecido``. ``nao_consta_id`` é a normal sem retorno (tpEmis 1) que a consulta acabou de confirmar
    que não consta na SEFAZ: só ela passa. O prazo (dia 10 do mês seguinte) fica com quem chama."""
    if documento == "nfe":
        env.conn.execute("SELECT fiscal_brinde_travar_serie(%s,%s)", (env.company_id, int(serie)))
        if env.conn.execute("SELECT 1 FROM fiscal_brinde_numero WHERE company_id=%s AND serie=%s AND numero=%s",
                            (env.company_id, int(serie), int(numero))).fetchone():
            raise ErroFiscal("Número NF-e reservado para brinde; exige conciliação própria.")
    docs = env["fiscal.emitido"].search(Filter.and_(
        Filter.eq("documento", documento), Filter.eq("serie", int(serie)), Filter.eq("numero", int(numero))), limit=20)
    for d in docs:
        tp = int(d.tp_emis or 1)
        if nao_consta_id is not None and d.id == nao_consta_id and tp == 1 and                 d.situacao in ("assinada", "retorno_desconhecido"):
            continue
        if tp == 9:
            raise ErroFiscal(f"O número {serie}/{numero} é de uma NFC-e emitida em contingência (DANFE impresso): "
                             f"não pode ser inutilizado. Ela precisa ser transmitida.")
        if d.situacao in ("contingencia", "autorizada", "denegada", "cancelada", "retorno_desconhecido"):
            raise ErroFiscal(f"O número {serie}/{numero} já foi usado ({d.situacao}): não pode ser inutilizado.")


def inutilizar_numero(env, soap, assinador, *, documento: str = "nfce", uf: str, ambiente: int, ano: int, serie: int,
                      numero: int, justificativa: str, em=None, nao_consta_id=None):
    """R4-b (Fiscal): o ÚNICO caminho para inutilizar um número de NF-e/NFC-e. Passa sempre pela guarda CA5
    (:func:`exigir_numero_inutilizavel`) antes de montar, assinar e enviar o pedido (``events.inutilizar``).

    Devolve ``(cstat, motivo, nProt)``. Guarda: ``ErroFiscal`` sem nada enviado; recusa da SEFAZ: ``ErroRejeicao``;
    rede: ``ErroTransporte``. Quem chama não muda a situação do documento em caso de erro."""
    from .emissor.nfe import events

    exigir_numero_inutilizavel(env, documento, int(serie), int(numero), nao_consta_id=nao_consta_id)
    cnpj = "".join(x for x in env.company.cnpj if x.isalnum())
    return events.inutilizar(
        soap, assinador, modelo=65 if documento == "nfce" else 55, uf=uf, ambiente=int(ambiente), ano=int(ano),
        cnpj=cnpj, serie=int(serie), ini=int(numero), fim=int(numero), justificativa=justificativa, em=em)


def cancelar_documento(env, doc, justificativa: str, *, permitir_producao: bool = False, cod_motivo: str | None = None):
    """Cancela a NF-e/NFC-e na SEFAZ, ou a NFS-e Nacional na Sefin (evento 101101, pela chave de acesso).

    NFC-e em contingência ainda não autorizada NÃO é baixada: depois de impressa ela existe e precisa ser transmitida.
    O pedido de cancelamento fica na fila e o evento vai logo depois da autorização (``fila.pedir_cancelamento``).
    ``cod_motivo`` (1, 2 ou 9) só vale para a NFS-e.

    Prazo legal (``cancelamento.prazo_limite``): NF-e 24 h da autorização, NFC-e 30 min. O prazo NÃO bloqueia aqui:
    a UF pode homologar fora dele (cStat 155). Rejeição da SEFAZ fica registrada (tentativa e evento) e a nota
    continua autorizada; a mensagem diz o prazo e a saída (devolução ou cancelamento extemporâneo da UF)."""
    if not doc:
        return None
    doc = env["fiscal.emitido"].browse([doc.id])
    if not doc:
        return None
    texto = " ".join(str(justificativa or "").split())
    if doc.documento not in ("nfe", "nfce", "nfse_nacional"):
        raise ErroFiscal(f"O cancelamento de {ROTULO.get(doc.documento, doc.documento)} não é feito por este caminho: "
                         "ele tem evento e prazo próprios. A nota não foi cancelada.")
    if doc.documento == "nfse_nacional":
        return _cancelar_nfse(env, doc, texto, cod_motivo=cod_motivo, permitir_producao=permitir_producao)
    if doc.situacao == "contingencia":
        from . import fila

        fila.pedir_cancelamento(env, doc, texto)
        return None
    if doc.situacao != "autorizada":
        _recusar_baixa_local(doc)
        return None
    if doc.ambiente == 1 and not permitir_producao:
        raise ErroConfiguracao("cancelamento em PRODUÇÃO bloqueado: passe permitir_producao=True só após confirmação "
                               "explícita do responsável.")
    if not (doc.protocolo and doc.chave):
        raise ErroFiscal("A nota autorizada está sem protocolo: não dá para cancelar na SEFAZ.")
    if not 15 <= len(texto) <= 255:
        raise ErroFiscal("A justificativa do cancelamento precisa ter entre 15 e 255 caracteres.")
    documento = doc.documento
    ctx = contexto_emissao(env, documento)
    cnpj = "".join(x for x in env.company.cnpj if x.isalnum())
    modelo = int(doc.modelo or (65 if documento == "nfce" else 55))
    from .emissor.nfe import events

    soap = ClienteSoap(ctx.sessao)
    repo = RepositorioBanco(env, documento)
    try:
        cstat, motivo, nprot, xml = events.cancelar(
            soap, ctx.assinador, modelo=modelo, uf=env.company.uf, ambiente=int(doc.ambiente), cnpj=cnpj,
            chave=doc.chave, protocolo=doc.protocolo, justificativa=texto, confirmado=True)
    except ErroRejeicao as exc:
        if int(getattr(exc, "cstat", 0) or 0) in _EVENTO_JA_REGISTRADO:
            cstat, motivo, nprot, xml = exc.cstat, exc.motivo, "", ""
        else:
            # A recusa fica no rastro da nota (tentativa + evento) e a nota continua autorizada: nada é baixado.
            repo.registrar_tentativa(doc.chave, "cancelamento", cstat=exc.cstat,
                                     motivo=f"{exc.cstat}: {exc.motivo}"[:500], http=1)
            repo.registrar_evento(doc.chave, "110111", cstat=exc.cstat, motivo=exc.motivo)
            if cancelamento.dentro_do_prazo(env, doc) is False:
                raise ErroRejeicao(
                    exc.cstat,
                    f"{exc.motivo} A {'NFC-e' if documento == 'nfce' else 'NF-e'} {doc.serie}/{doc.numero} já passou do prazo de "
                    f"cancelamento ({cancelamento.ROTULO_PRAZO[documento]}): a nota continua autorizada. "
                    "A saída é a devolução da mercadoria ou o cancelamento extemporâneo, conforme a UF.") from None
            raise
    try:
        instante = instante_cancelamento(documento, xml)
        # 573/580 (já registrado) ou retorno sem dhRegEvento: o evento existe, a data é estimada pelo relógio
        datas = cancelamento.campos(doc, instante, "retorno" if instante else "estimada")
    except (InstanteSemFuso, XmlIlegivel, cancelamento.AntesDaEmissao) as exc:
        repo.registrar_tentativa(doc.chave, "cancelamento", cstat=cstat, motivo=str(exc)[:500], http=1)
        raise ErroFiscal(f"Cancelamento registrado na SEFAZ, mas o retorno veio sem data válida ({exc}). "
                         "Nada foi gravado: consulte a nota e tente de novo.") from None
    # o protocolo continua o da AUTORIZAÇÃO; o nProt do evento fica no fiscal_evento
    doc.write({"situacao": "cancelada", "cstat": cstat, "motivo": (motivo or texto)[:255], **datas})
    repo.registrar_evento(doc.chave, "110111", cstat=cstat, motivo=motivo, protocolo=nprot or "", xml=xml)
    return cstat


def _cancelar_nfse(env, doc, texto: str, *, cod_motivo: str | None, permitir_producao: bool):
    """NFS-e Nacional: evento 101101 na Sefin com a chave de acesso (a NFS-e não tem protocolo como a NF-e).

    A empresa é a do documento, não a ativa na sessão. Rejeição da Sefin (ex.: fora do prazo do município) sobe com o
    código e a descrição devolvidos; nada é marcado como cancelado nesse caso."""
    if doc.situacao == "cancelada":
        return None
    if doc.situacao != "autorizada":
        raise ErroFiscal("Só uma NFS-e autorizada pode ser cancelada.")
    if doc.company_id and doc.company_id != env.company_id:
        env = env.with_company(doc.company_id)
        doc = env["fiscal.emitido"].browse([doc.id])
    if int(doc.ambiente or 0) == 1 and not permitir_producao:
        raise ErroConfiguracao("cancelamento em PRODUÇÃO bloqueado: passe permitir_producao=True só após confirmação "
                               "explícita do responsável.")
    cod = str(cod_motivo or "").strip()
    if cod not in MOTIVOS_CANCELAMENTO_NFSE:
        raise ErroFiscal("Escolha o motivo do cancelamento da NFS-e: 1 Erro na emissão, 2 Serviço não prestado ou 9 Outros.")
    if not 15 <= len(texto) <= 255:
        raise ErroFiscal("A justificativa do cancelamento precisa ter entre 15 e 255 caracteres.")
    chave = (doc.chave_acesso or "").strip()
    if not chave:
        raise ErroFiscal("A NFS-e autorizada está sem a chave de acesso: não dá para cancelar pela Sefin. "
                         "Traga a nota do Portal Nacional (Fiscal › NFS-e do Portal) e tente de novo.")
    ctx = contexto_emissao(env, "nfse_nacional")
    cnpj = "".join(x for x in env.company.cnpj if x.isdigit())
    rest = nfse_transmitter.cliente_rest(ctx.sessao, int(doc.ambiente))
    repo = RepositorioBanco(env, "nfse_nacional")
    try:
        xml = nfse_transmitter.cancelar(ctx.assinador, rest, ambiente=int(doc.ambiente), cnpj=cnpj, chave=chave,
                                        cod_motivo=cod, motivo=texto, confirmado=True)
    except ErroRejeicao as exc:
        repo.registrar_tentativa(doc.chave, "cancelamento", motivo=f"{exc.cstat}: {exc.motivo}"[:500], http=1)
        raise
    except ErroTransporte as exc:
        repo.registrar_tentativa(doc.chave, "cancelamento", motivo=f"HTTP {exc.status or '?'}: {str(exc)[:300]}", http=1)
        raise
    motivo = f"Cancelada ({MOTIVOS_CANCELAMENTO_NFSE[cod]}): {texto}"[:255]
    try:
        instante = instante_cancelamento("nfse_nacional", xml)          # evento/infEvento/dhProc da Sefin
        datas = cancelamento.campos(doc, instante, "retorno" if instante else "estimada")
    except (InstanteSemFuso, XmlIlegivel, cancelamento.AntesDaEmissao) as exc:
        repo.registrar_tentativa(doc.chave, "cancelamento", motivo=str(exc)[:500], http=1)
        raise ErroFiscal(f"Cancelamento registrado na Sefin, mas o retorno veio sem data válida ({exc}). "
                         "Nada foi gravado: consulte a nota e tente de novo.") from None
    doc.write({"situacao": "cancelada", "motivo": motivo, **datas})
    repo.registrar_tentativa(doc.chave, "cancelamento", motivo="NFS-e cancelada", http=1)
    repo.registrar_evento(doc.chave, "101101", motivo=motivo, xml=xml)
    return "101101"


def prestador_da_empresa(env) -> nfse_builder.Pessoa:
    """Prestador da NFS-e vindo do cadastro da empresa."""
    c = env.company
    return nfse_builder.Pessoa("".join(x for x in c.cnpj if x.isdigit()), c.razao_social, c.municipio_ibge or "",
                               "".join(x for x in (c.cep or "") if x.isdigit()), c.logradouro or "", c.numero or "S/N",
                               c.bairro or "", c.complemento or "", c.inscricao_municipal or "",
                               "".join(x for x in (c.telefone or "") if x.isdigit()), c.email or "")


def emitir_nfse(env, dps: nfse_builder.DPS, *, permitir_producao: bool = False, em=None, origem=None):
    """NFS-e Nacional: trava de habilitação + certificado, ambiente da configuração, gravação no banco."""
    ctx = contexto_emissao(env, "nfse_nacional")
    if dps.prestador.documento != "".join(x for x in env.company.cnpj if x.isdigit()):
        raise ErroFiscal("o prestador da DPS não é a empresa ativa")
    dps.ambiente = ctx.ambiente
    rest = nfse_transmitter.cliente_rest(ctx.sessao, ctx.ambiente)
    return nfse_transmitter.emitir(dps, ctx.assinador, rest, RepositorioBanco(env, "nfse_nacional", origem=origem),
                                   permitir_producao=permitir_producao, em=em)
