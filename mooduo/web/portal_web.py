"""Portal público do Site, sem emitir sessões ou permissões do ERP."""
from __future__ import annotations

from contextlib import contextmanager
from hmac import compare_digest
import os
from urllib.parse import urlsplit
from uuid import UUID

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import RedirectResponse

from .. import db
from ..addons.mooduo_ecommerce import conta as loja_conta, servico as loja_servico
from ..addons.mooduo_website import portal_contas as contas, portal_documentos as docs
from ..addons.mooduo_website.servico import achar_endereco, site_da_empresa
from .csrf import novo_token
from .limite_login import ip_do_cliente
from .site_portal_layout import base_publica, render_portal, sem_cache

router = APIRouter()
SESSAO = "site_portal"
MENSAGEM_RESET = "Se houver uma conta com senha para esse e-mail, você receberá um link para redefini-la."
_MODELOS = {"cotacao": "venda.pedido", "venda": "venda.pedido", "fatura": "fin.movimento",
            "compra": "compra.pedido", "ordem": "svc.ordem"}


def _sessao(request, site, criar=False):
    todas = request.session.get(SESSAO, {})
    dados = todas.get(str(site.id))
    if isinstance(dados, dict):
        return dados
    if not criar:
        return {}
    dados = {"csrf": novo_token()}
    _guardar_sessao(request, site, dados)
    return dados


def _guardar_sessao(request, site, dados=None):
    todas = dict(request.session.get(SESSAO, {}))
    chave = str(site.id)
    todas.pop(chave, None)
    if dados:
        todas[chave] = dados
    # A sessão assinada também contém os dados do carrinho; limite o espaço
    # extra sem desconectar A quando o navegador apenas visitar B.
    if todas:
        request.session[SESSAO] = dict(list(todas.items())[-6:])
    else:
        request.session.pop(SESSAO, None)


def revogar_sessao(request, env, site):
    contas.sair(env, site, _sessao(request, site).get("token"))
    _guardar_sessao(request, site)


def _encerrar_loja(request, env, site):
    if loja_servico.instalada(env):
        from .ecommerce_web import _logout_loja, _subsessao

        loja = _subsessao(request, site, criar=False)
        if loja:
            _logout_loja(env, site, request, loja)


def csrf_atual(request, site, *, criar=False):
    return _sessao(request, site, criar).get("csrf", "")


def _loja_atual(request, env, site):
    if not loja_servico.instalada(env):
        return None
    from .ecommerce_web import _subsessao

    return loja_conta.cliente_atual(env, site, _subsessao(request, site, criar=False).get("cliente_token"))


def identidade_atual(request, env, site):
    loja = _loja_atual(request, env, site)
    identidade = contas.identidade(env, site, token=_sessao(request, site).get("token"), conta_loja=loja)
    if identidade:
        return identidade
    return {"tipo": "loja", "nome": loja["nome"], "id_loja": loja["id"]} if loja else None


@contextmanager
def _ambiente(chave):
    with db.init_pool().connection() as conn, conn.transaction():
        endereco = achar_endereco(conn, chave)
    if not endereco:
        raise HTTPException(404)
    with db.pooled_env(user_id=None, company_id=endereco[0], company_ids=[endereco[0]]) as env:
        site = env["site.site"].browse([endereco[1]])
        if not site or not site.no_ar:
            raise HTTPException(404)
        yield env, site


def _origem(request):
    valor = request.headers.get("origin") or request.headers.get("referer")
    if not valor:
        return True  # o token CSRF continua obrigatório
    try:
        v = urlsplit(valor)
        return v.scheme == request.url.scheme and v.netloc.lower() == request.url.netloc.lower()
    except ValueError:
        return False


def _csrf(request, site, enviado):
    esperado = csrf_atual(request, site)
    if not esperado or not _origem(request) or not compare_digest(esperado.encode(), enviado[:128].encode()):
        raise HTTPException(403, "A sessão expirou. Abra a página novamente e tente de novo.")


