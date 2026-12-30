"""Registro de ferramentas MCP, no modelo do mcp.tool do Odoo (operação, campos e permissão por usuário).

O administrador só liga contratos revisados aqui em código: modelo, campos possíveis e operações.
Nada é descoberto por introspecção, e não há exclusão, métodos genéricos, financeiro nem fiscal.
A ferramenta vale para a empresa da conexão, para usuários marcados e dentro da ACL do usuário."""
from contextlib import contextmanager
from dataclasses import dataclass, replace
from unicodedata import category, normalize
from uuid import UUID, uuid4

from psycopg import errors as pgerr

from ...orm import Filter
from ...orm.env import AccessError
from . import cadastros_mcp as CAD, chat_mcp as CH_MCP, conexoes as C, conhecimento as CONH, consultas as Q
from . import whatsapp_mcp as WA
from . import modelos_genericos as G

OPERACOES = ("search", "read", "create", "write")
PREFIXO = {"search": "buscar", "read": "ler", "create": "criar", "write": "atualizar"}
ROTULO_OP = {"search": "Buscar", "read": "Ler", "create": "Criar", "write": "Atualizar"}
ORM_OP = {"search": "read", "read": "read", "create": "create", "write": "write"}


class ErroRegistro(ValueError):
    """Mensagem segura, pode voltar ao cliente MCP."""


@dataclass(frozen=True)
class Campo:
    rotulo: str
    tipo: str  # texto | inteiro | booleano | opcao
    limite: tuple = ()  # texto: (max,) ; inteiro: (min, max) ; opcao: valores aceitos
    multilinha: bool = False  # texto: preserva quebras de linha
    minimo: int = 1  # texto: tamanho mínimo quando não aceita vazio
    padrao: bool = True  # liga por padrão ao registrar; dados pessoais ficam desligados
    vazio: bool = False  # texto: aceita vazio (grava nulo); por padrão o texto precisa ter conteúdo
    somente_leitura: bool = False


@dataclass(frozen=True)
class Contrato:
    modulo: str
    titulo: str
    slug: str
    busca: str
    campos: dict
    operacoes: tuple = OPERACOES
    bruto: bool = False  # armazenado em tabela própria do MCP, sem modelo do ORM nem ACL do ORM
    geradores: tuple = ()  # módulos da tela "Gerar ferramenta" cujo modo "Todas" registra este contrato
    generico: bool = False


