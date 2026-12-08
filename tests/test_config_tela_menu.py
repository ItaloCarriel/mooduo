"""Tela de Configurações: clicar num item do menu lateral leva à seção.

O menu tem um link "#sec-<chave>" para cada seção, e cada um precisa achar a sua seção pelo id. O clique numa âncora
dispara "popstate" no navegador; a navegação interna (spa.js) buscava a tela de novo nessa hora, a rolagem voltava ao
topo no meio do salto e o que estava digitado e não salvo sumia. Âncora na mesma tela agora só rola até a seção."""

from __future__ import annotations

import json
import pathlib
import re
import shutil
import subprocess

import pytest

SPA = pathlib.Path(__file__).resolve().parents[1] / "mooduo" / "web" / "static" / "spa.js"


def test_cada_item_do_menu_lateral_tem_a_sua_secao():
    from fastapi.testclient import TestClient

    from mooduo.seed import ADMIN_PASSWORD
    from mooduo.web import app as W

    with TestClient(W.app) as c:
        c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
        r = c.get("/configuracoes")
    assert r.status_code == 200
    html = r.text
    nav = re.search(r'<nav class="o-settings-tabs".*?</nav>', html, re.S).group(0)
    links = re.findall(r'<a href="#([^"]+)" data-settings-tab="([^"]+)"', nav)
    secoes = re.findall(r'<section class="o-settings-section[^"]*" id="([^"]+)" data-settings-section="([^"]+)"', html)
    assert len(links) >= 5
    assert [h for h, _ in links] == [i for i, _ in secoes]            # mesma ordem, um link para cada seção
    assert all(h == f"sec-{k}" for h, k in links)                     # o destaque da rolagem acha o link pela chave
    assert all(i == f"sec-{k}" for i, k in secoes)
    for h, _ in links:
        assert len(re.findall(rf'\bid="{re.escape(h)}"', html)) == 1, h   # id único: o salto vai para a seção certa


HARNESS = r"""
const fs = require('fs');
const [src, destino] = [process.argv[2], process.argv[3]];
const ouvintes = [];
class EventTarget { addEventListener(t, f) { ouvintes.push([this, t, f]); } removeEventListener() {} }
globalThis.EventTarget = EventTarget;
const window = new EventTarget();
globalThis.HTMLFormElement = function () {}; HTMLFormElement.prototype.submit = function () {};
const document = new EventTarget();
document.body = { classList: { contains: (c) => c === 'o-webclient' }, querySelectorAll: () => [] };
document.head = { querySelectorAll: () => [] };
document.querySelector = () => null;
document.querySelectorAll = () => [];
let rolou = null;
document.getElementById = (id) => id === 'sec-fiscal' ? { scrollIntoView() { rolou = id; } } : null;
const location = { href: 'http://loja.test/configuracoes', origin: 'http://loja.test', pathname: '/configuracoes', search: '', hash: '' };
let buscou = false;
Object.assign(window, { FormData: function () {}, fetch: () => { buscou = true; return new Promise(() => {}); }, DOMParser: function () {},
  setInterval: () => 1, scrollY: 0, scrollTo: () => { rolou = 'topo'; }, matchMedia: () => ({ matches: false }) });
const history = { pushState() {}, replaceState() {}, state: null };
window.history = history;
globalThis.window = window; globalThis.document = document; globalThis.location = location; globalThis.history = history;
globalThis.fetch = window.fetch; globalThis.DOMParser = window.DOMParser; globalThis.FormData = window.FormData;
new Function(fs.readFileSync(src, 'utf8'))();
const u = new URL(destino);
Object.assign(location, { href: u.href, pathname: u.pathname, search: u.search, hash: u.hash });
ouvintes.find(([alvo, tipo]) => alvo === window && tipo === 'popstate')[2]({});
console.log(JSON.stringify({ buscou, rolou }));
process.exit(0);
"""


def _popstate(tmp_path, destino: str) -> dict:
    node = shutil.which("node")
    if not node:
        pytest.skip("node não instalado")
    h = tmp_path / "harness.js"
    h.write_text(HARNESS, encoding="utf-8")
    out = subprocess.run([node, str(h), str(SPA), destino], capture_output=True, text=True, timeout=30, check=True).stdout
    return json.loads(out.strip().splitlines()[-1])


def test_ancora_da_mesma_tela_so_rola_ate_a_secao(tmp_path):
    assert _popstate(tmp_path, "http://loja.test/configuracoes#sec-fiscal") == {"buscou": False, "rolou": "sec-fiscal"}


def test_voltar_para_a_mesma_tela_sem_ancora_nao_busca_de_novo(tmp_path):
    assert _popstate(tmp_path, "http://loja.test/configuracoes") == {"buscou": False, "rolou": "topo"}


@pytest.mark.parametrize("destino", ["http://loja.test/clientes", "http://loja.test/configuracoes?x=1#sec-fiscal"])
def test_voltar_para_outra_tela_continua_buscando(tmp_path, destino):
    assert _popstate(tmp_path, destino)["buscou"] is True