def _links(request, chave, env, tela):
    base = base_publica(request, chave)
    links = {}
    if tela == "login":
        links["redefinir"] = {"url": base + "/conta/esqueci", "rotulo": "Esqueci minha senha"}
        # Destino canônico explícito, nunca derivado de Host/Referer.
        equipe = os.environ.get("MOODUO_ERP_LOGIN_URL", "https://app.mooduo.com.br/login").strip()
        try:
            destino = urlsplit(equipe)
            if (destino.scheme == "https" and destino.hostname and not destino.username
                    and not destino.password and not destino.query and not destino.fragment
                    and destino.path == "/login"):
                links["equipe"] = {"url": equipe, "rotulo": "Acesso da equipe"}
        except ValueError:
            pass
    if tela != "login":
        links["conta"] = {"url": base + "/conta", "rotulo": "Minha conta"}
    if loja_servico.instalada(env):
        links["loja"] = {"url": base + loja_servico.LOJA, "rotulo": "Voltar à loja"}
    return links


def _pintar(request, chave, env, site, tela, titulo, *, identidade=None, status=200, **modelo):
    base = base_publica(request, chave)
    csrf = csrf_atual(request, site, criar=True)
    contexto = {"tela": tela, "acao_url": base + "/conta", "csrf": csrf,
                "links": _links(request, chave, env, tela), **modelo}
    return render_portal(request, chave, env, site, titulo=titulo, portal=contexto,
                         autenticado=bool(identidade), csrf=csrf, status=status)


def _ir(caminho):
    return sem_cache(RedirectResponse(caminho, status_code=303))


def _dados_documentos(request, chave, env, site, cliente):
    parceiro = cliente.get("parceiro_id")
    if not parceiro:
        return []
    prefixo = base_publica(request, chave) + "/conta/documentos/"
    return [{**doc, "url": prefixo + doc["referencia"]} for doc in docs.listar(env, site, parceiro)]


def _documentos_loja(env, site, identidade):
    conta_id = identidade.get("id_loja")
    if not conta_id:
        return []
    from .ecommerce_web import ROTULOS

    return [{"categoria": "Pedido da loja", "titulo": f"Pedido {codigo}", "numero": codigo,
             "data": data.date(), "estado": ROTULOS.get(estado, "Recebido"), "total": total}
            for codigo, data, estado, total in env.conn.execute("""SELECT numero, criado_em, estado, subtotal+frete
                FROM ecommerce_pedido WHERE company_id=%s AND site_id=%s AND cliente_loja_id=%s
                ORDER BY criado_em DESC LIMIT 100""", (env.company_id, site.id, conta_id))]


def renderiza(request, chave, env, site, caminho):
    identidade = identidade_atual(request, env, site)
    base = base_publica(request, chave)
    if caminho == "/conta":
        if not identidade:
            return _pintar(request, chave, env, site, "login", "Área do cliente",
                           subtitulo="O acesso aos documentos é concedido pela empresa. Não tem acesso? Fale com a equipe.")
        return _pintar(request, chave, env, site, "inicio", "Minha conta", identidade=identidade,
                       subtitulo=f"Olá, {identidade['nome']}.",
                       documentos=_dados_documentos(request, chave, env, site, identidade)
                       + _documentos_loja(env, site, identidade))
    if caminho == "/conta/esqueci":
        return _pintar(request, chave, env, site, "esqueci", "Redefinir senha", acao_url=base + caminho)
    if caminho in ("/conta/convite", "/conta/redefinir"):
        tela = caminho.rsplit("/", 1)[1]
        return _pintar(request, chave, env, site, tela, "Defina sua senha", acao_url=base + caminho,
                       pode_vincular=(tela == "convite" and bool(_loja_atual(request, env, site))))
    if caminho.startswith("/conta/documentos/"):
        if not identidade:
            return _ir(base + "/conta")
        try:
            ref = UUID(caminho.rsplit("/", 1)[1])
        except ValueError:
            raise HTTPException(404) from None
        parceiro = identidade.get("parceiro_id")
        detalhe = docs.detalhar(env, site, parceiro, ref) if parceiro else None
        if detalhe is None:
            raise HTTPException(404)
        return _pintar(request, chave, env, site, "secao", "Documento", identidade=identidade, documentos=[detalhe])
    raise HTTPException(404)


