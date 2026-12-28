"""Telas do site (retaguarda) e a página pública em /s/{endereço}.

A pública não usa a sessão. O endereço (subdomínio ou domínio verificado) acha a empresa
e o ambiente abre só com ela, como a página de aprovação do orçamento.
"""

from __future__ import annotations

import re
import time
import urllib.parse
import uuid

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

from .. import db
from ..addons.mooduo_website.blocos import FONTES, PALETA_EMPRESA
from ..addons.mooduo_website.cores import cores_da_empresa, tema_css
from ..addons.mooduo_website.midia import guardar, ler
from ..addons.mooduo_website.modelos import ROTULOS, SEGMENTOS, catalogo, paginas_do_modelo
from ..addons.mooduo_website.render import fonte_css, preparar
from ..addons.mooduo_website.servico import (
    SiteErro, achar_endereco, adicionar_item_menu, arquivar_pagina, atualizar_item_menu, atualizar_pagina,
    criar_pagina, criar_site, definir_dominio, definir_imagem_do_site, definir_no_ar, definir_nome,
    definir_subdominio, excluir_item_menu, itens_do_editor, menu_ativo, mover_item_menu, paginas_ativas,
    publicar_pagina, publicar_site, registrar_envio, reaplicar_modelo, resolver_publico, reverter, salvar_estrutura,
    salvar_layout, site_da_empresa, versoes, verificar_dominio,
)
from ..modules.presenca import modulo_instalado

router = APIRouter()
_DOMINIOS = {"em": 0.0, "chaves": frozenset()}
BLOCOS = [
    ("secao", "Seção"), ("grade", "Grade"), ("texto", "Texto"), ("imagem", "Imagem"), ("botao", "Botão"),
    ("divisor", "Divisor"), ("banner", "Banner"), ("formulario", "Formulário"), ("video", "Vídeo"),
    ("vitrine", "Vitrine"), ("destaques", "Destaques"), ("servicos", "Serviços e preços"),
    ("depoimentos", "Depoimentos"), ("galeria", "Galeria"), ("contato", "Contato"), ("whatsapp", "WhatsApp"),
]
PALETAS_TELA = [(PALETA_EMPRESA, "Cores da empresa"), ("mata", "Mata"), ("noite", "Noite")]
# campos extras dos formulários de agendamento, reserva e orçamento: entram no texto da mensagem
CAMPOS_EXTRAS = (("opcao", "Escolha"), ("telefone", "Telefone"), ("empresa", "Empresa"), ("data", "Data"),
                 ("periodo", "Período"), ("quantidade", "Quantidade"))


def _web():
    from .app import env_of, load_context, render, toast

    return env_of, load_context, render, toast


def _agir(request: Request, fn, ok: str, volta: str):
    env_of, load_context, _render, toast = _web()
    ctx = load_context(request)
    try:
        with env_of(ctx) as env:
            fn(env)
    except (SiteErro, ValueError) as exc:
        toast(request, "error", str(exc))
    else:
        if ok:
            toast(request, "success", ok)
    return RedirectResponse(volta, status_code=303)


class _RelMeta:
    """O que o campo de busca (many2one) pede à tela: se cria na hora e o endereço do cadastro."""

    def rel_meta(self, model: str) -> dict:
        from .records import meta_relacao

        return meta_relacao(model)


def _site_pagina(env, pid):
    pagina = env["site.pagina"].browse([pid])
    if not pagina or not pagina.ativo:
        raise SiteErro("Página não encontrada nesta empresa.")
    return pagina


def _menu(env, site, base: str, previews: dict | None = None) -> list:
    itens = list(menu_ativo(env, site))
    if previews is None:
        publicadas = {p.id for p in paginas_ativas(env, site) if p.publicado_versao_id}
        itens = [item for item in itens if not item.pagina_id or item.pagina_id in publicadas]
    ids = {item.id for item in itens}
    por_pai: dict = {}
    for item in itens:                      # submenu de item escondido sobe para o primeiro nível
        por_pai.setdefault(item.parent_id if item.parent_id in ids else None, []).append(item)

    def ramo(pai, vistos=frozenset()):
        saida = []
        for item in por_pai.get(pai, []):
            if item.id in vistos:
                continue
            if previews and item.pagina_id in previews:
                url = previews[item.pagina_id]
            else:
                url = _url_do_item(base, item.url)
            saida.append({"rotulo": item.rotulo, "url": url, "filhos": ramo(item.id, vistos | {item.id})})
        return saida

    saida = ramo(None)
    if previews is None:
        from ..addons.mooduo_ecommerce.servico import LOJA, instalada

        url = base + LOJA
        if instalada(env) and all(item["url"] != url for item in saida):
            saida.append({"rotulo": "Loja", "url": url, "filhos": []})
    return saida


