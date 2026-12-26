"""Busca das listas no padrão do Odoo.

* ``s=campo:texto``  busca só naquele campo (as opções "Buscar Nome para: x");
* ``c=campo|op|valor``  condição do filtro personalizado (cada uma vira uma faceta);
* favoritos: a consulta salva é a query string da lista.

Tudo é validado contra os campos do modelo (nome, tipo, opções) e vira ``Filter`` tipado: nada vai como texto para o SQL.
"""

from __future__ import annotations

import datetime as dt
import json
import uuid
from decimal import Decimal, InvalidOperation
from urllib.parse import parse_qsl, urlencode

from ..orm import Filter, fields as F
from ..orm.operacoes import modo_lab

_TECNICOS = {"id", "version", "cloud_version", "hlc", "sync_status", "origin_node_id", "cloud_synced_at", "deleted_at",
             "company_id", "shared", "password_hash", "dominio_token", "pdf", "xml"}

OPERADORES = {
    "texto": [("contem", "contém"), ("nao_contem", "não contém"), ("igual", "é igual a"), ("diferente", "é diferente de"),
              ("definido", "está definido"), ("nao_definido", "não está definido")],
    "numero": [("igual", "="), ("diferente", "≠"), ("maior", ">"), ("menor", "<"), ("maior_igual", "≥"), ("menor_igual", "≤"),
               ("definido", "está definido"), ("nao_definido", "não está definido")],
    "data": [("igual", "é igual a"), ("maior", "é depois de"), ("menor", "é antes de"), ("maior_igual", "é a partir de"),
             ("menor_igual", "é até"), ("definido", "está definido"), ("nao_definido", "não está definido")],
    "booleano": [("verdadeiro", "é verdadeiro"), ("falso", "é falso")],
    "selecao": [("igual", "é"), ("diferente", "não é"), ("definido", "está definido"), ("nao_definido", "não está definido")],
    "relacao": [("definido", "está definido"), ("nao_definido", "não está definido")],
}
SEM_VALOR = {"definido", "nao_definido", "verdadeiro", "falso"}
CHAVES_FAVORITO = {"q", "f", "g", "s", "c", "de", "ate", "qual", "view", "conta", "diario", "prefixo", "rascunho"}


def tipo_do_campo(f) -> str | None:
    if isinstance(f, F.Boolean):
        return "booleano"
    if isinstance(f, F.Selection):
        return "selecao"
    if isinstance(f, (F.Integer, F.Float, F.Numeric)):
        return "numero"
    if isinstance(f, (F.Datetime, F.Date)):
        return "data"
    if isinstance(f, F.Many2one):
        return "relacao"
    if isinstance(f, (F.Char, F.Text)) and f.ttype in ("char", "text"):
        return "texto"
    return None


# Ramo → modelo → campos que o ramo não usa, registrados pelo módulo do ramo (ex.: a refrigeração não tem placa na OS).
CAMPOS_FORA_RAMO: dict[str, dict[str, frozenset]] = {}


def campos_fora_do_ramo(model: str, ramo: str) -> frozenset:
    """Campos que o ramo não usa e que não devem aparecer nas escolhas (agrupar, filtrar, exportar). Salão e barbearia
    não têm veículo, equipamento nem pet na OS; a placa e a série também saem do cadastro de clientes. Os módulos de
    ramo acrescentam os deles em ``CAMPOS_FORA_RAMO``."""
    from ..addons.mooduo_service.servico import CAMPOS_FORA_ATENDIMENTO, RAMOS_ATENDIMENTO

    extra = frozenset(CAMPOS_FORA_RAMO.get(ramo or "", {}).get(model, ()))
    if ramo not in RAMOS_ATENDIMENTO:
        return extra
    if model == "svc.ordem":
        return CAMPOS_FORA_ATENDIMENTO | extra
    if model in ("core.parceiro", "svc.agendamento"):
        return frozenset({"placa", "numero_serie", "ativo_id"}) | extra
    return extra


