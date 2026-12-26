"""App Site da Mooduo (base central, ``mooduo_institucional``): dados públicos, tema, modelos, páginas com blocos (editor
e prévia), ramos do site, documentos legais e o histórico de publicações.

Usa as telas genéricas (``records``) com as views do módulo. Só existe com o módulo instalado (``ROTAS_SOB_DEMANDA``).
As regras (documento publicado não muda, publicação só com o que a especificação pede) estão no módulo e no banco.
A publicação grava o snapshot na pasta ``MOODUO_SITE_SNAPSHOT_DIR``, que o servidor do site público lê; o endereço
público vem de ``MOODUO_SITE_URL_PUBLICA`` (ex.: https://mooduo.com.br).
"""

from __future__ import annotations

import os
import pathlib
import uuid

from fastapi import APIRouter, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from starlette.datastructures import UploadFile

from ..addons.mooduo_institucional import blocos_site as BS
from ..addons.mooduo_institucional import modelos_site as MS
from ..addons.mooduo_institucional import servico as IS
from ..addons.mooduo_institucional.models import InstErro
from ..orm import AccessError
from .app import env_of, friendly_error, load_context, render, toast
from .records import CONFIG, _aux, form_create, form_new, form_open, form_save, list_page

router = APIRouter()
BASE = "/institucional"


def _pasta_do_site() -> pathlib.Path:
    return pathlib.Path(os.environ.get("MOODUO_SITE_SNAPSHOT_DIR", "/app/data/site"))


def _mensagem(exc: Exception) -> str:
    if isinstance(exc, (InstErro, AccessError)):
        return str(exc)
    return friendly_error(exc)


def botoes_dados(rec) -> list[dict]:
    if not rec or not rec.id:
        return []
    return [{"url": f"{BASE}/publicar", "label": "Publicar site", "primary": True,
             "confirm": "Publica o site com os dados atuais: páginas, planos e documentos vigentes. Se faltar algo, "
                        "nada é publicado e a mensagem diz o que falta.",
             "confirm_title": "Publicar o site?"}]


def botoes_documento(rec) -> list[dict]:
    if not rec or not rec.id or rec.publicado_em:
        return []
    return [{"url": f"{BASE}/documentos/{rec.id}/publicar", "label": "Publicar documento", "primary": True,
             "confirm": "Depois de publicado, o texto não muda: para corrigir, publica-se outro número.",
             "confirm_title": "Publicar este documento?"}]


def _cfg(base, title, one, plural, new_label, *, empty_text="", **extra):
    cfg = _aux(base, title, one, plural, new_label, empty_text=empty_text)
    cfg["app"] = "institucional"
    cfg["no_archive"] = True             # nenhum desses registros tem "ativo": nada some, só se muda ou se publica
    cfg.update(extra)
    return cfg


CONFIG["inst.dados"] = _cfg(
    f"{BASE}/dados", "Dados públicos", "cadastro do site", "cadastros do site", "Cadastrar dados do site",
    empty_text="Cadastre o WhatsApp, o e-mail público e o encarregado de dados antes de publicar o site.",
    flow_buttons=botoes_dados)
CONFIG["inst.ramo"] = _cfg(
    f"{BASE}/ramos", "Ramos do site", "ramo do site", "ramos do site", "Novo ramo do site",
    empty_text="Os ramos que aparecem no site, com o rótulo comercial e até três linhas do que já vem com ele.")
CONFIG["inst.documento"] = _cfg(
    f"{BASE}/documentos", "Documentos legais", "documento legal", "documentos legais", "Novo documento legal",
    empty_text="A Política de privacidade e os Termos de uso vigentes são exigidos para publicar o site.",
    flow_buttons=botoes_documento)
def botoes_pagina(rec) -> list[dict]:
    if not rec or not rec.id:
        return []
    return [{"url": f"{BASE}/paginas/{rec.id}/editor", "label": "Editar conteúdo", "primary": True, "method": "get"},
            {"url": f"{BASE}/paginas/{rec.id}/previa", "label": "Pré-visualizar", "method": "get", "target": "_blank"}]


CONFIG["inst.pagina"] = _cfg(
    f"{BASE}/paginas", "Páginas do site", "página do site", "páginas do site", "Nova página do site",
    empty_text="As páginas do site. Comece por um modelo na tela Modelos; depois edite o conteúdo de cada página.",
    flow_buttons=botoes_pagina, no_archive=False)
