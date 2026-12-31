"""Operações MCP do Chat Evolution; envios usam o mesmo ledger da interface."""
from contextlib import contextmanager
from uuid import UUID

from ... import db
from ...orm.env import AccessError
from ..mooduo_whatsapp import evolution_chat as EVO

MODELO = "mcp.whatsapp_evolution"
MODULO = "mooduo_whatsapp"


def disponivel(env, op):
    try:
        EVO._exigir_conta(env)
        row = env.conn.execute(
            "SELECT modo FROM mcp_modulo_ferramentas WHERE company_id=%s AND modulo=%s",
            (env.company_id, MODULO),
        ).fetchone()
        return bool(row and (row[0] == "todas" or row[0] == "leitura" and op in ("search", "read")))
    except EVO.ChatErro:
        return False


def _uuid(valor):
    if not isinstance(valor, str) or len(valor) != 36:
        raise ValueError("Identificador inválido.")
    return UUID(valor)


def executar(env, op, args):
    if not isinstance(args, dict):
        raise ValueError("Parâmetros inválidos.")
    if op == "search":
        if set(args) - {"busca"} or not isinstance(args.get("busca", ""), str) or len(args.get("busca", "")) > 80:
            raise ValueError("Busca inválida.")
        dados = EVO.resumo(env, args.get("busca", "").strip())
        return {"conversas": [{k: c[k] for k in ("id", "numero", "nome")} for c in dados["conversas"]]}
    if op == "read":
        if set(args) != {"id"}:
            raise ValueError("Parâmetros inválidos.")
        ficha = EVO.ficha(env, _uuid(args["id"]))
        return {k: ficha[k] for k in ("id", "numero", "nome", "consentido", "bloqueado", "bloqueio", "mensagens")}
    if op == "create":
        if set(args) == {"numero"}:
            cid = EVO.iniciar_numero(env, args["numero"])
        elif set(args) in ({"cliente_id"}, {"cliente_id", "campo"}):
            cid = EVO.iniciar(env, _uuid(args["cliente_id"]), args.get("campo"))
        else:
            raise ValueError("Informe um número ou um cliente e seu telefone.")
        return {"id": str(cid), "estado": "aberta"}
    raise ValueError("Operação inválida.")


def enviar(user_id, company_id, conexao, nome, args):
    """Revalida a concessão em cada transação independente do envio existente."""
    if not isinstance(args, dict) or set(args) != {"id", "nonce", "corpo", "consentimento"}:
        raise ValueError("Parâmetros inválidos.")
    conversa, nonce = _uuid(args["id"]), _uuid(args["nonce"])
    if type(args["consentimento"]) is not bool:
        raise ValueError("Consentimento inválido.")
    from . import registro as R

    @contextmanager
    def fresh():
        with db.pooled_env(user_id=user_id, company_id=company_id, company_ids=[company_id]) as env:
            f = R.ferramenta(env, nome) if R.conexao_do_usuario(env, conexao) else None
            if not f or f["modelo"] != MODELO or f["operacao"] != "write" or not R.autorizada_conexao(env, f, conexao):
                raise AccessError("Ferramenta indisponível.")
            yield env

    try:
        estado = EVO._enviar(fresh, conversa, nonce, args["corpo"], consentimento=args["consentimento"])
    except EVO.TentativaPendente as exc:
        # Fixed native message: distinguish duplicate uncertainty from invalid arguments.
        raise R.ErroRegistro(str(exc)) from None
    return {"estado": estado}