def campos_filtro(cls, ocultar=frozenset()) -> list[dict]:
    """Campos que o filtro personalizado oferece: guardados no banco, de tipo simples."""
    out = []
    for nome, f in cls._fields.items():
        if nome in ocultar or nome in _TECNICOS or not getattr(f, "column", False) or getattr(f, "generated", False):
            continue
        tipo = tipo_do_campo(f)
        if not tipo:
            continue
        item = {"n": nome, "l": f.string or nome, "t": tipo}
        if tipo == "selecao":
            opcoes = f.selection if isinstance(f.selection, (list, tuple)) else []
            item["o"] = [[str(a), str(b)] for a, b in opcoes]
        out.append(item)
    return sorted(out, key=lambda c: c["l"].lower())


def dados_filtro(cls, ocultar=frozenset()) -> str:
    """JSON para a tela: campos e os operadores de cada tipo."""
    return json.dumps({"campos": campos_filtro(cls, ocultar), "ops": {k: [list(o) for o in v] for k, v in OPERADORES.items()}},
                      ensure_ascii=False)


# --------------------------------------------------------------------------- busca por campo (s)
def parse_s(valores: list[str], spec) -> list[tuple[str, str]]:
    """``campo:texto`` dos campos que a busca da lista declara; o resto é ignorado."""
    validos = {n for n, _l, _d in spec.campos}
    out = []
    for v in valores:
        campo, _, texto = (v or "").partition(":")
        if campo in validos and texto.strip():
            out.append((campo, texto.strip()))
    return out


def dominio_campos(spec, pares: list[tuple[str, str]]):
    """Mesmo campo com vários textos: OU. Campos diferentes: E."""
    digitos = {n: d for n, _l, d in spec.campos}
    por_campo: dict[str, list] = {}
    for campo, texto in pares:
        so_num = "".join(ch for ch in texto if ch.isdigit())
        por_campo.setdefault(campo, []).append(Filter.ilike(campo, (so_num or texto) if digitos.get(campo) else texto))
    nos = [Filter.or_(*itens) for itens in por_campo.values()]
    return Filter.and_(*nos) if nos else Filter.TRUE


CONHECIDOS = ("codigo", "sku", "gtin", "nome", "descricao", "cpf_cnpj", "email", "telefone", "placa", "numero_serie", "numero")


def completar_campos(env, spec, model: str) -> None:
    """Além dos campos da visão de busca, oferece as colunas de texto da lista e os códigos conhecidos
    (código de barras, e-mail, telefone…), como as opções "Buscar <campo> para: x" do Odoo."""
    from .. import views as V

    cls = spec.cls
    ja = {n for n, _l, _d in spec.campos}
    colunas, rotulos = [], {}
    try:
        raiz, _v, _e = V.resolve(env.conn, model, "list", ramo=V.ramo_do_env(env))
        for el in raiz:
            if el.tag == "field" and el.get("name"):
                colunas.append(el.get("name"))
                rotulos[el.get("name")] = el.get("string")
    except Exception:  # noqa: BLE001 — modelo sem lista
        pass
    ramo = V.ramo_do_env(env)
    so_oficina = {"placa"} if ramo == "petshop" else set()    # pet shop não busca por placa
    so_oficina |= set(campos_fora_do_ramo(model, ramo)) | ({"placa", "numero_serie"} if ramo in ("salao", "barbearia") else set())
    for n in colunas + list(CONHECIDOS):
        f = cls._fields.get(n)
        if n in so_oficina or n in ja or n in _TECNICOS or f is None or not getattr(f, "column", False) or tipo_do_campo(f) != "texto":
            continue
        spec.campos.append((n, rotulos.get(n) or f.string or n, False))
        ja.add(n)


def rotulo_campo(spec, campo: str) -> str:
    return next((l for n, l, _d in spec.campos if n == campo), campo)


