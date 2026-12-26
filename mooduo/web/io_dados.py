"""Importar e exportar qualquer cadastro que tem lista.

A exportação abre a mesma ideia da Odoo: campos à esquerda, campos escolhidos
à direita, XLSX ou CSV, e a opção de gerar um arquivo que a importação consegue
atualizar (a coluna ``id`` é a do próprio registro; um vínculo sai pelo nome). A importação lê CSV ou XLSX,
liga cada coluna a um campo e cria ou atualiza linha a linha.
"""

from __future__ import annotations

import datetime as dt
import json
import re
import threading
import time
import unicodedata
import uuid
from decimal import Decimal, InvalidOperation

from fastapi import Request
from fastapi.responses import RedirectResponse, Response
from markupsafe import Markup
from psycopg.types.json import Jsonb

from ..orm import AccessError, fields as F
from ..orm import registry
from ..orm.domain import Filter
from ..orm.operacoes import modo_lab
from . import custo_exportacao_lab as CUSTO_EXPORT
from .planilha import escrever_csv, escrever_xlsx, ler_planilha

LIMITE_EXPORTAR = 20_000
LIMITE_IMPORTAR = 5_000
MAX_BYTES = 8 * 1024 * 1024
MAX_CAMPOS = 100
_CAMINHO = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(/[A-Za-z_][A-Za-z0-9_]*)?")

# Colunas de sincronização: não ajudam quem está montando uma planilha.
_OCULTOS = {"origin_node_id", "version", "cloud_version", "hlc", "sync_status", "cloud_synced_at", "deleted_at"}

_DDL = """
CREATE TABLE IF NOT EXISTS io_modelo_exportacao (
  id uuid PRIMARY KEY,
  user_id uuid NOT NULL,
  model text NOT NULL,
  nome text NOT NULL,
  campos jsonb NOT NULL,
  compativel boolean NOT NULL DEFAULT false,
  formato text NOT NULL DEFAULT 'xlsx',
  UNIQUE (user_id, model, nome)
)
"""

_uploads: dict[str, dict] = {}
_lock = threading.Lock()


# --------------------------------------------------------------------------- campos
def _sensivel(nome: str) -> bool:
    n = (nome or "").lower()
    return "senha" in n or "password" in n or n.endswith("_hash") or n in {"certificado", "chave", "chave_privada", "segredo"}


def _exportavel(fld: F.Field) -> bool:
    if fld.name in _OCULTOS or _sensivel(fld.name):
        return False
    if isinstance(fld, (F.Binary, F.Html, F.Json, F.One2many)):
        return False
    if isinstance(fld, F.Many2many):
        return True
    return bool(fld.column)


def _filho_simples(fld: F.Field) -> bool:
    """Subcampo de um many2one: valor simples, sem abrir outra relação."""
    return _exportavel(fld) and not isinstance(fld, (F.Many2one, F.Many2many, F.UUID)) and fld.name != "id"


def _importavel(fld: F.Field) -> bool:
    if fld.name == "id" or fld.name in _OCULTOS or _sensivel(fld.name):
        return False
    if fld.readonly or fld.generated:
        return False
    if isinstance(fld, (F.Binary, F.Html, F.Json, F.One2many, F.UUID)):
        return False
    if isinstance(fld, F.Many2many):
        return True
    return bool(fld.column)


def arvore(cls, ocultar=frozenset(), *, env=None) -> list[dict]:
    """Campos que a janela de exportação mostra, com um nível dentro de cada many2one."""
    itens = []
    lab = env is not None and modo_lab(env.conn)
    for nome, fld in cls._fields.items():
        if nome in ocultar or not _exportavel(fld) or (lab and not CUSTO_EXPORT.caminho_permitido(env, cls, nome)):
            continue
        no = {"path": nome, "label": fld.string or nome, "rotulo": fld.string or nome, "tecnico": nome, "children": []}
        if isinstance(fld, F.Many2one) and fld.comodel in registry:
            outro = registry.get(fld.comodel)
            filhos = []
            for sn, sf in outro._fields.items():
                if not _filho_simples(sf) or (nome in ("parceiro_id", "cliente_id") and sn in ocultar):
                    continue
                caminho = f"{nome}/{sn}"
                if lab and not CUSTO_EXPORT.caminho_permitido(env, cls, caminho):
                    continue
                filhos.append({"path": caminho, "label": sf.string or sn, "tecnico": caminho,
                               "rotulo": f"{no['label']} / {sf.string or sn}", "children": []})
            no["children"] = sorted(filhos, key=lambda c: c["label"].casefold())
        itens.append(no)
    itens.sort(key=lambda c: (c["path"] != "id", c["label"].casefold()))
    return itens


def indice(cls, *, env=None) -> dict[str, dict]:
    out = {}
    for no in arvore(cls, env=env):
        out[no["path"]] = no
        for filho in no["children"]:
            out[filho["path"]] = filho
    return out


def campos_importaveis(cls) -> list[dict]:
    itens = [{"name": "id", "label": "ID (atualizar o registro)"}]
    resto = [{"name": n, "label": f.string or n} for n, f in cls._fields.items() if _importavel(f)]
    resto.sort(key=lambda c: c["label"].casefold())
    return itens + resto


def padrao_da_lista(cls, root, *, env=None) -> list[str]:
    """As colunas da lista já vêm marcadas na exportação."""
    idx = indice(cls, env=env)
    out = []
    if root is not None:
        for el in root:
            if el.tag != "field" or (el.get("invisible") or "") in ("1", "True", "true"):
                continue
            nome = el.get("name") or ""
            if nome in idx and nome not in out:
                out.append(nome)
    if not out:
        rec = getattr(cls, "_rec_name", None)
        if rec in idx:
            out.append(rec)
    return out