def _url_do_item(base: str, url: str | None) -> str:
    """Caminho do site ganha o endereço público na frente; link externo (https://, mailto:, tel:) e âncora vão como estão."""
    url = url or "/"
    if url.startswith("/") and not url.startswith("//"):
        return base + url
    if url.lower().startswith(("https://", "http://", "mailto:", "tel:", "#")):
        return url
    return base + "/"


def _css(env, tema) -> dict:
    cores = tema_css(env, tema)
    return {**cores, "fonte": fonte_css({"fonte": cores["fonte_nome"]})}


def _empresa_site(env) -> dict:
    """Nome, endereço, telefone, e-mail e logo da empresa para o cabeçalho, o rodapé e o bloco Contato."""
    lay = cores_da_empresa(env) or {}
    emp = lay.get("empresa") or {}
    row = env.conn.execute("SELECT telefone, email FROM core_company WHERE id = %s", (env.company_id,)).fetchone()
    telefone, email = (row or (None, None))
    linhas = [linha for linha in (emp.get("linhas") or []) if linha]
    return {"nome": emp.get("nome") or "", "linhas": linhas, "telefone": telefone or "", "email": email or "",
            "logo": emp.get("logo"), "mapa": urllib.parse.quote_plus(", ".join(linhas[-2:])) if linhas else ""}


def _whatsapp(numero: str, empresa: dict) -> str:
    if numero:
        return numero
    digitos = re.sub(r"\D", "", empresa.get("telefone") or "")
    if len(digitos) == 11 and digitos[2] == "9":          # celular com DDD: serve de WhatsApp
        return "55" + digitos
    return ""


def _contexto(env, site, arvore, tema, cabecalho, rodape, *, base: str, midia_base: str, titulo: str,
              descricao: str, palavras: str, indexar: bool, preview: bool):
    extra = preparar(env, list(cabecalho or []) + list(arvore or []) + list(rodape or []))
    previews = None
    if preview:
        previews = {p.id: f"/site/paginas/{p.id}/preview" for p in paginas_ativas(env, site)}
    css = _css(env, tema)
    empresa = _empresa_site(env)
    whats = _whatsapp(css.get("whatsapp") or "", empresa)
    return {
        "titulo": titulo, "descricao": descricao or "", "palavras": palavras or "", "indexar": indexar,
        "css": css, "cabecalho": cabecalho or [], "arvore": arvore or [], "rodape": rodape or [],
        "videos": extra["videos"], "vitrines": extra["vitrines"], "marca": site.nome,
        "menu": _menu(env, site, base, previews), "base": base, "midia_base": midia_base,
        # na prévia, a marca abre a prévia do início (o site pode nem estar no ar ainda)
        "inicio_url": (previews or {}).get(site.homepage_id) or base + "/",
        "envio_base": f"{base}/envio", "preview": preview, "empresa": empresa,
        "whatsapp": whats, "whatsapp_url": f"https://wa.me/{whats}" if whats else "", "links": {},
        "favicon": f"{midia_base}/{site.favicon_midia_id}" if site.favicon_midia_id else "",
    }


def chave_do_host(host: str) -> str | None:
    """Subdomínio *.sites.mooduo.app ou domínio próprio já verificado."""
    host = (host or "").split(":")[0].lower()
    if host.endswith(".sites.mooduo.app"):
        sub = host[: -len(".sites.mooduo.app")]
        if sub and "." not in sub and sub not in {"www"}:
            return sub
        return None
    if host in {"", "localhost", "127.0.0.1", "testserver"}:
        return None
    if time.monotonic() - _DOMINIOS["em"] > 30:
        try:
            with db.init_pool().connection() as conn:
                # O middleware passa por todo host do ERP, inclusive onde
                # Website não foi instalado e a tabela nunca foi criada.
                rows = (conn.execute("SELECT chave FROM site_endereco WHERE tipo = 'dominio'").fetchall()
                        if modulo_instalado(conn, "mooduo_website") else [])
            _DOMINIOS["chaves"] = frozenset(r[0] for r in rows)
        except Exception:
            _DOMINIOS["chaves"] = frozenset()
        _DOMINIOS["em"] = time.monotonic()
    return host if host in _DOMINIOS["chaves"] else None


