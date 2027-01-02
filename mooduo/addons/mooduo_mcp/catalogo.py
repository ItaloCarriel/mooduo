"""Catálogo MCP: autorização por conexão e propostas de produto aprovadas no ERP."""
from decimal import Decimal, InvalidOperation
import re
from uuid import UUID, uuid4

from psycopg.types.json import Jsonb

from ...orm import Filter, operacoes as O
from ...orm.politica_custo import Classe, classe_produto
from ...orm.env import AccessError, Environment
from ..mooduo_core import segmentos
from . import conexoes as C, consultas as Q, escrita as E

MODELO = "core.produto"
NOMES = {"search":"buscar_produtos","read":"ler_produto","create":"propor_criacao_produto",
         "write":"propor_edicao_produto"}
DIRETOS = {"create": "criar_produto", "write": "atualizar_produto"}
SCOPE = "produtos.catalogo"
# A lista é ampliada a cada módulo que fornece um contrato de ferramentas revisado.
# Não introspectar tabelas, campos nem métodos de módulos arbitrários.
REGISTRO_MODULOS = {"mooduo_catalogo": ("Produtos (Catálogo)", MODELO, ("search","read","create","write")),
                    "mooduo_mensagens": ("Mensagens e Chat", "msg.canal", ("search","read","create"))}
MODOS = {"leitura":("search","read"),"todas":("search","read","create","write")}
REFS = {"categoria_id":"catalogo.categoria","marca_id":"catalogo.marca",
        "linha_id":"catalogo.linha","sublinha_id":"catalogo.sublinha"}
TEXTOS = {"nome":160,"sku":64,"observacao":1800}
PRECOS = {"preco_base","valor_compra"}
CAMPOS = frozenset(REFS)|frozenset(TEXTOS)|PRECOS
ROTULOS = {"nome":"Nome","sku":"SKU","observacao":"Observação interna","preco_base":"Preço de venda",
           "valor_compra":"Preço de compra","categoria_id":"Categoria","marca_id":"Marca",
           "linha_id":"Linha","sublinha_id":"Sublinha"}


def normalizar_operacoes(ops):
    if not isinstance(ops,(tuple,list)) or any(x not in NOMES for x in ops):
        raise ValueError("Operação MCP inválida.")
    if not ops:
        raise ValueError("Selecione pelo menos uma operação.")
    return [o for o in NOMES if o in ops]


def modulos_geraveis(env):
    linhas = env.conn.execute("""SELECT s.name, f.modo FROM mooduo_module_state s
        LEFT JOIN mcp_modulo_ferramentas f ON f.modulo=s.name AND f.company_id=%s
        WHERE s.state='installed' AND s.name=ANY(%s)""",(env.company_id,list(REGISTRO_MODULOS | Q.TODAS_VISOES))).fetchall()
    consultas = Q.definidas(env)
    return [(codigo, REGISTRO_MODULOS[codigo][0] if codigo in REGISTRO_MODULOS else "", modo)
            for codigo, modo in linhas if codigo in consultas or
            (codigo in REGISTRO_MODULOS and REGISTRO_MODULOS[codigo][1] in env)]


def modulos_consulta_ativos(env):
    estado = segmentos.estado(env.conn, env.company_id)
    geraveis = modulos_geraveis(env)
    return {codigo for codigo, _, modo in geraveis if codigo in Q.TODAS_VISOES and modo in MODOS and
              (codigo not in Q.ESTADOS_ENTREGA or (estado.get("mooduo_entregas", False) if estado is not None
               else segmentos.ligado_sem_configuracao("mooduo_entregas", {"mooduo_entregas"}))) and
            (codigo not in segmentos.OPCIONAIS or (estado.get(codigo, False) if estado is not None
             else segmentos.ligado_sem_configuracao(codigo, {codigo})))}


def aceita_escrita(modulo):
    """Módulos de consulta só têm search e read, exceto os que já têm propostas de criação e edição."""
    from . import registro as R

    return modulo not in Q.TODAS_VISOES or modulo in {E.ETIQUETA.modulo, "mooduo_ecommerce"} or R.gera(modulo)


