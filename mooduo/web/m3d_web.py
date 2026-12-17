"""App Personalizador 3D (mooduo_3d): catálogo (E1), editor, projetos, ajustes salvos e arquivos do motor (E3).

Só existe com o módulo instalado (``ROTAS_SOB_DEMANDA`` em app.py) e ligado na empresa (guarda de módulo do app).
Rotas da §5.4 do plano do Arquiteto. Exportação (E4a): o navegador gera o arquivo e a rota só registra. Administração
(E5a): o construtor de modelos da empresa em /3d/admin/modelos (só o Administrador do 3D; link no Catálogo de modelos,
fora do menu do app.py) e o pacote JSON. Os arquivos do motor saem pré-comprimidos (br/gzip) conforme o Accept-Encoding.
"""

from __future__ import annotations

import uuid
from urllib.parse import unquote

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from starlette.concurrency import run_in_threadpool

from ..addons.mooduo_3d import acesso as A3
from ..addons.mooduo_3d import catalogo as C3
from ..addons.mooduo_3d import construtor as K3
from ..addons.mooduo_3d import editor as E3
from ..addons.mooduo_3d import relevo as L3
from ..addons.mooduo_3d import receitas as R3
from ..orm import AccessError, DomainError
from .app import env_of, load_context, render

router = APIRouter()
E3.pre_comprimir_em_segundo_plano()   # A4 do #361: .br/.gz prontos antes do primeiro usuário depois do deploy
CACHE_LONGO = {"Cache-Control": "private, max-age=31536000, immutable", "X-Content-Type-Options": "nosniff"}


def _uuid(v: str) -> str:
    try:
        return str(uuid.UUID(str(v)))
    except ValueError:
        raise HTTPException(404, "Não encontrado.") from None


def _erro_json(status: int, mensagem: str, erros=None) -> JSONResponse:
    return JSONResponse({"ok": False, "mensagem": mensagem, "erros": erros or []}, status_code=status)


def _json_seguro(ctx, fn):
    """Roda ``fn(env)`` numa transação e traduz os erros do domínio para JSON (422 campo, 403 acesso, 404 não achou,
    400 regra). O erro sai do ``with``: a transação é desfeita e nada fica pela metade."""
    try:
        with env_of(ctx) as env:
            return fn(env)
    except E3.ValoresInvalidos as ex:
        return _erro_json(422, str(ex), ex.erros)
    except AccessError as ex:
        return _erro_json(403, str(ex) or "Sem acesso.")
    except LookupError as ex:
        return _erro_json(404, str(ex) or "Não encontrado.")
    except DomainError as ex:
        return _erro_json(400, str(ex))


async def _corpo(request: Request) -> dict:
    try:
        d = await request.json()
    except ValueError:
        raise HTTPException(400, "JSON inválido.") from None
    if not isinstance(d, dict):
        raise HTTPException(400, "JSON inválido.")
    return d


VISOES = ("kanban", "list")


def _ck(ctx: dict, nome: str) -> str:
    """Nome do cookie da última escolha com o id do usuário (M8 do Design e A8 do Arquiteto no #362). O cookie continua
    sendo do navegador: num computador de caixa usado por várias pessoas, cada uma tem o seu (não vaza dado, só a
    preferência). Desvio aceito no MVP até o núcleo ter preferência por usuário no servidor."""
    return f"{nome}_{str(ctx['user']['id']).replace('-', '')}"


def _lembrar(request: Request, nome: str, valor: str, validos) -> tuple[str, bool]:
    """A URL vence; sem ela, a última escolha (cookie por usuário, ver _ck). (valor, veio da URL)."""
    if valor in validos:
        return valor, True
    guardado = request.cookies.get(nome, "")
    return (guardado if guardado in validos else ""), False


def _guardar(resp, request: Request, **cookies):
    for nome, valor in cookies.items():
        if valor and request.cookies.get(nome) != valor:
            resp.set_cookie(nome, valor, max_age=365 * 86400, httponly=True, samesite="lax", path="/3d")
    return resp


@router.get("/3d", response_class=HTMLResponse)
def inicio(request: Request, q: str = "", escopo: str = "meus", aba: str = "", view: str = ""):
    """/3d abre em Projetos (Design rev 1.4): na última aba e visão; no primeiro acesso, Rascunhos (ou Todos) em Kanban."""
    return projetos(request, q, escopo, aba, view)