CONFIG["inst.publicacao"] = _cfg(
    f"{BASE}/publicacoes", "Publicações do site", "publicação do site", "publicações do site", "Publicar site",
    empty_text="Nenhuma publicação ainda. Publique pela ficha de Dados públicos.")


def _registrar_telas(base: str, model: str, *, com_cadastro: bool = True) -> None:
    async def lista(request: Request, q: str = "", f: list[str] = Query(default=[]), g: str = "",
                    view: str | None = None, offset: int = 0):
        return list_page(request, model, q, f, g, view, offset)

    async def novo(request: Request):
        return form_new(request, model)

    async def criar(request: Request):
        return await form_create(request, model)

    async def abrir(request: Request, rid: uuid.UUID):
        return form_open(request, model, rid)

    async def salvar(request: Request, rid: uuid.UUID):
        return await form_save(request, model, rid)

    router.add_api_route(base, lista, methods=["GET"], response_class=HTMLResponse)
    if com_cadastro:
        router.add_api_route(base + "/novo", novo, methods=["GET"], response_class=HTMLResponse)
        router.add_api_route(base, criar, methods=["POST"])
    router.add_api_route(base + "/{rid:uuid}", abrir, methods=["GET"], response_class=HTMLResponse)
    router.add_api_route(base + "/{rid:uuid}", salvar, methods=["POST"])


_registrar_telas(f"{BASE}/dados", "inst.dados")
_registrar_telas(f"{BASE}/paginas", "inst.pagina")
_registrar_telas(f"{BASE}/ramos", "inst.ramo")
_registrar_telas(f"{BASE}/documentos", "inst.documento")
_registrar_telas(f"{BASE}/publicacoes", "inst.publicacao", com_cadastro=False)


@router.get(f"{BASE}/publicacoes/novo")
async def publicacao_nova(request: Request):
    """A publicação não é cadastro: é a ação da ficha de Dados públicos."""
    toast(request, "info", "Para publicar, abra a ficha de Dados públicos e use Publicar site.")
    return RedirectResponse(f"{BASE}/publicacoes", status_code=303)


@router.post(f"{BASE}/publicar")
def publicar_site(request: Request):
    volta = f"{BASE}/dados"
    try:
        url = os.environ.get("MOODUO_SITE_URL_PUBLICA", "").strip()
        if not url:
            raise InstErro("Defina MOODUO_SITE_URL_PUBLICA com o endereço do site (ex.: https://mooduo.com.br).")
        with env_of(load_context(request)) as env:
            numero = IS.publicar(env, diretorio=_pasta_do_site(), url_base=url,
                                 criado_por=str(env.user_id) if env.user_id else None)
    except Exception as exc:  # noqa: BLE001 — a mensagem vai para a pessoa; a transação já voltou
        toast(request, "error", _mensagem(exc))
        return RedirectResponse(volta, status_code=303)
    toast(request, "success", f"Site publicado (publicação {numero}).")
    return RedirectResponse(volta, status_code=303)


@router.post(f"{BASE}/documentos/{{rid:uuid}}/publicar")
def publicar_documento(request: Request, rid: uuid.UUID):
    volta = f"{BASE}/documentos/{rid}"
    try:
        with env_of(load_context(request)) as env:
            IS.publicar_documento(env, rid)
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", _mensagem(exc))
        return RedirectResponse(volta, status_code=303)
    toast(request, "success", "Documento publicado. Publique o site para ele entrar no ar.")
    return RedirectResponse(volta, status_code=303)



# ----------------------------------------------------------------------------- tema
@router.get(f"{BASE}/tema", response_class=HTMLResponse)
def tema_tela(request: Request):
    ctx = load_context(request)
    with env_of(ctx) as env:
        tema = IS.tema_atual(env)
        inicial = next((p for p in IS.paginas_do_sistema(env) if p.inicial), None)
    return render(request, "institucional_tema.html", ctx, tema=tema, fontes=list(BS.FONTES), raios=BS.RAIOS,
                  inicial=inicial)


