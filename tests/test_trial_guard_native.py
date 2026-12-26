"""Avaliação: sessão e rascunho no ERP real, com banco exclusivo da suíte.

A fixture cenario cria produto/caixa fictícios sem cobrança. O middleware
é o mesmo da instalação trial, mas relógio/ativação são injetados; isso
não comprova o provisionador, a rede, TLS na borda nem Docker.
"""
from decimal import Decimal
from uuid import UUID

from fastapi.testclient import TestClient

from mooduo.orm import Filter
from mooduo.web.trial_guard import TrialGuard
from tests.test_pdv_tela_web import cenario, web_admin  # noqa: F401

SLUG = "teste-" + "b" * 32
HOST = SLUG + ".mooduo.com.br"
INICIO = 1700000000
EXPIRA = INICIO + 72 * 3600


def test_trial_login_e_rascunho_real_sem_cobranca(cenario, make_env, monkeypatch):
    from mooduo import seed
    from mooduo.addons.mooduo_pos_retail import servico as S
    from mooduo.web.app import app

    # A prova do bloqueio é negativa e não chama o serviço de cobrança.
    def proibido(*args, **kwargs):
        raise AssertionError("A guarda deixou chegar ao serviço de finalizar.")

    monkeypatch.setattr(S, "finalizar", proibido)
    monkeypatch.setenv("MOODUO_COOKIE_SECURE", "nunca")
    agora = [INICIO]
    trial = TrialGuard(app, slug=SLUG, modulos=frozenset({"mooduo_pos_retail"}),
                       ler=lambda: {"slug": SLUG, "inicio": INICIO, "expira": EXPIRA},
                       agora=lambda: agora[0])
    caixa = cenario["caixa_id"]
    base = "https://" + HOST
    with TestClient(trial, base_url=base) as c:
        assert c.get("/produtos", follow_redirects=False).status_code == 303
        r = c.post("/login", data={"login": "admin", "senha": seed.ADMIN_PASSWORD},
                   follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"] == "/"
        sessao = next(x for x in r.headers.get_list("set-cookie") if x.startswith("session="))
        assert "; secure" in sessao.lower() and "; httponly" in sessao.lower()
        assert c.get("/produtos").status_code == 200
        tela = c.get(f"/pdv/caixa/{caixa}", follow_redirects=False)
        assert tela.status_code == 200 and 'id="pdv-btn-consulta"' in tela.text
        assert tela.headers["cache-control"] == "no-store"
        # Mesmo módulo autorizado: CSRF nativo permanece obrigatório.
        c.sem_csrf_auto = True
        assert c.post(f"/pdv/caixa/{caixa}/item", data={"produto_id": cenario["produto_id"],
                                                       "quantidade": "2"}).status_code == 403
        c.sem_csrf_auto = False
        r = c.post(f"/pdv/caixa/{caixa}/item", data={"produto_id": cenario["produto_id"],
                                                   "quantidade": "2"}, follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"] == f"/pdv/caixa/{caixa}"
        with make_env("A") as env:
            venda = env["pos.venda"].search(Filter.and_(Filter.eq("caixa_id", UUID(caixa)),
                                                          Filter.eq("estado", "rascunho")), limit=1)
            assert venda and S.totais(env, venda.id)["total_liquido"] == Decimal("20.00")
            assert env["pos.pagamento"].search_count(Filter.eq("venda_id", venda.id)) == 0
            vid = venda.id
        # Seleção não libera outros módulos ou rotas de transmissão/recebimento.
        for url in ("/restaurante", "/configuracoes", "/integracoes/mcp", "/fiscal"):
            assert c.get(url).status_code == 403
        assert c.post(f"/pdv/caixa/{caixa}/finalizar", data={"forma_1": cenario["dinheiro_id"],
                                                             "valor_1": "20.00"}).status_code == 403
        with make_env("A") as env:
            assert env["pos.venda"].browse([vid]).estado == "rascunho"
            assert env["pos.pagamento"].search_count(Filter.eq("venda_id", vid)) == 0
        # Mesmo cookie real de ERP perde acesso exatamente no vencimento.
        agora[0] = EXPIRA
        assert c.get(f"/pdv/caixa/{caixa}").status_code == 403
        assert c.post(f"/pdv/caixa/{caixa}/descartar").status_code == 403
        assert c.get("/").headers["cache-control"] == "no-store"
        with make_env("A") as env:
            assert env["pos.venda"].browse([vid]).estado == "rascunho"
