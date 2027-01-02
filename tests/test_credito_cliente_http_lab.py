"""Entradas HTTP reais do cadastro; somente banco descartável de testes."""
from decimal import Decimal as D
from uuid import uuid4

from mooduo.orm import Filter
from mooduo.orm import operacoes as O
from tests.qa_helpers import _admin, empresa_isolada, env_commit, web_qa  # noqa: F401


def test_credito_formulario_e_cadastro_avista_http(web_qa, monkeypatch):  # noqa: F811
    cid, uid = web_qa.empresa.id, web_qa.empresa.user_id
    tag = "QA Credito HTTP " + uuid4().hex[:10]
    monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
    monkeypatch.setenv("MOODUO_CSRF", "bloquear")
    with env_commit(cid) as env:
        direito = O.grupos_credito_cliente_parcial_do_lab(env.conn)["clientes.credito"]
    try:
        # Usar o grupo nativo da área, não cadastrar ACL global para este teste.
        with _admin() as adm:
            grupo = adm.execute(
                "SELECT id FROM acesso_grupo WHERE categoria='contatos' AND nome='Usuário' AND ativo"
            ).fetchone()
            if grupo:
                adm.execute("INSERT INTO acesso_usuario_grupo(user_id,grupo_id) VALUES (%s,%s) ON CONFLICT DO NOTHING",
                            (uid, grupo[0]))
        resp = web_qa.get("/clientes/novo?tipo=fisica", follow_redirects=False)
        assert resp.status_code == 200
        assert 'name="limite_credito"' in resp.text and 'name="credito_autorizado"' in resp.text
        assert web_qa.cookies.get("mooduo_csrf")
        dados = {"nome": tag, "tipo_pessoa": "fisica", "eh_cliente": "1", "ativo": "1",
                 "credito_autorizado": "1", "limite_credito": "350,00", "carencia_dias": "7"}

        # A proteção CSRF continua independente do direito de crédito.
        web_qa.sem_csrf_auto = True
        try:
            assert web_qa.post("/clientes?tipo=fisica", data=dados, follow_redirects=False).status_code == 403
        finally:
            web_qa.sem_csrf_auto = False
        resp = web_qa.post("/clientes?tipo=fisica", data=dados, follow_redirects=False)
        assert resp.status_code == 200 and "configurar crédito neste cadastro" in resp.text
        with env_commit(cid) as env:
            assert not env["core.parceiro"].search(Filter.eq("nome", tag))

        # A entrada rápida ignora campos de crédito não pertencentes ao contrato.
        vista = web_qa.post("/clientes/a-vista", data={"nome": tag + " à vista", "cpf": "12345678909",
                             "credito_autorizado": "1", "limite_credito": "9900", "carencia_dias": "2"},
                             follow_redirects=False)
        assert vista.status_code == 303
        with env_commit(cid) as env:
            rec = env["core.parceiro"].search(Filter.eq("nome", tag + " à vista"), limit=1)
            assert rec and rec.pagamento_avista and not rec.credito_autorizado
            assert rec.limite_credito is None and rec.carencia_dias is None

        with _admin() as adm:
            adm.execute("INSERT INTO acesso_usuario_grupo(user_id,grupo_id) VALUES (%s,%s)", (uid, direito))
        resp = web_qa.post("/clientes?tipo=fisica", data=dados, follow_redirects=False)
        assert resp.status_code == 303
        with env_commit(cid) as env:
            rec = env["core.parceiro"].search(Filter.eq("nome", tag), limit=1)
            assert rec and rec.credito_autorizado and rec.limite_credito == D("350") and rec.carencia_dias == 7
            rid = rec.id

        # A mesma sessão deve refletir revogação do grupo sem novo login.
        with _admin() as adm:
            adm.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=%s AND grupo_id=%s", (uid, direito))
        resp = web_qa.post(f"/clientes/{rid}", data={**dados, "limite_credito": "400,00"},
                          follow_redirects=False)
        assert resp.status_code == 200 and "alterar o crédito deste cliente" in resp.text
        with env_commit(cid) as env:
            assert env["core.parceiro"].browse([rid]).limite_credito == D("350")
        resp = web_qa.post(f"/clientes/{rid}", data={**dados, "nome": tag + " atualizado"},
                          follow_redirects=False)
        assert resp.status_code == 303
        with env_commit(cid) as env:
            rec = env["core.parceiro"].browse([rid])
            assert rec.nome == tag + " atualizado" and rec.credito_autorizado and rec.limite_credito == D("350")
    finally:
        with _admin() as adm:
            adm.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=%s", (uid,))
