"""Loja visitante e retaguarda do Site."""

from __future__ import annotations

import hmac
import re
import secrets
import uuid
from decimal import InvalidOperation
from urllib.parse import urlencode

from psycopg.rows import dict_row

from fastapi import APIRouter, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from starlette.concurrency import run_in_threadpool

from .. import db
from ..addons.mooduo_ecommerce import configuracao as C, frete as F, online, pagamentos as P, servico as S
from ..addons.mooduo_ecommerce import vitrine
from ..addons.mooduo_website.servico import achar_endereco, resolver_publico
from .csrf import novo_token
from .limite_login import ip_do_cliente
from ..addons.mooduo_ecommerce import conta as A, ficha_publica as D, login_externo as L, midias_produto as M

router = APIRouter(prefix="/site/ecommerce")
SESSAO = "ecommerce_carrinho"
ROTULOS = {"pendente":"Aguardando pagamento","recebido":"Em atendimento","pago":"Pagamento informado","cancelado":"Cancelado"}
CONFIG = (
    ("Atributos", "atributos"), ("Valores de atributos por produto", "valores"),
    ("Faixas de produtos", "faixas-produtos"), ("Faixas por produto", "faixas-vinculos"),
    ("Limites de quantidade", "opcoes"), ("Listas de preços", "listas"), ("Preços por produto", "precos"),
    ("Métodos de entrega", "entregas"), ("Prefixos de CEP", "cep"), ("Formas de pagamento", "pagamentos"),
    ("InfinitePay", "infinitepay"), ("Mercado Pago", "mercado-pago"),
    ("Tokens de pagamentos", "tokens"), ("Vínculos comerciais", "vinculos-comerciais"),
    ("Formas ERP para promoções", "formas-promocionais"),
)


def _web():
    from .app import env_of, load_context, render, toast

    return env_of, load_context, render, toast


def _id(valor):
    try:
        return uuid.UUID(str(valor))
    except (TypeError, ValueError, AttributeError):
        return None


def _subsessao(request, site, *, criar=True):
    dados = request.session.get(SESSAO)
    if not dados or dados.get("site") != str(site.id):
        if not criar:
            return {}
        dados = {"site":str(site.id),"token":novo_token(),"chave":str(uuid.uuid4()),"itens":{}}
        request.session[SESSAO] = dados
    return dados


def _quantidades(dados):
    return {uuid.UUID(k): v for k,v in dados.get("itens",{}).items()}


def _favoritos(sessao):
    return [uid for valor in sessao.get("favoritos", []) if (uid := _id(valor))]


def _marcas(valores):
    return list(dict.fromkeys(uid for v in valores[:30] if (uid := _id(v))))


def _pagina(v):
    try:
        return min(1000, max(0, int(v[:5])))
    except (ValueError, TypeError):
        return 0


def _url_catalogo(base, q, categoria, marcas, favoritos, pagina=0, *, ancora=""):
    filtros = [("q", q[:120])] if q else []
    if categoria:
        filtros.append(("categoria", str(categoria)))
    filtros.extend(("marca", str(m)) for m in marcas)
    if favoritos:
        filtros.append(("favoritos", "1"))
    if pagina:
        filtros.append(("p", pagina))
    return base + ("?" + urlencode(filtros) if filtros else "") + ancora


def _base(request, chave):
    from .site_web import chave_do_host

    return S.LOJA if chave_do_host(request.url.hostname or "") == chave else f"/s/{chave}{S.LOJA}"


def carrinho_do_cabecalho(request, chave, env, site, *, sessao=None, linhas=None):
    """Mostra o carrinho do site atual, sem iniciar nem substituir a sessão do visitante."""
    from .app import brl

    sessao = sessao if sessao is not None else _subsessao(request, site, criar=False)
    quantidades = _quantidades(sessao)
    itens, subtotal = linhas if linhas is not None else (
        S.carrinho(env, site, quantidades, sessao.get("cupom_promocao", ""), cliente_token=sessao.get("cliente_token"),
                   pagamento_cotado_id=_id(sessao.get("pagamento_cotado"))) if quantidades else ([], 0)
    )
    prefixo = _base(request, chave)
    return {
        "url": prefixo + "/carrinho", "acao_url": prefixo + "/acao", "catalogo_url": prefixo,
        "qtd": sum(quantidades.values()), "subtotal": brl(subtotal), "token": sessao.get("token"),
        "itens": [{
            "id": item["id"], "nome": item["nome"], "quantidade": item["quantidade"], "total": brl(item["total"]),
        } for item in itens],
        "indisponivel": len(itens) != len(quantidades),
        "abrir": request.query_params.get("abrir_carrinho") == "1",
    }


def _callback_google(request, chave):
    return str(request.url.replace(path=_base(request,chave) + "/conta/google/retorno", query="", fragment=""))


def _novo_carrinho(sessao):
    sessao.pop("pagamento_cotado", None)
    sessao.update(chave=str(uuid.uuid4()), codigo_visitante=secrets.token_urlsafe(32))


def _logout_loja(env, site, request, sessao):
    A.sair(env, site, sessao.pop("cliente_token", None))
    for k in ("fretes", "ultimo", "ultimo_chave", "ultimo_cliente", "ultimo_codigo_visitante", "sms_desafio", "cupom_promocao"):
        sessao.pop(k, None)
    sessao["token"] = novo_token()
    _novo_carrinho(sessao)
    request.session[SESSAO] = sessao


def _login_ok(env, site, request, sessao, nova):
    from .portal_web import revogar_sessao

    revogar_sessao(request, env, site)
    _logout_loja(env, site, request, sessao)
    sessao["cliente_token"] = nova


def _no_cache(response):
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Cache-Control"] = "private, no-store"
    response.headers.add_vary_header("Cookie")
    return response


