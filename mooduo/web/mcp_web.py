"""MCP stateless Streamable HTTP (respostas JSON), com autenticação e ferramentas de leitura."""
from __future__ import annotations

import json
from collections import deque
from hmac import compare_digest
from threading import Lock
from time import monotonic
from urllib.parse import urlencode
from uuid import UUID

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse, RedirectResponse, Response
from psycopg.errors import UniqueViolation
from starlette.concurrency import run_in_threadpool

from .. import db
from ..addons.mooduo_core import segmentos
from ..addons.mooduo_mcp import catalogo as K, conexoes as C, consultas as Q, escrita as E
from ..addons.mooduo_mcp import conhecimento as CONH, fotos as F, propostas_lote as P, registro as R
from ..config import settings
from ..modules.manifest import load_manifests
from ..orm import Filter
from ..orm.env import AccessError, Environment
from . import mcp_oauth as oauth
from .limite_login import ip_do_cliente

router = APIRouter()
oauth.instalar_rotas(router)
LIMIT = 32768
VERSOES = ("2025-11-25", "2025-06-18", "2025-03-26")
MODELO = "core.produto"
NOME = "buscar_produtos"
BASE = "/integracoes/mcp"
STATUS = ("Válida","Expirada","Revogada","Sem acesso")
FERRAMENTA = {
    "name": NOME,
    "description": "Busca produtos ativos por nome ou SKU na empresa da conexão. Somente leitura.",
    "inputSchema": {"type":"object","properties":{
        "busca":{"type":"string","minLength":2,"maxLength":120},
        "limite":{"type":"integer","minimum":1,"maximum":30},
    },"required":["busca"],"additionalProperties":False},
    "securitySchemes":[{"type":"oauth2","scopes":[oauth.ESCOPO]}],
    "annotations":{"readOnlyHint":True,"destructiveHint":False,"idempotentHint":True,"openWorldHint":False},
}
HEADERS = {"Cache-Control":"no-store", "X-Content-Type-Options":"nosniff"}
_LOCK = Lock()
_JANELAS = {}


def _permitir(chave, limite):
    agora = monotonic()
    with _LOCK:
        if len(_JANELAS) >= 4096:
            for antiga, q in tuple(_JANELAS.items()):
                if not q or q[-1] <= agora - 60:
                    _JANELAS.pop(antiga,None)
        if chave not in _JANELAS and len(_JANELAS) >= 4096:
            return False
        q = _JANELAS.setdefault(chave,deque())
        while q and q[0] <= agora - 60:
            q.popleft()
        if len(q) >= limite:
            return False
        q.append(agora)
    return True


def _limite():
    return Response(status_code=429,headers={**HEADERS,"Retry-After":"60"})


def _resposta(ident, *, result=None, erro=None):
    return JSONResponse({"jsonrpc":"2.0","id":ident,**({"error":erro} if erro else {"result":result})},
                        headers=HEADERS)


def _erro(ident, codigo, mensagem):
    return _resposta(ident, erro={"code":codigo,"message":mensagem})


def _texto(objeto, *, falha=False):
    return {"content":[{"type":"text","text":json.dumps(objeto,ensure_ascii=False)}],"isError":falha}


def _disponivel(env, escopo):
    return escopo == "produtos.ler" and MODELO in env and env.acesso.pode(MODELO,"read")


def _snapshot_oauth(env, conexao):
    if not conexao:
        return None, None
    row = env.conn.execute(
        """SELECT k.ferramentas_oauth,k.escopos_oauth,
                  (u.is_admin OR (k.operacoes=ARRAY['search']::text[] AND cardinality(k.modulos_leitura)=0))
             FROM mcp_conexao k JOIN core_user u ON u.id=k.user_id AND u.ativo
            WHERE k.id=%s AND k.company_id=%s AND k.user_id=%s""",
        (conexao, env.company_id, env.user_id),
    ).fetchone()
    if not row:
        return [], []
    nomes, escopos, autorizado = row
    return (nomes, escopos) if autorizado or (nomes is None and escopos is None) else ([], [])


def _restringir_catalogo(env, conexao, ferramentas):
    nomes, escopos = _snapshot_oauth(env, conexao)
    if nomes is None and escopos is None:
        return [f for f in ferramentas if f["name"] not in K.DIRETOS.values()]
    if not nomes or not escopos:
        return []
    autorizadas = set(escopos)
    filtradas = []
    for tool in ferramentas:
        if tool["name"] not in nomes:
            continue
        leitura = tool.get("annotations", {}).get("readOnlyHint") is True
        esquemas = tool.get("securitySchemes", [])
        pedidos = {esc for esquema in esquemas if esquema.get("type") == "oauth2" for esc in esquema.get("scopes", [])}
        permitidos = pedidos.intersection(autorizadas)
        if not permitidos and leitura and tool["name"] in Q.TOOLS and oauth.ESCOPO_MODULOS in autorizadas:
            permitidos = {oauth.ESCOPO_MODULOS}
        if not permitidos:
            alias = oauth.LEITURA if leitura else oauth.ESCRITA
            permitidos = autorizadas.intersection({alias})
        if permitidos:
            novo = [e for e in esquemas if e.get("type") != "oauth2"]
            novo.append({"type": "oauth2", "scopes": sorted(permitidos)})
            filtradas.append({**tool, "securitySchemes": novo})
    return filtradas


