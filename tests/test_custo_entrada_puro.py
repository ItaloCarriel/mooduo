from types import SimpleNamespace

import pytest

from mooduo.orm import AccessError
from mooduo.orm.custo_entrada_lab import MODELOS, exigir_web, modelo_relacionado


class Conn:
    def __init__(self, db):
        self.db = db
        self.calls = []

    def execute(self, sql):
        self.calls.append(sql)
        assert sql == "SELECT current_database()"
        return self

    def fetchone(self):
        return (self.db,)


def test_entrada_recusa_apenas_em_lab_e_sem_consulta_de_documentos(monkeypatch):
    env = SimpleNamespace(conn=Conn("mooduo_test_entrada"))
    monkeypatch.delenv("MOODUO_ACESSO_OPERACIONAL_LAB", raising=False)
    for model in MODELOS:
        exigir_web(env, model)
    assert env.conn.calls == []
    monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
    for model in MODELOS:
        with pytest.raises(AccessError, match="Entrada de mercadoria"):
            exigir_web(env, "core.produto", model)
    assert len(env.conn.calls) == len(MODELOS)
    exigir_web(env, "entrada.cfop", "entrada.cfop_regra", "core.produto")
    assert len(env.conn.calls) == len(MODELOS)
    with pytest.raises(AccessError, match="banco de teste"):
        exigir_web(SimpleNamespace(conn=Conn("mooduo_producao")), "entrada.nota")


def test_resolve_vinculo_uuid_e_many2one_nativos():
    from mooduo.addons.mooduo_fatura.models import Movimento, PedidoCompra

    assert modelo_relacionado(PedidoCompra, "nota_entrada_id") == "entrada.nota"
    assert modelo_relacionado(Movimento, "entrada_nota_id") == "entrada.nota"
    assert modelo_relacionado(PedidoCompra, "nome") is None
    assert modelo_relacionado(Movimento, "nao_existe") is None
