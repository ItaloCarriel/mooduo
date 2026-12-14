"""Painel e lista usam o mesmo recorte e os mesmos direitos."""
from datetime import date
from html import unescape
import re
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

from fastapi.testclient import TestClient
from starlette.datastructures import QueryParams

from mooduo.orm import Filter
from mooduo.web import painel_modulos as P


def test_recorte_lista_e_painel_nao_alargam_estado_ou_periodo(make_env):
    with make_env("A") as env:
        c = P.CONFIGS["venda.pedido"]
        f = P.Recorte("mes", date(2001, 1, 1), date(2001, 1, 31), "rascunho")
        url = P._alvo(c, f, estado="confirmado", dia="2001-02-05")
        parsed = P.ler(env, c, QueryParams(urlsplit(url).query), lista=True)
        assert parsed.vazio and parsed.dia == date(2001, 2, 5)
        assert env[c.modelo].search_count(P.dominio(env,c,parsed)) == 0
        alvo = P._alvo(c, f, estado="rascunho", dia="2001-01-07")
        p = parse_qs(urlsplit(alvo).query)
        assert p["view"] == ["list"] and p["dp_estado"] == ["rascunho"]
        assert p["dp_de"] == ["2001-01-01"] and p["dp_ate"] == ["2001-01-31"]
        assert p["dp_dia"] == ["2001-01-07"] and "dp_vazio" not in p


def test_checkout_paineis_carregam_e_abrem_lista_filtrada(monkeypatch):
    from mooduo.seed import ADMIN_PASSWORD
    from mooduo.web import app as W

    # Controles de navegação: a demonstração pode não incluir Locação como app visível.
    # As métricas, as consultas de lista, as permissões ORM e a autenticação são reais.
    apps = W.apps_visiveis
    def visiveis(ctx):
        itens = apps(ctx)
        if ctx["user"].get("is_admin") and not any(a["key"] == "locacao" for a in itens):
            itens = [*itens, next(a for a in W.APPS if a["key"] == "locacao")]
        return itens

    monkeypatch.setattr(W, "apps_visiveis", visiveis)
    browser = TestClient(W.app)
    assert browser.post("/login", data={"login":"admin","senha":ADMIN_PASSWORD}).status_code == 200
    for c in P.CONFIGS.values():
        resposta = browser.get(c.rota, params={"periodo":"todos"})
        if resposta.status_code == 404 and c.modelo == "loc.contrato":
            # Guarda de módulo por empresa continua respeitada antes do router.
            continue
        assert resposta.status_code == 200, (c.rota, resposta.text[-2000:])
        toolbar, painel = resposta.text.split('<div class="o-content pm-pagina">', 1)
        assert 'o-control-panel pm-cp' in toolbar
        assert 'aria-label="Filtros do painel"' in toolbar
        assert 'aria-label="Filtros do painel"' not in painel
        assert '<h1 class="pm-leitor">' in painel and 'class="pm-titulo"' not in painel
        hrefs = [unescape(x) for x in re.findall(r'href="([^"]+)"', resposta.text)]
        links = [x for x in hrefs if x.startswith(c.base + "?") and "dp=1" in x]
        # cada painel abre a lista com um recorte próprio além do período (estado, método, camada...)
        assert links and any(re.search(r"dp_(?!periodo=)[a-z_]+=", x) for x in links)
        for l in links[:6]:
            rr = browser.get(l)
            assert rr.status_code == 200 and "Painel" in rr.text, (l, rr.status_code)
        arranque = next(a for a in W.APPS if a["key"] == c.app)
        assert arranque["href"] == c.base
        lista_inicial = browser.get(c.base)
        assert f'href="{c.rota}"' in lista_inicial.text and 'aria-label="Ver como painel"' in lista_inicial.text
    protegido = TestClient(W.app).get("/vendas/painel", follow_redirects=False)
    assert protegido.status_code in (302, 303, 401, 403)


def test_produtos_sem_preco_nao_confunde_dados_de_outra_empresa(make_env):
    marker = "DASH-PRODUTO-ISOLAMENTO"
    with make_env("A") as env:
        m = env["core.produto"]
        a = m.create({"nome": marker, "sku": marker, "preco_base": 0})
        p = {"dp":"1", "dp_periodo":"todos", "dp_metrica":"sem_preco"}
        domain = P.filtro_lista(env, "core.produto", p)
        assert m.search_count(Filter.and_(Filter.eq("id", a.id), domain)) == 1
        b = SimpleNamespace(ids=[a.id])
        with make_env("B") as other:
            assert other["core.produto"].search_count(Filter.and_(Filter.in_("id", b.ids), domain)) == 0