@router.get("/3d/modelos", response_class=HTMLResponse)
def catalogo(request: Request, q: str = "", view: str = "", origem: str = "", familia: str = ""):
    ctx = load_context(request)
    with env_of(ctx) as env:
        try:
            modelos = C3.modelos_visiveis(env, q)
        except AccessError:
            raise HTTPException(403, "Sem acesso ao Personalizador 3D.") from None
        admin = A3.e_admin_empresa(env.acesso)
    view, _ = _lembrar(request, _ck(ctx, "m3d_modelos_visao"), view, VISOES)
    view = view or "kanban"
    familias: dict[str, int] = {}
    for m in modelos:
        familias[m["categoria"] or "Sem família"] = familias.get(m["categoria"] or "Sem família", 0) + 1
    origem = origem if origem in ("empresa", "mooduo") else ""
    filtrados = [m for m in modelos if (not origem or m["global"] == (origem == "mooduo"))
                 and (not familia or (m["categoria"] or "Sem família") == familia)]
    resp = render(request, "m3d_catalogo.html", ctx, modelos=filtrados, total=len(modelos), q=(q or "").strip(), admin=admin,
                  view=view, origem=origem, familia=familia, familias=sorted(familias.items()), chave=E3.chave_arquivos())
    return _guardar(resp, request, **{_ck(ctx, "m3d_modelos_visao"): view})


# --------------------------------------------------------------------------- arquivos do motor e da tela
@router.get("/3d/motor/{chave}/{caminho:path}")
def motor_arquivo(request: Request, chave: str, caminho: str):
    load_context(request)
    achado = E3.arquivo_motor(chave, caminho)
    if not achado:
        raise HTTPException(404, "Arquivo do motor não encontrado.")
    return _servir(request, achado)


def _servir(request: Request, achado) -> FileResponse:
    """Versão .br/.gz se o navegador aceitar (Content-Encoding); Vary sempre, para o cache não trocar uma pela outra."""
    arquivo, cod = E3.versao_comprimida(achado[0], request.headers.get("accept-encoding", ""))
    headers = {**CACHE_LONGO, "Vary": "Accept-Encoding"}
    if cod:
        headers["Content-Encoding"] = cod
    return FileResponse(arquivo, media_type=achado[1], headers=headers)


@router.get("/3d/static/{chave}/{nome}")
def estatico(request: Request, chave: str, nome: str):
    load_context(request)
    achado = E3.arquivo_estatico(chave, nome)
    if not achado:
        raise HTTPException(404, "Arquivo não encontrado.")
    return _servir(request, achado)


@router.get("/3d/api/modelos/{modelo_id}/versao/{numero}")
def receita_api(request: Request, modelo_id: str, numero: int):
    ctx = load_context(request)
    mid = _uuid(modelo_id)
    return _json_seguro(ctx, lambda env: JSONResponse({"ok": True, "receita": E3.receita_da_versao(env, mid, numero)}))


# --------------------------------------------------------------------------- editor
def _contexto_editor(env, modelo: dict, valores: dict, projeto: dict | None, variante: dict | None) -> dict:
    receita = modelo["receita"]
    admin = A3.e_administrador(env.acesso)
    ajustes = E3.ajustes(env, modelo["id"])
    casa = next((a for a in ajustes if a["padrao_da_casa"]), None)
    chave = E3.chave_arquivos()
    boot = {
        "modelo": {"id": str(modelo["id"]), "nome": modelo["nome"], "versao": modelo["versao"]},
        "receita": receita, "valores": valores, "padroes": E3.padroes_da_receita(receita),
        "casa": casa["valores"] if casa else None, "ajustes": ajustes, "admin": admin,
        "projeto": {k: v for k, v in projeto.items() if k != "relevo"} if projeto else None, "relevo": (projeto or {}).get("relevo", {}), "variante_id": str(variante["id"]) if variante else (projeto or {}).get("variante_id"),
        "bloqueados": E3.bloqueados(env, receita), "variantes": E3.variantes(env, modelo["id"]), "fontes": list(E3.fontes_disponiveis()),
        "geracao": receita.get("geracao") or "auto", "tempo_limite_ms": E3.TEMPO_LIMITE_MS,
        "limite_auto_ms": E3.LIMITE_AUTO_MS,
        "limites_empresa": E3.limites_empresa(env), "formatos": E3.FORMATOS_EXPORTACAO,
        "motor": f"/3d/motor/{chave}/", "estatico": f"/3d/static/{chave}/",
        "urls": {"criar": "/3d/projetos", "projeto": "/3d/projetos/", "presets": f"/3d/modelos/{modelo['id']}/presets",
                 "excluir_preset": "/3d/presets/", "catalogo": "/3d/modelos"},
    }
    return {"modelo": modelo, "secoes": E3.secoes(env, receita, valores, imagem=E3.permite_relevo(env, modelo, projeto)), "variantes": E3.variantes(env, modelo["id"]),
            "variante_id": boot["variante_id"], "ajustes": ajustes, "projeto": projeto, "admin": admin, "boot": boot,
            "chave": chave}