def render_loja(request, chave, env, site, caminho, *, erro="", codigo=200, dados=None):
    from .site_portal_layout import atualizar_nav
    from .site_web import _contexto

    home = resolver_publico(env, site, "/")
    if not home or not home.get("versao"):
        raise HTTPException(404)
    versao = home["versao"]
    prefixo = _base(request,chave)
    base = prefixo[:-len(S.LOJA)]
    raiz = S.LOJA
    if caminho.startswith(raiz + "/foto-avaliacao/"):
        from ..addons.mooduo_ecommerce import avaliacoes as R
        from .ecommerce_avaliacoes_web import foto_response
        fid = _id(caminho.rsplit("/", 1)[-1])
        return foto_response(R.foto(env,site,fid,publica=True) if fid else None)
    if caminho.startswith(raiz + "/imagem/"):
        from ..addons.mooduo_website.midia import ler, pasta
        from ..addons.mooduo_website.servico_erro import SiteErro

        partes = caminho[len(raiz + "/imagem/"):].split("/")
        pid = _id(partes[0])
        if len(partes) not in (1, 2) or (len(partes) == 2 and not _id(partes[1])):
            raise HTTPException(404)
        ps = S.catalogo(env,site,publicar=True,produtos=[pid],limite=1) if pid else []
        alvo = ps[0]["imagem_id"] if ps else None
        if ps and len(partes) == 2:
            midia_id = _id(partes[1])
            alvo = midia_id if any(f["midia_id"] == midia_id for f in M.slots(env,site,pid).values()) else None
        mid = env["site.midia"].browse([alvo]) if alvo else None
        if not mid or mid.company_id != env.company_id or mid.site_id != site.id:
            raise HTTPException(404)
        cache = "no-store" if mid.chave.startswith(M.PREFIXO_PRIVADO) else "public, max-age=60"
        headers = {"Cache-Control": cache, "X-Content-Type-Options": "nosniff"}
        if mid.mime == M.MIME_VIDEO:
            arquivo = pasta() / mid.chave
            if not arquivo.is_file():
                raise HTTPException(404)
            return FileResponse(arquivo, media_type=M.MIME_VIDEO, headers=headers)
        try:
            corpo,mime = ler(mid)
        except SiteErro as exc:
            raise HTTPException(404) from exc
        return Response(corpo,media_type=mime,headers=headers)
    sessao = _subsessao(request,site)
    quantidades = _quantidades(sessao)
    loja = {"url":prefixo,"token":sessao["token"],"qtd":sum(quantidades.values()),"erro":erro,
            "dados":dados or {}}
    titulo = "Loja"
    linhas_carrinho = None
    if caminho in (raiz + "/carrinho", raiz + "/conta", raiz + "/pedido-recebido"):
        loja["cliente"] = A.cliente_atual(env, site, sessao.get("cliente_token"))
    if caminho == raiz:
        q = request.query_params.get("q","")[:120].strip()
        categoria = _id(request.query_params.get("categoria"))
        marcas = _marcas(request.query_params.getlist("marca"))
        pag = _pagina(request.query_params.get("p", "0"))
        apenas_favoritos = request.query_params.get("favoritos") == "1"
        favoritos = _favoritos(sessao)
        produtos, facetas, proxima = vitrine.listar(env,site,q=q,categoria=categoria,marcas=marcas,
                                                   favoritos=favoritos if apenas_favoritos else None,pagina=pag)
        from ..addons.mooduo_ecommerce import promocoes
        from ..addons.mooduo_ecommerce.vinculo_comercial import identidade
        promocoes.precos_unitarios(env, produtos, identidade=identidade(env, site, sessao.get("cliente_token")))
        for m in facetas:
            m["selecionada"] = m["id"] in marcas
        for p in produtos:
            p["imagem_url"] = f'{prefixo}/imagem/{p["id"]}' if p["imagem_id"] else ""
            p["favorito"] = p["id"] in favoritos
        ids = [p["id"] for p in produtos]
        def link(pagina):
            return _url_catalogo(prefixo, q, categoria, marcas, apenas_favoritos, pagina)
        loja.update(tela="catalogo",produtos=produtos,faixas=C.faixas_publicas(env,ids),q=q,cat=str(categoria or ""),
                    categorias=S.categorias(env,site),apenas_favoritos=apenas_favoritos,facetas_marcas=facetas,
                    marcas=[str(m) for m in marcas],pagina=pag,tem_filtro=bool(q or categoria or marcas),
                    limpar_url=_url_catalogo(prefixo,"",None,(),apenas_favoritos),
                    anterior=link(pag-1) if pag else None,proxima=link(pag+1) if proxima else None)
    elif caminho.startswith(raiz + "/produto/"):
        pid = _id(caminho.rsplit("/",1)[-1])
        produtos = S.catalogo(env,site,publicar=True,produtos=[pid],limite=1) if pid else []
        if not produtos:
            raise HTTPException(404)
        produto = produtos[0]
        produto["imagem_url"] = f"{prefixo}/imagem/{pid}" if produto["imagem_id"] else ""
        midias = M.slots(env,site,pid)
        fotos = ([produto["imagem_url"]] if produto["imagem_url"] else []) + [
            f'{prefixo}/imagem/{pid}/{l["midia_id"]}' for pos,l in midias.items() if pos and l["mime"] != M.MIME_VIDEO]
        videos = [{"url": f'{prefixo}/imagem/{pid}/{l["midia_id"]}', "posicao": pos,
                   "poster": produto["imagem_url"] if pos == 0 else ""}
                  for pos,l in midias.items() if l["mime"] == M.MIME_VIDEO]
        indice = request.query_params.get("foto", "0")
        i = int(indice) if re.fullmatch(r"[0-8]", indice) and int(indice) < len(fotos) else 0
        produto["imagem_url"] = fotos[i] if fotos else ""
        rel = S.catalogo(env,site,publicar=True,categoria=produto["categoria_id"],limite=7) if produto["categoria_id"] else []
        rel = [l for l in rel if l["id"] != pid][:6]
        excluidos = {pid, *(l["id"] for l in rel)}
        outros = [l for l in S.catalogo(env,site,publicar=True,limite=13) if l["id"] not in excluidos][:6]
        for l in [*rel, *outros]:
            l["imagem_url"] = f'{prefixo}/imagem/{l["id"]}' if l["imagem_id"] else ""
        variantes = D.variantes(env,site,produto["grupo_variante"])
        variantes = sorted(S.catalogo(env,site,publicar=True,produtos=variantes,limite=30),
                           key=lambda v: v["rotulo_variante"].casefold()) if variantes else []
        from ..addons.mooduo_ecommerce import promocoes
        from ..addons.mooduo_ecommerce.vinculo_comercial import identidade
        vinculo = identidade(env, site, sessao.get("cliente_token"))
        promocoes.precos_unitarios(env, [produto], identidade=vinculo)
        promocoes.precos_unitarios(env, rel, identidade=vinculo)
        promocoes.precos_unitarios(env, outros, identidade=vinculo)
        faixa = C.opcoes_publicas(env,[pid]).get(pid,{})
        minimo = max(1, faixa.get("minimo", 1))
        loja.update(tela="produto",produto=produto,faixa_visual=C.faixas_publicas(env,[pid]).get(pid),
                    atributos=C.atributos_publicos(env,[pid]).get(pid,[]), faixa=faixa, fotos=fotos, foto_atual=i, videos=videos,
                    relacionados=rel,outros=outros,variantes=variantes,pagamentos_produto=P.opcoes(env,S.moeda(produto["preco_base"] * minimo)),
                    favorito=pid in _favoritos(sessao), adicionado=request.query_params.get("adicionado") == "1")
        titulo = produto["nome"]
        cep_produto = request.query_params.get("cep", "")[:15].strip()
        cep_valido_produto = S.cep_valido(cep_produto)
        loja.update(
            cep_produto=cep_produto,
            cep_produto_valido=bool(cep_valido_produto),
            entregas_produto=C.entregas_disponiveis(env, cep_valido_produto) if cep_valido_produto else [],
        )
        from ..addons.mooduo_ecommerce import avaliacoes as R
        comprador = A.cliente_atual(env,site,sessao.get("cliente_token"))
        nota = request.query_params.get("nota_av","0")[:1]
        pag = request.query_params.get("pagina_av","1")[:4]
        loja["avaliacoes"] = R.publicas(env,site,pid,cliente=comprador["id"] if comprador else None,
                                       nota=int(nota) if nota in "12345" and nota else 0,
                                       ordem=request.query_params.get("ordem_av","recentes")[:16],
                                       pagina=max(1,min(1000,int(pag))) if re.fullmatch("[0-9]+",pag) else 1)
    elif caminho == raiz + "/rastrear":
        rastreio = (dados or {}).get("rastreio")
        loja.update(tela="rastrear", rastreio=rastreio)
        titulo = "Acompanhar pedido"
    elif caminho == raiz + "/carrinho":
        visitante_habilitado = not loja["cliente"] and not sessao.get("cliente_token") and S.compra_visitante_habilitada(env, site)
        if visitante_habilitado and not sessao.get("codigo_visitante"):
            sessao["codigo_visitante"] = secrets.token_urlsafe(32)
            request.session[SESSAO] = sessao
        linhas_carrinho = itens, subtotal = S.carrinho(env, site, quantidades, sessao.get("cupom_promocao", ""), cliente_token=sessao.get("cliente_token"),
                                                  pagamento_cotado_id=_id(sessao.get("pagamento_cotado")))
        cep = S.cep_valido((dados or {}).get("cep") or request.query_params.get("cep","")[:15])
        dados = dados or {}
        fretes = []
        try:
            endereco_cotado = F.Endereco.ler(dados)
        except S.LojaErro:
            endereco_cotado = None
        if endereco_cotado:
            fretes = F.opcoes(env.company_id, site.id, sessao, quantidades, endereco_cotado)
        entregas = [{**d,"total":S.moeda(subtotal+d["valor"])}
                    for d in [*C.entregas_disponiveis(env,cep), *fretes]]
        if visitante_habilitado:
            entregas = [d for d in entregas if d["tipo"] == "retirada"]
            pagamentos = C.pagamentos_disponiveis(env)
        else:
            pagamentos = P.opcoes(env, max((d["total"] for d in entregas), default=subtotal))
        from ..addons.mooduo_ecommerce import pagamento_promocao as PP

        cotado = _id(sessao.get("pagamento_cotado"))
        entrega_selecionada = next((d for d in entregas if d["id"] == _id(dados.get("entrega"))),
                                    entregas[0] if entregas else None)
        formas_no_total = (C.pagamentos_disponiveis(env) if visitante_habilitado else
                           P.opcoes(env, entrega_selecionada["total"] if entrega_selecionada else subtotal))
        if cotado and cotado not in {p["id"] for p in formas_no_total}:
            # Ex.: desconto deixa total abaixo do mínimo do gateway.
            sessao.pop("pagamento_cotado", None)
            request.session[SESSAO] = sessao
            return render_loja(request, chave, env, site, caminho, dados=dados, codigo=422,
                               erro="A forma de pagamento não está disponível para este valor. Escolha outra.")
        pagamentos = [{**p, "requer_cotacao": bool(PP.formas(env, p))} for p in pagamentos]
        loja.update(tela="carrinho",itens=itens,subtotal=subtotal,cep=cep,entregas=entregas,
                    entrega_selecionada=entrega_selecionada, pagamento_cotado=cotado,
                    cotar_pagamento=bool(cotado or any(p["requer_cotacao"] for p in pagamentos)),
                    cupom_promocao=sessao.get("cupom_promocao", ""),
                    desconto_promocao=sum((i.get("desconto_promocao", 0) for i in itens), 0),
                    visitante_habilitado=visitante_habilitado,
                    frete_online=not visitante_habilitado and bool(F.configuracao(env.company_id)), endereco_cotado=endereco_cotado,
                    pagamentos=pagamentos,indisponivel=len(itens)!=len(quantidades),
                    removidos=[p for p in quantidades if p not in {i["id"] for i in itens}])
        titulo = "Carrinho"
    elif caminho == raiz + "/conta/google/retorno":
        cfg = L.configuracao(env.company_id,site.id).get("google")
        from urllib.parse import parse_qs

        try:
            query = getattr(request.state,"loja_google_query",b"")
            if len(query) > 4096:
                raise A.ContaErro(L.DADOS_INVALIDOS)
            params = parse_qs(query.decode("ascii"),max_num_fields=12)
            state, code = params.get("state",[]), params.get("code",[])
            if not cfg or not sessao or params.get("error") or len(state) != 1 or len(code) != 1:
                raise A.ContaErro(L.DADOS_INVALIDOS)
            nova = L.validar_google(env,site,sessao["token"],cfg,_callback_google(request,chave),state[0],code[0],
                                   ip_do_cliente(request))
            _login_ok(env,site,request,sessao,nova)
            destino = prefixo + "/carrinho"
        except (A.ContaErro, ValueError, UnicodeError):
            sessao["google_erro"] = True
            request.session[SESSAO] = sessao
            destino = prefixo + "/conta"
        return _no_cache(RedirectResponse(destino,status_code=303))
    elif caminho == raiz + "/conta":
        if loja["cliente"]:
            return _no_cache(RedirectResponse(prefixo + "/carrinho", status_code=303))
        cfg_login = L.configuracao(env.company_id,site.id)
        loja.update(tela="conta", google_visivel=(cfg_login.get("google",{}).get("redirect_uri") ==
                                                  _callback_google(request,chave)),
                    sms_visivel="sms" in cfg_login, sms_desafio=bool(sessao.get("sms_desafio")))
        if sessao.pop("google_erro", False):
            loja["erro"] = L.DADOS_INVALIDOS
            request.session[SESSAO] = sessao
        titulo = "Acesse sua conta"
    elif caminho == raiz + "/pedido-recebido" and not loja["cliente"] and sessao.get("ultimo_cliente"):
        return _no_cache(RedirectResponse(prefixo + "/conta", status_code=303))
    elif caminho == raiz + "/pedido-recebido" and sessao.get("ultimo") and (
            not sessao.get("ultimo_cliente") or str((loja["cliente"] or {}).get("id")) == sessao["ultimo_cliente"]):
        codigo_visitante = sessao.get("ultimo_codigo_visitante")
        rastreio = S.acompanhar_visitante(env, site, codigo_visitante)
        loja.update(tela="sucesso", numero=sessao["ultimo"],
                    checkout=P.visitante(env,site,sessao["ultimo"],sessao.get("ultimo_chave")),
                    codigo_visitante=codigo_visitante if rastreio else None,
                    estado_visitante=rastreio["estado"] if rastreio else None)
        titulo = "Pedido recebido"
    else:
        raise HTTPException(404)
    contexto = _contexto(env,site,[],versao.tema,[],[],base=base,midia_base=f"{base}/midia",
                         titulo=titulo,descricao="",palavras="",indexar=loja["tela"]=="catalogo",preview=False)
    _,_,render,_ = _web()
    carrinho_header = carrinho_do_cabecalho(request, chave, env, site, sessao=sessao, linhas=linhas_carrinho)
    atualizar_nav(request, env, site, contexto)
    resposta = render(request, "site_publico.html", None, **contexto, loja=loja, carrinho_header=carrinho_header)
    resposta.status_code = codigo
    return _no_cache(resposta)


