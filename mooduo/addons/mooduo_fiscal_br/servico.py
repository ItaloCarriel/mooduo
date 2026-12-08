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


def _preparar_contingencia(nf: nfe_builder.NotaFiscal) -> None:
    nf.tp_emis = 9
    quando = nf.contingencia_em or nf.emissao or dt.datetime.now().astimezone()
    if quando.tzinfo is None:
        quando = quando.replace(tzinfo=dt.timezone.utc)
    nf.contingencia_em = quando
    motivo = (nf.contingencia_motivo or MOTIVO_CONTINGENCIA).strip()
    nf.contingencia_motivo = motivo if len(motivo) >= 15 else MOTIVO_CONTINGENCIA


def _descartar_envio_interrompido(env, origem) -> None:
    """O XML normal já assinado não foi aceito: a venda segue na NFC-e de contingência, com o mesmo número."""
    if not origem:
        return
    docs = env["fiscal.emitido"].search(Filter.and_(
        Filter.eq("origem_modelo", origem[0]), Filter.eq("origem_id", str(origem[1])),
        Filter.eq("situacao", "assinada")), limit=5)
    for doc in docs:
        if (doc.tp_emis or 1) == 1:
            doc.write({"situacao": "rejeitada",
                       "motivo": "Sem conexão com a SEFAZ. A NFC-e seguiu em contingência."})


def emitir_nfe(env, nf: nfe_builder.NotaFiscal, *, permitir_producao: bool = False, em=None, origem=None,
               contingencia: bool = False):
    """NF-e/NFC-e: trava de habilitação + certificado, ambiente da configuração, gravação no banco.

    NFC-e com a SEFAZ fora do ar sai em contingência (tpEmis 9) na hora. ``contingencia=True`` é a venda
    que já nasceu offline: o XML é de contingência e, se a SEFAZ responder, é autorizado em seguida.
    """
    documento = "nfce" if nf.modelo == 65 else "nfe"
    ctx = contexto_emissao(env, documento)
    # pacote XSD = o do momento da transmissão no fuso da empresa (não o dhEmi nem o fuso do processo)
    em = em if em is not None else momento_transmissao(env)
    cnpj_empresa = "".join(x for x in env.company.cnpj if x.isalnum())
    if nf.emitente.cnpj != cnpj_empresa:
        raise ErroFiscal(f"o emitente da nota ({nf.emitente.cnpj}) não é a empresa ativa ({cnpj_empresa})")
    nf.ambiente = ctx.ambiente                       # o ambiente é da configuração, não de quem monta a nota
    extra = {}
    if nf.modelo == 65:
        csc, token, url_qr, url_chave = credenciais_nfce(env, nf.emitente.endereco.uf, nf.ambiente)
        extra = {"csc": csc, "id_token": token, "url_qr": url_qr, "url_chave": url_chave}
    repo = RepositorioBanco(env, documento, origem=origem)
    soap = ClienteSoap(ctx.sessao)
    if nf.modelo == 65 and (contingencia or _na_janela(env.company_id)):
        _preparar_contingencia(nf)
        r = nfe_transmitter.emitir_contingencia(nf, ctx.assinador, repo, permitir_producao=permitir_producao, em=em, **extra)
        if contingencia:
            return _autorizar_esta(env, r, permitir_producao=permitir_producao, em=em)
        return r
    try:
        r = nfe_transmitter.emitir(nf, ctx.assinador, soap, repo, permitir_producao=permitir_producao, em=em, **extra)
    except ErroTransporte:
        if nf.modelo != 65:
            raise
        _abrir_janela(env.company_id)
        _descartar_envio_interrompido(env, origem)
        _preparar_contingencia(nf)
        return nfe_transmitter.emitir_contingencia(nf, ctx.assinador, repo, permitir_producao=permitir_producao, em=em, **extra)
    _fechar_janela(env.company_id)
    autorizar_contingencias(env, permitir_producao=permitir_producao, em=em)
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
    """Envia as NFC-e em contingência. Falha de rede reabre a janela offline e para a fila; rejeição fica no documento."""
    if "fiscal.emitido" not in env or not habilitado(env, "nfce"):
        return []
    docs = list(env["fiscal.emitido"].search(Filter.and_(
        Filter.eq("documento", "nfce"), Filter.eq("situacao", "contingencia")), order="criado_em", limit=30))
    if not docs:
        return []
    if permitir_producao is None:
        permitir_producao = ambiente_configurado(env) == 1
    ctx = contexto_emissao(env, "nfce")
    soap = ClienteSoap(ctx.sessao)
    repo = RepositorioBanco(env, "nfce")
    feitos = []
    for doc in docs:
        if not doc.xml_assinado:
            continue
        try:
            # contingência: o pacote é o da TRANSMISSÃO (agora, fuso da empresa); recusa = fica pendente com motivo
            r = nfe_transmitter.autorizar_xml(
                doc.xml_assinado, soap, repo, uf=env.company.uf, ambiente=int(doc.ambiente), modelo=65,
                permitir_producao=permitir_producao or int(doc.ambiente) != 1,
                em=em if em is not None else momento_transmissao(env))
        except ErroTransporte:
            _abrir_janela(env.company_id)
            break
        except ErroFiscal:
            continue
        else:
            _fechar_janela(env.company_id)
            feitos.append(r)
    return feitos