# --------------------------------------------------------------------------- filtro personalizado (c)
def _valor_tipado(item: dict, texto: str):
    t = item["t"]
    texto = (texto or "").strip()
    if t == "numero":
        return Decimal(texto.replace(",", "."))
    if t == "data":
        if "/" in texto:
            d, m, a = texto.split("/")
            return dt.date(int(a), int(m), int(d))
        return dt.date.fromisoformat(texto[:10])
    if t == "selecao":
        if texto not in {v for v, _l in item.get("o", [])}:
            raise ValueError("opção inválida")
        return texto
    if not texto:
        raise ValueError("valor vazio")
    return texto


def parse_c(valores: list[str], cls) -> list[dict]:
    """Condições ``campo|operador|valor`` válidas para o modelo; as inválidas são descartadas."""
    catalogo = {c["n"]: c for c in campos_filtro(cls)}
    out = []
    for bruto in valores:
        partes = (bruto or "").split("|", 2)
        if len(partes) < 2:
            continue
        campo, op = partes[0], partes[1]
        texto = partes[2] if len(partes) > 2 else ""
        item = catalogo.get(campo)
        if item is None or op not in {o for o, _l in OPERADORES[item["t"]]}:
            continue
        cond = {"campo": campo, "op": op, "tipo": item["t"], "bruto": bruto, "rotulo": item["l"], "texto": texto, "item": item}
        if op not in SEM_VALOR:
            try:
                cond["valor"] = _valor_tipado(item, texto)
            except (ValueError, InvalidOperation, TypeError):
                continue
        out.append(cond)
    return out


def _no(c: dict, cls):
    campo, op, tipo = c["campo"], c["op"], c["tipo"]
    v = c.get("valor")
    f = Filter
    if op == "verdadeiro":
        return f.eq(campo, True)
    if op == "falso":
        return f.or_(f.eq(campo, False), f.is_null(campo))
    if op == "definido":
        return f.and_(f.not_null(campo), f.ne(campo, "")) if tipo == "texto" else f.not_null(campo)
    if op == "nao_definido":
        return f.or_(f.is_null(campo), f.eq(campo, "")) if tipo == "texto" else f.is_null(campo)
    if op == "contem":
        return f.ilike(campo, v)
    if op == "nao_contem":
        return f.or_(f.is_null(campo), f.not_(f.ilike(campo, v)))
    datahora = isinstance(cls._fields[campo], F.Datetime)
    if tipo == "data" and datahora:                       # data digitada contra data e hora: compara pelo dia inteiro
        ini = dt.datetime.combine(v, dt.time.min, tzinfo=dt.timezone.utc)
        fim = ini + dt.timedelta(days=1)
        return {"igual": f.and_(f.ge(campo, ini), f.lt(campo, fim)),
                "maior": f.ge(campo, fim), "menor": f.lt(campo, ini),
                "maior_igual": f.ge(campo, ini), "menor_igual": f.lt(campo, fim)}[op]
    if op == "igual":
        return f.eq(campo, v)
    if op == "diferente":
        return f.or_(f.ne(campo, v), f.is_null(campo))
    return {"maior": f.gt, "menor": f.lt, "maior_igual": f.ge, "menor_igual": f.le}[op](campo, v)


def dominio_condicoes(cls, conds: list[dict]):
    return Filter.and_(*[_no(c, cls) for c in conds]) if conds else Filter.TRUE


def rotulo_condicao(c: dict) -> str:
    ops = dict(OPERADORES[c["tipo"]])
    texto = ops[c["op"]]
    if c["op"] in SEM_VALOR:
        return f"{c['rotulo']} {texto}"
    valor = c["texto"]
    if c["tipo"] == "selecao":
        valor = dict(c["item"].get("o", [])).get(c["texto"], c["texto"])
    return f"{c['rotulo']} {texto} {valor}"


