"""Home: a barra do topo fica translúcida só quando a página rola.

Pedido do Italo em 08/12: no celular, ao rolar a grade de apps, os ícones apareciam por trás do chip "Tudo
sincronizado", do seletor da empresa e do avatar. O menu_topo.js liga ``.is-scrolled`` no body passando de 8 px
(ouvinte passivo); o menu_topo.css dá à barra da home o fundo da página translúcido, com blur onde houver
``backdrop-filter``. No topo a barra segue transparente (PR #245). O comportamento do script é conferido com node num
DOM mínimo (sem navegador); o efeito visual em si não.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]
STATIC = RAIZ / "mooduo" / "web" / "static"
JS = STATIC / "menu_topo.js"
MENU_TOPO = (STATIC / "menu_topo.css").read_text("utf-8")
MOODUO = (STATIC / "mooduo.css").read_text("utf-8")


def _regras(css: str, seletor: str) -> list[str]:
    return re.findall(r"(?:^|[}\s])" + re.escape(seletor) + r"\s*\{([^}]*)\}", css)


def test_no_topo_a_barra_da_home_segue_transparente():
    assert re.search(r"background:\s*transparent", "".join(_regras(MOODUO, "body.o-home .o-navbar")))
    assert re.search(r"background:\s*transparent", "".join(_regras(MENU_TOPO, "body.o-home .o-systray")))


def test_rolada_a_barra_ganha_o_fundo_da_pagina_translucido():
    regras = _regras(MENU_TOPO, "body.o-home.is-scrolled .o-navbar")
    assert len(regras) == 3
    solido, translucido, com_blur = regras
    assert re.search(r"background:\s*var\(--mooduo-bg\)", solido)                       # sem color-mix: cor lisa
    assert re.search(r"background:\s*color-mix\(in srgb, var\(--mooduo-bg\) \d+%, transparent\)", translucido)
    assert re.search(r"background:\s*color-mix\(in srgb, var\(--mooduo-bg\) \d+%, transparent\)", com_blur)
    assert re.search(r"(?<!-)backdrop-filter:\s*saturate\(\d+%\) blur\(\d+px\)", com_blur)
    assert re.search(r"-webkit-backdrop-filter:", com_blur)
    # o blur só entra junto com color-mix (sem color-mix o fundo ficaria vazio, só com o blur)
    assert re.search(r"@supports \(\(backdrop-filter: blur\(1px\)\) or \(-webkit-backdrop-filter: blur\(1px\)\)\) "
                     r"and \(background: color-mix\(", MENU_TOPO)
    assert re.search(r"transition:\s*background-color \.2s ease", "".join(_regras(MENU_TOPO, "body.o-home .o-navbar")))


def test_so_a_home_muda_e_o_chip_mantem_o_verde():
    sem_comentarios = re.sub(r"/\*.*?\*/", "", MENU_TOPO, flags=re.S)
    for sel in re.findall(r"([^{}]*\.is-scrolled[^{]*)\{", sem_comentarios):
        assert sel.strip().startswith("body.o-home.is-scrolled"), sel
    assert re.search(r"background:\s*var\(--mooduo-success-soft\)", "".join(_regras(MOODUO, ".o-sync-ok")))
    assert "is-scrolled" not in MOODUO


HARNESS = r"""
const fs = require('fs');
const classes = new Set();
const body = { classList: { toggle(k, on) { on ? classes.add(k) : classes.delete(k); }, contains: k => classes.has(k) } };
const ouv = [];
const window = { scrollY: 0, addEventListener(t, f, o) { ouv.push([t, f, o]); }, removeEventListener() {} };
const ouvDoc = [];
const document = { body, querySelector: () => null, addEventListener(t, f) { ouvDoc.push([t, f]); } };
Object.assign(globalThis, { window, document });
const rodar = () => new Function(fs.readFileSync(process.argv[1], 'utf8'))();
const rolar = y => { window.scrollY = y; ouv.filter(o => o[0] === 'scroll').forEach(o => o[1]()); return classes.has('is-scrolled'); };
const R = {};
rodar();
R.ouvintes = ouv.map(o => [o[0], o[2]]);
R.topo = classes.has('is-scrolled');
R.y8 = rolar(8); R.y9 = rolar(9); R.y300 = rolar(300); R.volta0 = rolar(0);
// troca de tela do spa.js (simulada): solta os ouvintes, troca os atributos do body, roda o arquivo de novo,
// leva a página ao topo sem evento de scroll (mesma posição já no topo não dispara) e avisa "mooduo:tela"
window.scrollY = 500; ouv.length = 0; ouvDoc.length = 0; classes.clear(); rodar();
R.novaTelaRolada = classes.has('is-scrolled'); R.ouvintesDepois = ouv.length;
window.scrollY = 0; ouvDoc.filter(o => o[0] === 'mooduo:tela').forEach(o => o[1]());
R.depoisDaTroca = classes.has('is-scrolled');
R.y50 = rolar(50); R.depoisScrollTo0 = rolar(0);
console.log(JSON.stringify(R));
"""


def test_script_liga_e_desliga_is_scrolled_com_ouvinte_passivo():
    node = shutil.which("node")
    if not node:
        pytest.skip("node não instalado")
    out = subprocess.run([node, "-e", HARNESS, str(JS)], capture_output=True, text=True, timeout=60, check=True,
                         encoding="utf-8").stdout
    r = json.loads(out.strip().splitlines()[-1])
    assert r["ouvintes"] == [["scroll", {"passive": True}]]
    assert r["topo"] is False and r["y8"] is False                  # até 8 px conta como topo
    assert r["y9"] is True and r["y300"] is True and r["volta0"] is False
    assert r["novaTelaRolada"] is True and r["ouvintesDepois"] == 1  # o arquivo liga um ouvinte só por execução
    assert r["depoisDaTroca"] is False                              # "mooduo:tela" corrige depois do scrollTo
    assert r["y50"] is True and r["depoisScrollTo0"] is False


def test_spa_solta_os_ouvintes_do_window_antes_de_rodar_o_script_de_novo():
    spa = (STATIC / "spa.js").read_text("utf-8")
    assert "menu_topo" in re.search(r"var REINICIAR = (/.*/);", spa).group(1)
    assert re.search(r"if \(this === document \|\| this === window\) registry\.push", spa)
    assert re.search(r"registry\.forEach\(function \(r\) \{ r\[0\]\.removeEventListener", spa)
    assert spa.index("teardown();") < spa.index('dispatchEvent(new CustomEvent("mooduo:tela"))')


@pytest.fixture()
def admin(database):
    from fastapi.testclient import TestClient

    from mooduo.seed import ADMIN_PASSWORD
    from mooduo.web.app import app

    with TestClient(app) as c:
        assert c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}, follow_redirects=False).status_code == 303
        yield c


def test_home_responde_e_carrega_o_css_e_o_script(admin):
    r = admin.get("/")
    assert r.status_code == 200
    assert re.search(r'<body class="[^"]*\bo-home\b', r.text)
    assert '<header class="o-navbar">' in r.text
    assert "/static/menu_topo.css?v=" in r.text and "/static/menu_topo.js?v=" in r.text
    js = admin.get("/static/menu_topo.js")
    assert js.status_code == 200 and 'addEventListener("scroll", marcarRolagem, { passive: true })' in js.text
    css = admin.get("/static/menu_topo.css")
    assert css.status_code == 200 and "body.o-home.is-scrolled .o-navbar" in css.text
