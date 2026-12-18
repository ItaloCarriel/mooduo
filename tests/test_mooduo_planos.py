"""Planos (mooduo_planos): código estável, versão imutável depois de publicada, vigência sem sobreposição, validações
do Publicar, Nova versão, Encerrar, isolamento por empresa e as telas do app.

Valores dos testes são sintéticos (centavos quaisquer): não são preços da Mooduo.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import uuid
from contextlib import nullcontext

import psycopg
import pytest
from fastapi.testclient import TestClient

from mooduo import clock
from mooduo.addons.mooduo_core import segmentos as SEG
from mooduo.addons.mooduo_planos import servico as PS
from mooduo.addons.mooduo_planos.models import PlanoErro
from mooduo.orm import Filter
from mooduo.seed import ADMIN_PASSWORD


def _plano(env, codigo=None, nome="[Plano teste]"):
    return env["pln.plano"].create({"codigo": codigo or f"teste-{uuid.uuid4().hex[:8]}", "nome": nome})


def _versao_pronta(env, plano, *, de=None, ate=None, mensal=12345, anual=None):
    v = PS.nova_versao(env, plano)
    vals = {"valido_de": de or clock.hoje(env), "valido_ate": ate}
    v.write(vals)
    env["pln.preco"].create({"versao_id": v.id, "periodicidade": "mensal", "valor_centavos": mensal})
    if anual is not None:
        env["pln.preco"].create({"versao_id": v.id, "periodicidade": "anual", "valor_centavos": anual})
    env["pln.item"].create({"versao_id": v.id, "tipo": "modulo", "modulo": "mooduo_financeiro"})
    env["pln.limite"].create({"versao_id": v.id, "chave": "usuarios", "valor": 3, "rotulo_site": "3 usuários"})
    return env["pln.versao"].browse([v.id])


@contextlib.contextmanager
def _planos_ligado(conn, ligado: bool):
    """``so_a_mao``: o app só aparece na empresa em que o administrador liga."""
    with conn.transaction():
        for (cid,) in conn.execute("SELECT id FROM core_company").fetchall():
            conn.execute("""INSERT INTO core_company_module (company_id, module, ativo, origem) VALUES (%s,%s,%s,'manual')
                            ON CONFLICT (company_id, module) DO UPDATE SET ativo = EXCLUDED.ativo""",
                         (cid, "mooduo_planos", ligado))
    SEG.limpar_cache()
    try:
        yield
    finally:
        with conn.transaction():
            conn.execute("DELETE FROM core_company_module WHERE module = 'mooduo_planos'")
        SEG.limpar_cache()


def _recarregar(env, rec):
    return env[rec._name].browse([rec.id])


def test_manifesto_sob_demanda_e_no_perfil_da_base_central():
    from mooduo.addons.mooduo_core import segmentos as S
    from mooduo.config import settings
    from mooduo.modules.manifest import load_manifests

    manifests = load_manifests(settings.addons_path)
    m = manifests["mooduo_planos"]
    assert m.on_demand and not m.auto_install
    assert set(m.depends) == {"mooduo_core", "mooduo_settings"}
    assert "mooduo_planos" in S.fecho_do_perfil("mooduo_interno", manifests)
    assert S.OPCIONAIS["mooduo_planos"]["so_a_mao"] and not S.validar_mapa(manifests) and not S.validar_perfis(manifests)


def test_app_desligado_nao_responde(conn):
    with _planos_ligado(conn, False), TestClient(__import__("mooduo.web.app", fromlist=["app"]).app) as c:
        assert c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 200
        assert c.get("/planos").status_code == 404
        assert 'data-app="planos"' not in c.get("/").text


def test_codigo_do_plano_valido_e_imutavel(make_env):
    with make_env("A") as env:
        with pytest.raises(PlanoErro, match="letras minúsculas"):
            _plano(env, codigo="Plano Bom!")
        p = _plano(env, codigo="  Essencial-Teste ")
        assert p.codigo == "essencial-teste"
        with pytest.raises(PlanoErro, match="não muda"):
            p.write({"codigo": "outro"})
        p.write({"nome": "[Plano renomeado]", "codigo": "essencial-teste"})
        with pytest.raises(psycopg.errors.CheckViolation, match="não muda"), env.conn.transaction():
            env.conn.execute("UPDATE pln_plano SET codigo = 'outro' WHERE id = %s", (p.id,))


def test_versao_numerada_com_padroes_do_fiscal_e_do_teste(make_env):
    with make_env("A") as env:
        p = _plano(env)
        v1 = PS.nova_versao(env, p)
        v2 = PS.nova_versao(env, p)
        assert (v1.numero, v2.numero) == (1, 2)
        assert v1.estado == "rascunho" and v1.trial_dias == 3
        assert (v1.item_lc116, v1.codigo_trib_nacional, v1.nbs) == ("01.05", "010501", "1.1506.21.00")
        assert v1.company_id == p.company_id
        with pytest.raises(PlanoErro, match="fim da vigência"):
            v1.write({"valido_de": dt.date(2027, 2, 1), "valido_ate": dt.date(2027, 1, 1)})


def test_publicar_exige_preco_e_modulo_existente(make_env):
    with make_env("A") as env:
        p = _plano(env)
        v = PS.nova_versao(env, p)
        with pytest.raises(PlanoErro) as erro:
            PS.publicar(env, v)
        assert "preço" in str(erro.value) and "módulo" in str(erro.value)
        with pytest.raises(PlanoErro, match="não existe"):
            env["pln.item"].create({"versao_id": v.id, "modulo": "mooduo_inexistente"})
        with pytest.raises(PlanoErro, match="Ramo"):
            env["pln.item"].create({"versao_id": v.id, "modulo": "mooduo_financeiro", "ramo": "ramo.falso"})
        with pytest.raises(PlanoErro, match="só do add-on"):
            env["pln.item"].create({"versao_id": v.id, "modulo": "mooduo_financeiro", "valor_addon_centavos": 100})
        with pytest.raises(psycopg.errors.CheckViolation), env.conn.transaction():
            env["pln.preco"].create({"versao_id": v.id, "periodicidade": "mensal", "valor_centavos": -1})

        v = _versao_pronta(env, _plano(env), mensal=12345, anual=0)
        PS.publicar(env, v)
        v = _recarregar(env, v)
        assert v.estado == "publicada" and v.publicado_em is not None
        plano = env["pln.plano"].browse([v.plano_id])
        assert plano.situacao == "publicada" and plano.versao_vigente_id == v.id
        assert (plano.preco_mensal_txt, plano.preco_anual_txt) == ("R$ 123,45", "R$ 0,00")


def test_versao_publicada_nao_muda_nem_some(make_env):
    with make_env("A") as env:
        v = _versao_pronta(env, _plano(env))
        PS.publicar(env, v)
        v = _recarregar(env, v)
        preco = env["pln.preco"].search(Filter.eq("versao_id", v.id), limit=1)
        with pytest.raises(PlanoErro, match="Nova versão"):
            preco.write({"valor_centavos": 1})
        with pytest.raises(PlanoErro, match="Nova versão"):
            env["pln.item"].create({"versao_id": v.id, "modulo": "mooduo_clientes"})
        with pytest.raises(PlanoErro, match="Teste grátis"):
            v.write({"trial_dias": 30})
        with pytest.raises(PlanoErro, match="Item da LC 116"):
            v.write({"item_lc116": "99.99"})
        v.write({"selo": "Mais escolhido", "visivel_site": True, "ordem": 2})       # a vitrine muda
        env["pln.gateway"].create({"versao_id": v.id, "gateway": "stripe", "periodicidade": "mensal",
                                   "id_externo": "price_exemplo"})                 # o id no gateway também
        assert env["pln.plano"].browse([v.plano_id]).visivel_site is True
        for sql in ("UPDATE pln_preco SET valor_centavos = 1 WHERE versao_id = %s",
                    "DELETE FROM pln_limite WHERE versao_id = %s",
                    "UPDATE pln_versao SET trial_dias = 99 WHERE id = %s",
                    "UPDATE pln_versao SET estado = 'rascunho' WHERE id = %s",
                    "DELETE FROM pln_versao WHERE id = %s"):
            with pytest.raises(psycopg.errors.CheckViolation), env.conn.transaction():
                env.conn.execute(sql, (v.id,))
        with pytest.raises(psycopg.errors.CheckViolation, match="arquive"), env.conn.transaction():
            env.conn.execute("DELETE FROM pln_plano WHERE id = %s", (v.plano_id,))
        with pytest.raises(psycopg.errors.CheckViolation, match="rascunho"), env.conn.transaction():
            env.conn.execute("""INSERT INTO pln_versao (id, company_id, plano_id, numero, estado, valido_de, publicado_em)
                                VALUES (%s, %s, %s, 99, 'publicada', current_date, now())""",
                             (uuid.uuid4(), v.company_id, v.plano_id))


def test_vigencia_sem_sobreposicao(make_env):
    with make_env("A") as env:
        hoje = clock.hoje(env)
        p = _plano(env)
        v1 = _versao_pronta(env, p, de=hoje)
        PS.publicar(env, v1)
        v2 = PS.nova_versao(env, p)
        assert v2.valido_de == hoje                                   # a origem não tem fim: começa hoje
        assert env["pln.preco"].search_count(Filter.eq("versao_id", v2.id)) == 1     # copiou preço, limite e módulo
        assert env["pln.item"].search_count(Filter.eq("versao_id", v2.id)) == 1
        with pytest.raises(PlanoErro, match="sobrepõe à versão 1"):
            PS.publicar(env, v2)
        _recarregar(env, v1).write({"valido_ate": hoje + dt.timedelta(days=9)})      # dá lugar à versão seguinte
        v2.write({"valido_de": hoje + dt.timedelta(days=10)})
        PS.publicar(env, v2)
        assert _recarregar(env, v2).estado == "publicada"
        with pytest.raises(psycopg.errors.CheckViolation, match="sobrepõe"), env.conn.transaction():
            env.conn.execute("UPDATE pln_versao SET valido_ate = NULL WHERE id = %s", (v1.id,))
        plano = env["pln.plano"].browse([p.id])
        assert plano.versao_vigente_id == v1.id                       # a 2 só entra daqui a 10 dias


def test_encerrar_e_nova_versao_sem_os_ids_do_gateway(make_env):
    with make_env("A") as env:
        hoje = clock.hoje(env)
        p = _plano(env)
        v = _versao_pronta(env, p, de=hoje - dt.timedelta(days=30))
        with pytest.raises(PlanoErro, match="publicada é encerrada"):
            PS.encerrar(env, v)
        PS.publicar(env, v)
        env["pln.gateway"].create({"versao_id": v.id, "gateway": "asaas", "id_externo": "exemplo-1"})
        PS.encerrar(env, _recarregar(env, v))
        v = _recarregar(env, v)
        assert v.estado == "encerrada" and v.valido_ate == hoje and v.encerrado_em is not None
        assert env["pln.plano"].browse([p.id]).situacao == "encerrada"
        with pytest.raises(psycopg.errors.CheckViolation, match="encerrada"), env.conn.transaction():
            env.conn.execute("UPDATE pln_versao SET valido_ate = NULL WHERE id = %s", (v.id,))
        nova = PS.nova_versao(env, p, origem=v)
        assert nova.numero == 2 and nova.estado == "rascunho" and nova.valido_de == hoje + dt.timedelta(days=1)
        assert env["pln.limite"].search_count(Filter.eq("versao_id", nova.id)) == 1
        assert env["pln.gateway"].search_count(Filter.eq("versao_id", nova.id)) == 0


def test_planos_de_uma_empresa_nao_aparecem_na_outra(make_env):
    with make_env("A", rollback=False) as env:
        p = _plano(env)
        PS.nova_versao(env, p)
    try:
        with make_env("B") as env_b:
            assert not env_b["pln.plano"].search(Filter.eq("id", p.id))
            assert env_b.conn.execute("SELECT count(*) FROM pln_versao WHERE plano_id = %s", (p.id,)).fetchone()[0] == 0
    finally:
        with make_env("A", rollback=False) as env:
            env.conn.execute("DELETE FROM pln_versao WHERE plano_id = %s", (p.id,))
            env.conn.execute("DELETE FROM pln_plano WHERE id = %s", (p.id,))


def test_telas_do_app_planos(conn, make_env, monkeypatch):
    from mooduo.web import app as A
    from mooduo.web import planos_web as W
    from mooduo.web import records as R

    with _planos_ligado(conn, True), make_env("A") as env:
        p = _plano(env, nome="[Plano da tela]")
        v = _versao_pronta(env, p)
        monkeypatch.setattr(W, "env_of", lambda ctx: nullcontext(env))
        monkeypatch.setattr(R, "env_of", lambda ctx: nullcontext(env))
        with TestClient(A.app) as c:
            assert c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 200
            lista = c.get("/planos")
            assert lista.status_code == 200 and "[Plano da tela]" in lista.text
            assert c.get("/planos/novo").status_code == 200
            ficha = c.get(f"/planos/{p.id}")
            assert ficha.status_code == 200 and "Nova versão" in ficha.text
            r = c.get(f"/planos/{p.id}/versoes", follow_redirects=False)
            assert r.status_code == 303 and r.headers["location"] == f"/planos/versoes?plano={p.id}"
            versoes = c.get(f"/planos/versoes?plano={p.id}")
            assert versoes.status_code == 200 and f"/planos/versoes/{v.id}" in versoes.text
            ficha_v = c.get(f"/planos/versoes/{v.id}")
            assert ficha_v.status_code == 200 and "Publicar" in ficha_v.text and "Módulos e add-ons" in ficha_v.text
            r = c.post(f"/planos/versoes/{v.id}/publicar", follow_redirects=False)
            assert r.status_code == 303 and r.headers["location"] == f"/planos/versoes/{v.id}"
            assert _recarregar(env, v).estado == "publicada"
            ficha_v = c.get(f"/planos/versoes/{v.id}")
            assert "Encerrar" in ficha_v.text and "/publicar" not in ficha_v.text
            r = c.post(f"/planos/{p.id}/nova-versao", follow_redirects=False)
            assert r.status_code == 303 and r.headers["location"].startswith("/planos/versoes/")
            assert env["pln.versao"].search_count(Filter.eq("plano_id", p.id)) == 2


def test_correcoes_da_revisao(make_env):
    """Padrões fiscais com o formulário mandando vazio, limite sim ou não, desconto coerente e plano arquivado."""
    with make_env("A") as env:
        p = _plano(env)
        v = env["pln.versao"].create({"plano_id": p.id, "valido_de": clock.hoje(env), "item_lc116": "", "nbs": "",
                                      "codigo_trib_nacional": "", "descricao_fiscal": "", "trial_dias": ""})
        assert (v.item_lc116, v.nbs, v.trial_dias) == ("01.05", "1.1506.21.00", 3)
        with pytest.raises(PlanoErro, match="1 \\(sim\\) ou 0"):
            env["pln.limite"].create({"versao_id": v.id, "chave": "fiscal", "tipo": "sim_nao", "valor": 2})
        v.write({"desconto_tipo": "valor", "desconto_valor_centavos": 500, "desconto_percentual": "10"})
        v = _recarregar(env, v)
        assert v.desconto_valor_centavos == 500 and v.desconto_percentual is None
        with pytest.raises(PlanoErro, match="Arquivar"):
            p.unlink()

        v = _versao_pronta(env, _plano(env))
        v.write({"visivel_site": True})
        PS.publicar(env, v)
        plano = env["pln.plano"].browse([v.plano_id])
        assert plano.visivel_site is True
        plano.write({"ativo": False})
        assert env.conn.execute("SELECT visivel_site FROM pln_plano WHERE id = %s", (plano.id,)).fetchone()[0] is False
        with pytest.raises(PlanoErro, match="publicada é encerrada"):
            PS.encerrar(env, PS.nova_versao(env, plano))
