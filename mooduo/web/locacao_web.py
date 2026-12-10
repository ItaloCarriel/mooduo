"""App Locação (fase 1): contratos, retirada e devolução, disponibilidade, fotos e os cadastros de bens, cláusulas e modelos.

Os cadastros e o contrato usam as telas genéricas (``records``: lista com busca, Novo, arquivar) com as views de
``mooduo_locacao``. Retirada, devolução, disponibilidade e fotos são telas próprias. Só existe com o módulo instalado e
ligado para a empresa (``ROTAS_SOB_DEMANDA`` e a guarda de módulo do app). Quem não enxerga o cliente não enxerga o
contrato: a regra está no ORM (``mooduo_locacao.models``), não aqui.
"""

from __future__ import annotations

import datetime as dt
import unicodedata
import uuid
from urllib.parse import quote, urlencode

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from .. import clock
from ..addons.mooduo_estoque.servico import EstoqueErro
from ..addons.mooduo_locacao import contrato_relatorio as CR
from ..addons.mooduo_locacao import modelos_prontos as MP
from ..addons.mooduo_locacao import servico as LS
from ..addons.mooduo_locacao.models import ESTADOS_CONTRATO, ESTADOS_ITEM, PERIODICIDADES, TIPOS_BEM, preco_do_bem
from ..orm import AccessError, Filter
from ..views import ViewError
from .app import env_of, friendly_error, load_context, render, toast
from .records import CONFIG, _aux, bulk_archive, form_create, form_new, form_open, form_save, list_page

router = APIRouter()
ERROS_DE_NEGOCIO = (LS.LocacaoErro, EstoqueErro, ViewError)
TIPOS_FOTO_TXT = [("retirada", "Retirada"), ("devolucao", "Devolução")]


def _mensagem(exc: Exception) -> str:
    return str(exc) if isinstance(exc, ERROS_DE_NEGOCIO) else friendly_error(exc)


def _data(texto: str) -> dt.date | None:
    s = (texto or "").strip()
    if not s:
        return None
    try:
        return dt.date.fromisoformat(s)
    except ValueError:
        raise LS.LocacaoErro("Data inválida. Use o calendário ou o formato dia/mês/ano.") from None


def _hora(valor, env) -> str:
    return clock.local(valor, env).strftime("%d/%m/%Y %H:%M") if valor else ""


# --------------------------------------------------------------------------- telas genéricas (cadastros e contrato)
def botoes_contrato(rec) -> list[dict]:
    if not rec or not rec.id:
        return []
    base = f"/locacao/contratos/{rec.id}"
    from importlib.util import find_spec

    out = [{"url": base + "/imprimir", "label": "Imprimir contrato", "method": "get", "primary": True}]
    assinatura_cliente = find_spec("mooduo.web.locacao_assinatura_web") is not None
    if rec.estado == "rascunho":
        if assinatura_cliente:
            out.append({"url": base + "/preparar-assinatura", "label": "Preparar assinatura do cliente",
                        "confirm": "Será criado um link; nenhuma mensagem será enviada automaticamente.",
                        "confirm_title": "Preparar assinatura?"})
        out.append({"url": base + "/assinar", "label": "Registrar assinatura em papel",
                    "confirm": "Confirme apenas se o cliente já assinou em papel. O relatório será preservado "
                               "e os bens ficam reservados para as datas do contrato.",
                    "confirm_title": "Registrar o contrato assinado?"})
    if assinatura_cliente and (rec.estado == "rascunho" or rec.assinado_em):
        out.append({"url": base + "/assinatura-cliente", "label": "Assinatura do cliente", "method": "get"})
    if rec.estado in ("assinado", "em_andamento"):
        out.append({"url": base + "/itens", "label": "Retiradas e devoluções", "method": "get", "primary": True})
    if rec.estado in ("rascunho", "assinado"):
        out.append({"url": base + "/cancelar", "label": "Cancelar",
                    "confirm": "O contrato é cancelado e os bens voltam a ficar livres nas datas.",
                    "confirm_title": "Cancelar o contrato?"})
    return out


