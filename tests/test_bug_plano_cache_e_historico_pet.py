"""Bug #207 (cached plan must not change result type em /servicos/ativos) e Bug #193 (histórico do pet com
data e data-hora misturadas em /petshop/pets)."""

from __future__ import annotations

import datetime as dt
import uuid
from types import SimpleNamespace

from mooduo import db
from mooduo.config import settings


def test_conexao_sem_prepared_statement_aguenta_alteracao_de_tabela(database):
    c = db.connect(settings)
    try:
        assert c.prepare_threshold is None
        with c.transaction(force_rollback=True):
            c.execute("CREATE TEMP TABLE bug207 (a int)")
            c.execute("INSERT INTO bug207 VALUES (1)")
            for _ in range(8):                      # passa do limite padrão (5) em que o psycopg prepara a consulta
                c.execute("SELECT t.* FROM bug207 t WHERE t.a = %s", (1,)).fetchall()
            c.execute("ALTER TABLE bug207 ADD COLUMN b text")   # como o Estúdio ou uma migração fazem
            assert c.execute("SELECT t.* FROM bug207 t WHERE t.a = %s", (1,)).fetchall() == [(1, None)]
    finally:
        c.close()


def test_pool_tambem_nao_prepara(database):
    pool = db.init_pool(settings)
    with pool.connection() as c:
        assert c.prepare_threshold is None


class _Conn:
    def __init__(self, ordens, termos):
        self._res = [ordens, termos]

    def execute(self, *_a):
        rows = self._res.pop(0)
        return SimpleNamespace(fetchall=lambda: rows)


def test_historico_do_pet_ordena_data_e_data_hora_misturadas():
    from mooduo.addons.mooduo_petshop.models import _historico_do_pet

    ordens = [("OS/2026/00001", dt.datetime(2026, 11, 20, 9, 30), "aberta", "Em atendimento"),
              ("OS/2026/00002", dt.datetime(2026, 11, 22, 8, 0, tzinfo=dt.timezone.utc), "feito", "")]
    termos = [("Termo de banho", dt.date(2026, 11, 21), "pendente", None),
              ("Termo sem data", None, "cancelado", None)]
    rec = SimpleNamespace(_records=[{"id": uuid.uuid4()}], env=SimpleNamespace(conn=_Conn(ordens, termos)))
    linhas = _historico_do_pet(rec).split("\n")              # antes: TypeError datetime x date
    assert [ln.split("|")[2] for ln in linhas] == ["OS/2026/00002", "Termo de banho", "OS/2026/00001", "Termo sem data"]