def _publico(request: Request, chave: str, caminho: str):
    _, _, render, _toast = _web()
    with db.init_pool().connection() as conn:
        with conn.transaction():
            achou = achar_endereco(conn, chave)
    if not achou:
        return HTMLResponse("Este site não existe.", status_code=404)
    company_id, site_id = achou
    with db.pooled_env(user_id=None, company_id=company_id, company_ids=[company_id]) as env:
        site = env["site.site"].browse([site_id])
        if not site:
            return HTMLResponse("Este site não existe.", status_code=404)
        resolvido = resolver_publico(env, site, caminho)
        # Uma página já publicada pelo cliente sempre conserva seu endereço.
        from ..addons.mooduo_ecommerce.servico import LOJA, instalada

        normalizado = "/" + caminho.strip("/")
        if site.no_ar and (normalizado == "/conta" or normalizado.startswith("/conta/")):
            from .portal_web import renderiza

            return renderiza(request, chave, env, site, normalizado)
        if normalizado == LOJA + "/conta/google/retorno":
            # O callback nunca renderiza conteúdo editável do site com parâmetros OAuth.
            if not site.no_ar or not instalada(env):
                return HTMLResponse("Esta página não está no ar.", status_code=404)
            from .ecommerce_web import render_loja

            return render_loja(request,chave,env,site,normalizado)
        if (not resolvido and site.no_ar and (normalizado == LOJA or normalizado.startswith(LOJA + "/"))
                and instalada(env)):
            from .ecommerce_web import render_loja

            return render_loja(request, chave, env, site, normalizado)
        if not resolvido:
            return HTMLResponse("Esta página não está no ar.", status_code=404)
        if resolvido["redireciona"]:
            destino = resolvido["redireciona"]
            if destino.startswith("/"):
                destino = f"/s/{chave}{destino}"
            return RedirectResponse(destino, status_code=resolvido.get("tipo") or 302)
        versao = resolvido["versao"]
        pagina = resolvido["pagina"]
        from .site_portal_layout import atualizar_nav, base_publica, sem_cache

        base = base_publica(request, chave)
        ctx = _contexto(
            env, site, versao.arvore, versao.tema, versao.cabecalho, versao.rodape, base=base,
            midia_base=f"{base}/midia", titulo=versao.titulo_seo or pagina.nome,
            descricao=versao.descricao_seo or "", palavras=versao.palavras_chave or "", indexar=bool(pagina.indexar),
            preview=False)
        ctx.update(_seo_publico(site, pagina, versao))
        if site.no_ar and instalada(env):
            from .ecommerce_web import carrinho_do_cabecalho

            ctx["carrinho_header"] = carrinho_do_cabecalho(request, chave, env, site)
        atualizar_nav(request, env, site, ctx)
    return sem_cache(render(request, "site_publico.html", None, **ctx))


@router.get("/site", response_class=HTMLResponse)
def inicio(request: Request):
    env_of, load_context, render, _toast = _web()
    ctx = load_context(request)
    with env_of(ctx) as env:
        site = site_da_empresa(env)
        paginas = list(paginas_ativas(env, site)) if site else []
        pais = {str(p.id): p.nome for p in paginas}
        visual = _dados_visual(env, site)
    return render(request, "site_inicio.html", ctx, site=site, paginas=paginas, pais=pais, rel_r=_RelMeta(),
                  modelos=ROTULOS, galeria=catalogo(), **visual)


def _dados_visual(env, site) -> dict:
    """O que os formulários de Endereço e Visual (_site_config.html) usam, em /site e em /site/definicoes."""
    tema = site.tema if site and isinstance(site.tema, dict) else {}
    cores = cores_da_empresa(env) or {}
    css = tema_css(env, tema)
    return {"tema": tema, "paletas": PALETAS_TELA, "paleta_atual": css["paleta"],
            "cores_empresa": {"primaria": cores.get("primaria") or "", "secundaria": cores.get("secundaria") or ""},
            "fontes": list(FONTES), "raios": [("0", "Reto"), ("8px", "Leve"), ("16px", "Redondo")]}


def _volta(valor, padrao: str = "/site") -> str:
    """Só volta para telas do site (/site...), nunca para outro endereço."""
    valor = str(valor or "")
    return valor if valor.startswith("/site") and "//" not in valor and "\\" not in valor else padrao


DEFINICOES = "/site/definicoes"


@router.get(DEFINICOES, response_class=HTMLResponse)
def definicoes(request: Request):
    env_of, load_context, render, _toast = _web()
    ctx = load_context(request)
    with env_of(ctx) as env:
        site = site_da_empresa(env)
        if not site:
            return RedirectResponse("/site", status_code=303)
        visual = _dados_visual(env, site)
    return render(request, "site_definicoes.html", ctx, site=site, volta=DEFINICOES, **visual)


@router.post(DEFINICOES + "/nome")
def post_nome(request: Request, nome: str = Form("")):
    def fazer(env):
        site = site_da_empresa(env)
        if not site:
            raise SiteErro("Crie o site antes.")
        definir_nome(env, site, nome)

    return _agir(request, fazer, "Nome do site salvo.", DEFINICOES)


