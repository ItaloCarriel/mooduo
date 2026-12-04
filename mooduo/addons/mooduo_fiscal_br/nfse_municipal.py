"""NFS-e municipal de Vilhena/RO (WebISS, ABRASF 2.02) e de Porto Velho/RO (API municipal, DPS nacional 1.01).

A NFS-e Nacional continua sendo o padrão. A empresa DONA da fatura escolhe o canal em Configurações › Fiscal ›
NFS-e (``fiscal.nfse_canal``): ``nacional`` (padrão) ou ``municipal``. O municipal só vale se o município IBGE dessa
empresa for Vilhena (1100304) ou Porto Velho (1100205) e vale para QUALQUER regime, inclusive Simples Nacional e MEI
(pedido do responsável em 04/12/2026; a Resolução CGSN nº 191/2026 orienta ME/EPP do Simples ao Emissor Nacional a
partir da competência 11/2026, e por isso o nacional segue como padrão).

Ponto de entrada: :func:`emitir_fatura`, chamado por ``faturamento.emitir_fatura`` quando o canal da empresa do
documento é ``municipal``. Quem está no nacional não passa por aqui. Os documentos ficam em ``fiscal.emitido`` com
``documento = "nfse_municipal"``; numeração, prestador, certificado e configuração são os da empresa do documento.
"""

from __future__ import annotations

import datetime as dt

from mooduo.addons.mooduo_settings.models import get_values
from mooduo.orm import Filter

from .emissor.nfse_municipal import MUNICIPIOS, PORTO_VELHO, VILHENA, abrasf, porto_velho, webiss
from .emissor.nucleo import roteamento
from .emissor.nucleo.erros import ErroConfiguracao, ErroFiscal, ErroRejeicao, ErroTransporte

DOC = "nfse_municipal"
DOCUMENTOS_NFSE = ("nfse_nacional", DOC)
CANAIS = ("nacional", "municipal")


class CanalInvalido(ErroFiscal):
    codigo = "canal_nfse_invalido"


def validar_canal(canal: str | None, municipio_ibge: str | None) -> str:
    """Devolve o canal efetivo. Vazio = ``nacional``. ``municipal`` fora de Vilhena/Porto Velho levanta CanalInvalido.
    O regime tributário NÃO entra na conta: Simples e MEI também podem escolher o municipal nesses dois municípios."""
    c = (canal or "nacional").strip().lower()
    if c not in CANAIS:
        raise CanalInvalido(f"Canal de NFS-e desconhecido: {canal!r}. Use nacional ou municipal.")
    if c == "municipal" and (municipio_ibge or "").strip() not in MUNICIPIOS:
        raise CanalInvalido("O emissor municipal de NFS-e só está disponível para empresa de Vilhena/RO (1100304) ou "
                            "Porto Velho/RO (1100205). Volte para NFS-e Nacional em Configurações › Fiscal › NFS-e, ou "
                            "confira o código IBGE da cidade no cadastro da empresa.")
    return c


def canal_da_empresa(env) -> str:
    """Canal da empresa de ``env`` (use o env da empresa do documento: ``faturamento.env_do_documento``)."""
    v = get_values(env, ["fiscal.nfse_canal"]).get("fiscal.nfse_canal")
    return validar_canal(v, env.company.municipio_ibge)


def exigir_sem_nfse_autorizada(env, origem: tuple[str, str]) -> None:
    """A mesma fatura não sai com duas NFS-e (nacional e municipal, ou duas municipais)."""
    docs = env["fiscal.emitido"].search(Filter.and_(
        Filter.eq("origem_modelo", origem[0]), Filter.eq("origem_id", str(origem[1])),
        Filter.in_("documento", list(DOCUMENTOS_NFSE)), Filter.eq("situacao", "autorizada")), limit=1)
    if docs:
        r = dict(docs._records[0])
        rotulo = "NFS-e municipal" if r["documento"] == DOC else "NFS-e Nacional"
        raise ErroFiscal(f"Já existe a {rotulo} {r.get('serie') or 1}/{r.get('numero') or ''} autorizada para esta fatura "
                         f"(chave {r.get('chave_acesso') or r['chave']}).")