def _catalogo(env, escopo, conexao=None):
    ops = K.permitidas(env,conexao)
    consulta = [Q.schema(nome, op, vista) for nome, (op, vista) in Q.liberadas(env, conexao).items()]
    consulta += [E.schema(nome, op) for nome, (_, op) in E.liberadas(env, conexao).items()]
    consulta += [P.definicao(nome, op) for nome, op in P.liberadas(env, conexao).items()]
    consulta += [R.definicao(f) for f in R.disponiveis(env, conexao)]
    if not _disponivel(env,escopo):
        return {"tools": _restringir_catalogo(env, conexao, consulta)}
    busca = [FERRAMENTA] if "search" in ops else []
    disponiveis = busca + [K.definicao(op, env=env) for op in ("read","create","write") if K.disponivel(env,ops,op)] + consulta
    disponiveis += [K.definicao_direta(op, env=env) for op in ("create", "write") if K.disponivel(env, ops, op)]
    if F.disponivel(env, ops):
        disponiveis.append(F.definicao())
    return {"tools": _restringir_catalogo(env, conexao, disponiveis)}


def _chamar(env, parametros):
    if parametros.get("name") != NOME:
        raise ValueError()
    args = parametros.get("arguments",{})
    if not isinstance(args,dict) or set(args)-{"busca","limite"}:
        raise ValueError()
    busca = args.get("busca")
    limite = args.get("limite",20)
    if not isinstance(busca,str) or not 2 <= len(busca.strip()) <= 120 or type(limite) is not int or not 1 <= limite <= 30:
        raise ValueError()
    busca = busca.strip()
    filtro = Filter.and_(Filter.eq("company_id",env.company_id), Filter.eq("ativo",True),
                         Filter.or_(Filter.ilike("nome",busca),Filter.ilike("sku",busca)))
    produtos = env[MODELO].search(filtro, limit=limite)
    return _texto({"produtos":[{"sku":p.sku,"nome":p.nome} for p in produtos],"quantidade":len(produtos)})


def _ferramenta_conhecida(nome):
    """Só nomes do catálogo entram na auditoria; texto arbitrário do cliente nunca é guardado."""
    return isinstance(nome,str) and (nome in P.TOOLS or nome in E.TOOLS or nome in Q.TOOLS
                                     or nome in K.NOMES.values() or nome in K.DIRETOS.values() or nome in R.NOMES or nome == F.NOME)