@router.post(DEFINICOES + "/imagem")
async def post_imagem_site(request: Request):
    form = await request.form()
    campo = str(form.get("campo") or "")
    remover = form.get("remover") == "1"
    arquivo = form.get("arquivo")
    dados = await arquivo.read() if hasattr(arquivo, "read") else b""
    nome = getattr(arquivo, "filename", None) or campo

    def fazer(env):
        site = site_da_empresa(env)
        if not site:
            raise SiteErro("Crie o site antes.")
        definir_imagem_do_site(env, site, campo, nome, None if remover else dados)

    return _agir(request, fazer, "Imagem removida." if remover else "Imagem salva.", DEFINICOES)


@router.get("/site/modelos/{codigo}/previa", response_class=HTMLResponse)
def previa_modelo(request: Request, codigo: str, p: str = ""):
    """Mostra um modelo pronto com o nome, as cores, os produtos e os contatos da empresa, sem gravar nada."""
    if codigo not in SEGMENTOS:
        return HTMLResponse("Modelo não encontrado.", status_code=404)
    env_of, load_context, render, _toast = _web()
    ctx = load_context(request)
    base_previa = f"/site/modelos/{codigo}/previa"
    with env_of(ctx) as env:
        empresa = env["core.company"].browse([env.company_id])
        nome = (empresa.nome_fantasia or empresa.razao_social) if empresa else "Sua empresa"
        site = site_da_empresa(env)
        tema = site.tema if site and isinstance(site.tema, dict) else {"paleta": PALETA_EMPRESA}
        _cab, _rod, paginas = paginas_do_modelo(codigo, nome)
        atual = next((pg for pg in paginas if pg["slug"] == p), paginas[0])
        links = {"/" + pg["slug"]: base_previa + (f"?p={pg['slug']}" if pg["slug"] else "") for pg in paginas}
        menu = [{"rotulo": pg["nome"], "url": links["/" + pg["slug"]], "filhos": []} for pg in paginas]
        extra = preparar(env, atual["blocos"])
        css = _css(env, tema)
        dados = _empresa_site(env)
        whats = _whatsapp(css.get("whatsapp") or "", dados)
    resposta = render(request, "site_publico.html", None,
                      titulo=f"{atual['nome']} · modelo {SEGMENTOS[codigo]['rotulo']} (prévia)", descricao="",
                      palavras="", indexar=False, css=css, cabecalho=[], arvore=atual["blocos"], rodape=[],
                      videos=extra["videos"], vitrines=extra["vitrines"], marca=nome, menu=menu, base="",
                      midia_base="/site/midia", inicio_url=base_previa, envio_base=f"{base_previa}/envio", preview=True,
                      empresa=dados, whatsapp=whats, whatsapp_url=f"https://wa.me/{whats}" if whats else "",
                      links=links)
    resposta.headers["Cache-Control"] = "no-store"
    return resposta


@router.post("/site/modelos/{codigo}/previa/envio/{bloco_id}", response_class=HTMLResponse)
def previa_modelo_envio(request: Request, codigo: str, bloco_id: str, p: str = ""):
    """Formulário (contato, agendamento, reserva, orçamento) enviado na prévia de um modelo: não grava nada.

    O modelo ainda não é site de ninguém, então não há para onde mandar a mensagem. Antes o formulário postava
    para a própria prévia (``action="#/..."``) e caía no 403 do CSRF; agora confirma que funcionaria e volta.
    """
    if codigo not in SEGMENTOS:
        return HTMLResponse("Modelo não encontrado.", status_code=404)
    _env_of, load_context, _render, _toast = _web()
    load_context(request)                                   # só quem está logado vê a prévia
    volta = f"/site/modelos/{codigo}/previa" + (f"?p={urllib.parse.quote(p)}" if p else "")
    return HTMLResponse(
        "<!doctype html><meta charset=utf-8><title>Prévia do modelo</title>"
        "<p>Prévia do modelo: o formulário funciona, mas nada foi enviado nem gravado.</p>"
        "<p>Para receber as mensagens, aplique o modelo no seu site e publique.</p>"
        f'<p><a href="{volta}">Voltar à prévia</a></p>')

@router.post("/site/criar")
def post_criar(request: Request, modelo: str = Form("varejo")):
    return _agir(request, lambda env: criar_site(env, modelo), "Site criado.", "/site")


@router.post("/site/modelo")
def post_modelo(request: Request, modelo: str = Form("varejo")):
    return _agir(request, lambda env: reaplicar_modelo(env, modelo), "Modelo aplicado no rascunho.", "/site")


