"""Fluxo de assinatura simples com documentos e usuários sintéticos."""
from __future__ import annotations

import re
import uuid
from urllib.parse import urlsplit

import psycopg
import pytest
from fastapi.testclient import TestClient

from mooduo.addons.mooduo_locacao import assinatura_contrato as AC
from mooduo.orm import Environment
from mooduo.seed import ADMIN_PASSWORD

from tests.test_locacao_f1 import _bem, _cliente, _contrato, _locacao_ligada, _modelo, _produto

CPF_TESTE = "529.982.247-25"
_TEXTO_REAL = AC._texto_do_contrato


@pytest.fixture(autouse=True)
def contrato_xml(monkeypatch):
    # O renderizador XML é entregue separadamente; aqui interessa o texto definitivo produzido por ele.
    monkeypatch.setattr(AC, "_texto_do_contrato", lambda env, c: f"Contrato fictício {c.numero}: {c.observacao or '-'}")


def _doc(env):
    modelo, _ = _modelo(env)
    produto = _produto(env, f"SIG-{uuid.uuid4().hex[:8]}")
    bem = _bem(env, produto, produto.sku)
    documento = _contrato(env, _cliente(env, "Cliente sintético"), modelo, [bem])
    documento.write({"observacao": "Texto de referência"})
    return documento


def _ator(env):
    uid = env.conn.execute("SELECT id FROM core_user WHERE login = 'admin'").fetchone()[0]
    return Environment(env.conn, user_id=uid, company_id=env.company_id, company_ids=env.company_ids,
                       node_id=env.node_id, node_tag=env.node_tag)


def _aceitar(env, token, doc, **kwargs):
    dados = dict(nome="Cliente de Teste", cpf=CPF_TESTE, aceito=True, texto_hash=doc["hash"])
    return AC.assinar(env, token, **(dados | kwargs))


def test_prova_imutavel_e_link_consumido(make_env):
    with make_env("A") as env:
        contrato = _doc(env)
        ator = _ator(env)
        token, _ = AC.emitir(ator, contrato.id)
        doc = AC.abrir(env, token)
        assert doc["hash"] == AC._sha(doc["texto"])
        prova = _aceitar(env, token, doc)
        assert env["loc.contrato"].browse([contrato.id]).estado == "assinado"
        registro = AC.prova_atual(ator, contrato.id)
        assert registro["texto"] == doc["texto"]
        assert registro["prova_hash"] == prova and registro["cpf_final"] == "4725"
        assert registro["aceite"] == AC.CIENCIA
        assert env.conn.execute("SELECT token_hash FROM loc_assinatura_cliente WHERE id = %s",
                                (registro["id"],)).fetchone()[0] == AC._sha(token)
        with pytest.raises(AC.LinkInvalido):
            _aceitar(env, token, doc)
        with pytest.raises(psycopg.errors.RaiseException, match="não pode ser alterado"), env.conn.transaction():
            env.conn.execute("UPDATE loc_assinatura_cliente SET texto = 'alteração' WHERE id = %s", (registro["id"],))
        with pytest.raises(AC.LinkInvalido):
            AC.emitir(ator, contrato.id)


def test_check_ciencia_cpf_digest_e_contrato_mudou(make_env):
    with make_env("A") as env:
        contrato = _doc(env)
        token, _ = AC.emitir(_ator(env), contrato.id)
        doc = AC.abrir(env, token)
        with pytest.raises(AC.AssinaturaErro, match="declaração"):
            _aceitar(env, token, doc, aceito=False)
        with pytest.raises(AC.AssinaturaErro, match="CPF válido"):
            _aceitar(env, token, doc, cpf="00000000000")
        with pytest.raises(AC.LinkInvalido):
            _aceitar(env, token, doc, texto_hash="d" * 64)
        contrato.write({"observacao": "Texto foi alterado"})
        with pytest.raises(AC.LinkInvalido, match="contrato mudou"):
            _aceitar(env, token, doc)
        assert env["loc.contrato"].browse([contrato.id]).estado == "rascunho"
        assert AC.prova_atual(_ator(env), contrato.id)["assinado_em"] is None


def test_nova_emissao_revoga_anterior_e_rls_respeita_empresa(make_env):
    with make_env("A", rollback=False) as env:
        contrato = _doc(env)
        primeiro, _ = AC.emitir(_ator(env), contrato.id)
        segundo, _ = AC.emitir(_ator(env), contrato.id)
        with pytest.raises(AC.LinkInvalido):
            AC.abrir(env, primeiro)
        assert AC.abrir(env, segundo)
    with make_env("B") as env:
        with pytest.raises(AC.LinkInvalido):
            AC.abrir(env, segundo)
        assert env.conn.execute("SELECT count(*) FROM loc_assinatura_cliente WHERE contrato_id = %s",
                                (contrato.id,)).fetchone()[0] == 0


