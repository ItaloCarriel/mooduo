"""NFS-e emitida no Portal Nacional (ou por outro sistema) trazida para o Mooduo pelo ADN, por NSU.

O Mooduo não emite nesse caminho: ele **consulta** ``GET /contribuintes/DFe/{NSU}`` com o certificado da empresa
(mTLS), guarda as NFS-e em que a empresa é a prestadora como ``fiscal.emitido`` (``nfse_nacional``) e aplica os
cancelamentos. A nota nasce sem fatura; ``vincular`` liga uma nota a uma fatura de venda depois.

Contrato conferido no swagger oficial do ADN Contribuinte (produção restrita, 24/11/2026): ``/DFe/{NSU}`` devolve
documentos a partir do NSU (exclusive), com ``lote=true`` até o tamanho máximo do lote e ``cnpjConsulta`` com o CNPJ
da empresa (sem ele, o ADN de testes recusa com HTTP 400 e sem mensagem); ``StatusProcessamento`` é
``REJEICAO``, ``NENHUM_DOCUMENTO_LOCALIZADO`` (HTTP 404, código E2220) ou ``DOCUMENTOS_LOCALIZADOS``; cada item traz
``NSU``, ``ChaveAcesso``, ``TipoDocumento`` (NFSE, EVENTO, DPS...), ``TipoEvento`` e ``ArquivoXml`` (GZip + Base64).
"""

from __future__ import annotations

import base64
import gzip
import logging
from dataclasses import dataclass, field

from lxml import etree

from ...config import MENSAGEM_TRAVA_FISCAL, ambiente_fiscal_travado
from ...orm import Filter
from . import cancelamento
from . import servico as fiscal
from .repositorio import InstanteSemFuso, RepositorioBanco, XmlIlegivel, instante_cancelamento

log = logging.getLogger("mooduo.fiscal")

DOC = "nfse_nacional"
ADN = {1: "https://adn.nfse.gov.br/contribuintes", 2: "https://adn.producaorestrita.nfse.gov.br/contribuintes"}
MAX_LOTES = 20


class NfseDistribuicaoErro(Exception):
    """Falha ao consultar o ADN (rejeição, rede ou resposta fora do contrato)."""


def base_adn(ambiente: int) -> str:
    """URL-base do ADN. Com a trava de homologação da instalação, produção é recusada aqui, na fonte."""
    if ambiente == 1 and ambiente_fiscal_travado():
        raise NfseDistribuicaoErro(MENSAGEM_TRAVA_FISCAL)
    return ADN[ambiente]


@dataclass
class Resumo:
    ambiente: int = 2
    importadas: int = 0
    ja_existiam: int = 0
    canceladas: int = 0
    como_tomador: int = 0
    ignorados: int = 0
    ultimo_nsu: int = 0
    lotes: int = 0
    avisos: list[str] = field(default_factory=list)


def _digitos(v) -> str:
    return "".join(ch for ch in str(v or "") if ch.isalnum()).upper()


def _valor(row, i=0):
    if row is None:
        return None
    return list(row.values())[i] if isinstance(row, dict) else row[i]


def ultimo_nsu(env, ambiente: int) -> int:
    row = env.conn.execute("SELECT ultimo_nsu FROM fiscal_nfse_nsu WHERE company_id = %s AND ambiente = %s",
                           (env.company_id, ambiente)).fetchone()
    return int(_valor(row) or 0)


def _gravar_nsu(env, ambiente: int, nsu: int) -> None:
    env.conn.execute(
        """INSERT INTO fiscal_nfse_nsu (company_id, ambiente, ultimo_nsu) VALUES (%s, %s, %s)
           ON CONFLICT (company_id, ambiente) DO UPDATE SET ultimo_nsu = GREATEST(fiscal_nfse_nsu.ultimo_nsu, EXCLUDED.ultimo_nsu),
                                                            atualizado_em = now()""",
        (env.company_id, ambiente, nsu))


def _texto(raiz, caminho: str) -> str:
    return (raiz.xpath(f"string({caminho})") or "").strip()


def _lc(*nomes: str) -> str:
    return "//" + "/".join(f"*[local-name()='{n}']" for n in nomes)