@router.post("/site/tema")
async def post_tema(request: Request):
    form = await request.form()
    tema = {k: form.get(k) for k in ("paleta", "primaria", "secundaria", "superficie", "texto", "fundo", "fonte",
                                     "raio", "whatsapp")}

    def fazer(env):
        site = site_da_empresa(env)
        if not site:
            raise SiteErro("Crie o site antes de mudar o visual.")
        salvar_layout(env, site, tema)

    return _agir(request, fazer, "Visual salvo.", _volta(form.get("volta")))


@router.post("/site/dominio")
async def post_dominio(request: Request):
    form = await request.form()

    def fazer(env):
        site = site_da_empresa(env)
        if not site:
            raise SiteErro("Crie o site antes de definir o endereço.")
        definir_subdominio(env, site, str(form.get("subdominio") or ""))
        definir_dominio(env, site, str(form.get("dominio") or ""))

    return _agir(request, fazer, "Endereço salvo.", _volta(form.get("volta")))


@router.post("/site/dominio/verificar")
def post_verificar(request: Request, volta: str = Form("/site")):
    _DOMINIOS["em"] = 0
    return _agir(request, lambda env: verificar_dominio(env, site_da_empresa(env)), "Domínio verificado.",
                 _volta(volta))


@router.post("/site/no-ar")
def post_no_ar(request: Request, ligado: str = Form("1"), volta: str = Form("/site")):
    return _agir(request, lambda env: definir_no_ar(env, site_da_empresa(env), ligado == "1"),
                 "O site foi atualizado.", _volta(volta))


@router.post("/site/publicar")
def post_publicar(request: Request, volta: str = Form("/site")):
    """Publica TODAS as páginas ativas (decisão do dono, 24/11/2026). Se o site estava fora do ar, ele volta."""
    destino = volta if volta.startswith("/site") and "//" not in volta else "/site"   # só volta para telas do site
    env_of, load_context, _render, toast = _web()
    ctx = load_context(request)
    try:
        with env_of(ctx) as env:
            n = publicar_site(env)
    except (SiteErro, ValueError) as exc:
        toast(request, "error", str(exc))
    else:
        from .app import plural

        toast(request, "success", f"{plural(n, 'página publicada', 'páginas publicadas')}. O site está no ar.")
    return RedirectResponse(destino, status_code=303)


@router.post("/site/paginas")
async def post_pagina(request: Request):
    form = await request.form()
    nome = str(form.get("nome") or "")
    pai = str(form.get("parent_id") or "") or None
    return _agir(request, lambda env: criar_pagina(env, nome, uuid.UUID(pai) if pai else None), "Página criada.", "/site")


@router.get("/site/paginas/{pid}", response_class=HTMLResponse)
def editor(request: Request, pid: uuid.UUID):
    env_of, load_context, render, _toast = _web()
    ctx = load_context(request)
    try:
        with env_of(ctx) as env:
            pagina = _site_pagina(env, pid)
            site = site_da_empresa(env)
            dados = {
                "pagina": pagina, "paginas": list(paginas_ativas(env, site)),
                "arvore": pagina.rascunho or [], "blocos": BLOCOS,
                "versoes": [{"id": v.id, "numero": v.numero, "motivo": "Publicação" if v.motivo == "publicar" else "Reversão"}
                            for v in versoes(env, pagina)],
            }
    except SiteErro as exc:
        from .app import toast
        toast(request, "error", str(exc))
        return RedirectResponse("/site", status_code=303)
    return render(request, "site_editor.html", ctx, rel_r=_RelMeta(), **dados)


@router.post("/site/paginas/{pid}")
async def post_editor(request: Request, pid: uuid.UUID):
    form = await request.form()

    def fazer(env):
        pagina = _site_pagina(env, pid)
        pai = str(form.get("parent_id") or "")
        atualizar_pagina(
            env, pagina, nome=str(form.get("nome") or ""),
            slug=str(form.get("slug")) if "slug" in form else None,
            # "Dentro de" vazio = na raiz do site (o campo de busca manda o valor vazio)
            parent_id=uuid.UUID(pai) if pai else ("" if "parent_id" in form else None),
            ordem=int(form.get("ordem") or pagina.ordem or 10) if "ordem" in form else None,
            titulo_seo=str(form.get("titulo_seo") or ""), descricao_seo=str(form.get("descricao_seo") or ""),
            palavras_chave=str(form.get("palavras_chave") or ""), indexar=form.get("indexar") == "1",
            no_menu=(form.get("no_menu") == "1") if "no_menu_campo" in form else None)

    return _agir(request, fazer, "Página salva.", f"/site/paginas/{pid}")


