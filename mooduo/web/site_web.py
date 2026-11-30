"""Site da empresa: editor (/site/...), pré-visualização e publicação, e o site público (/s/{site}/...).

Só existe com o módulo mooduo_site instalado (guarda por prefixo, como o pet shop).
* Editor: exige login e permissão de Usuário do aplicativo "site". Publicar exige o grupo Administrador.
* Público: sem login. Lê só o publicado (site_publico → empresa → versão da página), com cache por ETag.
"""

from __future__ import annotations

import time
import uuid
from collections import defaultdict, deque

from fastapi import APIRouter, File, Form, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from .. import db
from ..orm import AccessError, Filter

router = APIRouter()

LIMITE_ENVIOS = 5                 # envios do formulário por IP
JANELA_ENVIOS = 600               # em segundos
_envios: dict[str, deque] = defaultdict(deque)


def _web():
    from .app import env_of, load_context, render, toast

    return env_of, load_context, render, toast


def _exigir(env, modelo: str, perm: str) -> None:
    env.acesso.exigir(modelo, perm)


def _pode_publicar(env) -> bool:
    return env.acesso.tem_grupo("site", "Administrador")


def _url_publica(slug: str, pagina: str = "") -> str:
    return f"/s/{slug}/" + (pagina if pagina and pagina != "inicio" else "")


def _valores_do_bloco(bloco) -> dict:
    """Campos do bloco com o que está gravado, para o formulário do editor."""
    from ..addons.mooduo_site import blocos as B

    conteudo = bloco.conteudo or {}
    campos = []
    for c in B.campos(bloco.tipo):
        if c.tipo in ("cartoes", "galeria"):
            continue
        campos.append({"nome": c.nome, "rotulo": c.rotulo, "tipo": c.tipo, "max": c.max,
                       "opcoes": list(c.opcoes), "obrigatorio": c.obrigatorio,
                       "valor": conteudo.get(c.nome, c.max if c.tipo == "inteiro" else "")})
    return {"id": str(bloco.id), "tipo": bloco.tipo, "rotulo": B.ROTULOS[bloco.tipo], "colunas": bloco.colunas,
            "ordem": bloco.ordem, "campos": campos,
            "itens": conteudo.get("itens", []) if bloco.tipo in ("cards", "galeria") else [],
            "imagem_campo": any(c.tipo == "imagem" for c in B.campos(bloco.tipo)),
            "tem_galeria": bloco.tipo == "galeria", "tem_cartoes": bloco.tipo == "cards",
            "min_cartoes": B.CARTOES_MIN, "max_cartoes": B.CARTOES_MAX,
            "tem_colunas": bloco.tipo in ("cards", "galeria", "produtos")}


def _site_da_pagina(env, pagina_id):
    pag = env["site.pagina"].browse([pagina_id])
    return env["site.site"].browse([pag.site_id])


def _pagina_ou_404(env, pid: str):
    rows = list(env["site.pagina"].search(Filter.eq("id", pid), limit=1))
    if not rows:
        raise _nao_achado()
    return rows


def _bloco_ou_404(env, bid: str):
    rows = list(env["site.bloco"].search(Filter.eq("id", bid), limit=1))
    if not rows:
        raise _nao_achado()
    return rows


def _nao_achado():
    from fastapi import HTTPException

    return HTTPException(404, "Não encontrado.")


def _uuid_ou_404(valor: str) -> str:
    try:
        return str(uuid.UUID(valor))
    except (ValueError, TypeError):
        raise _nao_achado() from None


# ---------------------------------------------------------------------------- lista e configuração do site
@router.get("/site", response_class=HTMLResponse)
def lista_sites(request: Request):
    """Lista dos sites da empresa (hoje um por empresa): endereço, situação e páginas."""
    from ..addons.mooduo_site import servico as SV

    env_of, load_context, render, _toast = _web()
    ctx = load_context(request)
    with env_of(ctx) as env:
        _exigir(env, "site.site", "read")
        site = SV.site_da_empresa(env)
        paginas = SV.paginas_do_site(env, site)
        linha = {"id": str(site.id), "nome": site.nome, "endereco": _url_publica(site.slug),
                 "estado": site.estado, "publicado_em": site.publicado_em,
                 "paginas": len(paginas), "publicadas": sum(1 for p in paginas if p.estado == "publicada")}
        return render(request, "site_lista.html", ctx, sites=[linha], pode_publicar=_pode_publicar(env))


@router.get("/site/configurar", response_class=HTMLResponse)
def configurar_form(request: Request):
    from ..addons.mooduo_site import servico as SV

    env_of, load_context, render, _toast = _web()
    ctx = load_context(request)
    with env_of(ctx) as env:
        _exigir(env, "site.site", "write")
        site = SV.site_da_empresa(env)
        from ..addons.mooduo_site import modelos as MO

        return render(request, "site_config.html", ctx, site=site, url_publica=_url_publica(site.slug),
                      pode_publicar=_pode_publicar(env), fontes=MO.FONTES, cantos_opcoes=MO.CANTOS,
                      heros=MO.HEROS)


