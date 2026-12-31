"""Synthetic DOM regression of the approved cancellation interface; no real send or browser session."""
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SOURCE = (ROOT / "mooduo/web/static/chat_evolution.js").read_text()
TEMPLATE = (ROOT / "mooduo/web/templates/chat.html").read_text()


@pytest.mark.skipif(not shutil.which("node"), reason="Node indisponível")
def test_poll_renderer_eligible_and_blocked_actions_preserves_receipts():
    snippet = SOURCE[SOURCE.index("  function messageSignature"):SOURCE.index("  function warning")]
    script = r'''
const assert=require("node:assert/strict");
class E {
 constructor(tag,cls,txt){this.tag=tag;this.className=cls;this.textContent=txt;this.dataset={};this.children=[];this.attrs={};}
 append(...nodes){this.children.push(...nodes);}
 setAttribute(k,v){this.attrs[k]=v;}
}
const elem=(...args)=>new E(...args), selected="11111111-1111-1111-1111-111111111111";
''' + snippet + r'''
const id="22222222-2222-2222-2222-222222222222";
const base={id,direcao:"saida",estado:"incerto",corpo:"<sintético>",quando:"2026-12-29T12:00:00Z"};
const flat=n=>[n,...n.children.flatMap(flat)];
const render=row=>flat(messageNode(row,messageSignature(row)));
const pre=render({...base,cancelamento:"antes_disparo"});
assert.ok(pre.some(n=>n.dataset.evoCancel===id&&n.dataset.evoCancelModo==="antes_disparo"&&n.textContent==="Cancelar tentativa"));
assert.ok(pre.some(n=>n.textContent==="Aguardando disparo"));
const post=render({...base,cancelamento:"encerrado_sem_confirmacao",conferencia:true});
assert.ok(post.some(n=>n.dataset.evoReview===id));
assert.ok(post.some(n=>n.dataset.evoCancel===id&&n.textContent==="Encerrar sem confirmação"));
const legacy=render({...base,cancelamento:"sem_prova"});
assert.ok(legacy.some(n=>n.attrs["aria-disabled"]==="true"));
assert.ok(legacy.some(n=>n.attrs.role==="tooltip"));
assert.ok(!legacy.some(n=>n.dataset.evoCancel||n.dataset.evoReview));
assert.ok(!render({...base,cancelamento:""}).some(n=>n.dataset.evoCancel));
assert.ok(!render({...base,direcao:"entrada",cancelamento:"antes_disparo"}).some(n=>n.dataset.evoCancel));
const resolved=render({...base,estado:"resolvido_manual",resolucao_motivo:"encerrado_sem_confirmacao",recibo:"lida"});
assert.ok(resolved.some(n=>n.textContent==="Encerrada sem confirmação"));
assert.ok(!resolved.some(n=>n.attrs["aria-label"]==="Lida"||n.dataset.evoCancel));
const accepted=render({...base,estado:"aceito",recibo:"lida"});
assert.ok(accepted.some(n=>n.attrs["aria-label"]==="Lida"));
assert.notEqual(messageSignature(base),messageSignature({...base,cancelamento:"antes_disparo"}));
console.log("PASS");
'''
    result = subprocess.run(["node"], input=script, capture_output=True, text=True, check=True)
    assert "PASS" in result.stdout


@pytest.mark.skipif(not shutil.which("node"), reason="Node indisponível")
def test_modal_click_confirmation_no_send_and_tamper_guard():
    snippet = SOURCE[SOURCE.index("  function closeCancellation"):SOURCE.index("  function messageSignature")]
    script = r'''
const assert=require("node:assert/strict");
class E {
 constructor(){this.dataset={};this.attrs={};this.listeners={};this.checked=false;this.disabled=true;this.open=false;this.isConnected=true;}
 addEventListener(k,v){this.listeners[k]=v;}
 setAttribute(k,v){this.attrs[k]=v;}
 getAttribute(k){return this.attrs[k]}
 removeAttribute(k){delete this[k]}
 focus(){this.focused=true}
 contains(){return true}
 showModal(){this.open=true}
 close(){this.open=false;this.listeners.close()}
 querySelector(){return help}
 querySelectorAll(){return []}
}
const selected="11111111-1111-1111-1111-111111111111", id="22222222-2222-2222-2222-222222222222";
const cancelDialog=new E(),cancelForm=new E(),cancelConfirm=new E(),cancelSubmit=new E(),messages=new E(),help=new E(),summary=new E();
cancelForm.elements={chave:{value:""},modo:{value:""}};
let cancelling="",cancelMode="",cancelReturnFocus=null;
const fields={},events={};
global.document={addEventListener(k,v){events[k]=v;},getElementById(id){return fields[id]||(fields[id]=new E())}};
function dateParts(){return {date:"29/12/2026",hour:"09:31"}}
''' + snippet + r'''
function click(mode){
 const button=new E();button.dataset={evoCancel:id,evoCancelModo:mode,evoCorpo:"<fictício>",evoQuando:"2026-12-29T12:00:00Z"};
 button.closest=s=>s==="details"?{open:true,querySelector:()=>summary}:null;
 events.click({target:{closest:s=>s==="[data-evo-cancel]"?button:null}});
}
let prevented=0;const event={preventDefault(){prevented++}};
click("antes_disparo");
assert.equal(cancelForm.action,"/chat/evolution/"+selected+"/mensagens/"+id+"/cancelamento");
assert.equal(cancelForm.elements.chave.value,id);assert.equal(cancelForm.elements.modo.value,"antes_disparo");
assert.equal(fields["evo-cancel-title"].textContent,"Cancelar tentativa");
assert.equal(fields["evo-cancel-note"].hidden,false);assert.equal(fields["evo-cancel-warning"].hidden,true);
assert.equal(cancelSubmit.disabled,true);cancelForm.listeners.submit(event);assert.equal(prevented,1);
cancelConfirm.checked=true;cancelConfirm.listeners.change();assert.equal(cancelSubmit.disabled,false);
cancelForm.elements.modo.value="sem_prova";cancelForm.listeners.submit(event);assert.equal(prevented,2);
closeCancellation();assert.equal(cancelForm.elements.chave.value,"");assert.equal(cancelDialog.open,false);assert.equal(summary.focused,true);
click("encerrado_sem_confirmacao");
assert.equal(fields["evo-cancel-warning"].hidden,false);assert.equal(fields["evo-cancel-note"].hidden,true);
assert.equal(cancelSubmit.textContent,"Encerrar sem confirmação");
assert.equal(cancelSubmit.disabled,true);cancelConfirm.checked=true;cancelConfirm.listeners.change();
cancelForm.listeners.submit(event);assert.equal(prevented,2);
closeCancellation();click("sem_prova");assert.equal(cancelDialog.open,false);
console.log("PASS");
'''
    result = subprocess.run(["node"], input=script, capture_output=True, text=True, check=True)
    assert "PASS" in result.stdout
    assert 'aria-labelledby="evo-cancel-title"' in TEMPLATE
    assert 'aria-describedby="evo-cancel-tip"' in TEMPLATE
    assert 'name="confirmar" value="1" required' in TEMPLATE