@router.put("/site/paginas/{pid}/estrutura")
async def put_estrutura(request: Request, pid: uuid.UUID):
    env_of, load_context, _render, _toast = _web()
    ctx = load_context(request)
    try:
        corpo = await request.json()
    except ValueError:                       # corpo que não é JSON
        corpo = None
    if not isinstance(corpo, dict):
        return JSONResponse({"ok": False, "erro": "Envio inválido: esperado {\"arvore\": [...]}."}, status_code=422)
    try:
        with env_of(ctx) as env:
            salvar_estrutura(env, _site_pagina(env, pid), corpo.get("arvore"))
    except (SiteErro, ValueError) as exc:
        return JSONResponse({"ok": False, "erro": str(exc)}, status_code=422)
    return {"ok": True}


@router.post("/site/paginas/{pid}/publicar")
def post_publicar_pagina(request: Request, pid: uuid.UUID):
    def fazer(env):
        publicar_pagina(env, _site_pagina(env, pid))

    return _agir(request, fazer, "Página publicada. O site está no ar.", f"/site/paginas/{pid}")


@router.post("/site/paginas/{pid}/reverter")
async def post_reverter(request: Request, pid: uuid.UUID):
    form = await request.form()
    vid = str(form.get("versao_id") or "")

    def fazer(env):
        reverter(env, _site_pagina(env, pid), uuid.UUID(vid))

    return _agir(request, fazer, "A página voltou para essa versão.", f"/site/paginas/{pid}")


@router.post("/site/paginas/{pid}/arquivar")
def post_arquivar(request: Request, pid: uuid.UUID):
    return _agir(request, lambda env: arquivar_pagina(env, _site_pagina(env, pid)), "Página excluída.", "/site")


@router.get("/site/paginas/{pid}/preview", response_class=HTMLResponse)
def preview(request: Request, pid: uuid.UUID):
    env_of, load_context, render, _toast = _web()
    ctx = load_context(request)
    try:
        with env_of(ctx) as env:
            pagina = _site_pagina(env, pid)
            site = env["site.site"].browse([pagina.site_id])
            base = f"/s/{site.subdominio}"
            html = _contexto(
                env, site, pagina.rascunho or [], site.tema, site.cabecalho, site.rodape, base=base,
                midia_base="/site/midia", titulo=(pagina.titulo_seo or pagina.nome) + " (prévia)",
                descricao=pagina.descricao_seo or "", palavras=pagina.palavras_chave or "", indexar=False,
                preview=True)
    except SiteErro:                         # página excluída ou de outra empresa: a prévia não existe (não é erro 500)
        return HTMLResponse("Página não encontrada nesta empresa.", status_code=404)
    resposta = render(request, "site_publico.html", None, **html)
    resposta.headers["Cache-Control"] = "no-store"
    return resposta


@router.post("/site/midia")
async def post_midia(request: Request):
    env_of, load_context, _render, _toast = _web()
    ctx = load_context(request)
    form = await request.form()
    arquivo = form.get("arquivo")
    # campo sem arquivo (texto) cai em "Escolha uma imagem", não em erro 500
    dados = await arquivo.read() if hasattr(arquivo, "read") else b""
    nome = getattr(arquivo, "filename", None) or "imagem"
    try:
        with env_of(ctx) as env:
            site = site_da_empresa(env)
            if not site:
                raise SiteErro("Crie o site antes de enviar uma imagem.")
            rec = guardar(env, site, nome, dados)
            ident = str(rec.id)
    except (SiteErro, ValueError) as exc:
        return JSONResponse({"ok": False, "erro": str(exc)}, status_code=422)
    return {"ok": True, "id": ident}


@router.get("/site/midia/{mid}")
def get_midia(request: Request, mid: uuid.UUID):
    env_of, load_context, _render, _toast = _web()
    ctx = load_context(request)
    with env_of(ctx) as env:
        rec = env["site.midia"].browse([mid])
        if not rec or rec.chave.startswith("ecommerce/"):
            return HTMLResponse("Imagem não encontrada.", status_code=404)
        try:
            corpo, mime = ler(rec)
        except SiteErro:
            return HTMLResponse("Imagem não encontrada.", status_code=404)
    return Response(corpo, media_type=mime)


# --------------------------------------------------------------------------- editor de menu
@router.get("/site/menu", response_class=HTMLResponse)
def menu_editor(request: Request):
    env_of, load_context, render, _toast = _web()
    ctx = load_context(request)
    with env_of(ctx) as env:
        site = site_da_empresa(env)
        if not site:
            return RedirectResponse("/site", status_code=303)
        publicadas = {p.id for p in paginas_ativas(env, site) if p.publicado_versao_id}
        itens = [{"item": item, "nivel": nivel, "pagina": bool(item.pagina_id),
                  "publicada": (not item.pagina_id) or item.pagina_id in publicadas,
                  "externo": not (item.url or "/").startswith("/")}
                 for item, nivel in itens_do_editor(env, site)]
    return render(request, "site_menu.html", ctx, site=site, itens=itens, rel_r=_RelMeta())


