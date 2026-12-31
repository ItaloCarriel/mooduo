"""Layout do mensageiro: preservar as operações existentes, sem acionar o envio."""
import shutil
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest
from jinja2 import Environment

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "mooduo/web/static"


def test_template_preserva_acoes_e_navegacao():
    template = (ROOT / "mooduo/web/templates/chat.html").read_text(encoding="utf-8")
    Environment().parse(template)
    for marker in ('aria-label="Nova mensagem"', 'data-ch-lista-busca', 'data-ch-filtro="nao-lidas"',
                   'data-ch-filtro="canais"', 'action="/chat/direto"', 'href="/chat/novo"',
                   'href="/chat?favoritas=1"', 'href="/chat?arquivados=1"', 'data-ch-composer',
                   'data-ch-arquivos', 'data-ch-audio', 'data-ch-gravar', 'data-ch-emoji',
                   'aria-describedby="ch-ajuda-compor"', 'ch-voltar'):
        assert marker in template
    assert template.count('id="ch-direto-pessoa"') == 1


@pytest.mark.parametrize("tema", ["light", "dark"])
def test_papel_de_parede_local_e_passivo(tema):
    name = f"chat-wallpaper-{tema}.svg"
    xml = ET.fromstring((STATIC / name).read_text())
    assert xml.get("viewBox") == "0 0 528 528"
    for element in xml.iter():
        assert element.tag.rsplit("}", 1)[-1] in {"svg", "g", "path"}
        assert all("href" not in key and not key.startswith("on") for key in element.attrib)
    for css in ("chat.css", "chat_janelas.css"):
        assert f'/static/{name}' in (STATIC / css).read_text()


@pytest.mark.skipif(not shutil.which("node"), reason="sem Node no ambiente")
def test_filtros_locais_do_js():
    # Carrega a função de filtros real, com elementos sintéticos, sem browser nem rede.
    source = (STATIC / "chat.js").read_text()
    trecho = source.split("// A busca e os filtros locais operam", 1)[1]
    trecho = trecho[trecho.index("(function"):]
    js = r"""
const assert = require("node:assert/strict");
const elem = (extras={}) => Object.assign({hidden:false, handlers:{}, addEventListener(n,f){this.handlers[n]=f;},
 setAttribute(k,v){this[k]=v}},extras);
const input=elem({value:""}), vazio=elem();
const buttons=["tudo","nao-lidas","canais"].map(chFiltro=>elem({dataset:{chFiltro}}));
const filtros=elem({hidden:true,querySelectorAll:()=>buttons});
const row=(nome,previa,unread)=>{const c={querySelector(s){
  if(s===".ch-nome")return {textContent:nome};
  if(s===".ch-previa")return {textContent:previa};
  if(s===".ch-nao-lidas")return unread?{}:null;
}};return elem({querySelector:()=>c});};
const ana=row("Ána Exemplo","Pedido",true), bruno=row("Bruno Exemplo","Orçamento",false), canal=row("Comercial","Tarefas",false);
const grupos=[
 elem({dataset:{chGrupo:"diretos"},children:[ana,bruno],previousElementSibling:elem({tagName:"H2"})}),
 elem({dataset:{chGrupo:"canais"},children:[canal],previousElementSibling:elem({tagName:"H2"})})
];
global.document={querySelector:s=>({"[data-ch-lista-busca]":input,"[data-ch-lista-filtros]":filtros,
 "[data-ch-lista-vazia]":vazio}[s]),querySelectorAll:()=>grupos};
""" + trecho + r"""
assert.equal(filtros.hidden,false); assert.equal(ana.hidden,false); assert.equal(canal.hidden,false);
buttons[1].handlers.click(); assert.equal(ana.hidden,false); assert.equal(bruno.hidden,true);
assert.equal(canal.hidden,true); assert.equal(buttons[1]["aria-pressed"],"true");
buttons[2].handlers.click(); assert.equal(ana.hidden,true); assert.equal(canal.hidden,false);
buttons[0].handlers.click(); input.value="ana"; input.handlers.input();
assert.equal(ana.hidden,false); assert.equal(bruno.hidden,true);
input.value="orçamento"; input.handlers.input(); assert.equal(bruno.hidden,false);
input.value="não existe"; input.handlers.input(); assert.equal(vazio.hidden,false);
input.value=""; input.handlers.input(); assert.equal(vazio.hidden,true);assert.equal(canal.hidden,false);
"""
    result = subprocess.run(["node", "-e", js], capture_output=True, text=True, timeout=15, check=False)
    assert result.returncode == 0, result.stderr