def _cfg(base, title, one, plural, new_label, *, female=False, empty_text="", **extra):
    cfg = _aux(base, title, one, plural, new_label, empty_text=empty_text, female=female)
    cfg["app"] = "locacao"
    cfg["archive_one"] = f"some das buscas; os contratos que já usam este {one} continuam iguais."
    cfg["archive_many"] = "Os registros selecionados somem das buscas; os contratos que já usam continuam iguais."
    cfg.update(extra)
    return cfg


CONFIG.update({
    "loc.bem": _cfg("/locacao/bens", "Bens locáveis", "bem", "bens", "Cadastrar bem",
                    empty_text="Cadastre cada unidade com o número de série ou a placa. O produto vem do catálogo."),
    "loc.secao": _cfg("/locacao/secoes", "Seções de cláusulas", "seção", "seções", "Nova seção", female=True,
                      empty_text="Objeto, pagamento, responsabilidades… Cada seção leva as cláusulas dela."),
    "loc.clausula": _cfg("/locacao/clausulas", "Cláusulas", "cláusula", "cláusulas", "Nova cláusula", female=True,
                         empty_text="Use {cliente}, {bem}, {inicio}, {fim} e {numero} no texto: o contrato preenche."),
    "loc.preco": _cfg("/locacao/precos", "Tabela de preços", "preço", "preços", "Novo preço",
                      empty_text="Valor do bem, ou do tipo de bem, por periodicidade. Ao escolher o bem no contrato, o valor vem daqui."),
    "loc.modelo": _cfg("/locacao/modelos", "Modelos de contrato", "modelo", "modelos", "Novo modelo",
                       empty_text="Crie ou ajuste o contrato no editor de relatório XML."),
    "loc.contrato": _cfg("/locacao/contratos", "Contratos de locação", "contrato", "contratos", "Novo contrato",
                         no_archive=True, flow_buttons=botoes_contrato,
                         empty_text="Escolha o cliente, o modelo, o período e os bens. Ao assinar, as cláusulas são copiadas."),
})


def _rotas_de(model: str, base: str, *, com_tela_propria: bool = False) -> None:
    """As mesmas rotas de cadastro do ``records`` (lista, novo, criar, abrir, salvar, arquivar), neste roteador.
    ``com_tela_propria``: a lista e a ficha (GET) têm tela própria, registrada depois por quem chama."""

    async def lista(request: Request, q: str = "", f: list[str] = Query(default=[]), g: str = "",
                    view: str | None = None, offset: int = 0):
        return list_page(request, model, q, f, g, view, offset)

    async def novo(request: Request):
        return form_new(request, model)

    async def criar(request: Request):
        return await form_create(request, model)

    async def arquivar_lote(request: Request):
        form = await request.form()
        return bulk_archive(request, model, form.getlist("ids"), form.get("back") or base)

    async def abrir(request: Request, rid: uuid.UUID):
        return form_open(request, model, rid)

    async def salvar(request: Request, rid: uuid.UUID):
        return await form_save(request, model, rid)

    async def arquivar(request: Request, rid: uuid.UUID):
        return bulk_archive(request, model, [str(rid)], base)

    if not com_tela_propria:
        router.add_api_route(base, lista, methods=["GET"], response_class=HTMLResponse)
        router.add_api_route(base + "/{rid:uuid}", abrir, methods=["GET"], response_class=HTMLResponse)
        router.add_api_route(base + "/novo", novo, methods=["GET"], response_class=HTMLResponse)
        router.add_api_route(base, criar, methods=["POST"])
    router.add_api_route(base + "/arquivar", arquivar_lote, methods=["POST"])
    router.add_api_route(base + "/{rid:uuid}", salvar, methods=["POST"])
    router.add_api_route(base + "/{rid:uuid}/arquivar", arquivar, methods=["POST"])


for _modelo in ("loc.bem", "loc.secao", "loc.clausula", "loc.preco", "loc.contrato"):
    _rotas_de(_modelo, CONFIG[_modelo]["base"])
_rotas_de("loc.modelo", CONFIG["loc.modelo"]["base"], com_tela_propria=True)