CONTRATOS = {
    WA.MODELO: Contrato(WA.MODULO, "Conversas WhatsApp", "conversas_whatsapp", "nome", {
        "corpo": Campo("Conteúdo das mensagens", "texto", (4096,), multilinha=True),
    }, bruto=True, geradores=(WA.MODULO,)),
    "catalogo.marca": Contrato("mooduo_catalogo", "Marcas de produtos", "marcas_produtos", "nome", {
        "nome": Campo("Marca", "texto", (120,)),
    }, geradores=("mooduo_catalogo",)),
    "catalogo.linha": Contrato("mooduo_catalogo", "Linhas de produtos", "linhas_produtos", "nome", {
        "nome": Campo("Linha", "texto", (120,)),
    }, geradores=("mooduo_catalogo",)),
    "catalogo.categoria": Contrato("mooduo_catalogo", "Categorias de produtos", "categorias_produtos", "nome", {
        "nome": Campo("Categoria", "texto", (120,)),
        "sequencia": Campo("Ordem", "inteiro", (0, 10000)),
    }, geradores=("mooduo_catalogo",)),
    "rest.area": Contrato("mooduo_pos_restaurant", "Áreas do salão", "areas_salao", "nome", {
        "nome": Campo("Área", "texto", (120,)),
        "sequencia": Campo("Ordem", "inteiro", (0, 10000)),
    }, geradores=("mooduo_pos_restaurant",)),
    "msg.atividade_tipo": Contrato("mooduo_mensagens", "Tipos de atividade", "cadastros_tipos_atividade", "nome", {
        "nome": Campo("Tipo de atividade", "texto", (120,)),
        "prazo_qtd": Campo("Prazo", "inteiro", (0, 365)),
        "prazo_unidade": Campo("Unidade de prazo", "opcao", ("dias", "dias_uteis", "semanas", "meses")),
    }, geradores=("mooduo_mensagens",)),
    CH_MCP.MODELO: Contrato(CH_MCP.MODULO, "Conversas do Chat", "conversas_chat", "nome", {
        "nome": Campo("Nome do canal ou autor", "texto", (160,)),
        "corpo": Campo("Conteúdo da mensagem", "texto", (CH_MCP.MAX_CORPO,), multilinha=True, padrao=False),
    }, ("search", "read", "create"), geradores=(CH_MCP.MODULO,)),
    "core.parceiro": Contrato("mooduo_core", "Clientes e contatos", "parceiros", "nome", {
        "nome": Campo("Nome", "texto", (160,)),
        "email": Campo("E-mail", "texto", (160,), padrao=False, vazio=True),
        "telefone": Campo("Telefone", "texto", (40,), padrao=False, vazio=True),
    }, geradores=("mooduo_clientes",)),
    "etiqueta.gerencial": Contrato("mooduo_core", "Etiquetas gerenciais", "etiquetas_gerenciais", "nome", {
        "nome": Campo("Nome", "texto", (80,)),
        "cor": Campo("Cor (0 a 11)", "inteiro", (0, 11)),
        "ativo": Campo("Ativo", "booleano"),
    }),
    "mcp.conhecimento": Contrato("mooduo_mcp", "Conhecimento compartilhado", "conhecimento", "titulo", {
        "titulo": Campo("Título", "texto", (120,), minimo=3),
        "conteudo": Campo("Conteúdo", "texto", (4000,), multilinha=True),
        "categoria": Campo("Categoria", "opcao", CONH.CATEGORIAS),
    }, ("search", "create", "write"), bruto=True, geradores=("mooduo_mcp",)),
}


def gera(modulo):
    """O modo "Todas" deste módulo da tela Gerar ferramenta registra contratos com escrita direta."""
    return any(modulo in c.geradores for c in CONTRATOS.values())


def nome_da(modelo, operacao):
    return f"mooduo_{PREFIXO[operacao]}_{CONTRATOS[modelo].slug}"


NOMES = {nome_da(m, op): (m, op) for m, c in CONTRATOS.items() for op in c.operacoes}


def contratos_disponiveis(env):
    """Contratos cujo módulo está instalado e cujo modelo existe nesta empresa."""
    cache = getattr(env, "_mcp_contratos_disponiveis", None)
    if cache is None:
        instalados = {r[0] for r in env.conn.execute(
            "SELECT name FROM mooduo_module_state WHERE state='installed'").fetchall()}
        G.preencher(env, CONTRATOS, NOMES, Campo, Contrato, PREFIXO, instalados)
        cache = {m: c for m, c in list(CONTRATOS.items()) if c.modulo in instalados and (c.bruto or m in env)}
        env._mcp_contratos_disponiveis = cache
    # Não modificar os contratos/caches compartilhados: um laboratório
    # não pode alterar as operações do modo legado. A autorização em
    # execução é verificada separadamente, inclusive para tokens antigos.
    if not G.O.modo_lab(env.conn):
        return cache
    return {m: replace(c, operacoes=tuple(op for op in c.operacoes if op not in ("create", "write")))
            if c.generico and m in G.custo_entrada_lab.MODELOS else c for m, c in cache.items()}


def listar(env):
    return env.conn.execute("""SELECT f.id,f.nome,f.modelo,f.operacao,f.ativa,f.limite_max,
          (SELECT count(*) FROM mcp_ferramenta_permissao p WHERE p.ferramenta_id=f.id)
        FROM mcp_ferramenta f WHERE f.company_id=%s ORDER BY f.modelo,f.operacao""", (env.company_id,)).fetchall()


