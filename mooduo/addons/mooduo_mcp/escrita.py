"""Contratos internos de escrita MCP: so valores aprovaveis, sem CRUD generico."""

from dataclasses import dataclass
from unicodedata import category, normalize
from uuid import UUID, uuid4

from psycopg.types.json import Jsonb

from ...orm import Filter
from ...orm.env import AccessError, Environment
from . import conexoes as C


@dataclass(frozen=True)
class Cadastro:
    modulo: str
    modelo: str
    titulo: str


ETIQUETA = Cadastro("mooduo_core", "etiqueta.gerencial", "Etiqueta gerencial")
CADASTROS = {"etiqueta_gerencial": ETIQUETA}
OPERACOES = ("create", "write")
TOOLS = {f"propor_{acao}_{codigo}": (codigo, op)
         for codigo in CADASTROS for op, acao in zip(OPERACOES, ("criacao", "edicao"), strict=True)}


def _uuid(valor):
    if not isinstance(valor, str) or len(valor) != 36:
        raise ValueError("Identificador invalido.")
    return UUID(valor)


def validar(op, dados):
    if op not in OPERACOES or not isinstance(dados, dict):
        raise ValueError("Operacao ou parametros invalidos.")
    if set(dados) != ({"nome"} if op == "create" else {"id", "nome"}):
        raise ValueError("Somente o nome da etiqueta pode ser proposto.")
    nome = dados["nome"]
    if not isinstance(nome, str) or len(nome) > 120 or any(category(c).startswith("C") for c in nome):
        raise ValueError("Nome invalido.")
    nome = " ".join(normalize("NFC", nome).split())
    if not 1 <= len(nome) <= 80:
        raise ValueError("O nome deve conter de 1 a 80 caracteres.")
    return (None if op == "create" else _uuid(dados["id"])), nome


def _tem_acl(env, cadastro, op):
    return (cadastro.modelo in env and env.acesso.pode(cadastro.modelo, "read")
            and env.acesso.pode(cadastro.modelo, op))


def _chave(env, conexao, travar=False):
    return env.conn.execute(
        """SELECT user_id, modulos_escrita, modulos_leitura FROM mcp_conexao
           WHERE company_id=%s AND id=%s AND revogado_em IS NULL AND expira_em>now()"""
        + (" FOR UPDATE" if travar else ""), (env.company_id, conexao)
    ).fetchone()


def _liberada(env, chave, cadastro, op, *, travar=False):
    if not chave or cadastro.modulo not in chave[1] or cadastro.modulo not in chave[2] or not _tem_acl(env, cadastro, op):
        return False
    return bool(env.conn.execute(
        """SELECT 1 FROM mcp_modulo_ferramentas f JOIN mooduo_module_state s ON s.name=f.modulo
           WHERE f.company_id=%s AND f.modulo=%s AND f.modo='todas' AND s.state='installed'"""
        + (" FOR SHARE OF f" if travar else ""), (env.company_id, cadastro.modulo)
    ).fetchone())


def liberadas(env, conexao):
    if not conexao:
        return {}
    chave = _chave(env, conexao)
    if not chave or chave[0] != env.user_id:
        return {}
    return {nome: (codigo, op) for nome, (codigo, op) in TOOLS.items()
            if _liberada(env, chave, CADASTROS[codigo], op)}


def schema(nome, op):
    props = {"nome": {"type": "string", "maxLength": 80}}
    if op == "write":
        props["id"] = {"type": "string", "format": "uuid"}
    return {"name": nome, "description": "Propoe um nome para etiqueta gerencial interna. Exige aprovacao no ERP.",
            "inputSchema": {"type": "object", "properties": props, "required": list(props),
                            "additionalProperties": False},
            "annotations": {"readOnlyHint": False, "destructiveHint": False,
                            "idempotentHint": True, "openWorldHint": False}}


def _buscar(env, cadastro, rid):
    return env[cadastro.modelo].search(
        Filter.and_(Filter.eq("id", rid), Filter.eq("company_id", env.company_id), Filter.eq("ativo", True)),
        limit=1,
    )


def _anterior(registro):
    return {"nome": registro.nome, "cor": registro.cor} if registro else {}


def _resultado(id_, registro, antes, nome):
    return {"estado": "pendente", "id": str(id_), "registro_id": str(registro) if registro else None,
            "antes": antes, "depois": {"nome": nome}, "revisar": f"https://app.mooduo.com.br/integracoes/mcp/propostas-cadastro/{id_}"}