@router.get("/locacao/bens/{bem_id:uuid}/preenchimento")
def preenchimento_bem(request: Request, bem_id: uuid.UUID, periodicidade: str | None = None):
    """Sugestão para a linha ainda não gravada; sem criar reservas ou alterar valores."""
    ctx = load_context(request)
    if periodicidade and periodicidade not in dict(PERIODICIDADES):
        raise HTTPException(422, "Periodicidade inválida.")
    with env_of(ctx) as env:
        try:
            env.acesso.exigir("loc.contrato", "read")
            bem = env["loc.bem"].search(Filter.and_(Filter.eq("id", bem_id), Filter.eq("ativo", True),
                                                    Filter.eq("company_id", env.company_id)))
            if not bem:
                raise HTTPException(404, "Bem não encontrado nesta empresa.")
            preco = preco_do_bem(env, bem.id, periodicidade, somente_visiveis=True)
        except AccessError:
            raise HTTPException(403, "Sem acesso aos dados da locação.") from None
    return {"quantidade": 1, "valor_unitario": str(preco[0]) if preco else None,
            "periodicidade": preco[1] if preco else None}


# --------------------------------------------------------------------------- modelos de contrato: lista e detalhe lado a lado
EXEMPLO_PREVIA = {"cliente": "Nome do cliente", "bem": "Impressora (número de série)", "inicio": "01/01/2027",
                  "fim": "31/12/2027", "numero": "LOC-000001"}


def _detalhe_modelo(env, modelo) -> dict:
    """Seções na ordem do modelo, com as cláusulas de cada uma, e a prévia do texto (com dados de exemplo)."""
    secoes = []
    for ms in env["loc.modelo_secao"].search(Filter.eq("modelo_id", modelo.id), order="ordem, id"):
        secao = env["loc.secao"].browse([ms.secao_id])
        clausulas = []
        for sc in env["loc.secao_clausula"].search(Filter.eq("secao_id", secao.id), order="ordem, id"):
            cl = env["loc.clausula"].browse([sc.clausula_id])
            clausulas.append({"titulo": cl.titulo, "ativo": cl.ativo})
        secoes.append({"nome": secao.nome, "ativo": secao.ativo, "clausulas": clausulas})
    previa: list[dict] = []
    for nome_secao, titulo, texto in LS.clausulas_do_modelo(env, modelo.id):
        if not previa or previa[-1]["nome"] != nome_secao:
            previa.append({"nome": nome_secao, "clausulas": []})
        previa[-1]["clausulas"].append({"titulo": titulo, "texto": LS.renderizar(texto, EXEMPLO_PREVIA)})
    return {"id": str(modelo.id), "nome": modelo.nome, "observacao": modelo.observacao or "", "ativo": modelo.ativo,
            "secoes": secoes, "previa": previa, "usa_xml": bool(modelo.xml_relatorio),
            "previa_xml": CR.previa(env, CR.xml_de_modelo(env, modelo))}


def _tela_modelos(request: Request, rid: uuid.UUID | None, q: str):
    """Lista de modelos à esquerda e o modelo escolhido à direita. Abrir a tela garante os modelos prontos da empresa."""
    ctx = load_context(request)
    with env_of(ctx) as env:
        try:
            with env.conn.transaction():
                CR.garantir_padrao_xml(env)
        except AccessError:
            pass
        try:
            MP.garantir_modelos(env)
        except AccessError:                    # sem permissão de criar seções ou cláusulas: a tela mostra o que há
            pass
        termo = q.strip().lower()
        todos = list(env["loc.modelo"].search(Filter.TRUE, order="nome", limit=500))
        visiveis = [m for m in todos if not termo or termo in (m.nome or "").lower()]
        alvo = None
        if rid is not None:
            alvo = env["loc.modelo"].browse([rid])
            if not alvo:
                toast(request, "error", "Modelo não encontrado nesta empresa.")
                return RedirectResponse("/locacao/modelos", status_code=303)
        elif visiveis:
            alvo = visiveis[0]
        lista = [{"id": str(m.id), "nome": m.nome, "ativo": m.ativo,
                  "usa_xml": bool(m.xml_relatorio),
                  "n_secoes": env["loc.modelo_secao"].search_count(Filter.eq("modelo_id", m.id))}
                 for m in visiveis]
        detalhe = _detalhe_modelo(env, alvo) if alvo else None
    return render(request, "locacao_modelos.html", ctx, lista=lista, sel_id=str(alvo.id) if alvo else "",
                  d=detalhe, q=q.strip())