@router.post(f"{BASE}/tema")
async def tema_salvar(request: Request):
    form = await request.form()
    campos = ("cor_primaria", "cor_secundaria", "cor_fundo", "cor_texto", "fonte", "raio")
    tema = {c: str(form.get(c) or "") for c in campos}
    try:
        with env_of(load_context(request)) as env:
            IS.salvar_tema(env, tema)
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", _mensagem(exc))
        return RedirectResponse(f"{BASE}/tema", status_code=303)
    toast(request, "success", "Tema salvo. Publique o site para ele entrar no ar.")
    return RedirectResponse(f"{BASE}/tema", status_code=303)


# ----------------------------------------------------------------------------- modelos
@router.get(f"{BASE}/modelos", response_class=HTMLResponse)
def modelos_tela(request: Request):
    ctx = load_context(request)
    with env_of(ctx) as env:
        atuais = {p.caminho for p in IS.paginas_do_sistema(env)}
    modelos = [{"codigo": codigo, "rotulo": m["rotulo"], "descricao": m["descricao"],
                "paginas": [{"nome": p["nome"], "caminho": p["caminho"], "ja_tem": p["caminho"] in atuais}
                            for p in m["paginas"]]}
               for codigo, m in MS.MODELOS.items()]
    return render(request, "institucional_modelos.html", ctx, modelos=modelos)


@router.post(f"{BASE}/modelos/{{codigo}}/aplicar")
def modelo_aplicar(request: Request, codigo: str):
    try:
        with env_of(load_context(request)) as env:
            criadas = IS.aplicar_modelo(env, codigo)
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", _mensagem(exc))
        return RedirectResponse(f"{BASE}/modelos", status_code=303)
    toast(request, "success", "Páginas criadas: " + ", ".join(criadas) + ".")
    return RedirectResponse(f"{BASE}/paginas", status_code=303)


# ----------------------------------------------------------------------------- editor de blocos
def _props_vazias(tipo: str) -> dict:
    props = {}
    for chave, _rotulo, kind, _limite, _ajuda in BS.TIPOS[tipo]["campos"]:
        props[chave] = BS.TIPOS[tipo]["opcoes"][chave][0] if kind == "escolha" else ""
    return props


def _texto_de_itens(valor) -> str:
    if isinstance(valor, str):
        return valor
    return "\n".join(f"{i.get('titulo', '')} | {i.get('texto', '')}" for i in (valor or []))


def _imagens_da_empresa(request: Request) -> list[dict]:
    with env_of(load_context(request)) as env:
        return IS.listar_imagens(env)


def _visao_blocos(blocos: list, imagens: list[dict]) -> list[dict]:
    """Blocos como a tela mostra: cada campo com o valor atual e o tipo de entrada."""
    saida = []
    for bloco in blocos or []:
        tipo = bloco.get("tipo")
        if tipo not in BS.TIPOS:
            continue
        definicao = BS.TIPOS[tipo]
        props = bloco.get("props") or {}
        campos = []
        for chave, rotulo, kind, limite, ajuda in definicao["campos"]:
            valor = _texto_de_itens(props.get(chave)) if kind == "itens" else str(props.get(chave) or "")
            if kind == "imagem":
                opcoes = [(i["id"], i["nome"]) for i in imagens]
            else:
                opcoes = definicao.get("opcoes", {}).get(chave, [])
            campos.append({"chave": chave, "rotulo": rotulo, "tipo": kind, "limite": limite, "ajuda": ajuda,
                           "valor": valor, "opcoes": opcoes})
        saida.append({"id": str(bloco.get("id")), "tipo": tipo, "rotulo": definicao["rotulo"],
                      "ajuda": definicao["ajuda"], "campos": campos})
    return saida


def _blocos_do_formulario(form) -> list[dict]:
    ordem = [x for x in str(form.get("ordem") or "").split(",") if x]
    blocos = []
    for bid in ordem:
        tipo = str(form.get(f"t-{bid}") or "")
        if tipo not in BS.TIPOS:
            raise InstErro("Um bloco da página não é de um tipo conhecido. Recarregue a tela.")
        props = {c[0]: str(form.get(f"p-{bid}-{c[0]}") or "") for c in BS.TIPOS[tipo]["campos"]}
        blocos.append({"id": bid, "tipo": tipo, "props": props})
    return blocos