@router.post("/site/configurar")
def configurar_salvar(request: Request, nome: str = Form(""), endereco: str = Form(""),
                      cor_principal: str = Form(""), cor_apoio: str = Form(""), cor_destaque: str = Form(""),
                      fonte: str = Form("sistema"), cantos: str = Form("arredondado"), hero: str = Form("solido")):
    from ..addons.mooduo_site import blocos as B
    from ..addons.mooduo_site import servico as SV

    env_of, load_context, _render, toast = _web()
    ctx = load_context(request)
    try:
        with env_of(ctx) as env:
            _exigir(env, "site.site", "write")
            site = SV.site_da_empresa(env)
            nome = B.limpar_texto(nome, "Nome do site", 120, obrigatorio=True)
            for rotulo, cor in (("Cor principal", cor_principal), ("Cor de apoio", cor_apoio),
                                ("Cor de destaque", cor_destaque)):
                if not B.HEX_RE.match(str(cor or "")):
                    raise ValueError(f"{rotulo}: escolha uma cor.")
            if fonte not in ("sistema", "serifada", "condensada", "caps") or cantos not in ("arredondado", "reto") \
                    or hero not in ("solido", "gradiente"):
                raise ValueError("Escolha as opções de fonte, cantos e topo da lista.")
            novo = B.slugify(endereco or nome, "site")
            if novo != site.slug:
                if novo in B.RESERVADOS:
                    raise ValueError("Esse endereço é reservado do sistema. Escolha outro.")
                if env.conn.execute("SELECT 1 FROM site_publico WHERE slug = %s AND site_id <> %s",
                                    (novo, site.id)).fetchone():
                    raise ValueError(f"O endereço “{novo}” já é usado por outro site. Escolha outro.")
                env.conn.execute("UPDATE site_publico SET slug = %s WHERE site_id = %s", (novo, site.id))
            site.write({"nome": nome, "slug": novo, "cor_principal": cor_principal, "cor_apoio": cor_apoio,
                        "cor_destaque": cor_destaque, "fonte": fonte, "cantos": cantos, "hero": hero})
        toast(request, "success", "Configurações do site salvas.")
    except (ValueError, AccessError) as exc:
        toast(request, "error", str(exc))
    return RedirectResponse("/site/configurar", status_code=303)


# ---------------------------------------------------------------------------- editor
@router.get("/site/editar", response_class=HTMLResponse)
def editor(request: Request, pagina: str = ""):
    from ..addons.mooduo_site import modelos as MO, servico as SV

    env_of, load_context, render, _toast = _web()
    ctx = load_context(request)
    with env_of(ctx) as env:
        MO.garantir(env)
        site = SV.site_da_empresa(env)
        paginas = SV.paginas_do_site(env, site)
        atual = None
        if pagina:
            atual = _pagina_ou_404(env, _uuid_ou_404(pagina))[0]
        elif paginas:
            atual = paginas[0]
        blocos = [_valores_do_bloco(b) for b in SV.blocos_da_pagina(env, atual)] if atual else []
        modelos = [{"codigo": m.codigo, "nome": m.nome, "descricao": m.descricao or "", "segmento": m.segmento}
                   for m in env["site.modelo"].search(Filter.TRUE, order="nome", limit=50)]
        novos = env["site.contato"].search_count(Filter.eq("estado", "novo"))
        return render(request, "site_editor.html", ctx, site=site, paginas=paginas, pagina=atual, blocos=blocos,
                      modelos=modelos, contatos_novos=novos, pode_publicar=_pode_publicar(env),
                      url_publica=_url_publica(site.slug), publicado=site.estado == "publicado",
                      tipos=[(t, rot) for t, (rot, _c) in _tipos()])


def _tipos():
    from ..addons.mooduo_site import blocos as B

    return B.TIPOS.items()


@router.post("/site/pagina/nova")
async def pagina_nova(request: Request, titulo: str = Form(...)):
    from ..addons.mooduo_site import servico as SV

    env_of, load_context, _render, toast = _web()
    ctx = load_context(request)
    try:
        with env_of(ctx) as env:
            _exigir(env, "site.pagina", "create")
            site = SV.site_da_empresa(env)
            pag = SV.nova_pagina(env, site, titulo.strip()[:120] or "Nova página")
        toast(request, "success", "Página criada. Ela fica em rascunho até você publicar.")
        return RedirectResponse(f"/site/editar?pagina={pag.id}", status_code=303)
    except (ValueError, AccessError) as exc:
        toast(request, "error", str(exc))
        return RedirectResponse("/site/editar", status_code=303)


