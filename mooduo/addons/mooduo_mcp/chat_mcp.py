"""Contrato de chat interno para MCP. Não acessa o WhatsApp nem o chatter de outros registros."""
from __future__ import annotations

from hashlib import sha256
from uuid import UUID

from ...orm import AccessError
from ..mooduo_mensagens import acesso as AC, canais as CH

MODELO = "msg.canal"
MODULO = "mooduo_mensagens"
MAX_CORPO = 4000


def disponivel(env, operacao):
    if not env.user_id or not env.company_id or MODELO not in env or not CH.chat_ligado(env):
        return False
    if CH.eh_portal(env) or not env.acesso.pode(MODELO, "read"):
        return False
    row = env.conn.execute(
        "SELECT modo FROM mcp_modulo_ferramentas WHERE company_id=%s AND modulo=%s",
        (env.company_id, MODULO),
    ).fetchone()
    return bool(row and (row[0] == "todas" or row[0] == "leitura" and operacao in ("search", "read")))


def versao(env, nome, *, modelo=MODELO, modulo=MODULO):
    # Identidade e revisão do contrato: mudar os campos exige um novo consentimento OAuth.
    row = env.conn.execute(
        """SELECT f.id::text || ':' || extract(epoch from f.alterado_em)::text
                        || ':' || extract(epoch from m.alterado_em)::text
           FROM mcp_ferramenta f JOIN mcp_modulo_ferramentas m
             ON m.company_id=f.company_id AND m.modulo=%s
           WHERE f.company_id=%s AND f.nome=%s AND f.modelo=%s""",
        (modulo, env.company_id, nome, modelo),
    ).fetchone()
    return row[0] if row else None


def autorizada_conexao(env, conexao, nome, operacao, *, modelo=MODELO, modulo=MODULO):
    """Não ampliar silenciosamente uma conexão antiga ou uma chave de outros cadastros."""
    row = env.conn.execute(
        """SELECT ferramentas_oauth,escopos_oauth,chat_versoes FROM mcp_conexao
           WHERE company_id=%s AND id=%s AND user_id=%s AND revogado_em IS NULL AND expira_em>now()""",
        (env.company_id, conexao, env.user_id),
    ).fetchone()
    escopo = "mcp:read" if operacao in ("search", "read") else "mcp:write"
    return bool(row and nome in (row[0] or ()) and escopo in (row[1] or ())
                and nome in (row[2] or {}) and row[2][nome] == versao(env, nome, modelo=modelo, modulo=modulo))


def _uuid(value):
    if not isinstance(value, str) or len(value) != 36:
        raise ValueError("Identificador inválido.")
    return UUID(value)


def _canal(env, cid):
    # AC aplica o verificador nativo; MCP é ainda mais restrito: todos os canais exigem membro.
    rec = AC.registro(env, MODELO, cid, "read")
    if (rec.company_id != env.company_id or not rec.ativo or rec.tipo not in ("canal", "direto")
            or not CH.eh_membro(env, rec)):
        raise AccessError("Conversa não encontrada ou sem acesso.")
    return rec


def _limit(value, maximum):
    if type(value) is not int or not 1 <= value <= maximum:
        raise ValueError("Limite inválido.")
    return value


def buscar(env, args, campos, maximo):
    if not disponivel(env, "search") or set(args) - {"busca", "limite"}:
        raise AccessError("Ferramenta indisponível.")
    termo = args.get("busca", "")
    if not isinstance(termo, str) or len(termo) > 120:
        raise ValueError("Busca inválida.")
    limite = _limit(args.get("limite", min(maximo, 20)), maximo)
    termo = termo.casefold().strip()
    if termo and "nome" not in campos:
        raise AccessError("A pesquisa por nome não está autorizada.")
    resultados = []
    for tipo, canais in (("direto", CH.diretos(env)), ("canal", CH.listar(env))):
        for c in canais:
            if tipo == "canal" and not c.get("membro"):
                continue
            if termo and termo not in c["nome"].casefold():
                continue
            try:
                _canal(env, c["id"])
            except AccessError:
                continue
            linha = {"id": str(c["id"])}
            if "nome" in campos:
                linha["nome"] = c["nome"]
            linha["tipo"] = tipo
            resultados.append(linha)
            if len(resultados) == limite:
                return {"registros": resultados, "quantidade": len(resultados)}
    return {"registros": resultados, "quantidade": len(resultados)}


def ler(env, args, campos, maximo):
    if not disponivel(env, "read") or set(args) - {"id", "pagina", "limite"} or "id" not in args:
        raise AccessError("Ferramenta indisponível.")
    rec = _canal(env, _uuid(args["id"]))
    pagina = args.get("pagina", 0)
    if type(pagina) is not int or not 0 <= pagina <= 1000:
        raise ValueError("Página inválida.")
    limite = _limit(args.get("limite", min(maximo, 20)), min(maximo, 30))
    dados = CH.mensagens(env, rec.id, pagina=pagina, por_pagina=limite)
    itens = []
    for m in dados["mensagens"]:
        linha = {"id": str(m["id"]), "quando": str(m["quando"]), "apagada": bool(m["apagada"])}
        if "nome" in campos:
            linha["autor"] = m["autor"]
        if "corpo" in campos and not m["apagada"]:
            corpo = m["corpo"] or ""
            linha["corpo"] = corpo[:MAX_CORPO]
            linha["texto_truncado"] = len(corpo) > MAX_CORPO
        itens.append(linha)
    return {"id": str(rec.id), "mensagens": itens, "pagina": pagina, "tem_anteriores": dados["tem_anteriores"]}


def postar(env, args, campos):
    if not disponivel(env, "create") or "corpo" not in campos or set(args) != {"id", "corpo", "nonce"}:
        raise AccessError("Ferramenta indisponível ou texto não autorizado.")
    rec = _canal(env, _uuid(args["id"]))
    nonce = _uuid(args["nonce"])
    corpo = args["corpo"]
    if not isinstance(corpo, str) or not corpo.strip() or len(corpo) > MAX_CORPO or "\x00" in corpo:
        raise ValueError("Escreva uma mensagem de até 4000 caracteres.")
    digest = sha256(corpo.encode("utf-8")).hexdigest()
    # O envio interno e seu recibo são a mesma transação. Serializa o nonce por empresa e usuário.
    env.conn.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (f"mcp-chat:{env.company_id}:{env.user_id}:{nonce}",))
    row = env.conn.execute(
        """SELECT canal_id,corpo_sha256,mensagem_id FROM mcp_chat_envio
           WHERE company_id=%s AND user_id=%s AND nonce=%s""", (env.company_id, env.user_id, nonce),
    ).fetchone()
    if row:
        if row[0] != rec.id or row[1] != digest:
            raise ValueError("Identificador de envio já usado para outra mensagem.")
        return {"id": str(row[2]), "estado": "registrada", "repetido": True}
    mensagem = CH.postar(env, rec.id, corpo)
    env.conn.execute(
        """INSERT INTO mcp_chat_envio(company_id,user_id,nonce,canal_id,corpo_sha256,mensagem_id)
           VALUES (%s,%s,%s,%s,%s,%s)""", (env.company_id, env.user_id, nonce, rec.id, digest, mensagem.id),
    )
    return {"id": str(mensagem.id), "estado": "registrada", "repetido": False}