def _aplicar_acao(blocos: list[dict], acao: str, form) -> list[dict]:
    if acao in ("", "salvar"):
        return blocos
    if acao == "novo":
        tipo = str(form.get("novo_tipo") or "")
        if tipo not in BS.TIPOS:
            raise InstErro("Escolha o tipo do bloco que quer adicionar.")
        blocos.append({"id": str(uuid.uuid4()), "tipo": tipo, "props": _props_vazias(tipo)})
        return blocos
    verbo, _, bid = acao.partition(":")
    idx = next((i for i, b in enumerate(blocos) if b["id"] == bid), None)
    if idx is None:
        raise InstErro("Bloco não encontrado. Recarregue a tela.")
    if verbo == "subir" and idx > 0:
        blocos[idx - 1], blocos[idx] = blocos[idx], blocos[idx - 1]
    elif verbo == "descer" and idx < len(blocos) - 1:
        blocos[idx + 1], blocos[idx] = blocos[idx], blocos[idx + 1]
    elif verbo == "remover":
        del blocos[idx]
    return blocos


def _pagina(env, rid: uuid.UUID):
    pagina = env["inst.pagina"].browse([rid])
    if not pagina:
        raise InstErro("Página não encontrada.")
    return pagina


def _tela_editor(request: Request, rid: uuid.UUID, blocos_tela: list[dict], erro: str = ""):
    ctx = load_context(request)
    with env_of(ctx) as env:
        pagina = _pagina(env, rid)
        paginas = IS.paginas_do_sistema(env)
    return render(request, "institucional_editor.html", ctx, pagina=pagina, blocos=blocos_tela,
                  tipos=[(t, d["rotulo"], d["ajuda"]) for t, d in BS.TIPOS.items()], paginas=paginas, erro=erro)


@router.get(f"{BASE}/paginas/{{rid:uuid}}/editor", response_class=HTMLResponse)
def editor(request: Request, rid: uuid.UUID):
    try:
        with env_of(load_context(request)) as env:
            blocos = _visao_blocos(_pagina(env, rid).blocos or [], IS.listar_imagens(env))
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", _mensagem(exc))
        return RedirectResponse(f"{BASE}/paginas", status_code=303)
    return _tela_editor(request, rid, blocos)


@router.post(f"{BASE}/paginas/{{rid:uuid}}/editor")
async def editor_salvar(request: Request, rid: uuid.UUID):
    form = await request.form()
    acao = str(form.get("acao") or "salvar")
    try:
        blocos_brutos = _aplicar_acao(_blocos_do_formulario(form), acao, form)
        blocos = BS.validar_blocos(blocos_brutos)
        with env_of(load_context(request)) as env:
            IS.salvar_blocos(env, _pagina(env, rid), blocos)
    except Exception as exc:  # noqa: BLE001 — a tela volta com o que a pessoa digitou, para não perder o texto
        return _tela_editor(request, rid, _visao_blocos(_blocos_do_formulario(form), _imagens_da_empresa(request)),
                            erro=_mensagem(exc))
    toast(request, "success", "Blocos salvos." if acao == "salvar" else "Bloco atualizado.")
    return RedirectResponse(f"{BASE}/paginas/{rid}/editor", status_code=303)


@router.post(f"{BASE}/paginas/{{rid:uuid}}/restaurar")
def editor_restaurar(request: Request, rid: uuid.UUID):
    volta = f"{BASE}/paginas/{rid}/editor"
    try:
        with env_of(load_context(request)) as env:
            IS.restaurar_blocos(env, _pagina(env, rid))
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", _mensagem(exc))
        return RedirectResponse(volta, status_code=303)
    toast(request, "success", "Conteúdo voltou ao que o modelo traz.")
    return RedirectResponse(volta, status_code=303)


# ----------------------------------------------------------------------------- prévia (mesmo renderizador da publicação)
_CSP_PREVIA = ("default-src 'self'; style-src 'self'; img-src 'self' data:; form-action 'none'; "
               "frame-ancestors 'self'; base-uri 'none'")


@router.get(f"{BASE}/paginas/{{rid:uuid}}/previa", response_class=HTMLResponse)
def previa(request: Request, rid: uuid.UUID):
    try:
        with env_of(load_context(request)) as env:
            html_ = IS.previa_html(env, _pagina(env, rid), css_base=f"{BASE}/previa")
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", _mensagem(exc))
        return RedirectResponse(f"{BASE}/paginas", status_code=303)
    return HTMLResponse(html_, headers={"Content-Security-Policy": _CSP_PREVIA, "Cache-Control": "no-store"})


