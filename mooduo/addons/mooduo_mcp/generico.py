"""Camada genérica governada do MCP (absorve o servidor genérico da main, commit 8f48e190).

Leitura: todo modelo dos módulos liberados na conexão (``modulos_leitura``), menos a denylist fixa.
Escrita: só modelos com contrato no manifesto (contratos.py), dos módulos em ``modulos_escrita``.
Excluir não existe: cadastro é arquivado; linha de grade sai pelo comando ``excluir`` no _alterar do pai.
"""
from __future__ import annotations

import datetime as dt
import json
import re
import uuid
from decimal import Decimal

from ...orm import fields as F
from ...orm.registry import registry
from ...orm.safe_api import parse_domain
from . import contratos as K
from . import denylist as D

LIMITE_LEITURA = 100
LIMITE_LOTE = 25          # o mesmo MAX_ROWS de propostas_lote.py
LOTE_DIRETO = 10          # acima disso a criação vira proposta
MAX_RESPOSTA = 256 * 1024
MAX_FERRAMENTAS = 256
MAX_CATALOGO = 150 * 1024
LEITURA = ("buscar", "ler")
ESCRITA = ("criar", "alterar", "arquivar", "desarquivar")
PERFIS = ("leitura", "operacional", "amplo")
OPERADORES = ("=", "!=", ">", ">=", "<", "<=", "in", "not in", "contém", "vazio", "preenchido")
ORDEM = re.compile(r"^[a-z_][a-z0-9_]{0,63}( (asc|desc))?$")
_UUID = {"type": "string", "format": "uuid"}


class Recusa(Exception):
    """Erro de ferramenta: volta para a IA como isError com código, mensagem e campo."""

    def __init__(self, codigo: str, mensagem: str, campo: str | None = None):
        super().__init__(mensagem)
        self.codigo, self.mensagem, self.campo = codigo, mensagem, campo


def jsonavel(v):
    if isinstance(v, dict):
        return {str(k): jsonavel(x) for k, x in v.items()}
    if isinstance(v, (list, tuple, set)):
        return [jsonavel(x) for x in v]
    if isinstance(v, (uuid.UUID, dt.date, dt.datetime, Decimal)):
        return str(v)
    if isinstance(v, (bytes, bytearray, memoryview)):
        return "***"
    return v


def curto(modulo: str) -> str:
    return modulo.removeprefix("mooduo_")


def nome_ferramenta(modulo: str, modelo: str, op: str) -> str:
    return f"{curto(modulo)}__{modelo.replace('.', '_')}_{op}"


# ------------------------------------------------------------------ conexão
def conexao_info(env, conexao) -> dict | None:
    linha = env.conn.execute("""SELECT perfil, modulos_leitura, modulos_escrita, nivel_max, user_id
        FROM mcp_conexao WHERE id=%s AND company_id=%s""", (conexao, env.company_id)).fetchone()
    if not linha or linha[0] not in PERFIS:
        return None
    return {"perfil": linha[0], "leitura": list(linha[1] or []), "escrita": list(linha[2] or []),
            "nivel_max": linha[3] or "A", "user_id": linha[4]}


def modulos_ativos(env) -> set[str]:
    """Instalados e ligados nesta empresa (o mesmo critério do seletor de módulos)."""
    from ..mooduo_core import segmentos

    instalados = {r[0] for r in env.conn.execute(
        "SELECT name FROM mooduo_module_state WHERE state='installed'").fetchall()}
    estado = segmentos.estado(env.conn, env.company_id)
    out = set()
    for cod in instalados:
        if cod in segmentos.OPCIONAIS and not (
                segmentos.ligado_sem_configuracao(cod, instalados) if estado is None else estado.get(cod, False)):
            continue
        out.add(cod)
    return out