def pacote_lista(env, model: str, list_root, user_id) -> dict:
    from . import busca_avancada as _busca
    from ..views import ramo_do_env

    cls = registry.get(model)
    ocultar = _busca.campos_fora_do_ramo(model, ramo_do_env(env))      # salão: sem placa, série, equipamento, pet…
    dados = {"campos": arvore(cls, ocultar, env=env), "padrao": padrao_da_lista(cls, list_root, env=env),
             "modelos": listar_modelos(env.conn, user_id, model, env=env), "salvar": ""}
    from .records import config_for

    dados["salvar"] = config_for(model)["base"] + "/modelo"
    bruto = json.dumps(dados, ensure_ascii=False).replace("<", "\\u003c")
    return {"json": Markup(bruto), "modelos": dados["modelos"],
            "somente_exportar": model == "core.produto" and modo_lab(env.conn)}


# --------------------------------------------------------------------------- modelos salvos
def _garantir_tabela(conn) -> None:
    conn.execute(_DDL)


def listar_modelos(conn, user_id, model: str, *, env=None) -> list[dict]:
    _garantir_tabela(conn)
    rows = conn.execute(
        """SELECT id, nome, campos, compativel, formato FROM io_modelo_exportacao
            WHERE user_id = %s AND model = %s ORDER BY nome""",
        (user_id, model),
    ).fetchall()
    if env is not None and modo_lab(conn):
        idx = indice(registry.get(model), env=env)
        # O nome de um modelo contendo campos proibidos também não é exibido.
        rows = [r for r in rows if isinstance(r[2], list) and r[2]
                and all(isinstance(p, str) and p in idx for p in r[2])]
    return [{"id": str(r[0]), "nome": r[1], "campos": list(r[2] or []), "compativel": bool(r[3]), "formato": r[4]}
            for r in rows]


async def gravar_modelo(request: Request, model: str):
    from .app import load_context
    from .records import _admin_block, config_for

    ctx = load_context(request)
    cfg = config_for(model)
    blocked = _checar(model, request, ctx, cfg)
    if blocked:
        return blocked
    if (r := _admin_block(request, ctx, cfg)) is not None:
        return r
    try:
        body = await request.json()
    except Exception:  # noqa: BLE001
        body = {}
    return _salvar_sync(request, ctx, model, cfg, body if isinstance(body, dict) else {})


def _salvar_sync(request, ctx, model, cfg, body: dict):
    from fastapi.responses import JSONResponse

    from .app import env_of

    del request, cfg
    cls = registry.get(model)
    try:
        with env_of(ctx) as env:
            lab = modo_lab(env.conn)
            idx = indice(cls, env=env)
            if lab:
                env[model].search_count(Filter.eq("id", uuid.UUID(int=0)))
            _garantir_tabela(env.conn)
            apagar = str((body or {}).get("apagar") or "")
            if apagar:
                uid = _uuid(apagar)
                if not uid:
                    raise ValueError("Modelo não encontrado.")
                env.conn.execute(
                    "DELETE FROM io_modelo_exportacao WHERE id = %s AND user_id = %s AND model = %s",
                    (uid, ctx["user"]["id"], model),
                )
                return JSONResponse({"ok": True})
            nome = str((body or {}).get("nome") or "").strip().replace("\n", " ")
            if not nome or len(nome) > 80:
                raise ValueError("Dê um nome ao modelo, com até 80 caracteres.")
            pedidos = (body or {}).get("campos") or []
            campos = (CUSTO_EXPORT.validar_caminhos(pedidos, idx, MAX_CAMPOS) if lab
                      else [c for c in pedidos if c in idx])
            if not campos:
                raise ValueError("Escolha ao menos um campo antes de salvar o modelo.")
            if len(campos) > MAX_CAMPOS:
                raise ValueError(f"Escolha no máximo {MAX_CAMPOS} campos.")
            existente = None
            if lab:
                existente = env.conn.execute(
                    "SELECT campos FROM io_modelo_exportacao WHERE user_id=%s AND model=%s AND nome=%s FOR UPDATE",
                    (ctx["user"]["id"], model, nome),
                ).fetchone()
                if existente:
                    CUSTO_EXPORT.validar_caminhos(existente[0], idx, MAX_CAMPOS)
            formato = (body or {}).get("formato") if (body or {}).get("formato") in ("csv", "xlsx") else "xlsx"
            compativel = bool((body or {}).get("compativel"))
            row = env.conn.execute(
                """INSERT INTO io_modelo_exportacao (id, user_id, model, nome, campos, compativel, formato)
                   VALUES (%s, %s, %s, %s, %s, %s, %s)
                   ON CONFLICT (user_id, model, nome) DO UPDATE
                   SET campos = EXCLUDED.campos, compativel = EXCLUDED.compativel, formato = EXCLUDED.formato
                   WHERE NOT %s OR io_modelo_exportacao.campos = %s
                   RETURNING id""",
                (uuid.uuid4(), ctx["user"]["id"], model, nome, Jsonb(campos), compativel, formato,
                 lab, Jsonb(existente[0]) if existente else None),
            ).fetchone()
            if row is None:
                raise AccessError("O modelo mudou. Atualize a lista antes de salvar.")
    except AccessError as exc:
        return JSONResponse({"erro": str(exc)}, status_code=403)
    except ValueError as exc:
        return JSONResponse({"erro": str(exc)}, status_code=422)
    return JSONResponse({"id": str(row[0]), "nome": nome, "campos": campos, "compativel": compativel, "formato": formato})


