"""País, estados e municípios do Brasil, no papel de res.country, res.country.state e res.city.

A lista vem do IBGE (municípios e UFs). O código do país é o da nota fiscal (Brasil, 1058).
Roda uma vez na subida: se o Brasil já tem os municípios, não grava de novo.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

from mooduo.orm.domain import Filter

from . import models

log = logging.getLogger("mooduo.clientes.localidades")

_ARQUIVO = Path(__file__).resolve().parent / "data" / "brasil.json"
_LOTE = 1000


def _dados() -> dict:
    return json.loads(_ARQUIVO.read_text(encoding="utf-8"))


def aplicar(env) -> int:
    """Grava o que ainda falta. Devolve quantas cidades entrou nesta passada."""
    dados = _dados()
    models._carregando_localidades = True
    try:
        return _aplicar(env, dados)
    finally:
        models._carregando_localidades = False


def _aplicar(env, dados: dict) -> int:
    info = dados["pais"]
    pais = env["clientes.pais"].search(Filter.eq("codigo", info["codigo"]), limit=1)
    if not pais:
        pais = env["clientes.pais"].create({"shared": True, **info})
    pais_id = pais.id

    estados = env["clientes.estado"]
    tem = {r.codigo: r.id for r in estados.search(Filter.eq("pais_id", pais_id), limit=100)}
    faltam = [{"shared": True, "pais_id": pais_id, **e} for e in dados["estados"] if e["codigo"] not in tem]
    if faltam:
        for r in estados.create_batch(faltam):
            tem[r.codigo] = r.id

    cidades = env["clientes.cidade"]
    total = len(dados["cidades"])
    ja_tem = cidades.search_count(Filter.eq("pais_id", pais_id))
    if ja_tem >= total:
        return 0
    ja = {r.codigo_ibge for r in cidades.search(Filter.eq("pais_id", pais_id))} if ja_tem else set()
    novos = [
        {"shared": True, "pais_id": pais_id, "estado_id": tem[uf], "nome": nome, "codigo_ibge": ibge}
        for ibge, nome, uf in dados["cidades"]
        if ibge not in ja
    ]
    for i in range(0, len(novos), _LOTE):
        cidades.create_batch(novos[i:i + _LOTE])
    return len(novos)


def cidades_da_uf(env, uf: str) -> list[tuple]:
    """Cidades de uma UF: ``[(id, nome, código IBGE), ...]``. Lista vazia sem sigla."""
    sigla = "".join(ch for ch in (uf or "").upper() if ch.isalpha())
    if len(sigla) != 2:
        return []
    estados = env["clientes.estado"].search(Filter.eq("codigo", sigla), limit=20)
    if not estados:
        return []
    cidades = env["clientes.cidade"].search(
        Filter.in_("estado_id", estados.ids), order="nome", limit=5000)
    return [(r.id, r.nome, r.codigo_ibge or "") for r in cidades]


_IGUAL = (
    "regexp_replace(translate(lower(btrim({col})), "
    "'áàâãäéèêëíìîïóòôõöúùûüçñ', 'aaaaaeeeeiiiiooooouuuucn'), '[^a-z0-9]', '', 'g')"
)


def _ligar_por_nome(conn, tabela: str, nome: str, uf: str, *, tem_exclusao: bool) -> None:
    cidade = _IGUAL.format(col="c.nome")
    texto = _IGUAL.format(col=nome)
    viva = "AND p2.deleted_at IS NULL" if tem_exclusao else ""
    conn.execute(
        f"""UPDATE {tabela} p
               SET cidade_id = s.cid
              FROM (
                SELECT p2.id AS pid, (array_agg(c.id))[1] AS cid
                  FROM {tabela} p2
                  JOIN clientes_estado e
                    ON e.deleted_at IS NULL
                   AND ({uf} IS NULL OR btrim({uf}) = '' OR e.codigo = upper(btrim({uf})))
                  JOIN clientes_cidade c
                    ON c.estado_id = e.id AND c.deleted_at IS NULL
                   AND {cidade} = {texto}
                 WHERE p2.cidade_id IS NULL
                   {viva}
                   AND {nome} IS NOT NULL AND btrim({nome}) <> ''
                 GROUP BY p2.id
                HAVING count(DISTINCT c.id) = 1
              ) s
             WHERE p.id = s.pid""")


def ligar_cadastros(env) -> None:
    """Preenche cidade_id onde o cadastro já tinha o nome (e a UF) ou o código IBGE."""
    conn = env.conn
    conn.execute(
        """UPDATE core_company co
              SET cidade_id = c.id
             FROM clientes_cidade c
            WHERE co.cidade_id IS NULL
              AND c.deleted_at IS NULL
              AND btrim(co.municipio_ibge::text) = c.codigo_ibge""")
    _ligar_por_nome(conn, "core_parceiro", "p2.cidade", "p2.estado", tem_exclusao=True)
    _ligar_por_nome(conn, "core_company", "p2.municipio", "p2.uf", tem_exclusao=False)


def garantir(conn) -> None:
    """Chamado na subida, depois que já existe alguma empresa."""
    from mooduo.db import env_transaction

    ids = [r[0] for r in conn.execute("SELECT id FROM core_company").fetchall()]
    if not ids:
        return
    with env_transaction(conn, user_id=None, company_id=ids[0], company_ids=ids) as env:
        novas = aplicar(env)
        ligar_cadastros(env)
    log.info("localidades do Brasil conferidas%s", f" ({novas} cidades novas)" if novas else "")
