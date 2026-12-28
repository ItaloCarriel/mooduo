"""Módulos por empresa conforme o ramo de atividade (mooduo_core/segmentos.py)."""

from mooduo.seed import ADMIN_PASSWORD  # senha descartável dos testes (tests/conftest.py)

import pytest
from fastapi.testclient import TestClient

from mooduo import db
from mooduo.addons.mooduo_core import segmentos as S
from mooduo.addons.mooduo_core.models import SEGMENTOS
from mooduo.orm import Environment
from mooduo.seed import cnpj_com_dv


def _env(conn, active, allowed):
    node_id, tag = db.node_identity(conn)
    env = Environment(conn, user_id=None, company_id=active, company_ids=allowed, node_id=node_id, node_tag=tag)
    env.apply_db_context()
    return env


def _empresa(**kw):
    base = {"razao_social": "Ramo Teste Comércio Ltda", "cnpj": cnpj_com_dv("998877660001"),
            "uf": "AM", "municipio_ibge": "1302603", "regime_tributario": "simples"}
    return {**base, **kw}


def _linhas(conn, cid) -> dict:
    return {m: (a, o) for m, a, o in conn.execute(
        "SELECT module, ativo, origem FROM core_company_module WHERE company_id = %s", (cid,)).fetchall()}


# ----------------------------------------------------------------------------- mapa
def test_mapa_cobre_todos_os_segmentos_e_e_coerente():
    assert S.validar_mapa() == []
    for codigo, _rotulo in SEGMENTOS:                  # todo segmento do cadastro tem um ramo-raiz no mapa
        assert S.atividade_efetiva(None, codigo) in S.ATIVIDADE
    assert {"mooduo_pos_retail", "mooduo_service", "mooduo_petshop"} <= set(S.modulos_da_atividade("varejo.petshop"))
    assert "mooduo_service" in S.modulos_da_atividade("varejo.oficina")
    assert "mooduo_loja_roupas" in S.modulos_da_atividade("varejo.vestuario")
    assert "mooduo_pos_restaurant" in S.modulos_da_atividade("restaurante")
    assert "mooduo_pos_restaurant" not in S.modulos_da_atividade("varejo")
    assert S.modulos_da_atividade(None, "servicos") == ["mooduo_service"]
    assert S.ATIVIDADE["varejo.petshop"]["ramo_servicos"] == "petshop"
    assert S.segmento_de("restaurante.pizzaria") == "restaurante"
    assert S.atividade_efetiva(None, "vestuario") == "varejo.vestuario"     # segmento da branch da loja de roupas
    assert S.com_dependencias(["mooduo_petshop"]) == ["mooduo_petshop", "mooduo_service"]


# ----------------------------------------------------------------------------- criar e trocar o ramo
def test_criar_empresa_liga_o_ramo_e_trocar_nao_desliga_o_que_tem_dados(conn, companies):
    with conn.transaction(force_rollback=True):
        env = _env(conn, companies["A"], [companies["A"]])
        x = env["core.company"].create(_empresa(atividade="varejo.petshop"))
        assert x._records[0]["segmento"] == "varejo"                    # o ramo define o segmento
        ln = _linhas(conn, x.id)
        assert ln["mooduo_petshop"][0] and ln["mooduo_service"][0] and ln["mooduo_pos_retail"][0]
        assert not ln["mooduo_pos_restaurant"][0] and not ln["mooduo_frete"][0]
        assert S.desligados(conn, x.id) >= {"mooduo_pos_restaurant", "mooduo_frete"}
        assert "mooduo_website" in S.BASE and "mooduo_website" not in S.desligados(conn, x.id)
        assert "mooduo_website" not in ln
        S.pegar_aviso()

        # vira restaurante: liga o restaurante; serviços e pet shop (sem dados) desligam
        x.write({"atividade": "restaurante"})
        assert x._records[0]["segmento"] == "restaurante"
        ln = _linhas(conn, x.id)
        assert ln["mooduo_pos_restaurant"][0]
        assert not ln["mooduo_petshop"][0] and not ln["mooduo_service"][0] and not ln["mooduo_pos_retail"][0]
        aviso = S.pegar_aviso()
        assert aviso and "Restaurante" in aviso and "Desligados" in aviso

        # o restaurante passa a ter dados; voltar para pet shop não desliga o restaurante: avisa
        env2 = _env(conn, x.id, [x.id])
        env2["rest.area"].create({"nome": "Salão principal"})
        assert S.tem_dados(conn, x.id, "mooduo_pos_restaurant")
        x.write({"atividade": "varejo.petshop"})
        ln = _linhas(conn, x.id)
        assert ln["mooduo_pos_restaurant"] == (True, "em_uso")
        assert ln["mooduo_petshop"][0] and ln["mooduo_service"][0]
        aviso = S.pegar_aviso()
        assert "Continuam ligados" in aviso and "Restaurante" in aviso

        # trocar só o segmento volta o ramo para o geral dele
        x.write({"segmento": "servicos"})
        assert x._records[0]["atividade"] == "servicos"


