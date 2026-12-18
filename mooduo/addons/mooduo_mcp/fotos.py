"""Fotos de produto pelo MCP: o administrador envia no ERP, recebe um código e o cliente MCP propõe a troca.

A imagem nunca passa pelo cliente MCP. O código (FT-XXXXXX) vale 30 minutos, uso único, para a empresa e o
usuário que enviaram. A foto só entra no produto quando um administrador aprova a proposta no ERP.
"""
from __future__ import annotations

import io
import re
import secrets
from uuid import uuid4

from PIL import Image, ImageOps, UnidentifiedImageError

from ...orm.env import AccessError, Environment
from . import catalogo as K, conexoes as C

NOME = "propor_foto_produto"
MAX_ENVIO = 4 * 1024 * 1024        # arquivo recebido
MAX_SAIDA = 512 * 1024             # foto guardada (reencodada)
MAX_PIXELS = 24_000_000
LADO = 1600
ATIVOS_POR_USUARIO = 20
PENDENTES_POR_CONEXAO = 30
ALFABETO = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
CODIGO = re.compile(r"^FT-[A-Z2-9]{6}$")


def definicao():
    return {"name": NOME,
            "description": "Cria uma prévia para trocar a foto principal de um produto por uma foto enviada no ERP "
                           "(Servidor MCP > Enviar fotos). Não grava a foto sem aprovação humana.",
            "inputSchema": {"type": "object", "properties": {
                "sku": {"type": "string", "minLength": 1, "maxLength": 64},
                "codigo": {"type": "string", "pattern": "^FT-[A-Z2-9]{6}$"}},
                "required": ["sku", "codigo"], "additionalProperties": False},
            "securitySchemes": [{"type": "oauth2", "scopes": [K.SCOPE]}],
            "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False,
                            "openWorldHint": False}}


def normalizar(dados):
    """Valida e reencoda (sem metadados, tamanho limitado). Levanta ValueError com texto para o usuário."""
    if not isinstance(dados, (bytes, bytearray)) or not dados:
        raise ValueError("Arquivo vazio.")
    if len(dados) > MAX_ENVIO:
        raise ValueError("Envie uma foto de até 4 MB.")
    try:
        with Image.open(io.BytesIO(bytes(dados)), formats=("JPEG", "PNG", "WEBP")) as img:
            if img.width * img.height > MAX_PIXELS or getattr(img, "n_frames", 1) != 1:
                raise ValueError
            img = ImageOps.exif_transpose(img)
            if img.mode in ("RGBA", "LA", "P"):
                fundo = Image.new("RGB", img.size, (255, 255, 255))
                rgba = img.convert("RGBA")
                fundo.paste(rgba, mask=rgba.getchannel("A"))
                img = fundo
            else:
                img = img.convert("RGB")
            img.thumbnail((LADO, LADO))
            img.info.clear()
            for qualidade in (85, 75, 65):
                saida = io.BytesIO()
                img.save(saida, "JPEG", quality=qualidade, optimize=True)
                if saida.tell() <= MAX_SAIDA:
                    return saida.getvalue()
            raise ValueError
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError, Image.DecompressionBombError):
        raise ValueError("Envie uma foto JPG, PNG ou WebP estática válida.") from None


def _limpar(env):
    env.conn.execute("DELETE FROM mcp_foto_envio WHERE company_id=%s AND expira_em<now()", (env.company_id,))
    env.conn.execute("""DELETE FROM mcp_foto_proposta WHERE company_id=%s AND estado<>'pendente'
        AND criada_em<now()-interval '7 days'""", (env.company_id,))
    env.conn.execute("""DELETE FROM mcp_foto_proposta WHERE company_id=%s AND estado='pendente'
        AND expira_em<now()-interval '1 day'""", (env.company_id,))


def enviar(env, nome, dados):
    """Guarda uma foto do usuário atual e devolve o código. ValueError com texto amigável se recusada."""
    _limpar(env)
    foto = normalizar(dados)
    ativos = env.conn.execute("SELECT count(*) FROM mcp_foto_envio WHERE company_id=%s AND user_id=%s",
                              (env.company_id, env.user_id)).fetchone()[0]
    if ativos >= ATIVOS_POR_USUARIO:
        raise ValueError("Há fotos demais aguardando uso. Aguarde 30 minutos ou use os códigos já gerados.")
    nome = re.sub(r"[\x00-\x1f\x7f]", "", str(nome or "foto"))[:120].strip() or "foto"
    for _ in range(8):
        codigo = "FT-" + "".join(secrets.choice(ALFABETO) for _ in range(6))
        achou = env.conn.execute("""INSERT INTO mcp_foto_envio (id,company_id,user_id,codigo,nome,dados)
            VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT (company_id,codigo) DO NOTHING RETURNING id""",
            (uuid4(), env.company_id, env.user_id, codigo, nome, foto)).fetchone()
        if achou:
            return codigo
    raise ValueError("Não foi possível gerar o código. Tente de novo.")


def listar(env):
    """Envios ainda válidos do usuário atual (sem os bytes)."""
    return env.conn.execute("""SELECT codigo,nome,octet_length(dados),expira_em FROM mcp_foto_envio
        WHERE company_id=%s AND user_id=%s AND expira_em>now() ORDER BY criada_em DESC""",
        (env.company_id, env.user_id)).fetchall()