def gerar(env, modulo, modo):
    if modo not in MODOS or modulo not in {m[0] for m in modulos_geraveis(env)}:
        raise ValueError("Selecione um módulo disponível e um modo válido.")
    if modo != "leitura" and not aceita_escrita(modulo):
        raise ValueError("Este módulo só oferece buscar e ler no momento. Escolha “Somente leitura”.")
    # Dois cliques seguidos em "Gerar" não gravam dois eventos "gerou": o segundo espera o primeiro e já vê a linha.
    env.conn.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (f"mcp-gerar:{env.company_id}:{modulo}",))
    antes = env.conn.execute("SELECT modo FROM mcp_modulo_ferramentas WHERE company_id=%s AND modulo=%s",
                             (env.company_id,modulo)).fetchone()
    anterior = antes[0] if antes else None
    env.conn.execute("""INSERT INTO mcp_modulo_ferramentas(company_id,modulo,modo,alterado_por)
        VALUES (%s,%s,%s,%s) ON CONFLICT (company_id,modulo) DO UPDATE
        SET modo=EXCLUDED.modo,alterado_por=EXCLUDED.alterado_por,
            alterado_em=CASE WHEN mcp_modulo_ferramentas.modo=EXCLUDED.modo
              THEN mcp_modulo_ferramentas.alterado_em ELSE GREATEST(clock_timestamp(),
              mcp_modulo_ferramentas.alterado_em+interval '1 microsecond') END""",
        (env.company_id,modulo,modo,env.user_id))
    acao = "gerou" if anterior is None else "regerou" if anterior == modo else "alterou"
    # clock_timestamp(): duas gerações na mesma transação não empatam e o histórico mantém a ordem real.
    env.conn.execute("""INSERT INTO mcp_servidor_evento(id,company_id,modulo,acao,modo_anterior,modo,usuario_id,criado_em)
        VALUES (%s,%s,%s,%s,%s,%s,%s,clock_timestamp())""",(uuid4(),env.company_id,modulo,acao,anterior,modo,env.user_id))


def geradas(env):
    """Estado atual de cada módulo com ferramentas geradas na empresa: (módulo, modo, quem alterou, quando)."""
    return env.conn.execute("""SELECT f.modulo, f.modo, u.nome, f.alterado_em FROM mcp_modulo_ferramentas f
        LEFT JOIN core_user u ON u.id=f.alterado_por WHERE f.company_id=%s""",(env.company_id,)).fetchall()


def historico(env, limite=50):
    """Eventos do servidor MCP da empresa, do mais novo para o mais antigo:
    (módulo, ação, modo anterior, modo, quem, quando)."""
    return env.conn.execute("""SELECT e.modulo, e.acao, e.modo_anterior, e.modo, u.nome, e.criado_em
        FROM mcp_servidor_evento e LEFT JOIN core_user u ON u.id=e.usuario_id
        WHERE e.company_id=%s ORDER BY e.criado_em DESC, e.id LIMIT %s""",(env.company_id,limite)).fetchall()


def politica(env):
    modo = next((m[2] for m in modulos_geraveis(env) if m[0]=="mooduo_catalogo"),None)
    return MODOS[modo] if modo in MODOS else ("search",)


def permitidas(env, conexao):
    if not conexao:
        return ["search"]
    linha = env.conn.execute("SELECT operacoes FROM mcp_conexao WHERE id=%s AND company_id=%s",
                             (conexao,env.company_id)).fetchone()
    return [op for op in politica(env) if linha and op in linha[0]]


def disponivel(env, operacoes, operacao):
    return (operacao in operacoes and MODELO in env and env.acesso.pode(MODELO,"read")
            and (operacao not in ("create","write") or env.acesso.pode(MODELO,operacao)))


def _schema(props, requeridos):
    return {"type":"object","properties":props,"required":requeridos,"additionalProperties":False}


def _campos_proposta(env):
    if not O.modo_lab(env.conn):
        return CAMPOS
    # Não materializar custo em propostas persistidas (incluindo o antes),
    # mesmo com grant direto; a revisão histórica precisa de política própria.
    if MODELO not in env:
        return frozenset()
    return frozenset(c for c in CAMPOS if c in env[MODELO]._fields
                     and classe_produto(c, customizado=env[MODELO]._fields[c].custom) is Classe.COMUM)