@router.post("/site/menu")
async def post_menu_novo(request: Request):
    form = await request.form()
    pid = str(form.get("pagina_id") or "")

    def fazer(env):
        tipo = "pagina" if str(form.get("tipo") or "") == "pagina" else "externo"
        adicionar_item_menu(env, str(form.get("rotulo") or ""), tipo=tipo,
                            pagina_id=uuid.UUID(pid) if pid and tipo == "pagina" else None,
                            url=str(form.get("url") or ""))

    return _agir(request, fazer, "Item adicionado ao menu.", "/site/menu")


@router.post("/site/menu/{mid}")
async def post_menu_item(request: Request, mid: uuid.UUID):
    form = await request.form()

    def fazer(env):
        atualizar_item_menu(env, mid, rotulo=str(form.get("rotulo") or ""), ativo=form.get("ativo") == "1",
                            url=str(form.get("url")) if "url" in form else None)

    return _agir(request, fazer, "Menu salvo.", "/site/menu")


@router.post("/site/menu/{mid}/mover")
def post_menu_mover(request: Request, mid: uuid.UUID, acao: str = Form("")):
    return _agir(request, lambda env: mover_item_menu(env, mid, acao), "", "/site/menu")


@router.post("/site/menu/{mid}/excluir")
def post_menu_excluir(request: Request, mid: uuid.UUID):
    return _agir(request, lambda env: excluir_item_menu(env, mid), "Item excluído do menu.", "/site/menu")


@router.get("/s/{chave}/midia/{mid}")
def midia_publica(chave: str, mid: uuid.UUID):
    with db.init_pool().connection() as conn:
        with conn.transaction():
            achou = achar_endereco(conn, chave)
    if not achou:
        return HTMLResponse("Este site não existe.", status_code=404)
    with db.pooled_env(user_id=None, company_id=achou[0], company_ids=[achou[0]]) as env:
        rec = env["site.midia"].browse([mid])
        if not rec or rec.site_id != achou[1] or rec.chave.startswith("ecommerce/"):
            return HTMLResponse("Imagem não encontrada.", status_code=404)
        try:
            corpo, mime = ler(rec)
        except SiteErro:
            return HTMLResponse("Imagem não encontrada.", status_code=404)
    return Response(corpo, media_type=mime, headers={"Cache-Control": "public, max-age=86400"})


def _mensagem_do_form(form) -> str:
    """Agendamento, reserva e orçamento mandam campos extras: viram linhas no começo da mensagem."""
    linhas = []
    for campo, rotulo in CAMPOS_EXTRAS:
        valor = str(form.get(campo) or "").strip()[:200]
        if valor:
            linhas.append(f"{rotulo}: {valor}")
    corpo = str(form.get("mensagem") or "").strip()
    if linhas and corpo:
        return "\n".join(linhas) + "\n\n" + corpo
    return "\n".join(linhas) or corpo


@router.post("/s/{chave}/envio/{bloco_id}")
async def envio_publico(request: Request, chave: str, bloco_id: uuid.UUID):
    form = await request.form()
    if str(form.get("website") or "").strip():
        return HTMLResponse("<!doctype html><meta charset=utf-8><title>Mensagem enviada</title><p>Recebemos sua mensagem.</p>")
    with db.init_pool().connection() as conn:
        with conn.transaction():
            achou = achar_endereco(conn, chave)
    if not achou:
        return HTMLResponse("Este site não existe.", status_code=404)
    try:
        with db.pooled_env(user_id=None, company_id=achou[0], company_ids=[achou[0]]) as env:
            site = env["site.site"].browse([achou[1]])
            registrar_envio(env, site, bloco_id, str(form.get("nome") or ""), str(form.get("email") or ""),
                            _mensagem_do_form(form), request.client.host if request.client else "",
                            telefone=str(form.get("telefone") or ""))
    except (SiteErro, ValueError) as exc:
        return HTMLResponse(f"<!doctype html><meta charset=utf-8><title>Mensagem</title><p>{exc}</p>", status_code=422)
    return HTMLResponse("<!doctype html><meta charset=utf-8><title>Mensagem enviada</title><p>Recebemos sua mensagem.</p>")


# --------------------------------------------------------------------------- SEO técnico
def origem_publica(site) -> str:
    """Endereço oficial do site: o domínio próprio verificado ou o subdomínio em sites.mooduo.app."""
    dominio = (site.dominio_personalizado or "").strip().lower()
    if dominio and site.dominio_status == "verificado":
        return "https://" + dominio
    return f"https://{site.subdominio}.sites.mooduo.app"