@router.get("/locacao/modelos", response_class=HTMLResponse)
def modelos_lista(request: Request, q: str = ""):
    return _tela_modelos(request, None, q)


@router.get("/locacao/modelos/{rid:uuid}", response_class=HTMLResponse)
def modelos_abrir(request: Request, rid: uuid.UUID):
    return _tela_modelos(request, rid, "")


async def _editar_modelo_xml(request: Request, rid: uuid.UUID | None):
    ctx = load_context(request)
    form = await request.form() if request.method == "POST" else None
    action = f"/locacao/modelos/{rid}/editar" if rid else "/locacao/modelos/novo"
    erro = previa = None
    with env_of(ctx) as env:
        cls = env["loc.modelo"]
        if not env.acesso.pode("loc.modelo", "write" if rid else "create"):
            raise HTTPException(403, "Você não tem permissão para editar o relatório.")
        modelo = cls.browse([rid]) if rid else None
        if rid and (not modelo or modelo.company_id != env.company_id):
            raise HTTPException(404, "Modelo não encontrado na empresa ativa.")
        if form is None:
            nome = modelo.nome if modelo else ""
            observacao = (modelo.observacao or "") if modelo else ""
            ativo = bool(modelo.ativo) if modelo else True
            arch = CR.xml_de_modelo(env, modelo)
        else:
            nome = str(form.get("nome") or "").strip()
            observacao = str(form.get("observacao") or "").strip()
            ativo = form.get("ativo") == "1"
            arch = str(form.get("arch") or "").strip()
            try:
                CR.validar(arch)
                if form.get("acao") == "validar":
                    previa = CR.previa(env, arch)
                elif form.get("acao") == "salvar":
                    if not nome or len(nome) > 160:
                        raise ViewError("Informe um nome de até 160 caracteres para o modelo.")
                    vals = {"nome": nome, "observacao": observacao, "ativo": ativo, "xml_relatorio": arch}
                    with env.conn.transaction():
                        if modelo:
                            modelo.write(vals)
                        else:
                            modelo = cls.create(vals)
                    toast(request, "success", "Relatório do contrato salvo.")
                    return RedirectResponse(f"/locacao/modelos/{modelo.id}", status_code=303)
                else:
                    raise ViewError("Escolha salvar ou validar o XML.")
            except (ViewError, ValueError, AccessError) as exc:
                erro = str(exc) if isinstance(exc, ViewError) else friendly_error(exc)
    resp = render(request, "locacao_modelo_xml.html", ctx, action=action, nome=nome, observacao=observacao,
                  ativo=ativo, arch=arch, campos=sorted(CR.CAMPOS), linha=sorted(CR.LINHA), erro=erro, previa=previa)
    if erro:
        resp.status_code = 422
    return resp


@router.api_route("/locacao/modelos/novo", methods=["GET", "POST"], response_class=HTMLResponse)
async def modelos_novo(request: Request):
    return await _editar_modelo_xml(request, None)


@router.post("/locacao/modelos")
async def modelos_criar(request: Request):
    return await _editar_modelo_xml(request, None)


@router.api_route("/locacao/modelos/{rid:uuid}/editar", methods=["GET", "POST"], response_class=HTMLResponse)
async def modelos_editar(request: Request, rid: uuid.UUID):
    return await _editar_modelo_xml(request, rid)