@router.post("/site/pagina/{pid}/salvar")
async def pagina_salvar(request: Request, pid: str, titulo: str = Form(""), slug: str = Form(""),
                        estado: str = Form("rascunho"), seo_titulo: str = Form(""), seo_descricao: str = Form(""),
                        seo_palavras: str = Form(""), noindex: str = Form(""), imagem_seo: str = Form("")):
    env_of, load_context, _render, toast = _web()
    ctx = load_context(request)
    pid = _uuid_ou_404(pid)
    try:
        with env_of(ctx) as env:
            _exigir(env, "site.pagina", "write")
            pag = _pagina_ou_404(env, pid)[0]
            vals = {"titulo": titulo, "slug": slug or titulo, "estado": estado, "seo_titulo": seo_titulo.strip()[:70],
                    "seo_descricao": seo_descricao.strip()[:300], "seo_palavras": seo_palavras.strip()[:200],
                    "noindex": bool(noindex)}
            if imagem_seo.strip():
                from ..addons.mooduo_site import blocos as B

                iid = B.validar_uuid(imagem_seo)
                if not env["site.imagem"].search(Filter.and_(Filter.eq("id", iid), Filter.eq("site_id", pag.site_id)), limit=1):
                    raise ValueError("Essa imagem não existe neste site.")
                vals["seo_imagem_id"] = iid
            else:
                vals["seo_imagem_id"] = None
            pag.write(vals)
        toast(request, "success", "Página salva.")
    except (ValueError, AccessError) as exc:
        toast(request, "error", str(exc))
    return RedirectResponse(f"/site/editar?pagina={pid}", status_code=303)


@router.post("/site/pagina/{pid}/bloco")
async def bloco_novo(request: Request, pid: str, tipo: str = Form(...)):
    from ..addons.mooduo_site import servico as SV

    env_of, load_context, _render, toast = _web()
    ctx = load_context(request)
    pid = _uuid_ou_404(pid)
    try:
        with env_of(ctx) as env:
            _exigir(env, "site.bloco", "create")
            SV.novo_bloco(env, _pagina_ou_404(env, pid)[0], tipo)
        toast(request, "success", "Bloco adicionado. Preencha e salve.")
    except (ValueError, AccessError) as exc:
        toast(request, "error", str(exc))
    return RedirectResponse(f"/site/editar?pagina={pid}", status_code=303)


async def _dados_do_formulario(request: Request, bloco) -> dict:
    """Campos do bloco vindos do formulário. Cards e galeria têm regras próprias (linhas e legendas)."""
    from ..addons.mooduo_site import blocos as B

    form = await request.form()
    dados = {}
    for c in B.campos(bloco.tipo):
        if c.tipo == "cartoes":
            dados[c.nome] = [{"icone": form.get(f"cartao_icone_{i}", ""), "titulo": form.get(f"cartao_titulo_{i}", ""),
                              "texto": form.get(f"cartao_texto_{i}", "")} for i in range(B.CARTOES_MAX)]
        elif c.tipo == "galeria":
            atuais = (bloco.conteudo or {}).get("itens", [])
            dados[c.nome] = [{"imagem": it["imagem"], "legenda": form.get(f"legenda_{i}", it.get("legenda", ""))}
                             for i, it in enumerate(atuais)]
        else:
            dados[c.nome] = form.get(c.nome, "")
    return dados


@router.post("/site/bloco/{bid}/salvar")
async def bloco_salvar(request: Request, bid: str):
    from ..addons.mooduo_site import servico as SV

    env_of, load_context, _render, toast = _web()
    ctx = load_context(request)
    bid = _uuid_ou_404(bid)
    form = await request.form()
    pagina_id = ""
    try:
        with env_of(ctx) as env:
            _exigir(env, "site.bloco", "write")
            bloco = _bloco_ou_404(env, bid)[0]
            pagina_id = str(bloco.pagina_id)
            site = _site_da_pagina(env, bloco.pagina_id)
            dados = await _dados_do_formulario(request, bloco)
            SV.salvar_bloco(env, site, bloco, form.get("colunas", bloco.colunas), dados)
        toast(request, "success", "Bloco salvo.")
    except (ValueError, AccessError) as exc:
        toast(request, "error", str(exc))
    return RedirectResponse(f"/site/editar?pagina={pagina_id}", status_code=303)


