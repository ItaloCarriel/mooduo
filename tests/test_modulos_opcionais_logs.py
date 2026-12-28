"""Regressões do ambiente sem Serviços/Website, em banco de teste descartável."""
from contextlib import contextmanager
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from mooduo.addons.mooduo_website import servico as WS
from mooduo.orm import registry
from mooduo.seed import ADMIN_PASSWORD
from mooduo.web import app as W
from mooduo.web import site_web as SW


@contextmanager
def _desinstalado(conn, modulo):
    anterior = conn.execute("SELECT state FROM mooduo_module_state WHERE name=%s", (modulo,)).fetchone()
    assert anterior is not None
    conn.execute("UPDATE mooduo_module_state SET state='uninstalled' WHERE name=%s", (modulo,))
    try:
        yield
    finally:
        conn.execute("UPDATE mooduo_module_state SET state=%s WHERE name=%s", (anterior[0], modulo))
        W.atualizar_modulos_ativos()


def test_ficha_usuario_sem_modulo_servicos(conn, monkeypatch):
    # O admin de demonstração possui parceiro gerado na inicialização.
    uid, pid = conn.execute("SELECT id,parceiro_id FROM core_user WHERE login='admin'").fetchone()
    assert pid
    with _desinstalado(conn, "mooduo_service"):
        def nao_consultar(*args, **kwargs):
            pytest.fail("A ficha de usuário não pode consultar svc_ordem desinstalado")

        monkeypatch.setattr(registry.get("svc.ordem"), "search_count", nao_consultar)
        with TestClient(W.app) as c:
            assert c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 200
            r = c.get(f"/configuracoes/usuarios/{uid}")
            assert r.status_code == 200
            assert "Cadastro em Parceiros" in r.text and "Administrador" in r.text


def test_endereco_sem_website_nao_executa_sql_opcional(monkeypatch):
    # Simula exatamente banco em que a tabela opcional nunca foi criada.
    conn = Mock()
    conn.execute.return_value.fetchone.return_value = None

    class Pool:
        @contextmanager
        def connection(self):
            yield conn

    monkeypatch.setattr(SW.db, "init_pool", lambda: Pool())
    monkeypatch.setattr(SW, "_DOMINIOS", {"em": 0.0, "chaves": frozenset()})
    monkeypatch.setattr(SW.time, "monotonic", lambda: 31.0)
    assert SW.chave_do_host("homologacao.mooduo.com.br") is None
    assert WS.achar_endereco(conn, "qa-site") is None
    assert conn.execute.call_count == 2
    assert all("mooduo_module_state" in args[0] and args[1] == ("mooduo_website",)
               for args, _ in conn.execute.call_args_list)


def test_host_website_inativo_e_rota_publica_404(conn, monkeypatch):
    with _desinstalado(conn, "mooduo_website"):
        monkeypatch.setattr(SW, "_DOMINIOS", {"em": 0.0, "chaves": frozenset()})
        assert SW.chave_do_host("homologacao.mooduo.com.br") is None
        assert WS.achar_endereco(conn, "qa-site") is None
        with TestClient(W.app, base_url="https://homologacao.mooduo.com.br") as c:
            assert c.get("/s/qa-site").status_code == 404
            assert c.get("/health").status_code == 200
