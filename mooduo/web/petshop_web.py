"""Pet shop: telas próprias do aplicativo (pets, atendimentos de banho e tosa e avisos do dia).

Só existem com o módulo instalado. Elas mostram só o que é do pet shop: nada de veículo, equipamento ou oficina.
"""

from __future__ import annotations

from mooduo import clock
import uuid

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from ..orm import Filter

router = APIRouter()
SITUACOES_ORDEM = ("Aberta", "Em atendimento", "Pronta", "Fechada")


def _web():
    from .app import env_of, load_context, render

    return env_of, load_context, render


def _sem_acento(txt) -> str:
    import unicodedata as _u
    return "".join(c for c in _u.normalize("NFD", str(txt or "")) if _u.category(c) != "Mn").lower()


def _casa(q: str, campos) -> bool:
    """Busca da lista: todas as palavras digitadas precisam aparecer em algum campo (sem acento, sem caixa)."""
    termos = _sem_acento(q).split()
    if not termos:
        return True
    texto = " ".join(_sem_acento(c) for c in campos)
    return all(term in texto for term in termos)


def _ids_pet(env) -> list:
    from ..orm import Filter

    return [t.id for t in env["svc.ativo_tipo"].search(Filter.eq("codigo", "pet"), limit=20)]


def _ids_banho(env) -> list:
    from ..orm import Filter

    return [t.id for t in env["svc.tipo"].search(Filter.eq("codigo", "petshop"), limit=20)]


@router.get("/petshop/pets")
def pets_pagina():
    """Pets agora é a lista padrão de Ativos, filtrada pelo pet shop."""
    return RedirectResponse("/servicos/ativos?app=petshop", status_code=303)


@router.get("/petshop/pets/novo")
def pets_novo(request: Request):
    """Novo pet: abre o cadastro de ativo já com o tipo Pet."""
    env_of, load_context, _render = _web()
    ctx = load_context(request)
    with env_of(ctx) as env:
        tipos = _ids_pet(env)
    tipo = f"&tipo_id={tipos[0]}" if tipos else ""
    return RedirectResponse(f"/servicos/ativos/novo?app=petshop{tipo}", status_code=303)


@router.get("/petshop/atendimentos")
def atendimentos_pagina():
    """Banho e tosa e consultas agora são a lista padrão de ordens de serviço, filtrada pelo pet shop."""
    return RedirectResponse("/servicos?app=petshop", status_code=303)


@router.get("/petshop/avisos", response_class=HTMLResponse)
def avisos_pagina(request: Request, q: str = ""):
    from ..addons.mooduo_petshop import avisos as AV

    env_of, load_context, render = _web()
    ctx = load_context(request)
    with env_of(ctx) as env:
        lista = [a for a in AV.avisos(env, 30) if _casa(q, [a["titulo"], a["pet"], a["cliente"]])]
    return render(request, "petshop_avisos.html", ctx, avisos=lista, q=q)


def _folha(env, cid, d, codigo: str, acao: str | None = None) -> dict:
    """O que a folha A4 mostra: a empresa, a data de emissão, o local e os dados de quem assinou."""
    from ..addons.mooduo_petshop import documentos as DC  # noqa: F401 — importa para registrar os modelos de documentos

    emp = env["core.company"].browse([cid])
    empresa = (emp.nome_fantasia or emp.razao_social or "") if emp else ""
    local = (getattr(emp, "municipio", "") or "") if emp else ""
    emitido = clock.local(d.criado_em, env).strftime("%d/%m/%Y") if d.criado_em else ""
    return {"doc": {"nome": d.nome, "texto": d.texto or "", "estado": d.estado, "assinado_em": clock.local(d.assinado_em, env),
                    "assinado_nome": d.assinado_nome or "", "assinado_cpf": d.assinado_cpf or "",
                    "prova": d.assinatura_hash or "", "hash": d.hash_texto or ""},
            "empresa": empresa, "local": local, "emitido": emitido, "cid": cid, "codigo": codigo, "erro": None,
            "acao": acao or f"/petshop/assinar/{cid}/{codigo}"}