def test_identidade_mooduo_tokens_e_status_evolution():
    css = (STATIC / "chat.css").read_text().lower()
    for token in ("#0b6e4f", "#08563d", "#00a884", "#d7f5e8", "#f1f5f9",
                  "#475569", "#d9fdd3", "#efeae2", "#0f172a", "#e2e8f0",
                  "#0f1a17", "#1b2924", "#17a673", "#2dd4bf", "#064e3b",
                  "#e6edea", "#8fa39c", "#263a33"):
        assert token in css
    assert "#25d366" not in css
    template = (ROOT / "mooduo/web/templates/chat.html").read_text()
    js = (STATIC / "chat_evolution.js").read_text()
    assert 'name="consentimento" value=""' in template
    assert 'id="evo-consent-dialog"' in template
    assert 'id="evo-consent-confirm" type="checkbox" autocomplete="off"' in template
    assert 'aria-describedby="evo-consent-description"' in template
    assert "wa.quando|dt" in template
    assert "row.quando" in js
    assert "entrega ainda não confirmada" in template and js
    assert "ch-avatar-pessoa" in template and js
    assert "ch-agrupada" in template and js
    assert "ch-evo-aceito" in template and js
    assert "data-evo-emoji" in template and js
    assert '"online"' not in js
    # Actual receipt rendering is now allowed only from the authenticated ledger.
    assert '["entregue", "lida"].includes(row.recibo)' in js
    assert "receiptState(row)" in js


def test_evolution_template_renderizado_com_dados_sinteticos():
    from datetime import datetime
    from types import SimpleNamespace
    from zoneinfo import ZoneInfo

    from jinja2 import DictLoader, FileSystemLoader, ChoiceLoader

    env = Environment(loader=ChoiceLoader([
        DictLoader({"base.html": "{% block content %}{% endblock %}"}),
        FileSystemLoader(str(ROOT / "mooduo/web/templates")),
    ]), autoescape=True)
    from mooduo.web.csrf import instalar_jinja

    instalar_jinja(env)
    env.filters["dt"] = lambda v: datetime.fromisoformat(v).astimezone(
        ZoneInfo("America/Manaus")).strftime("%d/%m/%Y %H:%M") if v else ""
    env.filters["initials"] = lambda v: "".join(w[:1].upper() for w in v.split()[:2])
    fake_id = "00000000-0000-0000-0000-000000000001"
    fake = dict(id=fake_id, nome="", numero="+5500000000000", foto="", previa="Exemplo",
                quando="2026-12-29T12:00:00+00:00")
    messages = [
        dict(id="00000000-0000-0000-0000-000000000002", direcao="saida", corpo="Exemplo A",
             quando=fake["quando"], estado="aceito", midia=None, conferencia=False),
        dict(id="00000000-0000-0000-0000-000000000003", direcao="saida", corpo="Exemplo B",
             quando="2026-12-29T12:01:00+00:00", estado="incerto", midia=None, conferencia=False),
    ]
    ficha = dict(fake, consentido=False, bloqueado=True, bloqueio="Envio sem confirmação.", mensagens=messages)
    context = dict(
        portal=False, modo="evolution", atual=None, arquivados=None, evo={"vinculada": True, "conversas": [fake]},
        evo_ficha=ficha, evo_chave="synthetic", request=SimpleNamespace(url=SimpleNamespace(path="/chat/evolution"),
            scope={"session": {"csrf": "synthetic-csrf-token"}}),
        ui=SimpleNamespace(icon=lambda *_: ""), hoje="29/12/2026", ontem="28/12/2026",
        q="", pessoas_dm=[], equipe=[], canais=[], diretos=[], outros=[], whatsapp=[],
    )
    template = env.get_template("chat.html")
    html = template.render(**context)
    assert 'name="csrf_token" value="synthetic-csrf-token"' in html
    assert 'name="evo_csrf" value="synthetic-csrf-token"' in html
    assert 'ch-avatar-pessoa' in html
    assert 'title="29/12/2026 08:00">08:00' in html
    assert "ch-meu ch-agrupada" in html
    assert "Aceita pelo provedor, entrega ainda não confirmada" in html
    assert 'name="consentimento" value=""' in html
    assert 'id="evo-consent-dialog"' in html
    assert 'id="evo-consent-submit" disabled' in html
    assert 'Autorização do destinatário confirmada' not in html
    assert "Envio sem confirmação." in html
    assert 'title="Enviar" disabled' in html
    assert 'id="evo-perfil"><h1>+5500000000000</h1><p>WhatsApp</p>' in html
    assert 'id="evo-destino" hidden' in html
    named = dict(ficha, nome="Cliente com dois telefones", numero="+14155550102")
    named_html = template.render(**dict(context, evo_ficha=named))
    assert '<h1 title="+14155550102">Cliente com dois telefones</h1><p>WhatsApp</p>' in named_html
    assert 'id="evo-destino">' in named_html
    assert 'aria-label="Número do WhatsApp: +14155550102"' in named_html
    assert 'id="evo-destino-numero">+14155550102</span>' in named_html
    assert '+14155550102 · WhatsApp' not in named_html
    live = dict(named, favorita=True, nao_lidas=3, vistos_token="synthetic-view-token",
                mensagens=[dict(messages[0], recibo="lida"), dict(messages[1], recibo="lida")])
    live_list = dict(fake, favorita=True, nao_lidas=3, previa_direcao="saida", previa_estado="aceito",
                     previa_recibo="entregue", previa_midia="audio")
    real_html = template.render(**dict(context, evo_ficha=live,
        evo={"vinculada": True, "estado_local_ativo": True, "conversas": [live_list]}))
    assert 'data-ch-favorita="1"' in real_html and '>3</span>' in real_html
    assert 'data-evo-vistos-token="synthetic-view-token"' in real_html
    assert 'ch-evo-recibo ch-evo-lida' in real_html
    assert 'ch-evo-recibo ch-evo-entregue' in real_html
    assert 'ch-evo-tipo-audio' in real_html
    assert real_html.count('data-evo-recibo="lida"') == 1  # never show a receipt for an uncertain attempt
    assert "Sem confirmação" in real_html