@router.post("/site/bloco/{bid}/mover")
def bloco_mover(request: Request, bid: str, direcao: str = Form(...)):
    env_of, load_context, _render, toast = _web()
    ctx = load_context(request)
    bid = _uuid_ou_404(bid)
    pagina_id = ""
    with env_of(ctx) as env:
        _exigir(env, "site.bloco", "write")
        bloco = _bloco_ou_404(env, bid)[0]
        pagina_id = str(bloco.pagina_id)
        lista = list(env["site.bloco"].search(Filter.eq("pagina_id", bloco.pagina_id), order="ordem, id", limit=500))
        i = next(n for n, b in enumerate(lista) if b.id == bloco.id)
        j = i - 1 if direcao == "cima" else i + 1
        if 0 <= j < len(lista):
            for n, item in enumerate(lista, start=1):      # renumera a página (evita ordens empatadas) e troca os dois
                item.write({"ordem": n * 10})
            lista[i].write({"ordem": (j + 1) * 10})
            lista[j].write({"ordem": (i + 1) * 10})
    return RedirectResponse(f"/site/editar?pagina={pagina_id}", status_code=303)


@router.post("/site/bloco/{bid}/excluir")
def bloco_excluir(request: Request, bid: str):
    env_of, load_context, _render, toast = _web()
    ctx = load_context(request)
    bid = _uuid_ou_404(bid)
    pagina_id = ""
    try:
        with env_of(ctx) as env:
            _exigir(env, "site.bloco", "unlink")
            bloco = _bloco_ou_404(env, bid)[0]
            pagina_id = str(bloco.pagina_id)
            bloco.unlink()
        toast(request, "success", "Bloco excluído.")
    except AccessError as exc:
        toast(request, "error", str(exc))
    return RedirectResponse(f"/site/editar?pagina={pagina_id}", status_code=303)


@router.post("/site/bloco/{bid}/imagem")
async def bloco_imagem(request: Request, bid: str, campo: str = Form(...), arquivo: UploadFile = File(...)):
    """Envia uma imagem para o site e a põe no campo (ou acrescenta à galeria)."""
    from ..addons.mooduo_site import blocos as B
    from ..addons.mooduo_site import servico as SV

    env_of, load_context, _render, toast = _web()
    ctx = load_context(request)
    bid = _uuid_ou_404(bid)
    pagina_id = ""
    try:
        with env_of(ctx) as env:
            _exigir(env, "site.imagem", "create")
            bloco = _bloco_ou_404(env, bid)[0]
            pagina_id = str(bloco.pagina_id)
            site = _site_da_pagina(env, bloco.pagina_id)
            img = SV.guardar_imagem(env, site, arquivo.filename or "imagem", await arquivo.read())
            conteudo = dict(bloco.conteudo or {})
            if campo == "galeria" and bloco.tipo == "galeria":
                itens = list(conteudo.get("itens", []))
                if len(itens) >= B.GALERIA_MAX:
                    raise ValueError(f"A galeria aceita no máximo {B.GALERIA_MAX} imagens.")
                itens.append({"imagem": str(img.id), "legenda": ""})
                conteudo["itens"] = itens
            elif campo == "imagem" and any(c.nome == "imagem" for c in B.campos(bloco.tipo)):
                conteudo["imagem"] = str(img.id)
            else:
                raise ValueError("Este bloco não tem campo de imagem.")
            SV.salvar_bloco(env, site, bloco, bloco.colunas, conteudo)
        toast(request, "success", "Imagem enviada.")
    except (ValueError, AccessError) as exc:
        toast(request, "error", str(exc))
    return RedirectResponse(f"/site/editar?pagina={pagina_id}", status_code=303)


@router.post("/site/bloco/{bid}/galeria/{i}/remover")
async def galeria_remover(request: Request, bid: str, i: int):
    from ..addons.mooduo_site import servico as SV

    env_of, load_context, _render, toast = _web()
    ctx = load_context(request)
    bid = _uuid_ou_404(bid)
    pagina_id = ""
    try:
        with env_of(ctx) as env:
            _exigir(env, "site.bloco", "write")
            bloco = _bloco_ou_404(env, bid)[0]
            pagina_id = str(bloco.pagina_id)
            site = _site_da_pagina(env, bloco.pagina_id)
            conteudo = dict(bloco.conteudo or {})
            itens = list(conteudo.get("itens", []))
            if 0 <= i < len(itens):
                del itens[i]
            conteudo["itens"] = itens
            SV.salvar_bloco(env, site, bloco, bloco.colunas, conteudo)
    except (ValueError, AccessError) as exc:
        toast(request, "error", str(exc))
    return RedirectResponse(f"/site/editar?pagina={pagina_id}", status_code=303)


@router.post("/site/publicar")
def publicar(request: Request):
    from ..addons.mooduo_site import servico as SV

    env_of, load_context, _render, toast = _web()
    ctx = load_context(request)
    try:
        with env_of(ctx) as env:
            if not _pode_publicar(env):
                raise AccessError("Só quem é administrador do site pode publicar. Peça ao administrador.")
            site = SV.site_da_empresa(env)
            res = SV.publicar(env, site)
        toast(request, "success", f"Site publicado: {res['paginas']} página(s), {res['versoes_novas']} versão(ões) nova(s).")
    except (ValueError, AccessError) as exc:
        toast(request, "error", str(exc))
    return RedirectResponse("/site/editar", status_code=303)