# ---------------------------------------------------------------- termos e documentos (com assinatura)
def _publica_empresa(cid):
    from .. import db

    return db.pooled_env(user_id=None, company_id=cid, company_ids=[cid])


@router.get("/petshop/termos", response_class=HTMLResponse)
def termos_pagina(request: Request):
    env_of, load_context, render = _web()
    ctx = load_context(request)
    from ..addons.mooduo_petshop.termos_padrao import garantir_termos_padrao

    with env_of(ctx) as env:
        garantir_termos_padrao(env)                     # os modelos do sistema aparecem mesmo em instalações antigas
        termos = list(env["petshop.termo"].search(Filter.TRUE, order="nome", limit=300))
    return render(request, "petshop_termos.html", ctx, termos=termos)


@router.post("/petshop/termos")
async def termo_salvar(request: Request):
    from fastapi.responses import RedirectResponse

    from .app import toast

    env_of, load_context, _render = _web()
    ctx = load_context(request)
    form = await request.form()
    try:
        with env_of(ctx) as env:
            env["petshop.termo"].create({"nome": str(form.get("nome") or ""), "categoria": str(form.get("categoria") or "termo"),
                                         "texto": str(form.get("texto") or "")})
        toast(request, "success", "Termo salvo.")
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", str(exc))
    return RedirectResponse("/petshop/termos", status_code=303)


def _volta_do_documento(d) -> tuple[str, str]:
    """De onde o documento foi aberto: a OS, a ficha do pet ou a consulta geral."""
    if d.ordem_id:
        return "Atendimento", f"/servicos/{d.ordem_id}?app=petshop&tab=termos"
    if d.ativo_id:
        return "Pet", f"/servicos/ativos/{d.ativo_id}?app=petshop&tab=pet_termos"
    return "Documentos emitidos", "/petshop/documentos"


@router.get("/petshop/documentos", response_class=HTMLResponse)
def documentos_pagina(request: Request, q: str = "", offset: int = 0):
    """Consulta geral dos documentos emitidos. A emissão e o envio ficam na ficha do pet e no atendimento."""
    env_of, load_context, render = _web()
    ctx = load_context(request)
    from ..addons.mooduo_petshop import documentos as DC
    from . import lista_busca as LB

    dom = Filter.ilike("nome", q.strip()) if q.strip() else Filter.TRUE
    with env_of(ctx) as env:
        total = env["petshop.documento"].search_count(dom)
        offset = LB.limite_offset(offset, total)
        docs = list(env["petshop.documento"].search(dom, order="criado_em desc", limit=LB.PAGINA, offset=offset))
        linhas = [{"id": d.id, "nome": d.nome, "estado": d.estado, "criado": d.criado_em, "assinado": d.assinado_em,
                   "tutor": d.parceiro_id and env["core.parceiro"].browse([d.parceiro_id]).nome or "",
                   "pet": d.ativo_id and env["svc.ativo"].browse([d.ativo_id]).nome or "",
                   "integro": DC.conferir(d)} for d in docs]
    return render(request, "petshop_documentos.html", ctx, linhas=linhas, q=q, offset=offset, limit=LB.PAGINA, total=total,
                  facets=LB.facetas(request, q))


def _contexto_emissao(env, form_or_query) -> dict:
    """Tutor, pet e atendimento de onde o termo está sendo emitido (da ficha do pet ou da OS)."""
    def achar(modelo, chave):
        try:
            return env[modelo].browse([uuid.UUID(str(form_or_query.get(chave)))]) if form_or_query.get(chave) else None
        except ValueError:
            return None

    ordem = achar("svc.ordem", "ordem")
    pet = achar("svc.ativo", "pet")
    tutor = achar("core.parceiro", "tutor")
    if ordem:
        pet = pet or (env["svc.ativo"].browse([ordem.ativo_id]) if ordem.ativo_id else None)
        tutor = tutor or (env["core.parceiro"].browse([ordem.parceiro_id]) if ordem.parceiro_id else None)
    if pet and not tutor and pet.cliente_id:
        tutor = env["core.parceiro"].browse([pet.cliente_id])
    return {"ordem": ordem or None, "pet": pet or None, "tutor": tutor or None}