@pytest.mark.skipif(not shutil.which("node"), reason="sem Node no ambiente")
def test_emoji_nativo_no_cursor_respeita_bloqueio_e_maxlength():
    source = (STATIC / "chat.js").read_text()
    snippet = source.split("// Emoji no campo de envio:", 1)[1].split("// Copiar o texto", 1)[0]
    snippet = snippet[snippet.index("(function"):]
    script = r"""
const assert=require("node:assert/strict");
const input={value:"Olá mundo",selectionStart:4,selectionEnd:9,disabled:false,maxLength:10,
  focus(){this.focused=true},dispatchEvent(e){this.event=e.type}};
const panel={removeAttribute(a){this.closed=a}};
const button={getAttribute(){return "😀"},closest(){return panel},
  addEventListener(n,f){this.click=f}};
global.document={querySelector:()=>input,querySelectorAll:()=>[button]};
global.Event=class {constructor(type){this.type=type}};
""" + snippet + r"""
button.click();
assert.equal(input.value,"Olá 😀");assert.equal(input.event,"input");assert.equal(input.focused,true);
assert.equal(input.selectionStart,6);assert.equal(input.selectionEnd,6);assert.equal(panel.closed,"open");
input.disabled=true;button.click();assert.equal(input.value,"Olá 😀");
input.disabled=false;input.value="1234567890";input.selectionStart=input.selectionEnd=10;
button.click();assert.equal(input.value,"1234567890");
"""
    result = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=15, check=False)
    assert result.returncode == 0, result.stderr