# --------------------------------------------------------------------------- exportar
async def baixar_exportacao(request: Request, model: str):
    from .app import env_of, friendly_error, load_context, toast
    from .records import _admin_block, config_for

    ctx = load_context(request)
    cfg = config_for(model)
    blocked = _checar(model, request, ctx, cfg)
    if blocked:
        return blocked
    if (r := _admin_block(request, ctx, cfg)) is not None:
        return r
    form = await request.form()
    formato = form.get("formato") if form.get("formato") in ("csv", "xlsx") else "xlsx"
    compativel = form.get("compativel") in ("1", "on", "true")
    q = request.query_params.get("q") or ""
    filtros = list(request.query_params.getlist("f"))
    lab = False
    try:
        with env_of(ctx) as env:
            lab = modo_lab(env.conn)
            if cfg.get("antes_lista"):
                cfg["antes_lista"](env)
            cls = registry.get(model)
            paths = (CUSTO_EXPORT.validar_caminhos(form.getlist("campos"), indice(cls, env=env), MAX_CAMPOS)
                     if lab else _paths(form.getlist("campos"), cls))
            if not paths:
                raise ValueError("Escolha ao menos um campo para exportar.")
            recs = _registros(request, env, model, q, filtros, form.getlist("ids"), paths=paths, lab=lab)
            cab, linhas = montar_planilha(env, cls, recs, paths, compativel)
    except Exception as exc:  # noqa: BLE001
        if lab:
            from fastapi.responses import JSONResponse
            status = 403 if isinstance(exc, AccessError) else 422
            return JSONResponse({"erro": "Exportação não autorizada ou seleção inválida."}, status_code=status,
                                headers={"Cache-Control": "private, no-store"})
        toast(request, "error", friendly_error(exc))
        return RedirectResponse(cfg["base"], status_code=303)
    conteudo = escrever_csv(cab, linhas) if formato == "csv" else escrever_xlsx(cab, linhas)
    nome = _nome_arquivo(cfg["title"], formato)
    tipo = "text/csv; charset=utf-8" if formato == "csv" else (
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    return Response(conteudo, media_type=tipo, headers={
        "Content-Disposition": f"attachment; filename=\"{nome}\"",
        "Cache-Control": "no-store",
        "X-Content-Type-Options": "nosniff",
    })


def _paths(pedidos, cls) -> list[str]:
    idx = indice(cls)
    out = []
    for p in pedidos:
        if isinstance(p, str) and _CAMINHO.fullmatch(p) and p in idx and p not in out:
            out.append(p)
        if len(out) >= MAX_CAMPOS:
            break
    return out


def _registros(request, env, model, q, filtros, ids, *, paths=(), lab=False):
    from .records import consulta_da_lista

    brutos = []
    for i in ids:
        u = _uuid(str(i))
        if lab and not u:
            raise ValueError("Seleção inválida.")
        if u and u not in brutos:
            brutos.append(u)
    if brutos:
        if lab:
            if len(brutos) > LIMITE_EXPORTAR:
                raise ValueError("Seleção excede o limite de exportação.")
            dom, _spec = consulta_da_lista(request, env, model, q, filtros)
            dom = CUSTO_EXPORT.escopar_dom(env, registry.get(model), dom, paths)
            recs = env[model].search(Filter.and_(dom, Filter.in_("id", brutos)), limit=LIMITE_EXPORTAR)
        else:
            recs = env[model].browse(brutos)
        if len(recs) != len(brutos):
            raise AccessError("registro inacessível")
        if len(recs) > LIMITE_EXPORTAR:
            raise ValueError(f"Selecione no máximo {LIMITE_EXPORTAR} registros.")
        return recs
    dom, _spec = consulta_da_lista(request, env, model, q, filtros)
    if lab:
        dom = CUSTO_EXPORT.escopar_dom(env, registry.get(model), dom, paths)
    total = env[model].search_count(dom)
    if total > LIMITE_EXPORTAR:
        raise ValueError(
            f"A busca tem {total} registros. Filtre a lista ou selecione até {LIMITE_EXPORTAR} para exportar.")
    return env[model].search(dom, limit=LIMITE_EXPORTAR)


def montar_planilha(env, cls, recs, paths: list[str], compativel: bool):
    lab = modo_lab(env.conn)
    idx = indice(cls, env=env)
    if lab:
        paths = CUSTO_EXPORT.validar_caminhos(paths, idx, MAX_CAMPOS)
    if compativel and "id" not in paths and "id" in idx:
        paths = ["id", *paths]
    cabecalhos = []
    usados = set()
    for p in paths:
        h = _cabecalho_coluna(p, idx[p], compativel)
        if h in usados:
            h = f"{h} ({p})"
        usados.add(h)
        cabecalhos.append(h)
    linhas_rec = (CUSTO_EXPORT.linhas_produto(env, cls, recs, paths)
                  if lab and cls._name == "core.produto" else [r._records[0] for r in recs])
    nomes, dados = _precarregar(env, cls, linhas_rec, paths)
    linhas = [[_celula(cls, row, p, compativel, nomes, dados) for p in paths] for row in linhas_rec]
    return cabecalhos, linhas


def _cabecalho_coluna(path: str, no: dict, compativel: bool) -> str:
    if path == "id":
        return "id" if compativel else "ID"
    if compativel:
        return path
    return no["rotulo"]


def _precarregar(env, cls, rows, paths):
    want: dict[str, set] = {}
    for row in rows:
        for path in paths:
            nome = path.split("/")[0]
            fld = cls._fields.get(nome)
            if isinstance(fld, F.Many2one) and row.get(nome):
                want.setdefault(fld.comodel, set()).add(row[nome])
            elif isinstance(fld, F.Many2many):
                for i in row.get(nome) or []:
                    want.setdefault(fld.comodel, set()).add(i)
    nomes, dados = {}, {}
    lab = modo_lab(env.conn)
    for comodel, ids in want.items():
        if not ids:
            continue
        for rec in env[comodel].browse(list(ids)):
            nomes[(comodel, rec.id)] = rec.display_name or ""
            dados[(comodel, rec.id)] = (rec.read()[0] if lab and comodel == "core.produto" else rec._records[0])
    return nomes, dados


def _celula(cls, row: dict, path: str, compativel: bool, nomes: dict, dados: dict) -> str:
    if path == "id":
        return "" if row.get("id") is None else str(row["id"])
    nome, _, sub = path.partition("/")
    fld = cls._fields[nome]
    if isinstance(fld, F.Many2one):
        rid = row.get(nome)
        if not rid:
            return ""
        if sub:
            outro = dados.get((fld.comodel, rid))
            if not outro:
                return ""
            return _formatar(registry.get(fld.comodel)._fields[sub], outro.get(sub), compativel)
        return nomes.get((fld.comodel, rid), "")
    if isinstance(fld, F.Many2many):
        ids = list(row.get(nome) or [])
        return " | ".join(nomes.get((fld.comodel, i), "") for i in ids if nomes.get((fld.comodel, i), "") != "")
    return _formatar(fld, row.get(nome), compativel)


def _formatar(fld: F.Field, value, compativel: bool) -> str:
    if value is None or value == "":
        return ""
    if isinstance(fld, F.Boolean):
        if compativel:
            return "1" if value else "0"
        return "Sim" if value else "Não"
    if isinstance(fld, F.Selection):
        if compativel or value in (None, ""):
            return "" if value in (None, "") else str(value)
        return dict(fld.selection).get(value, str(value))
    if isinstance(fld, F.Datetime):
        if not isinstance(value, dt.datetime):
            return str(value)
        if compativel:
            return value.isoformat()
        from .app import fmt_dt
        return fmt_dt(value)
    if isinstance(fld, F.Date):
        if isinstance(value, dt.datetime):
            value = value.date()
        if isinstance(value, dt.date):
            return value.isoformat() if compativel else value.strftime("%d/%m/%Y")
        return str(value)
    if isinstance(fld, F.Integer) and not isinstance(fld, F.Boolean):
        return str(int(value))
    if isinstance(fld, (F.Float, F.Numeric, F.Monetary)):
        try:
            d = Decimal(str(value))
        except (InvalidOperation, ValueError):
            return str(value)
        if isinstance(fld, F.Monetary):
            d = d.quantize(Decimal("0.01"))
        elif isinstance(fld, F.Numeric) and getattr(fld, "digits", None):
            d = d.quantize(Decimal(10) ** -fld.digits[1])
        texto = format(d, "f")
        if not isinstance(fld, F.Monetary):
            texto = texto.rstrip("0").rstrip(".") if "." in texto else texto
        if compativel:
            return texto
        return texto.replace(".", ",")
    return str(value)


# --------------------------------------------------------------------------- importar
async def pagina_importar(request: Request, model: str):
    from .app import env_of, load_context, render
    from .records import _admin_block, config_for

    ctx = load_context(request)
    cfg = config_for(model)
    blocked = _checar(model, request, ctx, cfg)
    if blocked:
        return blocked
    if (r := _admin_block(request, ctx, cfg)) is not None:
        return r
    if model == "core.produto":
        with env_of(ctx) as env:
            if modo_lab(env.conn):
                from fastapi.responses import JSONResponse
                return JSONResponse({"erro": "Importação de produtos indisponível durante a revisão de permissões."},
                                    status_code=403, headers={"Cache-Control": "private, no-store"})
    cls = registry.get(model)
    campos = campos_importaveis(cls)
    base = {"cfg": cfg, "model": model, "campos": campos, "etapa": "arquivo", "erro": None, "token": "",
            "arquivo": "", "total": 0, "colunas": [], "resultado": None}
    if request.method != "POST":
        return render(request, "importar.html", ctx, **base)
    form = await request.form()
    token = str(form.get("token") or "")
    if token:
        guardado = _pegar_upload(token, model)
        if guardado is None:
            base["erro"] = "O arquivo expirou. Carregue a planilha de novo."
            return render(request, "importar.html", ctx, **base)
        mapa = list(form.getlist("campo"))
        with env_of(ctx) as env:
            if cfg.get("antes_lista"):
                cfg["antes_lista"](env)
            importar_estoque = model == "core.produto" and form.get("importar_estoque") == "1"
            deposito_padrao = str(form.get("deposito_padrao") or "").strip()
            resultado = importar_linhas(env, model, guardado["cab"], guardado["linhas"], mapa,
                                        importar_estoque=importar_estoque, deposito_padrao=deposito_padrao)
        _soltar_upload(token)
        base["etapa"] = "resultado"
        base["resultado"] = resultado
        base["arquivo"] = guardado["nome"]
        return render(request, "importar.html", ctx, **base)
    up = form.get("arquivo")
    if up is None or not getattr(up, "filename", ""):
        base["erro"] = "Escolha um arquivo CSV ou XLSX."
        return render(request, "importar.html", ctx, **base)
    conteudo = await up.read()
    if len(conteudo) > MAX_BYTES:
        base["erro"] = "O arquivo passa de 8 MB. Divida a planilha."
        return render(request, "importar.html", ctx, **base)
    try:
        cab, linhas = ler_planilha(up.filename, conteudo)
    except ValueError as exc:
        base["erro"] = str(exc)
        return render(request, "importar.html", ctx, **base)
    if len(linhas) > LIMITE_IMPORTAR:
        base["erro"] = f"A planilha tem {len(linhas)} linhas. O limite é {LIMITE_IMPORTAR}."
        return render(request, "importar.html", ctx, **base)
    if not linhas:
        base["erro"] = "A planilha só tem o cabeçalho. Inclua ao menos uma linha."
        return render(request, "importar.html", ctx, **base)
    token = _guardar_upload(model, up.filename, cab, linhas)
    estoque = False
    if model == "core.produto":
        from ..addons.mooduo_estoque import saldo_importacao
        with env_of(ctx) as env:
            estoque = saldo_importacao.disponivel(env)
        if estoque:
            campos += [{"name": k, "label": v} for k, v in _CAMPOS_ESTOQUE.items()]
    base.update(etapa="mapa", token=token, arquivo=up.filename, total=len(linhas),
                estoque_disponivel=estoque, colunas=_colunas(cab, linhas, campos, model=model))
    return render(request, "importar.html", ctx, **base)


_CAMPOS_ESTOQUE = {"_saldo_inicial": "Saldo inicial", "_saldo_deposito": "Depósito do saldo",
                  "_saldo_custo": "Custo unitário do saldo"}
_COLUNAS_ESTOQUE = {"estoque": "_saldo_inicial", "saldo inicial": "_saldo_inicial",
                    "deposito": "_saldo_deposito", "localizacao": "_saldo_deposito",
                    "ponto de estoque": "_saldo_deposito", "preco de custo": "_saldo_custo"}

_COLUNAS_PRODUTO_EXTERNO = {
    "codigo": "sku", "descricao": "nome", "preco": "preco_base",
    "gtin/ean": "gtin", "ncm": "ncm_id", "cest": "cest_id", "origem": "origem_mercadoria",
}


def _import_key(value: str) -> str:
    normal = unicodedata.normalize("NFD", value.casefold())
    return " ".join("".join(c for c in normal if not unicodedata.combining(c)).split())


def _colunas(cab, linhas, campos, *, model="") -> list[dict]:
    nomes = {c["name"] for c in campos}
    por_rotulo = {c["label"].casefold(): c["name"] for c in campos}
    externos = model == "core.produto" and {"codigo", "descricao", "unidade"}.issubset(
        _import_key(h) for h in cab)
    saida = []
    for i, nome in enumerate(cab):
        exemplos = []
        for linha in linhas:
            valor = (linha[i] if i < len(linha) else "").strip()
            if valor and valor not in exemplos:
                exemplos.append(valor[:40])
            if len(exemplos) == 3:
                break
        sugestao = _sugerir(nome, nomes, por_rotulo)
        chave = _import_key(nome)
        if model == "core.produto" and _COLUNAS_ESTOQUE.get(chave) in nomes:
            sugestao = _COLUNAS_ESTOQUE[chave]
        if externos:
            alias = _COLUNAS_PRODUTO_EXTERNO.get(chave)
            if alias in nomes:
                sugestao = alias
            if chave == "id" and any(
                not _uuid(valor) for linha in linhas if i < len(linha) and (valor := linha[i].strip())
            ):
                # ID numérico é do sistema de origem, nunca ID de um registro Mooduo.
                sugestao = ""
        saida.append({"nome": nome, "sugestao": sugestao, "exemplo": " · ".join(exemplos)})
    return saida


def _sugerir(cabecalho: str, nomes: set[str], por_rotulo: dict[str, str]) -> str:
    h = (cabecalho or "").strip()
    if h.casefold() == "id":
        return "id"
    if h.endswith("/id") and h[:-3] in nomes:
        return h[:-3]
    if h in nomes:
        return h
    return por_rotulo.get(h.casefold(), "")


def importar_linhas(env, model: str, cab: list[str], linhas: list[list[str]], mapa: list[str], *,
                    importar_estoque=False, deposito_padrao="") -> dict:
    cls = registry.get(model)
    permitidos = {c["name"] for c in campos_importaveis(cls)}
    estoque = model == "core.produto" and importar_estoque
    if estoque:
        from ..addons.mooduo_estoque import saldo_importacao
        if not saldo_importacao.disponivel(env):
            return {"criados": 0, "atualizados": 0, "ignoradas": 0, "extras": 0,
                    "erros": [{"linha": 0, "mensagem": "O estoque não está habilitado ou você não tem permissão."}]}
        permitidos.update(_CAMPOS_ESTOQUE)
    pares = []
    for i, campo in enumerate(mapa):
        if i >= len(cab):
            break
        if campo in permitidos:
            if (model == "core.produto" and (campo in _CADASTRO_AUTOMATICO_PRODUTO or campo in _CAMPOS_ESTOQUE)
                    and any(c == campo for _, c in pares)):
                rotulo = _CAMPOS_ESTOQUE.get(campo) or cls._fields[campo].string
                return {"criados": 0, "atualizados": 0, "ignoradas": 0, "extras": 0,
                        "erros": [{"linha": 0, "mensagem": f"Selecione uma única coluna para {rotulo}."}]}
            pares.append((i, campo))
    if not pares:
        return {"criados": 0, "atualizados": 0, "erros": [{"linha": 0, "mensagem": "Ligue ao menos uma coluna a um campo."}],
                "ignoradas": 0}
    estoque = estoque and any(campo in _CAMPOS_ESTOQUE for _, campo in pares)
    if estoque:
        _travar_catalogo_importacao(env)
    criados = atualizados = ignoradas = 0
    erros = []
    cache: dict = {}
    totais_estoque = {"depositos_criados": 0, "saldos_lancados": 0, "saldos_repetidos": 0}
    for n, linha in enumerate(linhas, start=2):
        try:
            efeitos = {}
            with env.conn.transaction():
                acao = _aplicar_linha(env, model, cls, linha, pares, cache, estoque=estoque,
                                      deposito_padrao=deposito_padrao, efeitos=efeitos)
            for k, v in efeitos.items():
                totais_estoque[k] += v
            if acao == "criado":
                criados += 1
            elif acao == "atualizado":
                atualizados += 1
            else:
                ignoradas += 1
        except Exception as exc:  # noqa: BLE001 — a linha volta atrás; as outras ficam
            if len(erros) < 40:
                erros.append({"linha": n, "mensagem": _mensagem(exc, cls)})
            else:
                erros.append({"linha": n, "mensagem": ""})
    mostrados = [e for e in erros if e["mensagem"]]
    extras = len(erros) - len(mostrados)
    return {"criados": criados, "atualizados": atualizados, "ignoradas": ignoradas, "erros": mostrados,
            "extras": extras, "estoque": totais_estoque if estoque else None}


_CADASTRO_AUTOMATICO_PRODUTO = {"marca_id": "catalogo.marca", "linha_id": "catalogo.linha"}


def _aplicar_linha(env, model, cls, linha, pares, cache, *, estoque=False, deposito_padrao="", efeitos=None) -> str:
    from .records import config_for

    vals: dict = {}
    cadastros = []
    dados_estoque = {}
    rid = ""
    for i, campo in pares:
        bruto = linha[i] if i < len(linha) else ""
        if campo == "id":
            rid = str(bruto or "").strip()
            continue
        if estoque and campo in _CAMPOS_ESTOQUE:
            dados_estoque[campo] = str(bruto if bruto is not None else "").strip()
            continue
        fld = cls._fields[campo]
        if (model == "core.produto" and isinstance(fld, F.Many2one)
                and _CADASTRO_AUTOMATICO_PRODUTO.get(campo) == fld.comodel and str(bruto or "").strip()):
            cadastros.append((campo, fld, str(bruto).strip()))
            continue
        unidade = model == "core.produto" and campo == "uom"
        vals[campo] = _parsear(env, fld, bruto, cache, produto_unidade=unidade)
    tem_estoque = estoque and any(dados_estoque.values())
    if not tem_estoque and not cadastros and not rid and all(v in (None, "", []) for v in vals.values()):
        return "ignorada"
    cfg = config_for(model)
    rec = None
    uid = None
    if rid:
        uid = _uuid(rid)
        if not uid:
            raise ValueError("O id da linha não é válido.")
        achado = env[model].browse([uid])
        rec = achado if achado else None
    if tem_estoque:
        from ..addons.mooduo_estoque import saldo_importacao
        empresa_produto = vals.get("company_id", rec._records[0].get("company_id") if rec else env.company_id)
        if empresa_produto not in (None, env.company_id):
            raise ValueError("O estoque da importação pertence à empresa ativa.")
        if uid is None:
            rec = saldo_importacao.produto_por_codigo(env, vals.get("sku"))
        if rec and rec._records[0].get("company_id") not in (None, env.company_id):
            raise ValueError("O produto não pertence à empresa ativa nem é compartilhado.")
        if not rec and empresa_produto != env.company_id:
            raise ValueError("Para importar estoque, cadastre o produto novo na empresa ativa.")
        if rec and rec._records[0].get("company_id") is None:
            # O saldo é local, mas o cadastro compartilhado não deve ser sobrescrito nesta carga.
            efeitos.update(saldo_importacao.aplicar(env, rec, _com_deposito(dados_estoque, deposito_padrao)))
            return "atualizado"
    if cadastros:
        destino = vals.get("company_id", rec._records[0].get("company_id") if rec else env.company_id)
        for campo, fld, bruto in cadastros:
            if env.company_id is not None and destino == env.company_id and not _uuid(bruto):
                vals[campo] = _vincular_catalogo_produto(env, fld, bruto)
            else:
                vals[campo] = _parsear(env, fld, bruto, cache)
    if rec:
        if cfg.get("clean"):
            vals = cfg["clean"](env, dict(vals), rec)
        vals.pop("id", None)
        if vals:
            rec.write(vals)
        if tem_estoque:
            efeitos.update(saldo_importacao.aplicar(env, rec, _com_deposito(dados_estoque, deposito_padrao)))
        return "atualizado"
    if cfg.get("clean"):
        vals = cfg["clean"](env, dict(vals), None)
    if uid:
        vals["id"] = uid
    novo = env[model].create(vals)
    if tem_estoque:
        efeitos.update(saldo_importacao.aplicar(env, novo, _com_deposito(dados_estoque, deposito_padrao)))
    return "criado"


def _com_deposito(dados, padrao):
    if not dados.get("_saldo_deposito") and dados.get("_saldo_inicial"):
        return {**dados, "_saldo_deposito": padrao}
    return dados


def _travar_catalogo_importacao(env):
    env.conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                     (f"mooduo:importar-catalogo:{env.company_id}",))