def obter(env, id_):
    disponiveis = contratos_disponiveis(env)
    f = env.conn.execute("""SELECT id,nome,modelo,operacao,ativa,limite_max FROM mcp_ferramenta
        WHERE company_id=%s AND id=%s""", (env.company_id, id_)).fetchone()
    if not f or f[2] not in disponiveis:
        return None
    campos = {c: (h, o) for c, h, o in env.conn.execute(
        "SELECT campo,habilitado,obrigatorio FROM mcp_ferramenta_campo WHERE company_id=%s AND ferramenta_id=%s",
        (env.company_id, id_)).fetchall()}
    usuarios = {r[0] for r in env.conn.execute(
        "SELECT user_id FROM mcp_ferramenta_permissao WHERE company_id=%s AND ferramenta_id=%s",
        (env.company_id, id_)).fetchall()}
    return {"id": f[0], "nome": f[1], "modelo": f[2], "operacao": f[3], "ativa": f[4], "limite_max": f[5],
            "campos": campos, "usuarios": usuarios, "contrato": CONTRATOS[f[2]]}


def registrar(env, modelo, operacao):
    contrato = contratos_disponiveis(env).get(modelo)
    if contrato and contrato.generico and G.escrita_bloqueada_lab(env, modelo, operacao):
        raise ErroRegistro(G.custo_entrada_lab.mensagem(modelo))
    if not contrato or operacao not in contrato.operacoes:
        raise ErroRegistro("Contrato ou operação indisponível nesta empresa.")
    id_ = uuid4()
    if env.conn.execute("""INSERT INTO mcp_ferramenta(id,company_id,nome,modelo,operacao,alterado_por)
        VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING id""",
        (id_, env.company_id, nome_da(modelo, operacao), modelo, operacao, env.user_id)).fetchone() is None:
        raise ErroRegistro("Esta ferramenta já está registrada.")
    leitura = operacao in ("search", "read")
    for campo, c in contrato.campos.items():
        # Busca e leitura nascem com os campos não pessoais; criação e edição nascem sem campos liberados.
        env.conn.execute("""INSERT INTO mcp_ferramenta_campo(ferramenta_id,company_id,campo,habilitado)
            VALUES (%s,%s,%s,%s)""", (id_, env.company_id, campo, leitura and c.padrao))
    return id_


def salvar(env, id_, ativa, limite_max, campos, usuarios):
    """campos: {campo: (habilitado, obrigatorio)}; usuarios: ids marcados."""
    f = obter(env, id_)
    if not f:
        raise ErroRegistro("Ferramenta não encontrada.")
    if ativa and f["contrato"].generico and G.escrita_bloqueada_lab(env, f["modelo"], f["operacao"]):
        raise ErroRegistro(G.custo_entrada_lab.mensagem(f["modelo"]))
    if type(limite_max) is not int or not 1 <= limite_max <= 100:
        raise ErroRegistro("O limite deve ficar entre 1 e 100.")
    validos = {uid for uid, _ in C.membros(env)}
    if not set(usuarios) <= validos:
        raise ErroRegistro("Selecione apenas usuários ativos desta empresa.")
    for campo in f["contrato"].campos:
        hab, obrig = campos.get(campo, (False, False))
        if f["operacao"] in ("create", "write") and f["contrato"].campos[campo].somente_leitura:
            hab = False
        if f["operacao"] != "create":
            obrig = False
        env.conn.execute("""UPDATE mcp_ferramenta_campo SET habilitado=%s,obrigatorio=%s
            WHERE company_id=%s AND ferramenta_id=%s AND campo=%s""",
                         (bool(hab), bool(hab and obrig), env.company_id, id_, campo))
    env.conn.execute("DELETE FROM mcp_ferramenta_permissao WHERE company_id=%s AND ferramenta_id=%s",
                     (env.company_id, id_))
    for uid in usuarios:
        env.conn.execute("""INSERT INTO mcp_ferramenta_permissao(ferramenta_id,company_id,user_id)
            VALUES (%s,%s,%s)""", (id_, env.company_id, uid))
    env.conn.execute("""UPDATE mcp_ferramenta SET ativa=%s,limite_max=%s,alterado_por=%s,alterado_em=GREATEST(clock_timestamp(),alterado_em+interval '1 microsecond')
        WHERE company_id=%s AND id=%s""", (bool(ativa), limite_max, env.user_id, env.company_id, id_))


