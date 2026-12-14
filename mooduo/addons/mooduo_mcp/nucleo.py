"""Despacho da camada controlada (genérico + ações): cota, simulação, idempotência, proposta, guarda fiscal e auditoria.

Toda falha de argumento ou de regra volta como resultado com ``isError`` (a IA corrige e tenta de novo); só a ferramenta
desconhecida continua como erro JSON-RPC -32602 em mcp_web.py.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import uuid

from ...config import settings
from ...orm.env import AccessError
from . import acoes as A
from . import generico as G

COTA_MINUTO = 30
COTA_DIA = 500
PROPOSTAS_PENDENTES = 20
CAMINHO_ACOES = "/integracoes/mcp/acoes"


class _Desfazer(Exception):
    pass


def hash_args(args) -> str:
    """HMAC dos argumentos (com a chave do servidor): prova o que foi pedido sem guardar valor nem permitir dicionário."""
    texto = json.dumps(args, sort_keys=True, ensure_ascii=False, default=str)
    return hmac.new(settings.secret_key.encode(), texto.encode(), hashlib.sha256).hexdigest()


def ferramentas(env, conexao, modulo: str | None = None) -> list[dict]:
    info = G.conexao_info(env, conexao)
    if not info:
        return []
    tools = G.catalogo(env, conexao, modulo)
    if not modulo or modulo in ("fatura", A.MODULO):
        tools += [A.definicao(n) for n in A.disponiveis(env, info)]
    return tools[: G.MAX_FERRAMENTAS]


def resolver(env, conexao, nome):
    """('generico', (modulo, modelo, op)) | ('acao', nome) | None."""
    if not isinstance(nome, str):
        return None
    info = G.conexao_info(env, conexao)
    if not info:
        return None
    g = G._indice(env, info).get(nome)
    if g:
        return "generico", g
    if nome in A.disponiveis(env, info):
        return "acao", nome
    return None


def _resultado(dados, *, falha=False):
    dados = G.jsonavel(dados)
    return {"content": [{"type": "text", "text": json.dumps(dados, ensure_ascii=False)}],
            "structuredContent": dados, "isError": falha}


def recusa(codigo, mensagem, campo=None):
    return _resultado({"erro": {"codigo": codigo, "mensagem": mensagem, **({"campo": campo} if campo else {})}},
                      falha=True)


def cota_ok(env, conexao) -> bool:
    minuto, dia = env.conn.execute("""SELECT count(*) FILTER (WHERE criado_em > now() - interval '1 minute'),
               count(*) FROM mcp_requisicao
         WHERE conexao_id=%s AND escrita AND NOT simulado AND criado_em > now() - interval '1 day'""",
                                   (conexao,)).fetchone()
    return minuto < COTA_MINUTO and dia < COTA_DIA


def _idempotencia(env, conexao, nome, chave, h):
    if chave is None:
        return None
    if not isinstance(chave, str) or not 8 <= len(chave) <= 120:
        raise G.Recusa("chave_idempotencia", "chave_idempotencia de 8 a 120 caracteres.", "chave_idempotencia")
    linha = env.conn.execute("""SELECT ferramenta, hash_args, resposta FROM mcp_idempotencia
        WHERE conexao_id=%s AND chave=%s""", (conexao, chave)).fetchone()
    if not linha:
        return None
    if linha[0] != nome or linha[1] != h:
        raise G.Recusa("chave_idempotencia", "Esta chave já foi usada com outros argumentos.", "chave_idempotencia")
    return {**linha[2], "repetida": True}


def _guardar_idempotencia(env, conexao, nome, chave, h, dados):
    if chave:
        env.conn.execute("""INSERT INTO mcp_idempotencia (company_id, conexao_id, chave, ferramenta, hash_args, resposta)
            VALUES (%s,%s,%s,%s,%s,%s::jsonb) ON CONFLICT DO NOTHING""",
                         (env.company_id, conexao, chave, nome, h, json.dumps(G.jsonavel(dados))))


def _propor(env, conexao, info, acao, modelo, registro_id, versao, argumentos, previa):
    if info["nivel_max"] != "B":
        raise G.Recusa("nivel", "Esta conexão não pode preparar propostas (nível máximo A). Peça a um humano.")
    pendentes = env.conn.execute("""SELECT count(*) FROM mcp_acao_proposta
        WHERE conexao_id=%s AND estado='pendente' AND expira_em > now()""", (conexao,)).fetchone()[0]
    if pendentes >= PROPOSTAS_PENDENTES:
        raise G.Recusa("limite_propostas", f"Já há {pendentes} propostas pendentes desta conexão.")
    pid = uuid.uuid4()
    env.conn.execute("""INSERT INTO mcp_acao_proposta
        (id, company_id, conexao_id, acao, modelo, registro_id, versao, argumentos, previa)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s::jsonb,%s::jsonb)""",
                     (pid, env.company_id, conexao, acao, modelo, registro_id, versao,
                      json.dumps(G.jsonavel(argumentos)), json.dumps(G.jsonavel(previa))))
    return pid, {"proposta": str(pid), "situacao": "pendente", "aprovar_em": f"{CAMINHO_ACOES}/{pid}",
                 "mensagem": "Nada foi gravado. Um humano diferente do responsável pela conexão precisa aprovar.",
                 "previa": previa}


def _executar(env, conexao, info, tipo, alvo, args, audit):
    """Roda leitura ou escrita (já dentro da guarda fiscal e de um savepoint). Devolve os dados."""
    if tipo == "generico":
        modulo, modelo, op = alvo
        audit.update(modelo=modelo, operacao=op)
        if op == "buscar":
            return G.buscar(env, modelo, args)
        if op == "ler":
            return G.ler(env, modelo, args)
        if op == "criar":
            G._so_chaves(args, ("registros", "simular", "chave_idempotencia"), ("registros",))
            regs = args["registros"]
            if not isinstance(regs, list) or not 1 <= len(regs) <= G.LIMITE_LOTE:
                raise G.Recusa("registros", f"De 1 a {G.LIMITE_LOTE} registros.", "registros")
            if len(regs) > G.LOTE_DIRETO and not args.get("simular"):
                for item in regs:                       # valida tudo antes de propor
                    G._valores(modelo, item, criar=True)
                audit["nivel"] = "B"
                pid, dados = _propor(env, conexao, info, "generico_criar", modelo, None, None,
                                     {"registros": regs}, {"modelo": modelo, "quantidade": len(regs)})
                audit["proposta_id"] = pid
                return dados
            dados, ids, campos = G.criar(env, modelo, regs)
        elif op == "alterar":
            G._so_chaves(args, ("id", "versao", "valores", "simular", "chave_idempotencia"), ("id", "valores"))
            try:
                uuid.UUID(str(args["id"]))
            except ValueError:
                raise G.Recusa("argumentos", "id inválido.", "id") from None
            dados, ids, campos = G.alterar(env, modelo, args)
        else:
            G._so_chaves(args, ("ids", "simular", "chave_idempotencia"), ("ids",))
            dados, ids, campos = G.arquivar(env, modelo, G._ids(args["ids"], maximo=G.LIMITE_LOTE),
                                            op == "desarquivar")
        audit.update(registro_ids=ids, campos=campos)
        return dados
    modelo = A.ACOES[alvo][0]
    audit.update(modelo=modelo, operacao=alvo)
    G._so_chaves(args, ("id", "versao", "simular", "chave_idempotencia", "justificativa"), ("id",))
    rec = A._registro(env, modelo, args)
    nivel = A.nivel_efetivo(env, alvo, rec)
    audit.update(nivel=nivel, registro_ids=[rec.id])
    if nivel == "B" and not args.get("simular"):
        previa = A.previa(env, alvo, args)
        impedimentos = (previa.get("diagnostico") or {}).get("impedimentos")
        if impedimentos:                       # nem chega a virar proposta: explica o caminho
            from ..mooduo_fatura import servico as S

            fiscais = previa["diagnostico"].get("documentos_fiscais")
            raise G.Recusa("impedido", S.ORIENTACAO_FISCAL.format(docs="; ".join(fiscais[:5])) if fiscais else
                           "Não dá para cancelar: " + "; ".join(impedimentos) + ".")
        A._justificativa(args)
        pid, dados = _propor(env, conexao, info, alvo, modelo, rec.id, args.get("versao"),
                             {k: v for k, v in args.items() if k in ("id", "versao", "justificativa")}, previa)
        audit["proposta_id"] = pid
        return dados
    if args.get("simular") and nivel == "B":
        return A.previa(env, alvo, args)
    dados, ids, nivel = A.executar(env, alvo, args)
    audit.update(registro_ids=ids, nivel=nivel)
    return dados


def chamar(env, conexao, tipo, alvo, nome, args) -> tuple[dict, dict]:
    """Executa a ferramenta. Devolve (result MCP, auditoria sem valores)."""
    from ..mooduo_fatura import servico as S

    escrita = tipo == "acao" or alvo[2] in G.ESCRITA
    audit = {"ferramenta": nome, "escrita": escrita, "nivel": "A" if escrita else "L", "codigo_erro": None,
             "simulado": bool(isinstance(args, dict) and args.get("simular")),
             "hash_args": hash_args(args) if escrita else None, "resultado": "ok"}
    if not isinstance(args, dict):
        audit.update(resultado="recusa", codigo_erro="argumentos")
        return recusa("argumentos", "Os argumentos precisam ser um objeto."), audit
    info = G.conexao_info(env, conexao)
    marca = S.SEM_EFEITO_FISCAL.set(True)
    try:
        if escrita and not audit["simulado"] and not cota_ok(env, conexao):
            audit.update(resultado="limite", codigo_erro="cota")
            return recusa("cota", f"Cota de escrita da conexão atingida ({COTA_MINUTO}/min, {COTA_DIA}/dia)."), audit
        chave = args.get("chave_idempotencia") if escrita else None
        repetida = _idempotencia(env, conexao, nome, chave, audit["hash_args"]) if escrita else None
        if repetida is not None:
            return _resultado(repetida), audit
        try:
            with env.conn.transaction():
                dados = _executar(env, conexao, info, tipo, alvo, args, audit)
                if audit["simulado"]:
                    raise _Desfazer()
        except _Desfazer:
            dados = {"simulado": True, "nada_gravado": True, "previa": dados}
        if audit.get("proposta_id"):
            audit["resultado"] = "proposta"
        if escrita and not audit["simulado"]:
            _guardar_idempotencia(env, conexao, nome, chave, audit["hash_args"], dados)
        return _resultado(dados), audit
    except G.Recusa as exc:
        audit.update(resultado="recusa", codigo_erro=exc.codigo)
        return recusa(exc.codigo, exc.mensagem, exc.campo), audit
    except AccessError:
        audit.update(resultado="recusa", codigo_erro="acesso")
        return recusa("acesso", "Sem permissão para esta operação."), audit
    except S.FaturaErro as exc:
        audit.update(resultado="recusa", codigo_erro="servico")
        return recusa("servico", str(exc)[:600]), audit
    except (ValueError, TypeError, KeyError) as exc:      # validação do ORM (campo obrigatório, tipo, empresa...)
        audit.update(resultado="recusa", codigo_erro="validacao")
        return recusa("validacao", str(exc)[:300] or "Valores inválidos."), audit
    finally:
        S.SEM_EFEITO_FISCAL.reset(marca)


# ------------------------------------------------------------------ aprovação humana (tela)
def proposta(env, pid):
    linha = env.conn.execute("""SELECT p.id, p.acao, p.modelo, p.registro_id, p.argumentos, p.previa, p.estado,
            p.expira_em, p.expira_em <= now(), k.nome, k.user_id, k.emitida_por, p.criada_em, p.conexao_id
        FROM mcp_acao_proposta p JOIN mcp_conexao k ON k.id=p.conexao_id
        WHERE p.id=%s AND p.company_id=%s""", (pid, env.company_id)).fetchone()
    if not linha:
        return None
    chaves = ("id", "acao", "modelo", "registro_id", "argumentos", "previa", "estado", "expira_em", "expirada",
              "conexao", "responsavel_id", "emitida_por", "criada_em", "conexao_id")
    return dict(zip(chaves, linha))


def decidir(env, pid, aprovar: bool) -> dict:
    """Aprova (roda pelo serviço, com a guarda fiscal) ou rejeita. Aprovador ≠ responsável pela conexão (D20)."""
    from ..mooduo_fatura import servico as S

    p = proposta(env, pid)
    if not p:
        raise G.Recusa("nao_encontrado", "Proposta não encontrada.")
    if p["estado"] != "pendente":
        raise G.Recusa("situacao", "Esta proposta já foi decidida.")
    if p["expirada"]:
        env.conn.execute("UPDATE mcp_acao_proposta SET estado='expirada' WHERE id=%s", (pid,))
        raise G.Recusa("expirada", "A proposta expirou. Peça para a IA preparar de novo.")
    if env.user_id in (p["responsavel_id"],):
        raise G.Recusa("segregacao", "Quem responde pela conexão não aprova a própria proposta.")
    if not aprovar:
        env.conn.execute("""UPDATE mcp_acao_proposta SET estado='rejeitada', decidida_em=now(), decidida_por=%s
            WHERE id=%s AND estado='pendente'""", (env.user_id, pid))
        return {"estado": "rejeitada"}
    marca = S.SEM_EFEITO_FISCAL.set(True)
    try:
        with env.conn.transaction():
            if p["acao"] == "generico_criar":
                dados, ids, _ = G.criar(env, p["modelo"], p["argumentos"]["registros"])
            else:
                dados, ids, _ = A.executar(env, p["acao"], {**p["argumentos"], "_aprovada": True})
            env.conn.execute("""UPDATE mcp_acao_proposta SET estado='aprovada', decidida_em=now(), decidida_por=%s,
                resultado=%s::jsonb WHERE id=%s AND estado='pendente'""",
                             (env.user_id, json.dumps(G.jsonavel(dados)), pid))
            env.conn.execute("""INSERT INTO mcp_requisicao (company_id, conexao_id, metodo, resultado, ferramenta,
                    modelo, operacao, nivel, escrita, registro_ids, proposta_id)
                VALUES (%s,%s,'outro','ok',%s,%s,'aprovar','B',true,%s,%s)""",
                             (env.company_id, p["conexao_id"], p["acao"], p["modelo"], list(ids)[:100], pid))
        return {"estado": "aprovada", "resultado": dados}
    finally:
        S.SEM_EFEITO_FISCAL.reset(marca)
