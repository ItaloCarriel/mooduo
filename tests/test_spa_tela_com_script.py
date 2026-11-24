"""Bug #223: o relógio do PDV ("Cannot set properties of null (setting 'textContent')") continuava rodando depois de
sair do caixa pela navegação sem recarregar. A tela com script próprio agora sai por carregamento normal."""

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
const [src, temScript] = [process.argv[2], process.argv[3] === '1'];
const ouvintes = [];
class EventTarget { addEventListener(t, f) { ouvintes.push([this, t, f]); } removeEventListener() {} }
globalThis.EventTarget = EventTarget;
const window = new EventTarget();
const scripts = temScript ? [{ src: '' }] : [];
const document = new EventTarget();
document.body = { classList: { contains: (c) => c === 'o-webclient' }, querySelectorAll: () => scripts };
document.head = { querySelectorAll: () => [] };
document.querySelector = () => null;
document.querySelectorAll = () => [];
const location = { href: 'http://loja.test/pdv/caixa/1', origin: 'http://loja.test', pathname: '/pdv/caixa/1', search: '' };
let buscou = false;
Object.assign(window, { fetch: () => { buscou = true; return new Promise(() => {}); }, DOMParser: function () {},
  setInterval: () => 1, scrollY: 0, matchMedia: () => ({ matches: false }) });
const history = { pushState() {}, replaceState() {}, state: null };
window.history = history;
globalThis.window = window; globalThis.document = document; globalThis.location = location; globalThis.history = history;
globalThis.fetch = window.fetch; globalThis.DOMParser = window.DOMParser;
new Function(fs.readFileSync(src, 'utf8'))();
const clique = ouvintes.find(([alvo, tipo]) => alvo === window && tipo === 'click')[2];
const a = { href: 'http://loja.test/', target: '', hasAttribute: () => false, dataset: {} };
clique({ defaultPrevented: false, button: 0, target: { closest: () => a }, preventDefault() {} });
console.log(JSON.stringify({ href: location.href, buscou }));
process.exit(0);   // o indicador "Carregando…" usaria o DOM de verdade
"""


def _rodar(tmp_path, tem_script: bool) -> dict:
    node = shutil.which("node")
    if not node:
        pytest.skip("node não instalado")
    h = tmp_path / "harness.js"
    h.write_text(HARNESS, encoding="utf-8")
    out = subprocess.run([node, str(h), str(SPA), "1" if tem_script else "0"], capture_output=True, text=True,
                         timeout=30, check=True).stdout
    return json.loads(out.strip().splitlines()[-1])


def test_sair_de_tela_com_script_proprio_recarrega_a_pagina(tmp_path):
    r = _rodar(tmp_path, tem_script=True)
    assert r == {"href": "http://loja.test/", "buscou": False}      # carregamento normal: os timers do PDV morrem


def test_tela_comum_continua_trocando_so_o_conteudo(tmp_path):
    r = _rodar(tmp_path, tem_script=False)
    assert r == {"href": "http://loja.test/pdv/caixa/1", "buscou": True}
