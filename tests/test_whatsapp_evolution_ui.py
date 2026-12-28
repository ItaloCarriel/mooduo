"""Testes sintéticos do QR/poll, sem rede, QR real, token ou disparo."""
import ast
import base64
import binascii
import contextlib
import json
from pathlib import Path
import re
from types import SimpleNamespace as NS

import jinja2

ROOT = Path(__file__).resolve().parents[1]


class Erro(Exception):
    pass


class Response:
    def __init__(self, payload=None, status_code=200, headers=None):
        self.payload, self.status_code, self.headers = payload, status_code, headers


def mod():
    file = ROOT / "mooduo/addons/mooduo_whatsapp/evolution_web.py"
    tree = ast.parse(file.read_text())
    names = {"_estado", "_qr_png", "evolution_status", "evolution_conectar"}
    nodes = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in names]
    for n in nodes:
        n.decorator_list = []
    dados = dict(url="https://exemplo.invalid", instancia="loja", chave="segredo-teste", numero="", provedor="evolution")
    env = NS(company_id="A")
    ctx = {"user": {"is_admin": True}}
    scope = dict(EA=NS(estado=lambda *_: "connecting", conectar=lambda *_: {}),
                 _web=lambda: (lambda _: contextlib.nullcontext(env), lambda _: ctx, None, None),
                 _dados=lambda _: dados.copy(), _chat_disponivel=lambda _: True,
                 _admin=lambda *_: None, _pagina=lambda *a, **kw: kw,
                 WhatsAppErro=Erro, Request=object, JSONResponse=Response, RedirectResponse=Response,
                 re=re, base64=base64, binascii=binascii)
    exec(compile(ast.Module(body=nodes, type_ignores=[]), str(file), "exec"), scope)
    return scope, dados, ctx


def test_qr_so_png_limitado():
    m, _, _ = mod()
    png = base64.b64encode(b"\x89PNG\r\n\x1a\n" + bytes(16)).decode()
    assert m["_qr_png"](png) == "data:image/png;base64," + png
    for item in ["data:image/svg+xml;base64,AAAA", "data:text/html;base64,AAAA", "not_base64!", "A" * 1_400_004]:
        assert m["_qr_png"](item) is None


def test_sem_qr_nao_inventa_conexao():
    m, _, _ = mod()
    r = m["evolution_conectar"](None)
    assert r["estado"] == "connecting" and "erro" in r
    m["EA"].estado = lambda *_: "open"
    r = m["evolution_conectar"](None)
    assert r.status_code == 303 and r.payload == "/chat"


def test_status_exige_admin_empresa_instancia_e_provedor_exatos():
    m, dados, ctx = mod()
    chamadas = []
    m["EA"].estado = lambda *_: chamadas.append(True) or "open"
    handler = m["evolution_status"]
    assert handler(None, "B", "loja").status_code == 409
    assert handler(None, "A", "outra").status_code == 409
    ctx["user"]["is_admin"] = False
    assert handler(None, "A", "loja").status_code == 403
    ctx["user"]["is_admin"] = True
    dados["provedor"] = "meta"
    assert handler(None, "A", "loja").status_code == 409
    assert not chamadas
    dados["provedor"] = "evolution"
    r = handler(None, "A", "loja")
    assert r.status_code == 200 and r.payload == {"estado": "open", "chat": True}
    assert "no-store" in r.headers["Cache-Control"]
    assert "segredo-teste" not in json.dumps(r.payload)


def test_template_compacto_sem_flag_e_qr_so_ao_parear():
    template = (ROOT / "mooduo/web/templates/whatsapp_evolution.html").read_text()
    env = jinja2.Environment(loader=jinja2.DictLoader({
        "wa": template, "base.html": "{% block head_extra %}{% endblock %}{% block content %}{% endblock %}"
    }), autoescape=True)
    ui = NS(breadcrumbs=lambda _: "", icon=lambda _: "")
    ctx = NS(active_company="Empresa de teste")
    data = dict(ui=ui, ctx=ctx, version="1", csrf_campo=lambda: "", empresa="A",
                instancia="loja", pronta=True, central=False, chat_disponivel=True,
                url="https://exemplo.invalid", numero="", erro=None, pareamento=None)
    out = env.get_template("wa").render(**data, estado="connecting", qr="data:image/png;base64,ILUSTRATIVO")
    assert "data-evolution-pairing" in out and "Aguardando conexão" in out
    assert "Envio real" not in out and "o-alert-warning" not in out
    out = env.get_template("wa").render(**data, estado="open", qr=None)
    assert 'href="/chat"' in out and "WhatsApp conectado" in out
    assert "data-evolution-pairing" not in out and "o-evolution-qr" not in out


def test_poll_so_redireciona_quando_servidor_confirma(tmp_path):
    import shutil
    import subprocess

    import pytest

    node = shutil.which("node")
    if not node:
        pytest.skip("Node indisponível")
    source = ROOT / "mooduo/web/static/whatsapp-evolution.js"
    harness = r"""
const fs = require('fs');
const assert = require('node:assert/strict');
let tick, calls = 0, destination = null, removed = false, current = 'connecting';
const state = {textContent:'Aguardando',classList:{add(){}}}, instructions={textContent:''};
const panel={isConnected:true,dataset:{company:'A',instance:'loja'},
 querySelector:s=>s==='[data-evolution-state]'?state:instructions,
 querySelectorAll:()=>[{remove(){removed=true}}]};
const document={hidden:false,querySelector:()=>panel};
const window={location:{replace: path=>{destination=path}}};
const setInterval=f=>{tick=f;return 1},clearInterval=()=>{};
const fetch=async (url,options)=>{
 assert.match(url,/empresa=A&instancia=loja/);
 assert.equal(options.credentials,'same-origin');
 calls++;
 return {status:200,ok:true,redirected:false,json:async()=>({estado:current,chat:true})};
};
new Function('document','window','setInterval','clearInterval','fetch',fs.readFileSync(process.argv[2],'utf8'))
 (document,window,setInterval,clearInterval,fetch);
(async()=>{
 await new Promise(setImmediate);
 assert.equal(calls,1);assert.equal(destination,null);assert.equal(removed,false);
 current='open'; await tick();
 assert.equal(destination,'/chat');assert.equal(removed,true);
 assert.equal(state.textContent,'WhatsApp conectado');
 await tick();assert.equal(calls,2);
})().catch(e=>{console.error(e);process.exitCode=1;});
"""
    runner = tmp_path / "poll.js"
    runner.write_text(harness)
    subprocess.run([node, str(runner), str(source)], check=True, capture_output=True, timeout=10)
