"""OAuth público com PKCE; a concessão de acesso depende da sessão ERP."""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import secrets
import time
from urllib.parse import parse_qsl, urlencode, urlsplit
from uuid import UUID, uuid4

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse, Response
from itsdangerous import BadData, URLSafeSerializer
from starlette.concurrency import run_in_threadpool

from .. import db
from ..addons.mooduo_mcp import catalogo as K, conexoes as C
from ..addons.mooduo_mcp import fotos as F, propostas_lote as P, registro as R
from ..addons.mooduo_mcp import consultas as Q
from ..config import settings
from ..mcp_origin import EMISSOR_LEGADO, resolver_emissor

ISSUER = resolver_emissor(os.getenv("MOODUO_MCP_OAUTH_ISSUER"))
ESCOPO = "produtos.ler"
ESCOPO_MODULOS = "modulos.ler"
ESCOPOS_ADICIONAIS = frozenset(P.ESCOPO_OP.values())
LEITURA = "mcp:read"
ESCRITA = "mcp:write"
ESCOPOS_PUBLICOS = (ESCOPO, K.SCOPE, ESCOPO_MODULOS, *P.ESCOPO_OP.values(), LEITURA, ESCRITA)
ESCOPO_COMPLETO = " ".join(ESCOPOS_PUBLICOS)  # o que o servidor anuncia: o cliente pede tudo e o administrador decide no consentimento
PREFIXO = "/mcp/oauth"
METADATA = "/.well-known/oauth-protected-resource/mcp"
RETORNO_CHATGPT = "https://chatgpt.com/connector_platform_oauth_redirect"
PKCE = re.compile(r"[A-Za-z0-9_-]{43}")
VERIFICADOR = re.compile(r"[A-Za-z0-9._~-]{43,128}")
TIPOS = ("authorization_code", "refresh_token")
HEX = r"([0-9a-f]{32})\.([0-9a-f]{64})"
CAB = {"Cache-Control":"no-store","Pragma":"no-cache","Referrer-Policy":"no-referrer",
       "X-Content-Type-Options":"nosniff","X-Frame-Options":"DENY"}


def _escopos(valor):
    partes = set(valor.split()) if isinstance(valor, str) else set()
    return partes if partes <= set(ESCOPOS_PUBLICOS) and partes.intersection({ESCOPO, LEITURA}) else None


def _escopos_do_usuario(escopos, admin):
    """Escopos ampliados só para administrador. Quem não é administrador e segue o anúncio completo do servidor
    conecta só com leitura; pedido explícito de escopo ampliado continua negado."""
    ampliados = {ESCOPO_MODULOS, K.SCOPE, ESCRITA} | ESCOPOS_ADICIONAIS
    if admin or not escopos.intersection(ampliados):
        return escopos
    return {ESCOPO, LEITURA} if escopos == set(ESCOPOS_PUBLICOS) else None


def _operacoes_catalogo(env):
    """Operacoes adicionais geradas na empresa e permitidas ao usuario atual."""
    politica = K.politica(env)
    return [op for op in ("read", "create", "write") if K.disponivel(env, politica, op)] + P.operacoes_geradas(env)