def _indice(env, info) -> dict:
    """{nome_ferramenta: (modulo, modelo, op)} na interseção conexão x empresa x denylist x ACL x contrato."""
    if not info:
        return {}
    ativos = modulos_ativos(env)
    out = {}
    escrever = info["perfil"] in ("operacional", "amplo")
    for modulo in sorted(set(info["leitura"]) & ativos):
        for modelo in K.modelos_do_modulo(modulo):
            if modelo not in env or not D.modelo_legivel(modelo) or not env.acesso.pode(modelo, "read"):
                continue
            for op in LEITURA:
                out[nome_ferramenta(modulo, modelo, op)] = (modulo, modelo, op)
            c = K.contrato(modelo)
            if not (escrever and c and c["modulo"] == modulo and modulo in info["escrita"]):
                continue
            if "criar" in c["operacoes"] and env.acesso.pode(modelo, "create"):
                out[nome_ferramenta(modulo, modelo, "criar")] = (modulo, modelo, "criar")
            if "alterar" in c["operacoes"] and env.acesso.pode(modelo, "write"):
                out[nome_ferramenta(modulo, modelo, "alterar")] = (modulo, modelo, "alterar")
            if "arquivar" in c["operacoes"] and env.acesso.pode(modelo, "unlink"):
                out[nome_ferramenta(modulo, modelo, "arquivar")] = (modulo, modelo, "arquivar")
                if "deleted_at" not in registry[modelo]._fields:     # TODO(P1): desarquivar com deleted_at
                    out[nome_ferramenta(modulo, modelo, "desarquivar")] = (modulo, modelo, "desarquivar")
    return out


# ------------------------------------------------------------------ esquemas
def legiveis(cls) -> list[str]:
    return sorted(n for n in cls._fields if D.campo_legivel(cls, n))


def _tipo(fld) -> dict:
    if isinstance(fld, F.Selection):
        return {"type": "string", "enum": [k for k, _ in fld.selection]}
    if isinstance(fld, F.Boolean):
        return {"type": "boolean"}
    if isinstance(fld, F.Integer):
        return {"type": "integer"}
    if isinstance(fld, (F.Float, F.Numeric)):
        return {"type": "number"}
    if isinstance(fld, F.Datetime):
        return {"type": "string", "format": "date-time"}
    if isinstance(fld, F.Date):
        return {"type": "string", "format": "date"}
    if isinstance(fld, (F.Many2one, F.UUID)):
        return dict(_UUID)
    if isinstance(fld, F.Many2many):
        return {"type": "array", "items": dict(_UUID), "maxItems": 100, "description": "Lista completa (substitui)."}
    return {"type": "string", "maxLength": 4000}


def _props_contrato(modelo: str, *, criar: bool) -> dict:
    cls = registry[modelo]
    c = K.contrato(modelo) or {"campos": (), "linhas": {}}
    props = {}
    for n in c["campos"]:
        p = _tipo(cls._fields[n])
        if cls._fields[n].string:
            p["description"] = cls._fields[n].string
        props[n] = p
    for campo, filho in c["linhas"].items():
        item = {"type": "object", "properties": _props_contrato(filho, criar=True), "additionalProperties": False}
        props[campo] = {"type": "array", "maxItems": 200, "description": (
            "Linhas por comando: {\"criar\": {...}}, {\"alterar\": {\"id\": ..., \"valores\": {...}}} "
            "ou {\"excluir\": \"<id>\"}" if not criar else "Linhas a criar."),
            "items": {"type": "object", "properties": {
                "criar": item, "excluir": dict(_UUID),
                "alterar": {"type": "object", "properties": {"id": dict(_UUID), "valores": item},
                            "required": ["id", "valores"], "additionalProperties": False}},
                "additionalProperties": False} if not criar else item}
    return props


def _obrigatorios(modelo):
    cls = registry[modelo]
    c = K.contrato(modelo) or {"campos": ()}
    return [n for n in c["campos"] if cls._fields[n].required and cls._fields[n].default is None]


_EXTRAS_ESCRITA = {"simular": {"type": "boolean", "description": "Roda e desfaz: devolve a prévia sem gravar."},
                   "chave_idempotencia": {"type": "string", "minLength": 8, "maxLength": 120}}
_ANOT = {
    "buscar": (True, False, True), "ler": (True, False, True), "criar": (False, False, False),
    "alterar": (False, False, True), "arquivar": (False, False, True), "desarquivar": (False, False, True),
}


