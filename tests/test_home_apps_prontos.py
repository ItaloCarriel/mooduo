"""Home: a grade exibe somente apps prontos, sem mexer no catálogo de módulos."""

from pathlib import Path
from types import SimpleNamespace

from jinja2 import DictLoader, Environment, select_autoescape

TEMPLATE = Path(__file__).resolve().parents[1] / "mooduo/web/templates/home.html"


def _app(key, ready=True, **extra):
    return {"key": key, "name": key, "href": f"/{key}", "ready": ready, "custom": False} | extra


def _render(apps):
    env = Environment(loader=DictLoader({
        "home.html": TEMPLATE.read_text(encoding="utf-8"),
        "base.html": "{% block content %}{% endblock %}",
        "_busca_menus.html": "",
    }), autoescape=select_autoescape(("html",)))
    return env.get_template("home.html").render(
        apps=apps, ctx=SimpleNamespace(user=SimpleNamespace(nome="Admin")),
        ui=SimpleNamespace(app_icon=lambda key, _size: f"icon:{key}",
                           custom_icon=lambda icon, color, _size: f"custom:{icon}:{color}"),
    )


def test_home_oculta_apps_nao_prontos_e_preserva_ordem_e_icone_personalizado():
    html = _render([_app("vendas"), _app("fiscal", False),
                    _app("personalizado", custom=True, icon="star", color="green"), _app("compras")])
    assert 'data-app="fiscal"' not in html
    assert "Em breve" not in html and "is-soon" not in html
    assert html.index('data-app="vendas"') < html.index('data-app="personalizado"') < html.index('data-app="compras"')
    assert "custom:star:green" in html and 'href="/compras"' in html


def test_home_preserva_preferencia_de_whatsapp():
    legado = _app("whatsapp")
    meta = _app("whatsapp_meta", False)
    html = _render([legado, meta])
    assert 'data-app="whatsapp"' in html and 'data-app="whatsapp_meta"' not in html
    html = _render([legado, _app("whatsapp_meta")])
    assert 'data-app="whatsapp"' not in html and 'data-app="whatsapp_meta"' in html
    html = _render([_app("whatsapp", False), meta])
    assert 'data-app="whatsapp"' not in html and 'data-app="whatsapp_meta"' not in html