@router.get("/3d/editor/{modelo_id}", response_class=HTMLResponse)
def editor_novo(request: Request, modelo_id: str, variante: str = ""):
    ctx = load_context(request)
    mid = _uuid(modelo_id)
    with env_of(ctx) as env:
        try:
            modelo = E3.modelo_editor(env, mid)
        except LookupError:
            raise HTTPException(404, "Modelo não encontrado no catálogo.") from None
        except AccessError:
            raise HTTPException(403, "Sem acesso ao Personalizador 3D.") from None
        valores, var = E3.valores_iniciais(env, modelo, variante or None)
        dados = _contexto_editor(env, modelo, valores, None, var)
    return render(request, "m3d_editor.html", ctx, **dados)


# --------------------------------------------------------------------------- projetos
@router.get("/3d/projetos", response_class=HTMLResponse)
def projetos(request: Request, q: str = "", escopo: str = "meus", aba: str = "", view: str = ""):
    """Projetos (Design rev 1.4): abas de situação, Kanban | Lista. Meus projetos (padrão, também para o Administrador)
    ou, só para o Administrador do 3D, Todos da empresa (D27)."""
    ctx = load_context(request)
    view, _ = _lembrar(request, _ck(ctx, "m3d_projetos_visao"), view, VISOES)
    aba, _ = _lembrar(request, _ck(ctx, "m3d_projetos_aba"), aba, tuple(E3.ABAS))
    with env_of(ctx) as env:
        try:
            admin = A3.e_administrador(env.acesso)
            escopo = escopo if escopo in E3.ESCOPOS_PROJETOS and admin else "meus"
            painel = E3.painel_projetos(env, q, escopo=escopo, aba=aba)
        except AccessError:
            raise HTTPException(403, "Sem acesso ao Personalizador 3D.") from None
    view = view or "kanban"
    resp = render(request, "m3d_projetos.html", ctx, painel=painel, q=(q or "").strip(), escopo=escopo, view=view,
                  pode_empresa=admin, chave=E3.chave_arquivos())
    return _guardar(resp, request, **{_ck(ctx, "m3d_projetos_visao"): view, _ck(ctx, "m3d_projetos_aba"): painel["aba"]})


@router.post("/3d/projetos")
async def projeto_criar(request: Request):
    ctx = load_context(request)
    dados = await _corpo(request)
    mid = _uuid(dados.get("modelo_id") or "")

    def criar(env):
        p = E3.criar_projeto(env, E3.modelo_editor(env, mid), dados)
        return JSONResponse({"ok": True, "id": str(p.id), "url": f"/3d/projetos/{p.id}", "estado": "salvo",
                             "estado_rotulo": E3.ESTADOS["salvo"]})
    return _json_seguro(ctx, criar)


@router.get("/3d/projetos/{projeto_id}", response_class=HTMLResponse)
def projeto_abrir(request: Request, projeto_id: str):
    ctx = load_context(request)
    pid = _uuid(projeto_id)
    with env_of(ctx) as env:
        try:
            projeto, modelo = E3.projeto_editor(env, pid)
        except LookupError:
            raise HTTPException(404, "Projeto não encontrado.") from None
        except AccessError:
            raise HTTPException(403, "Sem acesso ao Personalizador 3D.") from None
        valores = {**E3.padroes_da_receita(modelo["receita"]), **projeto["valores"]}
        dados = _contexto_editor(env, modelo, valores, projeto, None)
    resposta = render(request, "m3d_editor.html", ctx, **dados)
    resposta.headers["Cache-Control"] = "private, no-store"
    return resposta