def ler_nfse(xml: bytes) -> dict:
    """Campos da NFS-e que o Mooduo guarda: prestador, tomador, número, série da DPS, valor e data."""
    raiz = etree.fromstring(xml)
    return {
        "prestador": _digitos(_texto(raiz, _lc("emit", "CNPJ")) or _texto(raiz, _lc("emit", "CPF"))),
        "tomador": _digitos(_texto(raiz, _lc("toma", "CNPJ")) or _texto(raiz, _lc("toma", "CPF"))),
        "tomador_nome": _texto(raiz, _lc("toma", "xNome")),
        "numero": _texto(raiz, _lc("infNFSe", "nNFSe")),
        "serie": _texto(raiz, _lc("infDPS", "serie")),
        "valor": _texto(raiz, _lc("infDPS", "valores", "vServPrest", "vServ")) or _texto(raiz, _lc("valores", "vServ")),
        "emissao": _texto(raiz, _lc("infNFSe", "dhProc")) or _texto(raiz, _lc("infDPS", "dhEmi")),
    }


def _descompactar(b64: str) -> bytes:
    return gzip.decompress(base64.b64decode(b64))


def _pedir(sessao, base: str, nsu: int, cnpj: str):
    # cnpjConsulta com o CNPJ da própria empresa: o ADN de testes recusa (400 sem mensagem) a consulta só pelo certificado
    r = sessao.get(f"{base}/DFe/{nsu}", params={"lote": "true", "cnpjConsulta": cnpj},
                   headers={"Accept": "application/json"}, timeout=60)
    try:
        corpo = r.json() if r.content else {}
    except ValueError:
        corpo = {}
    return r.status_code, corpo


def _mensagens(corpo: dict) -> str:
    erros = corpo.get("Erros") or []
    return "; ".join(f"{e.get('Codigo')}: {e.get('Descricao')}" for e in erros if isinstance(e, dict))


def _importar_nfse(env, repo, resumo: Resumo, item: dict, xml: bytes, cnpj_empresa: str) -> None:
    dados = ler_nfse(xml)
    chave = item.get("ChaveAcesso") or ""
    if dados["prestador"] != cnpj_empresa:
        resumo.como_tomador += 1             # nota de outro prestador contra este CNPJ: não é emissão da empresa
        return
    if not chave:
        resumo.ignorados += 1
        return
    if env["fiscal.emitido"].search(Filter.and_(Filter.eq("documento", DOC), Filter.eq("chave", chave)), limit=1):
        resumo.ja_existiam += 1
        return
    campos = {"situacao": "autorizada", "chave_acesso": chave, "xml_autorizado": xml, "ambiente": resumo.ambiente,
              "motivo": "NFS-e trazida do ADN (emitida fora do Mooduo)"}
    if dados["numero"].isdigit():
        campos["numero"] = int(dados["numero"])
    if dados["serie"].isdigit():
        campos["serie"] = int(dados["serie"])
    repo.gravar(chave, **campos)
    resumo.importadas += 1


def _aplicar_evento(env, repo, resumo: Resumo, item: dict, xml: bytes) -> None:
    chave = item.get("ChaveAcesso") or ""
    if not chave:
        resumo.ignorados += 1
        return
    # a nota trazida do ADN tem a chave de acesso em ``chave``; a emitida pelo Mooduo, em ``chave_acesso``
    rec = env["fiscal.emitido"].search(Filter.and_(Filter.eq("documento", DOC), Filter.or_(
        Filter.eq("chave", chave), Filter.eq("chave_acesso", chave))), limit=1)
    if not rec:
        resumo.ignorados += 1
        return
    tipo = item.get("TipoEvento") or ""
    repo.registrar_evento(chave, tipo or "evento", motivo=f"NSU {item.get('NSU')}", xml=xml)
    if tipo == "CANCELAMENTO" and rec.situacao != "cancelada":
        try:
            instante = instante_cancelamento(DOC, xml)
            datas = cancelamento.campos(rec, instante, "retorno" if instante else "estimada")
        except (InstanteSemFuso, XmlIlegivel, cancelamento.AntesDaEmissao) as exc:
            log.warning("ADN: evento de cancelamento de %s sem data válida (%s); data estimada pelo registro", chave, exc)
            datas = cancelamento.campos(rec, None, "estimada")
        rec.write({"situacao": "cancelada", "motivo": "Cancelada (evento recebido do ADN)", **datas})
        resumo.canceladas += 1


