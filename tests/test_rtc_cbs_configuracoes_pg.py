"""A tela/rota real em banco descartável, sem rede fiscal."""
from uuid import uuid4

import httpx
from fastapi.testclient import TestClient

from mooduo import db
from mooduo.seed import ADMIN_PASSWORD
from mooduo.web.app import app
from mooduo.web.rtc_cbs_web import BASE


def test_configuracao_cbs_isolada_http(conn, companies, monkeypatch, caplog):
    a, b, c = (companies[k] for k in "ABC")
    monkeypatch.setenv("MOODUO_RTC_CBS_LAB", "1")
    monkeypatch.setenv("MOODUO_CSRF", "bloquear")

    def sem_rede(*args, **kwargs):
        raise AssertionError("A configuração não deve chamar HTTP externo")

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", sem_rede)
    cid = f"FAKE-ID-{uuid4()}"
    secret = f"FAKE-SECRET-{uuid4()}"
    ni = "99999999999"
    dados = {"empresa": str(a), "ambiente": "prr-apuracao-cbs",
             "client_id": cid, "client_secret": secret, "ni_consumidor": ni}

    with TestClient(app) as adm:
        adm.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
        adm.post("/empresa", data={"company_id": str(a), "modo": "todas", "next": "/"})
        tela = adm.get(BASE)
        assert tela.status_code == 200
        assert tela.headers["cache-control"] == "no-store, private"
        assert "Não validada" in tela.text
        assert 'type="password" id="cbs-secret"' in tela.text
        assert "Produção (bloqueada)" in tela.text
        assert "data-context-help" in tela.text
        assert BASE in adm.get("/configuracoes").text

        adm.sem_csrf_auto = True
        r = adm.post(BASE, data=dados)
        assert r.status_code == 403
        assert adm.post(BASE, data=dados, headers={"Authorization": "Bearer ficticio"}).status_code == 403
        adm.sem_csrf_auto = False
        r = adm.post(BASE, data=dados, follow_redirects=False)
        assert r.status_code == 303
        tela = adm.get(BASE)
        assert "Definido no cofre" in tela.text and "Não validada" in tela.text
        assert all(v not in tela.text and v not in str(tela.headers) for v in (cid, secret, ni))

        r = adm.post(BASE, data={**dados, "ambiente": "apuracao-cbs"})
        assert r.status_code == 400 and "Produção permanece bloqueada" in r.text
        assert all(v not in r.text for v in (cid, secret, ni))
        r = adm.post(BASE, data={**dados, "ni_consumidor": "inválido"})
        assert r.status_code == 422 and "Informe o NI" in r.text
        assert all(v not in r.text for v in (cid, secret, ni))
        r = adm.post(BASE, data={**dados, "campo-extra": "x"})
        assert r.status_code == 400 and "Formulário inválido" in r.text

        adm.post("/empresa", data={"company_id": str(c), "modo": "todas", "next": "/"})
        r = adm.post(BASE, data=dados)
        assert r.status_code == 409 and "empresa ativa mudou" in r.text
        # Mesmo Client ID é reservado a um único vínculo, sem revelar outro cliente.
        r = adm.post(BASE, data={**dados, "empresa": str(c)})
        assert r.status_code == 422 and "não pode ser vinculada" in r.text
        assert all(v not in r.text for v in (cid, secret, ni))
        adm.post("/empresa", data={"company_id": str(b), "next": "/"})
        assert adm.get(BASE).status_code == 403
        assert adm.post(BASE, data=dados).status_code == 403

        monkeypatch.delenv("MOODUO_RTC_CBS_LAB")
        adm.post("/empresa", data={"company_id": str(a), "next": "/"})
        assert adm.get(BASE).status_code == 404
        assert BASE not in adm.get("/configuracoes").text
        assert adm.post(BASE, data=dados).status_code == 404
        monkeypatch.setenv("MOODUO_RTC_CBS_LAB", "1")

    with TestClient(app) as comum:
        comum.post("/login", data={"login": "ana", "senha": "mooduo"})
        assert comum.get(BASE).status_code == 403
        assert comum.post(BASE, data=dados).status_code == 403
        assert BASE not in comum.get("/configuracoes").text

    # Verifica a persistência em conexão própria e a omissão total nos logs de erro.
    from mooduo.addons.mooduo_rtc_cbs.servico import CodecCBS, RepositorioCBS
    from mooduo.config import settings
    from mooduo.integrations.apuracao_cbs import EscopoCBS

    admin = conn.execute("SELECT id FROM core_user WHERE login='admin'").fetchone()[0]
    raiz = conn.execute("SELECT cnpj_raiz FROM core_company WHERE id=%s", (a,)).fetchone()[0]
    repo = RepositorioCBS(escopo=EscopoCBS(a, raiz), ator=admin, intencao=uuid4(),
                          conectar=db.connect, codec=CodecCBS(settings.secret_key))
    try:
        cred = repo.resolver(repo.escopo)
        assert cred.client_id == cid and cred.client_secret == secret
        with repo._tx() as cx:
            enc = cx.execute("SELECT segredo_enc FROM rtc_cbs_credencial WHERE id=%s",
                             (cred.identificador,)).fetchone()[0]
            assert all(v.encode() not in enc for v in (cid, secret, ni))
        assert all(v not in caplog.text and v not in repr(caplog.records) for v in (cid, secret, ni))
    finally:
        repo.revogar_credencial()
