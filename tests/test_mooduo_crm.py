"""CRM mínimo (mooduo_crm): lead validado, consentimento gravado junto e só leitura, lead que não se apaga, Anonimizar
sem volta, isolamento por empresa e as telas do app.

Dados sintéticos: e-mails em .invalid e telefones de exemplo.
"""

from __future__ import annotations

import contextlib
import uuid
from contextlib import nullcontext

import psycopg
import pytest
from fastapi.testclient import TestClient

from mooduo.addons.mooduo_core import segmentos as SEG
from mooduo.addons.mooduo_crm import servico as CS
from mooduo.addons.mooduo_crm.models import CrmErro
from mooduo.orm import Filter
from mooduo.seed import ADMIN_PASSWORD

DADOS = {"nome": "  Pessoa   de Teste ", "email": "Pessoa@Exemplo.INVALID", "telefone": "(69) 99999-0000",
         "empresa": "TESTE", "ramo": "servicos.salao", "mensagem": "Quero conhecer.", "plano_interesse": "Essencial"}


def _lead(env, **extra):
    return CS.registrar_lead(env, {**DADOS, **extra}, versao_texto="privacidade-v1", ip="203.0.113.7",
                             navegador="Navegador de teste")


@contextlib.contextmanager
def _crm_ligado(conn, ligado: bool):
    """``so_a_mao``: o app só aparece na empresa em que o administrador liga."""
    with conn.transaction():
        for (cid,) in conn.execute("SELECT id FROM core_company").fetchall():
            conn.execute("""INSERT INTO core_company_module (company_id, module, ativo, origem) VALUES (%s,%s,%s,'manual')
                            ON CONFLICT (company_id, module) DO UPDATE SET ativo = EXCLUDED.ativo""",
                         (cid, "mooduo_crm", ligado))
    SEG.limpar_cache()
    try:
        yield
    finally:
        with conn.transaction():
            conn.execute("DELETE FROM core_company_module WHERE module = 'mooduo_crm'")
        SEG.limpar_cache()


def test_manifesto_sob_demanda_so_a_mao_e_no_perfil_da_base_central():
    from mooduo.config import settings
    from mooduo.modules.manifest import load_manifests

    manifests = load_manifests(settings.addons_path)
    m = manifests["mooduo_crm"]
    assert m.on_demand and not m.auto_install
    assert set(m.depends) == {"mooduo_core", "mooduo_settings", "mooduo_clientes"}
    assert "mooduo_crm" in SEG.fecho_do_perfil("mooduo_interno", manifests)
    assert SEG.OPCIONAIS["mooduo_crm"]["so_a_mao"]
    assert not SEG.validar_mapa(manifests) and not SEG.validar_perfis(manifests)


def test_registrar_lead_grava_o_consentimento_junto(make_env):
    with make_env("A") as env:
        lead = _lead(env)
        assert (lead.nome, lead.email, lead.telefone) == ("Pessoa de Teste", "pessoa@exemplo.invalid", "69999990000")
        assert (lead.origem, lead.estado, lead.plano_interesse) == ("site", "novo", "essencial")
        cons = env["crm.lead_consentimento"].search(Filter.eq("lead_id", lead.id))
        assert len(cons) == 1
        c = next(iter(cons))
        assert (c.versao_texto, c.ip, c.navegador) == ("privacidade-v1", "203.0.113.7", "Navegador de teste")
        assert c.aceito_em is not None and c.company_id == lead.company_id

        antes = env["crm.lead"].search_count(Filter.TRUE)
        with pytest.raises(CrmErro, match="aceite"):
            CS.registrar_lead(env, DADOS, versao_texto=" ")
        with pytest.raises(CrmErro, match="WhatsApp"):
            CS.registrar_lead(env, {**DADOS, "telefone": ""}, versao_texto="privacidade-v1")
        with pytest.raises(CrmErro, match="site ou do teste"):
            CS.registrar_lead(env, DADOS, versao_texto="privacidade-v1", origem="indicacao")
        assert env["crm.lead"].search_count(Filter.TRUE) == antes          # sem aceite, nada foi gravado


def test_validacoes_do_lead(make_env):
    with make_env("A") as env:
        L = env["crm.lead"]
        for vals, msg in (({"nome": "A"}, "Nome"), ({"nome": "x" * 121}, "Nome"),
                          ({"nome": "Pessoa", "email": "sem-arroba"}, "E-mail"),
                          ({"nome": "Pessoa", "telefone": "123"}, "10 ou 11"),
                          ({"nome": "Pessoa", "mensagem": "x" * 2001}, "2000"),
                          ({"nome": "Pessoa", "ramo": "ramo.falso"}, "Ramo"),
                          ({"nome": "Pessoa", "plano_interesse": "Plano Bom!"}, "código"),
                          ({"email": "a@exemplo.invalid"}, "nome")):
            with pytest.raises(CrmErro, match=msg):
                L.create(vals)
        lead = L.create({"nome": "Indicação Teste", "telefone": "+55 (69) 9999-0000"})
        assert lead.origem == "indicacao" and lead.telefone == "6999990000"
        with pytest.raises(CrmErro, match="origem"):
            lead.write({"origem": "site"})
        lead.write({"estado": "demo", "origem": "indicacao"})
        assert L.browse([lead.id]).estado == "demo"
        with pytest.raises(psycopg.errors.CheckViolation), env.conn.transaction():
            env.conn.execute("UPDATE crm_lead SET estado = 'ganho' WHERE id = %s", (lead.id,))