def gerar_modulo(env, modulo, modo="todas"):
    """Registra as ferramentas dos contratos do módulo (idempotente), com os campos não pessoais liberados, liberadas
    só para quem gerou. Campos pessoais e outros usuários ficam para a tela Ferramentas registradas."""
    criadas = []
    validos = {uid for uid, _ in C.membros(env)}
    usuarios = {env.user_id} & validos
    for modelo, contrato in contratos_disponiveis(env).items():
        if modulo not in contrato.geradores:
            continue
        for operacao in contrato.operacoes:
            if modo == "leitura" and operacao not in ("search", "read"):
                continue
            try:
                id_ = registrar(env, modelo, operacao)
            except ErroRegistro:
                continue  # já registrada: mantém a configuração do administrador
            campos = {campo: (c.padrao, operacao == "create" and c.tipo == "texto" and not c.vazio)
                      for campo, c in contrato.campos.items()}
            if modelo == CH_MCP.MODELO:
                # O texto de conversas é dado pessoal: leitura de corpo exige opção no campo.
                # Modo Todas libera o envio interno, não a leitura automática do conteúdo.
                campos = {"nome": (operacao in ("search", "read"), False),
                          "corpo": (operacao == "create", operacao == "create")}
            salvar(env, id_, True, 30, campos, usuarios)
            criadas.append(nome_da(modelo, operacao))
    return criadas


def remover(env, id_):
    return bool(env.conn.execute("DELETE FROM mcp_ferramenta WHERE company_id=%s AND id=%s RETURNING id",
                                 (env.company_id, id_)).fetchone())


def _disponivel(env, f):
    """Ferramenta ativa, módulo instalado, usuário marcado e ACL do ORM."""
    c = f["contrato"]
    if c.generico and G.escrita_bloqueada_lab(env, f["modelo"], f["operacao"]):
        return False
    if not f["ativa"] or not (c.bruto or f["modelo"] in env) or env.user_id not in f["usuarios"]:
        return False
    if not env.conn.execute("SELECT 1 FROM mooduo_module_state WHERE name=%s AND state='installed'",
                            (c.modulo,)).fetchone():
        return False
    if c.generico:
        from ..mooduo_core import segmentos
        if c.modulo in segmentos.desligados(env.conn, env.company_id):
            return False
    if f["modelo"] == CH_MCP.MODELO:
        return (f["operacao"] in c.operacoes and CH_MCP.disponivel(env, f["operacao"])
                and (f["operacao"] != "create" or f["campos"].get("corpo", (False, False))[0]))
    if f["modelo"] == WA.MODELO:
        return (f["operacao"] in c.operacoes and WA.disponivel(env, f["operacao"])
                and f["campos"].get("corpo", (False, False))[0])
    if f["modelo"] in CAD.MODELOS:
        if not CAD.disponivel(env, f["modelo"], f["operacao"]):
            return False
        if f["operacao"] == "create" and not f["campos"].get("nome", (False, False))[0]:
            return False
    if c.bruto:
        return f["operacao"] in c.operacoes
    if f["operacao"] in c.operacoes and env.acesso.pode(f["modelo"], ORM_OP[f["operacao"]]):
        if f["operacao"] in ("search", "read") or env.acesso.pode(f["modelo"], "read"):
            return True
    return False