def _documento_para_impressao(env, contrato):
    """Anexa a evidência pública mínima à impressão, sem reescrever o documento assinado."""
    from html import escape
    from importlib.util import find_spec

    doc = CR.documento(env, contrato)
    if not contrato.assinado_em or find_spec("mooduo.addons.mooduo_locacao.assinatura_contrato") is None:
        return doc
    from ..addons.mooduo_locacao.assinatura_contrato import prova_atual

    try:
        with env.conn.transaction():
            prova = prova_atual(env, contrato.id)
    except (AccessError, ValueError):
        return doc
    if not prova or not prova.get("assinado_em") or not prova.get("prova_hash"):
        return doc
    nome = escape(str(prova.get("nome") or "Cliente"))
    quando = escape(_hora(prova["assinado_em"], env))
    codigo = escape(str(prova["prova_hash"]))
    html = f'<section class="r-sheet"><h3>Assinatura do cliente</h3><p>{nome} · {quando}</p><p>Prova SHA-256: {codigo}</p></section>'
    return {**doc, "html": doc["html"] + html}


@router.get("/locacao/contratos/{rid:uuid}/imprimir", response_class=HTMLResponse)
def contrato_imprimir(request: Request, rid: uuid.UUID):
    ctx = load_context(request)
    with env_of(ctx) as env:
        contrato = env["loc.contrato"].browse([rid])
        if not contrato:
            raise HTTPException(404, "Contrato não encontrado nesta empresa.")
        doc = _documento_para_impressao(env, contrato)
        nome = contrato.display_name
    return render(request, "relatorio_pagina.html", ctx, titulo=doc["titulo"], nome=nome,
                  rotulo="Contratos de locação", base="/locacao/contratos", corpo=doc["html"],
                  css_pagina=doc["css"], pdf=f"/locacao/contratos/{rid}/pdf")


@router.get("/locacao/contratos/{rid:uuid}/pdf")
def contrato_pdf(request: Request, rid: uuid.UUID):
    from ..addons.mooduo_settings.relatorio import pdf_de_conteudo

    ctx = load_context(request)
    with env_of(ctx) as env:
        contrato = env["loc.contrato"].browse([rid])
        if not contrato:
            raise HTTPException(404, "Contrato não encontrado nesta empresa.")
        doc = _documento_para_impressao(env, contrato)
        nome = f"{contrato.display_name}.pdf"
    dados = pdf_de_conteudo(doc, nome)
    return Response(dados, media_type="application/pdf",
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(nome)}",
                             "Cache-Control": "private, no-store"})


# --------------------------------------------------------------------------- contrato: assinar, cancelar, itens
def _contrato_ou_none(env, rid):
    c = env["loc.contrato"].browse([rid])
    return c if c else None


@router.post("/locacao/contratos/{rid}/assinar")
def assinar(request: Request, rid: uuid.UUID):
    ctx = load_context(request)
    try:
        with env_of(ctx) as env:
            c = _contrato_ou_none(env, rid)
            if c is None:
                raise LS.LocacaoErro("Contrato não encontrado nesta empresa.")
            LS.assinar(env, c)
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", _mensagem(exc))
        return RedirectResponse(f"/locacao/contratos/{rid}", status_code=303)
    toast(request, "success", "Assinatura em papel registrada: relatório preservado e bens reservados.")
    return RedirectResponse(f"/locacao/contratos/{rid}", status_code=303)


@router.post("/locacao/contratos/{rid}/cancelar")
def cancelar(request: Request, rid: uuid.UUID):
    ctx = load_context(request)
    try:
        with env_of(ctx) as env:
            c = _contrato_ou_none(env, rid)
            if c is None:
                raise LS.LocacaoErro("Contrato não encontrado nesta empresa.")
            LS.cancelar(env, c)
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", _mensagem(exc))
        return RedirectResponse(f"/locacao/contratos/{rid}", status_code=303)
    toast(request, "success", "Contrato cancelado. Os bens voltaram a ficar livres.")
    return RedirectResponse(f"/locacao/contratos/{rid}", status_code=303)


