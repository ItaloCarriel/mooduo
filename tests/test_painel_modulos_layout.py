"""Contrato visual dos painéis: template real, filtros e navegação sem JavaScript."""
from pathlib import Path

from jinja2 import Environment, FileSystemLoader

from mooduo.web.app import templates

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