def _snapshot(env, escopos, admin):
    """Opcoes exatas desta empresa/usuario, limitadas pelo pedido do cliente."""
    base = {"leitura": ["search"], "escrita": [], "modulos": [], "consultas": [], "reg_leitura": [], "reg_escrita": [], "chat_versoes": {}, "chat_corpo": False}
    if not admin:
        return base
    efetivas = _operacoes_catalogo(env)
    if "read" in efetivas and escopos.intersection({LEITURA, K.SCOPE}):
        base["leitura"].append("read")
    base["escrita"] = [
        op for op in efetivas
        if op != "read" and escopos.intersection({ESCRITA, P.ESCOPO_OP.get(op, K.SCOPE)})
    ]
    for f in R.disponiveis_do_usuario(env):
        if R.protegido(f["modelo"]):
            versao = R.versao_protegida(env, f)
            if versao is not None:
                base["chat_versoes"][f["nome"]] = versao
                if f["modelo"] == R.CH_MCP.MODELO and f["operacao"] == "read" and LEITURA in escopos:
                    base["chat_corpo"] = bool(f["campos"].get("corpo", (False, False))[0])
        if f["operacao"] in ("search", "read"):
            if LEITURA in escopos:
                base["reg_leitura"].append(f["nome"])
        elif ESCRITA in escopos:
            base["reg_escrita"].append(f["nome"])
    if escopos.intersection({LEITURA, ESCOPO_MODULOS}):
        from .mcp_web import _consultas_chave

        candidatos = {cod for cod, _ in _consultas_chave(env)}
        aceitos = {
            cod for cod in candidatos
            if cod in Q.TECNICAS or (
                cod in Q.VIEWS and all(env.acesso.pode(vista[2], "read") for vista in Q.VIEWS[cod])
            )
        }
        base["modulos"] = sorted(aceitos)
        base["consultas"] = sorted(nome for nome, (mod, _, _) in Q.TOOLS.items() if mod in aceitos)
    return base


def _selo(snapshot):
    return hashlib.sha256(json.dumps(snapshot, sort_keys=True).encode()).hexdigest()


def _concessao(snapshot, escopos, escrita):
    ops = [*snapshot["leitura"], *(snapshot["escrita"] if escrita else [])]
    modulos = snapshot["modulos"]
    nomes = [K.NOMES[op] for op in ops if op in K.NOMES]
    if ESCRITA in escopos:
        nomes.extend(K.DIRETOS[op] for op in ops if op in K.DIRETOS)
    nomes.extend(nome for nome, op in P.TOOLS.items() if op in ops)
    if "write" in ops:
        nomes.append(F.NOME)  # a foto do produto é uma proposta de edição: segue a permissão de editar produtos
    nomes.extend(snapshot["consultas"])
    nomes.extend(snapshot["reg_leitura"])
    if escrita:
        nomes.extend(snapshot["reg_escrita"])
    concedidas = [s for s in (ESCOPO, LEITURA) if s in escopos]
    if escrita and ESCRITA in escopos:
        concedidas.append(ESCRITA)
    if K.SCOPE in escopos and {"read", "create", "write"}.intersection(ops):
        concedidas.append(K.SCOPE)
    if modulos and ESCOPO_MODULOS in escopos:
        concedidas.append(ESCOPO_MODULOS)
    concedidas.extend(esc for op, esc in P.ESCOPO_OP.items() if op in ops and esc in escopos)
    return ops, modulos, sorted(set(nomes)), concedidas


def _recurso():
    return ISSUER + "/mcp"


def _proteger_host(request):
    if request.url.netloc.lower() != urlsplit(ISSUER).netloc:
        raise HTTPException(404)


def _retornos():
    # Allowlist estrita do operador. Nunca buscar URLs fornecidas pelo cliente.
    extras = os.getenv("MOODUO_MCP_OAUTH_CALLBACKS", "").split(",")
    aceitos = {RETORNO_CHATGPT}
    for url in extras:
        url = url.strip()
        try:
            x = urlsplit(url)
            if (len(url) <= 250 and x.scheme == "https" and x.hostname and not x.username
                    and not x.password and not x.fragment and not x.query and x.path not in ("", "/")
                    and not any(ord(ch) < 33 or ch == "\\" for ch in url)):
                aceitos.add(url)
        except ValueError:
            continue
    return aceitos


def _loopback(url):
    """Retorno de app nativo (RFC 8252): http em localhost/127.0.0.1/[::1] com porta explícita, como o Claude Code usa."""
    try:
        x = urlsplit(url)
        return (len(url) <= 250 and x.scheme == "http" and x.hostname in ("localhost", "127.0.0.1", "::1")
                and x.port is not None and 1024 <= x.port <= 65535 and not x.username and not x.password
                and not x.fragment and not x.query and x.path.startswith("/") and len(x.path) > 1
                and not any(ord(ch) < 33 or ch == "\\" for ch in url))
    except ValueError:
        return False