def definicao(modulo: str, modelo: str, op: str) -> dict:
    cls = registry[modelo]
    campos = legiveis(cls)
    rotulo = getattr(cls, "_description", "") or modelo
    if op == "buscar":
        props = {
            "filtros": {"type": "array", "maxItems": 20, "description":
                        "Condições [campo, operador, valor], todas valem. Operadores: " + ", ".join(OPERADORES),
                        "items": {"type": "array", "minItems": 2, "maxItems": 3}},
            "campos": {"type": "array", "items": {"type": "string", "enum": campos}, "maxItems": 60},
            "limite": {"type": "integer", "minimum": 1, "maximum": LIMITE_LEITURA},
            "offset": {"type": "integer", "minimum": 0, "maximum": 100000},
            "ordem": {"type": "string", "maxLength": 80},
        }
        req, desc = [], f"Busca em {rotulo} ({modelo}). Somente leitura; no máximo {LIMITE_LEITURA} por chamada."
    elif op == "ler":
        props = {"ids": {"type": "array", "items": dict(_UUID), "minItems": 1, "maxItems": LIMITE_LEITURA},
                 "campos": {"type": "array", "items": {"type": "string", "enum": campos}, "maxItems": 60}}
        req, desc = ["ids"], f"Lê registros de {rotulo} ({modelo}) pelo id. Somente leitura."
    elif op == "criar":
        reg = {"type": "object", "properties": _props_contrato(modelo, criar=True),
               "required": _obrigatorios(modelo), "additionalProperties": False}
        props = {"registros": {"type": "array", "items": reg, "minItems": 1, "maxItems": LIMITE_LOTE},
                 **_EXTRAS_ESCRITA}
        req = ["registros"]
        desc = (f"Cria {rotulo} ({modelo}). Até {LOTE_DIRETO} grava direto; de {LOTE_DIRETO + 1} a {LIMITE_LOTE} "
                "vira proposta com aprovação humana. Situação e número são do sistema.")
    elif op == "alterar":
        props = {"id": dict(_UUID), "versao": {"type": "integer"},
                 "valores": {"type": "object", "properties": _props_contrato(modelo, criar=False),
                             "additionalProperties": False, "minProperties": 1}, **_EXTRAS_ESCRITA}
        req = ["id", "valores"]
        desc = (f"Altera um registro de {rotulo} ({modelo}). Nunca muda situação nem número: use a ação de negócio. "
                "Informe versao para não sobrescrever alteração de outra pessoa.")
    else:
        props = {"ids": {"type": "array", "items": dict(_UUID), "minItems": 1, "maxItems": LIMITE_LOTE},
                 **_EXTRAS_ESCRITA}
        req = ["ids"]
        desc = (f"{'Arquiva' if op == 'arquivar' else 'Reativa'} registros de {rotulo} ({modelo}). "
                "Nada é apagado.")
    ro, destr, idem = _ANOT[op]
    return {"name": nome_ferramenta(modulo, modelo, op), "description": desc,
            "inputSchema": {"type": "object", "properties": props, "required": req, "additionalProperties": False},
            "annotations": {"readOnlyHint": ro, "destructiveHint": destr, "idempotentHint": idem,
                            "openWorldHint": False}}


def catalogo(env, conexao, modulo_filtro: str | None = None) -> list[dict]:
    """Ferramentas genéricas da conexão, com teto de 256 e 150 KB (o excedente fica fora, e a ajuda avisa)."""
    info = conexao_info(env, conexao)
    tools, tamanho = [], 0
    for nome, (modulo, modelo, op) in sorted(_indice(env, info).items(),
                                              key=lambda x: (x[1][2] in LEITURA, x[0])):
        if modulo_filtro and modulo not in (modulo_filtro, "mooduo_" + modulo_filtro):
            continue
        d = definicao(modulo, modelo, op)
        t = len(json.dumps(d, ensure_ascii=False))
        if len(tools) >= MAX_FERRAMENTAS or tamanho + t > MAX_CATALOGO:
            break
        tools.append(d)
        tamanho += t
    return tools


def resolver(env, conexao, nome: str):
    return _indice(env, conexao_info(env, conexao)).get(nome)


# ------------------------------------------------------------------ execução
def _so_chaves(args, permitidas, obrigatorias=()):
    if not isinstance(args, dict):
        raise Recusa("argumentos", "Os argumentos precisam ser um objeto.")
    extra = sorted(set(args) - set(permitidas))
    if extra:
        raise Recusa("argumentos", "Argumento não aceito: " + ", ".join(extra), extra[0])
    for k in obrigatorias:
        if k not in args:
            raise Recusa("argumentos", f"Informe {k}.", k)


def _campos_pedidos(cls, pedidos):
    permitidos = legiveis(cls)
    if pedidos is None:
        return permitidos
    if not isinstance(pedidos, list) or not all(isinstance(x, str) for x in pedidos):
        raise Recusa("campos", "campos precisa ser uma lista de nomes.", "campos")
    fora = sorted(set(pedidos) - set(permitidos))
    if fora:
        raise Recusa("campo_indisponivel", "Campo não disponível: " + ", ".join(fora), fora[0])
    return list(dict.fromkeys(pedidos))