MOTIVOS_CANCELAMENTO_NFSE = {"1": "Erro na emissão", "2": "Serviço não prestado", "9": "Outros"}   # TSCodJustCanc


def cancelar_documento(env, doc, justificativa: str, *, permitir_producao: bool = False, cod_motivo: str | None = None):
    """Cancela a NF-e/NFC-e na SEFAZ, ou a NFS-e Nacional na Sefin (evento 101101, pela chave de acesso).

    Contingência ainda não enviada só é baixada aqui, para não ser autorizada depois. ``cod_motivo`` (1, 2 ou 9) só
    vale para a NFS-e."""
    if not doc:
        return None
    doc = env["fiscal.emitido"].browse([doc.id])
    if not doc:
        return None
    texto = " ".join(str(justificativa or "").split())
    if doc.documento == "nfse_nacional":
        return _cancelar_nfse(env, doc, texto, cod_motivo=cod_motivo, permitir_producao=permitir_producao)
    if doc.situacao == "contingencia":
        # baixa local sem evento fiscal: a data é o relógio do sistema, com origem própria ("local")
        doc.write({"situacao": "cancelada", "motivo": (texto or "Cancelada antes da autorização")[:255],
                   **cancelamento.campos(doc, None, "local")})
        return None
    if doc.situacao != "autorizada":
        return None
    if doc.ambiente == 1 and not permitir_producao:
        raise ErroConfiguracao("cancelamento em PRODUÇÃO bloqueado: passe permitir_producao=True só após confirmação "
                               "explícita do responsável.")
    if not (doc.protocolo and doc.chave):
        raise ErroFiscal("A nota autorizada está sem protocolo: não dá para cancelar na SEFAZ.")
    if not 15 <= len(texto) <= 255:
        raise ErroFiscal("A justificativa do cancelamento precisa ter entre 15 e 255 caracteres.")
    documento = doc.documento if doc.documento in ("nfe", "nfce") else ("nfce" if int(doc.modelo or 0) == 65 else "nfe")
    ctx = contexto_emissao(env, documento)
    cnpj = "".join(x for x in env.company.cnpj if x.isalnum())
    modelo = int(doc.modelo or (65 if documento == "nfce" else 55))
    from .emissor.nfe import events

    soap = ClienteSoap(ctx.sessao)
    try:
        cstat, motivo, nprot, xml = events.cancelar(
            soap, ctx.assinador, modelo=modelo, uf=env.company.uf, ambiente=int(doc.ambiente), cnpj=cnpj,
            chave=doc.chave, protocolo=doc.protocolo, justificativa=texto, confirmado=True)
    except ErroRejeicao as exc:
        if int(getattr(exc, "cstat", 0) or 0) not in _EVENTO_JA_REGISTRADO:
            raise
        cstat, motivo, nprot, xml = exc.cstat, exc.motivo, "", ""
    repo = RepositorioBanco(env, documento)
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