def test_expirado_nao_pode_ser_aberto(make_env):
    with make_env("A") as env:
        contrato = _doc(env)
        token = "A" * 43
        texto = "Versão expirada"
        env.conn.execute(
            """INSERT INTO loc_assinatura_cliente
                    (company_id, contrato_id, emissor_id, token_hash, texto, texto_hash, emitido_em, expira_em)
               VALUES (%s, %s, %s, %s, %s, %s, now() - interval '3 days', now() - interval '1 day')""",
            (env.company_id, contrato.id, _ator(env).user_id, AC._sha(token), texto, AC._sha(texto)),
        )
        with pytest.raises(AC.LinkInvalido):
            AC.abrir(env, token)


def test_web_emitir_abre_aceita_e_exibe_prova(make_env):
    import mooduo.web.app as A

    with make_env("A", rollback=False) as env:
        contrato = _doc(env)
        cid, rid = env.company_id, contrato.id
    inicio = f"/locacao/contratos/{rid}/preparar-assinatura"
    status = f"/locacao/contratos/{rid}/assinatura-cliente"
    ficha = f"/locacao/assinar-cliente/{cid}"
    with _locacao_ligada(True), TestClient(A.app) as interno:
        login = interno.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
        assert login.status_code == 200
        assert interno.get(status).status_code == 200
        emitir = interno.post(inicio, headers={"X-CSRF-Token": interno.cookies["mooduo_csrf"]})
        assert emitir.status_code == 200 and emitir.headers["cache-control"] == "no-store"
        url = urlsplit(re.search(r'id="link-assinatura" value="([^"]+)"', emitir.text)[1])
        assert url.path == ficha and len(url.fragment) == 43 and not url.query
        with TestClient(A.app) as publico:
            assert publico.get(status, follow_redirects=False).status_code in (302, 303)
            pagina = publico.get(url.path)
            assert pagina.status_code == 200 and "Texto de referência" not in pagina.text
            assert "no-referrer" == pagina.headers["referrer-policy"]
            dados = {"token": url.fragment}
            bloqueado = publico.post(f"{ficha}/abrir", data=dados, headers={"Origin": "https://example.invalid"})
            assert bloqueado.status_code == 403
            abrir = publico.post(f"{ficha}/abrir", data=dados)
            assert abrir.status_code == 200 and "Texto de referência" in abrir.json()["texto"]
            assert url.fragment not in abrir.text
            aceitar = publico.post(f"{ficha}/aceitar", data={
                **dados, "hash": abrir.json()["hash"], "nome": "Cliente de Teste", "cpf": CPF_TESTE, "aceito": "on",
            })
            assert aceitar.status_code == 200, aceitar.text
            assert publico.post(f"{ficha}/abrir", data=dados).status_code == 404
        prova = interno.get(status)
        assert aceitar.json()["prova"] in prova.text
        assert CPF_TESTE not in prova.text
        assert url.fragment not in prova.text
        if _TEXTO_REAL is not None:
            impressao = interno.get(f"/locacao/contratos/{rid}/imprimir")
            assert impressao.status_code == 200
            assert aceitar.json()["prova"] in impressao.text
            assert CPF_TESTE not in impressao.text and url.fragment not in impressao.text


def test_integracao_render_xml_e_snapshot_definitivo(make_env, monkeypatch):
    CR = pytest.importorskip("mooduo.addons.mooduo_locacao.contrato_relatorio")
    monkeypatch.setattr(AC, "_texto_do_contrato", _TEXTO_REAL)
    with make_env("A") as env:
        contrato = _doc(env)
        env["loc.modelo"].browse([contrato.modelo_id]).write({"xml_relatorio": CR.PADRAO})
        operador = _ator(env)
        token, _ = AC.emitir(operador, contrato.id)
        exibido = AC.abrir(env, token)
        assert "Cliente sintético" in exibido["texto"]
        assert "Texto de referência" in exibido["texto"]
        _aceitar(env, token, exibido)
        fixado = env["loc.contrato"].browse([contrato.id]).relatorio_congelado
        assert fixado and CR.texto_do_documento(fixado) == exibido["texto"]
