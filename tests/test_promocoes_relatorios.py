"""Painel promocional: indicadores e drill-down no mesmo recorte, sem dados fictícios."""
from datetime import timedelta
from decimal import Decimal as D
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from mooduo import clock
from mooduo.addons.mooduo_catalogo.promocoes import Contexto, Item
from mooduo.addons.mooduo_catalogo.promocoes_relatorios import MODELO, dominio, resumo
from mooduo.addons.mooduo_catalogo.promocoes_uso import reservar, transicionar
from mooduo.orm import AccessError, Filter
from mooduo.seed import ADMIN_PASSWORD
from tests.test_promocoes_cadastro import criar


@pytest.mark.parametrize(("quantidade", "esperado"), [
    ("2.000", "2"), ("0.000", "0"), ("1234.500", "1.234,5"),
    ("0.001", "0,001"), ("123456789.123456", "123.456.789,123456"),
])
def test_quantidade_painel_em_ptbr_sem_perder_precisao(quantidade, esperado):
    from mooduo.addons.mooduo_catalogo.promocoes_relatorios import quantidade_ptbr

    assert quantidade_ptbr(D(quantidade)) == esperado


def test_resumo_de_confirmados_e_drilldown(make_env):
    with make_env("A") as env:
        p, _, prod = criar(env)
        p.write({"acumulavel": True})
        agora = clock.now()
        outra = env["catalogo.promocao"].create({
            "nome": "Campanha acumulável", "inicio": agora - timedelta(minutes=1),
            "fim": agora + timedelta(days=1), "tipo": "percentual",
            "valor": D("10"), "acumulavel": True})
        env["catalogo.promocao_regra"].create({"promocao_id": outra.id, "produto_id": prod.id})
        outra.transicionar("liberada")
        p.transicionar("liberada")
        ctx = Contexto(str(env.company_id), "vendas", agora)
        itens = [Item("item", str(prod.id), "", D(2), D(50), D(20))]
        refs = [uuid4().hex for _ in range(3)]
        for ref in refs:
            reservar(env, ref, itens, ctx, total_esperado=81)
        transicionar(env, "vendas", refs[0], "confirmado", total_confirmado=81)
        transicionar(env, "vendas", refs[1], "confirmado", total_confirmado=81)
        transicionar(env, "vendas", refs[1], "estornado")
        hoje = clock.hoje(env)
        r = resumo(env, hoje, hoje, "ativa", "vendas")
        # O mesmo pedido acumula duas promoções e conta apenas uma vez.
        assert r == {"pedidos": 1, "receita": D(81), "desconto": D(19), "margem": D(41), "com_custo": 1, "quantidade": D(2)}
        rec = env[MODELO].search(dominio(env, hoje, hoje, "ativa", "vendas"))
        assert rec.referencia == refs[0] and rec.desconto == D(19)
        assert "Campanha acumulável" in rec.campanhas
        assert resumo(env, hoje, hoje, "ativa", "pdv")["pedidos"] == 0
        assert resumo(env, hoje - timedelta(days=1), hoje - timedelta(days=1))["pedidos"] == 0
        with pytest.raises(AccessError):
            rec.write({"estado": "estornado"})
        with pytest.raises(AccessError):
            rec.unlink()
        with pytest.raises(AccessError):
            env[MODELO].create({"referencia": "tentativa"})


def test_custo_ausente_nao_vira_margem_inventada(make_env):
    with make_env("A") as env:
        p, _, prod = criar(env)
        p.transicionar("liberada")
        agora = clock.now()
        ref = uuid4().hex
        reservar(env, ref, [Item("1", str(prod.id), "", D(2), D(50))],
                 Contexto(str(env.company_id), "pdv", agora), total_esperado=90)
        transicionar(env, "pdv", ref, "confirmado", total_confirmado=90)
        hoje = clock.hoje(env)
        r = resumo(env, hoje, hoje, "", "pdv")
        assert r["receita"] == 90 and r["margem"] is None and r["com_custo"] == 0
        assert env[MODELO].search_count(Filter.and_(dominio(env, hoje, hoje, com_custo=True),
                                                    Filter.eq("referencia", ref))) == 0


def test_telas_historico_e_painel_nativas():
    from mooduo.web.app import app

    with TestClient(app) as c:
        assert c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 200
        painel = c.get("/catalogo/promocoes/painel")
        assert painel.status_code == 200
        assert "Receita dos pedidos" in painel.text
        assert "dp_metrica=prom_usos" in painel.text
        lista = c.get("/catalogo/promocoes/utilizacoes?view=list")
        assert lista.status_code == 200 and "Utilizações de promoções" in lista.text
        c.cookies.set("o_cel", "1")
        for rota in ("/catalogo/promocoes?view=list", "/catalogo/promocoes/utilizacoes?view=list",
                     "/catalogo/promocoes/painel"):
            mobile = c.get(rota)
            assert mobile.status_code == 200
            assert 'aria-label="Ver como lista"' not in mobile.text
            assert 'aria-label="Ver como kanban"' in mobile.text
        c.cookies.set("o_cel", "0")
        assert 'aria-label="Ver como lista"' in c.get("/catalogo/promocoes/painel").text
        assert c.get("/catalogo/promocoes/painel?de=2026-12-20&ate=2026-12-01").status_code == 400