def _retorno_aceito(url):
    return isinstance(url, str) and (url in _retornos() or _loopback(url))


def _serializador():
    # Preserve registros legados no domínio original; novos ambientes não
    # aceitam client_id assinado para outro emissor, mesmo com chave igual.
    salt = "mooduo-mcp-oauth-cliente-v1"
    if ISSUER != EMISSOR_LEGADO:
        salt += ":" + ISSUER
    return URLSafeSerializer(settings.secret_key,salt=salt,
                             signer_kwargs={"digest_method":hashlib.sha256})


def _retorno(cliente):
    if not isinstance(cliente,str) or not 1 <= len(cliente) <= 800:
        return None
    try:
        retorno, nonce = _serializador().loads(cliente)
    except (BadData, TypeError, ValueError):
        return None
    return retorno if isinstance(retorno,str) and isinstance(nonce,str) and _retorno_aceito(retorno) else None


def _json(obj, status=200):
    return JSONResponse(obj,status_code=status,headers=CAB)


def _erro(codigo):
    return _json({"error":codigo},400)


def _url_retorno(dados, **args):
    return RedirectResponse(dados["retorno"]+"?"+urlencode({**args,"state":dados["state"],"iss":ISSUER}),
                            status_code=303,headers=CAB)


def _hash(valor):
    return hashlib.sha256(valor.encode("ascii")).hexdigest()


def _desafio(verificador):
    return base64.urlsafe_b64encode(hashlib.sha256(verificador.encode("ascii")).digest()).decode().rstrip("=")


def _limitar(request, rota):
    from .mcp_web import _limite, _permitir, ip_do_cliente

    return None if _permitir(("oauth."+rota,ip_do_cliente(request)),60) else _limite()


async def _corpo(request, tipo, *, max_campos=12):
    if request.headers.get("content-type","").split(";",1)[0].strip().lower() != tipo:
        return None
    dados = bytearray()
    async for bloco in request.stream():
        if len(dados)+len(bloco)>4096:
            return None
        dados.extend(bloco)
    try:
        if tipo == "application/json":
            objeto = json.loads(dados)
            return objeto if isinstance(objeto,dict) else None
        pares = parse_qsl(dados.decode("ascii"),strict_parsing=True,max_num_fields=max_campos,errors="strict")
        return dict(pares) if len(dict(pares)) == len(pares) else None
    except (ValueError,RecursionError):
        return None


def _cid(prefixo, valor):
    m = re.fullmatch(prefixo+"\\."+HEX,valor)
    return UUID(hex=m[1]) if m else None


def _novo(prefixo, empresa):
    return f"{prefixo}.{UUID(str(empresa)).hex}.{secrets.token_hex(32)}"


def _env(empresa, usuario=None):
    return db.pooled_env(user_id=usuario,company_id=empresa,company_ids=[empresa])