@router.post("/s/{chave}/conta")
def entrar(request: Request, chave: str, csrf: str = Form(""), email: str = Form(""), senha: str = Form("")):
    with _ambiente(chave) as (env, site):
        _csrf(request, site, csrf)
        try:
            loja_conta._validar_tentativa(site.id, ip_do_cliente(request), email[:254].lower(), "portal")
            try:
                token = contas.entrar(env, site, email, senha)
            except contas.PortalErro:
                if not loja_servico.instalada(env):
                    raise
                from .ecommerce_web import _login_ok, _subsessao
                token_loja = loja_conta.entrar(env, site, email, senha, ip_do_cliente(request))
                _login_ok(env, site, request, _subsessao(request, site), token_loja)
            else:
                _encerrar_loja(request, env, site)
                revogar_sessao(request, env, site)
                _guardar_sessao(request, site, {"csrf": novo_token(), "token": token})
        except (contas.PortalErro, loja_conta.ContaErro):
            return _pintar(request, chave, env, site, "login", "Área do cliente", erro=contas.FALHA, status=400)
        return _ir(base_publica(request, chave) + "/conta")


@router.post("/s/{chave}/conta/sair")
def sair(request: Request, chave: str, csrf: str = Form("")):
    with _ambiente(chave) as (env, site):
        _csrf(request, site, csrf)
        revogar_sessao(request, env, site)
        _encerrar_loja(request, env, site)
        return _ir(base_publica(request, chave) + "/")


def _email_link(env, site, dados, finalidade):
    from ..addons.mooduo_email.servico import enviar_email
    from .site_web import origem_publica

    if "email.mensagem" not in env:
        raise contas.PortalErro("Configure o envio de e-mail da empresa antes de continuar.")
    url = origem_publica(site) + "/conta/" + finalidade + "#" + dados["token"]
    titulo = "Convite para o Portal do Cliente" if finalidade == "convite" else "Redefinição da senha do portal"
    enviar_email(env, dados["email"], assunto=titulo, texto=f"{titulo}\n\nUse este link: {url}\n\n"
                 "Se não esperava esta mensagem, pode ignorá-la.", categoria="transacional", marketing=False)


@router.post("/s/{chave}/conta/esqueci")
def esqueci(request: Request, chave: str, csrf: str = Form(""), email: str = Form("")):
    from ..addons.mooduo_email.servico import EmailErro

    with _ambiente(chave) as (env, site):
        _csrf(request, site, csrf)
        try:
            loja_conta._validar_tentativa(site.id, ip_do_cliente(request), email[:254].lower(), "portal")
            with env.conn.transaction():
                dados = contas.redefinir(env, site, email)
                if dados:
                    _email_link(env, site, dados, "redefinir")
        except (contas.PortalErro, loja_conta.ContaErro, EmailErro):
            pass
        return _pintar(request, chave, env, site, "erro", "Redefinir senha", subtitulo=MENSAGEM_RESET)


@router.post("/s/{chave}/conta/{finalidade}")
def aceitar(request: Request, chave: str, finalidade: str, csrf: str = Form(""), token: str = Form(""),
            senha: str = Form(""), vincular: bool = Form(False)):
    if finalidade not in ("convite", "redefinir"):
        raise HTTPException(404)
    with _ambiente(chave) as (env, site):
        _csrf(request, site, csrf)
        try:
            loja_conta._validar_tentativa(site.id, ip_do_cliente(request), "link-" + token[:64], "portal")
            loja = _loja_atual(request, env, site) if vincular else None
            if vincular and not loja:
                raise contas.PortalErro(contas.LINK_INVALIDO)
            sessao = contas.aceitar(env, site, token=token, finalidade=finalidade, senha=senha, conta_loja=loja)
            if not vincular:
                _encerrar_loja(request, env, site)
            revogar_sessao(request, env, site)
            _guardar_sessao(request, site, {"csrf": novo_token(), "token": sessao})
        except (contas.PortalErro, loja_conta.ContaErro):
            return _pintar(request, chave, env, site, "erro", "Acesso ao portal",
                           erro=contas.LINK_INVALIDO, status=400)
        return _ir(base_publica(request, chave) + "/conta")


@router.post("/site/portal/{parceiro:uuid}/convite")
def convidar(request: Request, parceiro: UUID):
    from .app import env_of, load_context, toast
    from ..addons.mooduo_email.servico import EmailErro

    ctx = load_context(request)
    if not ctx["user"].get("is_admin"):
        raise HTTPException(403)
    try:
        with env_of(ctx) as env:
            site = site_da_empresa(env)
            if not site or not site.no_ar:
                raise contas.PortalErro("Publique o site antes de enviar convites.")
            _email_link(env, site, contas.convidar(env, site, parceiro), "convite")
    except (contas.PortalErro, EmailErro) as exc:
        toast(request, "error", str(exc))
    else:
        toast(request, "success", "Convite incluído na fila de e-mail da empresa.")
    return _ir(f"/site/portal/{parceiro}")


