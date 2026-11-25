"""Cadastros compartilhados 'Genérico' (linha, sublinha, marca e fabricante).

Valem para todas as empresas (``company_id`` nulo). A migration ``0022_generico``
garante os registros numa base nova; daqui eles também são recriados se alguém
os apagar, e preenchem o produto novo quando o campo vier vazio (tela, API ou
importação). O usuário pode trocar o valor.
"""

from __future__ import annotations

from mooduo.orm import Filter

NOME = "Genérico"
NOMES = ("Genérico", "Generico")

CAMPOS = (
    ("fabricante_id", "catalogo.fabricante"),
    ("marca_id", "catalogo.marca"),
    ("linha_id", "catalogo.linha"),
    ("sublinha_id", "catalogo.sublinha"),
)


def _e_generico(nome: str | None) -> bool:
    return (nome or "").strip().casefold() in {n.casefold() for n in NOMES}


def _buscar(env, model: str):
    if model not in env:
        return None
    M = env[model]
    achou = M.search(Filter.and_(Filter.is_null("company_id"), Filter.in_("nome", list(NOMES))),
                     order="local_created_at, id", limit=1)
    return achou if achou else None


def id_generico(env, model: str):
    rec = _buscar(env, model)
    return rec.id if rec else None


def garantir_genericos(env) -> dict:
    """Cria (ou reaproveita) os quatro cadastros compartilhados. Idempotente."""
    ids = {}
    fab = _buscar(env, "catalogo.fabricante")
    if not fab and "catalogo.fabricante" in env:
        fab = env["catalogo.fabricante"].create({"nome": NOME, "shared": True})
    if fab:
        ids["catalogo.fabricante"] = fab.id

    lin = _buscar(env, "catalogo.linha")
    if not lin and "catalogo.linha" in env:
        lin = env["catalogo.linha"].create({"nome": NOME, "shared": True})
    if lin:
        ids["catalogo.linha"] = lin.id

    marca = _buscar(env, "catalogo.marca")
    if not marca and "catalogo.marca" in env:
        vals = {"nome": NOME, "shared": True}
        if fab:
            vals["fabricante_id"] = fab.id
        marca = env["catalogo.marca"].create(vals)
    elif marca and fab and not marca.fabricante_id:
        marca.write({"fabricante_id": fab.id})
    if marca:
        ids["catalogo.marca"] = marca.id

    sub = _buscar(env, "catalogo.sublinha")
    if not sub and "catalogo.sublinha" in env and lin:
        sub = env["catalogo.sublinha"].create({"nome": NOME, "shared": True, "linha_id": lin.id})
    if sub:
        ids["catalogo.sublinha"] = sub.id
    return ids


def default_fabricante(env):
    garantir_genericos(env)
    return id_generico(env, "catalogo.fabricante")


def default_marca(env):
    garantir_genericos(env)
    return id_generico(env, "catalogo.marca")


def default_linha(env):
    garantir_genericos(env)
    return id_generico(env, "catalogo.linha")


def default_sublinha(env):
    garantir_genericos(env)
    return id_generico(env, "catalogo.sublinha")


def aplicar_genericos(env, vals: dict, atual: dict | None = None) -> dict:
    """Preenche fabricante, marca, linha e sublinha quando vierem vazios.

    A sublinha Genérico só entra se a linha também estiver vazia ou já for a
    linha Genérico (a sublinha depende da linha).
    """
    garantir_genericos(env)
    m = {**(atual or {}), **vals}
    for campo, modelo in CAMPOS:
        if campo == "sublinha_id":
            continue
        if not m.get(campo):
            gid = id_generico(env, modelo)
            if gid:
                vals[campo] = gid
                m[campo] = gid
    if not m.get("sublinha_id"):
        linha_gen = id_generico(env, "catalogo.linha")
        if not m.get("linha_id") or m.get("linha_id") == linha_gen:
            sid = id_generico(env, "catalogo.sublinha")
            if sid:
                vals["sublinha_id"] = sid
        else:
            # impede o default do campo de colocar a sublinha Genérico numa linha de outra família
            vals["sublinha_id"] = None
    return vals