def _processar(token, corpo, versao):
    empresa = C.empresa_do_token(token)
    if not empresa:
        return _sem_chave()
    with db.pooled_env(user_id=None,company_id=empresa,company_ids=[empresa]) as anonimo:
        principal = C.autenticar(anonimo,token,recurso_oauth=oauth._recurso())
        if not principal:
            return _sem_chave()
        conexao, usuario, escopo = principal
        if not _permitir(("conexao",conexao), 90):
            return _limite()
        env = Environment(anonimo.conn,user_id=usuario,company_id=empresa,company_ids=[empresa],
                          node_id=anonimo.node_id,node_tag=anonimo.node_tag)
        env.apply_db_context()
        inicio = monotonic()
        ferramenta = [None]

        def audit(resposta, metodo=None, resultado="erro"):
            C.registrar_uso(env,conexao,metodo,resultado,ferramenta[0],(monotonic()-inicio)*1000)
            return resposta

        if versao and versao not in VERSOES:
            return JSONResponse({"erro":"Versão MCP não suportada."},status_code=400,headers=HEADERS)
        try:
            req = json.loads(corpo)
        except (ValueError,RecursionError):
            return audit(_erro(None,-32700,"JSON inválido."))
        if not isinstance(req,dict) or req.get("jsonrpc") != "2.0" or not isinstance(req.get("method"),str):
            return audit(_erro(None,-32600,"Requisição inválida."))
        metodo, ident, params = req["method"], req.get("id"), req.get("params",{})
        if "id" in req and ident is not None and type(ident) not in (int,str):
            return audit(_erro(None,-32600,"Identificador inválido."),metodo)
        if "id" not in req:
            return audit(Response(status_code=202,headers=HEADERS),metodo,"notificacao")
        if not isinstance(params,dict):
            return audit(_erro(ident,-32602,"Parâmetros inválidos."),metodo)
        if metodo == "initialize":
            pedido = params.get("protocolVersion")
            return audit(_resposta(ident,result={"protocolVersion":pedido if pedido in VERSOES else VERSOES[0],
                "serverInfo":{"name":"Mooduo","version":"0.1.0"},"capabilities":{"tools":{"listChanged":False}}}),metodo,"ok")
        if metodo == "ping":
            return audit(_resposta(ident,result={}),metodo,"ok")
        if metodo == "tools/list":
            return audit(_resposta(ident,result=_catalogo(env,escopo,conexao)),metodo,"ok")
        if metodo == "tools/call":
            R.contratos_disponiveis(env)
            nome = params.get("name")
            ferramenta[0] = nome if _ferramenta_conhecida(nome) else None
            nomes, escopos_oauth = _snapshot_oauth(env, conexao)
            legado = nomes is None and escopos_oauth is None
            if nome in K.DIRETOS.values() and (legado or oauth.ESCRITA not in (escopos_oauth or ())):
                return audit(_erro(ident, -32602, "Ferramenta indisponivel."), metodo)
            if not legado and (not nomes or not escopos_oauth or not isinstance(nome, str) or nome not in nomes):
                return audit(_erro(ident, -32602, "Ferramenta indisponivel."), metodo)
            if isinstance(nome, str) and nome in P.TOOLS:
                try:
                    with anonimo.conn.transaction():
                        args = params.get("arguments", {})
                        resposta = _texto(P.propor(env, conexao, P.TOOLS[nome], args))
                    return audit(_resposta(ident, result=resposta), metodo, "ok")
                except AccessError:
                    return audit(_erro(ident, -32602, "Ferramenta indisponivel."), metodo)
                except ValueError as exc:
                    return audit(_erro(ident, -32602, str(exc)), metodo)
            if isinstance(nome, str) and nome in E.TOOLS:
                try:
                    with anonimo.conn.transaction():
                        args = params.get("arguments", {})
                        resposta = _texto(E.propor(env, conexao, *E.TOOLS[nome], args))
                    return audit(_resposta(ident,result=resposta),metodo,"ok")
                except (ValueError, AccessError):
                    return audit(_erro(ident,-32602,"Ferramenta ou parâmetros inválidos."),metodo)
            if nome == F.NOME:
                try:
                    with anonimo.conn.transaction():
                        if not _disponivel(env, escopo) or not F.disponivel(env, K.permitidas(env, conexao)):
                            raise AccessError("Ferramenta indisponivel.")
                        resposta = _texto(F.propor(env, conexao, params.get("arguments", {})))
                    return audit(_resposta(ident, result=resposta), metodo, "ok")
                except (ValueError, AccessError):
                    return audit(_erro(ident, -32602, "Ferramenta ou parâmetros inválidos."), metodo)
            if isinstance(nome, str) and nome in Q.TOOLS:
                try:
                    with anonimo.conn.transaction():
                        acesso = Q.liberadas(env, conexao).get(nome)
                        args = params.get("arguments", {})
                        if acesso is None or not isinstance(args, dict):
                            raise ValueError()
                        resposta = _texto(Q.chamar(env, *acesso, args, conexao=conexao))
                    return audit(_resposta(ident,result=resposta),metodo,"ok")
                except (ValueError, AccessError):
                    return audit(_erro(ident,-32602,"Ferramenta ou parâmetros inválidos."),metodo)
            if isinstance(nome, str) and nome in R.NOMES:
                try:
                    with anonimo.conn.transaction():
                        registrada = R.ferramenta(env, nome) if R.conexao_do_usuario(env, conexao) else None
                        if registrada is None or not R.autorizada_conexao(env, registrada, conexao):
                            raise AccessError("Ferramenta indisponivel.")
                        envio_whatsapp = registrada["modelo"] == R.WA.MODELO and registrada["operacao"] == "write"
                        if not envio_whatsapp:
                            resposta = _texto(R.executar(env, registrada, params.get("arguments", {})))
                    if envio_whatsapp:
                        resposta = _texto(R.WA.enviar(usuario, empresa, conexao, nome, params.get("arguments", {})))
                    return audit(_resposta(ident,result=resposta),metodo,"ok")
                except R.ErroRegistro as exc:
                    return audit(_erro(ident,-32602,str(exc)),metodo)
                except (ValueError, AccessError):
                    return audit(_erro(ident,-32602,"Ferramenta ou parâmetros inválidos."),metodo)
            if not _disponivel(env,escopo):
                return audit(_resposta(ident,result=_texto({"erro":"Ferramenta indisponível."},falha=True)),metodo)
            try:
                with anonimo.conn.transaction():
                    ops = K.permitidas(env,conexao)
                    nome = params.get("name")
                    direto = nome in K.DIRETOS.values()
                    op = next((o for o,n in (K.DIRETOS if direto else K.NOMES).items() if n==nome),None)
                    if not op or not K.disponivel(env,ops,op):
                        raise ValueError()
                    args = params.get("arguments",{})
                    if not isinstance(args,dict):
                        raise ValueError()
                    if op=="search":
                        resposta = _chamar(env,params)
                    else:
                        if op=="read":
                            if set(args)!={"sku"}:
                                raise ValueError()
                            dados = K.ler(env,args["sku"])
                        else:
                            dados=K.executar_direto(env,op,args) if direto else K.propor(env,conexao,op,args)
                        resposta=_texto(dados)
                return audit(_resposta(ident,result=resposta),metodo,"ok")
            except ValueError:
                return audit(_erro(ident,-32602,"Ferramenta ou parâmetros inválidos."),metodo)
            except AccessError:
                return audit(_resposta(ident,result=_texto({"erro":"Ferramenta indisponível."},falha=True)),metodo)
        return audit(_erro(ident,-32601,"Método não encontrado."),metodo)


def _sem_chave():
    return JSONResponse({"erro":"Credencial inválida ou expirada."},status_code=401,
                        headers={**HEADERS,"WWW-Authenticate":
                            f'Bearer resource_metadata="{oauth.ISSUER}{oauth.METADATA}", scope="{oauth.ESCOPO_COMPLETO}"'})