@router.get("/3d/projetos/{projeto_id}/miniatura")
def projeto_miniatura(request: Request, projeto_id: str):
    ctx = load_context(request)
    pid = _uuid(projeto_id)
    with env_of(ctx) as env:
        try:
            achado = E3.miniatura(env, pid)
        except (LookupError, AccessError):
            achado = None
    if not achado:
        raise HTTPException(404, "Sem miniatura.")
    return Response(achado[0], media_type=achado[1],
                    headers={"Cache-Control": "private, no-cache", "X-Content-Type-Options": "nosniff"})


@router.post("/3d/projetos/{projeto_id}/miniatura")
async def projeto_miniatura_salvar(request: Request, projeto_id: str):
    """Miniatura do canvas do editor, tirada ao salvar (PNG/WebP ≤ 50 KB, recodificada em WebP)."""
    ctx = load_context(request)
    pid = _uuid(projeto_id)
    dados = await _corpo_limitado(request, MINIATURA_CORPO_MAX)
    apagar: list = []

    def salvar(env):
        r = E3.salvar_miniatura(env, pid, dados)
        apagar.append(r.pop("_apagar", None))
        return JSONResponse({"ok": True, **r})

    return _apagar_disco_depois(ctx, _json_seguro(ctx, salvar), apagar)


MINIATURA_CORPO_MAX = 64 * 1024   # A3 do #362: acima disto, 413 sem ler o corpo inteiro (a regra de 50 KB fica no editor.py)


async def _corpo_limitado(request: Request, teto: int) -> bytes:
    try:
        declarado = int(request.headers.get("content-length") or 0)
    except ValueError:
        raise HTTPException(400, "Content-Length inválido.") from None
    if declarado > teto:
        raise HTTPException(413, "Miniatura grande demais.")
    partes, total = [], 0
    async for pedaco in request.stream():
        total += len(pedaco)
        if total > teto:
            raise HTTPException(413, "Miniatura grande demais.")
        partes.append(pedaco)
    return b"".join(partes)


@router.post("/3d/projetos/{projeto_id}")
async def projeto_salvar(request: Request, projeto_id: str):
    ctx = load_context(request)
    pid = _uuid(projeto_id)
    dados = await _corpo(request)
    return _json_seguro(ctx, lambda env: JSONResponse({"ok": True, **E3.salvar_projeto(env, pid, dados)}))


@router.get("/3d/projetos/{projeto_id}/exportar", response_class=HTMLResponse)
def projeto_exportar(request: Request, projeto_id: str):
    """Tela (c) da exportação (E4a): o worker gera de novo os valores salvos do projeto e monta o arquivo no navegador."""
    ctx = load_context(request)
    pid = _uuid(projeto_id)
    with env_of(ctx) as env:
        try:
            projeto, modelo = E3.projeto_editor(env, pid)
        except LookupError:
            raise HTTPException(404, "Projeto não encontrado.") from None
        except AccessError:
            raise HTTPException(403, "Sem acesso ao Personalizador 3D.") from None
        receita = modelo["receita"]
        emp = E3.limites_empresa(env)
        chave = E3.chave_arquivos()
        boot = {
            "projeto": {k: v for k, v in projeto.items() if k != "relevo"}, "modelo": {"id": str(modelo["id"]), "nome": modelo["nome"], "versao": modelo["versao"]},
            "receita": receita, "valores": {**E3.padroes_da_receita(receita), **projeto["valores"]},
            "relevo": projeto["relevo"],
            "bloqueados": E3.bloqueados(env, receita), "fontes": list(E3.fontes_disponiveis()), "limites_empresa": emp,
            "caixa_mm": E3.R.caixa_efetiva(receita, emp), "triangulos_max": E3.R.triangulos_efetivo(receita, emp),
            "tempo_limite_ms": E3.TEMPO_LIMITE_MS, "motor": f"/3d/motor/{chave}/",
            "urls": {"registrar": f"/3d/projetos/{pid}/exportacoes", "editor": f"/3d/projetos/{pid}", "catalogo": "/3d/modelos"},
        }
        ultimas = E3.exportacoes(env, pid, 5)
    resposta = render(request, "m3d_exportar.html", ctx, projeto=projeto, modelo=modelo, boot=boot, chave=chave,
                       ultimas=ultimas, formatos=E3.FORMATOS_EXPORTACAO)
    resposta.headers["Cache-Control"] = "private, no-store"
    return resposta