async def acao_publica(request, chave):
    """Valida a sessão específica do site também quando /s/ está isento do CSRF geral."""
    if request.headers.get("content-type","").split(";",1)[0] != "application/x-www-form-urlencoded":
        raise HTTPException(415)
    from urllib.parse import parse_qs

    parte = bytearray()
    async for pedaco in request.stream():
        if len(parte)+len(pedaco)>4096:
            raise HTTPException(413)
        parte.extend(pedaco)
    try:
        valores = parse_qs(parte.decode("utf-8"),max_num_fields=100)
    except (ValueError,UnicodeError) as exc:
        raise HTTPException(422) from exc
    form = {k: v[-1] for k,v in valores.items()}
    with db.init_pool().connection() as conn:
        achou = achar_endereco(conn,chave)
    if not achou:
        raise HTTPException(404)
    with db.pooled_env(user_id=None,company_id=achou[0],company_ids=[achou[0]]) as env:
        site = env["site.site"].browse([achou[1]])
        if not site or not site.no_ar or not S.instalada(env) or not resolver_publico(env,site,"/"):
            raise HTTPException(404)
        sessao = _subsessao(request,site,criar=False)
        token = form.get("loja_token","")
        if not sessao or not token or not hmac.compare_digest(sessao["token"].encode(),token.encode()):
            raise HTTPException(403, "Atualize a página da loja e tente novamente.")
        quantidades = _quantidades(sessao)
        destino = _base(request,chave)+"/carrinho"
        try:
            acao,pid = form.get("acao"),_id(form.get("produto"))
            if acao == "rastrear":
                rastreio = S.acompanhar_visitante(env, site, form.get("codigo", "").strip())
                return render_loja(request, chave, env, site, S.LOJA + "/rastrear",
                                   dados={"rastreio": rastreio}, codigo=200 if rastreio else 404,
                                   erro="" if rastreio else "Código inválido ou expirado.")
            if acao in {"google_iniciar", "sms_iniciar", "sms_confirmar"}:
                try:
                    cfg_login = L.configuracao(env.company_id,site.id)
                    ip = ip_do_cliente(request)
                    if acao == "google_iniciar":
                        if "google" not in cfg_login:
                            raise A.ContaErro(L.DADOS_INVALIDOS)
                        url = L.iniciar_google(env,site,sessao["token"],cfg_login["google"],
                                               _callback_google(request,chave),ip)
                        return _no_cache(RedirectResponse(url,status_code=303))
                    if "sms" not in cfg_login:
                        raise A.ContaErro(L.DADOS_INVALIDOS)
                    if acao == "sms_iniciar":
                        sessao["sms_desafio"] = await run_in_threadpool(
                            L.iniciar_sms,env,site,sessao["token"],cfg_login["sms"],form.get("telefone",""),ip)
                        request.session[SESSAO] = sessao
                        return _no_cache(RedirectResponse(_base(request,chave) + "/conta",status_code=303))
                    nova = await run_in_threadpool(
                        L.validar_sms,env,site,sessao["token"],cfg_login["sms"],sessao.get("sms_desafio"),
                        form.get("codigo",""),ip)
                    _login_ok(env,site,request,sessao,nova)
                    return _no_cache(RedirectResponse(destino,status_code=303))
                except A.ContaErro as exc:
                    return render_loja(request,chave,env,site,S.LOJA + "/conta",erro=str(exc),codigo=422)
            if acao in {"entrar", "cadastrar", "sair"}:
                try:
                    if acao == "sair":
                        from .portal_web import revogar_sessao

                        revogar_sessao(request, env, site)
                        _logout_loja(env, site, request, sessao)
                    else:
                        ip = ip_do_cliente(request)
                        identidade = {"email": form.get("email", ""), "senha": form.get("senha", ""), "ip": ip}
                        if acao == "cadastrar":
                            if identidade["senha"] != form.get("confirmacao", ""):
                                raise A.ContaErro("A confirmação deve ser igual à senha.")
                            nova = await run_in_threadpool(A.cadastrar, env, site, nome=form.get("nome", ""), **identidade)
                        else:
                            nova = await run_in_threadpool(A.entrar, env, site, **identidade)
                        _login_ok(env, site, request, sessao, nova)
                except A.ContaErro as exc:
                    return render_loja(request, chave, env, site, S.LOJA + "/conta", erro=str(exc), codigo=422,
                                       dados={"email":form.get("email", "")[:254],"nome":form.get("nome", "")[:120]})
                return _no_cache(RedirectResponse(destino, status_code=303))
            if acao == "remover" and pid:
                quantidades.pop(pid,None)
            elif acao == "aplicar_cupom":
                cupom = form.get("cupom", "").strip()
                if len(cupom) > 80 or any(ord(c) < 32 for c in cupom):
                    raise S.LojaErro("Informe um código de cupom válido.")
                if cupom:
                    sessao["cupom_promocao"] = cupom
                else:
                    sessao.pop("cupom_promocao", None)
            elif acao == "favorito" and pid:
                if not S.catalogo(env,site,publicar=True,produtos=[pid],limite=1):
                    raise HTTPException(404)
                favoritos = _favoritos(sessao)
                if pid in favoritos:
                    favoritos.remove(pid)
                else:
                    favoritos = [*favoritos[-11:], pid]
                sessao["favoritos"] = [p.hex for p in favoritos]
                request.session[SESSAO] = sessao
                if form.get("voltar_catalogo") == "1":
                    volta = _url_catalogo(_base(request,chave), form.get("q",""), _id(form.get("categoria")),
                                         _marcas(valores.get("marca", [])), form.get("favoritos") == "1",
                                         _pagina(form.get("p","0")), ancora=f"#catalogo-produto-{pid}")
                    return _no_cache(RedirectResponse(volta,status_code=303))
                return _no_cache(RedirectResponse(_base(request,chave)+f"/produto/{pid}",status_code=303))
            elif acao in {"adicionar","guardar","comprar","atualizar"} and pid:
                q = form.get("quantidade","")
                if not re.fullmatch(r"[0-9]{1,3}",q) or not 1<=int(q)<=S.MAX_QUANTIDADE:
                    raise S.LojaErro("Informe uma quantidade válida (até 999).")
                if not S.catalogo(env,site,publicar=True,produtos=[pid],limite=1):
                    raise S.LojaErro("Esse produto não está disponível.")
                total = int(q)+(quantidades.get(pid,0) if acao!="atualizar" else 0)
                if total>S.MAX_QUANTIDADE or (pid not in quantidades and len(quantidades)>=S.MAX_ITENS):
                    raise S.LojaErro("Limite do carrinho atingido.")
                C.validar_quantidades(env,{pid:total})
                quantidades[pid]=total
                if acao == "comprar":
                    if A.cliente_atual(env, site, sessao.get("cliente_token")) or S.compra_visitante_habilitada(env, site):
                        destino += "#checkout"
                    else:
                        destino = _base(request, chave) + "/conta"
                elif acao == "guardar":
                    destino = _base(request,chave)+f"/produto/{pid}?adicionado=1"
            elif acao == "cotar_frete":
                itens, _ = S.carrinho(env,site,quantidades,sessao.get("cupom_promocao", ""), cliente_token=sessao.get("cliente_token"),
                                      pagamento_cotado_id=_id(sessao.get("pagamento_cotado")))
                if not itens or len(itens) != len(quantidades) or not F.configuracao(env.company_id):
                    raise S.LojaErro("Não há itens disponíveis para calcular o frete online.")
                dados = {k: form.get(k,"")[:254] for k in F.CAMPOS}
                endereco = F.Endereco.ler(dados)
                sessao.pop("fretes",None)
                sessao["fretes"] = await run_in_threadpool(
                    F.cotar, env.company_id, site.id, sessao, quantidades, endereco)
                request.session[SESSAO] = sessao
                dados["endereco"] = endereco.texto()
                msg = "" if sessao["fretes"] else "Nenhuma transportadora respondeu para este endereço. Confira os dados ou escolha outra opção."
                return render_loja(request,chave,env,site,S.LOJA+"/carrinho",erro=msg,dados=dados)
            elif acao == "cotar_pagamento":
                from ..addons.mooduo_ecommerce import pagamento_promocao as PP

                escolhido = _id(form.get("pagamento"))
                cliente = A.cliente_atual(env, site, sessao.get("cliente_token"))
                visitante = (not cliente and not sessao.get("cliente_token")
                             and S.compra_visitante_habilitada(env, site))
                opcao, _ = PP.cotar(env, escolhido)
                if not opcao or (not cliente and (not visitante or opcao["tipo"] != "a_combinar")):
                    raise S.LojaErro("Selecione uma forma de pagamento disponível.")
                sessao["pagamento_cotado"] = str(escolhido)
                request.session[SESSAO] = sessao
                dados = {k:form.get(k, "")[:254] for k in ("nome","email","telefone","endereco","entrega",*F.CAMPOS)}
                return render_loja(request, chave, env, site, S.LOJA + "/carrinho", dados=dados)
            elif acao == "fechar":
                cliente = A.cliente_atual(env, site, sessao.get("cliente_token"))
                visitante = (not cliente and form.get("comprar_visitante") == "1"
                             and not sessao.get("cliente_token") and S.compra_visitante_habilitada(env, site))
                if not cliente and not visitante:
                    return _no_cache(RedirectResponse(_base(request, chave) + "/conta", status_code=303))
                codigo_visitante = sessao.get("codigo_visitante") if visitante else None
                entrega = _id(form.get("entrega"))
                subtotal = S.moeda(form.get("subtotal",""))
                frete = S.moeda(form.get(f"frete_{entrega}",""))
                dados = {k:form.get(k,"") for k in ("nome","email","telefone","cep","endereco")}
                cotada = None
                if entrega in F.IDS.values():
                    endereco = F.Endereco.ler({k:form.get(k,"") for k in F.CAMPOS})
                    if dados["endereco"] != endereco.texto():
                        raise S.LojaErro("O endereço mudou. Calcule o frete de novo.")
                    cotada = next((x for x in F.opcoes(env.company_id,site.id,sessao,quantidades,endereco) if x["id"] == entrega), None)
                    if cotada is None:
                        raise S.LojaErro("A cotação venceu ou o carrinho mudou. Calcule o frete de novo.")
                numero = S.fechar(env,site,chave=uuid.UUID(sessao["chave"]),quantidades=quantidades,dados=dados,
                                  entrega_id=entrega,pagamento_id=_id(form.get("pagamento")),
                                  total_exibido=subtotal+frete, entrega_cotada=cotada,
                                  cliente_token=sessao.get("cliente_token"), codigo_visitante=codigo_visitante,
                                  cupom=sessao.get("cupom_promocao", ""),
                                  pagamento_cotado_id=_id(sessao.get("pagamento_cotado")))
                sessao.pop("fretes",None)
                sessao.pop("cupom_promocao", None)
                sessao.update(itens={}, ultimo=numero, ultimo_chave=sessao["chave"], token=novo_token(),
                              ultimo_cliente=str(cliente["id"]) if cliente else None,
                              ultimo_codigo_visitante=codigo_visitante)
                _novo_carrinho(sessao)
                request.session[SESSAO] = sessao
                return _no_cache(RedirectResponse(_base(request,chave)+"/pedido-recebido",status_code=303))
            else:
                raise HTTPException(422)
        except (ValueError,InvalidOperation) as exc:
            msg = str(exc) if isinstance(exc,ValueError) else "Atualize o carrinho e tente novamente."
            dados = {k:form.get(k,"")[:254] for k in ("nome","email","telefone","endereco",*F.CAMPOS)}
            return render_loja(request,chave,env,site,S.LOJA+"/carrinho",erro=msg,codigo=422,dados=dados)
        sessao.pop("fretes",None)
        sessao["itens"] = {str(k):v for k,v in quantidades.items()}
        _novo_carrinho(sessao)
        request.session[SESSAO] = sessao
        if acao in {"atualizar", "remover"} and form.get("gaveta") == "1":
            destino = _base(request, chave) + "/carrinho?abrir_carrinho=1"
        return _no_cache(RedirectResponse(destino,status_code=303))


