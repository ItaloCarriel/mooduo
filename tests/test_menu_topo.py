"""Menu do topo com "Mais ▾" (menu_topo.js / menu_topo.css).

Os itens do menu do app que não cabem na barra saem do fim e vão para "Mais", na mesma ordem. A área da direita
(sincronização, empresa, usuário) nunca é coberta e a página nunca rola para o lado. Em até 900 px a gaveta mostra
tudo; em até 700 px um ponto colorido mostra o estado da sincronização. O comportamento do script é conferido com
node num DOM mínimo com barra de largura simulada (tests/menu_topo_harness.js)."""

from __future__ import annotations

import json
import pathlib
import re
import shutil
import subprocess

import pytest

RAIZ = pathlib.Path(__file__).resolve().parents[1]
STATIC = RAIZ / "mooduo" / "web" / "static"
JS = STATIC / "menu_topo.js"
CSS = STATIC / "menu_topo.css"
BASE = RAIZ / "mooduo" / "web" / "templates" / "base.html"
HARNESS = pathlib.Path(__file__).resolve().parent / "menu_topo_harness.js"
TODOS = ["Configurações Gerais", "Minha segurança", "Usuários e Empresas", "Pagamentos", "E-mail", "Balanças",
         "Sincronização", "Técnico"]


def test_base_carrega_css_depois_do_apple_e_js_com_defer():
    html = BASE.read_text(encoding="utf-8")
    assert html.count("/static/menu_topo.css") == 1 and html.count("/static/menu_topo.js") == 1
    assert html.index("/static/apple.css") < html.index("/static/menu_topo.css") < html.index("</head>")
    assert re.search(r'<script src="/static/menu_topo\.js\?v=\{\{ version \}\}" defer></script>', html)
    assert html.index("/static/mooduo.js") < html.index("/static/menu_topo.js")


def test_spa_roda_o_menu_de_novo_a_cada_troca_de_tela():
    spa = (STATIC / "spa.js").read_text(encoding="utf-8")
    reiniciar = re.search(r"var REINICIAR = (/.*/);", spa).group(1)
    assert "menu_topo" in reiniciar and "mooduo" in reiniciar and "python-editor" in reiniciar


def test_css_rede_de_seguranca_e_cantos():
    css = CSS.read_text(encoding="utf-8")
    assert re.search(r"\.o-navbar\s*\{\s*overflow-x:\s*clip;", css)
    assert re.search(r"\.o-systray\s*\{[^}]*flex:\s*none", css)
    assert re.search(r"@media \(min-width: 901px\)\s*\{\s*\.o-menu-sections > \[data-no-mais\]", css)
    for regra in re.findall(r"\.o-menu-mais[^{]*\{[^}]*\}", css):
        for r in re.findall(r"border-radius:\s*(\d+)px", regra):
            assert int(r) <= 4, regra
    assert "--mooduo-shadow-pop" in css
    assert re.search(r"\.o-navbar \.o-avatar\s*\{\s*border-radius:\s*4px", css)              # avatar: canto de 4 px
    assert re.search(r"\.o-module \.o-k-foot\s*\{[^}]*flex-wrap:\s*wrap", css)              # Desinstalar não vaza


def test_botao_menu_entre_701_e_900_encosta_no_nome_com_canto_de_4px():
    css = CSS.read_text(encoding="utf-8")
    m = re.search(r"@media \(min-width: 701px\) and \(max-width: 900px\)\s*\{\s*\.o-menu-burger\s*\{([^}]*)\}", css)
    assert m, "regra do botão Menu entre 701 e 900 px"
    assert re.search(r"(^|;)\s*margin-left:\s*8px\s*(;|$)", m.group(1).strip())
    assert re.search(r"(^|;)\s*border-radius:\s*4px\s*(;|$)", m.group(1).strip())


def test_tela_renderizada_carrega_o_menu_do_topo():
    from fastapi.testclient import TestClient

    from mooduo.seed import ADMIN_PASSWORD
    from mooduo.web import app as W

    with TestClient(W.app) as c:
        c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
        r = c.get("/configuracoes")
    assert r.status_code == 200
    assert "/static/menu_topo.css?v=" in r.text and "/static/menu_topo.js?v=" in r.text
    assert re.search(r'<nav class="o-menu-sections" id="o-menu-sections"', r.text)