def _linha_item(env, it, contrato_estado: str) -> dict:
    bem = env["loc.bem"].browse([it.bem_id])
    fotos = list(env["loc.foto"].search(Filter.eq("item_id", it.id)))
    return {
        "id": str(it.id), "bem": LS.bem_txt(env, bem) if bem else "—", "tipo": dict(TIPOS_BEM).get(bem.tipo, "") if bem else "",
        "periodo": f"{LS.data_txt(it.inicio)} a {LS.data_txt(it.fim)}", "estado": dict(ESTADOS_ITEM).get(it.estado, it.estado),
        "retirado_em": _hora(it.retirada_em, env), "devolvido_em": _hora(it.devolucao_em, env),
        "leitura": (f"{it.leitura_inicial} → {it.leitura_final}" if it.leitura_final is not None else
                    (str(it.leitura_inicial) if it.leitura_inicial is not None else "")),
        "pode_retirar": it.estado == "pendente" and contrato_estado in ("assinado", "em_andamento"),
        "pode_devolver": it.estado == "retirado",
        "fotos": [{"id": str(f.id), "tipo": dict(TIPOS_FOTO_TXT).get(f.tipo, f.tipo)} for f in fotos],
    }


@router.get("/locacao/contratos/{rid}/itens", response_class=HTMLResponse)
def itens(request: Request, rid: uuid.UUID):
    ctx = load_context(request)
    with env_of(ctx) as env:
        c = _contrato_ou_none(env, rid)
        if c is None:
            toast(request, "error", "Contrato não encontrado nesta empresa.")
            return RedirectResponse("/locacao/contratos", status_code=303)
        cliente = env["core.parceiro"].browse([c.cliente_id])
        linhas = [_linha_item(env, it, c.estado) for it in LS.itens_do_contrato(env, c)]
        d = {"id": str(c.id), "numero": LS.numero_txt(c.numero), "cliente": cliente.nome if cliente else "",
             "estado": dict(ESTADOS_CONTRATO).get(c.estado, c.estado), "periodo": f"{LS.data_txt(c.inicio)} a {LS.data_txt(c.fim)}",
             "assinado": c.estado in ("assinado", "em_andamento", "encerrado")}
    return render(request, "locacao_itens.html", ctx, c=d, linhas=linhas)


# --------------------------------------------------------------------------- retirada e devolução
async def _entradas(request: Request):
    form = await request.form()
    fotos = []
    for f in form.getlist("fotos"):
        if hasattr(f, "read") and getattr(f, "filename", None):
            fotos.append((f.filename, await f.read()))
    return form.get("leitura") or "", form.getlist("ck"), fotos


def _tela(env, iid: uuid.UUID, modo: str, *, erro: str | None = None, leitura_txt: str = "", marcados=()) -> dict | None:
    it = env["loc.contrato_item"].browse([iid])
    if not it:
        return None
    c = env["loc.contrato"].browse([it.contrato_id])
    bem = env["loc.bem"].browse([it.bem_id])
    cliente = env["core.parceiro"].browse([c.cliente_id])
    retirada = modo == "retirada"
    impressora = bem.tipo == "impressora"
    feitos = {int(m) for m in marcados if str(m).isdigit()}
    if retirada:
        hint = (f"Última leitura registrada no bem: {bem.medidor}. A leitura não pode ser menor que ela."
                if bem.medidor is not None else "Primeira leitura do medidor deste bem.")
    else:
        hint = f"Leitura da retirada: {it.leitura_inicial}. A devolução não pode ser menor que ela."
    return {
        "modo": modo, "titulo": "Retirada do bem" if retirada else "Devolução do bem",
        "voltar": f"/locacao/contratos/{c.id}/itens", "action": f"/locacao/itens/{iid}/{'retirar' if retirada else 'devolver'}",
        "bem": LS.bem_txt(env, bem), "tipo": dict(TIPOS_BEM).get(bem.tipo, ""),
        "contrato": f"{LS.numero_txt(c.numero)} · {cliente.nome if cliente else ''}",
        "periodo": f"{LS.data_txt(it.inicio)} a {LS.data_txt(it.fim)}",
        "impressora": impressora, "leitura_label": "Medidor na retirada" if retirada else "Medidor na devolução",
        "leitura": leitura_txt, "hint": hint, "erro": erro,
        "checklist": [{"pos": n, "texto": t, "marcado": n in feitos} for n, t in enumerate(LS.checklist_padrao(bem.tipo))],
        "fotos_existentes": [{"id": str(f.id), "tipo": dict(TIPOS_FOTO_TXT).get(f.tipo, f.tipo)}
                             for f in env["loc.foto"].search(Filter.eq("item_id", it.id))],
    }