@pytest.mark.skipif(not shutil.which("node"), reason="sem Node no ambiente")
def test_destino_exato_atualizado_e_limpo_no_poll():
    source = (STATIC / "chat_evolution.js").read_text()
    snippet = source[source.index("  function redrawProfile"):source.index("  function redrawList")]
    script = r"""
const assert=require("node:assert/strict");
const heading={textContent:"",title:""}, channel={textContent:""}, numero={textContent:""};
const summary={setAttribute(k,v){this[k]=v}};
const perfil={querySelector:s=>s==="h1"?heading:channel,replaceChildren(){this.cleared=true}};
const perfilAvatar={replaceChildren(){this.cleared=true}};
const destino={hidden:false,open:true,querySelector:()=>summary},destinoNumero=numero;
const avatarNode=()=>({});let profileKey="";const selected="c1";
""" + snippet + r"""
redrawProfile({id:"c1",nome:"Cliente",numero:"+14155550102",foto:""});
assert.equal(heading.textContent,"Cliente");assert.equal(heading.title,"+14155550102");
assert.equal(numero.textContent,"+14155550102");assert.equal(destino.hidden,false);
assert.equal(summary["aria-label"],"Número do WhatsApp: +14155550102");
redrawProfile({id:"outra-conversa",nome:"Outro",numero:"+14155550199"});
assert.equal(numero.textContent,"+14155550102");
redrawProfile({id:"c1",nome:"",numero:"+14155550102",foto:""});
assert.equal(heading.textContent,"+14155550102");assert.equal(heading.title,"");assert.equal(destino.hidden,true);
redrawProfile({id:"c1",nome:"Cliente",numero:"+14155550102",foto:""});
clearProfile();assert.equal(numero.textContent,"");assert.equal(destino.hidden,true);
assert.equal(destino.open,false);assert.equal(summary["aria-label"],"Número do WhatsApp");
"""
    result = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=15, check=False)
    assert result.returncode == 0, result.stderr


@pytest.mark.skipif(not shutil.which("node"), reason="sem Node no ambiente")
def test_receipts_whitelisted_monotonic_data_no_fake_and_keep_media_node():
    source = (STATIC / "chat_evolution.js").read_text()
    snippet = source[source.index("  function receiptState"):source.index("  function messageNode")]
    script = r"""
const assert=require("node:assert/strict");
const elem=(tag,cls,text)=>({tag,cls,text,attrs:{},setAttribute(k,v){this.attrs[k]=v}});
""" + snippet + r"""
const base={direcao:"saida",estado:"aceito",recibo:""};
const accepted=makeStatus(base);assert.ok(accepted.cls.includes("ch-evo-aceito"));assert.ok(!accepted.cls.includes("ch-evo-recibo"));
assert.equal(accepted.attrs["aria-label"],"Aceita pelo provedor, entrega ainda não confirmada");
const delivered=makeStatus({...base,recibo:"entregue"});assert.equal(delivered.attrs["aria-label"],"Entregue");
const read=makeStatus({...base,recibo:"lida"});assert.equal(read.attrs["aria-label"],"Lida");
assert.equal(makeStatus({...base,estado:"",recibo:"lida"}).attrs["aria-label"],"Lida");
for(const estado of ["incerto","recusado","nao_enviado","resolvido_manual"]){
  const real=makeStatus({...base,estado,recibo:"lida"});assert.ok(!real.cls.includes("ch-evo-recibo"));
}
assert.equal(makeStatus({...base,direcao:"entrada",estado:"",recibo:"lida"}),null);
assert.equal(receiptState({...base,recibo:"unknown"}),"");
const player={same:true};
const meta={status:accepted,querySelector(){return this.status},append(v){this.status=v}};
accepted.replaceWith=v=>{meta.status=v};
const bubble={dataset:{evoRecibo:""},player,querySelector:s=>meta};
updateReceipt(bubble,{...base,recibo:"entregue"});
assert.equal(meta.status.attrs["aria-label"],"Entregue");assert.equal(bubble.player,player);
meta.status.replaceWith=v=>{meta.status=v};
updateReceipt(bubble,{...base,recibo:"lida"});
assert.equal(meta.status.attrs["aria-label"],"Lida");assert.equal(bubble.player,player);
"""
    result = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=15, check=False)
    assert result.returncode == 0, result.stderr


def test_hover_na_lista_nao_sublinha_linhas_nem_remove_foco():
    import re

    css = (STATIC / "chat.css").read_text()
    match = re.search(r"(?m)^\.ch-conversa:hover\s*\{([^}]*)\}", css)
    assert match and re.search(r"text-decoration:\s*none\s*;", match.group(1))
    # Preserve o indicador de foco dos controles de navegação.
    assert ".ch-grade-app :is(button, a, summary):focus-visible { outline: 2px solid" in css
    assert "a:hover { text-decoration: underline; }" in (STATIC / "mooduo.css").read_text()
