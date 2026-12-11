"""Listas administrativas do e-commerce no padrão de componentes do Mooduo."""
from __future__ import annotations

import re
import uuid

from fastapi.testclient import TestClient

from mooduo.addons.mooduo_ecommerce import configuracao as config
from mooduo.seed import ADMIN_PASSWORD
from mooduo.web import ecommerce_config_web as web
from mooduo.web.app import app


def test_listas_configuracao_padrao_nativo_filtros_e_paginacao(make_env, monkeypatch):
    prefixo = "Lista interface " + uuid.uuid4().hex[:10]
    ids = [uuid.uuid4() for _ in range(53)]
    for empresa, indices in (("A", range(52)), ("B", [52])):
        with make_env(empresa, rollback=False) as env:
            env.conn.execute("""
                INSERT INTO ecommerce_metodo_entrega (id,company_id,nome,ativo,tipo,valor)
                SELECT id,%s,%s || ' ' || n::text,n < 51,'entrega',50
                FROM unnest(%s::uuid[],%s::int[]) AS x(id,n)
            """, (env.company_id, prefixo, [ids[i] for i in indices], list(indices)))

    try:
        if not any(getattr(route, "path", None) == web.BASE + "/{secao}" for route in app.routes):
            monkeypatch.setattr(app.router, "routes", list(app.router.routes))
            app.include_router(web.router)
        with TestClient(app) as cliente:
            assert cliente.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 200
            url = web.BASE + "/entregas"
            resposta = cliente.get(url, params={"q": prefixo, "f": "ativo"})
            assert resposta.status_code == 200
            html = resposta.text
            assert 'class="o-list"' in html and 'data-searchview' in html and 'class="o-pager"' in html
            assert 'data-label="Valor (R$)"' in html and "R$ 50,00" in html
            assert 'class="o-form-buttons"' not in html
            menu = html.split('<nav class="o-menu-sections"', 1)[1].split("</nav>", 1)[0]
            assert menu.count(f'href="{web.BASE}/cep"') == 1
            for relacionada in ("valores", "faixas-vinculos", "precos"):
                assert menu.count(f'href="{web.BASE}/{relacionada}"') == 1
            assert len(re.findall(r'<tr data-href="[^"]+/entregas/', html)) == 50
            assert str(ids[51]) not in html and str(ids[52]) not in html
            pagina_2 = cliente.get(url, params={"q": prefixo, "f": "ativo", "offset": 50})
            assert re.search(r'<b>51-51</b>\s*/\s*51', pagina_2.text)
            detalhes = re.search(r'<tr data-href="([^"]+)"', pagina_2.text).group(1)
            assert cliente.get(detalhes).status_code == 200
            legado = cliente.get(url, params={"pagina": 2, "q": prefixo}, follow_redirects=False)
            assert legado.status_code == 303 and "offset=50" in legado.headers["location"]
            assert 'pagina=' not in legado.headers["location"]
            inativos = cliente.get(url, params={"q": prefixo, "f": "inativo"}).text
            assert str(ids[51]) in inativos and str(ids[52]) not in inativos
            assert 'aria-label="Remover Inativos"' in inativos
            assert "Nenhum registro encontrado" in cliente.get(url, params={"q": prefixo + " inexistente"}).text

            for secao in config.SECOES:
                tela = cliente.get(web.BASE + f"/{secao}")
                assert tela.status_code == 200 and "data-searchview" in tela.text
                assert f'href="{web.BASE}/{secao}/novo"' in tela.text
            tokens = cliente.get(web.BASE + "/tokens")
            assert tokens.status_code == 200
            assert "Nenhum token de pagamento disponível" in tokens.text
            assert "nome_token" not in tokens.text and "data-searchview" not in tokens.text
            assert f'href="{web.BASE}/tokens/novo"' not in tokens.text
    finally:
        for empresa in ("A", "B"):
            with make_env(empresa, rollback=False) as env:
                env.conn.execute("DELETE FROM ecommerce_metodo_entrega WHERE company_id=%s AND id=ANY(%s)",
                                 (env.company_id, ids))