@router.post("/mcp")
async def mcp(request: Request):
    # Credenciais privadas não são destinadas a JavaScript de outras origens.
    if "origin" in request.headers:
        return Response(status_code=403,headers=HEADERS)
    if not _permitir(("ip",ip_do_cliente(request)), 240):
        return _limite()
    auth = request.headers.get("authorization","")
    tipo, sep, token = auth.partition(" ")
    if not sep or tipo.lower() != "bearer" or not C.empresa_do_token(token):
        return _sem_chave()
    if token.startswith("mooduo_oauth."):
        oauth._proteger_host(request)
    if request.headers.get("content-type","").split(";",1)[0].strip().lower() != "application/json":
        return Response(status_code=415,headers=HEADERS)
    corpo = bytearray()
    async for bloco in request.stream():
        if len(corpo)+len(bloco)>LIMIT:
            return Response(status_code=413,headers=HEADERS)
        corpo.extend(bloco)
    return await run_in_threadpool(_processar,token,corpo,request.headers.get("mcp-protocol-version"))


@router.api_route("/mcp", methods=["GET","DELETE"], include_in_schema=False)
def sem_stream():
    return Response(status_code=405,headers={**HEADERS,"Allow":"POST"})


def _contexto(request):
    from .app import load_context

    ctx = load_context(request)
    if not ctx["user"].get("is_admin"):
        raise HTTPException(403)
    return ctx


def _csrf_admin(request, fornecido):
    esperado = request.session.get("csrf","")
    if not esperado or not compare_digest(esperado.encode(), fornecido[:128].encode()):
        raise HTTPException(403)


def _pagina(request,ctx,template,**contexto):
    from .app import render

    r = render(request,template,ctx,**contexto)
    r.headers.update(HEADERS)
    r.headers["Referrer-Policy"] = "no-referrer"
    return r


def _admin_env(ctx):
    return db.pooled_env(user_id=ctx["user"]["id"],company_id=ctx["company_id"],company_ids=[ctx["company_id"]])


def _exigir(env):
    if not C.habilitado(env):
        raise HTTPException(404)


@router.get(BASE)
def painel(request: Request, q: str="", f: str="", offset: int=0):
    ctx = _contexto(request)
    q, f, offset = q.strip()[:120], f if f in STATUS else "", max(0, min(offset, 100000))
    with _admin_env(ctx) as env:
        if not C.habilitado(env):
            return _pagina(request,ctx,"mcp_conexoes.html",mcp_desligado=True)
        conexoes,total = C.listar(env,q,f,offset,40)
    facets = []
    if q:
        facets.append({"kind":"search","label":q,"remove":BASE + ("?"+urlencode({"f":f}) if f else "")})
    if f:
        facets.append({"kind":"filter","label":f,"remove":BASE + ("?"+urlencode({"q":q}) if q else "")})
    return _pagina(request,ctx,"mcp_conexoes.html",conexoes=conexoes,statuses=STATUS,
                   q=q,f=f,facets=facets,offset=offset,total=total)


@router.get(BASE+"/novo")
def novo(request: Request):
    ctx = _contexto(request)
    with _admin_env(ctx) as env:
        _exigir(env)
        return _pagina(request,ctx,"mcp_conexao_form.html",usuarios=C.membros(env),consultas=_consultas_chave(env),escrita_etiquetas=_escrita_etiquetas(env))


@router.get(BASE+"/{conexao:uuid}")
def detalhe(request: Request, conexao: UUID):
    ctx = _contexto(request)
    with _admin_env(ctx) as env:
        _exigir(env)
        linhas,_ = C.listar(env,referencia=conexao,limite=1)
        if not linhas:
            raise HTTPException(404)
        operacoes = K.permitidas(env,conexao)
    return _pagina(request,ctx,"mcp_conexao_form.html",conexao=linhas[0],operacoes=operacoes)


@router.get(BASE+"/{conexao:uuid}/ferramentas.json")
def exportar_ferramentas(request: Request, conexao: UUID):
    ctx = _contexto(request)
    with _admin_env(ctx) as env:
        _exigir(env)
        principal = C.principal_exportacao(env,conexao)
        if not principal:
            raise HTTPException(404)
        usuario, escopo = principal
        destino = Environment(env.conn,user_id=usuario,company_id=env.company_id,
                              company_ids=[env.company_id],node_id=env.node_id,node_tag=env.node_tag)
        destino.apply_db_context()
        resultado = _catalogo(destino,escopo,conexao)
    return JSONResponse(resultado,headers={**HEADERS,
        "Content-Disposition": 'attachment; filename="mooduo-mcp-ferramentas.json"'})


def _consultas_chave(env):
    liberadas = K.modulos_consulta_ativos(env)
    return [(cod, nome) for cod, nome, motivo in _opcoes_modulos(env, K.modulos_geraveis(env))
            if cod in liberadas and not motivo]


def _escrita_etiquetas(env):
    return any(codigo == E.ETIQUETA.modulo and modo == "todas"
               for codigo, _, modo in K.modulos_geraveis(env))