def ferramenta(env, nome):
    if nome not in NOMES:
        return None
    linha = env.conn.execute("SELECT id FROM mcp_ferramenta WHERE company_id=%s AND nome=%s",
                             (env.company_id, nome)).fetchone()
    f = obter(env, linha[0]) if linha else None
    return f if f and _disponivel(env, f) else None


def conexao_do_usuario(env, conexao):
    return bool(conexao and env.conn.execute(
        """SELECT 1 FROM mcp_conexao WHERE company_id=%s AND id=%s AND user_id=%s
             AND revogado_em IS NULL AND expira_em>now() AND (registro OR ferramentas_oauth IS NOT NULL)""", (env.company_id, conexao, env.user_id)).fetchone())


def protegido(modelo):
    return modelo in (CH_MCP.MODELO, WA.MODELO) or modelo in CAD.MODELOS or bool(
        modelo in CONTRATOS and CONTRATOS[modelo].generico)


def versao_protegida(env, f):
    modelo = f["modelo"]
    if not protegido(modelo):
        return None
    if f["contrato"].generico:
        return G.versao(env, f)
    return CH_MCP.versao(env, f["nome"], modelo=modelo, modulo=f["contrato"].modulo)


def autorizada_conexao(env, f, conexao):
    if not protegido(f["modelo"]):
        return True
    if f["contrato"].generico:
        return G.autorizada(env, f, conexao)
    return CH_MCP.autorizada_conexao(env, conexao, f["nome"], f["operacao"],
                                     modelo=f["modelo"], modulo=f["contrato"].modulo)


def disponiveis(env, conexao):
    return [f for f in disponiveis_do_usuario(env) if autorizada_conexao(env, f, conexao)] if conexao_do_usuario(env, conexao) else []


def disponiveis_do_usuario(env):
    achadas = []
    for (id_,) in env.conn.execute("SELECT id FROM mcp_ferramenta WHERE company_id=%s AND ativa ORDER BY nome",
                                   (env.company_id,)).fetchall():
        f = obter(env, id_)
        if f and _disponivel(env, f) and (f["operacao"] in ("search", "read")
                                          or any(h for h, _ in f["campos"].values())):
            achadas.append(f)
    return achadas


def _habilitados(f):
    return [c for c in f["contrato"].campos if f["campos"].get(c, (False, False))[0]]


def _propriedade(campo):
    if campo.tipo == "texto":
        return {"type": "string", "maxLength": campo.limite[0]}
    if campo.tipo == "inteiro":
        return {"type": "integer", "minimum": campo.limite[0], "maximum": campo.limite[1]}
    if campo.tipo == "opcao":
        return {"type": "string", "enum": list(campo.limite)}
    if campo.tipo == "uuid":
        return {"type": "string", "format": "uuid"}
    if campo.tipo in ("data", "datahora"):
        return {"type": "string", "format": "date" if campo.tipo == "data" else "date-time"}
    if campo.tipo == "decimal":
        return {"type": "string", "maxLength": 40}
    return {"type": "boolean"}


