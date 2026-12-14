"""Edição em massa de classificações: prévia sem escrita, confirmação de seleção exata."""
from __future__ import annotations

import threading
import time
import uuid

from fastapi import Request
from fastapi.responses import JSONResponse
from psycopg import sql

from ..orm import Filter, fields as F, registry
from ..orm.safe_api import parse_domain
from .renderer import eval_attr, nested_fields

MAX_REGISTROS = 5000
MAX_TOKENS = 64
TTL = 180
_NOMES = {"marca", "linha", "categoria", "fabricante", "marcador", "marcadores", "tag", "tags",
          "etiqueta", "etiquetas", "etiqueta_gerencial"}
_RELACOES = {"catalogo.marca", "catalogo.linha", "catalogo.categoria", "catalogo.fabricante",
             "etiqueta.gerencial", "clientes.etiqueta"}
_pending = {}
_lock = threading.Lock()


def _campos(env, model, root):
    if root is None or not env.acesso.pode(model, "write"):
        return {}
    internos = nested_fields(root)
    out = {}
    for el in root.iter("field"):
        nome = el.get("name") or ""
        fld = registry.get(model)._fields.get(nome)
        chave = nome.lower().removeprefix("x_studio_").removeprefix("x_").removesuffix("_ids").removesuffix("_id")
        if (chave not in _NOMES or el in internos or el.get("readonly") in ("1", "True")
                or el.get("invisible") in ("1", "True") or el.get("domain") not in (None, "", "[]")
                or not isinstance(fld, (F.Many2one, F.Many2many, F.Selection))
                or fld.readonly or fld.compute or fld.related or fld.generated):
            continue
        comodel = getattr(fld, "comodel", None)
        if comodel and (not (comodel in _RELACOES or (model.startswith("x_") and comodel.startswith("x_")))
                        or comodel not in env or not env.acesso.pode(comodel, "read")):
            continue
        out[nome] = (fld, el)
    return out


def campos_lista(env, model):
    from .records import _visao

    raiz, _, _ = _visao(env, model, "form")
    return {nome: {"label": el.get("string") or fld.string, "kind": fld.ttype,
                   "comodel": getattr(fld, "comodel", ""), "opcoes": getattr(fld, "selection", ()),
                   "required": fld.required}
            for nome, (fld, el) in _campos(env, model, raiz).items()}


def _uuid_list(raw, limite):
    if not isinstance(raw, list) or len(raw) > limite:
        raise ValueError(f"Selecione até {limite} registros.")
    try:
        return list(dict.fromkeys(uuid.UUID(x) for x in raw))
    except (ValueError, AttributeError, TypeError):
        raise ValueError("A seleção contém um identificador inválido.") from None


def _valor(env, fld, raw, *, limpar):
    nome = fld.string or fld.name
    if limpar:
        if raw not in ("", None, []) or fld.required:
            raise ValueError(f"Não é possível limpar {nome}.")
        return ([] if isinstance(fld, F.Many2many) else None), "Sem valor"
    if isinstance(fld, F.Selection):
        if not isinstance(raw, str) or raw not in dict(fld.selection):
            raise ValueError(f"Escolha uma opção válida para {nome}.")
        return raw, str(dict(fld.selection)[raw])
    ids = _uuid_list(raw if isinstance(fld, F.Many2many) else [raw], 50)
    if not ids:
        raise ValueError(f"Escolha um valor para {nome} ou use Limpar campo.")
    co = env[fld.comodel]
    dom = Filter.in_("id", ids)
    if getattr(fld, "domain", None):
        dom = Filter.and_(dom, parse_domain(fld.domain, env, type(co)))
    refs = co.search(dom, limit=len(ids))
    if len(refs) != len(ids):
        raise ValueError("Um dos valores relacionados já não está disponível.")
    labels = ", ".join(str(r.display_name) for r in refs)
    return ids if isinstance(fld, F.Many2many) else ids[0], labels


def _registros(request, env, model, body):
    from .records import consulta_da_lista

    q = request.query_params.get("q", "")
    f = request.query_params.getlist("f")
    dom, _ = consulta_da_lista(request, env, model, q, f)
    if body.get("scope") == "all":
        esperados = body.get("count")
        if type(esperados) is not int or not 1 <= esperados <= MAX_REGISTROS:
            raise ValueError(f"A busca precisa ter entre 1 e {MAX_REGISTROS} resultados. Refine os filtros.")
        recs = env[model].search(dom, limit=MAX_REGISTROS + 1)
        if len(recs) != esperados:
            raise ValueError("A quantidade de resultados mudou. Atualize a lista e selecione novamente.")
        return recs
    if body.get("scope") != "selected":
        raise ValueError("Escolha o alcance da alteração.")
    ids = _uuid_list(body.get("ids"), MAX_REGISTROS)
    if not ids:
        raise ValueError("Marque pelo menos um registro.")
    recs = env[model].search(Filter.and_(dom, Filter.in_("id", ids)), limit=len(ids))
    if len(recs) != len(ids):
        raise ValueError("Há registros fora da busca ou sem acesso. Atualize a lista.")
    return recs