def _vincular_catalogo_produto(env, fld, bruto):
    nome = " ".join(bruto.split())
    if not nome:
        return None
    if len(nome) > 250:
        raise ValueError(f"{fld.string}: use um nome de até 250 caracteres.")
    co = env[fld.comodel]
    # A mesma empresa serializa importações concorrentes; o savepoint da linha
    # reverte também o cadastro novo se a gravação do produto falhar.
    _travar_catalogo_importacao(env)

    def esc(valor):
        return re.sub(r"([%_\\])", r"\\\1", valor)

    filtro_nome = Filter.ilike("nome", "%".join(esc(p) for p in nome.split()))
    filtro_empresa = Filter.or_(Filter.eq("company_id", env.company_id), Filter.is_null("company_id"))
    achados = co.search(Filter.and_(filtro_empresa, filtro_nome), limit=501)
    if len(achados) > 500:
        raise ValueError(f"{fld.string}: muitos resultados para {nome!r}. Informe o ID do cadastro.")
    iguais = [r for r in achados if " ".join(r.nome.split()).casefold() == nome.casefold()]
    locais = [r for r in iguais if r._records[0].get("company_id") == env.company_id]
    opcoes = locais or iguais
    if len(opcoes) == 1:
        return opcoes[0].id
    if len(opcoes) > 1:
        raise ValueError(f"{fld.string}: mais de um cadastro para {nome!r}. Informe o ID correto.")
    return co.create({"nome": nome, "company_id": env.company_id}).id