def definicao(f):
    c, op = f["contrato"], f["operacao"]
    props, req = {}, []
    if f["modelo"] == WA.MODELO:
        uid = {"type": "string", "format": "uuid"}
        if op == "search":
            props, descricao = {"busca": {"type": "string", "maxLength": 80}}, "Lista conversas da conta WhatsApp autorizada."
        elif op == "read":
            props, req, descricao = {"id": uid}, ["id"], "Lê mensagens da conversa WhatsApp autorizada."
        elif op == "create":
            props = {"numero": {"type": "string", "maxLength": 30}, "cliente_id": uid,
                     "campo": {"type": "string", "enum": ["telefone", "telefone_2"]}}
            descricao = "Abre uma conversa por número ou cliente cadastrado; não envia mensagem."
        else:
            props = {"id": uid, "nonce": uid, "corpo": {"type": "string", "maxLength": 4096},
                     "consentimento": {"type": "boolean"}}
            req = list(props)
            descricao = "Envia uma mensagem WhatsApp real. Informe autorização do destinatário; use o mesmo nonce ao repetir. Estado aceito não comprova entrega."
        return {"name": f["nome"], "description": descricao,
                "inputSchema": {"type": "object", "properties": props, "required": req, "additionalProperties": False},
                "annotations": {"readOnlyHint": op in ("search", "read"), "destructiveHint": False,
                                "idempotentHint": True, "openWorldHint": op == "write"}}
    if f["modelo"] == CH_MCP.MODELO:
        uuid_prop = {"type": "string", "format": "uuid"}
        lim = {"type": "integer", "minimum": 1, "maximum": min(f["limite_max"], 30)}
        if op == "search":
            props = {"limite": lim}
            if "nome" in _habilitados(f):
                props["busca"] = {"type": "string", "maxLength": 120}
            descricao = "Busca as conversas internas das quais o usuário conectado é membro."
        elif op == "read":
            props, req = {"id": uuid_prop, "pagina": {"type": "integer", "minimum": 0, "maximum": 1000},
                          "limite": lim}, ["id"]
            descricao = "Lê uma conversa interna autorizada. O corpo depende da liberação do campo."
        else:
            props = {"id": uuid_prop, "nonce": uuid_prop, "corpo": {"type": "string", "maxLength": CH_MCP.MAX_CORPO}}
            req = ["id", "nonce", "corpo"]
            descricao = "Registra uma mensagem interna na conversa, como o usuário conectado. Não envia WhatsApp. Use nonce único por envio e o mesmo nonce em caso de repetição."
        return {"name": f["nome"], "description": descricao,
                "inputSchema": {"type": "object", "properties": props, "required": req, "additionalProperties": False},
                "annotations": {"readOnlyHint": op in ("search", "read"), "destructiveHint": False,
                                "idempotentHint": True, "openWorldHint": False}}

    if op == "search":
        props = {"limite": {"type": "integer", "minimum": 1, "maximum": f["limite_max"]},
                 "busca": {"type": "string", "minLength": 2, "maxLength": 120}}
        if f["modelo"] in CAD.MODELOS and "nome" not in _habilitados(f):
            props.pop("busca")
        if c.generico and (not c.busca or c.busca not in _habilitados(f)):
            props.pop("busca")
        if c.bruto:
            props["categoria"] = _propriedade(c.campos["categoria"])
    elif op == "read":
        props, req = {"id": {"type": "string", "format": "uuid"}}, ["id"]
    else:
        if op == "write":
            props["id"] = {"type": "string", "format": "uuid"}
            req.append("id")
        for campo in _habilitados(f):
            props[campo] = _propriedade(c.campos[campo])
            if f["campos"][campo][1]:
                req.append(campo)
    verbo = {"search": "Consulta", "read": "Lê pelo identificador", "create": "Cria um registro de",
             "write": "Atualiza campos de um registro de"}[op]
    aviso = " Não grave credenciais, dados pessoais nem informações temporárias." if c.bruto and op != "search" else ""
    return {"name": f["nome"], "description": f"{verbo} {c.titulo.lower()} da empresa da conexão.{aviso}",
            "inputSchema": {"type": "object", "properties": props, "required": req, "additionalProperties": False},
            "annotations": {"readOnlyHint": op in ("search", "read"), "destructiveHint": False,
                            "idempotentHint": op in ("search", "read", "write"), "openWorldHint": False}}


def _texto(valor, limite, aceita_vazio, multilinha=False, minimo=1):
    if not isinstance(valor, str) or len(valor) > limite * 2:
        raise ErroRegistro("Texto inválido.")
    permitido = "\n\r\t" if multilinha else ""
    if any(category(ch).startswith("C") and ch not in permitido for ch in valor):
        raise ErroRegistro("Texto inválido.")
    if multilinha:
        valor = "\n".join(linha.rstrip() for linha in normalize("NFC", valor).replace("\r\n", "\n").replace("\r", "\n").split("\n")).strip()
    else:
        valor = " ".join(normalize("NFC", valor).split())
    if len(valor) > limite or (not aceita_vazio and len(valor) < minimo):
        raise ErroRegistro(f"O texto deve ter de {0 if aceita_vazio else minimo} a {limite} caracteres.")
    return valor or None