def definicao(op, env=None):
    campos = {c:{"type":"string","maxLength":n} for c,n in TEXTOS.items() if c!="sku" or op=="create"}
    campos.update({c:{"type":"string","format":"uuid"} for c in REFS})
    campos.update({c:{"type":"string","pattern":r"^\d{1,8}(\.\d{1,2})?$"} for c in PRECOS})
    if env is not None and O.modo_lab(env.conn):
        campos = {c: v for c, v in campos.items() if c in _campos_proposta(env)}
    sku = {"type":"string","minLength":1,"maxLength":64}
    if op=="read":
        props = {"sku":sku}
        descricao = "Lê os campos comerciais permitidos de um SKU da empresa ativa."
    elif op=="create":
        props = {"valores":_schema(campos,["nome","sku"])}
        descricao = "Cria uma prévia de cadastro. Não cria nem publica o produto sem aprovação humana."
    else:
        props = {"sku":sku,"valores":_schema(campos,[])}
        descricao = "Cria uma prévia de edição. Não grava o produto sem aprovação humana."
    return {"name":NOMES[op],"description":descricao,"inputSchema":_schema(props,list(props)),
            "securitySchemes":[{"type":"oauth2","scopes":[SCOPE]}],
            "annotations":{"readOnlyHint":op=="read","destructiveHint":False,
                           "idempotentHint":op=="read","openWorldHint":False}}


def _produto(env,sku):
    if not isinstance(sku,str) or not 1<=len(sku.strip())<=64:
        raise ValueError("SKU inválido.")
    itens = env[MODELO].search(Filter.and_(Filter.eq("company_id",env.company_id),Filter.eq("sku",sku.strip())),limit=2)
    if len(itens)!=1:
        raise ValueError("SKU não encontrado ou ambíguo nesta empresa.")
    return itens


def _fora_da_loja(env,pid):
    """A proposta interna não deve alterar uma ficha já visível ao público."""
    tem_tabela=env.conn.execute("SELECT to_regclass('ecommerce_publicacao') IS NOT NULL").fetchone()[0]
    if tem_tabela and env.conn.execute("""SELECT 1 FROM ecommerce_publicacao
        WHERE company_id=%s AND produto_id=%s AND publicado LIMIT 1""",(env.company_id,pid)).fetchone():
        raise ValueError("Este produto já está publicado. A revisão de catálogo aceita apenas produtos fora da loja.")


def _texto(v):
    return str(v) if isinstance(v,(Decimal,UUID)) else v


def _mostrar(env,campo,v):
    if v and campo in REFS and REFS[campo] in env and env.acesso.pode(REFS[campo],"read"):
        r = env[REFS[campo]].browse(v)
        if r:
            return {"id":str(r.id),"nome":r.nome}
    return _texto(v)


def ler(env,sku):
    p = _produto(env,sku)
    linha = p.read()[0]
    campos = CAMPOS.intersection(linha) if O.modo_lab(env.conn) else CAMPOS
    return {c:_mostrar(env,c,linha.get(c)) for c in sorted(campos)}


def _validar(env,op,entrada, *, direto=False):
    if not isinstance(entrada,dict) or not entrada or set(entrada)-CAMPOS:
        raise ValueError("Campos fora do catálogo permitido.")
    if set(entrada) - _campos_proposta(env):
        raise AccessError("Campo indisponível para propostas de catálogo no laboratório.")
    if (op=="create" and not {"nome","sku"}<=set(entrada)) or (op=="write" and "sku" in entrada):
        raise ValueError("A criação exige SKU e nome; a edição preserva o SKU.")
    if not direto and set(entrada)&PRECOS and (op!="write" or set(entrada)-PRECOS):
        raise ValueError("Preços exigem uma proposta de edição separada.")
    vals={}
    for campo,v in entrada.items():
        if campo not in env[MODELO]._fields:
            raise ValueError("Campo indisponível no módulo instalado.")
        if campo in TEXTOS:
            if (not isinstance(v,str) or not 1<=len(v.strip())<=TEXTOS[campo]
                    or any(ord(ch)<32 and (campo!="observacao" or ch not in "\r\n\t") for ch in v)):
                raise ValueError("Texto vazio ou muito longo.")
            vals[campo]=v.strip()
        elif campo in REFS:
            if not isinstance(v,str) or REFS[campo] not in env:
                raise ValueError("Classificação inválida.")
            reg=env[REFS[campo]].browse(UUID(v))
            if not reg:
                raise ValueError("Classificação não disponível nesta empresa.")
            vals[campo]=str(reg.id)
        else:
            if not isinstance(v,str) or not re.fullmatch(r"[0-9]{1,8}(?:\.[0-9]{1,2})?",v):
                raise ValueError("Preço inválido.")
            try:
                decimal=Decimal(v)
                if not decimal.is_finite() or decimal<0:
                    raise ValueError("Preço inválido.")
            except InvalidOperation as exc:
                raise ValueError("Preço inválido.") from exc
            vals[campo]=str(decimal)
    return vals