@router.post("/integracoes/mcp")
def emitir(request: Request, nome: str=Form(...), usuario: UUID=Form(...), validade: int=Form(30),
           mcp_csrf: str=Form(""), ler: bool=Form(False), criar: bool=Form(False), editar: bool=Form(False),
           consultas: list[str] | None=Form(None), escrita_etiquetas: bool=Form(False),
           registro: bool=Form(False)):
    ctx = _contexto(request)
    _csrf_admin(request,mcp_csrf)
    with _admin_env(ctx) as env:
        _exigir(env)
        try:
            ops = ["search"]+[op for op,on in (("read",ler),("create",criar),("write",editar)) if on]
            consultas = consultas or []
            opcoes = _consultas_chave(env)
            if len(consultas) > len(Q.VIEWS) or set(consultas) - {mod for mod, _ in opcoes}:
                raise C.ConexaoErro("Selecione apenas módulos de consulta gerados nesta empresa.")
            if escrita_etiquetas and (not _escrita_etiquetas(env) or E.ETIQUETA.modulo not in set(consultas)):
                raise C.ConexaoErro("Autorize a leitura de Etiquetas e gere as operações antes de liberar propostas.")
            escrita = [E.ETIQUETA.modulo] if escrita_etiquetas else []
            chave = C.emitir(env,nome,usuario,validade,ops,sorted(set(consultas)),escrita,registro)
        except C.ConexaoErro as exc:
            return _pagina(request,ctx,"mcp_conexao_form.html",usuarios=C.membros(env),
                           consultas=_consultas_chave(env),escrita_etiquetas=_escrita_etiquetas(env),erro_mcp=str(exc))
    return _pagina(request,ctx,"mcp_conexao_form.html",chave_mcp=chave)


@router.post("/integracoes/mcp/{conexao:uuid}/revogar")
def revogar(request: Request, conexao: UUID, mcp_csrf: str=Form("")):
    ctx = _contexto(request)
    _csrf_admin(request,mcp_csrf)
    with _admin_env(ctx) as env:
        _exigir(env)
        if not C.revogar(env,conexao):
            raise HTTPException(404)
    return RedirectResponse("/integracoes/mcp",status_code=303,headers=HEADERS)


def _opcoes_modulos(env, geraveis):
    """Inventário do seletor, não concede acesso nem registra ferramentas."""
    manifestos = load_manifests(settings.addons_path)
    instalados = {linha[0] for linha in env.conn.execute(
        "SELECT name FROM mooduo_module_state WHERE state='installed'").fetchall()}
    estado = segmentos.estado(env.conn, env.company_id)
    disponiveis = {codigo: nome for codigo, nome, _ in geraveis}
    opcoes = []
    for codigo, manifesto in manifestos.items():
        nome = disponiveis.get(codigo) or manifesto.display_name or codigo
        if codigo not in instalados:
            motivo = "não instalado"
        elif codigo in segmentos.OPCIONAIS and not (
            segmentos.ligado_sem_configuracao(codigo, instalados) if estado is None else estado[codigo]
        ):
            motivo = "desligado nesta empresa"
        elif codigo not in disponiveis:
            motivo = "sem ferramentas MCP"
        else:
            motivo = ""
        opcoes.append((codigo, nome, motivo))
    return sorted(opcoes, key=lambda opcao: (bool(opcao[2]), opcao[1].casefold(), opcao[0]))


@router.get(BASE+"/servidor")
def servidor(request: Request, gerado: bool=False):
    ctx = _contexto(request)
    with _admin_env(ctx) as env:
        _exigir(env)
        pagina = _servidor_dados(env)
    return _pagina(request,ctx,"mcp_servidor.html",gerado=gerado,**pagina)


ROTULOS_MODO = {"leitura":"Somente leitura","todas":"Todas"}


def _historico_servidor(env, nomes):
    """Eventos do servidor no formato do histórico lateral dos formulários."""
    itens = []
    for modulo, acao, anterior, modo, quem, quando in K.historico(env):
        nome = nomes.get(modulo, modulo)
        rotulo = ROTULOS_MODO.get(modo, modo)
        if acao == "alterou":
            titulo, texto = f"{nome}: operações alteradas", ""
            mudancas = [{"old":ROTULOS_MODO.get(anterior, anterior or "—"),"new":rotulo,"label":"Operações"}]
        else:
            titulo = f"{nome}: ferramentas geradas" + (" de novo" if acao == "regerou" else "")
            texto, mudancas = f"Operações: {rotulo}", []
        itens.append({"title":titulo,"when":quando,"action":"alterado" if acao == "alterou" else "criado",
                      "changes":mudancas,"texto":texto,"quem":quem})
    return itens