def _filtro(env, cls, filtros):
    if filtros in (None, []):
        return parse_domain(None, env, cls)
    if not isinstance(filtros, list) or len(filtros) > 20:
        raise Recusa("filtros", "filtros precisa ser uma lista de até 20 condições.", "filtros")
    permitidos = set(legiveis(cls))
    estrutura = []
    for c in filtros:
        if not isinstance(c, list) or len(c) not in (2, 3) or not isinstance(c[0], str):
            raise Recusa("filtros", "Cada condição é [campo, operador, valor].", "filtros")
        if c[0] not in permitidos:                     # filtro em campo oculto viraria oráculo de segredo
            raise Recusa("campo_indisponivel", f"Campo não disponível no filtro: {c[0]}", c[0])
        if c[1] not in OPERADORES:
            raise Recusa("filtros", f"Operador desconhecido: {c[1]}", "filtros")
        estrutura.append([c[0], c[1], c[2] if len(c) == 3 else None])
    try:
        return parse_domain(estrutura, env, cls)
    except Exception as exc:  # noqa: BLE001 — DomainError e conversões viram erro da ferramenta
        raise Recusa("filtros", str(exc)[:300], "filtros") from None


def _registros(rows, campos):
    return [{"id": str(r["id"]), **{c: jsonavel(r.get(c)) for c in campos if c in r}} for r in rows]