RELEVO_ERROS = {
    "imagem_pequena": "Escolha uma imagem com pelo menos 400 px no lado maior.",
    "imagem_grande": "Use até 4 MB, 4096 px por lado e 8 milhões de pixels.",
    "imagem_animada": "Escolha uma imagem estática, sem animação.",
    "imagem_invalida": "Não consegui ler o arquivo. Use PNG, JPEG ou WebP.",
    "imagem_complexa": "O desenho tem detalhes demais. Use um logo mais simples.",
    "imagem_sem_contorno": "Não encontrei um desenho. Use um fundo transparente ou claro.",
}


@router.api_route("/3d/projetos/{projeto_id}/relevo/{chave}", methods=["POST", "DELETE"])
async def projeto_imagem_relevo(request: Request, projeto_id: str, chave: str):
    ctx = load_context(request)
    pid = _uuid(projeto_id)

    def conferir(env):
        E3.projeto_relevo(env, pid, chave)
        return None

    falha = _json_seguro(ctx, conferir)
    if falha is not None:
        return falha
    anterior = request.headers.get("x-m3d-ativo-anterior", "")
    if anterior and not E3.RE_SHA256.fullmatch(anterior):
        return _erro_json(400, "Referência de imagem inválida.")
    ativo = None
    if request.method == "POST":
        try:
            declarado = int(request.headers.get("content-length") or 0)
        except ValueError:
            return _erro_json(400, "Content-Length inválido.")
        if declarado < 0 or declarado > L3.BYTES_MAX:
            return _erro_json(413, RELEVO_ERROS["imagem_grande"])
        dados = bytearray()
        async for parte in request.stream():
            if len(dados) + len(parte) > L3.BYTES_MAX:
                return _erro_json(413, RELEVO_ERROS["imagem_grande"])
            dados.extend(parte)
        nome = unquote(request.headers.get("x-m3d-arquivo", "")[:1000])
        try:
            ativo = await run_in_threadpool(L3.vetorizar, bytes(dados), nome)
        except L3.ImagemInvalida as ex:
            codigo = str(ex)
            return _erro_json(422, RELEVO_ERROS[codigo], [{"chave": chave, "codigo": codigo}])
    resposta = _json_seguro(ctx, lambda env: JSONResponse({
        "ok": True, **E3.alterar_relevo(env, pid, chave, ativo, anterior)}))
    resposta.headers["Cache-Control"] = "private, no-store"
    return resposta


@router.post("/3d/projetos/{projeto_id}/exportacoes")
async def projeto_exportacao(request: Request, projeto_id: str):
    ctx = load_context(request)
    pid = _uuid(projeto_id)
    dados = await _corpo(request)
    return _json_seguro(ctx, lambda env: JSONResponse({"ok": True, **E3.registrar_exportacao(env, pid, dados)}))


@router.post("/3d/projetos/{projeto_id}/duplicar")
def projeto_duplicar(request: Request, projeto_id: str):
    ctx = load_context(request)
    pid = _uuid(projeto_id)
    with env_of(ctx) as env:
        try:
            novo = E3.duplicar_projeto(env, pid)
        except LookupError:
            raise HTTPException(404, "Projeto não encontrado.") from None
        except AccessError:
            raise HTTPException(403, "Sem acesso ao Personalizador 3D.") from None
        nid = novo.id
    return RedirectResponse(f"/3d/projetos/{nid}", status_code=303)


# --------------------------------------------------------------------------- ajustes salvos (D22)
@router.get("/3d/modelos/{modelo_id}/presets")
def presets(request: Request, modelo_id: str):
    ctx = load_context(request)
    mid = _uuid(modelo_id)
    return _json_seguro(ctx, lambda env: JSONResponse({"ok": True, "ajustes": E3.ajustes(env, mid)}))