@router.get("/petshop/termos/emitir", response_class=HTMLResponse)
def termo_emitir_pagina(request: Request):
    """Emitir um termo a partir da ficha do pet ou do atendimento: o tutor, o pet e a OS já vêm preenchidos."""
    env_of, load_context, render = _web()
    ctx = load_context(request)
    from ..addons.mooduo_petshop.termos_padrao import garantir_termos_padrao

    with env_of(ctx) as env:
        garantir_termos_padrao(env)
        dados = _contexto_emissao(env, request.query_params)
        termos = list(env["petshop.termo"].search(Filter.eq("ativo", True), order="nome", limit=300))
        tutores = [] if dados["tutor"] else list(env["core.parceiro"].search(Filter.TRUE, order="nome", limit=500))
        if dados["ordem"]:
            voltar = ("Atendimento", f"/servicos/{dados['ordem'].id}?app=petshop&tab=termos")
        elif dados["pet"]:
            voltar = ("Pet", f"/servicos/ativos/{dados['pet'].id}?app=petshop&tab=pet_termos")
        else:
            voltar = ("Documentos emitidos", "/petshop/documentos")
        dados = {k: ({"id": v.id, "nome": v.nome} if v else None) for k, v in dados.items()}
    return render(request, "petshop_emitir.html", ctx, termos=termos, tutores=tutores, voltar=voltar, **dados)


@router.post("/petshop/documentos/emitir")
async def documento_emitir(request: Request):
    from fastapi.responses import RedirectResponse

    from .app import toast
    from ..addons.mooduo_petshop import documentos as DC

    env_of, load_context, _render = _web()
    ctx = load_context(request)
    form = await request.form()
    destino = "/petshop/documentos"
    try:
        with env_of(ctx) as env:
            termo = env["petshop.termo"].browse([uuid.UUID(str(form.get("termo_id")))])
            dados = _contexto_emissao(env, {"ordem": form.get("ordem_id"), "pet": form.get("pet_id"),
                                            "tutor": form.get("tutor_id")})
            if not dados["tutor"]:
                raise ValueError("Escolha o tutor.")
            doc = DC.emitir(env, termo, dados["tutor"], dados["pet"], dados["ordem"])
            destino = f"/petshop/documentos/{doc.id}"
        toast(request, "success", "Documento emitido. Envie o link ao tutor pelo WhatsApp ou pelo e-mail.")
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", str(exc) if isinstance(exc, ValueError) else "Não foi possível emitir o documento.")
    return RedirectResponse(destino, status_code=303)


@router.get("/petshop/documentos/{did}", response_class=HTMLResponse)
def documento_ficha(request: Request, did: uuid.UUID):
    """O documento do tutor, com o envio por WhatsApp e por e-mail e o link para copiar."""
    from .app import toast
    from ..addons.mooduo_petshop import documentos as DC

    env_of, load_context, render = _web()
    ctx = load_context(request)
    with env_of(ctx) as env:
        d = env["petshop.documento"].browse([did])
        if not d:
            toast(request, "error", "Documento não encontrado nesta empresa.")
            return RedirectResponse("/petshop/documentos", status_code=303)
        tutor = env["core.parceiro"].browse([d.parceiro_id]) if d.parceiro_id else None
        pet = env["svc.ativo"].browse([d.ativo_id]) if d.ativo_id else None
        ordem = env["svc.ordem"].browse([d.ordem_id]) if d.ordem_id else None
        link = DC.link_do_tutor(env, d, str(request.base_url))
        msg = DC.mensagem_tutor(env, d, link["url"])
        tel, aviso_tel = DC.telefone_whatsapp(tutor)
        expirado = bool(d.estado == "pendente" and d.expira_em and d.expira_em < DC.clock.now())
        voltar = _volta_do_documento(d)
        doc = {"id": d.id, "nome": d.nome, "estado": d.estado, "criado": d.criado_em, "expira": d.expira_em,
               "assinado": d.assinado_em, "assinado_nome": d.assinado_nome or "", "prova": d.assinatura_hash or "",
               "texto": d.texto or "", "integro": DC.conferir(d)}
        pagina = {"tutor": (tutor.nome if tutor else "") or "", "pet": (pet.nome if pet else "") or "",
                  "ordem": ({"id": ordem.id, "nome": ordem.nome} if ordem else None),
                  "whatsapp": DC.url_whatsapp(tel, msg["whatsapp"]), "aviso_whatsapp": aviso_tel,
                  "mailto": DC.url_mailto(msg["email"], msg["assunto"], msg["corpo"]), "email": msg["email"],
                  "email_direto": DC.email_direto_ligado(env) and link["publico"], "link": link,
                  "email_direto_ligado": DC.email_direto_ligado(env), "expirado": expirado, "voltar": voltar}
    return render(request, "petshop_documento.html", ctx, doc=doc, **pagina)