@router.get("/locacao/itens/{iid}/retirar", response_class=HTMLResponse)
def retirar_tela(request: Request, iid: uuid.UUID):
    ctx = load_context(request)
    with env_of(ctx) as env:
        data = _tela(env, iid, "retirada")
    if data is None:
        toast(request, "error", "Bem do contrato não encontrado nesta empresa.")
        return RedirectResponse("/locacao/contratos", status_code=303)
    return render(request, "locacao_operacao.html", ctx, **data)


@router.post("/locacao/itens/{iid}/retirar")
async def retirar_salvar(request: Request, iid: uuid.UUID):
    ctx = load_context(request)
    leitura_txt, marcados, fotos = await _entradas(request)
    try:
        with env_of(ctx) as env:
            it = env["loc.contrato_item"].browse([iid])
            if not it:
                raise LS.LocacaoErro("Bem do contrato não encontrado nesta empresa.")
            bem = env["loc.bem"].browse([it.bem_id])
            cid = str(it.contrato_id)
            LS.retirar(env, it, leitura=LS.leitura_informada(leitura_txt),
                       checklist=LS.checklist_marcado(LS.checklist_padrao(bem.tipo), marcados), fotos=fotos)
    except Exception as exc:  # noqa: BLE001
        with env_of(ctx) as env:
            data = _tela(env, iid, "retirada", erro=_mensagem(exc), leitura_txt=leitura_txt, marcados=marcados)
        if data is None:
            toast(request, "error", _mensagem(exc))
            return RedirectResponse("/locacao/contratos", status_code=303)
        resp = render(request, "locacao_operacao.html", ctx, **data)
        resp.status_code = 422
        return resp
    toast(request, "success", "Retirada registrada: saiu do estoque e o bem ficou locado.")
    return RedirectResponse(f"/locacao/contratos/{cid}/itens", status_code=303)


@router.get("/locacao/itens/{iid}/devolver", response_class=HTMLResponse)
def devolver_tela(request: Request, iid: uuid.UUID):
    ctx = load_context(request)
    with env_of(ctx) as env:
        data = _tela(env, iid, "devolucao")
    if data is None:
        toast(request, "error", "Bem do contrato não encontrado nesta empresa.")
        return RedirectResponse("/locacao/contratos", status_code=303)
    return render(request, "locacao_operacao.html", ctx, **data)


@router.post("/locacao/itens/{iid}/devolver")
async def devolver_salvar(request: Request, iid: uuid.UUID):
    ctx = load_context(request)
    leitura_txt, marcados, fotos = await _entradas(request)
    try:
        with env_of(ctx) as env:
            it = env["loc.contrato_item"].browse([iid])
            if not it:
                raise LS.LocacaoErro("Bem do contrato não encontrado nesta empresa.")
            bem = env["loc.bem"].browse([it.bem_id])
            cid = str(it.contrato_id)
            LS.devolver(env, it, leitura=LS.leitura_informada(leitura_txt),
                        checklist=LS.checklist_marcado(LS.checklist_padrao(bem.tipo), marcados), fotos=fotos)
    except Exception as exc:  # noqa: BLE001
        with env_of(ctx) as env:
            data = _tela(env, iid, "devolucao", erro=_mensagem(exc), leitura_txt=leitura_txt, marcados=marcados)
        if data is None:
            toast(request, "error", _mensagem(exc))
            return RedirectResponse("/locacao/contratos", status_code=303)
        resp = render(request, "locacao_operacao.html", ctx, **data)
        resp.status_code = 422
        return resp
    toast(request, "success", "Devolução registrada: voltou ao estoque e o bem ficou disponível.")
    return RedirectResponse(f"/locacao/contratos/{cid}/itens", status_code=303)


# --------------------------------------------------------------------------- disponibilidade e fotos
_DISP = "/locacao/disponibilidade"
_SITUACOES_DISP = {"livre": ("Livres", "ok"), "reservado": ("Reservados", "wait"),
                   "manutencao": ("Em manutenção", "err")}