def _troca(dados):
    recurso = _recurso()
    cliente = dados.get("client_id","")
    retorno = _retorno(cliente)
    if not retorno:
        return _erro("invalid_client")
    if dados.get("resource") != recurso and not (dados.get("grant_type") == TIPOS[1] and "resource" not in dados):
        return _erro("invalid_target")
    grant = dados.get("grant_type")
    if grant not in TIPOS:
        return _erro("unsupported_grant_type")
    chave = (dados.get("code","") if grant == TIPOS[0] else dados.get("refresh_token",""))
    empresa = _cid("mooduo_code" if grant == TIPOS[0] else "mooduo_refresh",chave)
    if not empresa:
        return _erro("invalid_grant")
    with _env(empresa) as env:
        conn = env.conn
        if not C.habilitado(env):
            return _erro("invalid_grant")
        acesso = _novo("mooduo_oauth",empresa)
        refresh = _novo("mooduo_refresh",empresa)
        if grant == TIPOS[0]:
            verifier = dados.get("code_verifier","")
            if dados.get("redirect_uri") != retorno or not VERIFICADOR.fullmatch(verifier):
                return _erro("invalid_grant")
            linha = conn.execute("""UPDATE mcp_oauth_codigo a SET usado_em=now()
                FROM core_company c, core_user u, core_user_company uc
                WHERE a.company_id=%s AND a.digest=%s AND a.cliente=%s AND a.retorno=%s AND a.recurso=%s
                  AND a.desafio=%s AND a.usado_em IS NULL AND a.expira_em>now()
                  AND c.id=a.company_id AND c.ativo AND u.id=a.user_id AND u.ativo
                  AND uc.company_id=c.id AND uc.user_id=u.id
                RETURNING a.user_id,a.operacoes,a.modulos_leitura,a.ferramentas_oauth,a.escopos_oauth,a.chat_versoes""",
                (empresa,_hash(chave),cliente,retorno,recurso,_desafio(verifier))).fetchone()
            if not linha:
                return _erro("invalid_grant")
            operacoes, modulos_leitura, ferramentas_oauth, escopos_oauth, chat_versoes = linha[1:]
            if escopos_oauth is not None and dados.get("scope") and _escopos(dados["scope"]) != set(escopos_oauth):
                return _erro("invalid_scope")
            id_conexao = uuid4()
            conn.execute("""INSERT INTO mcp_conexao
               (id,company_id,user_id,nome,segredo_digest,escopo,expira_em,operacoes,modulos_leitura,ferramentas_oauth,escopos_oauth,chat_versoes)
               VALUES (%s,%s,%s,%s,%s,%s,now()+interval '1 hour',%s,%s,%s,%s,%s::jsonb)""",
               (id_conexao,empresa,linha[0],"OAuth · "+urlsplit(retorno).hostname[:65],_hash(acesso),ESCOPO,operacoes,modulos_leitura,ferramentas_oauth,escopos_oauth,json.dumps(chat_versoes)))

            conn.execute("""INSERT INTO mcp_oauth_renovacao(conexao_id,company_id,digest,cliente,recurso,expira_em)
               VALUES (%s,%s,%s,%s,%s,now()+interval '30 days')""",
               (id_conexao,empresa,_hash(refresh),cliente,recurso))
        else:
            if dados.get("scope") and not _escopos(dados["scope"]):
                return _erro("invalid_scope")
            linha = conn.execute("""SELECT k.id,k.operacoes,k.modulos_leitura,k.escopos_oauth FROM mcp_conexao k
                JOIN mcp_oauth_renovacao t ON t.conexao_id=k.id AND t.company_id=k.company_id
                JOIN core_company c ON c.id=k.company_id AND c.ativo
                JOIN core_user u ON u.id=k.user_id AND u.ativo
                JOIN core_user_company uc ON uc.company_id=c.id AND uc.user_id=u.id
                WHERE k.company_id=%s AND k.revogado_em IS NULL AND t.expira_em>now()
                  AND t.digest=%s AND t.cliente=%s AND t.recurso=%s
                FOR UPDATE OF k,t""",(empresa,_hash(chave),cliente,recurso)).fetchone()
            if not linha:
                return _erro("invalid_grant")
            operacoes, modulos_leitura, escopos_oauth = linha[1:]
            escopo_pedido = _escopos(dados.get("scope"))
            if escopo_pedido:
                if escopos_oauth is not None:
                    # Nao trocar o alcance em refresh. Outro conjunto exige novo consentimento.
                    if escopo_pedido != set(escopos_oauth):
                        return _erro("invalid_scope")
                else:
                    # Compatibilidade dos tokens antigos, sem reconhecer os novos aliases.
                    disponiveis = {ESCOPO, *(P.ESCOPO_OP[op] for op in operacoes if op in P.ESCOPO_OP)}
                    if {"read", "create", "write"}.intersection(operacoes):
                        disponiveis.add(K.SCOPE)
                    if modulos_leitura:
                        disponiveis.add(ESCOPO_MODULOS)
                    if not escopo_pedido <= disponiveis or (ESCOPO_MODULOS in escopo_pedido) != bool(modulos_leitura):
                        return _erro("invalid_scope")
            conn.execute("""UPDATE mcp_oauth_renovacao SET digest=%s
                WHERE company_id=%s AND conexao_id=%s""",(_hash(refresh),empresa,linha[0]))
            conn.execute("""UPDATE mcp_conexao SET segredo_digest=%s,expira_em=now()+interval '1 hour'
                WHERE company_id=%s AND id=%s""",(_hash(acesso),empresa,linha[0]))
    if escopos_oauth is not None:
        return _json({"access_token": acesso, "refresh_token": refresh, "token_type": "Bearer",
                      "expires_in": 3600, "scope": " ".join(escopos_oauth)})
    escopo = ESCOPO
    if {"read", "create", "write"}.intersection(operacoes):
        escopo += f" {K.SCOPE}"
    escopo += "".join(f" {P.ESCOPO_OP[op]}" for op in operacoes if op in P.ESCOPO_OP)
    if modulos_leitura:
        escopo += f" {ESCOPO_MODULOS}"
    return _json({"access_token":acesso,"refresh_token":refresh,"token_type":"Bearer","expires_in":3600,"scope":escopo})