@router.post("/3d/modelos/{modelo_id}/presets")
async def preset_salvar(request: Request, modelo_id: str):
    ctx = load_context(request)
    mid = _uuid(modelo_id)
    dados = await _corpo(request)

    def salvar(env):
        r = E3.salvar_ajuste(env, E3.modelo_editor(env, mid), dados)
        return JSONResponse({"ok": True, "ajuste": r, "ajustes": E3.ajustes(env, mid)})
    return _json_seguro(ctx, salvar)


@router.post("/3d/presets/{preset_id}/excluir")
def preset_excluir(request: Request, preset_id: str):
    ctx = load_context(request)
    pid = _uuid(preset_id)

    def excluir(env):
        E3.arquivar_ajuste(env, pid)
        return JSONResponse({"ok": True})
    return _json_seguro(ctx, excluir)


# --------------------------------------------------------------------------- administração: construtor (E5a)
def _admin(ctx, fn):
    """Tela da administração: 403 para quem não é Administrador do 3D, 404 para modelo que não é da empresa."""
    with env_of(ctx) as env:
        try:
            return fn(env)
        except AccessError as ex:
            raise HTTPException(403, str(ex) or "Sem acesso.") from None
        except LookupError:
            raise HTTPException(404, "Modelo não encontrado.") from None


@router.get("/3d/admin/modelos", response_class=HTMLResponse)
def admin_modelos(request: Request, aba: str = "", q: str = "", erro: str = "", aviso: str = ""):
    ctx = load_context(request)
    aba = aba if aba in dict(K3.ABAS) else ""

    def tela(env):
        return render(request, "m3d_admin_modelos.html", ctx, itens=K3.lista(env, aba, q), contagem=K3.contagem(env, q),
                      abas=K3.ABAS, aba=aba, q=(q or "").strip(), erro=erro[:300], aviso=aviso[:300],
                      chave=E3.chave_arquivos())
    return _admin(ctx, tela)


@router.get("/3d/admin/modelos/novo", response_class=HTMLResponse)
def admin_novo(request: Request):
    ctx = load_context(request)

    def tela(env):
        K3.exigir_administrador(env)
        return render(request, "m3d_admin_novo.html", ctx, formas=K3.formas_base(), dados={}, erros={},
                      chave=E3.chave_arquivos())
    return _admin(ctx, tela)


@router.post("/3d/admin/modelos/novo")
async def admin_criar(request: Request):
    ctx = load_context(request)
    form = await request.form()
    dados = {k: str(form.get(k) or "") for k in ("nome", "codigo", "forma")}

    def criar(env):
        try:
            novo = K3.criar(env, dados)
        except E3.ValoresInvalidos as ex:
            erros = {e.get("chave"): e.get("mensagem") for e in ex.erros}
            if "nome" in erros:
                erros["nome"] = "Dê um nome ao modelo."
            if "codigo" in erros and "Já existe" not in str(erros["codigo"]):
                erros["codigo"] = "Use letras minúsculas, números e hífen (ex.: placa-de-porta)."
            resp = render(request, "m3d_admin_novo.html", ctx, formas=K3.formas_base(), dados=dados, erros=erros,
                          chave=E3.chave_arquivos())
            resp.status_code = 422
            return resp
        except DomainError as ex:
            resp = render(request, "m3d_admin_novo.html", ctx, formas=K3.formas_base(), dados=dados,
                          erros={"forma": str(ex)}, chave=E3.chave_arquivos())
            resp.status_code = 422
            return resp
        return RedirectResponse(f"/3d/admin/modelos/{novo['id']}", status_code=303)
    return _admin(ctx, criar)


@router.get("/3d/admin/modelos/{modelo_id}", response_class=HTMLResponse)
def construtor(request: Request, modelo_id: str):
    ctx = load_context(request)
    mid = _uuid(modelo_id)

    def tela(env):
        m = K3.abrir(env, mid)
        esq = R3.esquema()
        chave = E3.chave_arquivos()
        boot = {
            "modelo": {"id": m["id"], "nome": m["nome"], "codigo": m["codigo"], "estado": m["estado"], "base": m["base"],
                       "publicada": bool(m["publicada"])},
            "rascunho": m["rascunho"], "variantes": m["variantes"],
            "esquema": {k: esq[k] for k in ("formas", "operacoes", "limites", "tipos_parametro", "unidades", "secoes",
                                            "chaves_parametro", "fonte_padrao")},
            "fontes": list(E3.fontes_disponiveis()), "limites_empresa": E3.limites_empresa(env),
            "caixa_efetiva": R3.caixa_efetiva(m["rascunho"], E3.limites_empresa(env)) if isinstance(m["rascunho"], dict) else None,
            "tempo_limite_ms": E3.TEMPO_LIMITE_MS, "motor": f"/3d/motor/{chave}/", "estatico": f"/3d/static/{chave}/",
            "urls": {"base": f"/3d/admin/modelos/{m['id']}", "lista": "/3d/admin/modelos"},
        }
        return render(request, "m3d_construtor.html", ctx, m=m, boot=boot, chave=chave)
    return _admin(ctx, tela)


