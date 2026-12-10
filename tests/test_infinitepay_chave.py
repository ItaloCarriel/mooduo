"""Chave da API InfinitePay por empresa (credenciais.py): cifra, leitura, remoção, auditoria, acesso e telas.

Sem banco: python -m pytest tests/test_infinitepay_chave.py -k "cifra or cliente". Com banco: a suíte inteira do arquivo.
"""
import os
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx
import pytest

from mooduo import db
from mooduo.addons.mooduo_fatura import servico as F
from mooduo.addons.mooduo_infinitepay import credenciais as K
from mooduo.addons.mooduo_infinitepay.cliente import Cliente, InfinitePayErro
from mooduo.orm import AccessError, Environment
from mooduo.seed import ADMIN_PASSWORD

MESTRA = "mestra-simulada-de-teste-com-mais-de-32-caracteres"
OUTRA_MESTRA = "outra-mestra-simulada-de-teste-com-mais-de-32-caracteres"
VALOR = "chave-simulada-nao-real-123"
RAIZ = Path(__file__).resolve().parents[1] / "mooduo" / "addons" / "mooduo_infinitepay"


@pytest.fixture
def mestra(monkeypatch):
    monkeypatch.setenv(K.VARIAVEL_MESTRA, MESTRA)
    return MESTRA


def _conta_e_diario(env, codigo):
    conta = F.conta(env, "estoque")  # conta descartável de teste
    return env["fin.diario"].create({"nome": f"Recebível {codigo}", "codigo": codigo, "tipo": "banco",
                                     "conta_padrao_id": conta.id})


# ---------------------------------------------------------------- sem banco
def test_cifra_ida_e_volta_e_texto_cifrado_nao_contem_a_chave(mestra):
    token = K.cifrar(VALOR)
    assert VALOR not in token
    assert K.decifrar(token) == VALOR


@pytest.fixture
def mestra_automatica(monkeypatch, tmp_path):
    monkeypatch.delenv(K.VARIAVEL_MESTRA, raising=False)
    monkeypatch.setenv("MOODUO_DATA_DIR", str(tmp_path))
    return tmp_path / K.ARQUIVO_MESTRA


def test_sem_mestra_configurada_cifra_e_rele_do_disco(mestra_automatica):
    assert not mestra_automatica.exists()
    token = K.cifrar(VALOR)
    assert mestra_automatica.is_file()
    assert VALOR.encode() not in mestra_automatica.read_bytes()
    if os.name == "posix":
        assert mestra_automatica.stat().st_mode & 0o777 == 0o600
    assert K.decifrar(token) == VALOR


def test_cifra_primeiro_uso_concorrente_usa_uma_so_chave(mestra_automatica):
    with ThreadPoolExecutor(max_workers=8) as pool:
        tokens = list(pool.map(K.cifrar, [VALOR] * 16))
    assert all(K.decifrar(token) == VALOR for token in tokens)
    assert list(mestra_automatica.parent.iterdir()) == [mestra_automatica]


def test_cifra_nao_substitui_arquivo_invalido(mestra_automatica):
    mestra_automatica.write_bytes(b"invalid")
    mestra_automatica.chmod(0o600)
    with pytest.raises(K.ChaveIndisponivel, match="proteção"):
        K.cifrar(VALOR)
    assert mestra_automatica.read_bytes() == b"invalid"


def test_mestra_legada_curta_recusa_cifrar(monkeypatch, mestra_automatica):
    monkeypatch.setenv(K.VARIAVEL_MESTRA, "curta")
    with pytest.raises(K.ChaveIndisponivel):
        K.conferir_cifra(VALOR)
    assert not mestra_automatica.exists()


def test_mestra_errada_nao_decifra_e_nao_vaza_nada(monkeypatch, mestra):
    token = K.cifrar(VALOR)
    monkeypatch.setenv(K.VARIAVEL_MESTRA, OUTRA_MESTRA)
    with pytest.raises(K.ChaveIndisponivel) as exc:
        K.decifrar(token)
    assert token not in str(exc.value) and VALOR not in str(exc.value)
    assert exc.value.__cause__ is None and exc.value.__suppress_context__