def contexto_admin(request):
    _,load_context,_,_ = _web()
    ctx = load_context(request)
    if not ctx["user"]["is_admin"]:
        raise HTTPException(403)
    return ctx


def _site(env):
    from ..orm import Filter

    if not S.instalada(env):
        raise HTTPException(404)
    site = env["site.site"].search(Filter.eq("company_id",env.company_id),limit=1)
    if not site:
        raise HTTPException(409,"Crie o site da empresa antes de configurar a loja.")
    return site


def _render_admin(request, modo, ctx, **kw):
    _,_,render,_ = _web()
    return render(request,"ecommerce_admin.html",ctx,modo=modo,configuracoes=CONFIG,rotulos=ROTULOS,**kw)


@router.get("")
@router.get("/produtos")
def produtos(request: Request, q: str = Query("", max_length=120), p: int = Query(0, ge=0, le=1000),
             view: str = "list", publicados: bool = False):
    from .app import url_with

    env_of, _, _, _ = _web()
    ctx = contexto_admin(request)
    q = q.strip()
    view = view if view in ("list", "kanban", "painel") else "list"
    with env_of(ctx) as env:
        site = _site(env)
        rs = S.catalogo(env, site, q=q, publicar=publicados, offset=p * 30) if view != "painel" else []
        cards = []
        if view == "painel":
            total, publicados_n = env.conn.execute("""
                SELECT count(*), count(*) FILTER (WHERE l.publicado AND p.ativo AND p.preco_base>0)
                FROM core_produto p LEFT JOIN ecommerce_publicacao l
                  ON l.produto_id=p.id AND l.company_id=p.company_id AND l.site_id=%s
                WHERE p.company_id=%s AND p.deleted_at IS NULL
                  AND strpos(lower(p.nome || ' ' || coalesce(p.sku,'')),lower(%s))>0
            """, (site.id, env.company_id, q)).fetchone()
            cards = [{"label": "Produtos", "valor": publicados_n if publicados else total,
                      "href": url_with(request, view="list", p=None)},
                     {"label": "Publicados", "valor": publicados_n,
                      "href": url_with(request, view="list", publicados=1, p=None)}]
        return _render_admin(request, "produtos", ctx, rows=rs[:30], proxima=len(rs)>30, p=p, q=q,
                             site=site.subdominio, view=view, cards=cards, publicados=publicados)