def _limitar_resposta(dados: dict) -> dict:
    texto = json.dumps(dados, ensure_ascii=False, default=str)
    if len(texto.encode()) <= MAX_RESPOSTA:
        return dados
    regs = dados.get("registros") or []
    while regs and len(json.dumps({**dados, "registros": regs}, default=str).encode()) > MAX_RESPOSTA:
        regs = regs[: max(len(regs) // 2, 0)]
    return {**dados, "registros": regs, "truncado": True,
            "aviso": "Resposta passou de 256 KB: peça menos campos ou menos registros."}


def buscar(env, modelo, args):
    _so_chaves(args, ("filtros", "campos", "limite", "offset", "ordem"))
    cls = registry[modelo]
    campos = _campos_pedidos(cls, args.get("campos"))
    limite, offset = args.get("limite", 30), args.get("offset", 0)
    if type(limite) is not int or not 1 <= limite <= LIMITE_LEITURA:
        raise Recusa("limite", f"limite entre 1 e {LIMITE_LEITURA}.", "limite")
    if type(offset) is not int or not 0 <= offset <= 100000:
        raise Recusa("offset", "offset inválido.", "offset")
    ordem = args.get("ordem")
    if ordem is not None:
        partes = [p.strip() for p in ordem.split(",")] if isinstance(ordem, str) else [""]
        if len(partes) > 3 or any(not ORDEM.match(p) or p.split()[0] not in legiveis(cls) for p in partes):
            raise Recusa("ordem", "Ordenação só por campos disponíveis, ex.: \"data desc\".", "ordem")
    dominio = _filtro(env, cls, args.get("filtros"))
    rs = env[modelo].search(dominio, order=ordem or None, limit=limite, offset=offset)
    total = env[modelo].search_count(dominio)
    return _limitar_resposta({"modelo": modelo, "registros": _registros(rs._records, campos), "total": total,
                              "offset": offset, "truncado": offset + len(rs) < total})


def _ids(valor, campo="ids", maximo=LIMITE_LEITURA):
    if not isinstance(valor, list) or not 1 <= len(valor) <= maximo:
        raise Recusa(campo, f"{campo}: de 1 a {maximo} ids.", campo)
    try:
        return list(dict.fromkeys(uuid.UUID(str(x)) for x in valor))
    except ValueError:
        raise Recusa(campo, f"{campo}: id inválido.", campo) from None


def ler(env, modelo, args):
    _so_chaves(args, ("ids", "campos"), ("ids",))
    cls = registry[modelo]
    ids = _ids(args["ids"])
    campos = _campos_pedidos(cls, args.get("campos"))
    rs = env[modelo].browse(ids)
    achados = {r["id"] for r in rs._records}
    return _limitar_resposta({"modelo": modelo, "registros": _registros(rs._records, campos),
                              "nao_encontrados": [str(i) for i in ids if i not in achados]})


def _valores(modelo, valores, *, criar: bool, campo_pai: str | None = None) -> tuple[dict, list[str]]:
    """Confere contra o contrato e converte comandos de grade para o formato do ORM. Devolve (vals, nomes)."""
    c = K.contrato(modelo)
    if not c:
        raise Recusa("sem_contrato", f"{modelo} não tem contrato de escrita.")
    if not isinstance(valores, dict) or not valores:
        raise Recusa("valores", "valores precisa ser um objeto não vazio.", "valores")
    cls = registry[modelo]
    permitidos = set(c["campos"]) | set(c["linhas"])
    for k in valores:
        if k not in permitidos:
            motivo = ("campo de serviço: use a ação de negócio" if k in D.CAMPOS_SERVICO or
                      (k == "nome" and D.tem_situacao(cls)) else "fora do contrato de escrita")
            raise Recusa("campo_bloqueado", f"{modelo}.{k}: {motivo}.", k)
    vals, nomes = {}, []
    for k, v in valores.items():
        nomes.append(k)
        if k in c["linhas"]:
            filho = c["linhas"][k]
            if not isinstance(v, list) or len(v) > 200:
                raise Recusa("valores", f"{k}: lista de até 200 linhas.", k)
            cmds = []
            for item in v:
                if criar:
                    cmds.append(("create", _valores(filho, item, criar=True)[0]))
                    continue
                if not isinstance(item, dict) or len(item) != 1:
                    raise Recusa("valores", f"{k}: cada linha é {{criar}}, {{alterar}} ou {{excluir}}.", k)
                (acao, dado), = item.items()
                if acao == "criar":
                    cmds.append(("create", _valores(filho, dado, criar=True)[0]))
                elif acao == "alterar" and isinstance(dado, dict) and {"id", "valores"} <= set(dado):
                    cmds.append(("update", str(uuid.UUID(str(dado["id"]))), _valores(filho, dado["valores"],
                                                                                      criar=False)[0]))
                elif acao == "excluir":
                    cmds.append(("delete", str(uuid.UUID(str(dado)))))
                else:
                    raise Recusa("valores", f"{k}: comando {acao!r} desconhecido.", k)
            vals[k] = cmds
        else:
            vals[k] = v
    return vals, nomes


def _versao(rec, versao):
    if versao is None:
        return
    atual = rec._records[0].get("version")
    if type(versao) is not int or atual != versao:
        raise Recusa("conflito_versao", f"O registro mudou (versão {atual}). Leia de novo antes de alterar.", "versao")


def _resumo(rec, campos):
    linha = rec._records[0] if rec else {}
    return {c: jsonavel(D.mascarar(type(rec), c, linha.get(c))) for c in campos if c in linha}


def criar(env, modelo, regs):
    nomes = set()
    criados = []
    for item in regs:
        vals, n = _valores(modelo, item, criar=True)
        nomes |= set(n)
        criados.append(env[modelo].create(vals))
    campos = legiveis(registry[modelo])
    return {"modelo": modelo, "criados": [{"id": str(r.id), **_resumo(r, campos)} for r in criados]}, \
        [r.id for r in criados], sorted(nomes)


def alterar(env, modelo, args):
    rec = env[modelo].browse([uuid.UUID(str(args["id"]))])
    if not rec:
        raise Recusa("nao_encontrado", "Registro não encontrado ou sem acesso.", "id")
    _versao(rec, args.get("versao"))
    vals, nomes = _valores(modelo, args["valores"], criar=False)
    campos = [c for c in legiveis(registry[modelo]) if c in nomes]
    antes = _resumo(rec, campos)
    rec.write(vals)
    depois = _resumo(env[modelo].browse([rec.id]), campos)
    return {"modelo": modelo, "id": str(rec.id), "antes": antes, "depois": depois}, [rec.id], nomes


def arquivar(env, modelo, ids, ativo: bool):
    env.acesso.exigir(modelo, "unlink")
    rs = env[modelo].browse(ids)
    if len(rs) != len(ids):
        raise Recusa("nao_encontrado", "Algum registro não foi encontrado ou está sem acesso.", "ids")
    if ativo:
        with env.acesso.arquivando():
            for rec in rs:
                rec.write({rec._active_field: True})
    else:
        rs.archive()
    return {"modelo": modelo, ("reativados" if ativo else "arquivados"): [str(i) for i in ids]}, list(ids), \
        ["ativo" if ativo or "deleted_at" not in registry[modelo]._fields else "deleted_at"]
