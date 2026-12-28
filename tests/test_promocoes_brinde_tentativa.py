"""Preparação de tentativa fiscal sem rede, autorização ou numeração real."""
from contextlib import contextmanager
from types import SimpleNamespace

import pytest
from psycopg.pq import TransactionStatus

from mooduo.addons.mooduo_entrada import promocoes_brinde_intencao as I
from mooduo.addons.mooduo_entrada import promocoes_brinde_tentativa as T
from tests.test_fiscal_nfe import assinador as assinador
from tests.test_promocoes_brinde_conciliacao import _fixture


def test_envelope_autorizacao_e_consulta_sem_transporte(assinador):
    uso, reg, kw = _fixture(assinador)
    xml = reg["xml_assinado"].encode()
    identidade = I.identidade(uso, xml, certificado_der=assinador.certificado_der, **kw)
    p = T._envelope(identidade, xml, operacao="autorizacao", lote="000000000000001", agora=kw["agora"])
    assert p == T._envelope(identidade, xml, operacao="autorizacao", lote="000000000000001", agora=kw["agora"])
    assert p["requisicao_sha256"] != T._envelope(
        identidade, xml, operacao="autorizacao", lote="000000000000002", agora=kw["agora"])["requisicao_sha256"]
    c = T._envelope(identidade, xml, operacao="consulta", lote=None, agora=kw["agora"])
    assert c["requisicao_sha256"] != p["requisicao_sha256"]
    assert "xml" not in p and "url" not in p
    with pytest.raises(ValueError, match="divergente"):
        T._envelope(identidade, xml + b"\n", operacao="consulta", lote=None, agora=kw["agora"])
    with pytest.raises(ValueError, match="divergente"):
        T._envelope({**identidade, "ambiente": 1}, xml, operacao="consulta", lote=None, agora=kw["agora"])
    with pytest.raises(ValueError, match="lote"):
        T._envelope(identidade, xml, operacao="consulta", lote="000000000000001", agora=kw["agora"])


@pytest.mark.parametrize("autocommit,status", [(False, TransactionStatus.IDLE),
                                               (True, TransactionStatus.INTRANS)])
def test_rejeita_savepoint_ou_conexao_nao_autocommit(autocommit, status):
    conn = SimpleNamespace(autocommit=autocommit, info=SimpleNamespace(transaction_status=status))
    with pytest.raises(RuntimeError, match="conexão independente"):
        T.preparar_claim(conn, empresa="A", autor="admin", canal="pdv", referencia="r", operacao="autorizacao")


def test_claim_so_retorna_depois_de_commit(monkeypatch):
    eventos = []
    @contextmanager
    def duravel(*args, **kwargs):
        eventos.append("BEGIN")
        yield object()
        eventos.append("COMMIT")
    def preparar(*args, **kwargs):
        eventos.append("INSERT")
        return {"estado": "intencao_registrada", "permite_consumir": False}
    monkeypatch.setattr(T, "_transacao_duravel", duravel)
    monkeypatch.setattr(T, "_preparar_claim", preparar)
    assert T.preparar_claim(None, empresa="A", autor="admin", canal="pdv", referencia="r",
                            operacao="autorizacao")["permite_consumir"] is False
    assert eventos == ["BEGIN", "INSERT", "COMMIT"]
    @contextmanager
    def falha_commit(*args, **kwargs):
        yield object()
        raise RuntimeError("commit falhou")
    monkeypatch.setattr(T, "_transacao_duravel", falha_commit)
    with pytest.raises(RuntimeError, match="commit falhou"):
        T.preparar_claim(None, empresa="A", autor="admin", canal="pdv", referencia="r", operacao="autorizacao")


def test_wrapper_transacao_topo_real_e_rollback(conn, companies, monkeypatch):
    """Banco exclusivo de testes: não grava nenhuma tentativa fiscal real."""
    from mooduo.orm import AccessError

    cid = companies["A"]
    admin = conn.execute("SELECT id FROM core_user WHERE login='admin'").fetchone()[0]
    ana = conn.execute("SELECT id FROM core_user WHERE login='ana'").fetchone()[0]
    conn.execute("CREATE TEMP TABLE brinde_claim_sentinela (n int) ON COMMIT PRESERVE ROWS")
    def preparar(env, *args, **kwargs):
        assert env.company_ids == (cid,)
        assert conn.execute("SHOW synchronous_commit").fetchone()[0] == "on"
        conn.execute("INSERT INTO brinde_claim_sentinela VALUES(1)")
        return {"permite_consumir": False}
    monkeypatch.setattr(T, "_preparar_claim", preparar)
    def executar(autor):
        return T.preparar_claim(conn, empresa=cid, autor=autor, canal="pdv",
                                referencia="fixture", operacao="autorizacao")
    with pytest.raises(AccessError):
        executar(ana)
    assert executar(admin)["permite_consumir"] is False
    assert conn.info.transaction_status == TransactionStatus.IDLE
    assert conn.execute("SELECT count(*) FROM brinde_claim_sentinela").fetchone()[0] == 1
    def falha(env, *args, **kwargs):
        conn.execute("INSERT INTO brinde_claim_sentinela VALUES(2)")
        raise ValueError("simulação de falha")
    monkeypatch.setattr(T, "_preparar_claim", falha)
    with pytest.raises(ValueError, match="simulação de falha"):
        executar(admin)
    assert conn.info.transaction_status == TransactionStatus.IDLE
    assert conn.execute("SELECT n FROM brinde_claim_sentinela").fetchall() == [(1,)]
