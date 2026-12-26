"""Narrow MCP proposals for new products and an already prepared storefront draft."""
from __future__ import annotations

import csv
import hashlib
import io
import json
from uuid import UUID, uuid4

from psycopg.types.json import Jsonb

from ...orm import Filter, operacoes as O
from ...orm.env import AccessError, Environment
from ..mooduo_core import segmentos
from . import catalogo as K, conexoes as C

IMPORTAR = "importar_csv"
PUBLICAR = "propor_publicacao"
ESCOPO_OP = {
    IMPORTAR: "produtos.importacao.previa",
    PUBLICAR: "loja.publicacao.proposta",
}
LOJA = "mooduo_ecommerce"
SITE = "site.site"
TOOLS = {
    "prever_importacao_csv_produtos": IMPORTAR,
    "propor_publicacao_produto_loja": PUBLICAR,
}
MAX_BYTES = 16_384
MAX_ROWS = 25
CAMPOS_CSV = {"sku", "nome", "observacao", *K.REFS}
CAMINHO = "/integracoes/mcp/propostas-lote"


def _and(**filtros):
    return Filter.and_(*(Filter.eq(chave, valor) for chave, valor in filtros.items()))


def _loja_ok(env):
    from ..mooduo_ecommerce import servico

    estado = segmentos.estado(env.conn, env.company_id)
    return (
        servico.instalada(env)
        and (LOJA not in segmentos.OPCIONAIS or estado is None or estado.get(LOJA, False))
        and any(cod == LOJA and modo == "todas" for cod, _, modo in K.modulos_geraveis(env))
    )


def operacoes_geradas(env):
    out = []
    if not O.modo_lab(env.conn) and K.disponivel(env, K.politica(env), "create"):
        out.append(IMPORTAR)
    if K.MODELO in env and SITE in env and all(
        env.acesso.pode(modelo, op)
        for modelo in (K.MODELO, SITE)
        for op in ("read", "write")
    ) and _loja_ok(env):
        out.append(PUBLICAR)
    return out


def _chave(env, conexao, *, bloquear=False):
    return env.conn.execute(
        """SELECT k.user_id,k.operacoes FROM mcp_conexao k
             JOIN core_user u ON u.id=k.user_id AND u.ativo
             JOIN core_company co ON co.id=k.company_id AND co.ativo
             JOIN core_user_company uc ON uc.company_id=k.company_id AND uc.user_id=k.user_id
            WHERE k.id=%s AND k.company_id=%s AND k.revogado_em IS NULL AND k.expira_em>now()"""
        + (" FOR UPDATE OF k" if bloquear else ""),
        (conexao, env.company_id),
    ).fetchone()


def liberadas(env, conexao):
    chave = _chave(env, conexao) if conexao else None
    if not chave or chave[0] != env.user_id:
        return {}
    extras = set(ESCOPO_OP).intersection(chave[1])
    if not extras:
        return {}
    return {nome: op for nome, op in TOOLS.items() if op in extras and op in operacoes_geradas(env)}


def definicao(nome, op):
    if op == IMPORTAR:
        descricao = ("Valida CSV (ate 25 produtos novos; 16 KiB) e salva uma previa para revisao no Mooduo. "
                     "Colunas sku,nome; opcionais observacao,categoria_id,marca_id,linha_id,sublinha_id. "
                     "Rejeita SKU existente ou duplicado. Aprovacao cadastra produtos inativos, sem publicar.")
        props = {"csv": {"type": "string", "minLength": 1, "maxLength": MAX_BYTES},
                 "delimitador": {"type": "string", "enum": [",", ";"]}}
        req = ["csv"]
    else:
        descricao = ("Propoe publicar um rascunho existente do produto no site explicitado. "
                     "Exige aprovacao no Mooduo; nao altera o rascunho nem publica durante a chamada.")
        props = {"sku": {"type": "string", "minLength": 1, "maxLength": 64},
                 "site_id": {"type": "string", "format": "uuid"}}
        req = list(props)
    return {"name": nome, "description": descricao,
            "inputSchema": {"type": "object", "properties": props, "required": req, "additionalProperties": False},
            "securitySchemes": [{"type": "oauth2", "scopes": [ESCOPO_OP[op]]}],
            "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": True,
                            "openWorldHint": False}}