def _parsear(env, fld: F.Field, bruto, cache, *, produto_unidade=False):
    texto = bruto.strip() if isinstance(bruto, str) else ("" if bruto is None else str(bruto).strip())
    if texto == "":
        if isinstance(fld, F.Boolean):
            return False
        if isinstance(fld, F.Many2many):
            return []
        return None
    if isinstance(fld, F.Many2one):
        return _resolver(env, fld.comodel, texto, cache, fld.string)
    if isinstance(fld, F.Many2many):
        divisor = r"\|" if "|" in texto else r"[,;]"
        partes = [p.strip() for p in re.split(divisor, texto) if p.strip()]
        return list(dict.fromkeys(_resolver(env, fld.comodel, p, cache, fld.string) for p in partes))
    if isinstance(fld, F.Boolean):
        s = texto.casefold()
        if s in {"1", "true", "sim", "s", "yes", "y", "x"}:
            return True
        if s in {"0", "false", "nao", "não", "n", "no"}:
            return False
        raise ValueError(f"{fld.string}: use Sim ou Não.")
    if isinstance(fld, F.Selection):
        chaves = {k for k, _ in fld.selection}
        if texto in chaves:
            return texto
        por_rotulo = {str(rot).casefold(): k for k, rot in fld.selection}
        if texto.casefold() in por_rotulo:
            return por_rotulo[texto.casefold()]
        busca = _import_key(texto)
        opcoes = {}
        for k, rot in fld.selection:
            valores = [str(k), str(rot)]
            if produto_unidade:
                # Nos rótulos nativos, "Peça (pç)" equivale a "Peça", "pç" ou "pc".
                m = re.fullmatch(r"(.+?)\s*\(([^()]+)\)", str(rot))
                if m:
                    valores.extend(m.groups())
                if k == "un":
                    valores.append("UNI")
            for valor in valores:
                opcoes.setdefault(_import_key(valor), set()).add(k)
        chaves_possiveis = opcoes.get(busca, set())
        if len(chaves_possiveis) == 1:
            return next(iter(chaves_possiveis))
        if len(chaves_possiveis) > 1:
            raise ValueError(f"{fld.string}: {texto!r} é ambíguo. Informe o código da opção.")
        opcoes_texto = ", ".join(f"{rot} [{k}]" for k, rot in fld.selection[:8])
        if len(fld.selection) > 8:
            opcoes_texto += ", …"
        raise ValueError(f"{fld.string}: {texto!r} não é uma das opções. Use, por exemplo: {opcoes_texto}.")
    if isinstance(fld, (F.Date, F.Datetime)):
        return _parsear_data(fld, texto)
    if isinstance(fld, (F.Integer, F.Float, F.Numeric, F.Monetary)):
        return fld.convert(_numero(texto))
    return fld.convert(texto)