def _busca_disponibilidade(texto: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", texto.casefold()) if not unicodedata.combining(c))


@router.get(_DISP, response_class=HTMLResponse)
def disponibilidade(request: Request, inicio: str = "", fim: str = "", tipo: str = "", q: str = "",
                    situacao: str = "", view: str = "list", offset: int = 0):
    ctx = load_context(request)
    tipo = tipo if tipo in dict(TIPOS_BEM) else ""
    situacao = situacao if situacao in _SITUACOES_DISP else ""
    view, q = ("kanban" if view == "kanban" else "list"), q.strip()[:120]
    linhas, erro = [], None
    with env_of(ctx) as env:
        if not env.acesso.pode("loc.bem", "read"):
            raise HTTPException(403, "Sem permissão para consultar bens locáveis.")
        pode_criar = env.acesso.pode("loc.bem", "create")
        if not inicio and not fim:
            inicio = fim = clock.hoje(env).isoformat()
        try:
            ini, fi = _data(inicio), _data(fim)
            if ini is None or fi is None:
                raise LS.LocacaoErro("Informe o início e o fim do período.")
            inicio, fim = ini.isoformat(), fi.isoformat()
            linhas = LS.disponibilidade(env, ini, fi, tipo or None)
            if linhas:
                ids = [l["id"] for l in linhas]
                visiveis = set(env["loc.bem"].search(Filter.in_("id", ids), limit=len(ids)).ids)
                linhas = [l for l in linhas if l["id"] in visiveis]
        except LS.LocacaoErro as exc:
            erro = str(exc)
    termos = _busca_disponibilidade(q).split()
    todos = []
    for l in linhas:
        descricao = _busca_disponibilidade(" ".join(str(l[k] or "") for k in ("identificacao", "produto", "sku")))
        if all(t in descricao for t in termos):
            todos.append(l)
    contagem = {st: sum(l["status"] == st for l in todos) for st in _SITUACOES_DISP}
    filtradas = [l for l in todos if not situacao or l["status"] == situacao]
    total, limit = len(filtradas), 40
    offset = min(max(0, offset // limit), max(0, (total - 1) // limit)) * limit
    pagina = filtradas[offset:offset + limit]
    filtros = {"inicio": inicio, "fim": fim, "tipo": tipo, "situacao": situacao, "view": view, "q": q}

    def url(**alteracoes):
        return _DISP + "?" + urlencode({k: v for k, v in (filtros | alteracoes).items() if v})

    facetas = []
    if q:
        facetas.append({"kind": "search", "label": q, "remove": url(q="")})
    if tipo:
        facetas.append({"kind": "filter", "label": dict(TIPOS_BEM)[tipo], "remove": url(tipo="")})
    if situacao:
        facetas.append({"kind": "filter", "label": _SITUACOES_DISP[situacao][0], "remove": url(situacao="")})
    return render(request, "locacao_disponibilidade.html", ctx, inicio=inicio, fim=fim, tipo=tipo, q=q,
                  situacao=situacao, tipos=TIPOS_BEM, tipo_rotulos=dict(TIPOS_BEM), linhas=pagina, erro=erro, view=view, offset=offset,
                  limit=limit, total=total, pode_criar=pode_criar, facetas=facetas,
                  busca_oculta={k: v for k, v in filtros.items() if k != "q"},
                  situacoes=_SITUACOES_DISP, contagem=contagem,
                  grupos={st: [l for l in pagina if l["status"] == st] for st in _SITUACOES_DISP},
                  limpar=url(q="", tipo="", situacao=""))


@router.get("/locacao/fotos/{fid}")
def foto(request: Request, fid: uuid.UUID):
    ctx = load_context(request)
    with env_of(ctx) as env:
        f = env["loc.foto"].browse([fid])
        if not f:
            raise HTTPException(404, "Foto não encontrada")
        dados, mime = bytes(f.dados), f.mime
    return Response(dados, media_type=mime, headers={"Cache-Control": "private, max-age=3600"})