@router.post("/petshop/documentos/{did}/enviar-email")
def documento_enviar_email(request: Request, did: uuid.UUID):
    """Envia o link ao e-mail do tutor pelo SMTP da empresa (só quando está configurado e ligado)."""
    from .app import toast
    from ..addons.mooduo_petshop import documentos as DC

    env_of, load_context, _render = _web()
    ctx = load_context(request)
    try:
        with env_of(ctx) as env:
            d = env["petshop.documento"].browse([did])
            if not d:
                raise ValueError("Documento não encontrado nesta empresa.")
            destino = DC.enviar_por_email(env, d, str(request.base_url))
        toast(request, "success", f"Documento enviado para {destino}.")
    except ValueError as exc:
        toast(request, "error", str(exc))
    except Exception:  # noqa: BLE001
        toast(request, "error", "Não foi possível enviar o e-mail.")
    return RedirectResponse(f"/petshop/documentos/{did}", status_code=303)


@router.get("/petshop/assinar/{cid}/{codigo}", response_class=HTMLResponse)
def assinar_pagina(request: Request, cid: uuid.UUID, codigo: str):
    """Página pública para o tutor ler o termo e assinar. Sem login: o código é aleatório e vale por tempo limitado."""
    from .app import render

    with _publica_empresa(cid) as env:
        doc = env["petshop.documento"].search(Filter.eq("codigo", codigo), limit=1)
        if not doc:
            return HTMLResponse("Link inválido.", status_code=404)
        d = env["petshop.documento"].browse([doc.id])
        return render(request, "petshop_assinar.html", None, **_folha(env, cid, d, codigo))


@router.post("/petshop/assinar/{cid}/{codigo}", response_class=HTMLResponse)
async def assinar_enviar(request: Request, cid: uuid.UUID, codigo: str):
    from ..addons.mooduo_petshop import documentos as DC
    from .app import render

    form = await request.form()
    ip = request.client.host if request.client else ""
    agente = request.headers.get("user-agent", "")
    erro = None
    with _publica_empresa(cid) as env:
        doc = env["petshop.documento"].search(Filter.eq("codigo", codigo), limit=1)
        if not doc:
            return HTMLResponse("Link inválido.", status_code=404)
        try:
            d = DC.assinar_simples(env, doc, nome=str(form.get("nome") or ""), cpf=str(form.get("cpf") or ""), ip=ip,
                                   agente=agente, aceito=form.get("aceito") == "on")
        except ValueError as exc:
            erro = str(exc)
            d = env["petshop.documento"].browse([doc.id])
        return render(request, "petshop_assinar.html", None, **{**_folha(env, cid, d, codigo), "erro": erro})


def _resolver_curto(codigo: str):
    """(empresa, documento) do link curto. Roda sem empresa: a tabela do link não tem RLS."""
    from .. import db
    from ..addons.mooduo_petshop import documentos as DC

    with db.init_pool().connection() as conn:
        return DC.achar_por_codigo_curto(conn, codigo)


@router.get("/t/{codigo}", response_class=HTMLResponse)
def assinar_curto_pagina(request: Request, codigo: str):
    """Link curto do tutor (/t/<código>): abre o mesmo documento da página de assinatura."""
    from .app import render

    achou = _resolver_curto(codigo)
    if not achou:
        return HTMLResponse("Link inválido.", status_code=404)
    cid, did = achou
    with _publica_empresa(cid) as env:
        d = env["petshop.documento"].browse([did])
        if not d:
            return HTMLResponse("Link inválido.", status_code=404)
        return render(request, "petshop_assinar.html", None,
                      **_folha(env, cid, d, d.codigo or "", acao=f"/t/{codigo.strip().lower()}"))