def _parsear_data(fld, texto: str):
    if re.fullmatch(r"\d{4,5}(\.0+)?", texto):
        n = int(float(texto))
        if 30000 <= n <= 80000:
            dia = dt.date(1899, 12, 30) + dt.timedelta(days=n)
            if isinstance(fld, F.Datetime):
                return dt.datetime(dia.year, dia.month, dia.day, tzinfo=dt.timezone.utc)
            return dia
    if isinstance(fld, F.Datetime):
        try:
            return dt.datetime.fromisoformat(texto.replace("Z", "+00:00"))
        except ValueError:
            pass
        for fmt in ("%d/%m/%Y %H:%M:%S", "%d/%m/%Y %H:%M", "%d/%m/%Y", "%Y-%m-%d %H:%M:%S"):
            try:
                return dt.datetime.strptime(texto, fmt).replace(tzinfo=dt.timezone.utc)
            except ValueError:
                continue
        return fld.convert(texto)
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y"):
        try:
            return dt.datetime.strptime(texto[:10], fmt).date()
        except ValueError:
            continue
    return fld.convert(texto)


def _numero(texto: str) -> str:
    s = texto.replace("R$", "").replace(" ", "")
    if "," in s and "." in s:
        s = s.replace(".", "").replace(",", ".")
    elif "," in s:
        s = s.replace(",", ".")
    return s