def test_real_jinja_template_renders_each_approved_state():
    from datetime import datetime
    from types import SimpleNamespace
    from zoneinfo import ZoneInfo

    from jinja2 import ChoiceLoader, DictLoader, Environment, FileSystemLoader

    env = Environment(loader=ChoiceLoader([
        DictLoader({"base.html": "{% block content %}{% endblock %}"}),
        FileSystemLoader(str(ROOT / "mooduo/web/templates")),
    ]), autoescape=True)
    from mooduo.web.csrf import instalar_jinja

    instalar_jinja(env)
    env.filters["dt"] = lambda v: datetime.fromisoformat(v).astimezone(
        ZoneInfo("America/Manaus")).strftime("%d/%m/%Y %H:%M") if v else ""
    env.filters["initials"] = lambda v: "".join(w[:1].upper() for w in v.split()[:2])
    fake = dict(id="00000000-0000-0000-0000-000000000001", nome="Cliente fictício", numero="+5500000000000",
                foto="", previa="Exemplo", quando="2026-12-29T12:00:00+00:00")
    rid = "00000000-0000-0000-0000-000000000002"
    message = dict(id=rid, direcao="saida", corpo="<sintético>", quando=fake["quando"],
                   estado="incerto", midia=None, conferencia=False)
    context = dict(portal=False, modo="evolution", atual=None, arquivados=None,
                   evo={"vinculada": True, "conversas": [fake]},
                   evo_chave="synthetic", request=SimpleNamespace(url=SimpleNamespace(path="/chat/evolution"),
            scope={"session": {"csrf": "synthetic-csrf-token"}}),
                   ui=SimpleNamespace(icon=lambda *_: ""), hoje="29/12/2026",
                   ontem="28/12/2026", q="", pessoas_dm=[], equipe=[], canais=[], diretos=[], outros=[], whatsapp=[])
    template = env.get_template("chat.html")
    def render(**changes):
        ficha = dict(fake, consentido=True, bloqueado=True, bloqueio="Exemplo", mensagens=[dict(message, **changes)])
        return template.render(**context, evo_ficha=ficha)

    pre = render(cancelamento="antes_disparo")
    assert 'name="csrf_token" value="synthetic-csrf-token"' in pre
    assert 'name="evo_csrf" value="synthetic-csrf-token"' in pre
    assert f'data-evo-cancel="{rid}" data-evo-cancel-modo="antes_disparo"' in pre
    assert "Aguardando disparo" in pre and "&lt;sintético&gt;" in pre
    post = render(cancelamento="encerrado_sem_confirmacao", conferencia=True)
    assert f'data-evo-cancel="{rid}" data-evo-cancel-modo="encerrado_sem_confirmacao"' in post
    assert f'data-evo-review="{rid}"' in post
    legacy = render(cancelamento="sem_prova")
    assert f'data-evo-cancel="{rid}"' not in legacy
    assert f'aria-describedby="evo-cancel-tip-{rid}"' in legacy and 'aria-disabled="true"' in legacy
    assert "<strong>Encerramento não comprovado</strong>" in legacy
    resolved = render(estado="resolvido_manual", resolucao_motivo="encerrado_sem_confirmacao", recibo="lida")
    assert "Encerrada sem confirmação" in resolved and 'data-evo-recibo="lida"' not in resolved
    assert f'data-evo-cancel="{rid}"' not in render()