def _complemento_abrasf(env, ctrib_nacional: str) -> abrasf.Complemento:
    cfg = get_values(env, ["fiscal.nfse_item_lista_servico", "fiscal.nfse_cod_tributacao_municipio"])
    item = (cfg.get("fiscal.nfse_item_lista_servico") or "").strip() or abrasf.item_lista_de_ctribnac(ctrib_nacional)
    return abrasf.Complemento(item_lista_servico=item[:5],
                              codigo_tributacao_municipio=(cfg.get("fiscal.nfse_cod_tributacao_municipio") or "").strip()[:20])


def destino(municipio: str, ambiente: int) -> str:
    """URL do provedor municipal em ``autorizadores.yaml``. Produção só com URL conferida (``verificado: true``)."""
    e = (((roteamento.tabela().get("nfse_municipal") or {}).get(municipio)) or {}).get(ambiente)
    if not e:
        raise ErroConfiguracao(f"NFS-e municipal: sem URL configurada para o município {municipio} no ambiente {ambiente}.")
    if ambiente == roteamento.PRODUCAO and not e.get("verificado"):
        raise ErroConfiguracao(f"NFS-e municipal {MUNICIPIOS.get(municipio, municipio)}: URL de produção ainda não "
                               "conferida; produção bloqueada.")
    return e["url"]


# Os clientes reais ficam atrás destas fábricas para os testes trocarem por um serviço simulado.
def cliente_webiss(ctx, ambiente: int):
    return webiss.cliente(ctx.sessao, destino(VILHENA, ambiente))


def cliente_porto_velho(ctx, ambiente: int, cnpj: str):
    destino(PORTO_VELHO, ambiente)
    return porto_velho.cliente_real(ctx.sessao, ambiente, cnpj)


def emitir_fatura(env, movimento_id, *, serie: int | None = None, permitir_producao: bool = False, em=None):
    """Emite a NFS-e municipal da fatura. ``env`` já é o da empresa do documento."""
    from . import faturamento, servico
    from .repositorio import RepositorioBanco

    origem = ("fin.movimento", str(movimento_id))
    municipio = (env.company.municipio_ibge or "").strip()
    validar_canal("municipal", municipio)
    exigir_sem_nfse_autorizada(env, origem)
    emissao = dt.datetime.combine(em, dt.time(12), tzinfo=dt.timezone.utc) if em else None
    dps = faturamento.montar_dps_da_fatura(env, movimento_id, serie=serie, emissao=emissao, documento=DOC)
    ctx = servico.contexto_emissao(env, "nfse_nacional")          # habilitação de NFS-e + certificado da empresa
    cnpj = "".join(x for x in env.company.cnpj if x.isdigit())
    if dps.prestador.documento != cnpj:
        raise ErroFiscal("o prestador da NFS-e não é a empresa do documento")
    dps.ambiente = ctx.ambiente
    repo = RepositorioBanco(env, DOC, origem=origem)
    if municipio == VILHENA:
        comp = _complemento_abrasf(env, dps.servico.codigo_tributacao_nacional)
        return webiss.emitir(dps, comp, ctx.assinador, cliente_webiss(ctx, ctx.ambiente), repo, ambiente=ctx.ambiente,
                             permitir_producao=permitir_producao)
    return porto_velho.emitir(dps, ctx.assinador, cliente_porto_velho(ctx, ctx.ambiente, cnpj), repo,
                              permitir_producao=permitir_producao, em=em)


