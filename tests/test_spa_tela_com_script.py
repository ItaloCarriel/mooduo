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
const [src, tipo, destino, acao, spa] = [process.argv[2], process.argv[3], process.argv[4] || 'http://loja.test/', process.argv[5], process.argv[6]];
const falhaPost = process.argv[7] === 'falha-post';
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
globalThis.HTMLFormElement = function () {}; let postsNativos = 0; HTMLFormElement.prototype.submit = function () { postsNativos++; };
const document = new EventTarget();
document.body = { classList: { contains: (c) => c === 'o-webclient' }, querySelectorAll: () => scripts };
document.head = { querySelectorAll: () => [] };
document.querySelector = () => null;
document.createElement = () => ({ classList: {add(){}, remove(){}}, setAttribute(){}});
document.querySelectorAll = () => [];
const location = { href: 'http://loja.test/pdv/caixa/1', origin: 'http://loja.test', pathname: '/pdv/caixa/1', search: '' };
let buscou = false, interceptou = false, alertas = [];
Object.assign(window, { FormData: function () { this.forEach = () => {}; }, alert: (msg) => alertas.push(msg), fetch: () => { buscou = true; return falhaPost ? Promise.reject(new Error('resposta perdida')) : new Promise(() => {}); }, DOMParser: function () {},
  setInterval: () => 1, scrollY: 0, matchMedia: () => ({ matches: false }) });
const history = { pushState() {}, replaceState() {}, state: null };
window.history = history;
globalThis.window = window; globalThis.document = document; globalThis.location = location; globalThis.history = history;
globalThis.fetch = window.fetch; globalThis.DOMParser = window.DOMParser; globalThis.FormData = window.FormData;
new Function(fs.readFileSync(src, 'utf8'))();
const clique = ouvintes.find(([alvo, tipo]) => alvo === window && tipo === 'click')[2];
const dataset = spa ? { spa } : {};
if (acao === 'submit') {
  const submit = ouvintes.find(([alvo, tipo]) => alvo === window && tipo === 'submit')[2];
  const form = { tagName: 'FORM', dataset, getAttribute: (n) => ({ method: 'post', action: destino })[n] || null };
  submit({ defaultPrevented: false, target: form, preventDefault() { interceptou = true; } });
} else {
  const a = { href: destino, target: '', hasAttribute: () => false, dataset };
  clique({ defaultPrevented: false, button: 0, target: { closest: () => a }, preventDefault() { interceptou = true; } });
}
const imprimir = () => {
  console.log(JSON.stringify({ href: location.href, buscou, ...(acao && { interceptou }),
    ...(falhaPost && { postsNativos, alertas, leaving: window.__mooduoLeaving }) }));
  process.exit(0);
};
if (falhaPost) setTimeout(imprimir, 25); else imprimir();   // o indicador "Carregando…" usaria o DOM de verdade
"""


def _rodar(tmp_path, tipo: str, destino: str = "http://loja.test/", acao: str = "", spa: str = "", falha: str = "") -> dict:
    node = shutil.which("node")
    if not node:
        pytest.skip("node não instalado")
    h = tmp_path / "harness.js"
    h.write_text(HARNESS, encoding="utf-8")
    out = subprocess.run([node, str(h), str(SPA), tipo, destino, acao, spa, falha], capture_output=True, text=True,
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


@pytest.mark.parametrize(("arquivo", "seletor", "acao", "destino"), [
    ("mcp_oauth_login.html", "Continuar</a>", "click", "/mcp/oauth/authorize?state=sintetico"),
    ("mcp_oauth_consentimento.html", 'id="mcp-consent"', "submit", "/mcp/oauth/consent"),
])
def test_oauth_mcp_nao_intercepta_navegacao_do_browser(tmp_path, arquivo, seletor, acao, destino):
    """O consentimento é de uso único e redireciona para outro domínio; fetch pode falhar por CORS
    após o servidor consumir a autorização e o fallback não deve repetir o POST."""
    import re

    template = (SPA.parent.parent / "templates" / arquivo).read_text(encoding="utf-8")
    tag = next(t for t in re.findall(r"<(?:a|form)\b[^>]*>(?:Continuar</a>)?", template) if seletor in t)
    atributo = re.search(r'data-spa="([^"]+)"', tag)
    r = _rodar(tmp_path, "nenhum", "http://loja.test" + destino, acao, atributo[1] if atributo else "")
    assert not r["buscou"]
    assert not r["interceptou"]


def test_post_com_resposta_perdida_nao_reenvia_automaticamente(tmp_path):
    # O POST pode ter sido confirmado no banco antes de a resposta se perder.
    # Nem erro de fetch nem redirect interrompido autorizam uma segunda gravação.
    r = _rodar(tmp_path, "nenhum", "http://loja.test/catalogo/promocoes/1/liberar",
               "submit", falha="falha-post")
    assert r["buscou"] and r["interceptou"]
    assert r["postsNativos"] == 0
    assert r["leaving"]
    assert r["href"] == "http://loja.test/pdv/caixa/1"
    assert len(r["alertas"]) == 1 and "confira antes de repetir" in r["alertas"][0]