@router.post("/t/{codigo}", response_class=HTMLResponse)
async def assinar_curto_enviar(request: Request, codigo: str):
    from ..addons.mooduo_petshop import documentos as DC
    from .app import render

    achou = _resolver_curto(codigo)
    if not achou:
        return HTMLResponse("Link inválido.", status_code=404)
    cid, did = achou
    form = await request.form()
    ip = request.client.host if request.client else ""
    agente = request.headers.get("user-agent", "")
    erro = None
    with _publica_empresa(cid) as env:
        doc = env["petshop.documento"].browse([did])
        if not doc:
            return HTMLResponse("Link inválido.", status_code=404)
        try:
            d = DC.assinar_simples(env, doc, nome=str(form.get("nome") or ""), cpf=str(form.get("cpf") or ""), ip=ip,
                                   agente=agente, aceito=form.get("aceito") == "on")
        except ValueError as exc:
            erro = str(exc)
            d = env["petshop.documento"].browse([did])
        return render(request, "petshop_assinar.html", None,
                      **{**_folha(env, cid, d, d.codigo or "", acao=f"/t/{codigo.strip().lower()}"), "erro": erro})


# ---------------------------------------------------------------- avatar padrão do pet (sem foto)
_AVATARES = {
    "cao": """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 120 120" role="img" aria-label="Cachorro">
  <rect width="120" height="120" rx="18" fill="#e8f1ee"/>
  <path d="M34 46c-10 0-16 10-14 24 2 12 10 18 14 18l6-18z" fill="#8a5a36"/>
  <path d="M86 46c10 0 16 10 14 24-2 12-10 18-14 18l-6-18z" fill="#8a5a36"/>
  <ellipse cx="60" cy="62" rx="30" ry="28" fill="#c9965f"/>
  <ellipse cx="60" cy="74" rx="14" ry="11" fill="#f1dcc0"/>
  <circle cx="49" cy="58" r="3.6" fill="#1b1f24"/><circle cx="71" cy="58" r="3.6" fill="#1b1f24"/>
  <ellipse cx="60" cy="72" rx="4.5" ry="3.4" fill="#1b1f24"/>
  <path d="M55 80q5 4 10 0" stroke="#1b1f24" stroke-width="2" fill="none" stroke-linecap="round"/>
</svg>""",
    "gato": """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 120 120" role="img" aria-label="Gato">
  <rect width="120" height="120" rx="18" fill="#eef0f5"/>
  <path d="M30 30l6 22 14-12z" fill="#8c93a1"/>
  <path d="M90 30l-6 22-14-12z" fill="#8c93a1"/>
  <ellipse cx="60" cy="64" rx="30" ry="27" fill="#a9b0bd"/>
  <circle cx="49" cy="60" r="4" fill="#1b1f24"/><circle cx="71" cy="60" r="4" fill="#1b1f24"/>
  <path d="M56 72l4 3 4-3z" fill="#e0837a"/>
  <path d="M60 75v4M52 77q8 4 16 0M68 77q-8 4-16 0" stroke="#1b1f24" stroke-width="1.6" fill="none" stroke-linecap="round"/>
  <path d="M32 70h-14M32 76l-14 4M88 70h14M88 76l14 4" stroke="#1b1f24" stroke-width="1.4" stroke-linecap="round"/>
</svg>""",
}


@router.get("/petshop/avatar/{tipo}")
def avatar_pet(tipo: str):
    """Avatar padrão do pet quando não há foto: cachorro ou gato. Imagem fixa, sem dados do cliente."""
    from fastapi.responses import Response

    svg = _AVATARES.get(tipo)
    if not svg:
        return Response(status_code=404)
    return Response(svg, media_type="image/svg+xml", headers={"Cache-Control": "public, max-age=86400"})