@router.get("/produtos/{pid:uuid}")
def produto(request: Request, pid: uuid.UUID):
    env_of,_,_,_ = _web()
    ctx = contexto_admin(request)
    with env_of(ctx) as env:
        site = _site(env)
        rs = S.catalogo(env,site,produtos=[pid],limite=1)
        if not rs:
            raise HTTPException(404)
        return _render_admin(request,"produto",ctx,item=rs[0],categorias=S.categorias(env,site),
                             fotos_produto=[f for f in D.fotos(env,site,pid) if f['mime'] != M.MIME_VIDEO])


def _salvar(request, destino, fn):
    env_of,_,_,toast = _web()
    ctx = contexto_admin(request)
    try:
        with env_of(ctx) as env:
            fn(env,_site(env))
    except S.LojaErro as exc:
        toast(request,"error",str(exc))
    else:
        toast(request,"success","Alteração salva.")
    return RedirectResponse(destino,status_code=303)


@router.post("/produtos/{pid:uuid}")
def publicar(request: Request, pid: uuid.UUID, publicado: bool = Form(False), categoria: str = Form(""),
             descricao: str = Form(""), foto: UploadFile | None = File(None), remover_foto: bool = Form(False),
             video_url: str = Form(""), garantia: str = Form(""), grupo_variante: str = Form(""),
             rotulo_variante: str = Form("")):
    from ..addons.mooduo_website.midia import MAX_ENVIO, guardar
    from ..addons.mooduo_website.servico_erro import SiteErro

    def salvar(env,site):
        M.bloquear(env,site,pid)
        produtos = S.catalogo(env,site,produtos=[pid],limite=1)
        if not produtos:
            raise HTTPException(404)
        video = D.normalizar_video(video_url)
        if len(garantia.strip())>240:
            raise S.LojaErro("Descreva a garantia em até 240 caracteres.")
        grupo = " ".join(grupo_variante.split()).casefold()
        rotulo = " ".join(rotulo_variante.split())
        if len(grupo)>80 or len(rotulo)>50 or bool(grupo)!=bool(rotulo):
            raise S.LojaErro("Preencha grupo e opção juntos (até 80 e 50 caracteres, respectivamente).")
        imagem = None if remover_foto else produtos[0]["imagem_id"]
        if remover_foto or (foto and foto.filename):
            M.limpar_video_da_capa(env,site,pid)
        if foto and foto.filename:
            dados = foto.file.read(MAX_ENVIO+1)
            try:
                imagem = guardar(env,site,foto.filename,dados,prefixo=M.PREFIXO_PRIVADO).id
            except SiteErro as exc:
                raise S.LojaErro(str(exc)) from exc
        S.publicar_produto(env,site,pid,ativo=publicado,categoria=_id(categoria),descricao=descricao,imagem_id=imagem)
        D.salvar_detalhes(env,site,pid,video,garantia.strip(),grupo,rotulo)

    return _salvar(request,f"/site/ecommerce/produtos/{pid}",salvar)