def _valor(campo, c, valor):
    if c.tipo == "texto":
        return _texto(valor, c.limite[0], c.vazio, c.multilinha, c.minimo)
    if c.tipo == "opcao":
        if valor not in c.limite:
            raise ErroRegistro(f"{c.rotulo}: valor não permitido.")
        return valor
    if c.tipo == "inteiro":
        if type(valor) is not int or not c.limite[0] <= valor <= c.limite[1]:
            raise ErroRegistro(f"{c.rotulo}: valor fora do intervalo.")
        return valor
    if type(valor) is not bool:
        raise ErroRegistro(f"{c.rotulo}: use verdadeiro ou falso.")
    return valor


@contextmanager
def _restricoes(env):
    """Violação de unicidade ou de regra do banco vira erro de cliente; só o savepoint desta gravação é desfeito."""
    try:
        with env.conn.transaction():
            yield
    except (pgerr.UniqueViolation, pgerr.CheckViolation, pgerr.NotNullViolation) as exc:
        raise ErroRegistro("O banco recusou os valores (duplicado ou fora da regra do cadastro).") from exc


def _uuid(valor):
    if not isinstance(valor, str) or len(valor) != 36:
        raise ErroRegistro("Identificador inválido.")
    try:
        return UUID(valor)
    except ValueError as exc:
        raise ErroRegistro("Identificador inválido.") from exc


def _filtro_base(env, f):
    filtro = Filter.eq("company_id", env.company_id)
    if "ativo" in env[f["modelo"]]._fields and f["operacao"] in ("search", "read"):
        filtro = Filter.and_(filtro, Filter.eq("ativo", True))
    return filtro


def _linha(registro, campos):
    return {"id": str(registro.id), **{c: Q._normal(getattr(registro, c)) for c in campos}}