def test_token_adulterado_nao_decifra(mestra):
    token = K.cifrar(VALOR)
    trocado = token[:-4] + ("AAAA" if not token.endswith("AAAA") else "BBBB")
    with pytest.raises(K.ChaveIndisponivel):
        K.decifrar(trocado)


@pytest.mark.parametrize("valor", ["", "   ", "com espaco", "x" * 501, None])
def test_valor_invalido_e_recusado(mestra, valor):
    with pytest.raises(InfinitePayErro):
        K.conferir_cifra(valor)


def test_cliente_usa_a_chave_da_empresa_e_nao_a_variavel(monkeypatch):
    monkeypatch.setenv("MOODUO_INFINITEPAY_TEST", "valor-da-variavel-nao-usar")
    recebida = {}

    def handler(req):
        recebida["chave"] = req.headers["X-Api-Key"]
        return httpx.Response(200, json={"success": True})

    with httpx.Client(transport=httpx.MockTransport(handler)) as c:
        Cliente("MOODUO_INFINITEPAY_TEST", c, chave_api=VALOR).consultar("loja", "pedido", "nsu", "slug")
    assert recebida["chave"] == VALOR


def test_cliente_sem_chave_nao_chega_a_rede():
    def handler(req):
        raise AssertionError("não deveria haver chamada de rede")

    with httpx.Client(transport=httpx.MockTransport(handler)) as c:
        with pytest.raises(InfinitePayErro):
            Cliente(None, c).criar({})


def test_erro_do_provedor_nao_mostra_chave_nem_corpo():
    with httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(403, text="corpo-sensivel"))) as c:
        with pytest.raises(InfinitePayErro) as exc:
            Cliente(None, c, chave_api=VALOR).criar({})
    assert VALOR not in str(exc.value) and "corpo-sensivel" not in str(exc.value)


# ---------------------------------------------------------------- banco (make_env: transação desfeita)
def test_guarda_le_e_remove_a_chave_da_empresa(make_env, mestra):
    with make_env("A") as env:
        cid = env.company_id
        assert K.situacao(env, cid) is None
        assert K.definir(env, cid, VALOR) == "cadastrar"
        assert K.situacao(env, cid) is not None
        guardado = env.conn.execute("SELECT segredo_enc FROM infinitepay_credencial WHERE company_id=%s",
                                    (cid,)).fetchone()[0]
        assert VALOR not in guardado
        assert K.chave_da_empresa(env, cid, None) == VALOR
        assert K.definir(env, cid, VALOR + "-2") == "alterar"
        assert K.chave_da_empresa(env, cid, None) == VALOR + "-2"
        assert K.remover(env, cid) is True
        assert K.remover(env, cid) is False
        assert K.situacao(env, cid) is None


def test_historico_registra_quem_e_quando_sem_valor(make_env, mestra):
    with make_env("A") as env:
        cid = env.company_id
        K.definir(env, cid, VALOR)
        K.definir(env, cid, VALOR + "-2")
        K.remover(env, cid)
        linhas = env.conn.execute("SELECT acao, usuario_id, quando FROM infinitepay_credencial_historico "
                                  "WHERE company_id=%s ORDER BY quando, acao", (cid,)).fetchall()
        assert sorted(l[0] for l in linhas) == ["alterar", "cadastrar", "remover"]
        assert all(l[2] is not None for l in linhas)
        todas = env.conn.execute("SELECT row_to_json(h)::text FROM infinitepay_credencial_historico h "
                                 "WHERE company_id=%s", (cid,)).fetchall()
        assert all(VALOR not in t[0] for t in todas)


def test_armazenamento_invalido_recusa_o_salvar(make_env, mestra_automatica):
    mestra_automatica.mkdir()
    with make_env("A") as env:
        cid = env.company_id
        with pytest.raises(K.ChaveIndisponivel):
            K.definir(env, cid, VALOR)
        assert K.situacao(env, cid) is None


def test_sem_mestra_o_envio_falha_e_nao_usa_a_variavel(make_env, monkeypatch, mestra):
    monkeypatch.setenv("MOODUO_INFINITEPAY_FALLBACK_TESTE", OUTRA_MESTRA)
    with make_env("A") as env:
        cid = env.company_id
        K.definir(env, cid, VALOR)
        monkeypatch.delenv(K.VARIAVEL_MESTRA)
        with pytest.raises(K.ChaveIndisponivel):
            K.chave_da_empresa(env, cid, "MOODUO_INFINITEPAY_FALLBACK_TESTE")


