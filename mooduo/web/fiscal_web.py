"""Fiscal: documentos emitidos (lista e ficha completa com DANFE e XML), notas pendentes de transmissão
(contingência/fila/erro, com transmissão manual e automática agendada), eventos, tentativas de comunicação e a
situação da habilitação de cada empresa.

Emitir/cancelar é feito pelos fluxos de venda/fatura, que passam pelas travas de
``mooduo_fiscal_br.servico`` (empresa habilitada + certificado válido). Transmitir pendente passa pelas mesmas
travas e consulta a chave antes de cada envio (``mooduo_fiscal_br.pendentes``), sem duplicar. A ficha reaproveita
as peças de leitura da NF-e das Notas recebidas (``mooduo_dfe.leitura`` e ``_dfe_parts.html``).
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from ..addons.mooduo_dfe import impressao, leitura
from ..addons.mooduo_fiscal_br.models import DOCUMENTOS, HABILITACOES, SITUACOES
from ..orm import Filter
from .app import env_of, load_context, plural, render, toast, url_with
from .custo_fiscal_emitidos_lab import revisao_fiscal

router = APIRouter(dependencies=[Depends(revisao_fiscal)])

ABAS = {
    "documentos": "Documentos emitidos",
    "eventos": "Eventos",
    "tentativas": "Tentativas e rejeições",
    "habilitacao": "Habilitação das empresas",
}
PAGINA = 100
ROTULO_DOC = dict(DOCUMENTOS)
ROTULO_SIT = dict(SITUACOES)
TOM_SITUACAO = {"autorizada": "ok", "cancelada": "err", "denegada": "err", "rejeitada": "err", "inutilizada": "err"}
# filtros do painel de busca: chave -> (rótulo, grupo)
FILTROS_DOC = {**{f"sit:{k}": (r, "Situação") for k, r in SITUACOES}, **{f"doc:{k}": (r, "Documento") for k, r in DOCUMENTOS}}


def _dominio(f: list[str], q: str, *, com_situacao: bool):
    nos = []
    docs = [x[4:] for x in f if x.startswith("doc:") and x[4:] in ROTULO_DOC]
    if docs:
        nos.append(Filter.in_("documento", docs))
    sits = [x[4:] for x in f if x.startswith("sit:") and x[4:] in ROTULO_SIT]
    if sits and com_situacao:
        nos.append(Filter.in_("situacao", sits))
    if q:
        nos.append(Filter.ilike("chave", q))
    return Filter.and_(*nos) if nos else Filter.TRUE


@router.get("/fiscal", response_class=HTMLResponse)
def fiscal(request: Request, aba: str = "documentos", q: str = "", offset: int = 0, f: list[str] = Query(default=[])):
    ctx = load_context(request)
    aba = aba if aba in ABAS else "documentos"
    q = q.strip()
    linhas, total, habil = [], 0, []
    with env_of(ctx) as env:
        if aba == "habilitacao":
            ids = [c["id"] for c in ctx["companies"]]
            colunas = ", ".join(c for _d, c, _r in HABILITACOES)
            rows = env.conn.execute(
                f"SELECT id, razao_social, cnpj, cert_titular, cert_validade, {colunas} FROM core_company "
                "WHERE id = ANY(%s) ORDER BY razao_social", (ids,)).fetchall()
            for r in rows:
                habil.append({"nome": r[1], "cnpj": r[2], "cert": r[3], "validade": r[4],
                              "docs": {d: bool(r[5 + i]) for i, (d, _c, _r) in enumerate(HABILITACOES)}})
        else:
            modelo = {"documentos": "fiscal.emitido", "eventos": "fiscal.evento", "tentativas": "fiscal.tentativa"}[aba]
            dom = _dominio(f, q, com_situacao=aba == "documentos")
            M = env[modelo]
            total = M.search_count(dom)
            offset = max(0, min(offset, max(total - 1, 0)))
            linhas = [dict(r._records[0]) for r in M.search(dom, limit=PAGINA, offset=offset)]
            if aba != "documentos":       # eventos/tentativas: o id do documento ao qual pertencem (para abrir a ficha)
                chaves = {x["chave"] for x in linhas}
                if chaves:
                    docs = env["fiscal.emitido"].search(Filter.in_("chave", list(chaves)), limit=500)
                    por_chave = {dict(d._records[0])["chave"]: dict(d._records[0])["id"] for d in docs}
                    for x in linhas:
                        x["doc_id"] = por_chave.get(x["chave"])
    facets = []
    if q:
        facets.append({"label": q, "kind": "text", "remove": url_with(request, q=None)})
    for k in f:
        if k in FILTROS_DOC:
            facets.append({"label": FILTROS_DOC[k][0], "kind": "filter",
                           "remove": url_with(request, f=[x for x in f if x != k])})
    opcoes = [(k, v[1], v[0]) for k, v in FILTROS_DOC.items() if aba == "documentos" or k.startswith("doc:")]
    return render(request, "fiscal.html", ctx, aba=aba, abas=ABAS, linhas=linhas, total=total, habil=habil,
                  habilitacoes=HABILITACOES, rotulo_doc=ROTULO_DOC, rotulo_sit=ROTULO_SIT, tom=TOM_SITUACAO, q=q, f=f,
                  facets=facets, filter_options=opcoes, offset=offset, pagina=PAGINA, plural=plural,
                  search_hidden={"aba": aba, "f": f})


# --------------------------------------------------------------------------- notas pendentes de transmissão
@router.get("/fiscal/pendentes", response_class=HTMLResponse)
def pendentes(request: Request):
    """NF-e/NFC-e em contingência, na fila, sem retorno ou rejeitadas, com transmissão manual e automática."""
    from ..addons.mooduo_fiscal_br import fila, pendentes as P

    ctx = load_context(request)
    with env_of(ctx) as env:
        linhas = P.listar(env)
        automatico = P.automatico(env)
        alerta = fila.alerta(env)
    return render(request, "fiscal_pendentes.html", ctx, linhas=linhas, automatico=automatico, alerta=alerta,
                  rotulo_doc=ROTULO_DOC, plural=plural)


@router.post("/fiscal/pendentes/transmitir")
async def transmitir_pendentes(request: Request):
    """Transmite as selecionadas (ou todas, sem seleção). Consulta a chave antes de cada envio: sem duplicar."""
    from ..addons.mooduo_fiscal_br import pendentes as P

    form = await request.form()
    ids = None if form.get("todas") else ([x for x in form.getlist("ids") if x] or None)
    ctx = load_context(request)
    with env_of(ctx) as env:
        resultado = P.transmitir(env, ids, origem="manual")
    nivel = "error" if (resultado["rejeitadas"] or resultado["paradas"] or resultado["sem_conexao"]) else "success"
    toast(request, nivel, resultado["mensagem"] + " " + " ".join(resultado["detalhes"][:6]))
    return RedirectResponse("/fiscal/pendentes", status_code=303)


@router.post("/fiscal/pendentes/{rid}/transmitir")
def transmitir_pendente(request: Request, rid: uuid.UUID):
    from ..addons.mooduo_fiscal_br import pendentes as P

    ctx = load_context(request)
    with env_of(ctx) as env:
        resultado = P.transmitir(env, [rid], origem="manual")
    nivel = "error" if (resultado["rejeitadas"] or resultado["paradas"] or resultado["sem_conexao"]) else "success"
    toast(request, nivel, resultado["mensagem"] + " " + " ".join(resultado["detalhes"][:4]))
    return RedirectResponse("/fiscal/pendentes", status_code=303)


@router.post("/fiscal/pendentes/automatico")
async def automatico_pendentes(request: Request):
    """Liga/desliga a transmissão automática desta empresa (ação programada do cron/automações do sistema)."""
    from ..addons.mooduo_fiscal_br import pendentes as P
    from ..addons.mooduo_fiscal_br.emissor.nucleo.erros import ErroFiscal

    form = await request.form()
    ctx = load_context(request)
    try:
        intervalo = int(form.get("intervalo") or 1)
    except ValueError:
        intervalo = 0
    with env_of(ctx) as env:
        try:
            cfg = P.configurar_automatico(env, ativo=form.get("ativo") == "1", intervalo=intervalo,
                                          unidade=str(form.get("unidade") or "horas"))
        except ErroFiscal as exc:
            toast(request, "error", str(exc))
            return RedirectResponse("/fiscal/pendentes", status_code=303)
    if cfg and cfg["ativo"]:
        toast(request, "success",
              f"Transmissão automática ligada para esta empresa: a cada {cfg['intervalo']} "
              f"{cfg['unidade']}. O resultado de cada execução fica nesta tela.")
    else:
        toast(request, "success", "Transmissão automática desligada para esta empresa.")
    return RedirectResponse("/fiscal/pendentes", status_code=303)


# --------------------------------------------------------------------------- NF-e da fatura (conferir e alterar antes de emitir)
def _ajustes_da_sessao(request: Request, rid: uuid.UUID, documento: str) -> dict | None:
    guardado = request.session.pop("nfe_rascunho", None)
    if isinstance(guardado, dict) and guardado.get("movimento") == str(rid) and guardado.get("documento", "nfe") == documento:
        return guardado
    if guardado:
        request.session["nfe_rascunho"] = guardado
    return None


def _documento_pedido(valor) -> str:
    return "nfce" if valor == "nfce" else "nfe"


def _montar_ou_erro(env, rid, documento: str):
    from ..addons.mooduo_fiscal_br import faturamento
    from ..addons.mooduo_fiscal_br.emissor.nucleo.erros import ErroFiscal

    origem = ("fin.movimento", str(rid))
    try:
        serie = faturamento.serie_padrao(env, documento)
        numero, serie = faturamento.numero_da_origem(env, origem, documento, serie)
        return faturamento.montar_nota_da_fatura(env, rid, serie=serie, modelo=65 if documento == "nfce" else 55,
                                                numero=numero), None
    except (ErroFiscal, NotImplementedError) as exc:
        return None, str(getattr(exc, "motivo", None) or exc)


@router.get("/fiscal/fatura/{rid}", response_class=HTMLResponse)
def preparar_fatura(request: Request, rid: uuid.UUID, documento: str = "nfe"):
    """Abre a NF-e ou o cupom desta fatura no Fiscal, preenchido, sem emitir."""
    from ..addons.mooduo_fiscal_br import servico as fiscal
    from ..addons.mooduo_fiscal_br.emissor.nucleo.erros import ErroConfiguracao, ErroFiscal

    documento = _documento_pedido(documento)
    rotulo = ROTULO_DOC[documento]
    ctx = load_context(request)
    aviso = None
    eh_devolucao = False
    quadro_itens = None
    aviso_refnfe = None
    totais = None
    historico = None
    frete = None
    doc_origem = None
    aviso_nfref = None
    with env_of(ctx) as env:
        if not env["fin.movimento"].browse([rid]):
            toast(request, "error", "Fatura não encontrada nesta empresa.")
            return RedirectResponse("/fiscal", status_code=303)
        emitida = env["fiscal.emitido"].search(Filter.and_(
            Filter.eq("origem_modelo", "fin.movimento"), Filter.eq("origem_id", str(rid)),
            Filter.eq("documento", documento), Filter.eq("situacao", "autorizada")), limit=1)
        if emitida:
            return RedirectResponse(f"/fiscal/{emitida.id}", status_code=303)
        producao = fiscal.ambiente_configurado(env) == 1
        mov = env["fin.movimento"].browse([rid])
        eh_devolucao = bool(mov and mov.tipo in ("devolucao_venda", "devolucao_compra"))
        emitente_simples = int(getattr(env.company, "crt", 3) or 3) in (1, 2, 4)
        quadro_itens = None
        if documento == "nfe" and eh_devolucao:
            from ..addons.mooduo_fatura import nfe_devolucao as ND
            from ..addons.mooduo_fatura import origem_manual as OM
            try:
                ND.preparar_rascunho(env, rid)
            except Exception as exc:  # noqa: BLE001
                import logging
                logging.getLogger("mooduo.web.fiscal").warning("rascunho da NF-e de devolucao nao gravado: %s", exc)
            try:
                quadro_itens = ND.quadro_itens_da_devolucao(env, rid)
                quadro_itens = OM.enriquecer_quadro(env, mov, quadro_itens or [])
            except Exception as exc:  # noqa: BLE001
                import logging
                logging.getLogger("mooduo.web.fiscal").warning("quadro da origem nao montado: %s", exc)
            try:
                doc_origem = OM.sugerir_documento_origem(env, mov)
                aviso_nfref = OM.aviso_nfref(doc_origem)
            except Exception as exc:  # noqa: BLE001
                import logging
                logging.getLogger("mooduo.web.fiscal").warning("sugestao de origem nao montada: %s", exc)
        nf, erro = _montar_ou_erro(env, rid, documento)
        if documento == "nfe" and eh_devolucao:
            from ..addons.mooduo_fatura import nfe_devolucao as ND
            import logging
            log = logging.getLogger("mooduo.web.fiscal")
            try:
                aviso_refnfe = ND.aviso_refnfe_ambiente(env, rid, 1 if producao else 2)
            except Exception as exc:  # noqa: BLE001
                log.warning("aviso de chave referenciada nao montado: %s", exc)
            if nf:
                try:
                    totais = ND.totais_da_nota(nf)
                except Exception as exc:  # noqa: BLE001
                    log.warning("totais da NF-e de devolucao nao montados: %s", exc)
            try:
                historico = ND.historico_emissao_devolucao(env, rid)
            except Exception as exc:  # noqa: BLE001
                log.warning("historico de emissao da devolucao nao montado: %s", exc)
            try:
                frete = ND.dados_frete_exibicao(env, rid)
            except Exception as exc:  # noqa: BLE001
                log.warning("frete da devolucao nao montado: %s", exc)
        if documento == "nfce" and nf and not erro:
            try:
                fiscal.credenciais_nfce(env, nf.emitente.endereco.uf, 1 if producao else 2)
            except (ErroConfiguracao, ErroFiscal) as exc:
                aviso = str(getattr(exc, "motivo", None) or exc)
    ajustes = _ajustes_da_sessao(request, rid, documento)
    return render(request, "fiscal_preparar.html", ctx, nf=nf, erro=erro, aviso=aviso, ajustes=ajustes,
                  producao=producao, mov_id=rid, documento=documento, rotulo=rotulo,
                  eh_devolucao=eh_devolucao, emitente_simples=emitente_simples, quadro_itens=quadro_itens,
                  aviso_refnfe=aviso_refnfe, totais=totais, historico=historico, frete=frete,
                  doc_origem=doc_origem, aviso_nfref=aviso_nfref)



def _payload_origem(form) -> dict:
    campos = (
        "origem_cfop", "origem_cst", "origem_qtd", "origem_icms_base", "origem_icms_aliquota",
        "origem_icms_st_base", "origem_icms_st_aliquota", "origem_mva", "origem_ipi_aliquota",
        "origem_pis_cst", "origem_pis_aliquota", "origem_cofins_cst", "origem_cofins_aliquota",
         "origem_mod_bc", "origem_icms_reducao", "origem_cst_st", "origem_mod_bc_st", "origem_pred_bc_st", "origem_ipi_cst", "origem_ipi_cenq", "origem_ipi_base", "origem_ibs_cbs_cst", "origem_ibs_cbs_classe", "origem_ibs_uf_aliquota", "origem_ibs_mun_aliquota", "origem_cbs_aliquota", "origem_cbs_diferimento",
        "cfop", "ncm", "descricao",
    )
    ids = form.getlist("linha_id")
    listas = {c: form.getlist(c) for c in campos}
    itens = []
    for i, lid in enumerate(ids):
        item = {"linha_id": str(lid)}
        for c in campos:
            vals = listas[c]
            if i < len(vals):
                item[c] = vals[i]
        itens.append(item)
    return {
        "documento": {
            "chave_referenciada": str(form.get("origem_chave") or ""),
            "origem_modelo": str(form.get("origem_modelo") or ""),
            "origem_serie": str(form.get("origem_serie") or ""),
            "origem_numero": str(form.get("origem_numero") or ""),
            "origem_emissao": str(form.get("origem_emissao") or ""),
            "origem_cnpj": str(form.get("origem_cnpj") or ""),
            "origem_uf": str(form.get("origem_uf") or ""),
        },
        "itens": itens,
    }


@router.post("/fiscal/fatura/{rid}/origem")
async def salvar_origem_devolucao(request: Request, rid: uuid.UUID):
    """Grava a origem informada na tela, recalcula os tributos e o infCpl, sem enviar à SEFAZ."""
    from ..addons.mooduo_fatura import origem_manual as OM
    from ..addons.mooduo_fatura import nfe_devolucao as ND

    form = await request.form()
    ctx = load_context(request)
    with env_of(ctx) as env:
        mov = env["fin.movimento"].browse([rid])
        if not mov or mov.tipo not in ("devolucao_venda", "devolucao_compra"):
            toast(request, "error", "Abra uma devolução para informar a origem.")
            return RedirectResponse("/fiscal", status_code=303)
        try:
            OM.aplicar_origem_manual(env, rid, _payload_origem(form))
        except Exception as exc:  # noqa: BLE001
            toast(request, "error", str(exc))
            return RedirectResponse(f"/fiscal/fatura/{rid}", status_code=303)
        info = str(form.get("informacao") or "").strip()
        if info:
            env["fin.movimento"].browse([rid]).write({"informacao_complementar": info})
        try:
            ND.preparar_rascunho(env, rid)
        except Exception as exc:  # noqa: BLE001
            import logging
            logging.getLogger("mooduo.web.fiscal").warning("rascunho apos origem manual: %s", exc)
            toast(request, "warning", "Origem gravada e tributos recalculados. O rascunho da NF-e ainda não pôde ser gerado: "
                  f"{exc}")
            return RedirectResponse(f"/fiscal/fatura/{rid}", status_code=303)
    toast(request, "ok", "Origem gravada e tributos recalculados.")
    return RedirectResponse(f"/fiscal/fatura/{rid}", status_code=303)


@router.post("/fiscal/fatura/{rid}/emitir")
async def emitir_da_fatura(request: Request, rid: uuid.UUID):
    """Autoriza a NF-e/NFC-e conferida nesta tela. A rejeição fica gravada (o erro é capturado na transação)."""
    from ..addons.mooduo_fiscal_br import faturamento
    from ..addons.mooduo_fiscal_br import servico as fiscal
    from ..addons.mooduo_fiscal_br.emissor.nucleo.erros import ErroFiscal
    from ..addons.mooduo_dfe.sefaz.certificado import ErroCertificado

    form = await request.form()
    documento = _documento_pedido(form.get("documento"))
    rotulo = ROTULO_DOC[documento]
    campos_tributo = ("icms_cst", "icms_orig", "icms_aliq", "pis_cst", "pis_aliq", "cofins_cst", "cofins_aliq",
                      "ibs_cst", "ibs_classe")
    tributos = {c: form.getlist(c) for c in campos_tributo}
    ajustes = {"movimento": str(rid), "documento": documento, "natureza": str(form.get("natureza") or ""),
               "informacao": str(form.get("informacao") or ""),
               "itens": [dict({"descricao": str(d), "cfop": str(c)},
                              **{k: str(v[i]) if i < len(v) else "" for k, v in tributos.items()})
                         for i, (d, c) in enumerate(zip(form.getlist("descricao"), form.getlist("cfop")))]}
    ctx = load_context(request)
    # persiste a origem informada na tela antes de qualquer tentativa de autorização
    with env_of(ctx) as env:
        mov = env["fin.movimento"].browse([rid])
        if mov and mov.tipo in ("devolucao_venda", "devolucao_compra") and form.getlist("linha_id"):
            from ..addons.mooduo_fatura import origem_manual as OM
            try:
                OM.aplicar_origem_manual(env, rid, _payload_origem(form))
            except Exception as exc:  # noqa: BLE001
                import logging
                logging.getLogger("mooduo.web.fiscal").warning("origem manual no emitir: %s", exc)
    resultado = erro = None
    qs = "" if documento == "nfe" else "?documento=nfce"
    with env_of(ctx) as env:
        if not env["fin.movimento"].browse([rid]):
            erro = "Fatura não encontrada nesta empresa."
        else:
            try:
                producao = fiscal.ambiente_configurado(env) == 1
                resultado = faturamento.emitir_fatura(env, rid, permitir_producao=producao, ajustes=ajustes,
                                                     documento=documento)
            except (ErroFiscal, ErroCertificado, NotImplementedError) as exc:
                codigo = getattr(exc, "cstat", None)
                erro = (f"{rotulo} não emitida{f' (rejeição {codigo})' if codigo else ''}: "
                        f"{getattr(exc, 'motivo', None) or exc}")
    if erro:
        request.session["nfe_rascunho"] = ajustes
        toast(request, "error", erro)
        return RedirectResponse(f"/fiscal/fatura/{rid}{qs}", status_code=303)
    with env_of(ctx) as env:
        doc = env["fiscal.emitido"].search(Filter.eq("chave", resultado.chave), limit=1)
        destino = f"/fiscal/{doc.id}" if doc else "/fiscal"
    toast(request, "success", f"{rotulo} autorizada ({resultado.protocolo})." if resultado.situacao == "autorizada"
          else f"{rotulo} {resultado.situacao}.")
    return RedirectResponse(destino, status_code=303)


# --------------------------------------------------------------------------- ficha do documento
class _Pecas:
    """O que as peças ``_dfe_parts.html`` esperam em ``R.extra``."""

    def __init__(self, extra: dict):
        self.extra = extra


def _historico(doc: dict, tentativas: list[dict], eventos: list[dict]) -> list[dict]:
    h = []
    if doc.get("criado_em"):
        h.append({"title": "Documento criado", "when": doc["criado_em"], "action": "criado", "changes": []})
    for t in tentativas:
        h.append({"title": f"Comunicação: {t['etapa']}", "when": t["momento"], "action": "alterado", "changes": [],
                  "texto": " · ".join(str(x) for x in (t.get("cstat"), t.get("motivo")) if x)})
    for e in eventos:
        h.append({"title": f"Evento {e['tp_evento']}", "when": e["momento"], "action": "alterado", "changes": [],
                  "texto": " · ".join(str(x) for x in (e.get("cstat"), e.get("motivo")) if x)})
    return sorted(h, key=lambda m: m["when"].timestamp() if m["when"] else 0, reverse=True)


@router.get("/fiscal/{rid}", response_class=HTMLResponse)
def ficha(request: Request, rid: uuid.UUID):
    ctx = load_context(request)
    with env_of(ctx) as env:
        rec = env["fiscal.emitido"].browse([rid])
        if not rec:
            toast(request, "error", "Documento não encontrado nesta empresa.")
            return RedirectResponse("/fiscal", status_code=303)
        d = dict(rec._records[0])
        tentativas = [dict(t._records[0]) for t in env["fiscal.tentativa"].search(Filter.eq("chave", d["chave"]), limit=50)]
        eventos = [dict(e._records[0]) for e in env["fiscal.evento"].search(Filter.eq("chave", d["chave"]), limit=50)]
        pode_cancelar = False
        if d["documento"] == "nfse_nacional" and d["situacao"] == "autorizada":
            from .fiscal_nfse_web import pode_cancelar_nfse

            pode_cancelar = pode_cancelar_nfse(env)
        ids = [r[0] for r in env.conn.execute(
            "SELECT id FROM fiscal_emitido WHERE company_id = ANY(%s) "
            "ORDER BY criado_em DESC NULLS LAST LIMIT 1000", (list(env.company_ids),)).fetchall()]
    xml = d.get("xml_autorizado") or d.get("xml_assinado") or ""
    dados = leitura.ler(xml) if (xml and d["documento"] in ("nfe", "nfce")) else {}
    d["xml_kb"] = max(1, len(xml.encode("utf-8")) // 1024) if xml else 0
    d["servico"] = "nfe"
    d["data_documento"] = dados.get("emissao") if isinstance(dados, dict) else None
    cstat = d.get("cstat")
    situacao = ROTULO_SIT.get(d["situacao"], d["situacao"])
    i = ids.index(rid) if rid in ids else None
    nav = ({"index": i + 1, "total": len(ids), "prev": ids[i - 1], "next": ids[(i + 1) % len(ids)]} if i is not None else None)
    # Autorizada/cancelada imprime do XML autorizado; em contingência, do XML assinado (o DANFE já foi
    # entregue ao cliente e precisa poder ser reimpresso da tela da nota, com o aviso de contingência).
    danfe_ok = (d["documento"] in impressao.EMITIDOS_IMPRIMIVEIS
                and ((d["situacao"] in ("autorizada", "cancelada") and bool(d.get("xml_autorizado")))
                     or (d["situacao"] == "contingencia" and bool(d.get("xml_assinado")))))
    # Formatos do DANFE (PR #410): completo + simplificado/resumido, varejo, etiqueta e informe, na NF-e e na NFC-e.
    formatos_danfe = impressao.formatos_disponiveis(d["documento"], xml, d["situacao"]) if danfe_ok else []
    etapas = [("rascunho", "Rascunho"), ("assinada", "Assinada"), ("autorizada", "Autorizada")]
    etapa = d["situacao"] if d["situacao"] in ("assinada", "autorizada") else ("assinada" if d["situacao"] == "rejeitada" else "rascunho")
    pecas = _Pecas({"d": d, "dados": dados, "empresa_cnpj": "", "tipos_manifestacao": {}})
    d["rotulo_pdf"] = impressao.rotulo(d["documento"])
    return render(request, "fiscal_form.html", ctx, d=d, dados=dados, pecas=pecas, situacao=situacao,
                  tom=TOM_SITUACAO.get(d["situacao"], ""), rotulo_doc=ROTULO_DOC, tentativas=tentativas, eventos=eventos,
                  log=_historico(d, tentativas, eventos), nav=nav, danfe_ok=danfe_ok, etapas=etapas, etapa=etapa,
                  cstat=cstat, xml=xml, pode_cancelar_nfse=pode_cancelar, formatos_danfe=formatos_danfe)


@router.get("/fiscal/{rid}/danfe")
def danfe(request: Request, rid: uuid.UUID, baixar: int = 0, formato: str = "completo"):
    """Documento auxiliar para imprimir: ``formato=completo`` (padrão) ou, na NF-e/NFC-e, ``simplificado``
    (resumido), ``varejo``, ``etiqueta`` e ``informe`` (formatos do PR #410, a partir do XML da nota)."""
    formato = (formato or "completo").strip().lower()
    if formato == "resumido":
        formato = "simplificado"
    ctx = load_context(request)
    with env_of(ctx) as env:
        rec = env["fiscal.emitido"].browse([rid])
        d = dict(rec._records[0]) if rec else None
        xml = (d or {}).get("xml_autorizado") or (
            (d or {}).get("xml_assinado") if (d or {}).get("situacao") == "contingencia" else None)
        if not d or d["documento"] not in impressao.EMITIDOS_IMPRIMIVEIS or not xml:
            return Response("Só o documento fiscal autorizado (ou em contingência) tem documento auxiliar "
                            "para imprimir.", status_code=404, media_type="text/plain; charset=utf-8")
        if formato != "completo" and (d["documento"] not in ("nfe", "nfce")
                                      or formato not in impressao.FORMATOS_DANFE):
            return Response(f"Formato de impressão desconhecido: {formato}. Use completo, "
                            + ", ".join(impressao.FORMATOS_DANFE) + ".", status_code=404,
                            media_type="text/plain; charset=utf-8")
        rotulo = impressao.rotulo(d["documento"]) if formato == "completo" else impressao.FORMATOS_DANFE[formato]
        try:
            estado = d["situacao"]
            kwargs = {"situacao": estado} if estado in ("cancelada", "contingencia") else {}
            if formato != "completo" and formato not in dict(impressao.formatos_disponiveis(d["documento"], xml, estado)):
                return Response("Formato indisponível para o documento e a operação informados.", status_code=422,
                                media_type="text/plain; charset=utf-8")
            pdf = (impressao.gerar(d["documento"], xml, env, **kwargs) if formato == "completo"
                   else impressao.gerar_formato(xml, formato, env, **kwargs))
        except impressao.ErroImpressao as erro:
            return Response(f"Não foi possível gerar o {rotulo}: {erro}", status_code=422,
                            media_type="text/plain; charset=utf-8")
    modo = "attachment" if baixar else "inline"
    tipo = d["documento"]
    return Response(pdf, media_type="application/pdf",
                    headers={"Content-Disposition":
                             f'{modo}; filename="{impressao.nome_arquivo(tipo, d["chave"], formato)}"',
                             "Cache-Control": "private, no-store"})


@router.get("/fiscal/{rid}/xml")
def xml(request: Request, rid: uuid.UUID):
    ctx = load_context(request)
    with env_of(ctx) as env:
        rec = env["fiscal.emitido"].browse([rid])
        d = dict(rec._records[0]) if rec else None
    conteudo = (d or {}).get("xml_autorizado") or (d or {}).get("xml_assinado")
    if not conteudo:
        return Response("Documento sem XML.", status_code=404, media_type="text/plain; charset=utf-8")
    return Response(conteudo, media_type="application/xml",
                    headers={"Content-Disposition": f'attachment; filename="{d["chave"]}.xml"'})