def disponivel(env, operacoes):
    return K.disponivel(env, operacoes, "write")


def propor(env, conexao, args):
    if not isinstance(args, dict) or set(args) != {"sku", "codigo"}:
        raise ValueError("Parâmetros inválidos.")
    codigo = args["codigo"]
    if not isinstance(codigo, str) or not CODIGO.fullmatch(codigo):
        raise ValueError("Código de foto inválido.")
    dono = env.conn.execute("SELECT user_id FROM mcp_conexao WHERE id=%s AND company_id=%s",
                            (conexao, env.company_id)).fetchone()
    produto = K._produto(env, args["sku"])
    K._fora_da_loja(env, produto.id)
    envio = env.conn.execute("""SELECT id,dados FROM mcp_foto_envio WHERE company_id=%s AND codigo=%s
        AND user_id=%s AND expira_em>now() FOR UPDATE""", (env.company_id, codigo, dono[0] if dono else None)).fetchone()
    if not envio:
        raise ValueError("Código de foto inexistente, usado ou expirado.")
    if env.conn.execute("""SELECT count(*) FROM mcp_foto_proposta WHERE company_id=%s AND conexao_id=%s
            AND estado='pendente' AND expira_em>now()""", (env.company_id, conexao)).fetchone()[0] >= PENDENTES_POR_CONEXAO:
        raise ValueError("Há muitas propostas pendentes nesta conexão.")
    dados = bytes(envio[1])
    linha = env.conn.execute("SELECT version,(imagem IS NOT NULL) FROM core_produto WHERE id=%s AND company_id=%s",
                             (produto.id, env.company_id)).fetchone()
    pid = uuid4()
    env.conn.execute("""INSERT INTO mcp_foto_proposta (id,company_id,conexao_id,produto_id,sku,versao,tinha_foto,dados)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s)""",
        (pid, env.company_id, conexao, produto.id, produto.sku, linha[0], bool(linha[1]), dados))
    env.conn.execute("DELETE FROM mcp_foto_envio WHERE id=%s AND company_id=%s", (envio[0], env.company_id))
    return {"estado": "pendente", "id": str(pid),
            "previa": {"sku": produto.sku, "substitui_foto_atual": bool(linha[1])},
            "revisar": f"https://app.mooduo.com.br/integracoes/mcp/propostas-foto/{pid}"}


def obter(env, pid, bloquear=False):
    """(conexao_id, produto_id, sku, versao, tinha_foto, estado, vigente, tamanho)"""
    return env.conn.execute("""SELECT conexao_id,produto_id,sku,versao,tinha_foto,estado,expira_em>now(),
            octet_length(dados) FROM mcp_foto_proposta WHERE company_id=%s AND id=%s"""
        + (" FOR UPDATE" if bloquear else ""), (env.company_id, pid)).fetchone()


def imagem(env, pid):
    linha = env.conn.execute("SELECT dados FROM mcp_foto_proposta WHERE company_id=%s AND id=%s",
                             (env.company_id, pid)).fetchone()
    return bytes(linha[0]) if linha else None


def decidir(env, pid, aprovar):
    primeiro = obter(env, pid)
    if not primeiro:
        raise LookupError()
    k = env.conn.execute("""SELECT user_id,operacoes FROM mcp_conexao
         WHERE id=%s AND company_id=%s AND revogado_em IS NULL AND expira_em>now() FOR UPDATE""",
         (primeiro[0], env.company_id)).fetchone()
    p = obter(env, pid, True)
    if not p or p[5] != "pendente" or not p[6]:
        raise ValueError("Proposta já decidida ou expirada.")
    if aprovar:
        if not k or not C.habilitado(env) or not any(k[0] == uid for uid, _ in C.membros(env)):
            raise AccessError("A conexão já não tem acesso nesta empresa.")
        executor = Environment(env.conn, user_id=k[0], company_id=env.company_id, company_ids=[env.company_id],
                               node_id=env.node_id, node_tag=env.node_tag)
        executor.apply_db_context()
        efetivas = [op for op in K.politica(executor) if op in k[1]]
        if not disponivel(executor, efetivas) or not disponivel(env, efetivas):
            raise AccessError("Permissão insuficiente para aplicar a proposta.")
        produto = K._produto(executor, p[2])
        if produto.id != p[1]:
            raise ValueError("O SKU não corresponde mais ao registro original.")
        rev = env.conn.execute("SELECT version FROM core_produto WHERE id=%s AND company_id=%s FOR UPDATE",
                               (p[1], env.company_id)).fetchone()
        if not rev or rev[0] != p[3]:
            raise ValueError("O produto mudou após a prévia. Solicite uma nova proposta.")
        K._fora_da_loja(executor, produto.id)
        produto.write({"imagem": imagem(env, pid)})
        env.apply_db_context()
    estado = "aprovada" if aprovar else "rejeitada"
    env.conn.execute("""UPDATE mcp_foto_proposta SET estado=%s,decidida_em=now(),decidida_por=%s,
        dados=CASE WHEN %s THEN dados ELSE '\\x00'::bytea END WHERE company_id=%s AND id=%s""",
        (estado, env.user_id, aprovar, env.company_id, pid))
    return estado