def test_mestra_errada_no_banco_falha_sem_vazar(make_env, monkeypatch, mestra):
    with make_env("A") as env:
        cid = env.company_id
        K.definir(env, cid, VALOR)
        monkeypatch.setenv(K.VARIAVEL_MESTRA, OUTRA_MESTRA)
        with pytest.raises(K.ChaveIndisponivel) as exc:
            K.chave_da_empresa(env, cid, None)
        assert VALOR not in str(exc.value)


def test_sem_cadastro_usa_a_variavel_do_piloto(make_env, monkeypatch, mestra):
    monkeypatch.setenv("MOODUO_INFINITEPAY_PILOTO_TESTE", VALOR)
    with make_env("A") as env:
        cid = env.company_id
        assert K.chave_da_empresa(env, cid, "MOODUO_INFINITEPAY_PILOTO_TESTE") == VALOR
        with pytest.raises(InfinitePayErro, match="Cadastre a chave"):
            K.chave_da_empresa(env, cid, None)


def test_com_cadastro_nao_cai_na_variavel(make_env, monkeypatch, mestra):
    monkeypatch.setenv("MOODUO_INFINITEPAY_PILOTO_TESTE", OUTRA_MESTRA)
    with make_env("A") as env:
        cid = env.company_id
        K.definir(env, cid, VALOR)
        assert K.chave_da_empresa(env, cid, "MOODUO_INFINITEPAY_PILOTO_TESTE") == VALOR


def test_modelo_cadastra_a_chave_sem_gravar_o_campo(make_env, mestra):
    with make_env("A") as env:
        diario = _conta_e_diario(env, "INFK1")
        cfg = env["infinitepay.config"].create({"nome": "Conta chave", "handle": "lojachave",
                                                "diario_id": diario.id, "url_publica": "https://erp.exemplo.com",
                                                "chave_api": VALOR})
        assert K.situacao(env, env.company_id) is not None
        linha = env.conn.execute("SELECT row_to_json(c)::text FROM infinitepay_config c WHERE id=%s",
                                 (cfg.id,)).fetchone()[0]
        assert VALOR not in linha and "chave_api" not in linha
        assert K.chave_da_empresa(env, env.company_id, None) == VALOR


def test_modelo_protecao_indisponivel_recusa_a_criacao(make_env, mestra_automatica):
    mestra_automatica.mkdir()
    with make_env("A") as env:
        diario = _conta_e_diario(env, "INFK2")
        with pytest.raises(ValueError):
            env["infinitepay.config"].create({"nome": "Sem mestra", "handle": "semmestra", "diario_id": diario.id,
                                              "url_publica": "https://erp.exemplo.com", "chave_api": VALOR})
        n = env.conn.execute("SELECT count(*) FROM infinitepay_config WHERE nome='Sem mestra'").fetchone()[0]
        assert n == 0


def test_modelo_troca_a_chave_na_edicao(make_env, mestra):
    with make_env("A") as env:
        diario = _conta_e_diario(env, "INFK3")
        cfg = env["infinitepay.config"].create({"nome": "Conta edita", "handle": "lojaedita",
                                                "diario_id": diario.id, "url_publica": "https://erp.exemplo.com"})
        assert K.situacao(env, env.company_id) is None
        cfg.write({"chave_api": VALOR})
        assert K.chave_da_empresa(env, env.company_id, None) == VALOR
        cfg.write({"chave_api": VALOR + "-2"})
        assert K.chave_da_empresa(env, env.company_id, None) == VALOR + "-2"


def test_usuario_comum_nao_cadastra_nem_remove_a_chave(make_env, mestra):
    with make_env("A") as env:
        cid = env.company_id
        K.definir(env, cid, VALOR)
        node_id, tag = db.node_identity(env.conn)
        comum = env["core.user"].create({"login": "comum.chave", "nome": "Comum", "company_ids": [cid],
                                         "company_id": cid, "is_admin": False, "nova_senha": "senha123"})
        e = Environment(env.conn, user_id=comum.id, company_id=cid, company_ids=[cid],
                        node_id=node_id, node_tag=tag)
        e.apply_db_context()
        with pytest.raises(AccessError):
            K.definir(e, cid, VALOR + "-x")
        with pytest.raises(AccessError):
            K.remover(e, cid)
        assert K.chave_da_empresa(env, cid, None) == VALOR