@router.post("/produtos/{pid:uuid}/galeria")
def adicionar_galeria(request: Request, pid: uuid.UUID, foto: UploadFile = File(...)):
    from ..addons.mooduo_website.midia import MAX_ENVIO, guardar
    from ..addons.mooduo_website.servico_erro import SiteErro

    def salvar(env,site):
        rs = S.catalogo(env,site,produtos=[pid],limite=1)
        if not rs or not rs[0]["tem_publicacao"]:
            raise HTTPException(404)
        try:
            posicao = D.posicao_livre(env,site,pid)
            midia = guardar(env,site,foto.filename or "imagem",foto.file.read(MAX_ENVIO+1),
                          prefixo=M.PREFIXO_PRIVADO)
            D.acrescentar_foto(env,site,pid,midia.id,posicao)
        except SiteErro as exc:
            raise S.LojaErro(str(exc)) from exc

    return _salvar(request,f"/site/ecommerce/produtos/{pid}",salvar)


@router.post("/produtos/{pid:uuid}/galeria/{midia_id:uuid}/remover")
def remover_galeria(request: Request, pid: uuid.UUID, midia_id: uuid.UUID):
    return _salvar(request,f"/site/ecommerce/produtos/{pid}",
                   lambda env,site:D.remover_foto(env,site,pid,midia_id))


def _slot_resultado(request, pid, posicao, fn):
    from ..addons.mooduo_website.servico_erro import SiteErro

    env_of,_,_,toast = _web()
    ctx = contexto_admin(request)
    ajax = request.headers.get("accept") == "application/json"
    destino = f"/produtos/{pid}?tab=ecommerce"
    try:
        with env_of(ctx) as env:
            site = _site(env)
            if not 0 <= posicao < M.SLOTS or not S.catalogo(env,site,produtos=[pid],limite=1):
                raise HTTPException(404)
            fn(env, site)
            slot = M.slots(env, site, pid).get(posicao)
    except (S.LojaErro, SiteErro) as exc:
        if ajax:
            return JSONResponse({"erro": str(exc)}, status_code=422)
        toast(request,"error",str(exc))
    else:
        if ajax:
            return {"slot": {"tipo": "video" if slot["mime"] == M.MIME_VIDEO else "imagem",
                             "url": f"/site/ecommerce/produtos/{pid}/slots/{posicao}/arquivo?v={slot['midia_id']}"}
                    if slot else None}
        toast(request,"success","Mídia da loja atualizada.")
    return RedirectResponse(destino, status_code=303)


@router.post("/produtos/{pid:uuid}/slots/{posicao:int}")
def enviar_slot(request: Request, pid: uuid.UUID, posicao: int, arquivo: UploadFile = File(...)):
    return _slot_resultado(request, pid, posicao, lambda env, site: M.vincular(
        env, site, pid, posicao, arquivo.filename or "mídia", arquivo.file.read(M.MAX_VIDEO + 1)))


@router.post("/produtos/{pid:uuid}/slots/{posicao:int}/remover")
def apagar_slot(request: Request, pid: uuid.UUID, posicao: int):
    return _slot_resultado(request, pid, posicao, lambda env, site: M.remover(env, site, pid, posicao))


@router.get("/produtos/{pid:uuid}/slots/{posicao:int}/arquivo")
def ver_slot(request: Request, pid: uuid.UUID, posicao: int, poster: bool = False):
    from ..addons.mooduo_website.midia import pasta

    env_of,_,_,_ = _web()
    ctx = contexto_admin(request)
    with env_of(ctx) as env:
        site = _site(env)
        cat = S.catalogo(env,site,produtos=[pid],limite=1)
        if not 0 <= posicao <= 8 or not cat:
            raise HTTPException(404)
        slot = M.slots(env, site, pid).get(posicao)
        ident = cat[0]["imagem_id"] if posicao == 0 and poster else slot["midia_id"] if slot else None
        rec = env["site.midia"].browse([ident]) if ident else None
        if not rec or rec.site_id != site.id or rec.company_id != env.company_id:
            raise HTTPException(404)
        caminho = pasta() / rec.chave
        if not caminho.is_file():
            raise HTTPException(404)
        return FileResponse(caminho, media_type=rec.mime,
                            headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})