def _servidor_dados(env):
    modulos = K.modulos_geraveis(env)
    opcoes = _opcoes_modulos(env, modulos)
    modos = {codigo: modo for codigo, _, modo in modulos}
    nomes = {codigo: nome for codigo, nome, _ in opcoes}
    atuais = {codigo: (quem, quando) for codigo, _, quem, quando in K.geradas(env)}
    selecionaveis = {codigo for codigo, _, motivo in opcoes if not motivo}   # os que o seletor de "Gerar ferramenta" aceita
    # Parte de `modulos` (como a tela antiga), não de `opcoes`: módulo com ferramentas geradas nunca some da lista.
    geradas = sorted(({"codigo":cod,"nome":nomes.get(cod) or nome or cod,"modo":modo,"rotulo":ROTULOS_MODO.get(modo, modo),
                       "quem":atuais.get(cod, (None, None))[0],"quando":atuais.get(cod, (None, None))[1],
                       "editavel":cod in selecionaveis}
                      for cod, nome, modo in modulos if modo), key=lambda g: (g["nome"].casefold(), g["codigo"]))
    empresa = env.company_id
    registradas = env.conn.execute("SELECT count(*) FROM mcp_ferramenta WHERE company_id=%s",(empresa,)).fetchone()[0]
    conhecimento = env.conn.execute("SELECT count(*) FROM mcp_conhecimento WHERE company_id=%s AND arquivado_em IS NULL",
                                    (empresa,)).fetchone()[0]
    return {"versoes":VERSOES,"recurso_oauth":oauth._recurso(),
            "modulos":[(cod, nome, modos.get(cod)) for cod, nome, _ in opcoes],
            "geradas":geradas,"historico":_historico_servidor(env, nomes),
            "n_registradas":registradas,"n_conhecimento":conhecimento,
            "opcoes":opcoes,"escrita_modulos":[cod for cod, _, _ in opcoes if K.aceita_escrita(cod)]}


@router.post(BASE+"/servidor/gerar-ferramentas")
def gerar_ferramentas(request: Request, modulo: str=Form(""), modo: str=Form(""),
                      mcp_csrf: str=Form("")):
    ctx = _contexto(request)
    _csrf_admin(request,mcp_csrf)
    with _admin_env(ctx) as env:
        _exigir(env)
        try:
            opcoes = _opcoes_modulos(env, K.modulos_geraveis(env))
            if not any(codigo == modulo and not motivo for codigo, _, motivo in opcoes):
                raise ValueError("Este módulo não está disponível para gerar ferramentas MCP nesta empresa.")
            K.gerar(env,modulo,modo)
            if R.gera(modulo) and (modo == "todas" or modulo in R.CAD.MODULOS):
                R.gerar_modulo(env,modulo,modo)
        except ValueError as exc:
            resposta = _pagina(request,ctx,"mcp_servidor.html",gerado=False,erro_mcp=str(exc),**_servidor_dados(env))
            resposta.status_code = 400
            return resposta
    return RedirectResponse(BASE+"/servidor?gerado=1",status_code=303,headers=HEADERS)


@router.get(BASE+"/ferramentas")
def ferramentas(request: Request, registrada: bool=False):
    ctx = _contexto(request)
    with _admin_env(ctx) as env:
        _exigir(env)
        linhas = R.listar(env)
        ja = {(m, op) for _, _, m, op, _, _, _ in linhas}
        disponiveis = [(m, c.titulo, [(op, R.ROTULO_OP[op]) for op in c.operacoes if (m, op) not in ja])
                       for m, c in R.contratos_disponiveis(env).items()]
    return _pagina(request,ctx,"mcp_ferramentas.html",linhas=linhas,disponiveis=[d for d in disponiveis if d[2]],
                   contratos=R.CONTRATOS,rotulos=R.ROTULO_OP,registrada=registrada)


@router.post(BASE+"/ferramentas/registrar")
def registrar_ferramenta(request: Request, modelo: str=Form(""), operacao: str=Form(""), mcp_csrf: str=Form("")):
    ctx = _contexto(request)
    _csrf_admin(request,mcp_csrf)
    with _admin_env(ctx) as env:
        _exigir(env)
        try:
            id_ = R.registrar(env,modelo,operacao)
        except R.ErroRegistro as exc:
            raise HTTPException(400,str(exc)) from exc
    return RedirectResponse(f"{BASE}/ferramentas/{id_}",status_code=303,headers=HEADERS)


@router.get(BASE+"/ferramentas/{ferramenta:uuid}")
def ferramenta_detalhe(request: Request, ferramenta: UUID, salva: bool=False):
    ctx = _contexto(request)
    with _admin_env(ctx) as env:
        _exigir(env)
        f = R.obter(env,ferramenta)
        if not f:
            raise HTTPException(404)
        usuarios = C.membros(env)
    return _pagina(request,ctx,"mcp_ferramenta.html",f=f,usuarios=usuarios,rotulos=R.ROTULO_OP,salva=salva)


@router.post(BASE+"/ferramentas/{ferramenta:uuid}/salvar")
async def ferramenta_salvar(request: Request, ferramenta: UUID):
    ctx = await run_in_threadpool(_contexto, request)
    form = await request.form()
    _csrf_admin(request,str(form.get("mcp_csrf","")))
    try:
        limite = int(str(form.get("limite_max","30")))
        usuarios = {UUID(str(v)) for v in form.getlist("usuario")}
    except ValueError as exc:
        raise HTTPException(400,"Valores inválidos.") from exc
    campos = {k[6:]: (True, f"obrig_{k[6:]}" in form) for k in form if k.startswith("campo_")}

    def gravar():
        with _admin_env(ctx) as env:
            _exigir(env)
            try:
                R.salvar(env,ferramenta,"ativa" in form,limite,campos,usuarios)
            except R.ErroRegistro as exc:
                raise HTTPException(400,str(exc)) from exc
    await run_in_threadpool(gravar)
    return RedirectResponse(f"{BASE}/ferramentas/{ferramenta}?salva=1",status_code=303,headers=HEADERS)


