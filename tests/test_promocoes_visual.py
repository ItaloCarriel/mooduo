"""Aceite visual das rotas nativas, com Postgres de teste e Chromium real.

Executar somente no laboratório explícito; todos os cadastros e usos são
fictícios, não há rede, cobrança, emissão fiscal ou alteração de produção.
"""
import os
from datetime import timedelta
from decimal import Decimal as D
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

import pytest

from mooduo import clock
from mooduo.addons.mooduo_catalogo.promocoes import Contexto, Item
from mooduo.addons.mooduo_catalogo.promocoes_uso import reservar, transicionar
from mooduo.seed import ADMIN_PASSWORD
from tests.test_promocoes_cadastro import criar


@pytest.mark.skipif(not os.environ.get("MOODUO_PROMO_VISUAL_DIR"),
                    reason="Prévia real somente em laboratório visual explícito")
def test_previa_nativa_promocoes(make_env):
    from fastapi.testclient import TestClient
    from playwright.sync_api import sync_playwright
    from mooduo.web.app import app

    pasta = Path(os.environ["MOODUO_PROMO_VISUAL_DIR"])
    pasta.mkdir(parents=True, exist_ok=True)
    with make_env("A", rollback=False) as env:
        empresa = env.company_id
        c, regra, prod = criar(env, nome="Oferta de verão", valor=D(10), prioridade=20)
        regra.write({"limite_itens": D(30), "preco_minimo": D(30)})
        c.transicionar("liberada")
        hoje = clock.now()
        draft = env["catalogo.promocao"].create({
            "nome": "Semana do cliente", "inicio": hoje-timedelta(minutes=1),
            "fim": hoje+timedelta(days=3), "tipo":"percentual","valor":D(5),
        })
        env["catalogo.promocao_regra"].create({"promocao_id":draft.id,"produto_id":prod.id})
        agendada, _, _ = criar(env, nome="Volta às aulas", inicio=hoje+timedelta(days=7),
                               fim=hoje+timedelta(days=14), tipo="preco",valor=D(25))
        agendada.transicionar("liberada")
        pausada, _, _ = criar(env, nome="Oferta de fim de semana", tipo="valor",valor=D(4))
        pausada.transicionar("liberada")
        pausada.transicionar("pausada")
        ref = "PRÉVIA-" + uuid4().hex[:8]
        reservar(env, ref, [Item("item",str(prod.id),"",D(2),D(50),D(20))],
                 Contexto(str(empresa),"vendas",hoje),total_esperado=90)
        transicionar(env,"vendas",ref,"confirmado",total_confirmado=90)
        draft_id = draft.id

    with TestClient(app,base_url="http://testserver") as client, sync_playwright() as pw:
        assert client.post("/login",data={"login":"admin","senha":ADMIN_PASSWORD}).status_code==200
        assert client.post("/empresa",data={"company_id":str(empresa),"next":"/catalogo/promocoes"},
                           follow_redirects=False).status_code==303
        # Consome o aviso da troca de empresa antes da prévia.
        assert client.get("/catalogo/promocoes").status_code==200
        browser = pw.chromium.launch(headless=True,args=["--disable-background-networking","--disable-dev-shm-usage"])
        failures = []
        page_errors = []
        def serve(route):
            req = route.request
            u = urlsplit(req.url)
            if (u.scheme,u.netloc)!=("http","testserver"):
                route.abort()
                return
            target = u.path + ("?"+u.query if u.query else "")
            resp = client.request(req.method,target,headers=req.all_headers(),
                                  content=req.post_data_buffer or b"",follow_redirects=False)
            if resp.status_code>=500:
                failures.append((u.path,resp.status_code))
            route.fulfill(status=resp.status_code,headers=dict(resp.headers),body=resp.content)

        def abrir(w,h):
            ctx=browser.new_context(viewport={"width":w,"height":h},device_scale_factor=1)
            # Sessão real criada pelo login sintético acima; não guardar cookie
            # em artefato, URL, log ou captura.
            ctx.add_cookies([{"name":k,"value":v,"url":"http://testserver"}
                             for k,v in client.cookies.items() if k!="o_cel"])
            ctx.route("**/*",serve)
            page=ctx.new_page()
            page.on("pageerror",lambda e:page_errors.append(str(e)))
            return ctx,page

        def captura(page,nome):
            page.screenshot(path=str(pasta/(nome+".png")),animations="disabled",full_page=False)

        ctx,page=abrir(1440,900)
        page.goto("http://testserver/catalogo/promocoes?view=list")
        page.locator("table.o-list").wait_for()
        assert page.get_by_text("Oferta de verão",exact=True).is_visible()
        assert page.locator(".o-searchview").is_visible()
        captura(page,"01-list-desktop")
        page.goto("http://testserver/catalogo/promocoes?view=kanban")
        page.locator(".o-kanban").wait_for()
        captura(page,"02-kanban-desktop")
        page.goto("http://testserver/catalogo/promocoes/"+str(draft_id))
        page.locator("#record-form").wait_for()
        captura(page,"03-form-desktop")
        page.get_by_role("tab",name="Condições").click()
        captura(page,"04-condicoes-desktop")
        # Executa ação nativa e mostra a advertência real, não HTML simulado.
        page.get_by_role("button",name="Agendar").click()
        page.locator(".toast-warning",has_text="Possível sobreposição").wait_for(timeout=15000)
        captura(page,"05-alerta-sobreposicao")
        page.goto("http://testserver/catalogo/promocoes/painel")
        page.locator(".pm-cards").wait_for()
        assert page.get_by_text("Receita dos pedidos",exact=True).is_visible()
        captura(page,"06-painel-desktop")
        page.locator(".pm-card",has_text="Receita dos pedidos").click()
        page.locator("table.o-list").wait_for()
        assert page.get_by_text(ref,exact=True).is_visible()
        captura(page,"07-historico-desktop")
        ctx.close()

        # Nova sessão de navegador estreita SEM o_cel pré-configurado:
        # o JS real deve marcar a largura e abrir Kanban automaticamente.
        client.cookies.delete("o_cel")
        ctx,page=abrir(390,844)
        page.goto("http://testserver/catalogo/promocoes?view=list")
        page.locator(".o-kanban").wait_for(timeout=15000)
        assert not page.get_by_label("Ver como lista").count()
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
        captura(page,"08-kanban-mobile")
        page.goto("http://testserver/catalogo/promocoes/"+str(draft_id))
        page.locator("#record-form").wait_for()
        captura(page,"09-form-mobile")
        page.goto("http://testserver/catalogo/promocoes/painel")
        page.locator(".pm-cards").wait_for()
        assert not page.get_by_label("Ver como lista").count()
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
        captura(page,"10-painel-mobile")
        ctx.close()
        browser.close()
        assert not failures, failures
        assert not page_errors, page_errors