def test_migracao_aplica_e_o_reverso_desfaz(make_env):
    sql_reverso = (RAIZ / "migrations_reverso" / "0002_reverso.sql").read_text(encoding="utf-8")

    class _Desfazer(Exception):
        pass

    with make_env("A") as env:
        conn = env.conn
        assert conn.execute("SELECT to_regclass('infinitepay_credencial')").fetchone()[0] is not None
        rls = conn.execute("SELECT relrowsecurity AND relforcerowsecurity FROM pg_class "
                           "WHERE relname='infinitepay_credencial'").fetchone()[0]
        assert rls is True
        try:
            with conn.transaction():
                conn.execute(sql_reverso)
                assert conn.execute("SELECT to_regclass('infinitepay_credencial')").fetchone()[0] is None
                assert conn.execute("SELECT to_regclass('infinitepay_credencial_historico')").fetchone()[0] is None
                nulo = conn.execute("SELECT is_nullable FROM information_schema.columns "
                                    "WHERE table_name='infinitepay_config' AND column_name='segredo_ref'").fetchone()[0]
                assert nulo == "NO"
                raise _Desfazer
        except _Desfazer:
            pass
        # o reverso foi desfeito: a tabela volta
        assert conn.execute("SELECT to_regclass('infinitepay_credencial')").fetchone()[0] is not None


# ---------------------------------------------------------------- telas (dados committed, sessão de verdade)
def _csrf(client):
    html = client.get("/infinitepay/contas").text
    m = re.search(r'name="csrf-token" content="([^"]+)"', html) or re.search(r'content="([^"]+)" name="csrf-token"', html)
    return {"X-CSRF-Token": m.group(1)} if m else {}


@pytest.fixture
def conta_committed():
    """Conta InfinitePay da empresa do administrador, gravada de verdade (o TestClient não enxerga transação desfeita).

    Usa uma conta bancária que já existe na empresa e remove tudo no fim, para não atrapalhar os outros testes.
    """
    import uuid as _uuid

    from mooduo.web.app import app  # noqa: F401  (garante o registro das rotas)

    with db.init_pool().connection() as conn:
        cid = conn.execute("SELECT company_id FROM core_user WHERE login='admin'").fetchone()[0]
    codigo = "INF" + _uuid.uuid4().hex[:6]
    with db.pooled_env(user_id=None, company_id=cid, company_ids=[cid]) as env:
        diario = env["fin.diario"].create({"nome": "Recebível de tela " + codigo, "codigo": codigo, "tipo": "banco"})
        rec = env["infinitepay.config"].create({"nome": "Conta de tela " + codigo, "handle": "loja" + codigo.lower(),
                                                "diario_id": diario.id, "url_publica": "https://erp.exemplo.com"})
        rid, did = rec.id, diario.id
    yield rid, cid
    with db.pooled_env(user_id=None, company_id=cid, company_ids=[cid]) as env:
        for sql, args in [
            ("DELETE FROM infinitepay_credencial_historico WHERE company_id=%s", (cid,)),
            ("DELETE FROM infinitepay_credencial WHERE company_id=%s", (cid,)),
            ("DELETE FROM infinitepay_config WHERE id=%s", (rid,)),
            ("DELETE FROM fin_diario WHERE id=%s", (did,)),
        ]:
            env.conn.execute(sql, args)