def importar(env, *, max_lotes: int = MAX_LOTES) -> Resumo:
    """Busca no ADN o que há de novo desde o último NSU e guarda. Só leitura no Portal: nada é emitido."""
    ctx = fiscal.contexto_emissao(env, DOC)                      # habilitação, certificado e ambiente da empresa
    ambiente = ctx.ambiente
    base = base_adn(ambiente)
    cnpj = _digitos(env.company.cnpj)
    repo = RepositorioBanco(env, DOC)
    resumo = Resumo(ambiente=ambiente)
    nsu = ultimo_nsu(env, ambiente)
    resumo.ultimo_nsu = nsu
    for _ in range(max_lotes):
        status, corpo = _pedir(ctx.sessao, base, nsu, cnpj)
        situacao = corpo.get("StatusProcessamento")
        if status == 404 and situacao == "NENHUM_DOCUMENTO_LOCALIZADO":
            break
        if status != 200 or situacao != "DOCUMENTOS_LOCALIZADOS":
            raise NfseDistribuicaoErro(
                f"O ADN recusou a consulta (HTTP {status}{', ' + situacao if situacao else ''}): "
                f"{_mensagens(corpo) or 'sem detalhe'}")
        resumo.lotes += 1
        itens = sorted((i for i in corpo.get("LoteDFe") or [] if i.get("NSU") is not None), key=lambda i: i["NSU"])
        if not itens:
            break
        for item in itens:
            xml = _descompactar(item["ArquivoXml"]) if item.get("ArquivoXml") else b""
            tipo = item.get("TipoDocumento")
            if tipo == "NFSE" and xml:
                _importar_nfse(env, repo, resumo, item, xml, cnpj)
            elif tipo == "EVENTO" and xml:
                _aplicar_evento(env, repo, resumo, item, xml)
            else:
                resumo.ignorados += 1
            nsu = max(nsu, int(item["NSU"]))
        _gravar_nsu(env, ambiente, nsu)
        resumo.ultimo_nsu = nsu
    else:
        resumo.avisos.append("Ainda há notas a buscar: consulte de novo para continuar.")
    return resumo


# --------------------------------------------------------------------------- ligação com a fatura
def candidatas(env, emitido_id) -> list[dict]:
    """Faturas de venda que podem ser desta nota: mesmo tomador (CPF/CNPJ) e valor, ainda sem NFS-e ligada."""
    rec = env["fiscal.emitido"].browse([emitido_id])
    if not rec or not rec.xml_autorizado:
        return []
    dados = ler_nfse(rec.xml_autorizado.encode("utf-8"))
    ligadas = {str(r.origem_id) for r in env["fiscal.emitido"].search(
        Filter.and_(Filter.eq("documento", DOC), Filter.not_null("origem_id")), limit=2000)}
    saida = []
    for mov in env["fin.movimento"].search(Filter.eq("tipo", "venda"), order="id desc", limit=300):
        if str(mov.id) in ligadas:
            continue
        parceiro = env["core.parceiro"].browse([mov.parceiro_id]) if mov.parceiro_id else None
        doc = _digitos(parceiro.cpf_cnpj) if parceiro else ""
        mesmo_doc = bool(doc) and doc == dados["tomador"]
        try:
            mesmo_valor = abs(float(mov.valor_total or 0) - float(dados["valor"] or 0)) < 0.005
        except ValueError:
            mesmo_valor = False
        if mesmo_doc or mesmo_valor:
            saida.append({"id": mov.id, "nome": mov.nome or str(mov.id)[:8], "total": mov.valor_total,
                          "cliente": parceiro.nome if parceiro else "", "doc": mesmo_doc, "valor": mesmo_valor})
    saida.sort(key=lambda s: -(int(s["doc"]) + int(s["valor"])))
    return saida


def vincular(env, emitido_id, movimento_id) -> None:
    rec = env["fiscal.emitido"].browse([emitido_id])
    if not rec or rec.documento != DOC:
        raise NfseDistribuicaoErro("NFS-e não encontrada nesta empresa.")
    mov = env["fin.movimento"].browse([movimento_id])
    if not mov or mov.tipo != "venda":
        raise NfseDistribuicaoErro("A NFS-e liga a uma fatura de cliente (venda).")
    outra = env["fiscal.emitido"].search(Filter.and_(Filter.eq("documento", DOC), Filter.eq("origem_id", str(mov.id))), limit=1)
    if outra and outra.id != rec.id:
        raise NfseDistribuicaoErro("Esta fatura já tem outra NFS-e ligada.")
    rec.write({"origem_modelo": "fin.movimento", "origem_id": mov.id})