@router.post("/3d/admin/modelos/{modelo_id}/rascunho")
async def construtor_rascunho(request: Request, modelo_id: str):
    ctx = load_context(request)
    mid = _uuid(modelo_id)
    corpo = await _corpo_json_limitado(request, K3.RASCUNHO_BYTES_MAX + 16 * 1024)
    return _json_seguro(ctx, lambda env: JSONResponse({"ok": True, **K3.salvar_rascunho(
        env, mid, corpo.get("rascunho"), corpo.get("base"), corpo.get("nome"))}))


@router.post("/3d/admin/modelos/{modelo_id}/validar")
def construtor_validar(request: Request, modelo_id: str):
    ctx = load_context(request)
    mid = _uuid(modelo_id)
    return _json_seguro(ctx, lambda env: JSONResponse(K3.validar(env, mid)))


@router.post("/3d/admin/modelos/{modelo_id}/publicar")
async def construtor_publicar(request: Request, modelo_id: str):
    ctx = load_context(request)
    mid = _uuid(modelo_id)
    corpo = await _corpo(request)
    return _json_seguro(ctx, lambda env: JSONResponse({"ok": True, **K3.publicar(env, mid, corpo.get("base"))}))


@router.post("/3d/admin/modelos/{modelo_id}/descartar")
def construtor_descartar(request: Request, modelo_id: str):
    ctx = load_context(request)
    mid = _uuid(modelo_id)
    return _json_seguro(ctx, lambda env: (K3.descartar(env, mid), JSONResponse({"ok": True}))[1])


@router.post("/3d/admin/modelos/{modelo_id}/arquivar")
async def construtor_arquivar(request: Request, modelo_id: str):
    ctx = load_context(request)
    mid = _uuid(modelo_id)
    form = await request.form()
    arquivado = str(form.get("arquivado") or "1") != "0"
    _admin(ctx, lambda env: K3.arquivar(env, mid, arquivado))
    return RedirectResponse(f"/3d/admin/modelos/{mid}", status_code=303)


@router.post("/3d/admin/modelos/{modelo_id}/variantes")
async def construtor_variante(request: Request, modelo_id: str):
    ctx = load_context(request)
    mid = _uuid(modelo_id)
    corpo = await _corpo(request)
    return _json_seguro(ctx, lambda env: JSONResponse({"ok": True, "variante": K3.salvar_variante(env, mid, corpo),
                                                       "variantes": K3.variantes(env, mid)}))


@router.post("/3d/admin/modelos/{modelo_id}/variantes/{variante_id}/desativar")
def construtor_variante_desativar(request: Request, modelo_id: str, variante_id: str):
    ctx = load_context(request)
    mid, vid = _uuid(modelo_id), _uuid(variante_id)
    return _json_seguro(ctx, lambda env: (K3.desativar_variante(env, mid, vid),
                                          JSONResponse({"ok": True, "variantes": K3.variantes(env, mid)}))[1])


@router.post("/3d/admin/modelos/{modelo_id}/miniatura")
async def construtor_miniatura(request: Request, modelo_id: str):
    """Miniatura do modelo tirada pelo construtor depois de publicar (a mesma função do visor, enquadrada pela peça)."""
    ctx = load_context(request)
    mid = _uuid(modelo_id)
    dados = await _corpo_limitado(request, MINIATURA_CORPO_MAX)
    apagar: list = []

    def salvar(env):
        r = K3.salvar_miniatura_modelo(env, mid, dados)
        apagar.append(r.pop("_apagar", None))
        return JSONResponse({"ok": True, **r})

    return _apagar_disco_depois(ctx, _json_seguro(ctx, salvar), apagar)