def test_lead_e_consentimento_nao_se_apagam_e_o_consentimento_nao_muda(make_env):
    with make_env("A") as env:
        lead = _lead(env)
        c = env["crm.lead_consentimento"].search(Filter.eq("lead_id", lead.id), limit=1)
        with pytest.raises(CrmErro, match="Anonimizar"):
            lead.unlink()
        with pytest.raises(CrmErro, match="não muda"):
            c.write({"versao_texto": "outra"})
        with pytest.raises(CrmErro, match="não se apaga"):
            c.unlink()
        with pytest.raises(CrmErro, match="aceite da pessoa"):         # nenhuma tela ou conexão cria um à mão
            env["crm.lead_consentimento"].create({"lead_id": lead.id, "finalidade": "x", "versao_texto": "v1"})
        for sql, alvo in (("DELETE FROM crm_lead WHERE id = %s", lead.id),
                          ("UPDATE crm_lead_consentimento SET versao_texto = 'x' WHERE id = %s", c.id),
                          ("DELETE FROM crm_lead_consentimento WHERE id = %s", c.id)):
            with pytest.raises(psycopg.errors.CheckViolation), env.conn.transaction():
                env.conn.execute(sql, (alvo,))


def test_anonimizar_apaga_os_dados_pessoais_sem_volta(make_env):
    with make_env("A") as env:
        lead = _lead(env)
        CS.anonimizar(env, lead)
        lead = env["crm.lead"].browse([lead.id])
        assert (lead.nome, lead.email, lead.telefone, lead.mensagem) == (None, None, None, None)
        assert lead.anonimizado_em is not None and lead.display_name == "Lead anonimizado"
        assert lead.empresa is None
        assert (lead.ramo, lead.origem, lead.estado, lead.criado_em is not None) == ("servicos.salao", "site", "novo", True)
        assert env["crm.lead_consentimento"].search_count(Filter.eq("lead_id", lead.id)) == 1   # a prova do aceite fica
        with pytest.raises(CrmErro, match="já foi anonimizado"):
            CS.anonimizar(env, lead)
        with pytest.raises(CrmErro, match="não volta"):
            lead.write({"nome": "De volta"})
        lead.write({"nome": "", "email": "", "estado": "perdido"})          # o formulário manda os campos vazios
        assert env["crm.lead"].browse([lead.id]).estado == "perdido"
        for sql in ("UPDATE crm_lead SET nome = 'De volta' WHERE id = %s",
                    "UPDATE crm_lead SET anonimizado_em = NULL WHERE id = %s"):
            with pytest.raises(psycopg.errors.CheckViolation), env.conn.transaction():
                env.conn.execute(sql, (lead.id,))


def test_leads_de_uma_empresa_nao_aparecem_na_outra(make_env):
    """Lead não se apaga: o teste fica numa transação só (desfeita no fim), com a empresa B por dentro."""
    with make_env("A") as env:
        lead = _lead(env)
        empresa_a = env.company_id
        with make_env("B") as env_b:
            assert not env_b["crm.lead"].search(Filter.eq("id", lead.id))
            assert env_b.conn.execute("SELECT count(*) FROM crm_lead WHERE company_id = %s",
                                      (empresa_a,)).fetchone()[0] == 0


def test_app_desligado_nao_responde(conn):
    import mooduo.web.app as A

    with _crm_ligado(conn, False), TestClient(A.app) as c:
        assert c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 200
        assert c.get("/crm/leads").status_code == 404
        assert 'data-app="crm"' not in c.get("/").text


def test_telas_do_app_crm(conn, make_env, monkeypatch):
    from mooduo.web import app as A
    from mooduo.web import crm_web as W
    from mooduo.web import records as R

    with _crm_ligado(conn, True), make_env("A") as env:
        marca = uuid.uuid4().hex[:8]
        lead = _lead(env, nome=f"Lead da tela {marca}")
        monkeypatch.setattr(W, "env_of", lambda ctx: nullcontext(env))
        monkeypatch.setattr(R, "env_of", lambda ctx: nullcontext(env))
        with TestClient(A.app) as c:
            assert c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 200
            kanban = c.get("/crm/leads")
            assert kanban.status_code == 200 and 'class="o-kanban-grouped"' in kanban.text
            assert f"Lead da tela {marca}" in kanban.text
            lista = c.get("/crm/leads", params={"view": "list", "f": "abertos"})
            assert lista.status_code == 200 and f"/crm/leads/{lead.id}" in lista.text
            assert c.get("/crm/leads/novo").status_code == 200
            ficha = c.get(f"/crm/leads/{lead.id}")
            assert ficha.status_code == 200 and "Anonimizar" in ficha.text and "privacidade-v1" in ficha.text
            r = c.post(f"/crm/leads/{lead.id}/anonimizar", follow_redirects=False)
            assert r.status_code == 303 and r.headers["location"] == f"/crm/leads/{lead.id}"
            assert env["crm.lead"].browse([lead.id]).anonimizado_em is not None
            ficha = c.get(f"/crm/leads/{lead.id}")
            assert f"/crm/leads/{lead.id}/anonimizar" not in ficha.text and f"Lead da tela {marca}" not in ficha.text
            anon = c.get("/crm/leads", params={"view": "list", "f": "anonimizados"})
            assert anon.status_code == 200 and f"/crm/leads/{lead.id}" in anon.text
            r = c.post("/crm/leads", data={"nome": f"Indicação {marca}", "telefone": "69 3333-0000",
                                           "origem": "indicacao", "estado": "novo"}, follow_redirects=False)
            assert r.status_code == 303
            novo = env["crm.lead"].search(Filter.eq("nome", f"Indicação {marca}"), limit=1)
            assert novo and novo.telefone == "6933330000"
