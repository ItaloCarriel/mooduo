"""Bug #223: o relógio do PDV ("Cannot set properties of null (setting 'textContent')") continuava rodando depois de
sair do caixa pela navegação sem recarregar. A tela com script próprio de tempo real (PDV, restaurante) sai por
carregamento normal.

SM-32: telas comuns com script simples (lista com pagamento.js, JSON de dados, script inline) agora também trocam só o
conteúdo; links de login, download, PDV e páginas públicas continuam pelo navegador."""

from __future__ import annotations

import json
import pathlib
import shutil
import subprocess

import pytest

SPA = pathlib.Path(__file__).resolve().parents[1] / "mooduo" / "web" / "static" / "spa.js"

# DOM mínimo: só o que o spa.js usa ao carregar e ao tratar um clique num link interno.
HARNESS = r"""
const fs = require('fs');
const [src, tipo, destino] = [process.argv[2], process.argv[3], process.argv[4] || 'http://loja.test/'];
const ouvintes = [];
class EventTarget { addEventListener(t, f) { ouvintes.push([this, t, f]); } removeEventListener() {} }
globalThis.EventTarget = EventTarget;
const window = new EventTarget();
const SCRIPTS = {
  nenhum: [],
  pdv: [{ src: 'http://loja.test/static/pdv_offline.js', getAttribute: () => null }],
  restaurante: [{ src: 'http://loja.test/static/restaurante_kds.js?v=20', getAttribute: () => null }],
  inline: [{ src: '', getAttribute: () => null }],
  pagamento: [{ src: 'http://loja.test/static/pagamento.js?v=1', getAttribute: () => null }],
  json: [{ src: '', getAttribute: (n) => n === 'type' ? 'application/json' : null }],
};
const scripts = SCRIPTS[tipo];
globalThis.HTMLFormElement = function () {}; HTMLFormElement.prototype.submit = function () {};
const document = new EventTarget();
document.body = { classList: { contains: (c) => c === 'o-webclient' }, querySelectorAll: () => scripts };
document.head = { querySelectorAll: () => [] };
document.querySelector = () => null;
document.querySelectorAll = () => [];
const location = { href: 'http://loja.test/pdv/caixa/1', origin: 'http://loja.test', pathname: '/pdv/caixa/1', search: '' };
let buscou = false;
Object.assign(window, { FormData: function () {}, fetch: () => { buscou = true; return new Promise(() => {}); }, DOMParser: function () {},
  setInterval: () => 1, scrollY: 0, matchMedia: () => ({ matches: false }) });
const history = { pushState() {}, replaceState() {}, state: null };
window.history = history;
globalThis.window = window; globalThis.document = document; globalThis.location = location; globalThis.history = history;
globalThis.fetch = window.fetch; globalThis.DOMParser = window.DOMParser; globalThis.FormData = window.FormData;
new Function(fs.readFileSync(src, 'utf8'))();
const clique = ouvintes.find(([alvo, tipo]) => alvo === window && tipo === 'click')[2];
const a = { href: destino, target: '', hasAttribute: () => false, dataset: {} };
clique({ defaultPrevented: false, button: 0, target: { closest: () => a }, preventDefault() {} });
console.log(JSON.stringify({ href: location.href, buscou }));
process.exit(0);   // o indicador "Carregando…" usaria o DOM de verdade
"""


def _rodar(tmp_path, tipo: str, destino: str = "http://loja.test/") -> dict:
    node = shutil.which("node")
    if not node:
        pytest.skip("node não instalado")
    h = tmp_path / "harness.js"
    h.write_text(HARNESS, encoding="utf-8")
    out = subprocess.run([node, str(h), str(SPA), tipo, destino], capture_output=True, text=True,
                         timeout=30, check=True).stdout
    return json.loads(out.strip().splitlines()[-1])


def test_sair_de_tela_com_script_proprio_recarrega_a_pagina(tmp_path):
    for tipo in ("pdv", "restaurante"):
        r = _rodar(tmp_path, tipo)
        assert r == {"href": "http://loja.test/", "buscou": False}, tipo   # carregamento normal: os timers morrem


@pytest.mark.parametrize("tipo", ["nenhum", "inline", "pagamento", "json"])
def test_tela_comum_continua_trocando_so_o_conteudo(tmp_path, tipo):
    r = _rodar(tmp_path, tipo)
    assert r == {"href": "http://loja.test/pdv/caixa/1", "buscou": True}


@pytest.mark.parametrize("destino", ["http://loja.test/login", "http://loja.test/logout", "http://loja.test/pdv",
                                     "http://loja.test/t/abc", "http://loja.test/vendas/3/pdf",
                                     "http://loja.test/static/x.css", "https://externo.test/"])
def test_login_download_pdv_e_externo_ficam_com_o_navegador(tmp_path, destino):
    r = _rodar(tmp_path, "nenhum", destino)
    assert r["buscou"] is False                                         # o clique não é interceptado