@router.get(f"{BASE}/previa/site.css")
def previa_site_css(request: Request):
    load_context(request)
    return Response(IS.previa_site_css(), media_type="text/css; charset=utf-8",
                    headers={"Cache-Control": "no-store"})


@router.get(f"{BASE}/previa/fontes/{{nome}}")
def previa_fonte(request: Request, nome: str):
    from ..site_publico.paginas import FONTES_ARQUIVOS
    load_context(request)
    if nome not in FONTES_ARQUIVOS:
        return Response("Arquivo não encontrado.", status_code=404)
    tipo = "font/ttf" if nome.endswith(".ttf") else "font/woff2"
    return Response((IS.ESTATICOS_DIR / "fontes" / nome).read_bytes(), media_type=tipo,
                    headers={"Cache-Control": "public, max-age=86400"})


@router.get(f"{BASE}/previa/tema.css")
def previa_tema_css(request: Request):
    with env_of(load_context(request)) as env:
        css = IS.previa_tema_css(env)
    return Response(css, media_type="text/css; charset=utf-8", headers={"Cache-Control": "no-store"})


# ----------------------------------------------------------------------------- contatos recebidos pelo formulário
def _pasta_entrada() -> pathlib.Path:
    return pathlib.Path(os.environ.get("MOODUO_SITE_ENTRADA_DIR", "/app/data/entrada"))


@router.get(f"{BASE}/imagens", response_class=HTMLResponse)
def imagens_tela(request: Request, erro: str = ""):
    ctx = load_context(request)
    with env_of(ctx) as env:
        imagens = IS.listar_imagens(env)
    return render(request, "institucional_imagens.html", ctx, imagens=imagens, limite=BS.IMAGENS_MAX,
                  maximo_mb=BS.IMAGEM_MAX_BYTES // (1024 * 1024), erro=erro)


@router.post(f"{BASE}/imagens")
async def imagens_enviar(request: Request):
    form = await request.form()
    arquivo = form.get("arquivo")
    try:
        if not isinstance(arquivo, UploadFile) or not arquivo.filename:
            raise InstErro("Escolha uma imagem PNG, JPEG ou WebP.")
        conteudo = await arquivo.read(BS.IMAGEM_MAX_BYTES + 1)
        with env_of(load_context(request)) as env:
            IS.enviar_imagem(env, str(form.get("nome") or arquivo.filename), conteudo)
    except Exception as exc:  # noqa: BLE001 — a tela mostra a regra que falhou, sem perder o que foi escolhido
        return imagens_tela(request, erro=_mensagem(exc))
    toast(request, "success", "Imagem enviada. Escolha-a em um bloco da página.")
    return RedirectResponse(f"{BASE}/imagens", status_code=303)


@router.get(f"{BASE}/imagens/{{rid:uuid}}/arquivo")
def imagem_arquivo(request: Request, rid: uuid.UUID):
    with env_of(load_context(request)) as env:
        achada = IS.ler_imagem(env, str(rid))
    if achada is None:
        return Response(status_code=404)
    tipo, conteudo = achada
    return Response(content=conteudo, media_type=tipo, headers={"Cache-Control": "private, max-age=3600"})


@router.get(f"{BASE}/entrada", response_class=HTMLResponse)
def entrada_tela(request: Request):
    ctx = load_context(request)
    return render(request, "institucional_entrada.html", ctx, pendentes=IS.pendentes_na_entrada(_pasta_entrada()))


@router.post(f"{BASE}/entrada/importar")
def entrada_importar(request: Request):
    volta = f"{BASE}/entrada"
    try:
        with env_of(load_context(request)) as env:
            resultado = IS.importar_entrada(env, _pasta_entrada())
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", _mensagem(exc))
        return RedirectResponse(volta, status_code=303)
    kind = "warning" if resultado["falhas"] else "success"
    toast(request, kind, f"Contatos no CRM: {resultado['importados']}. Com erro (ficaram em erros/): {resultado['falhas']}.")
    return RedirectResponse(volta, status_code=303)