@router.get("/site/modelo/{codigo}", response_class=HTMLResponse)
def modelo_assistente(request: Request, codigo: str):
    """Antes de criar o site, o assistente pergunta: marca, cores e o que o site oferece."""
    from ..addons.mooduo_site import blocos as B
    from ..addons.mooduo_site import modelos as MO
    from ..addons.mooduo_site import servico as SV

    env_of, load_context, render, _toast = _web()
    ctx = load_context(request)
    if codigo not in MO.PERGUNTAS_POR_MODELO:
        raise _nao_achado()
    with env_of(ctx) as env:
        _exigir(env, "site.pagina", "create")
        MO.garantir(env)
        site = SV.site_da_empresa(env)
        empresa = env["core.company"].browse([env.company_id])
        modelo = env["site.modelo"].search(Filter.eq("codigo", codigo), limit=1)
        tema = modelo.dados.get("tema") or {}
        empresa_cor = B.validar_cor(empresa.report_cor_primaria, "") or None
        principal = empresa_cor or B.validar_cor(tema.get("cor_principal"), "#0062CC")
        destaque = B.validar_cor(tema.get("cor_destaque"), "#0062CC")
        return render(request, "site_modelo.html", ctx, modelo=modelo, codigo=codigo,
                      perguntas=[(k, MO.PERGUNTAS[k]) for k in MO.PERGUNTAS_POR_MODELO[codigo]],
                      tem_logo=bool(empresa.logo), nome_empresa=empresa.nome_fantasia or empresa.razao_social,
                      cor_principal=principal, cor_destaque=destaque,
                      amostras_principal=_amostras(
                          (empresa_cor, "Cor da empresa") if empresa_cor else (tema.get("cor_principal"), "Cor do modelo"),
                          principal),
                      amostras_destaque=_amostras((tema.get("cor_destaque"), "Cor do modelo"), destaque),
                      url_publica=_url_publica(site.slug))


@router.post("/site/modelo/aplicar")
async def modelo_aplicar(request: Request):
    """Cria o site do modelo com as respostas do assistente."""
    from ..addons.mooduo_site import blocos as B
    from ..addons.mooduo_site import modelos as MO
    from ..addons.mooduo_site import servico as SV

    env_of, load_context, _render, toast = _web()
    ctx = load_context(request)
    form = await request.form()
    codigo = str(form.get("codigo") or "")
    try:
        if codigo not in MO.PERGUNTAS_POR_MODELO:
            raise ValueError("Modelo não encontrado.")
        perguntas = MO.PERGUNTAS_POR_MODELO[codigo]
        cor_p, cor_d = str(form.get("cor_principal") or ""), str(form.get("cor_destaque") or "")
        for rotulo, cor in (("Cor principal", cor_p), ("Cor de destaque", cor_d)):
            if not B.HEX_RE.match(cor):
                raise ValueError(f"{rotulo}: escolha uma cor.")
        with env_of(ctx) as env:
            _exigir(env, "site.pagina", "create")
            MO.garantir(env)
            site = SV.site_da_empresa(env)
            empresa = env["core.company"].browse([env.company_id])
            marca = "logo" if (form.get("marca") == "logo" and empresa.logo) else "nome"
            sim = lambda k: k in perguntas and form.get(k) == "sim"  # noqa: E731
            escolhas = {"marca": marca, "cor_principal": cor_p, "cor_destaque": cor_d,
                        "vende_pelo_site": sim("produtos"), "agendamento": sim("agendamento"),
                        "orcamento": sim("orcamento"), "mostrar_whatsapp": sim("whatsapp")}
            n = SV.aplicar_modelo(env, site, codigo, escolhas)
        toast(request, "success", f"Site criado com as suas escolhas: {n} página(s) em rascunho. Revise e publique.")
    except (ValueError, AccessError) as exc:
        toast(request, "error", str(exc))
    return RedirectResponse("/site/editar", status_code=303)