@router.post(BASE+"/ferramentas/{ferramenta:uuid}/remover")
def ferramenta_remover(request: Request, ferramenta: UUID, mcp_csrf: str=Form("")):
    ctx = _contexto(request)
    _csrf_admin(request,mcp_csrf)
    with _admin_env(ctx) as env:
        _exigir(env)
        if not R.remover(env,ferramenta):
            raise HTTPException(404)
    return RedirectResponse(f"{BASE}/ferramentas",status_code=303,headers=HEADERS)


@router.get(BASE+"/conhecimento")
def conhecimento(request: Request, arquivado: bool=False):
    ctx = _contexto(request)
    with _admin_env(ctx) as env:
        _exigir(env)
        linhas = CONH.listar(env)
    return _pagina(request,ctx,"mcp_conhecimento.html",linhas=linhas,arquivado=arquivado)


@router.post(BASE+"/conhecimento/{registro:uuid}/arquivar")
def conhecimento_arquivar(request: Request, registro: UUID, mcp_csrf: str=Form("")):
    ctx = _contexto(request)
    _csrf_admin(request,mcp_csrf)
    with _admin_env(ctx) as env:
        _exigir(env)
        if not CONH.arquivar(env,registro):
            raise HTTPException(404)
    return RedirectResponse(BASE+"/conhecimento?arquivado=1",status_code=303,headers=HEADERS)


def _pagina_fotos(request, ctx, status=200, **extra):
    with _admin_env(ctx) as env:
        _exigir(env)
        envios = F.listar(env)
    resp = _pagina(request, ctx, "mcp_fotos.html", envios=envios, **extra)
    resp.status_code = status
    return resp


@router.get(BASE+"/fotos")
def fotos(request: Request):
    return _pagina_fotos(request, _contexto(request))


@router.post(BASE+"/fotos")
async def fotos_enviar(request: Request, arquivos: list[UploadFile]=File(...), mcp_csrf: str=Form("")):
    ctx = _contexto(request)
    _csrf_admin(request, mcp_csrf)
    arquivos = [a for a in arquivos if a.filename]
    if not arquivos or len(arquivos) > 10:
        return _pagina_fotos(request, ctx, 400, erro_mcp="Escolha de 1 a 10 fotos JPG, PNG ou WebP.")
    lidos = [(a.filename, await a.read(F.MAX_ENVIO+1)) for a in arquivos]

    def gravar():
        novos, erros = [], []
        with _admin_env(ctx) as env:
            _exigir(env)
            for nome, dados in lidos:
                try:
                    with env.conn.transaction():
                        novos.append((nome, F.enviar(env, nome, dados)))
                except ValueError as exc:
                    erros.append(f"{nome[:60]}: {exc}")
        return novos, erros

    novos, erros = await run_in_threadpool(gravar)
    return _pagina_fotos(request, ctx, 200 if novos else 400, novos=novos, erros=erros)


@router.get(BASE+"/propostas-foto/{proposta:uuid}")
def revisar_foto(request: Request, proposta: UUID):
    ctx = _contexto(request)
    with _admin_env(ctx) as env:
        _exigir(env)
        dados = F.obter(env, proposta)
        if not dados:
            raise HTTPException(404)
    return _pagina(request, ctx, "mcp_proposta_foto.html", proposta=proposta, dados=dados)


@router.get(BASE+"/propostas-foto/{proposta:uuid}/imagem")
def imagem_foto(request: Request, proposta: UUID):
    ctx = _contexto(request)
    with _admin_env(ctx) as env:
        _exigir(env)
        dados = F.obter(env, proposta)
        foto = F.imagem(env, proposta) if dados and dados[5] != "rejeitada" else None
        if not foto:
            raise HTTPException(404)
    return Response(foto, media_type="image/jpeg", headers={**HEADERS, "Cache-Control": "private, no-store",
                    "Content-Security-Policy": "default-src 'none'; sandbox", "Content-Disposition": "inline"})


@router.post(BASE+"/propostas-foto/{proposta:uuid}")
def aprovar_foto(request: Request, proposta: UUID, decisao: str=Form(""), mcp_csrf: str=Form("")):
    ctx = _contexto(request)
    _csrf_admin(request, mcp_csrf)
    if decisao not in {"aprovar", "rejeitar"}:
        raise HTTPException(400)
    try:
        with _admin_env(ctx) as env:
            _exigir(env)
            F.decidir(env, proposta, decisao == "aprovar")
    except LookupError as exc:
        raise HTTPException(404) from exc
    except ValueError as exc:
        raise HTTPException(409, "Proposta indisponível. Peça uma nova prévia.") from exc
    except AccessError as exc:
        raise HTTPException(403) from exc
    return RedirectResponse(f"{BASE}/propostas-foto/{proposta}", status_code=303, headers=HEADERS)


@router.get(BASE+"/requisicoes")
def requisicoes(request: Request, offset: int=0):
    ctx = _contexto(request)
    offset = max(0,min(offset,100000))
    with _admin_env(ctx) as env:
        _exigir(env)
        linhas,total = C.requisicoes(env,offset)
    return _pagina(request,ctx,"mcp_requisicoes.html",linhas=linhas,offset=offset,total=total)