def _normalizar_lote(env, linhas, *, travar=False):
    if len(linhas) < 1 or len(linhas) > MAX_ROWS:
        raise ValueError("Informe de 1 a 25 produtos por proposta.")
    vistos = set()
    saida = []
    for indice, dados in enumerate(linhas, 2):
        try:
            if not isinstance(dados, dict) or set(dados) - CAMPOS_CSV:
                raise ValueError("Coluna de produto nao suportada.")
            vals = K._validar(env, "create", dados)
            sku = vals["sku"].casefold()
            if sku in vistos:
                raise ValueError("SKU duplicado no lote.")
        except (ValueError, TypeError) as exc:
            raise ValueError(f"Linha {indice}: {exc}") from exc
        vistos.add(sku)
        saida.append(vals)
    if travar:
        for sku in sorted(vistos):
            env.conn.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                (f"mcp-import-csv:{env.company_id}:{sku}",),
            )
    for indice, vals in enumerate(saida, 2):
        if env.conn.execute(
            "SELECT 1 FROM core_produto WHERE company_id=%s AND lower(sku)=lower(%s) LIMIT 1",
            (env.company_id, vals["sku"]),
        ).fetchone():
            raise ValueError(f"Linha {indice}: SKU ja cadastrado nesta empresa.")
    return saida


def _csv(env, args):
    if not isinstance(args, dict) or set(args) - {"csv", "delimitador"}:
        raise ValueError("Informe CSV de produtos e, opcionalmente, o delimitador.")
    texto, separador = args.get("csv"), args.get("delimitador", ";")
    if not isinstance(texto, str) or not texto or separador not in (",", ";"):
        raise ValueError("CSV ou delimitador invalido.")
    try:
        if len(texto.encode("utf-8")) > MAX_BYTES:
            raise ValueError("Limite: 16 KiB por proposta.")
        leitor = csv.reader(io.StringIO(texto.removeprefix("\ufeff"), newline=""), delimiter=separador, strict=True)
        cols = [c.strip().lower() for c in next(leitor, [])]
        if len(cols) != len(set(cols)) or set(cols) - CAMPOS_CSV or not {"sku", "nome"} <= set(cols):
            raise ValueError("O CSV exige sku e nome, sem cabecalho repetido ou campo nao suportado.")
        linhas = []
        for num, row in enumerate(leitor, 2):
            if len(row) != len(cols):
                raise ValueError(f"Linha {num}: numero de colunas invalido.")
            if num > 1 + MAX_ROWS:
                raise ValueError("Limite: 25 linhas de produto por proposta.")
            vals = dict(zip(cols, row, strict=True))
            linhas.append({k: v for k, v in vals.items() if v.strip() or k in {"sku", "nome"}})
    except (csv.Error, UnicodeError) as exc:
        raise ValueError("CSV invalido.") from exc
    return {"produtos": _normalizar_lote(env, linhas)}


def _publicacao(env, args, *, travar=False):
    if not isinstance(args, dict) or set(args) != {"sku", "site_id"}:
        raise ValueError("Informe SKU e identificador do site.")
    if not isinstance(args["site_id"], str) or len(args["site_id"]) != 36:
        raise ValueError("Identificador do site invalido.")
    sid = UUID(args["site_id"])
    produto = K._produto(env, args["sku"])
    site = env[SITE].search(_and(company_id=env.company_id, id=sid, no_ar=True), limit=1)
    if not site:
        raise ValueError("Site no ar nao encontrado nesta empresa.")
    if travar:
        if not env.conn.execute("SELECT id FROM site_site WHERE company_id=%s AND id=%s AND no_ar FOR SHARE",
                                (env.company_id, sid)).fetchone():
            raise ValueError("O site mudou.")
        env.conn.execute("SELECT id FROM core_produto WHERE company_id=%s AND id=%s FOR SHARE",
                         (env.company_id, produto.id)).fetchone()
    linha = env.conn.execute(
        """SELECT p.nome,p.sku,p.version,p.preco_base,l.id,
                  to_jsonb(l)::text rascunho,l.descricao,l.categoria_id,l.imagem_id
             FROM core_produto p JOIN ecommerce_publicacao l
               ON p.company_id=l.company_id AND p.id=l.produto_id
            WHERE p.company_id=%s AND p.id=%s AND l.site_id=%s
              AND p.deleted_at IS NULL AND p.ativo AND p.preco_base>0 AND NOT l.publicado"""
        + (" FOR UPDATE OF l" if travar else ""),
        (env.company_id, produto.id, sid),
    ).fetchone()
    if not linha:
        raise ValueError("Exige produto ativo com preco e rascunho ainda nao publicado no site.")
    nome, sku, versao, preco, rid, snapshot, desc, cat, imagem = linha
    return {"site_id": str(sid), "site": site.nome, "subdominio": site.subdominio, "sku": sku,
            "nome": nome, "preco": str(preco), "versao": versao, "produto_id": str(produto.id),
            "rascunho_id": str(rid), "versao_rascunho": hashlib.sha256(snapshot.encode()).hexdigest(), "descricao": desc,
            "categoria_id": str(cat) if cat else None, "imagem_id": str(imagem) if imagem else None}


def _resultado(id_, op, dados):
    return {"id": str(id_), "estado": "pendente", "tipo": op, "previa": dados,
            "revisar": f"https://app.mooduo.com.br{CAMINHO}/{id_}"}