# ---------------------------------------------------------------- registrar consulta e banho e tosa na ficha do pet
def _botoes_pet(rec):
    """Botões da ficha do pet: abrem a consulta ou o banho e tosa já com o pet e o tutor."""
    if not rec or not rec.id:
        return []
    base = f"/petshop/pets/{rec.id}/registrar"
    return [{"url": base + "/consulta", "label": "Registrar consulta", "method": "post", "primary": True},
            {"url": base + "/banho", "label": "Registrar banho e tosa", "method": "post"},
            {"url": f"/petshop/termos/emitir?pet={rec.id}", "label": "Emitir termo", "method": "get"}]


def _dominio_pets(request, env):
    """Lista de Ativos com ?app=petshop: só os pets."""
    ids = _ids_pet(env) or [uuid.UUID(int=0)]
    return Filter.in_("tipo_id", ids)


def _dominio_banho_consulta(request, env):
    """Lista de Ordens com ?app=petshop: só banho e tosa e consultas."""
    ids = _ids_banho(env) or [uuid.UUID(int=0)]
    return Filter.in_("tipo_id", ids)


def _ligar_listas() -> None:
    """A lista padrão mostra o pet shop com ?app=petshop: busca, filtros e ações do sistema."""
    from .records import CONFIG, LISTAS_POR_APP

    if "svc.ativo" in CONFIG:
        CONFIG["svc.ativo"]["prefill"] = tuple(CONFIG["svc.ativo"].get("prefill", ())) + ("tipo_id",)
    LISTAS_POR_APP["petshop"] = {
        "svc.ativo": {"cfg": {"title": "Pets", "one": "pet", "plural": "pets", "new_label": "Novo pet",
                              "create_choices": [("Novo pet", "/petshop/pets/novo")],
                              "empty_title": "Nenhum pet cadastrado ainda.",
                              "empty_text": "Cadastre o pet com o tutor para agendar consulta, banho e tosa."},
                      "dominio": _dominio_pets},
        "svc.ordem": {"cfg": {"title": "Banho e tosa e consultas",
                              "create_choices": [("Novo atendimento", "/servicos/novo?app=petshop")]},
                      "dominio": _dominio_banho_consulta},
    }


def _botoes_os_com_termo(anteriores):
    """Os botões da OS e, no atendimento do pet (consulta, banho e tosa), o "Emitir termo"."""
    def botoes(rec):
        out = list(anteriores(rec)) if anteriores else []
        if (rec and rec.id and rec.ativo_id and getattr(rec, "tipo_codigo", "") in ("petshop", "consulta")
                and rec.estado != "cancelada"):
            out.insert(min(1, len(out)), {"url": f"/petshop/termos/emitir?ordem={rec.id}", "label": "Emitir termo",
                                          "method": "get"})
        return out

    botoes._petshop_termo = True
    return botoes


def _ligar_botoes() -> None:
    from .records import CONFIG

    if "svc.ativo" in CONFIG:
        CONFIG["svc.ativo"]["flow_buttons"] = _botoes_pet
    if "svc.ordem" in CONFIG:
        atual = CONFIG["svc.ordem"].get("flow_buttons")
        if not getattr(atual, "_petshop_termo", False):
            CONFIG["svc.ordem"]["flow_buttons"] = _botoes_os_com_termo(atual)



def _fora_tipos(env, modelo: str, campo: str, codigos: list[str]):
    """Fora da lista: registros cujo campo aponta para um cadastro com esses códigos (ex.: tipo Veículo no pet shop)."""
    ids = [r.id for r in env[modelo].search(Filter.in_("codigo", codigos), limit=50)]
    return Filter.not_in(campo, ids) if ids else Filter.TRUE


