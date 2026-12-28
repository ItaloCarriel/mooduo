"""Prova pura da classificação; prova DB/canais em test_promocoes_uso e adaptadores."""
from contextlib import nullcontext
from types import SimpleNamespace
from uuid import uuid4

import pytest
from psycopg.errors import LockNotAvailable

from mooduo.addons.mooduo_catalogo.promocoes_identidade import cliente_identificado


@pytest.mark.parametrize("nome,doc,elegivel", [("Cliente sintético", None, True),
    ("  CONSUMIDOR FINAL ", None, False), ("Consumidor não identificado", "", False),
    ("Cadastro genérico", "000.000.000-00", False), ("Cliente sintético", "", True), ("", None, False)])
def test_classificacao_sem_exigir_cpf(nome, doc, elegivel):
    pid, cid = uuid4(), uuid4()
    def consultar(sql, args):
        assert args == (cid, pid)
        assert "company_id=%s" in sql and "ativo AND eh_cliente AND deleted_at IS NULL" in sql
        assert "FOR SHARE NOWAIT" in sql
        return SimpleNamespace(fetchone=lambda: (pid, nome, doc))
    env = SimpleNamespace(company_id=cid, conn=SimpleNamespace(transaction=nullcontext, execute=consultar))
    assert cliente_identificado(env, pid, bloquear=True) == (str(pid) if elegivel else "")


def test_sem_cadastro_ou_disputa_falha_fechada():
    pid, cid = uuid4(), uuid4()
    env = SimpleNamespace(company_id=cid, conn=SimpleNamespace(transaction=nullcontext,
        execute=lambda *a: SimpleNamespace(fetchone=lambda: None)))
    assert not cliente_identificado(env, pid)
    assert not cliente_identificado(env, "invalido")
    assert not cliente_identificado(env, None)
    def ocupado(*a):
        raise LockNotAvailable()
    env.conn.execute = ocupado
    with pytest.raises(ValueError, match="cadastro do cliente está em atualização"):
        cliente_identificado(env, pid, bloquear=True)
