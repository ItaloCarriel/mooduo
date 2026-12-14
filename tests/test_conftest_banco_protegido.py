"""A trava do banco de teste recusa nomes que apontem para os bancos principais e papéis de produção.

As funções testadas não abrem conexão; o banco que a sessão usa é só o de teste (fixture autouse do conftest).
"""

import pytest

from tests import _banco_teste
from tests._banco_teste import nome_banco_teste, papel_banco_teste, validar_nome_banco_teste


@pytest.mark.parametrize("nome", ["mooduo", "mooduo_cloud", "producao", "", "teste_mooduo_test", "mooduo_test_" + "x" * 46])
def test_recusa_nome_que_nao_e_de_teste(monkeypatch, nome):
    monkeypatch.setenv("MOODUO_TEST_DB_NAME", nome)
    with pytest.raises(RuntimeError, match="recusado"):
        nome_banco_teste()


def test_recusa_banco_principal_mesmo_com_prefixo(monkeypatch):
    monkeypatch.setattr(_banco_teste, "BANCOS_PROTEGIDOS", _banco_teste.BANCOS_PROTEGIDOS | {"mooduo_test_prod"})
    with pytest.raises(RuntimeError, match="recusado"):
        validar_nome_banco_teste("mooduo_test_prod")


@pytest.mark.parametrize("nome", ["mooduo_test", "mooduo_test_claude", "mooduo_test_ambiente_seguro"])
def test_aceita_nomes_mooduo_test(monkeypatch, nome):
    monkeypatch.setenv("MOODUO_TEST_DB_NAME", nome)
    assert nome_banco_teste() == nome


def _sem_conexao(monkeypatch):
    """Qualquer tentativa de conectar falha o teste: a recusa tem de vir antes."""
    import psycopg

    def proibido(*a, **k):
        raise AssertionError("papel_banco_teste não pode abrir conexão")

    monkeypatch.setattr(psycopg, "connect", proibido)
    monkeypatch.setattr(psycopg.Connection, "connect", proibido)


@pytest.mark.parametrize("usuario", ["mooduo_app", "mooduo_cloud", "postgres", " mooduo_app ", "mooduo-test", "Mooduo_Test"])
def test_recusa_papel_de_producao(monkeypatch, usuario):
    _sem_conexao(monkeypatch)
    monkeypatch.setenv("MOODUO_TEST_DB_USER", usuario)
    monkeypatch.setenv("MOODUO_TEST_DB_PASSWORD", "qualquer")
    with pytest.raises(RuntimeError, match="recusado"):
        papel_banco_teste()


def test_recusa_papel_de_producao_configurado(monkeypatch):
    """O MOODUO_DB_USER de antes do conftest (o de produção do container) também é protegido."""
    _sem_conexao(monkeypatch)
    monkeypatch.setenv("_MOODUO_ORIG_MOODUO_DB_USER", "app_da_loja")
    monkeypatch.setenv("MOODUO_TEST_DB_USER", "app_da_loja")
    monkeypatch.setenv("MOODUO_TEST_DB_PASSWORD", "qualquer")
    with pytest.raises(RuntimeError, match="recusado"):
        papel_banco_teste()


def test_recusa_superusuario_da_url_de_admin(monkeypatch):
    """O bootstrap faria ALTER ROLE ... NOSUPERUSER no superusuário que ele mesmo usa."""
    _sem_conexao(monkeypatch)
    monkeypatch.setenv("MOODUO_TEST_ADMIN_DATABASE_URL", "postgresql://dono_do_servidor:x@db:5432/postgres")
    monkeypatch.setenv("MOODUO_TEST_DB_USER", "dono_do_servidor")
    monkeypatch.setenv("MOODUO_TEST_DB_PASSWORD", "qualquer")
    with pytest.raises(RuntimeError, match="recusado"):
        papel_banco_teste()


@pytest.mark.parametrize("faltando", ["MOODUO_TEST_DB_USER", "MOODUO_TEST_DB_PASSWORD"])
def test_recusa_sem_papel_de_teste(monkeypatch, faltando):
    _sem_conexao(monkeypatch)
    monkeypatch.setenv("MOODUO_TEST_DB_USER", "mooduo_test")
    monkeypatch.setenv("MOODUO_TEST_DB_PASSWORD", "qualquer")
    monkeypatch.delenv(faltando)
    with pytest.raises(RuntimeError, match="não configurado"):
        papel_banco_teste()


def test_aceita_papel_de_teste(monkeypatch):
    _sem_conexao(monkeypatch)
    monkeypatch.setenv("MOODUO_TEST_DB_USER", "mooduo_test")
    monkeypatch.setenv("MOODUO_TEST_DB_PASSWORD", "segredo-de-teste")
    assert papel_banco_teste() == ("mooduo_test", "segredo-de-teste")


@pytest.mark.parametrize("senha", ["com espaco", "aspa'simples", 'aspa"dupla', "barra\\invertida", "quebra\nlinha", "tab\tulacao"])
def test_recusa_senha_que_quebra_o_dsn(monkeypatch, senha):
    """O app monta o DSN como "password=<senha>" sem aspas: esses caracteres quebram a conexão ou mudam a senha lida."""
    _sem_conexao(monkeypatch)
    monkeypatch.setenv("MOODUO_TEST_DB_USER", "mooduo_test")
    monkeypatch.setenv("MOODUO_TEST_DB_PASSWORD", senha)
    with pytest.raises(RuntimeError, match="não pode ter espaço"):
        papel_banco_teste()


def test_aceita_senha_com_simbolos_seguros(monkeypatch):
    _sem_conexao(monkeypatch)
    monkeypatch.setenv("MOODUO_TEST_DB_USER", "mooduo_test")
    monkeypatch.setenv("MOODUO_TEST_DB_PASSWORD", "Ab1-_.~!@#%&*")
    assert papel_banco_teste() == ("mooduo_test", "Ab1-_.~!@#%&*")