def cancelar_documento(env, doc, texto: str, *, cod_motivo: str | None, permitir_producao: bool = False):
    """Cancela a NFS-e municipal na prefeitura da empresa do documento. Rejeição sobe com código e texto."""
    from . import servico
    from .repositorio import RepositorioBanco

    if doc.situacao == "cancelada":
        return None
    if doc.situacao != "autorizada":
        raise ErroFiscal("Só uma NFS-e autorizada pode ser cancelada.")
    if doc.company_id and doc.company_id != env.company_id:
        env = env.with_company(doc.company_id)
        doc = env["fiscal.emitido"].browse([doc.id])
    ambiente = int(doc.ambiente or 0)
    if ambiente == 1 and not permitir_producao:
        raise ErroConfiguracao("cancelamento em PRODUÇÃO bloqueado: passe permitir_producao=True só após confirmação "
                               "explícita do responsável.")
    if not 15 <= len(texto) <= 255:
        raise ErroFiscal("A justificativa do cancelamento precisa ter entre 15 e 255 caracteres.")
    c = env.company
    municipio = (c.municipio_ibge or "").strip()
    cnpj = "".join(x for x in c.cnpj if x.isdigit())
    cod = str(cod_motivo or "").strip()
    ctx = servico.contexto_emissao(env, "nfse_nacional")
    repo = RepositorioBanco(env, DOC)
    try:
        xml, rotulo, tp_evento = _cancelar_no_municipio(ctx, env, doc, municipio, cnpj, cod, texto, ambiente,
                                                        permitir_producao)
    except ErroRejeicao as exc:
        repo.registrar_tentativa(doc.chave, "cancelamento", motivo=f"{exc.cstat}: {exc.motivo}"[:500], http=1)
        raise
    except ErroTransporte as exc:
        repo.registrar_tentativa(doc.chave, "cancelamento", motivo=f"HTTP {exc.status or '?'}: {str(exc)[:300]}", http=1)
        raise
    motivo = f"Cancelada ({rotulo}): {texto}"[:255]
    doc.write({"situacao": "cancelada", "motivo": motivo})
    repo.registrar_tentativa(doc.chave, "cancelamento", motivo="NFS-e municipal cancelada", http=1)
    repo.registrar_evento(doc.chave, tp_evento, motivo=motivo, xml=xml)
    return tp_evento


def _cancelar_no_municipio(ctx, env, doc, municipio, cnpj, cod, texto, ambiente, permitir_producao):
    from . import servico

    c = env.company
    if municipio == VILHENA:
        if cod not in abrasf.CODIGOS_CANCELAMENTO:
            raise ErroFiscal("No WebISS (ABRASF 2.02) o motivo é 1 Erro na emissão, 2 Serviço não prestado ou "
                             "4 Duplicidade da nota.")
        xml = webiss.cancelar(ctx.assinador, cliente_webiss(ctx, ambiente), numero_nfse=doc.chave_acesso or "",
                              prestador=cnpj, inscricao_municipal=c.inscricao_municipal or "", municipio=municipio,
                              codigo=cod, ambiente=ambiente, confirmado=True, permitir_producao=permitir_producao)
        rotulo = abrasf.CODIGOS_CANCELAMENTO[cod]
        tp_evento = "abrasf_cancelamento"
    elif municipio == PORTO_VELHO:
        if cod not in servico.MOTIVOS_CANCELAMENTO_NFSE:
            raise ErroFiscal("Escolha o motivo do cancelamento da NFS-e: 1 Erro na emissão, 2 Serviço não prestado ou 9 Outros.")
        xml = porto_velho.cancelar(ctx.assinador, cliente_porto_velho(ctx, ambiente, cnpj), ambiente=ambiente, cnpj=cnpj,
                                   chave=doc.chave_acesso or "", cod_motivo=cod, motivo=texto, confirmado=True,
                                   permitir_producao=permitir_producao)
        rotulo = servico.MOTIVOS_CANCELAMENTO_NFSE[cod]
        tp_evento = "101101"
    else:
        raise CanalInvalido("A empresa desta NFS-e municipal não está em Vilhena nem em Porto Velho.")
    return xml, rotulo, tp_evento