@router.get("/categorias")
def categorias(request: Request, q: str = Query("", max_length=100), offset: int = Query(0, ge=0, le=500000),
               f: list[str] = Query(default=[]), view: str = "list"):
    from .app import url_with

    env_of, _, render, _ = _web()
    ctx = contexto_admin(request)
    q = q.strip()
    view = view if view in ("list", "kanban", "painel") else "list"
    base = "/site/ecommerce/categorias"
    opcoes = [("com", "publicacao", "Com produtos"), ("sem", "publicacao", "Sem produtos")]
    filtros = [v for v, _, _ in opcoes if v in f]
    facets = ([{"kind": "search", "label": q, "remove": url_with(request, q=None, offset=None)}] if q else [])
    facets += [{"kind": "filter", "label": label, "remove": url_with(request, f=[x for x in filtros if x != v],
                                                                  offset=None)}
               for v, _, label in opcoes if v in filtros]
    with env_of(ctx) as env:
        site = _site(env)
        with env.conn.cursor(row_factory=dict_row) as cur:
            cur.execute("""
                SELECT c.id,c.nome,count(p.id)::int AS produtos
                FROM ecommerce_categoria c
                LEFT JOIN ecommerce_publicacao l
                  ON l.categoria_id=c.id AND l.site_id=c.site_id AND l.company_id=c.company_id AND l.publicado
                LEFT JOIN core_produto p ON p.id=l.produto_id AND p.company_id=c.company_id
                   AND p.deleted_at IS NULL AND p.ativo AND p.preco_base>0
                WHERE c.company_id=%s AND c.site_id=%s AND strpos(lower(c.nome),lower(%s))>0
                GROUP BY c.id,c.nome ORDER BY c.nome,c.id
            """, (env.company_id, site.id, q))
            linhas = cur.fetchall()
    grupos = {v: [r for r in linhas if bool(r["produtos"]) == (v == "com")] for v, _, _ in opcoes}
    linhas = grupos[filtros[0]] if len(filtros) == 1 else linhas
    cards = [{"label": "Categorias", "valor": len(linhas), "href": url_with(request, view="list", offset=None)}]
    cards += [{"label": label, "valor": len(grupos[v]),
               "href": url_with(request, view="list", f=[v], offset=None)} for v, _, label in opcoes
              if len(filtros) != 1 or v in filtros]
    total, limite = len(linhas), 30
    offset = min(offset // limite, max(0, total - 1) // limite) * limite
    return render(request, "ecommerce_config_lista.html", ctx, titulo="Categorias do e-commerce",
                  campos=(("nome", "Categoria", "texto"), ("produtos", "Produtos publicados", "inteiro")),
                  linhas=linhas[offset:offset + limite], q=q, total=total, offset=offset, limite=limite,
                  filtros=filtros, facets=facets, filter_options=opcoes, view=view, cards=cards,
                  caminho_override=base, secao="categorias", pai=None, ajuda="Organize os produtos da loja por categoria.")


def _categoria_ficha(request, rid=None):
    env_of, _, render, _ = _web()
    ctx = contexto_admin(request)
    with env_of(ctx) as env:
        site = _site(env)
        if rid:
            registro = next((r for r in S.categorias(env, site) if r["id"] == rid), None)
            if not registro:
                raise HTTPException(404)
        else:
            registro = {}
    return render(request, "ecommerce_config_ficha.html", ctx, titulo="Categorias do e-commerce",
                  campos=(("nome", "Nome da categoria", "categoria-nome"),), registro=registro, rid=rid,
                  caminho_override="/site/ecommerce/categorias", secao="categorias", ajuda="Organize os produtos da loja por categoria.")


@router.get("/categorias/novo")
def categoria_nova(request: Request):
    return _categoria_ficha(request)


@router.get("/categorias/{rid:uuid}")
def categoria_editar(request: Request, rid: uuid.UUID):
    return _categoria_ficha(request, rid)


@router.post("/categorias")
def criar_categoria(request: Request, nome: str = Form(...)):
    return _salvar(request, "/site/ecommerce/categorias", lambda env, site: S.criar_categoria(env, site, nome))


@router.post("/categorias/{rid:uuid}")
def salvar_categoria(request: Request, rid: uuid.UUID, nome: str = Form(...)):
    def atualizar(env, site):
        from psycopg.errors import UniqueViolation

        valor = nome.strip()
        if not 1 <= len(valor) <= 100:
            raise S.LojaErro("Informe um nome de categoria de até 100 caracteres.")
        try:
            with env.conn.transaction():
                alterado = env.conn.execute(
                    "UPDATE ecommerce_categoria SET nome=%s WHERE company_id=%s AND site_id=%s AND id=%s RETURNING id",
                    (valor, env.company_id, site.id, rid)).fetchone()
        except UniqueViolation as exc:
            raise S.LojaErro("Essa categoria já existe neste site.") from exc
        if not alterado:
            raise HTTPException(404)

    return _salvar(request, f"/site/ecommerce/categorias/{rid}", atualizar)


TONS_PEDIDOS = {"pendente": "o-badge-wait", "recebido": "o-badge-info",
                "pago": "o-badge-ok", "cancelado": "o-badge-muted"}


@router.get("/pedidos")
@router.get("/pedidos-nao-pagos")
def pedidos(request: Request, q: str = "", f: list[str] = Query(default=[]),
            offset: int = Query(0, ge=0), p: int = Query(0, ge=0, le=1000), view: str = "list"):
    from .app import url_with

    env_of, _, render, _ = _web()
    ctx = contexto_admin(request)
    view = view if view in ("list", "kanban", "painel") else "list"
    nao_pagos = request.url.path.endswith("/pedidos-nao-pagos")
    estados = ("pendente", "recebido") if nao_pagos else tuple(ROTULOS)
    f = [e for e in estados if e in f]
    q = q[:120].strip()
    facets = ([{"kind": "search", "label": q, "remove": url_with(request, q=None, p=None)}] if q else [])
    facets += [{"kind": "filter", "label": ROTULOS[e],
                "remove": url_with(request, f=[x for x in f if x != e], p=None)} for e in f]
    limite = 30
    if p and "offset" not in request.query_params:
        return RedirectResponse(url_with(request, offset=p * limite, p=None), status_code=303)
    with env_of(ctx) as env:
        site = _site(env)
        filtros = {"q": q, "nao_pagos": nao_pagos, "estados": f}
        total = S.contar_pedidos(env, site, **filtros)
        offset = min(offset // limite, max(0, total - 1) // limite) * limite
        rows = S.pedidos(env, site, offset=offset, **filtros)[:limite] if view != "painel" else []
        cards = []
        if view == "painel":
            cards = [{"label": "Pedidos", "valor": total, "href": url_with(request, view="list", offset=None, p=None)}]
            for estado in estados:
                if f and estado not in f:
                    continue
                n = S.contar_pedidos(env, site, q=q, nao_pagos=nao_pagos, estados=[estado])
                cards.append({"label": ROTULOS[estado], "valor": n,
                              "href": url_with(request, view="list", f=[estado], offset=None, p=None)})
    return render(request, "ecommerce_pedidos.html", ctx, rows=rows, q=q, f=f, facets=facets,
                  base=request.url.path, offset=offset, limite=limite, total=total, nao_pagos=nao_pagos, view=view, cards=cards,
                  titulo="Pedidos não pagos" if nao_pagos else "Pedidos",
                  filtros=[(e, "situacao", ROTULOS[e]) for e in estados], rotulos=ROTULOS, tons=TONS_PEDIDOS)


@router.get("/pedidos/{pid:uuid}")
def ficha(request: Request, pid: uuid.UUID):
    env_of, _, render, _ = _web()
    ctx = contexto_admin(request)
    with env_of(ctx) as env:
        item = S.ficha(env, _site(env), pid)
        if not item:
            raise HTTPException(404)
        checkout = P.situacao(env, pid)
        conciliar = False
        if (checkout and checkout["provedor"] == "Mercado Pago" and checkout["reembolsado_centavos"]
                and checkout["reembolsado_centavos"] == checkout["centavos"]
                and checkout["financeiro"] == "pendente" and item["estado"] == "pago" and item["venda_id"]):
            from ..addons.mooduo_fatura.promocoes import _historico

            hist = _historico(env, "ecommerce", pid)
            conciliar = bool(hist and hist[0] == "confirmado")
    return render(request, "ecommerce_pedido_ficha.html", ctx, item=item, checkout=checkout,
                  conciliar=conciliar, rotulos=ROTULOS, tons=TONS_PEDIDOS)


@router.post("/pedidos/{pid:uuid}/encaminhar")
def encaminhar(request: Request, pid: uuid.UUID):
    return _salvar(request,f"/site/ecommerce/pedidos/{pid}",lambda env,site:S.encaminhar(env,site,pid))


@router.post("/pedidos/{pid:uuid}/situacao")
def situacao(request: Request, pid: uuid.UUID, estado: str = Form(...)):
    def salvar(env,site):
        if P.situacao(env,pid):
            raise S.LojaErro("Pedido online: o estado de pagamento é confirmado pelo provedor.")
        S.situacao(env,site,pid,estado)

    return _salvar(request,f"/site/ecommerce/pedidos/{pid}",salvar)


@router.post("/pedidos/{pid:uuid}/conciliar-reembolso")
def conciliar_reembolso(request: Request, pid: uuid.UUID):
    return _salvar(request,f"/site/ecommerce/pedidos/{pid}",lambda env,site:S.conciliar_reembolso(env,site,pid))


_VINCULOS = "/site/ecommerce/config/vinculos-comerciais"


@router.get("/config/vinculos-comerciais")
def vinculos_comerciais(request: Request, q: str = Query("", max_length=120),
                        f: list[str] = Query(default=[]), view: str = "list",
                        offset: int = Query(0, ge=0, le=500000)):
    from .app import eh_celular, url_with
    from ..addons.mooduo_ecommerce import vinculo_comercial as V

    env_of, _, render, _ = _web()
    ctx = contexto_admin(request)
    view = view if view in ("list", "kanban", "painel") else "list"
    if eh_celular(request) and view == "list":
        view = "kanban"
    filtros = [("vinculado", "vinculo", "Com vínculo"), ("sem_vinculo", "vinculo", "Sem vínculo")]
    ativos = [v for v, _, _ in filtros if v in f]
    estado = ativos[0] if len(ativos) == 1 else ""
    facets = ([{"kind": "search", "label": q, "remove": url_with(request, q=None, offset=None)}] if q else [])
    facets += [{"kind": "filter", "label": label, "remove": url_with(request, f=[x for x in ativos if x != v], offset=None)}
               for v, _, label in filtros if v in ativos]
    with env_of(ctx) as env:
        site = _site(env)
        _, total = V.contas(env, site, q=q, estado=estado, limite=0)
        offset = min(offset // 30, max(0, total - 1) // 30) * 30
        linhas, total = V.contas(env, site, q=q, estado=estado, offset=offset)
        cards = [{"label": "Contas", "valor": total, "href": url_with(request, view="list", offset=None)}]
        for v, _, label in filtros:
            if estado and estado != v:
                continue
            _, n = V.contas(env, site, q=q, estado=v, limite=0)
            cards.append({"label": label, "valor": n, "href": url_with(request, view="list", f=[v], offset=None)})
    return _no_cache(render(request, "ecommerce_config_lista.html", ctx, titulo="Vínculos comerciais",
                  campos=(("nome", "Conta da loja", "texto"), ("email", "E-mail", "texto"),
                          ("parceiro", "Cliente ERP", "texto"), ("grupo", "Grupo", "texto")),
                  linhas=linhas, q=q, total=total, offset=offset, limite=30, filtros=ativos, facets=facets,
                  filter_options=filtros, view=view, cards=cards, caminho_override=_VINCULOS, secao="vinculos-comerciais",
                  pai=None, ajuda="", no_new=True, kanban_no_celular=True))


@router.get("/config/vinculos-comerciais/{rid:uuid}")
def ficha_vinculo_comercial(request: Request, rid: uuid.UUID, busca: str = Query("", max_length=120)):
    from ..addons.mooduo_ecommerce import vinculo_comercial as V

    env_of, _, render, _ = _web()
    ctx = contexto_admin(request)
    with env_of(ctx) as env:
        site = _site(env)
        linhas, _ = V.contas(env, site, rid=rid, limite=1)
        if not linhas:
            raise HTTPException(404)
        registro = linhas[0]
        candidatos = V.candidatos(env, q=busca, atual=registro["parceiro_id"])
    return _no_cache(render(request, "ecommerce_vinculo_comercial.html", ctx, caminho=_VINCULOS,
                             registro=registro, candidatos=candidatos, busca=busca))


@router.post("/config/vinculos-comerciais/{rid:uuid}")
def salvar_vinculo_comercial(request: Request, rid: uuid.UUID, parceiro_id: str = Form("")):
    from ..addons.mooduo_ecommerce import vinculo_comercial as V

    def salvar(env, site):
        parceiro = _id(parceiro_id)
        if parceiro_id and parceiro is None:
            raise S.LojaErro("Selecione um cadastro válido.")
        V.vincular(env, site, rid, parceiro)

    return _salvar(request, f"{_VINCULOS}/{rid}", salvar)


_FORMAS_PROMOCIONAIS = "/site/ecommerce/config/formas-promocionais"


@router.get("/config/formas-promocionais")
def formas_promocionais(request: Request, q: str = Query("", max_length=120),
                       f: list[str] = Query(default=[]), view: str = "list",
                       offset: int = Query(0, ge=0, le=500000)):
    from .app import eh_celular, url_with
    from ..addons.mooduo_ecommerce import pagamento_promocao as PP

    env_of, _, render, _ = _web()
    ctx = contexto_admin(request)
    view = view if view in ("list", "kanban", "painel") else "list"
    if eh_celular(request) and view == "list":
        view = "kanban"
    filtros = [("vinculado", "vinculo", "Mapeamento completo"), ("sem_vinculo", "vinculo", "Incompleto")]
    ativos = [v for v, _, _ in filtros if v in f]
    facets = ([{"kind": "search", "label": q, "remove": url_with(request, q=None, offset=None)}] if q else [])
    facets += [{"kind": "filter", "label": label, "remove": url_with(request, f=[x for x in ativos if x != v], offset=None)}
               for v, _, label in filtros if v in ativos]
    with env_of(ctx) as env:
        _site(env)
        linhas = PP.cadastros(env)
    linhas = [r for r in linhas if q.casefold() in (r["nome"] + " " + r["vinculos"]).casefold()]
    if len(ativos) == 1:
        linhas = [r for r in linhas if r["ativo"] == (ativos[0] == "vinculado")]
    total = len(linhas)
    offset = min(offset // 30, max(0, total - 1) // 30) * 30
    cards = [{"label": "Opções", "valor": total, "href": url_with(request, view="list", offset=None)}]
    cards += [{"label": label, "valor": sum(r["ativo"] == (v == "vinculado") for r in linhas),
               "href": url_with(request, view="list", f=[v], offset=None)}
              for v, _, label in filtros if len(ativos) != 1 or v in ativos]
    return _no_cache(render(request, "ecommerce_config_lista.html", ctx, titulo="Formas ERP para promoções",
                  campos=(("nome", "Opção da loja", "texto"), ("meios", "Meios", "texto"),
                          ("vinculos", "Formas ERP", "texto")),
                  linhas=linhas[offset:offset+30], q=q, total=total, offset=offset, limite=30, filtros=ativos,
                  facets=facets, filter_options=filtros, view=view, cards=cards, caminho_override=_FORMAS_PROMOCIONAIS,
                  secao="formas-promocionais", pai=None, ajuda="", no_new=True, kanban_no_celular=True,
                  status_rotulos=("Completo", "Incompleto")))


@router.get("/config/formas-promocionais/{rid:uuid}")
def ficha_forma_promocional(request: Request, rid: uuid.UUID):
    from ..addons.mooduo_ecommerce import pagamento_promocao as PP

    env_of, _, render, _ = _web()
    ctx = contexto_admin(request)
    with env_of(ctx) as env:
        _site(env)
        registro = PP.ficha(env, rid)
        if not registro:
            raise HTTPException(404)
    return _no_cache(render(request, "ecommerce_forma_promocional.html", ctx,
                             caminho=_FORMAS_PROMOCIONAIS, registro=registro))


@router.post("/config/formas-promocionais/{rid:uuid}")
def salvar_forma_promocional(request: Request, rid: uuid.UUID, manual: str = Form(""),
                            pix: str = Form(""), cartao_credito: str = Form("")):
    from ..addons.mooduo_ecommerce import pagamento_promocao as PP

    def salvar(env, site):
        ficha = PP.ficha(env, rid)
        if not ficha:
            raise S.LojaErro("Opção indisponível.")
        valores = {"manual": manual, "pix": pix, "cartao_credito": cartao_credito}
        validos = {c["codigo"] for c in ficha["componentes"]}
        if any(v and (_id(v) is None or c not in validos) for c, v in valores.items()):
            raise S.LojaErro("Selecione formas válidas para esta opção.")
        PP.salvar(env, rid, {c: _id(valores[c]) for c in validos})

    return _salvar(request, f"{_FORMAS_PROMOCIONAIS}/{rid}", salvar)


@router.get("/config/visitante")
def config_visitante(request: Request):
    env_of, _, render, _ = _web()
    ctx = contexto_admin(request)
    with env_of(ctx) as env:
        site = _site(env)
        ativo = S.compra_visitante_habilitada(env, site)
    return render(request, "ecommerce_visitante.html", ctx, ativo=ativo)


@router.post("/config/visitante")
def salvar_config_visitante(request: Request, ativo: bool = Form(False)):
    return _salvar(request, "/site/ecommerce/config/visitante",
                   lambda env, site: S.configurar_compra_visitante(env, site, ativo))


@router.get("/config/infinitepay")
def config_online(request: Request):
    env_of,_,render,_ = _web()
    ctx = contexto_admin(request)
    with env_of(ctx) as env:
        _site(env)
        dados = online.definicoes(env)
    return render(request,"ecommerce_infinitepay.html",ctx,dados=dados)


@router.post("/config/infinitepay")
def salvar_online(request: Request, ativo: bool = Form(False), pix: bool = Form(False),
                  baixa: bool = Form(False)):
    return _salvar(request,"/site/ecommerce/config/infinitepay",
                   lambda env,site:online.configurar(env,ativo=ativo,pix=pix,baixar=baixa))


@router.get("/relatorios")
def relatorios(request: Request, view: str = "list"):
    env_of,_,_,_ = _web()
    view = view if view in ("list", "kanban", "painel") else "list"
    ctx = contexto_admin(request)
    with env_of(ctx) as env:
        rows = S.relatorio(env, _site(env))
        cards = [{"label": "Pedidos", "valor": sum(r["quantidade"] for r in rows), "href": "/site/ecommerce/pedidos?view=list"}]
        cards += [{"label": ROTULOS[r["estado"]], "valor": r["quantidade"],
                   "href": "/site/ecommerce/pedidos?view=list&f=" + r["estado"]} for r in rows]
        return _render_admin(request, "relatorios", ctx, rows=rows, view=view, cards=cards)