def definicao_direta(op, env=None):
    resultado = definicao(op, env=env)
    resultado["name"] = DIRETOS[op]
    resultado["description"] = ("Cadastra um produto diretamente na empresa ativa." if op == "create"
                                else "Atualiza diretamente um produto da empresa ativa pelo SKU.")
    return resultado


def executar_direto(env, op, args):
    esperado = {"valores"} if op == "create" else {"sku", "valores"}
    if op not in DIRETOS or not isinstance(args, dict) or set(args) != esperado:
        raise ValueError("Parâmetros inválidos.")
    vals = _validar(env, op, args["valores"], direto=True)
    if op == "create":
        sku = vals["sku"]
        env.conn.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (f"mcp-produto:{env.company_id}:{sku}",))
        existentes = env[MODELO].search(Filter.and_(Filter.eq("company_id", env.company_id),
                                                    Filter.eq("sku", sku)), limit=1)
        if existentes:
            raise ValueError("SKU já cadastrado nesta empresa.")
        produto = env[MODELO].create({**vals, "company_id": env.company_id})
    else:
        produto = _produto(env, args["sku"])
        produto.write(vals)
    return {"id": str(produto.id), "sku": vals.get("sku", args.get("sku")), "estado": "gravado"}


def propor(env,conexao,op,args):
    if O.modo_lab(env.conn):
        chave = env.conn.execute("""SELECT user_id,operacoes FROM mcp_conexao
            WHERE company_id=%s AND id=%s AND revogado_em IS NULL AND expira_em>now() FOR UPDATE""",
            (env.company_id, conexao)).fetchone()
        if (not chave or chave[0] != env.user_id or not C.habilitado(env)
                or not any(uid == env.user_id for uid, _ in C.membros(env))
                or not disponivel(env, [o for o in politica(env) if o in chave[1]], op)):
            raise AccessError("Conexão sem autorização para esta proposta.")
    esperado={"valores"} if op=="create" else {"sku","valores"}
    if set(args)!=esperado:
        raise ValueError("Parâmetros inválidos.")
    vals=_validar(env,op,args["valores"])
    registro=_produto(env,args["sku"]) if op=="write" else None
    if registro:
        _fora_da_loja(env,registro.id)
    antes=registro.read()[0] if registro else {}
    # Limit bounded queue disk usage per connection. Creation is idempotent while a preview is open.
    conn=env.conn
    conn.execute("""DELETE FROM mcp_produto_proposta WHERE company_id=%s
        AND estado='pendente' AND expira_em<now()-interval '1 day'""",(env.company_id,))
    dados={c:_mostrar(env,c,v) for c,v in vals.items()}
    anterior={c:_mostrar(env,c,antes.get(c)) for c in vals} if registro else {}
    snapshot={"sku":antes.get("sku",vals.get("sku")),"campos":anterior,"propostos":dados}
    previo=conn.execute("""SELECT id FROM mcp_produto_proposta WHERE company_id=%s AND conexao_id=%s
        AND operacao=%s AND produto_id IS NOT DISTINCT FROM %s AND valores=%s AND antes=%s
        AND estado='pendente' AND expira_em>now() LIMIT 1""",
        (env.company_id,conexao,op,registro.id if registro else None,Jsonb(vals),Jsonb(snapshot))).fetchone()
    if previo:
        return o_resultado(previo[0],snapshot)
    if conn.execute("""SELECT count(*) FROM mcp_produto_proposta WHERE company_id=%s AND conexao_id=%s
        AND estado='pendente' AND expira_em>now()""",(env.company_id,conexao)).fetchone()[0]>=30:
        raise ValueError("Há muitas propostas pendentes nesta conexão.")
    pid=uuid4()
    conn.execute("""INSERT INTO mcp_produto_proposta
        (id,company_id,conexao_id,operacao,produto_id,versao,antes,valores,categoria_preco)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
        (pid,env.company_id,conexao,op,registro.id if registro else None,antes.get("version"),
         Jsonb(snapshot),Jsonb(vals),bool(set(vals)&PRECOS)))
    return o_resultado(pid,snapshot)


def o_resultado(pid,snapshot):
    return {"estado":"pendente","id":str(pid),"previa":snapshot,
            "revisar":f"https://app.mooduo.com.br/integracoes/mcp/propostas/{pid}"}


def obter(env,pid,bloquear=False):
    linha = env.conn.execute("""SELECT conexao_id,operacao,produto_id,versao,antes,valores,categoria_preco,
                               estado,expira_em>now()
        FROM mcp_produto_proposta WHERE company_id=%s AND id=%s"""+(" FOR UPDATE" if bloquear else ""),
        (env.company_id,pid)).fetchone()
    if linha and O.modo_lab(env.conn):
        snapshot, valores = linha[4:6]
        permitidos = _campos_proposta(env)
        if (not isinstance(valores, dict) or not isinstance(snapshot, dict)
                or set(valores) - permitidos
                or set(snapshot) != {"sku", "campos", "propostos"}
                or not all(isinstance(snapshot[k], dict) and set(snapshot[k]) <= permitidos
                           for k in ("campos", "propostos"))):
            return None
    return linha


def decidir(env,pid,aprovar):
    primeiro=obter(env,pid)
    if not primeiro:
        raise LookupError()
    # Same lock ordering as the MCP bearer path prevents a revocation/approval race.
    k=env.conn.execute("""SELECT user_id,operacoes FROM mcp_conexao
         WHERE id=%s AND company_id=%s AND revogado_em IS NULL AND expira_em>now() FOR UPDATE""",
         (primeiro[0],env.company_id)).fetchone()
    p=obter(env,pid,True)
    if not p or p[7]!="pendente" or not p[8]:
        raise ValueError("Proposta já decidida ou expirada.")
    if aprovar:
        if not k or not C.habilitado(env) or not any(k[0]==uid for uid,_ in C.membros(env)):
            raise AccessError("A conexão já não tem acesso nesta empresa.")
        executor=Environment(env.conn,user_id=k[0],company_id=env.company_id,company_ids=[env.company_id],
                             node_id=env.node_id,node_tag=env.node_tag)
        executor.apply_db_context()
        efetivas = [op for op in politica(executor) if op in k[1]]
        if not disponivel(executor,efetivas,p[1]) or not disponivel(env,efetivas,p[1]):
            raise AccessError("Permissão insuficiente para aplicar a proposta.")
        vals=_validar(executor,p[1],p[5])
        if p[1]=="write":
            produto=_produto(executor,p[4]["sku"])
            if produto.id!=p[2]:
                raise ValueError("O SKU não corresponde mais ao registro original.")
            rev=env.conn.execute("""SELECT version FROM core_produto WHERE id=%s AND company_id=%s FOR UPDATE""",
                                 (p[2],env.company_id)).fetchone()
            if not rev or rev[0]!=p[3]:
                raise ValueError("O produto mudou após a prévia. Solicite uma nova proposta.")
            _fora_da_loja(executor,produto.id)
            produto.write(vals)
        else:
            executor[MODELO].create({**vals,"company_id":env.company_id,"ativo":False})
        env.apply_db_context()
    estado="aprovada" if aprovar else "rejeitada"
    env.conn.execute("""UPDATE mcp_produto_proposta SET estado=%s,decidida_em=now(),decidida_por=%s
       WHERE company_id=%s AND id=%s""",(estado,env.user_id,env.company_id,pid))
    return estado