def propor(env, conexao, op, args):
    chave = _chave(env, conexao, bloquear=True)
    if not chave or chave[0] != env.user_id or op not in chave[1] or op not in operacoes_geradas(env):
        raise AccessError("Conexao sem autorizacao para esta proposta.")
    dados = _csv(env, args) if op == IMPORTAR else _publicacao(env, args)
    assinatura = hashlib.sha256(json.dumps(dados, sort_keys=True).encode()).hexdigest()
    params = (env.company_id, conexao, op, assinatura)
    conn = env.conn
    anterior = conn.execute(
        """SELECT id FROM mcp_lote_proposta WHERE company_id=%s AND conexao_id=%s
            AND tipo=%s AND assinatura=%s AND estado='pendente' AND expira_em>now() LIMIT 1""",
        params,
    ).fetchone()
    if anterior:
        return _resultado(anterior[0], op, dados)
    conn.execute("DELETE FROM mcp_lote_proposta WHERE company_id=%s AND conexao_id=%s"
                 " AND estado='pendente' AND expira_em<now()-interval '1 day'", params[:2])
    if conn.execute(
        """SELECT count(*) FROM mcp_lote_proposta WHERE company_id=%s AND conexao_id=%s
            AND estado='pendente' AND expira_em>now()""", params[:2]
    ).fetchone()[0] >= 5:
        raise ValueError("Limite de 5 propostas adicionais simultaneas por conexao.")
    id_ = uuid4()
    conn.execute(
        """INSERT INTO mcp_lote_proposta(id,company_id,conexao_id,tipo,assinatura,dados)
            VALUES (%s,%s,%s,%s,%s,%s)""", (id_, *params, Jsonb(dados))
    )
    return _resultado(id_, op, dados)


def obter(env, id_, *, travar=False):
    linha = env.conn.execute(
        """SELECT conexao_id,tipo,dados,estado,expira_em>now() FROM mcp_lote_proposta
            WHERE company_id=%s AND id=%s""" + (" FOR UPDATE" if travar else ""),
        (env.company_id, id_),
    ).fetchone()
    # A prévia de CSV antiga pode conter campos não revisados.
    if linha and linha[1] == IMPORTAR and O.modo_lab(env.conn):
        return None
    return linha


def decidir(env, id_, aprovar):
    inicial = obter(env, id_)
    if not inicial:
        raise LookupError()
    dono = _chave(env, inicial[0], bloquear=True) if aprovar else None
    proposta = obter(env, id_, travar=True)
    if not proposta or proposta[3] != "pendente" or not proposta[4]:
        raise ValueError("Proposta vencida ou decidida.")
    op, dados = proposta[1:3]
    if aprovar:
        if not dono or op not in dono[1] or not C.habilitado(env) or op not in operacoes_geradas(env):
            raise AccessError("A proposta nao esta mais autorizada.")
        modulo = "mooduo_catalogo" if op == IMPORTAR else LOJA
        if not env.conn.execute(
            """SELECT 1 FROM mcp_modulo_ferramentas
                WHERE company_id=%s AND modulo=%s AND modo='todas' FOR SHARE""",
            (env.company_id, modulo),
        ).fetchone():
            raise AccessError("O modulo nao habilita mais esta proposta.")
        executor = Environment(env.conn, user_id=dono[0], company_id=env.company_id,
                               company_ids=[env.company_id], node_id=env.node_id, node_tag=env.node_tag)
        executor.apply_db_context()
        try:
            if op not in operacoes_geradas(executor):
                raise AccessError("O responsavel perdeu acesso ao cadastro.")
            if op == IMPORTAR:
                for linha in _normalizar_lote(executor, dados["produtos"], travar=True):
                    executor[K.MODELO].create({**linha, "company_id": env.company_id, "ativo": False})
            elif op == PUBLICAR:
                atual = _publicacao(executor, {k: dados[k] for k in ("sku", "site_id")}, travar=True)
                if atual != dados:
                    raise ValueError("O site ou produto mudou. Gere outra proposta.")
                from ..mooduo_ecommerce import servico
                site = executor[SITE].browse(UUID(atual["site_id"]))
                servico.publicar_produto(
                    executor, site, UUID(atual["produto_id"]), ativo=True,
                    categoria=UUID(atual["categoria_id"]) if atual["categoria_id"] else None,
                    descricao=atual["descricao"] or "",
                    imagem_id=UUID(atual["imagem_id"]) if atual["imagem_id"] else None,
                )
            else:
                raise ValueError("Tipo de proposta desconhecido.")
        finally:
            env.apply_db_context()
    estado = "aprovada" if aprovar else "rejeitada"
    env.conn.execute(
        """UPDATE mcp_lote_proposta SET estado=%s, decidida_em=now(), decidida_por=%s
            WHERE company_id=%s AND id=%s""", (estado, env.user_id, env.company_id, id_)
    )