def _resolver(env, comodel: str, texto: str, cache: dict, rotulo: str):
    chave = (comodel, texto.casefold())
    if chave in cache:
        hit = cache[chave]
        if isinstance(hit, str):
            raise ValueError(hit)
        return hit
    cls = registry.get(comodel)
    titulo = cls._description or rotulo or comodel
    uid = _uuid(texto)
    if uid:
        rec = env[comodel].browse([uid])
        if not rec:
            cache[chave] = f"Não achei {titulo} com o id informado."
            raise ValueError(cache[chave])
        cache[chave] = rec.id
        return rec.id
    recs = _buscar_relacionado(env, cls, texto)
    if len(recs) == 1:
        cache[chave] = recs[0]
        return recs[0]
    if len(recs) > 1:
        cache[chave] = (f"{titulo} \"{texto}\" aparece mais de uma vez. "
                        "Informe o id desse cadastro na célula.")
        raise ValueError(cache[chave])
    cache[chave] = f"Não achei {titulo} \"{texto}\"."
    raise ValueError(cache[chave])


def _buscar_relacionado(env, cls, texto: str):
    if cls._name in {"fiscal.ncm", "fiscal.cest"}:
        # Aceita código puro, formatado ou rótulo do próprio exportador.
        prefixo = texto.split(" — ", 1)[0]
        padrao = (r"(?:[0-9]{8}|[0-9]{4}\.[0-9]{2}\.[0-9]{2})" if cls._name == "fiscal.ncm"
                  else r"(?:[0-9]{7}|[0-9]{2}\.[0-9]{3}\.[0-9]{2})")
        if re.fullmatch(padrao, prefixo):
            texto = prefixo.replace(".", "")
    nome = getattr(cls, "_rec_name", "nome")
    if nome not in cls._fields or not cls._fields[nome].column:
        nome = ""
    recs = env[cls._name].search(Filter.eq(nome, texto), limit=5) if nome else []
    if not recs and nome:
        achados = env[cls._name].search(Filter.ilike(nome, texto), limit=30)
        recs = [r for r in achados if str(r._records[0].get(nome) or "").casefold() == texto.casefold()
                or (r.display_name or "").casefold() == texto.casefold()]
    if recs:
        return _ids_de(recs)
    miolo = re.sub(r"^\[[^\]]+\]\s*", "", texto).strip()
    if nome and miolo and miolo.casefold() != texto.casefold():
        recs = env[cls._name].search(Filter.eq(nome, miolo), limit=5)
        if recs:
            return _ids_de(recs)
    m = re.match(r"^\[([^\]]+)\]", texto)
    if m:
        for campo in ("sku", "codigo"):
            f = cls._fields.get(campo)
            if f is not None and f.column and isinstance(f, F.Char):
                recs = env[cls._name].search(Filter.eq(campo, m.group(1)), limit=2)
                if recs:
                    return _ids_de(recs)
    return []