@router.get("/site/previa/{pid}", response_class=HTMLResponse)
def previa(request: Request, pid: str):
    """Pré-visualização: a página como está no rascunho, com o mesmo template do público (só para quem edita)."""
    from ..addons.mooduo_site import publico as PB
    from ..addons.mooduo_site import servico as SV

    env_of, load_context, render, _toast = _web()
    ctx = load_context(request)
    pid = _uuid_ou_404(pid)
    with env_of(ctx) as env:
        _exigir(env, "site.pagina", "read")
        pag = _pagina_ou_404(env, pid)[0]
        site = env["site.site"].browse([pag.site_id])
        empresa = env["core.company"].browse([env.company_id])
        blocos_raw = SV.blocos_da_pagina(env, pag)
        dados = SV._foto_da_pagina(pag, blocos_raw)
        blocos = PB.montar_blocos(env, site, empresa, dados)
        paginas = [(p.slug, p.titulo) for p in PB.paginas_publicadas(env, site)]
        return render(request, "site_publico.html", None, site=site, empresa=empresa, pagina=dados, blocos=blocos,
                      previa=True, base="", menu=paginas, slug_pagina=pag.slug, pagina_id=str(pag.id),
                      canonical="", seo={"titulo": dados["seo"]["titulo"] or pag.titulo,
                                         "descricao": dados["seo"]["descricao"], "palavras": "", "noindex": True},
                      enviado=False, logo=bool(empresa.logo) and site.marca == 'logo', imagem_og="", sucesso=_sucesso(blocos_raw),
                      **_aparencia(site, empresa))


@router.get("/site/contatos", response_class=HTMLResponse)
def contatos(request: Request):
    env_of, load_context, render, _toast = _web()
    ctx = load_context(request)
    with env_of(ctx) as env:
        _exigir(env, "site.contato", "read")
        lista = env["site.contato"].search(Filter.TRUE, order="criado_em desc, id", limit=200)
        itens = [{"id": str(c.id), "nome": c.nome, "contato": c.contato, "mensagem": c.mensagem, "origem": c.origem or "",
                  "criado_em": c.criado_em, "estado": c.estado, "resposta": c.resposta_estado,
                  "erro": c.resposta_erro or ""} for c in lista]
        return render(request, "site_contatos.html", ctx, contatos=itens)


@router.post("/site/contatos/{cid}/lido")
def contato_lido(request: Request, cid: str):
    env_of, load_context, _render, _toast = _web()
    ctx = load_context(request)
    cid = _uuid_ou_404(cid)
    with env_of(ctx) as env:
        _exigir(env, "site.contato", "write")
        rows = list(env["site.contato"].search(Filter.eq("id", cid), limit=1))
        for contato_rec in rows:
            contato_rec.write({"estado": "lido"})
    return RedirectResponse("/site/contatos", status_code=303)


# ---------------------------------------------------------------------------- público
PRESETS_COR = [("#1F5A3D", "Verde"), ("#F5D90A", "Amarelo"), ("#1B2A3A", "Azul-marinho"),
               ("#0062CC", "Azul"), ("#E0457B", "Rosa"), ("#D9480F", "Laranja"),
               ("#111111", "Preto"), ("#6B7280", "Cinza")]


def _amostras(primeira: tuple | None, atual: str) -> list[tuple[str, str]]:
    """Amostras de cor para escolher: a primeira (cor da empresa ou do modelo) e as predefinidas, sem repetir."""
    lista = [primeira] if primeira else []
    lista += [p for p in PRESETS_COR if p[0].lower() not in {c.lower() for c, _r in lista}]
    if atual.lower() not in {c.lower() for c, _r in lista}:
        lista.insert(0, (atual, "Cor atual"))
    return lista


def _texto_sobre(cor: str) -> str:
    """Cor do texto em cima de um botão: escuro em fundo claro, branco em fundo escuro (contraste)."""
    r, g, b = (int(cor[i:i + 2], 16) for i in (1, 3, 5))
    return "#111111" if (0.299 * r + 0.587 * g + 0.114 * b) > 150 else "#FFFFFF"


def _aparencia(site, empresa) -> dict:
    """Cores, fonte, cantos e topo que o público vê. Valor fora da lista ou do formato hex volta ao padrão."""
    from ..addons.mooduo_site import blocos as B

    cor = B.validar_cor(site.cor_principal, "#0062CC")
    fonte = site.fonte if site.fonte in ("sistema", "serifada", "condensada", "caps") else "sistema"
    cantos = site.cantos if site.cantos in ("arredondado", "reto") else "arredondado"
    hero = site.hero if site.hero in ("solido", "gradiente") else "solido"
    return {"cor": cor, "apoio": B.validar_cor(site.cor_apoio, "#E5F0FC"),
            "destaque": B.validar_cor(site.cor_destaque, cor), "fundo": B.validar_cor(site.cor_fundo, "#FFFFFF"),
            "texto": B.validar_cor(site.cor_texto, "#1D1D1F"), "botao_texto": _texto_sobre(cor),
            "fonte": fonte, "cantos": cantos, "hero": hero,
            "empresa_nome": empresa.nome_fantasia or empresa.razao_social or site.nome}


