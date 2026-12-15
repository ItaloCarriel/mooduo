"""Contrato visual dos painéis: template real, filtros e navegação sem JavaScript."""
from pathlib import Path
import re

from fastapi.testclient import TestClient
from jinja2 import Environment, FileSystemLoader
import pytest

from mooduo.seed import ADMIN_PASSWORD
from mooduo.web.app import app, templates

ARQUIVOS = Path(__file__).resolve().parents[1] / "mooduo" / "web"


def renderizar(**kwargs):
    env = Environment(loader=FileSystemLoader(ARQUIVOS / "templates"), autoescape=True)
    env.filters.update(templates.env.filters)
    env.globals.update(templates.env.globals)
    vals = dict(titulo="Contas a pagar", painel_url="/financeiro/pagar/painel", lista_url="/financeiro/pagar",
                filtros=[], cards=[], graficos=[], atalhos=[], ctx=None)
    vals.update(kwargs)
    return env.get_template("painel_modulos.html").render(**vals)


def test_filtros_nativos_e_cartao_com_destino():
    resp = renderizar(filtros=[dict(nome="periodo", rotulo="Período", valor="mes", opcoes=[("hoje", "Hoje"), ("mes", "Mês")])],
                     cards=[dict(titulo="Em aberto", valor="R$ 14,00", sub="Duas parcelas", href="/pagar?f=aberto", tom="alerta")],
                     atalhos=[dict(titulo="Novo", href="/pagar/novo")])
    assert 'method="get" action="/financeiro/pagar/painel"' in resp
    assert 'name="periodo"' in resp and 'value="mes" selected' in resp
    assert 'type="submit">Aplicar' in resp
    assert 'href="/pagar?f=aberto"' in resp and "R$ 14,00" in resp
    assert 'href="/pagar/novo"' in resp and 'href="/financeiro/pagar"' in resp


def test_link_e_valor_textual_para_cada_grafico():
    itens = [dict(rotulo="Até 7 dias", valor="R$ 14,00", numero=14, pct=110, href="/pagar?f=semana"),
             dict(rotulo="Hoje", valor="R$ 2,00", numero=2, pct=-3, href="/pagar?f=hoje")]
    resp = renderizar(graficos=[dict(titulo=x.title(), tipo=x, itens=itens) for x in ("barra", "linha", "pizza")])
    assert "width:100%" in resp and "width:0%" in resp
    assert "--pm-pct:100%" in resp and "--pm-pct:0%" in resp
    assert "stroke-dasharray=\"87.5 12.5\"" in resp
    assert resp.count('href="/pagar?f=semana"') == 4
    assert resp.count('href="/pagar?f=hoje"') == 4
    assert 'aria-label="Hoje: R$ 2,00"' in resp
    assert resp.count("R$ 14,00") >= 3


def test_rotulo_escapado_e_estado_vazio_sem_grafico_inventado():
    resp = renderizar(titulo="<script>não</script>", graficos=[dict(titulo="Tendência", tipo="linha", itens=[])])
    assert "<script>não</script>" not in resp
    assert "&lt;script&gt;não&lt;/script&gt;" in resp
    assert "Nenhum dado para os filtros selecionados." in resp
    assert '<div class="pm-serie"' not in resp


@pytest.fixture(scope="module")
def navegador(database):
    with TestClient(app) as c:
        c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
        yield c


@pytest.mark.parametrize(("base", "painel"), [
    ("/produtos", "/produtos/painel"),
    ("/vendas", "/vendas/painel"),
    ("/compras", "/compras/painel"),
    ("/locacao/contratos", "/locacao/painel"),
])
def test_seletor_nativo_nos_tres_modos(navegador, base, painel):
    c = navegador
    c.cookies.delete("o_cel")
    assert f'class="o-app" href="{base}"' in c.get("/").text

    def grupo(url, ativo):
        r = c.get(url)
        assert r.status_code == 200
        s = re.search(r'<div class="o-switch-view has-panel"[^>]*>(.*?)</div>', r.text, re.S).group(1)
        assert re.findall('aria-label="Ver como ([^"]+)"', s) == ["lista", "kanban", "painel"]
        assert f'aria-label="Ver como {ativo}" aria-current="page"' in s
        assert s.count('aria-current="page"') == 1
        return s

    assert f'href="{painel}"' in grupo(base, "lista")
    grupo(base + "?view=kanban", "kanban")
    s = grupo(painel + "?periodo=hoje", "painel")
    assert f'href="{base}?view=list&amp;pd=1&amp;dp=1&amp;dp_periodo=hoje' in s
    assert f'href="{base}?view=kanban&amp;pd=1&amp;dp=1&amp;dp_periodo=hoje' in s
    # Vendas abre sempre em lista (lista_no_celular, regra de produção em records.py); as demais lembram a visão
    padrao = "lista" if base == "/vendas" else "kanban"
    grupo(base, padrao)
    grupo(base + "?view=list", "lista")
    grupo(base, "lista")
    c.cookies.set("o_cel", "1")
    grupo(base, padrao)
    grupo(base + "?view=list", "lista")
    grupo(base + "?view=kanban", "kanban")
