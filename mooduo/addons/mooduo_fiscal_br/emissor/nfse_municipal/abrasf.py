"""Mensagens do padrão ABRASF 2.02 (Manual de Integração ABRASF 2.02, nov/2012, e ``nfse v2 02.xsd`` oficial).

Monta, a partir da mesma DPS que a NFS-e Nacional usa (``emissor.nfse_nacional.builder.DPS``), o ``GerarNfseEnvio``
(RPS assinado e convertido em NFS-e na hora), o ``CancelarNfseEnvio`` e o ``ConsultarNfseRpsEnvio``, além da área de
cabeçalho (``cabecalho``/``versaoDados``). Ordem e ocorrência seguem o XSD oficial; nada vale antes de passar por
``nucleo.xsd.validar(..., "nfse_abrasf", ...)``.

Assinatura (manual, item 3.2.3): XMLDSIG enveloped, C14N 1.0, RSA-SHA1 e digest SHA-1, referência pelo ``Id``.
O RPS (``InfDeclaracaoPrestacaoServico``) é assinado pelo contribuinte e a ``Signature`` fica dentro de ``Rps``; no
cancelamento, assina-se ``InfPedidoCancelamento`` e a ``Signature`` fica dentro de ``Pedido``.

Fora desta versão: lote assíncrono, substituição, construção civil, intermediário, retenções federais, dedução,
benefício e exigibilidade suspensa. O grupo IBS/CBS NÃO existe no XSD ABRASF 2.02 oficial e não é gerado.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from decimal import Decimal

from lxml import etree

from ..nfse_nacional import builder as N
from ..nucleo import assinatura
from ..nucleo.erros import ErroConfiguracao

NS = "http://www.abrasf.org.br/nfse.xsd"
VERSAO = "2.02"
DOC = "nfse_abrasf"                   # entrada da matriz de versões (XSD oficial em emissor/xsd/nfse_abrasf/)

# tsCodigoCancelamentoNfse (manual 2.02): 3 (erro de assinatura) e 5 (erro de processamento) são de uso restrito
# da administração municipal; o contribuinte usa 1, 2 ou 4.
CODIGOS_CANCELAMENTO = {"1": "Erro na emissão", "2": "Serviço não prestado", "4": "Duplicidade da nota"}

# Código IBGE da UF (2 primeiros dígitos do município) -> sigla, para o ``Uf`` opcional do endereço
UF_IBGE = {"11": "RO", "12": "AC", "13": "AM", "14": "RR", "15": "PA", "16": "AP", "17": "TO", "21": "MA", "22": "PI",
           "23": "CE", "24": "RN", "25": "PB", "26": "PE", "27": "AL", "28": "SE", "29": "BA", "31": "MG", "32": "ES",
           "33": "RJ", "35": "SP", "41": "PR", "42": "SC", "43": "RS", "50": "MS", "51": "MT", "52": "GO", "53": "DF"}


@dataclass
class Complemento:
    """O que o ABRASF pede além da DPS nacional."""
    item_lista_servico: str                 # tsItemListaServico (até 5), ex.: "06.01"
    codigo_tributacao_municipio: str = ""   # tsCodigoTributacao (opcional)
    codigo_cnae: str = ""                   # tsCodigoCnae (opcional)
    exigibilidade_iss: int = 1              # 1 exigível
    regime_especial: int | None = None      # tsRegimeEspecialTributacao (opcional); não é deduzido do regime
    incentivo_fiscal: bool = False


def item_lista_de_ctribnac(ctrib: str) -> str:
    """cTribNac (6 dígitos: item, subitem, desdobro) -> item da lista da LC 116 no formato "II.SS"."""
    d = "".join(c for c in str(ctrib or "") if c.isdigit())
    if len(d) != 6:
        raise ErroConfiguracao("Informe o código de tributação nacional (6 números) para achar o item da lista de serviço.")
    return f"{d[:2]}.{d[2:4]}"


def optante_simples(op_simp_nac: int) -> int:
    """tsSimNao: 1 sim, 2 não. MEI (2) e ME/EPP (3) da DPS nacional são optantes do Simples."""
    return 1 if int(op_simp_nac) in (2, 3) else 2


def _el(pai, nome, texto=None, **at):
    e = etree.SubElement(pai, f"{{{NS}}}{nome}")
    if texto is not None:
        e.text = str(texto)
    for k, v in at.items():
        e.set(k, str(v))
    return e


def _aliquota(v: Decimal) -> str:
    """tsAliquota: percentual, até 4 casas (manual: 1% = 1; 25,5% = 25.5)."""
    s = format(N.d(v).quantize(Decimal("0.0001")).normalize(), "f")
    return s


def _cpf_cnpj(pai, doc: str):
    cc = _el(pai, "CpfCnpj")
    _el(cc, "Cnpj" if len(doc) == 14 else "Cpf", doc)
    return cc


def id_rps(prestador: str, serie: int, numero: int) -> str:
    return f"RPS{prestador}{int(serie):05d}{int(numero):015d}"


def _endereco(pai, p: N.Pessoa):
    end = _el(pai, "Endereco")
    _el(end, "Endereco", p.logradouro[:125])
    _el(end, "Numero", (p.numero or "S/N")[:10])
    if p.complemento:
        _el(end, "Complemento", p.complemento[:60])
    if p.bairro:
        _el(end, "Bairro", p.bairro[:60])
    if p.cod_municipio:
        _el(end, "CodigoMunicipio", p.cod_municipio)
        uf = UF_IBGE.get(p.cod_municipio[:2])
        if uf:
            _el(end, "Uf", uf)
    cep = "".join(c for c in p.cep if c.isdigit())
    if len(cep) == 8:
        _el(end, "Cep", cep)
    return end


def montar_rps(dps: N.DPS, comp: Complemento) -> tuple[etree._Element, str]:
    """``tcDeclaracaoPrestacaoServico`` (elemento ``Rps``) sem assinatura e o ``Id`` a assinar."""
    emissao = dps.emissao or dt.datetime.now().astimezone()
    ident = id_rps(dps.prestador.documento, dps.serie, dps.numero)
    rps = etree.Element(f"{{{NS}}}Rps", nsmap={None: NS})
    inf = _el(rps, "InfDeclaracaoPrestacaoServico", Id=ident)
    r = _el(inf, "Rps")
    ir = _el(r, "IdentificacaoRps")
    _el(ir, "Numero", dps.numero)
    _el(ir, "Serie", str(dps.serie))
    _el(ir, "Tipo", 1)                                  # 1 RPS
    _el(r, "DataEmissao", emissao.date().isoformat())
    _el(r, "Status", 1)                                 # 1 normal
    _el(inf, "Competencia", (dps.competencia or emissao.date()).isoformat())

    s = dps.servico
    serv = _el(inf, "Servico")
    val = _el(serv, "Valores")
    _el(val, "ValorServicos", N.dinheiro(s.valor))
    if dps.aliquota_issqn is not None:
        _el(val, "Aliquota", _aliquota(dps.aliquota_issqn))
    retido = dps.tp_ret_issqn in (2, 3)
    _el(serv, "IssRetido", 1 if retido else 2)
    if retido:
        _el(serv, "ResponsavelRetencao", 1 if dps.tp_ret_issqn == 2 else 2)
    _el(serv, "ItemListaServico", comp.item_lista_servico)
    if comp.codigo_cnae:
        _el(serv, "CodigoCnae", comp.codigo_cnae)
    if comp.codigo_tributacao_municipio:
        _el(serv, "CodigoTributacaoMunicipio", comp.codigo_tributacao_municipio)
    _el(serv, "Discriminacao", s.descricao[:2000])
    _el(serv, "CodigoMunicipio", s.municipio_prestacao)
    _el(serv, "ExigibilidadeISS", comp.exigibilidade_iss)
    if comp.exigibilidade_iss == 1:
        _el(serv, "MunicipioIncidencia", s.municipio_prestacao)

    prest = _el(inf, "Prestador")
    _cpf_cnpj(prest, dps.prestador.documento)
    if dps.prestador.im:
        _el(prest, "InscricaoMunicipal", dps.prestador.im)

    if dps.tomador:
        t = dps.tomador
        tom = _el(inf, "Tomador")
        it = _el(tom, "IdentificacaoTomador")
        _cpf_cnpj(it, t.documento)
        if t.im:
            _el(it, "InscricaoMunicipal", t.im)
        _el(tom, "RazaoSocial", t.nome[:150])
        if t.logradouro:
            _endereco(tom, t)
        if t.fone or t.email:
            ct = _el(tom, "Contato")
            if t.fone:
                _el(ct, "Telefone", t.fone[:20])
            if t.email:
                _el(ct, "Email", t.email[:80])

    if comp.regime_especial is not None:
        _el(inf, "RegimeEspecialTributacao", comp.regime_especial)
    _el(inf, "OptanteSimplesNacional", optante_simples(dps.op_simp_nac))
    _el(inf, "IncentivoFiscal", 1 if comp.incentivo_fiscal else 2)
    return rps, ident


def montar_gerar_nfse(dps: N.DPS, comp: Complemento) -> tuple[etree._Element, str]:
    """``GerarNfseEnvio`` com o RPS ainda sem assinatura. Devolve ``(raiz, Id do RPS)``."""
    raiz = etree.Element(f"{{{NS}}}GerarNfseEnvio", nsmap={None: NS})
    rps, ident = montar_rps(dps, comp)
    raiz.append(rps)
    return raiz, ident


def assinar_rps(raiz, ident: str, assinador: assinatura.Assinador) -> None:
    """Assina o ``InfDeclaracaoPrestacaoServico``; a ``Signature`` fica dentro de ``Rps`` (tcDeclaracaoPrestacaoServico)."""
    assinatura.assinar(raiz, id_referencia=ident, assinador=assinador, algoritmo="sha1")


def cabecalho() -> str:
    """Área de cabeçalho (manual 3.3.1): versão do leiaute dos dados."""
    c = etree.Element(f"{{{NS}}}cabecalho", nsmap={None: NS}, versao=VERSAO)
    _el(c, "versaoDados", VERSAO)
    return etree.tostring(c, encoding="unicode")


def montar_cancelamento(*, numero_nfse: str, prestador: str, inscricao_municipal: str, municipio: str,
                        codigo: str) -> tuple[etree._Element, str]:
    """``CancelarNfseEnvio`` sem assinatura. ``codigo``: 1, 2 ou 4 (tsCodigoCancelamentoNfse para o contribuinte)."""
    codigo = str(codigo or "").strip()
    if codigo not in CODIGOS_CANCELAMENTO:
        raise ErroConfiguracao("No padrão ABRASF 2.02 o código de cancelamento é 1 (erro na emissão), 2 (serviço não "
                               "prestado) ou 4 (duplicidade da nota).")
    numero = "".join(c for c in str(numero_nfse or "") if c.isdigit())
    if not numero:
        raise ErroConfiguracao("A NFS-e municipal está sem o número devolvido pela prefeitura: não dá para cancelar.")
    raiz = etree.Element(f"{{{NS}}}CancelarNfseEnvio", nsmap={None: NS})
    ped = _el(raiz, "Pedido")
    ident = f"CANC{prestador}{int(numero):015d}"
    inf = _el(ped, "InfPedidoCancelamento", Id=ident)
    idn = _el(inf, "IdentificacaoNfse")
    _el(idn, "Numero", int(numero))
    _cpf_cnpj(idn, prestador)
    if inscricao_municipal:
        _el(idn, "InscricaoMunicipal", inscricao_municipal)
    _el(idn, "CodigoMunicipio", municipio)
    _el(inf, "CodigoCancelamento", codigo)
    return raiz, ident


def assinar_cancelamento(raiz, ident: str, assinador: assinatura.Assinador) -> None:
    assinatura.assinar(raiz, id_referencia=ident, assinador=assinador, algoritmo="sha1")


def montar_consulta_rps(*, numero: int, serie: int, prestador: str, inscricao_municipal: str) -> etree._Element:
    raiz = etree.Element(f"{{{NS}}}ConsultarNfseRpsEnvio", nsmap={None: NS})
    ir = _el(raiz, "IdentificacaoRps")
    _el(ir, "Numero", numero)
    _el(ir, "Serie", str(serie))
    _el(ir, "Tipo", 1)
    p = _el(raiz, "Prestador")
    _cpf_cnpj(p, prestador)
    if inscricao_municipal:
        _el(p, "InscricaoMunicipal", inscricao_municipal)
    return raiz


# --------------------------------------------------------------------------- respostas
@dataclass
class NfseGerada:
    numero: str
    codigo_verificacao: str
    xml: bytes                       # CompNfse


def mensagens(raiz) -> list[tuple[str, str, str]]:
    """(Codigo, Mensagem, Correcao) de ``ListaMensagemRetorno``."""
    out = []
    for m in raiz.iter(f"{{{NS}}}MensagemRetorno"):
        out.append(((m.findtext(f"{{{NS}}}Codigo") or "?").strip(), (m.findtext(f"{{{NS}}}Mensagem") or "").strip(),
                    (m.findtext(f"{{{NS}}}Correcao") or "").strip()))
    return out


def nfse_da_resposta(raiz) -> NfseGerada | None:
    comp = raiz if raiz.tag == f"{{{NS}}}CompNfse" else raiz.find(f".//{{{NS}}}CompNfse")
    if comp is None:
        return None
    inf = comp.find(f"{{{NS}}}Nfse/{{{NS}}}InfNfse")
    if inf is None:
        return None
    return NfseGerada((inf.findtext(f"{{{NS}}}Numero") or "").strip(),
                      (inf.findtext(f"{{{NS}}}CodigoVerificacao") or "").strip(), etree.tostring(comp))