def _sucesso(blocos_raw) -> str:
    for b in blocos_raw:
        if b.tipo == "contato":
            return (b.conteudo or {}).get("sucesso", "") or "Recebemos sua mensagem. Obrigado!"
    return "Recebemos sua mensagem. Obrigado!"


def _abrir_publico(slug: str):
    """Empresa e site a partir do endereço público, num ambiente sem usuário (só leitura do publicado)."""
    from ..addons.mooduo_site import publico as PB

    with db.init_pool().connection() as conn:
        achado = PB.resolver_site(conn, slug)
    if achado is None:
        return None
    return achado


def _nao_encontrado_html() -> HTMLResponse:
    return HTMLResponse("<h1>Página não encontrada</h1><p>Este endereço não existe ou não está publicado.</p>",
                        status_code=404)


def _cabecalhos_cache(response: Response, etag: str) -> None:
    response.headers["ETag"] = etag
    response.headers["Cache-Control"] = "public, max-age=300"


@router.get("/s/{slug}/imagem/{iid}")
def imagem_publica(slug: str, iid: str):
    achado = _abrir_publico(slug)
    if achado is None:
        return _nao_encontrado_html()
    cid, sid = achado
    try:
        iid = str(uuid.UUID(iid))
    except ValueError:
        return _nao_encontrado_html()
    with db.pooled_env(user_id=None, company_id=cid, company_ids=[cid]) as env:
        rows = env["site.imagem"].search(Filter.and_(Filter.eq("id", iid), Filter.eq("site_id", sid)), limit=1)
        if not rows:
            return _nao_encontrado_html()
        dados = bytes(rows.dados)
    resp = Response(content=dados, media_type="image/jpeg")
    resp.headers["Cache-Control"] = "public, max-age=86400"
    return resp


@router.get("/s/{slug}/logo")
def logo_publico(slug: str):
    achado = _abrir_publico(slug)
    if achado is None:
        return _nao_encontrado_html()
    cid, _sid = achado
    with db.pooled_env(user_id=None, company_id=cid, company_ids=[cid]) as env:
        empresa = env["core.company"].browse([cid])
        dados = bytes(empresa.logo) if empresa.logo else b""
    if not dados:
        return _nao_encontrado_html()
    tipo = "image/png" if dados[:4] == b"\x89PNG" else "image/jpeg"
    resp = Response(content=dados, media_type=tipo)
    resp.headers["Cache-Control"] = "public, max-age=86400"
    return resp


@router.get("/s/{slug}/robots.txt")
def robots_publico(request: Request, slug: str):
    if _abrir_publico(slug) is None:
        return _nao_encontrado_html()
    base = str(request.base_url).rstrip("/")
    corpo = f"User-agent: *\nAllow: /\n\nSitemap: {base}/s/{slug}/sitemap.xml\n"
    return Response(content=corpo, media_type="text/plain; charset=utf-8")


@router.get("/s/{slug}/sitemap.xml")
def sitemap_publico(request: Request, slug: str):
    from xml.sax.saxutils import escape

    from ..addons.mooduo_site import publico as PB

    achado = _abrir_publico(slug)
    if achado is None:
        return _nao_encontrado_html()
    cid, sid = achado
    base = str(request.base_url).rstrip("/")
    with db.pooled_env(user_id=None, company_id=cid, company_ids=[cid]) as env:
        site = env["site.site"].browse([sid])
        if site.estado != "publicado":
            return _nao_encontrado_html()
        itens = PB.sitemap_entradas(env, site)
    linhas = []
    for it in itens:
        loc = f"{base}/s/{slug}/" + ("" if it["slug"] == "inicio" else it["slug"])
        data = it["data"].strftime("%Y-%m-%d") if it["data"] else ""
        linhas.append(f"  <url><loc>{escape(loc)}</loc>" + (f"<lastmod>{data}</lastmod>" if data else "") + "</url>")
    corpo = ('<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
             + "\n".join(linhas) + "\n</urlset>\n")
    return Response(content=corpo, media_type="application/xml")


@router.get("/s/{slug}/", response_class=HTMLResponse)
def home_publica(request: Request, slug: str):
    return _pagina_publica(request, slug, "inicio")


@router.get("/s/{slug}/{pagina}", response_class=HTMLResponse)
def pagina_publica(request: Request, slug: str, pagina: str):
    return _pagina_publica(request, slug, pagina)