def test_telas_da_chave_nao_mostram_o_valor_e_so_admin_altera(monkeypatch, conta_committed, caplog):
    from fastapi.testclient import TestClient

    from mooduo.web.app import app

    rid, cid = conta_committed
    monkeypatch.setenv(K.VARIAVEL_MESTRA, MESTRA)
    with TestClient(app) as adm:
        adm.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
        cab = _csrf(adm)
        r = adm.post(f"/infinitepay/contas/{rid}/chave", data={"chave_api": VALOR}, headers=cab, follow_redirects=False)
        assert r.status_code == 303
        with db.pooled_env(user_id=None, company_id=cid, company_ids=[cid]) as env:
            assert K.situacao(env, cid) is not None
        pagina = adm.get(f"/infinitepay/contas/{rid}")
        assert pagina.status_code == 200
        assert VALOR not in pagina.text
        assert "Chave cadastrada em" in pagina.text
        assert VALOR not in adm.get(f"/infinitepay/contas/{rid}/chave").text
        # configuração legada inválida: a troca é recusada e a chave antiga continua
        monkeypatch.setenv(K.VARIAVEL_MESTRA, "curta")
        adm.post(f"/infinitepay/contas/{rid}/chave", data={"chave_api": VALOR + "-nova"}, headers=cab)
        monkeypatch.setenv(K.VARIAVEL_MESTRA, MESTRA)
        seguinte = adm.get(f"/infinitepay/contas/{rid}")
        assert VALOR + "-nova" not in seguinte.text and VALOR not in seguinte.text
        # nem o log (inclusive o do erro tratado) carrega o valor digitado
        assert VALOR + "-nova" not in caplog.text and VALOR not in caplog.text
        assert adm.post(f"/infinitepay/contas/{rid}/chave/remover", headers=cab, follow_redirects=False).status_code == 303
        assert "Chave cadastrada em" not in adm.get(f"/infinitepay/contas/{rid}").text
    with db.pooled_env(user_id=None, company_id=cid, company_ids=[cid]) as env:
        assert K.situacao(env, cid) is None


def test_comum_recebe_403_nas_rotas_da_chave(conta_committed):
    from fastapi.testclient import TestClient

    from mooduo.web.app import app

    rid, _cid = conta_committed
    with db.init_pool().connection() as conn:
        comum = conn.execute("SELECT login FROM core_user WHERE NOT is_admin AND ativo AND login IN ('ana','bruno','carla') "
                             "ORDER BY login LIMIT 1").fetchone()
    if not comum:
        pytest.skip("sem usuário comum de demonstração nesta base")
    with TestClient(app) as c:
        c.post("/login", data={"login": comum[0], "senha": "mooduo"})
        assert c.get(f"/infinitepay/contas/{rid}/chave").status_code == 403
        assert c.post(f"/infinitepay/contas/{rid}/chave", data={"chave_api": VALOR}).status_code == 403
        assert c.post(f"/infinitepay/contas/{rid}/chave/remover").status_code == 403


def test_criar_conta_sem_mestra_cadastra_chave_na_tela(mestra_automatica, monkeypatch, conta_committed, caplog):
    """O formulário real cifra a credencial sem configuração adicional nem eco do valor."""
    from fastapi.testclient import TestClient

    from mooduo.web.app import app

    rid, cid = conta_committed
    with db.pooled_env(user_id=None, company_id=cid, company_ids=[cid]) as env:
        diario_id = env.conn.execute("UPDATE infinitepay_config SET ativo=false WHERE id=%s RETURNING diario_id",
                                     (rid,)).fetchone()[0]
    caplog.set_level("DEBUG")
    with TestClient(app) as adm:
        adm.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
        cab = _csrf(adm)
        r = adm.post("/infinitepay/contas", headers=cab, data={
            "nome": "Conta automática", "handle": "automaticatest", "diario_id": str(diario_id),
            "url_publica": "https://erp.exemplo.com", "ativo": "1", "chave_api": VALOR}, follow_redirects=False)
        assert r.status_code == 303
        assert mestra_automatica.exists()
        assert VALOR not in r.text and VALOR not in caplog.text
    with db.pooled_env(user_id=None, company_id=cid, company_ids=[cid]) as env:
        kid = env.conn.execute("SELECT kid FROM infinitepay_credencial WHERE company_id=%s", (cid,)).fetchone()[0]
        assert kid == K.KID_LOCAL
        # Um segredo legado passado depois não interfere na leitura da credencial automática.
        monkeypatch.setenv(K.VARIAVEL_MESTRA, OUTRA_MESTRA)
        assert K.chave_da_empresa(env, cid, None) == VALOR
        env.conn.execute("DELETE FROM infinitepay_config WHERE nome='Conta automática' AND company_id=%s", (cid,))