def _validar(env, request, model, recs, nome, limpar):
    from .records import _pessoa_tela, _visao

    por_forma = {}
    if not len(recs):
        raise ValueError("Nenhum registro disponível.")
    for rec in recs:
        row = rec._records[0]
        if "company_id" in row and (env.company_id is None or row["company_id"] != env.company_id):
            raise ValueError("Selecione somente registros da empresa ativa. Registros compartilhados ficam fora do lote.")
        xml_id, _, _ = _pessoa_tela(request, model, rec)
        if xml_id not in por_forma:
            raiz, _, _ = _visao(env, model, "form", xml_id=xml_id)
            por_forma[xml_id] = _campos(env, model, raiz)
        campo = por_forma[xml_id].get(nome)
        if campo is None:
            raise ValueError("Este campo não está disponível para edição em massa.")
        fld, el = campo
        if (eval_attr(el, "invisible", row) or eval_attr(el, "readonly", row)
                or (limpar and (fld.required or eval_attr(el, "required", row)))):
            raise ValueError("O campo não pode receber essa alteração em todos os registros marcados.")
    if isinstance(campo[0], F.Many2many):
        fld = campo[0]
        stmt = sql.SQL("SELECT {col}, count(*) FROM {tab} WHERE {col} = ANY(%s) GROUP BY {col}").format(
            col=sql.Identifier(fld.column1), tab=sql.Identifier(fld.relation))
        totais = dict(env.conn.execute(stmt, (list(recs.ids),)).fetchall())
        if any(totais.get(r.id, 0) != len(r._records[0].get(nome) or []) for r in recs):
            raise ValueError("Existem vínculos que você não pode consultar. A alteração em massa não foi aplicada.")
    return campo


def _owner(ctx, model):
    return (str(ctx["user"]["id"]), str(ctx["company_id"]), model)


def _prune(now):
    for k, v in list(_pending.items()):
        if now - v["quando"] > TTL:
            _pending.pop(k, None)


def _put(owner, dados):
    now = time.monotonic()
    op = uuid.uuid4().hex
    with _lock:
        _prune(now)
        if len(_pending) >= MAX_TOKENS:
            raise ValueError("Há muitas alterações aguardando confirmação. Tente novamente em instantes.")
        _pending[op] = {**dados, "owner": owner, "quando": now}
    return op


def _take(owner, op):
    with _lock:
        _prune(time.monotonic())
        p = _pending.get(op)
        if p is None or p["owner"] != owner:
            raise ValueError("A confirmação expirou. Revise a seleção novamente.")
        return _pending.pop(op)


async def editar(request: Request, model: str):
    from .app import env_of, friendly_error, load_context
    from .records import _admin_block, _same, config_for

    ctx = load_context(request)
    cfg = config_for(model)
    if (bloqueio := _admin_block(request, ctx, cfg)) is not None:
        return bloqueio
    try:
        body = await request.json()
        if not isinstance(body, dict):
            raise ValueError("Informe os dados da edição.")
        owner = _owner(ctx, model)
        with env_of(ctx) as env:
            if body.get("action") == "preview":
                nome = body.get("field")
                if not isinstance(nome, str):
                    raise ValueError("Escolha o campo a alterar.")
                limpar = body.get("clear") is True
                recs = _registros(request, env, model, body)
                fld, el = _validar(env, request, model, recs, nome, limpar)
                valor, rotulo = _valor(env, fld, body.get("value"), limpar=limpar)
                op = _put(owner, {"ids": tuple(recs.ids), "campo": nome, "raw": body.get("value"),
                                  "valor": valor, "limpar": limpar, "scope": body["scope"],
                                  "anteriores": {r.id: r._records[0].get(nome) for r in recs}})
                return JSONResponse({"ok": True, "token": op, "count": len(recs), "field": el.get("string") or fld.string,
                                     "value": rotulo, "replace_tags": isinstance(fld, F.Many2many), "scope": body["scope"]})
            if body.get("action") != "apply" or not isinstance(body.get("token"), str):
                raise ValueError("Revise e confirme a edição antes de aplicar.")
            p = _take(owner, body["token"])
            nome = p["campo"]
            recs = env[model].browse(p["ids"])
            if len(recs) != len(p["ids"]):
                raise ValueError("Um dos registros saiu da seleção disponível. Revise a lista.")
            # Trava os IDs já autorizados em ordem estável e relê os valores para não sobrescrever uma edição simultânea.
            tpl = sql.SQL("SELECT id FROM {} WHERE id = ANY(%s) ORDER BY id FOR UPDATE")
            bloqueados = env.conn.execute(tpl.format(sql.Identifier(type(recs)._table)), (list(recs.ids),)).fetchall()
            if len(bloqueados) != len(p["ids"]):
                raise ValueError("Um dos registros saiu da seleção disponível. Revise a lista.")
            recs = env[model].browse(p["ids"])
            if len(recs) != len(p["ids"]):
                raise ValueError("Um dos registros saiu da seleção disponível. Revise a lista.")
            fld, _ = _validar(env, request, model, recs, nome, p["limpar"])
            valor, _ = _valor(env, fld, p["raw"], limpar=p["limpar"])
            if not _same(valor, p["valor"]) or any(
                not _same(r._records[0].get(nome), p["anteriores"][r.id]) for r in recs
            ):
                raise ValueError("Registros ou valores mudaram após a prévia. Revise a seleção.")
            total = 0
            for rec in recs:
                if _same(rec._records[0].get(nome), valor):
                    continue
                vals = {nome: valor}
                if cfg.get("clean"):
                    vals = cfg["clean"](env, vals, rec)
                rec.write(vals)
                total += 1
        return JSONResponse({"ok": True, "changed": total, "count": len(recs)})
    except Exception as exc:  # noqa: BLE001 — qualquer falha reverte a transação inteira
        return JSONResponse({"ok": False, "error": friendly_error(exc)}, status_code=422)
