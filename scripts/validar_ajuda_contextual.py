"""Validação visual isolada: Jinja do formulário real, dados fictícios, Chromium.

Não usa ERP, base PostgreSQL ou chamadas de rede. Requer playwright e chromium.
"""
import os
from pathlib import Path
from types import SimpleNamespace

from jinja2 import ChoiceLoader, DictLoader, Environment, FileSystemLoader, select_autoescape
from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "mooduo/web/static"
TEMPLATE = ROOT / "mooduo/web/templates"
# A moldura é mínima, mas o formulário de estoque e seus textos são os reais.
loader = ChoiceLoader([DictLoader({"base.html": """<!doctype html><html lang="pt-BR"><head>
<meta name="viewport" content="width=device-width, initial-scale=1"></head>
<body class="o-webclient">{% block content %}{% endblock %}</body></html>"""}), FileSystemLoader(TEMPLATE)])
env = Environment(loader=loader, autoescape=select_autoescape())
form = env.get_template("estoque_lancar.html")
form_context = dict(
    tipo="entrada", it=SimpleNamespace(id="FICTICIO", nome="Produto fictício", saldo=24, uom="un", minimo=5),
    motivos=[("compra", "Compra"), ("ajuste", "Ajuste")], motivos_ajuste=[("inventario", "Inventário")],
    ui=SimpleNamespace(breadcrumbs=lambda _: "Estoque / Registrar entrada", icon=lambda _: ""),
)
html = form.render(**form_context, permite_custo_manual=True)
restrito = form.render(**form_context, permite_custo_manual=False)
assert 'name="custo_unitario"' not in restrito
assert 'Custo unitário da compra (R$)' not in restrito
assert 'Sem data, vence em 30 dias.' in restrito
# Reproduz os contratos de markup do renderer genérico e configurações.
html = html.replace("</body>", """<div class="o-field"><label for="teste" title="Descrição do campo"
data-context-help-title><span class="o-has-legend">Rótulo fictício</span></label><input id="teste"></div>
<div class="o-field o-field-check"><label class="o-switch" title="Ajuda do campo lógico" data-context-help-title>
<input id="teste-check" type="checkbox"><span class="o-switch-ui"></span><span>Campo lógico</span></label></div>
<div class="o-setting-box"><div class="o-setting-label">Configuração teste</div>
<div class="o-setting-help" data-context-help>Descrição da configuração</div>
<div class="o-setting-help" role="status">Estado preservado</div></div></body>""")
with sync_playwright() as p:
    browser = p.chromium.launch(headless=True, args=["--no-sandbox"])
    for width, height, touch in [(1440, 900, False), (390, 844, True)]:
        page = browser.new_page(viewport={"width": width, "height": height}, has_touch=touch, is_mobile=touch)
        page.route("**/*", lambda route: route.abort())
        page.set_content(html)
        for css in ("mooduo.css", "tokens.css", "apple.css", "context-help.css"):
            page.add_style_tag(path=str(STATIC / css))
        source = page.get_by_text("Sem data, vence em 30 dias.", exact=True)
        expect(source).to_be_visible()
        page.add_script_tag(path=str(STATIC / "context-help.js"))
        expect(source).to_be_hidden()
        button = page.get_by_role("button", name="Ajuda sobre Vencimento do título")
        expect(button).to_have_attribute("type", "button")
        expect(page.get_by_text("Compra com fornecedor gera título a pagar.", exact=True)).to_be_visible()
        expect(page.get_by_text("Estado preservado", exact=True)).to_be_visible()
        expect(page.get_by_placeholder("Ex.: 4,50")).to_be_visible()
        if touch:
            button.tap()
        else:
            button.hover()
        popup = page.get_by_role("tooltip")
        expect(popup).to_have_text("Sem data, vence em 30 dias.")
        box = popup.bounding_box()
        assert box and box["x"] >= 0 and box["x"] + box["width"] <= width
        assert box["y"] >= 0 and box["y"] + box["height"] <= height
        if os.getenv("MOODUO_HELP_SCREENSHOTS"):
            output = Path(os.environ["MOODUO_HELP_SCREENSHOTS"])
            output.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=str(output / f"ajuda-{width}.png"))
        page.keyboard.press("Escape")
        expect(popup).to_have_count(0)
        if touch:
            button.tap()
            expect(popup).to_be_visible()
            page.get_by_placeholder("Ex.: 4,50").tap()
            expect(popup).to_have_count(0)
        else:
            page.get_by_role("button", name="Ajuda sobre Custo unitário da compra (R$)").focus()
            expect(popup).to_be_visible()
            page.keyboard.press("Escape")
            expect(popup).to_have_count(0)
        generic = page.get_by_role("button", name="Ajuda sobre Rótulo fictício")
        expect(generic).to_be_visible()
        generic.click()
        expect(popup).to_have_text("Descrição do campo")
        checkbox = page.get_by_role("button", name="Ajuda sobre Campo lógico")
        checkbox.click()
        assert not page.locator("#teste-check").is_checked()
        expect(popup).to_have_text("Ajuda do campo lógico")
        page.locator(".o-setting-box .o-context-help-button").click()
        expect(popup).to_have_text("Descrição da configuração")
        page.evaluate("""() => {
          const row = document.createElement('div'); row.className = 'o-field';
          row.innerHTML = '<label for="spa">Campo novo</label><input id="spa"><small data-context-help>Ajuda nova</small>';
          document.body.appendChild(row);
        }""")
        new = page.get_by_role("button", name="Ajuda sobre Campo novo")
        expect(new).to_be_visible()
        new.click()
        expect(popup).to_have_text("Ajuda nova")
        page.locator(".o-context-help-description").evaluate_all(
            "(nodes) => { if (new Set(nodes.map(n => n.id)).size !== nodes.length) throw Error('IDs duplicados'); }"
        )
        page.close()
        print(f"OK Chromium {width}x{height} ({'toque' if touch else 'hover/teclado'})")
    browser.close()