@router.get(BASE+"/testar")
def testar(request: Request):
    ctx = _contexto(request)
    with _admin_env(ctx) as env:
        _exigir(env)
    return _pagina(request,ctx,"mcp_testar.html")


@router.post(BASE+"/testar")
def testar_chave(request: Request, chave: str=Form(""), mcp_csrf: str=Form("")):
    ctx = _contexto(request)
    _csrf_admin(request,mcp_csrf)
    with _admin_env(ctx) as env:
        _exigir(env)
        if C.empresa_do_token(chave) == env.company_id:
            principal = C.autenticar(env,chave,recurso_oauth=oauth._recurso())
        else:
            principal = None
        disponiveis = None
        if principal:
            ident,usuario,escopo = principal
            destino = Environment(env.conn,user_id=usuario,company_id=env.company_id,
                                  company_ids=[env.company_id],node_id=env.node_id,node_tag=env.node_tag)
            destino.apply_db_context()
            disponiveis = _catalogo(destino,escopo,ident)["tools"]
    return _pagina(request,ctx,"mcp_testar.html",testado=True,disponiveis=disponiveis)


@router.get(BASE+"/propostas/{proposta:uuid}")
def revisar_proposta(request: Request, proposta: UUID):
    ctx = _contexto(request)
    with _admin_env(ctx) as env:
        _exigir(env)
        linha = K.obter(env,proposta)
        if not linha:
            raise HTTPException(404)
    return _pagina(request,ctx,"mcp_proposta.html",proposta=proposta,dados=linha,rotulos=K.ROTULOS)


@router.post(BASE+"/propostas/{proposta:uuid}")
def aprovar_proposta(request: Request, proposta: UUID, decisao: str=Form(""), mcp_csrf: str=Form("")):
    ctx = _contexto(request)
    _csrf_admin(request,mcp_csrf)
    if decisao not in {"aprovar","rejeitar"}:
        raise HTTPException(400)
    try:
        with _admin_env(ctx) as env:
            _exigir(env)
            K.decidir(env,proposta,decisao=="aprovar")
    except LookupError as exc:
        raise HTTPException(404) from exc
    except ValueError as exc:
        raise HTTPException(409,"Proposta indisponível. Peça uma nova prévia.") from exc
    except AccessError as exc:
        raise HTTPException(403) from exc
    return RedirectResponse(f"{BASE}/propostas/{proposta}",status_code=303,headers=HEADERS)


@router.get(BASE+"/propostas-cadastro/{proposta:uuid}")
def revisar_cadastro(request: Request, proposta: UUID):
    ctx = _contexto(request)
    with _admin_env(ctx) as env:
        _exigir(env)
        dados = E.obter(env, proposta)
        if not dados:
            raise HTTPException(404)
    return _pagina(request, ctx, "mcp_proposta_cadastro.html", proposta=proposta, dados=dados)


@router.post(BASE+"/propostas-cadastro/{proposta:uuid}")
def aprovar_cadastro(request: Request, proposta: UUID, decisao: str=Form(""), mcp_csrf: str=Form("")):
    ctx = _contexto(request)
    _csrf_admin(request, mcp_csrf)
    if decisao not in {"aprovar", "rejeitar"}:
        raise HTTPException(400)
    try:
        with _admin_env(ctx) as env:
            _exigir(env)
            E.decidir(env, proposta, decisao == "aprovar")
    except LookupError as exc:
        raise HTTPException(404) from exc
    except (ValueError, UniqueViolation) as exc:
        raise HTTPException(409, "A etiqueta mudou, o nome já existe ou a proposta não está mais pendente.") from exc
    except AccessError as exc:
        raise HTTPException(403) from exc
    return RedirectResponse(f"{BASE}/propostas-cadastro/{proposta}", status_code=303, headers=HEADERS)


@router.get(P.CAMINHO + "/{proposta:uuid}")
def revisar_lote(request: Request, proposta: UUID):
    ctx = _contexto(request)
    with _admin_env(ctx) as env:
        _exigir(env)
        dados = P.obter(env, proposta)
        if not dados:
            raise HTTPException(404)
    return _pagina(request, ctx, "mcp_proposta_lote.html", proposta=proposta, dados=dados, rotulos=K.ROTULOS)


@router.post(P.CAMINHO + "/{proposta:uuid}")
def aprovar_lote(request: Request, proposta: UUID, decisao: str=Form(""), mcp_csrf: str=Form("")):
    ctx = _contexto(request)
    _csrf_admin(request, mcp_csrf)
    if decisao not in {"aprovar", "rejeitar"}:
        raise HTTPException(400)
    try:
        with _admin_env(ctx) as env:
            _exigir(env)
            P.decidir(env, proposta, decisao == "aprovar")
    except LookupError as exc:
        raise HTTPException(404) from exc
    except (ValueError, UniqueViolation) as exc:
        raise HTTPException(409, "Proposta vencida ou cadastro alterado. Gere uma nova previa.") from exc
    except AccessError as exc:
        raise HTTPException(403) from exc
    return RedirectResponse(f"{P.CAMINHO}/{proposta}", status_code=303, headers=HEADERS)