# --------------------------------------------------------------------------- favoritos
def _tem_tabela(env) -> bool:
    return env.conn.execute("SELECT to_regclass('settings_busca_favorita')").fetchone()[0] is not None


PONTO_REGISTROS = "ponto.registros"
PONTO_FAVORITO_PARAMS = frozenset(("q", "f", "g", "inicio", "fim", "tipo", "origem",
                                  "filial", "centro_custo", "departamento", "gestor", "escala"))


def chave_favorito_ponto(empresa) -> str:
    return f"{PONTO_REGISTROS}:{empresa}"


def consulta_limpa(consulta: str, chaves=CHAVES_FAVORITO) -> str:
    """Só os parâmetros de busca (sem página): o que a lista entende ao abrir."""
    pares = [(k, v) for k, v in parse_qsl((consulta or "").lstrip("?"), keep_blank_values=False) if k in chaves]
    return urlencode(pares)


def listar_favoritos(env, user_id, model: str) -> list[dict]:
    if model == "core.produto" and modo_lab(env.conn):
        return []
    if not user_id or not _tem_tabela(env):
        return []
    rows = env.conn.execute(
        """SELECT id, nome, consulta, padrao, compartilhada, user_id FROM settings_busca_favorita
            WHERE model = %s AND (user_id = %s OR compartilhada) ORDER BY nome""", (model, user_id)).fetchall()
    return [{"id": str(r[0]), "nome": r[1], "consulta": r[2], "padrao": bool(r[3]) and r[5] == user_id,
             "compartilhada": bool(r[4]), "meu": r[5] == user_id} for r in rows]


def salvar_favorito(env, user_id, model: str, nome: str, consulta: str, padrao: bool = False, compartilhada: bool = False) -> str:
    if model == "core.produto" and modo_lab(env.conn):
        raise ValueError("Favoritos de produto indisponíveis durante a revisão de permissões.")
    nome = (nome or "").strip()[:80]
    ponto = model.startswith(PONTO_REGISTROS + ":")
    consulta = consulta_limpa(consulta, PONTO_FAVORITO_PARAMS if ponto else CHAVES_FAVORITO)
    if ponto:
        compartilhada = False
    if not nome:
        raise ValueError("Dê um nome à busca.")
    if not consulta:
        raise ValueError("Não há busca ou filtro para salvar.")
    if not _tem_tabela(env):
        raise ValueError("Favoritos ainda não estão disponíveis.")
    if padrao:
        env.conn.execute("UPDATE settings_busca_favorita SET padrao = false WHERE user_id = %s AND model = %s", (user_id, model))
    rid = uuid.uuid4()
    env.conn.execute(
        """INSERT INTO settings_busca_favorita (id, user_id, model, nome, consulta, padrao, compartilhada)
           VALUES (%s, %s, %s, %s, %s, %s, %s)""", (rid, user_id, model, nome, consulta, padrao, compartilhada))
    return str(rid)


def excluir_favorito(env, user_id, favorito_id) -> bool:
    if not _tem_tabela(env):
        return False
    cur = env.conn.execute(
        """DELETE FROM settings_busca_favorita WHERE id = %s AND user_id = %s
               AND (model NOT LIKE 'ponto.registros:%%' OR model = %s)""",
        (favorito_id, user_id, chave_favorito_ponto(env.company_id)),
    )
    return cur.rowcount > 0


def favorito_padrao(env, user_id, model: str) -> str:
    if model == "core.produto" and modo_lab(env.conn):
        return ""
    if not user_id or not _tem_tabela(env):
        return ""
    r = env.conn.execute("SELECT consulta FROM settings_busca_favorita WHERE user_id = %s AND model = %s AND padrao LIMIT 1",
                         (user_id, model)).fetchone()
    return r[0] if r else ""


def grupo_valido(spec, campo: str) -> bool:
    """Agrupamento personalizado: qualquer campo de texto da busca (além dos grupos da visão)."""
    return bool(campo) and any(n == campo for n, _l, _d in spec.campos)