def _primeira_midia(*arvores) -> str | None:
    """Primeira imagem do conteúdo (imagem, banner ou galeria), para a prévia nas redes (og:image)."""
    pilha = [a for a in arvores if a]
    while pilha:
        atual = pilha.pop(0)
        if isinstance(atual, list):
            pilha[:0] = atual
        elif isinstance(atual, dict):
            mid = atual.get("midia_id")
            if isinstance(mid, str) and mid:
                return mid
            pilha[:0] = [v for v in atual.values() if isinstance(v, (list, dict))]
    return None


def _seo_publico(site, pagina, versao) -> dict:
    origem = origem_publica(site)
    caminho = pagina.caminho or "/"
    # a imagem escolhida em Definições vale para todas as páginas; sem ela, a primeira imagem da página
    mid = str(site.imagem_social_midia_id) if site.imagem_social_midia_id else _primeira_midia(versao.arvore,
                                                                                             versao.cabecalho)
    return {"canonical": origem + caminho, "og_url": origem + caminho, "og_site": site.nome,
            "og_image": f"{origem}/midia/{mid}" if mid else ""}


def _endereco_do_site(chave: str):
    with db.init_pool().connection() as conn:
        with conn.transaction():
            achou = achar_endereco(conn, chave)
    return achou


def _paginas_do_sitemap(env, site) -> list:
    saida = []
    for pagina in paginas_ativas(env, site):
        if not pagina.publicado_versao_id or not pagina.indexar:
            continue
        versao = env["site.versao"].browse([pagina.publicado_versao_id])
        if not versao:
            continue
        quando = str(versao.criado_em)[:10] if versao.criado_em else ""
        saida.append((pagina.caminho or "/", quando))
    saida.sort(key=lambda x: (x[0] != "/", x[0]))
    return saida


@router.get("/s/{chave}/sitemap.xml")
def sitemap(chave: str):
    """Só páginas publicadas e indexadas. Site fora do ar não tem sitemap."""
    from xml.sax.saxutils import escape

    achou = _endereco_do_site(chave)
    if not achou:
        return Response("Este site não existe.", status_code=404, media_type="text/plain")
    with db.pooled_env(user_id=None, company_id=achou[0], company_ids=[achou[0]]) as env:
        site = env["site.site"].browse([achou[1]])
        if not site or not site.no_ar:
            return Response("Este site não está no ar.", status_code=404, media_type="text/plain")
        origem = origem_publica(site)
        linhas = ['<?xml version="1.0" encoding="UTF-8"?>',
                  '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
        for caminho, quando in _paginas_do_sitemap(env, site):
            item = f"  <url><loc>{escape(origem + caminho)}</loc>"
            if quando:
                item += f"<lastmod>{quando}</lastmod>"
            linhas.append(item + "</url>")
        linhas.append("</urlset>")
    return Response("\n".join(linhas) + "\n", media_type="application/xml",
                    headers={"Cache-Control": "public, max-age=300"})


@router.get("/s/{chave}/robots.txt")
def robots(chave: str):
    """No ar: libera e aponta o sitemap. Fora do ar: pede para não indexar nada."""
    achou = _endereco_do_site(chave)
    if not achou:
        return Response("Este site não existe.", status_code=404, media_type="text/plain")
    with db.pooled_env(user_id=None, company_id=achou[0], company_ids=[achou[0]]) as env:
        site = env["site.site"].browse([achou[1]])
        if not site:
            return Response("Este site não existe.", status_code=404, media_type="text/plain")
        if not site.no_ar:
            corpo = "User-agent: *\nDisallow: /\n"
        else:
            corpo = f"User-agent: *\nAllow: /\n\nSitemap: {origem_publica(site)}/sitemap.xml\n"
    return Response(corpo, media_type="text/plain", headers={"Cache-Control": "public, max-age=300"})


@router.post("/s/{chave}/loja-online/acao")
async def loja_post(request: Request, chave: str):
    from .ecommerce_web import acao_publica

    return await acao_publica(request, chave)


@router.post("/s/{chave}/loja-online/produto/{pid:uuid}/avaliacao")
async def loja_avaliacao(request: Request, chave: str, pid: uuid.UUID):
    from .ecommerce_avaliacoes_web import enviar_publica

    return await enviar_publica(request,chave,pid)


@router.get("/s/{chave}", response_class=HTMLResponse)
def publico_raiz(request: Request, chave: str):
    return _publico(request, chave, "/")


@router.get("/s/{chave}/{caminho:path}", response_class=HTMLResponse)
def publico_caminho(request: Request, chave: str, caminho: str):
    return _publico(request, chave, "/" + caminho)


# Listas com a barra padrão (Páginas, Mensagens, Redirecionamentos): só leitura, em site_listas.py
from .site_listas import router as _listas_router  # noqa: E402
from .portal_web import router as _portal_router  # noqa: E402

router.include_router(_listas_router)
router.include_router(_portal_router)