def _revogar(dados):
    cliente = dados.get("client_id","")
    if not _retorno(cliente):
        return _erro("invalid_client")
    token = dados.get("token","")
    empresa = _cid("mooduo_refresh",token) or _cid("mooduo_oauth",token)
    if empresa:
        with _env(empresa) as env:
            env.conn.execute("""UPDATE mcp_conexao k SET revogado_em=now()
                FROM mcp_oauth_renovacao t WHERE t.conexao_id=k.id AND t.company_id=k.company_id
                AND k.company_id=%s AND t.cliente=%s AND t.recurso=%s
                AND (k.segredo_digest=%s OR t.digest=%s) AND k.revogado_em IS NULL""",
                (empresa,cliente,_recurso(),_hash(token),_hash(token)))
    return Response(status_code=200,headers=CAB)


def instalar_rotas(router):
    @router.get("/.well-known/oauth-protected-resource",include_in_schema=False)
    @router.get(METADATA,include_in_schema=False)
    def recurso(request: Request):
        _proteger_host(request)
        return _json({"resource":_recurso(),"authorization_servers":[ISSUER],
                      "scopes_supported":list(ESCOPOS_PUBLICOS),"bearer_methods_supported":["header"]})

    @router.get("/.well-known/oauth-authorization-server",include_in_schema=False)
    def descoberta(request: Request):
        _proteger_host(request)
        base = ISSUER + PREFIXO
        return _json({"issuer":ISSUER,"authorization_endpoint":base+"/authorize","token_endpoint":base+"/token",
                      "registration_endpoint":base+"/register","revocation_endpoint":base+"/revoke",
                      "response_types_supported":["code"],"response_modes_supported":["query"],
                      "grant_types_supported":list(TIPOS),"token_endpoint_auth_methods_supported":["none"],
                      "revocation_endpoint_auth_methods_supported":["none"],
                      "code_challenge_methods_supported":["S256"],"scopes_supported":list(ESCOPOS_PUBLICOS),
                      "authorization_response_iss_parameter_supported":True})

    @router.post(PREFIXO+"/register",include_in_schema=False)
    async def registrar(request: Request):
        _proteger_host(request)
        limite = _limitar(request,"register")
        if limite:
            return limite
        dados = await _corpo(request,"application/json")
        uris = dados.get("redirect_uris") if dados else None
        if (not isinstance(uris,list) or len(uris)!=1 or not isinstance(uris[0],str)
                or not _retorno_aceito(uris[0])):
            return _erro("invalid_redirect_uri")
        if (dados.get("token_endpoint_auth_method","none")!="none"
                or dados.get("response_types",["code"])!=["code"]
                or dados.get("scope","") and not _escopos(dados["scope"])):
            return _erro("invalid_client_metadata")
        return _json({"client_id":_serializador().dumps([uris[0],secrets.token_urlsafe(24)]),
                      "client_id_issued_at":int(time.time()),"redirect_uris":uris,
                      "token_endpoint_auth_method":"none","response_types":["code"],
                      "grant_types":list(TIPOS),"scope":dados.get("scope") or ESCOPO},201)

    @router.get(PREFIXO+"/authorize",include_in_schema=False)
    def autorizar(request: Request):
        from .app import load_context
        from .mcp_web import _pagina

        _proteger_host(request)
        limite = _limitar(request,"authorize")
        if limite:
            return limite
        if len(request.scope["query_string"])>3500:
            return _erro("invalid_request")
        q = request.query_params
        if len(q.multi_items())!=len(q):
            return _erro("invalid_request")
        cl = q.get("client_id","")
        retorno = _retorno(cl)
        estado = q.get("state","")
        if not retorno or q.get("redirect_uri")!=retorno or not 1<=len(estado)<=512:
            return _erro("invalid_request")
        dados = {"retorno":retorno,"state":estado}
        if q.get("resource") != _recurso():
            return _url_retorno(dados,error="invalid_target")
        escopos=_escopos(q.get("scope") or ESCOPO)
        if not escopos:
            return _url_retorno(dados,error="invalid_scope")
        if q.get("response_type")!="code":
            return _url_retorno(dados,error="unsupported_response_type")
        desafio = q.get("code_challenge","")
        if q.get("code_challenge_method")!="S256" or not PKCE.fullmatch(desafio):
            return _url_retorno(dados,error="invalid_request")
        if not request.session.get("uid"):
            from .app import render

            resp = render(request,"mcp_oauth_login.html",None)
            resp.headers.update(CAB)
            return resp
        ctx = load_context(request)
        empresa,usuario = ctx["company_id"],ctx["user"]["id"]
        admin = bool(ctx["user"]["is_admin"])
        escopos = _escopos_do_usuario(escopos, admin)
        if not escopos:
            return _url_retorno(dados, error="access_denied")
        with _env(empresa, usuario) as env:
            if not C.habilitado(env) or not env.acesso.pode("core.produto", "read"):
                return _url_retorno(dados, error="access_denied")
            snapshot = _snapshot(env, escopos, admin)
        if ESCOPO_MODULOS in escopos and not snapshot["modulos"]:
            return _url_retorno(dados, error="access_denied")
        rid = str(uuid4())
        request.session["mcp_consent"] = {
            **dados, "versao": 2, "selo": _selo(snapshot), "escopos": sorted(escopos), "admin": admin,
            "empresa": str(empresa), "usuario": str(usuario), "cliente": cl, "desafio": desafio,
            "rid": rid, "ate": int(time.time()) + 300,
        }
        return _pagina(request, ctx, "mcp_oauth_consentimento.html", destino=urlsplit(retorno).hostname,
                       empresa_nome=ctx["active_company"], tem_escrita=bool(snapshot["escrita"] or snapshot["reg_escrita"]),
                       chat_leitura=any(R.nome_da(R.CH_MCP.MODELO, op) in snapshot["reg_leitura"] for op in ("search", "read")),
                       whatsapp_leitura=R.nome_da(R.WA.MODELO, "read") in snapshot["reg_leitura"],
                       whatsapp_incremental=R.nome_da(R.WI.MODELO, "read") in snapshot["reg_leitura"],
                       chat_corpo=snapshot["chat_corpo"],
                       chat_envio=R.nome_da(R.CH_MCP.MODELO, "create") in snapshot["reg_escrita"],
                       whatsapp_envio=R.nome_da(R.WA.MODELO, "write") in snapshot["reg_escrita"], rid=rid)

    @router.post(PREFIXO+"/consent",include_in_schema=False)
    async def consentir(request: Request):
        from .app import load_context
        from .mcp_web import _csrf_admin

        _proteger_host(request)
        dados = await _corpo(request,"application/x-www-form-urlencoded",max_campos=64)
        if not dados:
            return _erro("invalid_request")
        _csrf_admin(request,dados.get("mcp_csrf",""))
        ctx = await run_in_threadpool(load_context,request)
        pend = request.session.pop("mcp_consent",None)
        if (not pend or pend.get("versao") != 2 or pend["rid"]!=dados.get("rid") or pend["ate"]<int(time.time())
                or _retorno(pend["cliente"])!=pend["retorno"]):
            return _erro("invalid_request")
        empresa,usuario = ctx["company_id"],ctx["user"]["id"]
        if pend["empresa"]!=str(empresa) or pend["usuario"]!=str(usuario) or dados.get("decisao")!="aceitar":
            return _url_retorno(pend,error="access_denied")

        if set(dados) - {"rid", "mcp_csrf", "csrf_token", "decisao", "escrita"} or dados.get("escrita", "0") not in {"0", "1"}:
            return _url_retorno(pend, error="access_denied")
        admin = bool(ctx["user"]["is_admin"])
        escopos = _escopos(" ".join(pend.get("escopos", [])))
        if not escopos or admin != pend.get("admin"):
            return _url_retorno(pend, error="access_denied")
        quer_escrita = dados.get("escrita") == "1"

        def gerar():
            with _env(empresa, usuario) as env:
                if not C.habilitado(env) or not env.acesso.pode("core.produto", "read"):
                    return None
                snapshot = _snapshot(env, escopos, admin)
                if _selo(snapshot) != pend.get("selo") or (quer_escrita and not (snapshot["escrita"] or snapshot["reg_escrita"])):
                    return None
                ops, modulos, nomes, concedidas = _concessao(snapshot, escopos, quer_escrita)
                env.conn.execute("DELETE FROM mcp_oauth_codigo WHERE company_id=%s AND expira_em<now()",(empresa,))
                codigo = _novo("mooduo_code",empresa)
                linha = env.conn.execute("""INSERT INTO mcp_oauth_codigo
                     (id,company_id,user_id,digest,cliente,retorno,recurso,desafio,expira_em,operacoes,modulos_leitura,ferramentas_oauth,escopos_oauth,chat_versoes)
                     VALUES (%s,%s,%s,%s,%s,%s,%s,%s,now()+interval '5 minutes',%s,%s,%s,%s,%s::jsonb)
                     ON CONFLICT (id) DO NOTHING RETURNING id""",
                     (pend["rid"],empresa,usuario,_hash(codigo),pend["cliente"],
                      pend["retorno"],_recurso(),pend["desafio"],ops,modulos,nomes,concedidas,
                      json.dumps({n: v for n, v in snapshot["chat_versoes"].items() if n in nomes}))).fetchone()
                return codigo if linha else None

        codigo = await run_in_threadpool(gerar)
        return _url_retorno(pend,code=codigo) if codigo else _url_retorno(pend,error="access_denied")

    @router.post(PREFIXO+"/token",include_in_schema=False)
    @router.post(PREFIXO+"/revoke",include_in_schema=False)
    async def token_ou_revogar(request: Request):
        _proteger_host(request)
        rota = request.url.path.rsplit("/",1)[-1]
        limite = _limitar(request,rota)
        if limite:
            return limite
        dados = await _corpo(request,"application/x-www-form-urlencoded")
        if not dados or request.headers.get("authorization") or request.headers.get("origin"):
            return _erro("invalid_request")
        return await run_in_threadpool(_troca if rota=="token" else _revogar,dados)