@pytest.fixture(scope="module")
def R():
    node = shutil.which("node")
    if not node:
        pytest.skip("node não instalado")
    out = subprocess.run([node, str(HARNESS), str(JS)], capture_output=True, text=True, timeout=60, check=True,
                         encoding="utf-8").stdout
    return json.loads(out.strip().splitlines()[-1])


def _confere_corte(e):
    assert e["naBarra"] + e["noMais"] == TODOS                       # ordem estável: os que sobram saem do fim
    assert e["maisVisivel"] is bool(e["noMais"])
    assert e["folga"] >= 16                                         # pelo menos 16 px até a sincronização


@pytest.mark.parametrize("w", [1600, 1440, 1280, 1024, 950])
def test_mais_recolhe_do_fim_sem_cobrir_a_direita(R, w):
    _confere_corte(R[f"larg-{w}"])


def test_mais_cresce_quando_a_barra_estreita(R):
    n = [len(R[f"larg-{w}"]["naBarra"]) for w in (1600, 1440, 1280, 1024)]
    assert n == sorted(n, reverse=True) and n[0] == 8 and n[-1] < 8


def test_lista_do_mais_tem_cabecalho_dos_submenus_na_ordem(R):
    e = R["larg-1024"]
    cab = [x[2:] for x in e["lista"] if x.startswith("H:")]
    soltos = [x for x in e["lista"] if not x.startswith("H:") and x in TODOS]
    assert [x for x in e["noMais"] if x in cab + soltos] == e["noMais"]
    assert cab == [x for x in e["noMais"] if x in cab]


def test_item_ativo_dentro_do_mais(R):
    e = R["ativoNoMais"]
    assert "Técnico" in e["noMais"] and e["maisAtivo"] is True
    assert "Logs*@" in e["lista"]                                   # classe active e aria-current=page
    assert R["larg-1024"]["maisAtivo"] is False                     # ativo na barra: Mais não fica verde


def test_gaveta_ate_900_mostra_tudo_sem_mais(R):
    e = R["gaveta"]
    assert e["naBarra"] == TODOS and e["noMais"] == [] and e["maisVisivel"] is False and e["lista"] == []


def test_recalcula_no_resize(R):
    assert R["voltou1440"]["naBarra"] == R["larg-1440"]["naBarra"]
    assert R["resize1024"]["naBarra"] == R["larg-1024"]["naBarra"]
    _confere_corte(R["voltou1440"]); _confere_corte(R["resize1024"])


def test_recalcula_quando_o_texto_da_sincronizacao_cresce(R):
    antes, depois = R["sincAntes"], R["sincDepois"]
    assert len(depois["naBarra"]) < len(antes["naBarra"])
    _confere_corte(depois)


def test_teclado_setas_home_end_e_esc(R):
    k = R["teclado"]
    assert k["abriu"] and k["aria"] == "true"
    assert k["primeiro"] != k["segundo"] and k["ultimo"] == "Logs"
    assert k["home"] == k["primeiro"] and k["circulou"] == k["ultimo"]
    assert k["fechouEsc"] and k["focoNoMais"] and k["ariaFechado"] == "false"
    assert k["enterAbre"] and k["cliqueForaFecha"] and k["outroMenuFecha"]


def test_ponto_da_sincronizacao_no_celular(R):
    c = R["celular"]
    assert c["ponto"] and c["primeiroDaArea"] and c["href"] == "/sincronizacao"
    assert c["classe"] == "o-sync-ponto o-sync-ponto-ok" and c["aria"] == "Sincronização: Tudo sincronizado"
    assert c["classeErro"] == "o-sync-ponto o-sync-ponto-error" and c["ariaErro"].endswith("Erro na sincronização")


def test_troca_de_tela_solta_observadores_e_nao_duplica(R):
    assert R["spa"] == {"desligou": True, "mais": 1, "pontos": 1}
