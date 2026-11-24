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

from dataclasses import dataclass

import httpx

from mooduo.addons.mooduo_dfe import servico as dfe_servico
from mooduo.addons.mooduo_settings.models import get_values

from .emissor.nfe import builder as nfe_builder
from .emissor.nfe import transmitter as nfe_transmitter
from .emissor.nucleo import assinatura, confianca, roteamento
from .emissor.nucleo.erros import ErroConfiguracao, ErroFiscal
from .emissor.nfse_nacional import builder as nfse_builder
from .emissor.nfse_nacional import transmitter as nfse_transmitter
from .emissor.nucleo.transporte import ClienteSoap
from .models import HABILITACOES
from .repositorio import RepositorioBanco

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


def emitir_nfe(env, nf: nfe_builder.NotaFiscal, *, permitir_producao: bool = False, em=None, origem=None):
    """NF-e/NFC-e: trava de habilitação + certificado, ambiente da configuração, gravação no banco."""
    documento = "nfce" if nf.modelo == 65 else "nfe"
    ctx = contexto_emissao(env, documento)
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
    return nfe_transmitter.emitir(nf, ctx.assinador, soap, repo, permitir_producao=permitir_producao, em=em, **extra)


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