def _ligar_ramo() -> None:
    """Pet shop como ramo da empresa (Configurações › Serviços): textos da tela, cadastros que não aparecem e escolhas.

    As telas (campos, colunas, filtros, impressão) vêm das visões ``mooduo_petshop/views/petshop_ramo_views.xml``, que
    só valem no ramo pet shop. Aqui ficam os textos que não estão numa visão e o que o ramo não oferece."""
    from . import renderer as RD
    from ..addons.mooduo_service.checklist_dados import PADRAO_OFICINA
    from .records import CONFIG, RAMO_CFG

    RAMO_CFG["petshop"] = {
        "svc.ordem": {"title": "Banho e tosa e consultas", "one": "atendimento", "plural": "atendimentos", "female": False,
                      "new_title": "Novo atendimento", "new_label": "Novo atendimento",
                      "empty_title": "Nenhum atendimento ainda.",
                      "empty_text": "Abra o atendimento do pet, monte os serviços e produtos e receba pela fatura de cliente.",
                      "list_links": [("Lista simples", "/servicos/listas/simples"),
                                     ("Lista agrupada", "/servicos/listas/cliente"),
                                     ("Lista por profissional", "/servicos/listas/funcionario")]},
        "svc.ativo": {"title": "Pets", "one": "pet", "plural": "pets", "new_title": "Novo pet", "new_label": "Novo pet",
                      "empty_title": "Nenhum pet cadastrado ainda.",
                      "empty_text": "Cadastre o pet com o tutor para agendar consulta, banho e tosa.",
                      "extra_domain": lambda request, env: _fora_tipos(env, "svc.ativo_tipo", "tipo_id",
                                                                       ["veiculo", "aparelho", "equipamento"])},
        "svc.tipo": {"extra_domain": lambda request, env: Filter.not_in("codigo", ["oficina", "assistencia"]),
                     "empty_text": "Cada tipo (banho e tosa, consulta…) liga ou desliga o que o atendimento exige."},
        "svc.ativo_tipo": {"title": "Tipos de pet", "one": "tipo de pet", "plural": "tipos de pet",
                           "extra_domain": lambda request, env: Filter.not_in("codigo", ["veiculo", "aparelho", "equipamento"]),
                           "empty_text": "Cada tipo de pet tem o seu identificador (microchip) e os seus atributos."},
        "svc.checklist": {"title": "Checklist do atendimento",
                          "extra_domain": lambda request, env: Filter.not_in("descricao", list(PADRAO_OFICINA)),
                          "empty_text": "Descrição e grupo. Item inativo não entra num atendimento novo."},
        "svc.agendamento": {"title": "Agendamentos"},
        "svc.apontamento": {"title": "Horas dos atendimentos", "one": "registro de horas", "plural": "registros de horas",
                            "empty_text": "O profissional inicia e para o tempo no atendimento; aqui ficam todas as horas."},
        "svc.papel": {"empty_text": "Escolha o papel de cada usuário: atendente, profissional (só os atendimentos dele) ou gerente."},
        "svc.situacao": {"extra_domain": lambda request, env: _fora_tipos(env, "svc.tipo", "tipo_id",
                                                                          ["oficina", "assistencia"]),
                         "empty_text": "A cor e a fase de cada situação do atendimento."},
    }
    # veículos e equipamentos são da oficina e da assistência: o endereço direto também não abre no pet shop
    for modelo in ("svc.veiculo", "svc.veiculo_fabricante", "svc.veiculo_marca", "svc.veiculo_modelo", "svc.equipamento"):
        if modelo in CONFIG:
            CONFIG[modelo]["ramos_fora"] = ("petshop",)
    # tipos de atendimento e de ativo oferecidos nos formulários: só os do pet shop
    RD.DOMINIO_OPCOES_RAMO[("svc.tipo", "petshop")] = lambda env: Filter.not_in("codigo", ["oficina", "assistencia"])
    RD.DOMINIO_OPCOES_RAMO[("svc.ativo_tipo", "petshop")] = lambda env: Filter.not_in("codigo", ["veiculo", "aparelho", "equipamento"])


_ligar_botoes()
_ligar_listas()
_ligar_ramo()


@router.post("/petshop/pets/{pid}/registrar/{tipo}")
async def registrar_atendimento(request: Request, pid: uuid.UUID, tipo: str):
    from fastapi.responses import RedirectResponse

    from ..addons.mooduo_petshop import atendimentos as AT

    env_of, load_context, _render = _web()
    ctx = load_context(request)
    with env_of(ctx) as env:
        pet = env["svc.ativo"].browse([pid])
        if not pet:
            return RedirectResponse("/petshop/pets", status_code=303)
        ordem = AT.registrar(env, pet, tipo)
        oid = ordem.id
    return RedirectResponse(f"/servicos/{oid}?app=petshop", status_code=303)