def _ids_de(recs) -> list:
    if hasattr(recs, "ids"):
        return list(recs.ids)
    return [r.id for r in recs]


def _mensagem(exc: Exception, cls) -> str:
    from .app import _friendly_error

    s = str(exc)
    m = re.search(r"campo obrigatório '([^']+)'", s)
    if m and m.group(1) in cls._fields:
        return f"Preencha {cls._fields[m.group(1)].string}."
    return _friendly_error(exc) or "Não foi possível importar esta linha."


# --------------------------------------------------------------------------- arquivo temporário e utilidades
def _guardar_upload(model: str, nome: str, cab, linhas) -> str:
    agora = time.time()
    token = str(uuid.uuid4())
    with _lock:
        velhos = [k for k, v in _uploads.items() if agora - v["quando"] > 1800]
        for k in velhos:
            _uploads.pop(k, None)
        if len(_uploads) > 30:
            antigo = min(_uploads, key=lambda k: _uploads[k]["quando"])
            _uploads.pop(antigo, None)
        _uploads[token] = {"model": model, "nome": nome, "cab": cab, "linhas": linhas, "quando": agora}
    return token


def _pegar_upload(token: str, model: str):
    with _lock:
        item = _uploads.get(token)
        if not item or item["model"] != model or time.time() - item["quando"] > 1800:
            return None
        return item


def _soltar_upload(token: str) -> None:
    with _lock:
        _uploads.pop(token, None)


def _checar(model: str, request, ctx, cfg):
    from .app import toast
    from .records import CONFIG

    del ctx
    if model not in registry or (model not in CONFIG and not model.startswith("x_")):
        toast(request, "error", "Esse cadastro não importa nem exporta planilha.")
        return RedirectResponse("/", status_code=303)
    return None


def _uuid(valor: str):
    try:
        return uuid.UUID(str(valor).strip())
    except (ValueError, AttributeError):
        return None


def _nome_arquivo(titulo: str, formato: str) -> str:
    base = unicodedata.normalize("NFKD", titulo or "").encode("ascii", "ignore").decode()
    base = re.sub(r"[^A-Za-z0-9]+", "-", base).strip("-").lower() or "dados"
    return f"{base}.{formato}"
