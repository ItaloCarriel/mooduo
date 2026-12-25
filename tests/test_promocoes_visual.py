"""Aceite visual das rotas nativas, com Postgres de teste e Chromium real.

Executar somente no laboratório explícito; todos os cadastros e usos são
fictícios; HTTP real só em loopback, sem cobrança, emissão fiscal ou alteração de produção.
"""
import os
import socket
import threading
import time
from contextlib import contextmanager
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


@contextmanager
def servidor_local(app):
    """HTTP real em loopback: redirects e cookies do Chromium, sem simular transporte."""
    import uvicorn

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        porta = sock.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=porta,
                                               access_log=False, lifespan="on"))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            limite = time.monotonic() + 30
            while not server.started and thread.is_alive() and time.monotonic() < limite:
                time.sleep(0.05)
            assert server.started, "Servidor local de prévia não iniciou."
            yield f"http://127.0.0.1:{porta}"
        finally:
            server.should_exit = True
            thread.join(timeout=20)
            assert not thread.is_alive(), "Servidor de prévia não encerrou."


@pytest.mark.skipif(not os.environ.get("MOODUO_PROMO_VISUAL_DIR"),
                    reason="Prévia real somente em laboratório visual explícito")
def test_previa_nativa_promocoes(make_env):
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


    with servidor_local(app) as base, sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True,args=["--disable-background-networking","--disable-dev-shm-usage"])
        failures = []
        page_errors = []
        liberar_posts = []
        origem = urlsplit(base).netloc

        def serve(route):
            req = route.request
            u = urlsplit(req.url)
            if (u.scheme,u.netloc)!=("http",origem):
                route.abort()
                return
            if req.method=="POST" and u.path.endswith("/liberar"):
                liberar_posts.append(u.path)
            route.continue_()

        def abrir(w,h):
            ctx=browser.new_context(viewport={"width":w,"height":h},device_scale_factor=1,service_workers="block",locale="pt-BR",timezone_id="America/Manaus")
            ctx.route("**/*",serve)
            page=ctx.new_page()
            page.on("pageerror",lambda e:page_errors.append(str(e)))
            page.on("response", lambda r: failures.append((urlsplit(r.url).path,r.status)) if r.status>=500 else None)
            page.goto(base+"/login")
            page.locator("input[name=login]").fill("admin")
            page.locator("input[name=senha]").fill(ADMIN_PASSWORD)
            page.get_by_role("button",name="Entrar",exact=True).click()
            page.locator(".o-company > summary").wait_for()
            page.locator(".o-company > summary").click()
            seletor = f'button[name=company_id][value="{empresa}"]'
            if page.locator(seletor).get_attribute("aria-checked")!="true":
                page.locator(seletor).click()
                page.locator(".o-company-name").filter(has_text="Empresa A").wait_for()
            else:
                page.locator(".o-company > summary").click()
            return ctx,page

        def captura(page,nome):
            page.screenshot(path=str(pasta/(nome+".png")),animations="disabled",full_page=False)

        ctx,page=abrir(1440,900)
        page.goto(base+"/catalogo/promocoes?view=list")
        page.locator("table.o-list").wait_for()
        assert page.get_by_text("Oferta de verão",exact=True).is_visible()
        assert page.locator(".o-searchview").is_visible()
        captura(page,"01-list-desktop")
        page.goto(base+"/catalogo/promocoes?view=kanban")
        page.locator(".o-kanban").wait_for()
        captura(page,"02-kanban-desktop")
        page.goto(base+"/catalogo/promocoes/"+str(draft_id))
        page.locator("#record-form").wait_for()
        captura(page,"03-form-desktop")
        page.get_by_role("tab",name="Condições").click()
        captura(page,"04-condicoes-desktop")
        # Executa ação nativa e mostra a advertência real, não HTML simulado.
        # Antes da ação, confirmar que a campanha alvo ainda é rascunho e
        # o conflito selecionado pertence à mesma empresa/produto.
        with make_env("A") as env:
            from mooduo.addons.mooduo_catalogo.promocoes_models import conflitos_potenciais
            alvo = env["catalogo.promocao"].browse(draft_id)
            assert alvo.estado == "rascunho"
            assert any(row[1]=="Oferta de verão" for row in conflitos_potenciais(env, alvo))
        page.get_by_role("button",name="Agendar").click()
        page.locator(".toast-warning",has_text="Possível sobreposição").wait_for(timeout=15000)
        assert "Oferta de verão" in page.locator(".toast-warning").inner_text()
        assert len(liberar_posts)==1, liberar_posts
        captura(page,"05-alerta-sobreposicao")
        with make_env("A") as env:
            assert env["catalogo.promocao"].browse(draft_id).estado=="liberada"
        page.goto(base+"/catalogo/promocoes/painel")
        page.locator(".pm-cards").wait_for()
        assert page.get_by_text("Receita dos pedidos",exact=True).is_visible()
        assert page.locator(".pm-card",has_text="Unidades beneficiadas").locator("strong").inner_text()=="2"
        captura(page,"06-painel-desktop")
        page.locator(".pm-card",has_text="Receita dos pedidos").click()
        page.locator("table.o-list").wait_for()
        assert page.get_by_text(ref,exact=True).is_visible()
        captura(page,"07-historico-desktop")
        # Entrada usada pelo operador: novo registro, escolha do tipo, aba
        # dinâmica, inclusão em grade, persistência, edição e reabertura.
        nome_novo = "Faixas teste " + uuid4().hex[:4]
        page.goto(base+"/catalogo/promocoes/novo")
        page.locator("#record-form").wait_for()
        page.locator("input[name=nome]").fill(nome_novo)
        page.locator("select[name=tipo]").select_option("faixas")
        page.locator("input[name=inicio]").fill("2026-12-01T08:00")
        page.locator("input[name=fim]").fill("2028-12-31T23:59")
        page.get_by_role("tab",name="Faixas progressivas").click()
        page.locator("select[name=modo_faixas]").select_option("todas")
        grade=page.locator('[data-grid="faixa_ids"]')
        for quantidade, percentual in (("5","10"),("10","20")):
            grade.locator("[data-grid-add]").click()
            grade.locator('input[name$=".quantidade"]').last.fill(quantidade)
            grade.locator('input[name$=".percentual"]').last.fill(percentual)
        captura(page,"11-faixas-novo-desktop")
        page.get_by_role("button",name="Salvar",exact=True).click()
        page.wait_for_url(lambda url: not urlsplit(url).path.endswith("/novo"), timeout=15000)
        limite=time.monotonic()+15
        from mooduo.orm import Filter
        while True:
            with make_env("A") as env:
                criado = env["catalogo.promocao"].search(Filter.eq("nome",nome_novo))
                fid = criado.id if criado else None
                gravadas = list(criado.faixa_ids) if criado else []
            if fid and len(gravadas)==2:
                break
            assert time.monotonic()<limite, (fid, gravadas)
            page.wait_for_timeout(100)
        page.goto(base+"/catalogo/promocoes/"+str(fid))
        page.get_by_role("tab",name="Faixas progressivas").click()
        assert page.locator("select[name=modo_faixas]").input_value()=="todas"
        assert page.get_by_text("A partir de (quantidade)",exact=True).is_visible()
        captura(page,"12-faixas-todas-desktop")
        page.locator("select[name=modo_faixas]").select_option("excedentes")
        grade=page.locator('[data-grid="faixa_ids"]')
        grade.locator('input[name$=".percentual"]').first.fill("12")
        page.get_by_role("button",name="Salvar",exact=True).click()
        from mooduo.addons.mooduo_catalogo.promocoes_models import faixas_da_campanha
        limite=time.monotonic()+15
        while True:
            with make_env("A") as env:
                gravadas=faixas_da_campanha(env,empresa,fid)
                modo_gravado=env["catalogo.promocao"].browse(fid).modo_faixas
            if gravadas==((D(5),D(12)),(D(10),D(20))) and modo_gravado=="excedentes":
                break
            assert time.monotonic()<limite, (gravadas,modo_gravado)
            page.wait_for_timeout(100)
        page.goto(base+"/catalogo/promocoes/"+str(fid))
        page.get_by_role("tab",name="Faixas progressivas").click()
        assert page.locator("select[name=modo_faixas]").input_value()=="excedentes"
        captura(page,"13-faixas-excedentes-desktop")
        # Alterar e descartar não modifica o rascunho gravado.
        page.locator("select[name=modo_faixas]").select_option("todas")
        page.goto(base+"/catalogo/promocoes/"+str(fid))
        page.get_by_role("tab",name="Faixas progressivas").click()
        assert page.locator("select[name=modo_faixas]").input_value()=="excedentes"
        page.get_by_role("tab",name="Condições").click()
        campo=page.locator('input[name="exige_cliente_identificado"]')
        assert not campo.is_checked()
        page.locator('label.o-switch').filter(has=campo).click()
        assert campo.is_checked()
        page.get_by_role("button",name="Salvar",exact=True).click()
        limite=time.monotonic()+15
        while True:
            with make_env("A") as env:
                gravado=env["catalogo.promocao"].browse(fid).exige_cliente_identificado
            if gravado:
                break
            assert time.monotonic()<limite
            page.wait_for_timeout(100)
        page.goto(base+"/catalogo/promocoes/"+str(fid))
        page.get_by_role("tab",name="Condições").click()
        assert page.locator('input[name="exige_cliente_identificado"]').is_checked()
        captura(page,"15-cliente-identificado-desktop")
        ctx.close()

        # Nova sessão de navegador estreita SEM o_cel pré-configurado:
        # o JS real deve marcar a largura e abrir Kanban automaticamente.
        ctx,page=abrir(390,844)
        page.goto(base+"/catalogo/promocoes?view=list")
        page.locator(".o-kanban").wait_for(timeout=15000)
        assert not page.get_by_label("Ver como lista").count()
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
        captura(page,"08-kanban-mobile")
        page.goto(base+"/catalogo/promocoes/"+str(draft_id))
        page.locator("#record-form").wait_for()
        captura(page,"09-form-mobile")
        page.goto(base+"/catalogo/promocoes/painel")
        page.locator(".pm-cards").wait_for()
        assert not page.get_by_label("Ver como lista").count()
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
        assert page.locator(".pm-card",has_text="Unidades beneficiadas").locator("strong").inner_text()=="2"
        captura(page,"10-painel-mobile")
        page.goto(base+"/catalogo/promocoes/"+str(fid))
        page.locator("#record-form").wait_for()
        page.get_by_role("tab",name="Faixas progressivas").click()
        page.locator('[data-grid="faixa_ids"]').scroll_into_view_if_needed()
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
        assert page.get_by_text("A partir de (quantidade)",exact=True).is_visible()
        captura(page,"14-faixas-mobile")
        page.get_by_role("tab",name="Condições").click()
        campo=page.locator('input[name="exige_cliente_identificado"]')
        assert campo.is_checked()
        page.locator('label.o-switch').filter(has=campo).scroll_into_view_if_needed()
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
        captura(page,"16-cliente-identificado-mobile")
        ctx.close()
        browser.close()
        assert not failures, failures
        assert not page_errors, page_errors