def executar(env, f, args):
    if not isinstance(args, dict):
        raise ErroRegistro("Parâmetros inválidos.")
    if f["contrato"].generico:
        G.exigir_escrita_revisada_lab(env, f["modelo"], f["operacao"])
    if not _disponivel(env, f):
        raise AccessError("Ferramenta indisponível.")
    c, op, modelo = f["contrato"], f["operacao"], f["modelo"]
    habilitados = _habilitados(f)
    if c.generico:
        with _restricoes(env):
            return G.executar(env, f, args, habilitados)
    if modelo == WA.MODELO:
        return WA.executar(env, op, args)
    if modelo == CH_MCP.MODELO:
        if op == "search":
            return CH_MCP.buscar(env, args, habilitados, min(f["limite_max"], 30))
        if op == "read":
            return CH_MCP.ler(env, args, habilitados, f["limite_max"])
        return CH_MCP.postar(env, args, habilitados)
    if op == "search":
        if set(args) - {"busca", "limite", *(("categoria",) if c.bruto else ())}:
            raise ErroRegistro("Parâmetro inválido.")
        limite = args.get("limite", min(20, f["limite_max"]))
        if type(limite) is not int or not 1 <= limite <= f["limite_max"]:
            raise ErroRegistro("Limite inválido.")
        if c.bruto:
            q = args.get("busca")
            if q is not None and (not isinstance(q, str) or not 2 <= len(q.strip()) <= 120):
                raise ErroRegistro("Busca inválida.")
            categoria = args.get("categoria")
            if categoria is not None and categoria not in CONH.CATEGORIAS:
                raise ErroRegistro("Categoria inválida.")
            colunas = [c_ for c_ in CONH.COLUNAS if c_ in habilitados]
            dados = CONH.buscar(env, q.strip() if q else None, categoria, limite, colunas)
            return {"aviso": CONH.AVISO, "registros": dados, "quantidade": len(dados)}
        filtro = _filtro_base(env, f)
        if "busca" in args:
            if modelo in CAD.MODELOS and "nome" not in habilitados:
                raise ErroRegistro("A pesquisa por nome não está autorizada.")
            q = args["busca"]
            if not isinstance(q, str) or not 2 <= len(q.strip()) <= 120 or any(ch in q for ch in "%_" + chr(92)):
                raise ErroRegistro("Busca inválida.")
            filtro = Filter.and_(filtro, Filter.ilike(c.busca, q.strip()))
        dados = [_linha(r, habilitados) for r in env[modelo].search(filtro, order="id", limit=limite)]
        return {"registros": dados, "quantidade": len(dados)}
    if op == "read":
        if set(args) != {"id"}:
            raise ErroRegistro("Parâmetro inválido.")
        achados = env[modelo].search(Filter.and_(_filtro_base(env, f), Filter.eq("id", _uuid(args["id"]))), limit=1)
        return {"registros": [_linha(r, habilitados) for r in achados], "quantidade": len(achados)}
    permitidos = set(habilitados) | ({"id"} if op == "write" else set())
    if set(args) - permitidos:
        raise ErroRegistro("Campo não liberado para esta ferramenta.")
    valores = {}
    for campo in habilitados:
        if campo in args:
            valores[campo] = _valor(campo, c.campos[campo], args[campo])
        elif op == "create" and f["campos"][campo][1]:
            raise ErroRegistro(f"Campo obrigatório: {campo}.")
    if c.bruto:
        return _gravar_bruto(env, op, args, valores, f)
    if op == "create":
        if not valores:
            raise ErroRegistro("Informe ao menos um campo.")
        if modelo in CAD.MODELOS and not valores.get("nome"):
            raise ErroRegistro("Informe o nome do cadastro.")
        with _restricoes(env):
            if modelo in CAD.MODELOS:
                try:
                    novo = CAD.gravar(env, modelo, valores)
                except ValueError as exc:
                    raise ErroRegistro(str(exc)) from exc
            else:
                novo = env[modelo].create({"company_id": env.company_id, **valores})
        return {"id": str(novo.id), "criado": valores}
    if "id" not in args or not valores:
        raise ErroRegistro("Informe o id e ao menos um campo para atualizar.")
    filtro = Filter.and_(Filter.eq("company_id", env.company_id), Filter.eq("id", _uuid(args["id"])))
    if modelo in CAD.MODELOS and "ativo" in env[modelo]._fields:
        filtro = Filter.and_(filtro, Filter.eq("ativo", True))
    registro = env[modelo].search(filtro, limit=1)
    if not registro:
        raise ErroRegistro("Registro não encontrado nesta empresa.")
    with _restricoes(env):
        if modelo in CAD.MODELOS:
            try:
                CAD.gravar(env, modelo, valores, registro)
            except ValueError as exc:
                raise ErroRegistro(str(exc)) from exc
        else:
            registro.write(valores)
    return {"id": str(args["id"]), "atualizado": valores}


def _gravar_bruto(env, op, args, valores, f):
    if op == "create":
        faltam = [campo for campo in ("titulo", "conteudo") if campo not in valores]
        if faltam:
            raise ErroRegistro("Informe " + ", ".join(faltam) + ".")
        valores = {"categoria": "other", **valores}
        try:
            with _restricoes(env):
                return {"id": str(CONH.criar(env, valores)), "criado": valores}
        except ValueError as exc:
            if isinstance(exc, ErroRegistro):
                raise
            raise ErroRegistro(str(exc)) from exc
    if "id" not in args or not valores:
        raise ErroRegistro("Informe o id e ao menos um campo para atualizar.")
    with _restricoes(env):
        if not CONH.atualizar(env, _uuid(args["id"]), valores):
            raise ErroRegistro("Registro não encontrado nesta empresa.")
    return {"id": str(args["id"]), "atualizado": valores}