def _pagina_publica(request: Request, slug: str, pagina_slug: str):
    from ..addons.mooduo_site import publico as PB

    _env_of, _lc, render, _toast = _web()
    achado = _abrir_publico(slug)
    if achado is None:
        return _nao_encontrado_html()
    cid, sid = achado
    with db.pooled_env(user_id=None, company_id=cid, company_ids=[cid]) as env:
        site = env["site.site"].browse([sid])
        if site.estado != "publicado":
            return _nao_encontrado_html()
        if pagina_slug == "inicio":
            par = PB.pagina_inicial(env, site)
        else:
            par = PB.pagina_publica(env, site, pagina_slug)
        if par is None:
            return _nao_encontrado_html()
        pag, versao = par
        etag = f'"{versao.id}-{versao.numero}"'
        if request.headers.get("if-none-match") == etag:
            resp = Response(status_code=304)
            _cabecalhos_cache(resp, etag)
            return resp
        empresa = env["core.company"].browse([cid])
        dados = versao.dados
        blocos = PB.montar_blocos(env, site, empresa, dados)
        menu = [(p.slug, p.titulo) for p, _v in PB.paginas_publicadas(env, site)]
        seo = dados.get("seo", {})
        imagem_og = f"/s/{slug}/imagem/{seo['imagem']}" if seo.get("imagem") else ""
        base = str(request.base_url).rstrip("/")
        canonical = f"{base}/s/{slug}/" + ("" if pag.slug == "inicio" else pag.slug)
        enviado = request.query_params.get("enviado") == "1"
        sucesso = _sucesso_da_versao(dados)
        resp = render(request, "site_publico.html", None, site=site, empresa=empresa, pagina=dados, blocos=blocos,
                      previa=False, base=base, menu=menu, slug_pagina=pag.slug, pagina_id=str(pag.id),
                      canonical=canonical, seo={"titulo": seo.get("titulo") or dados.get("titulo", ""),
                                                 "descricao": seo.get("descricao", ""),
                                                 "palavras": seo.get("palavras", ""),
                                                 "noindex": bool(seo.get("noindex") or pag.noindex)},
                      enviado=enviado, logo=bool(empresa.logo) and site.marca == 'logo', imagem_og=imagem_og, sucesso=sucesso,
                      **_aparencia(site, empresa))
    _cabecalhos_cache(resp, etag)
    return resp


def _sucesso_da_versao(dados: dict) -> str:
    for b in dados.get("blocos", []):
        if b["tipo"] == "contato":
            return (b.get("conteudo") or {}).get("sucesso", "") or "Recebemos sua mensagem. Obrigado!"
    return "Recebemos sua mensagem. Obrigado!"


def _limite_de_envios(ip: str) -> bool:
    agora = time.time()
    fila = _envios[ip]
    while fila and agora - fila[0] > JANELA_ENVIOS:
        fila.popleft()
    if len(fila) >= LIMITE_ENVIOS:
        return False
    fila.append(agora)
    return True


@router.post("/s/{slug}/enviar")
async def enviar_contato(request: Request, slug: str, pagina: str = Form(""), nome: str = Form(""),
                         contato: str = Form(""), documento: str = Form(""), mensagem: str = Form(""),
                         aceite: str = Form(""), site_extra: str = Form("")):
    """Formulário do site: cria o contato e o cliente (sem duplicar), e dispara a resposta e o aviso."""
    from ..addons.mooduo_site import contato as CT
    from ..addons.mooduo_site import publico as PB

    _env_of, _lc, _render, toast = _web()
    achado = _abrir_publico(slug)
    if achado is None:
        return _nao_encontrado_html()
    cid, sid = achado
    volta = f"/s/{slug}/" + ("" if pagina in ("", "inicio") else pagina)
    if site_extra.strip():                             # campo oculto preenchido: robô. Finge que deu certo.
        return RedirectResponse(volta, status_code=303)
    ip = request.client.host if request.client else "?"
    if not _limite_de_envios(ip):
        toast(request, "error", "Muitas mensagens em pouco tempo. Tente de novo daqui a alguns minutos.")
        return RedirectResponse(volta, status_code=303)
    try:
        with db.pooled_env(user_id=None, company_id=cid, company_ids=[cid]) as env:
            site = env["site.site"].browse([sid])
            if site.estado != "publicado" or PB.pagina_publica(env, site, pagina or "inicio") is None:
                return _nao_encontrado_html()
            empresa = env["core.company"].browse([cid])
            reg, _parceiro = CT.registrar_contato(env, site, nome=nome, contato=contato, mensagem=mensagem,
                                                  documento=documento, aceite=bool(aceite),
                                                  origem=pagina or "inicio")
            nome_empresa = empresa.nome_fantasia or empresa.razao_social
            CT.confirmar_visitante(env, site, reg, nome_empresa)
            CT.avisar_empresa(env, reg, empresa.email or "")
            par = PB.pagina_publica(env, site, pagina or "inicio") or PB.pagina_inicial(env, site)
            msg = _sucesso_da_versao(par[1].dados) if par else "Recebemos sua mensagem. Obrigado!"
        toast(request, "success", msg)
    except ValueError as exc:
        toast(request, "error", str(exc))
    return RedirectResponse(volta, status_code=303)