def test_ajuste_manual_e_dependencias(conn, companies):
    with conn.transaction(force_rollback=True):
        env = _env(conn, companies["A"], [companies["A"]])
        x = env["core.company"].create(_empresa(cnpj=cnpj_com_dv("998877660002"), atividade="varejo"))
        res = S.ajustar(conn, x.id, {"mooduo_petshop"})     # pet shop puxa Serviços junto
        assert set(res["ligados"]) >= {"mooduo_petshop", "mooduo_service"}
        assert "mooduo_pos_retail" in res["desligados"]
        est = S.estado(conn, x.id)
        assert est["mooduo_service"] and not est["mooduo_pos_retail"]
        assert "mooduo_website" not in est and "mooduo_website" not in S.desligados(conn, x.id)
        # Website nativo sobrevive à troca de ramo, inclusive registros legados desligados.
        S._gravar(conn, x.id, "mooduo_website", False, "manual")
        S.limpar_cache()
        assert "mooduo_website" not in S.desligados(conn, x.id)
        x.write({"atividade": "restaurante"})
        assert "mooduo_website" not in S.desligados(conn, x.id)
        S.pegar_aviso()


# ----------------------------------------------------------------------------- backfill
def test_backfill_nao_desliga_o_que_a_empresa_usa(conn, companies):
    a, c = companies["A"], companies["C"]
    with conn.transaction(force_rollback=True):
        conn.execute("DELETE FROM core_company_module WHERE company_id = ANY(%s)", ([a, c],))
        _env(conn, a, [a])["rest.area"].create({"nome": "Varanda"})       # o Empório (varejo) usa o restaurante
        plano = {p["id"]: p for p in S.backfill(conn, aplicar=False)}
        assert _linhas(conn, a) == {}                                    # sem --aplicar nada é gravado
        assert "mooduo_pos_restaurant" in plano[str(a)]["por_uso"]
        planos = {p["id"]: p for p in S.backfill(conn, aplicar=True)}
        la = _linhas(conn, a)
        assert la["mooduo_pos_retail"] == (True, "segmento")
        assert la["mooduo_pos_restaurant"] == (True, "em_uso")
        assert planos[str(c)]["ligar"] == ["mooduo_service"]
        assert _linhas(conn, c)["mooduo_service"][0]
        assert conn.execute("SELECT atividade FROM core_company WHERE id=%s", (c,)).fetchone()[0] == "servicos"
        # rodar de novo não mexe em quem já foi configurado
        assert all(p["ja_configurada"] for p in S.backfill(conn, aplicar=True) if p["id"] in (str(a), str(c)))
    S.limpar_cache()


# ----------------------------------------------------------------------------- menus, rotas e tela
@pytest.fixture(scope="module")
def web():
    from mooduo.web.app import app

    with TestClient(app) as cli:
        yield cli


def test_menu_e_rotas_somem_para_a_empresa_e_tela_de_ajuste(web, conn, companies):
    c = companies["C"]
    try:
        with conn.transaction():
            S.ajustar(conn, c, {"mooduo_service"})
        S.limpar_cache()
        assert web.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 200
        web.post("/empresa", data={"company_id": str(c), "modo": ""})
        home = web.get("/").text
        assert 'href="/restaurante' not in home and 'href="/frete' not in home
        assert web.get("/restaurante/painel").status_code == 404
        assert web.get("/frete/viagens").status_code == 404
        assert 'href="/servicos' in home                                 # o do ramo continua no menu
        assert 'href="/site/sites"' in home                            # Site nativo mesmo sem configurar
        # outra empresa (sem configuração) continua vendo tudo
        web.post("/empresa", data={"company_id": str(companies["A"]), "modo": ""})
        assert web.get("/restaurante/painel").status_code == 200

        tela = web.get(f"/configuracoes/modulos-empresa?empresa={c}")
        assert tela.status_code == 200 and "Módulos por empresa" in tela.text and "Restaurante" in tela.text
        r = web.post("/configuracoes/modulos-empresa",
                     data={"empresa": str(c), "acao": "salvar", "ligado": ["mooduo_service", "mooduo_frete"]})
        assert r.status_code == 200 and "Ligados: Frete" in r.text
        S.limpar_cache()
        web.post("/empresa", data={"company_id": str(c), "modo": ""})
        assert web.get("/frete/viagens").status_code == 200
        r = web.post("/configuracoes/modulos-empresa", data={"empresa": str(c), "acao": "reaplicar"})   # volta ao ramo
        assert r.status_code == 200
        assert S.estado(conn, c)["mooduo_frete"] is False                # sem dados: o ramo desliga o extra
        # quem não é administrador não ajusta
        web.post("/login", data={"login": "carla", "senha": "mooduo"})
        assert "Só administradores" in web.get("/configuracoes/modulos-empresa", follow_redirects=True).text
    finally:
        with conn.transaction():
            conn.execute("DELETE FROM core_company_module WHERE company_id = %s", (c,))
        S.limpar_cache()
        web.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
        web.post("/empresa", data={"company_id": str(companies["A"]), "modo": ""})


# ----------------------------------------------------------------------------- caixas sugeridos pelo ramo
def test_tipos_de_caixa_seguem_o_ramo_da_empresa(conn, companies):
    from mooduo.addons.mooduo_pos_base import caixa as C

    validos = {"pdv", "balcao", "recebimento", "comandas", "outros"}
    for codigo in S.ATIVIDADE:                         # todo ramo do mapa tem tipos de caixa válidos
        tipos = C.tipos_do_segmento(codigo)
        assert tipos and set(tipos) <= validos, codigo
    assert C.tipos_do_segmento("varejo.oficina")[0] == "balcao"
    assert C.tipos_do_segmento("restaurante.pizzaria")[0] == "comandas"
    with conn.transaction(force_rollback=True):
        env = _env(conn, companies["A"], [companies["A"]])
        x = env["core.company"].create(_empresa(cnpj=cnpj_com_dv("998877660003"), atividade="varejo.oficina"))
        S.pegar_aviso()
        assert C.tipos_da_empresa(_env(conn, x.id, [x.id]))[0] == "balcao"   # o ramo manda, não só o segmento