def _apagar_disco_depois(ctx, resp, apagar: list):
    """A18: o arquivo em disco sai numa transação nova, só depois do commit da troca e só se a rota devolveu 200.
    Se o commit tivesse falhado, ``_json_seguro`` nem devolveria 200. Falha aqui não desfaz a miniatura já gravada."""
    if getattr(resp, "status_code", 0) == 200 and apagar and apagar[0]:
        try:
            with env_of(ctx) as env:
                E3.apagar_do_disco_depois_do_commit(env, *apagar[0])
        except Exception:   # noqa: BLE001 - a miniatura já foi trocada; o arquivo que sobrar fica no disco
            pass
    return resp


@router.get("/3d/modelos/{modelo_id}/miniatura")
def modelo_miniatura(request: Request, modelo_id: str):
    ctx = load_context(request)
    mid = _uuid(modelo_id)
    with env_of(ctx) as env:
        achado = K3.miniatura_modelo(env, mid)
    if not achado:
        raise HTTPException(404, "Modelo sem miniatura.")
    return Response(achado[0], media_type=achado[1], headers={"Cache-Control": "private, max-age=300",
                                                              "X-Content-Type-Options": "nosniff"})


async def _corpo_json_limitado(request: Request, teto: int) -> dict:
    import json as _json

    bruto = await _corpo_limitado(request, teto)
    try:
        d = _json.loads(bruto.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise HTTPException(400, "JSON inválido.") from None
    if not isinstance(d, dict):
        raise HTTPException(400, "JSON inválido.")
    return d


@router.get("/3d/admin/pacote/exportar")
def pacote_exportar(request: Request, ids: str = "", aba: str = ""):
    ctx = load_context(request)

    def gerar(env):
        escolhidos = [_uuid(x) for x in ids.split(",") if x.strip()] if ids else \
            [m["id"] for m in K3.lista(env, aba if aba in dict(K3.ABAS) else "")]
        return K3.exportar_pacote(env, escolhidos)
    pacote = _admin(ctx, gerar)
    import json as _json

    nome = "mooduo-3d-pacote.json" if len(pacote["modelos"]) != 1 else f"mooduo-3d-{pacote['modelos'][0]['codigo']}.json"
    return Response(_json.dumps(pacote, ensure_ascii=False, indent=2), media_type="application/json",
                    headers={"Content-Disposition": f'attachment; filename="{nome}"', "X-Content-Type-Options": "nosniff"})


# A26: folga do envelope multipart (boundary, campos) acima do JSON do pacote. O Content-Length é conferido
# antes de request.form(), que leria o corpo inteiro.
PACOTE_CORPO_MAX = K3.PACOTE_BYTES_MAX + 64 * 1024


@router.post("/3d/admin/pacote/importar")
async def pacote_importar(request: Request):
    from urllib.parse import quote

    try:
        declarado = int(request.headers.get("content-length") or 0)
    except ValueError:
        raise HTTPException(400, "Content-Length inválido.") from None
    if declarado > PACOTE_CORPO_MAX:
        raise HTTPException(413, "Pacote grande demais.")
    ctx = load_context(request)
    form = await request.form()
    arquivo = form.get("arquivo")
    como_copia = str(form.get("como_copia") or "") == "1"
    dados = b""
    if arquivo is not None and hasattr(arquivo, "read"):
        dados = await arquivo.read(K3.PACOTE_BYTES_MAX + 1)
    try:
        with env_of(ctx) as env:
            r = K3.importar_pacote(env, K3.ler_pacote(dados), como_copia)
    except AccessError as ex:
        raise HTTPException(403, str(ex) or "Sem acesso.") from None
    except E3.ValoresInvalidos as ex:
        msg = "Pacote recusado: " + "; ".join(str(e.get("mensagem")) for e in ex.erros[:5])
        return RedirectResponse("/3d/admin/modelos?erro=" + quote(msg[:300]), status_code=303)
    except DomainError as ex:
        return RedirectResponse("/3d/admin/modelos?erro=" + quote(str(ex)[:300]), status_code=303)
    n = len(r["criados"])
    aviso = f"{n} modelo{'s' if n != 1 else ''} importado{'s' if n != 1 else ''} como rascunho."
    return RedirectResponse("/3d/admin/modelos?aba=rascunho&aviso=" + quote(aviso), status_code=303)