def propor(env, conexao, codigo, op, args):
    cadastro = CADASTROS[codigo]
    chave = _chave(env, conexao, travar=True)
    if not chave or chave[0] != env.user_id or not _liberada(env, chave, cadastro, op, travar=True):
        raise AccessError("Conexao sem autorizacao para este cadastro.")
    rid, nome = validar(op, args)
    registro = _buscar(env, cadastro, rid) if rid else None
    if rid and not registro:
        raise ValueError("Etiqueta ativa nao encontrada nesta empresa.")
    antes = _anterior(registro)
    if antes.get("nome") == nome:
        raise ValueError("O nome informado ja e o nome atual.")
    conn = env.conn
    filtros = (env.company_id, conexao, codigo, op, rid, Jsonb(antes), nome)
    anterior = conn.execute("""SELECT id FROM mcp_cadastro_proposta
        WHERE company_id=%s AND conexao_id=%s AND cadastro=%s AND operacao=%s
          AND registro_id IS NOT DISTINCT FROM %s AND antes=%s AND nome=%s
          AND estado='pendente' AND expira_em>now() LIMIT 1""", filtros).fetchone()
    if anterior:
        return _resultado(anterior[0], rid, antes, nome)
    if conn.execute("""SELECT count(*) FROM mcp_cadastro_proposta WHERE company_id=%s AND conexao_id=%s
        AND estado='pendente' AND expira_em>now()""", (env.company_id, conexao)).fetchone()[0] >= 30:
        raise ValueError("Muitas propostas pendentes nesta conexao.")
    id_ = uuid4()
    conn.execute("""INSERT INTO mcp_cadastro_proposta
        (id,company_id,conexao_id,cadastro,operacao,registro_id,antes,nome)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s)""", (id_, *filtros))
    return _resultado(id_, rid, antes, nome)


def obter(env, id_, travar=False):
    return env.conn.execute("""SELECT conexao_id,cadastro,operacao,registro_id,antes,nome,estado,expira_em>now()
        FROM mcp_cadastro_proposta WHERE company_id=%s AND id=%s"""
        + (" FOR UPDATE" if travar else ""), (env.company_id, id_)).fetchone()


def decidir(env, id_, aprovar):
    inicial = obter(env, id_)
    if not inicial:
        raise LookupError()
    chave = _chave(env, inicial[0], travar=True) if aprovar else None
    p = obter(env, id_, travar=True)
    if not p or p[6] != "pendente" or not p[7]:
        raise ValueError("Proposta ja decidida ou expirada.")
    cadastro, op = CADASTROS[p[1]], p[2]
    rid = p[3]
    if aprovar:
        if not chave or not C.habilitado(env) or not _liberada(env, chave, cadastro, op, travar=True):
            raise AccessError("A proposta nao esta mais autorizada.")
        if not any(uid == chave[0] for uid, _ in C.membros(env)):
            raise AccessError("O responsavel pela conexao nao tem mais acesso.")
        dados = {"nome": p[5], **({"id": str(rid)} if op == "write" else {})}
        _, nome = validar(op, dados)
        executor = Environment(env.conn, user_id=chave[0], company_id=env.company_id,
                               company_ids=[env.company_id], node_id=env.node_id, node_tag=env.node_tag)
        executor.apply_db_context()
        try:
            if not _tem_acl(executor, cadastro, op):
                raise AccessError("O responsavel nao pode alterar este cadastro.")
            if rid:
                row = env.conn.execute("""SELECT nome,cor,ativo FROM etiqueta_gerencial
                    WHERE company_id=%s AND id=%s FOR UPDATE""", (env.company_id, rid)).fetchone()
                registro = _buscar(executor, cadastro, rid)
                if not row or not row[2] or not registro or _anterior(registro) != p[4]:
                    raise ValueError("A etiqueta mudou depois da previa. Gere outra proposta.")
                registro.write({"nome": nome})
            else:
                rid = executor[cadastro.modelo].create({"company_id": env.company_id, "nome": nome}).id
        finally:
            env.apply_db_context()
    estado = "aprovada" if aprovar else "rejeitada"
    env.conn.execute("""UPDATE mcp_cadastro_proposta SET estado=%s, resultado_id=%s,
        decidida_em=now(), decidida_por=%s WHERE company_id=%s AND id=%s""",
        (estado, rid if aprovar else None, env.user_id, env.company_id, id_))
    return estado