@router.post("/site/portal/{parceiro:uuid}/revogar")
def revogar(request: Request, parceiro: UUID):
    from .app import env_of, load_context, toast

    ctx = load_context(request)
    if not ctx["user"].get("is_admin"):
        raise HTTPException(403)
    with env_of(ctx) as env:
        site = site_da_empresa(env)
        if not site:
            raise HTTPException(404)
        alterou = contas.revogar(env, site, parceiro)
    toast(request, "success" if alterou else "info",
          "Acesso revogado neste site." if alterou else "Este contato não tinha acesso neste site.")
    return _ir(f"/site/portal/{parceiro}")


@contextmanager
def _administrar(request, parceiro):
    from .app import env_of, load_context

    ctx = load_context(request)
    if not ctx["user"].get("is_admin"):
        raise HTTPException(403)
    with env_of(ctx) as env:
        site = site_da_empresa(env)
        contato = env["core.parceiro"].browse([parceiro])
        if not site or not contato or contato.company_id != env.company_id:
            raise HTTPException(404)
        yield ctx, env, site, contato


@router.get("/site/portal/{parceiro:uuid}")
def administrar(request: Request, parceiro: UUID):
    from ..orm import Filter
    from .app import render

    with _administrar(request, parceiro) as (ctx, env, site, contato):
        escopo = (env.company_id, site.id, parceiro)
        conta = env.conn.execute("""SELECT ativa,aceita_em FROM site_portal_conta
            WHERE company_id=%s AND site_id=%s AND parceiro_id=%s""", escopo).fetchone()
        grupos = []
        ativos = docs._modulos(env, env.company_id)
        for tipo, modelo in _MODELOS.items():
            mod, _tab, categoria, _data, estados = docs._TIPOS[tipo]
            if mod not in ativos or modelo not in env or (
                    tipo == "compra" and not contato.eh_fornecedor):
                continue
            dominio = Filter.and_(Filter.eq("company_id", env.company_id), Filter.eq("parceiro_id", parceiro),
                                   Filter.in_("estado", list(estados)))
            if tipo == "fatura":
                dominio = Filter.and_(dominio, Filter.eq("tipo", "venda"))
            registros = [(str(reg.id), reg.display_name) for reg in env[modelo].search(dominio, limit=80)]
            if registros:
                grupos.append({"tipo": tipo, "categoria": categoria, "documentos": registros})
        compartilhados = docs.listar(env,site,parceiro)
        return render(request, "site_portal_admin.html", ctx, contato=contato, portal_conta=conta,
                      portal_grupos=grupos, portal_documentos=compartilhados, publicado=site.no_ar)


@router.post("/site/portal/{parceiro:uuid}/documentos")
def compartilhar(request: Request, parceiro: UUID, escolha: str = Form(""), fornecedor: bool = Form(False)):
    from .app import toast

    tipo, _, raw = escolha.partition(":")
    try:
        ident = UUID(raw)
    except ValueError:
        raise HTTPException(400, "Selecione um documento.") from None
    with _administrar(request, parceiro) as (_ctx, env, site, _contato):
        try:
            docs.publicar(env,site,parceiro,tipo,ident,fornecedor_autorizado=fornecedor)
        except docs.DocumentoPortalErro as exc:
            toast(request,"error",str(exc))
        else:
            toast(request,"success","Documento compartilhado no portal.")
    return _ir(f"/site/portal/{parceiro}")


@router.post("/site/portal/{parceiro:uuid}/documentos/{referencia:uuid}/revogar")
def ocultar(request: Request, parceiro: UUID, referencia: UUID):
    from .app import toast

    with _administrar(request, parceiro) as (_ctx, env, site, _contato):
        row = env.conn.execute("""DELETE FROM site_portal_documento
            WHERE company_id=%s AND site_id=%s AND parceiro_id=%s AND referencia=%s RETURNING referencia""",
            (env.company_id,site.id,parceiro,referencia)).fetchone()
        if not row:
            raise HTTPException(404)
    toast(request,"success","Documento retirado do portal.")
    return _ir(f"/site/portal/{parceiro}")
