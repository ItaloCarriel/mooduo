"""SSR/poll media controls, synthetic DOM and explicit confirmation only."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest
from jinja2 import ChoiceLoader, DictLoader, Environment, FileSystemLoader

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "mooduo/web/static"


def test_selected_ssr_states_and_nonce_only_for_eligible():
    from datetime import datetime
    from types import SimpleNamespace
    from zoneinfo import ZoneInfo

    env = Environment(loader=ChoiceLoader([DictLoader({"base.html": "{% block content %}{% endblock %}"}),
                                            FileSystemLoader(str(ROOT / "mooduo/web/templates"))]), autoescape=True)
    from mooduo.web.csrf import instalar_jinja

    instalar_jinja(env)
    env.filters["dt"] = lambda v: datetime.fromisoformat(v).astimezone(
        ZoneInfo("America/Manaus")).strftime("%d/%m/%Y %H:%M") if v else ""
    env.filters["initials"] = lambda v: "AE"
    cid = "11111111-1111-4111-8111-111111111111"
    nonce = "22222222-2222-4222-8222-222222222222"
    when = "2026-12-28T16:43:00+00:00"
    rows = []
    for i, state in enumerate(("elegivel","sem_prova","verificando","recusado","recuperado"),1):
        mid = f"33333333-3333-4333-8333-33333333333{i}"
        m = {"tipo":"audio","estado":"disponivel" if state=="recuperado" else "indisponivel",
             "url":f"/chat/evolution/{cid}/midia/{mid}" if state=="recuperado" else "",
             "recuperacao":{"estado":state}}
        if state=="elegivel":
            m["recuperacao"]["nonce"]=nonce
        rows.append(dict(id=mid,direcao="entrada",corpo="Áudio",quando=when,estado="",midia=m,
                         conferencia=False,recibo="",cancelamento="",resolucao_motivo=""))
    fake=dict(id=cid,nome="Ana Exemplo",numero="+5500000000000",foto="",previa="Áudio",quando=when)
    fiche=dict(fake,consentido=True,bloqueado=False,bloqueio="",mensagens=rows)
    html=env.get_template("chat.html").render(portal=False,modo="evolution",atual=None,arquivados=None,
        evo={"vinculada":True,"conversas":[fake]},evo_ficha=fiche,evo_chave="synthetic",
        request=SimpleNamespace(url=SimpleNamespace(path="/chat/evolution"),
            scope={"session": {"csrf": "synthetic-csrf-token"}}),ui=SimpleNamespace(icon=lambda *_:""),
        hoje="29/12/2026",ontem="28/12/2026",q="",pessoas_dm=[],equipe=[],canais=[],
        diretos=[],outros=[],whatsapp=[])
    assert 'name="csrf_token" value="synthetic-csrf-token"' in html
    assert 'name="evo_csrf" value="synthetic-csrf-token"' in html
    assert html.count('data-evo-recover="') == 1
    assert f'data-evo-nonce="{nonce}"' in html
    assert "Não temos prova confiável da origem deste arquivo." in html
    assert "Verificando mídia…" in html and "Não foi possível validar a mídia." in html
    assert "Áudio recuperado" in html and '<audio src="/chat/evolution/' in html
    assert 'id="evo-recover-submit" disabled' in html
    assert "chat_evolution_recover.js" in html


@pytest.mark.skipif(not shutil.which("node"),reason="Node indisponível")
def test_poll_render_recuperacao_safe_states_and_actual_media_url():
    source=(STATIC/"chat_evolution.js").read_text()
    snippet=source[source.index("  function addRecovery"):source.index("  function receiptState")]
    js=r'''
const assert=require("node:assert/strict");
class E{
 constructor(tag,cls,text){this.tag=tag;this.className=cls;this.textContent=text;this.dataset={};this.attrs={};this.children=[];}
 append(...nodes){this.children.push(...nodes)} setAttribute(k,v){this.attrs[k]=v}
}
const elem=(...a)=>new E(...a), selected="11111111-1111-4111-8111-111111111111";
'''+snippet+r'''
const id="22222222-2222-4222-8222-222222222222",nonce="33333333-3333-4333-8333-333333333333";
const flat=x=>[x,...x.children.flatMap(flat)]; const row={id,quando:"2026-12-28T16:43:00Z"};
function render(estado,rec,url=""){const b=elem("div");addMedia(b,{...row,midia:{tipo:"audio",estado,url,recuperacao:rec}});return flat(b)}
const eligible=render("indisponivel",{estado:"elegivel",nonce});
assert.ok(eligible.some(x=>x.dataset.evoRecover===id&&x.dataset.evoNonce===nonce));
const blocked=render("indisponivel",{estado:"sem_prova"});
assert.ok(blocked.some(x=>x.disabled));assert.ok(!blocked.some(x=>x.dataset.evoRecover));
assert.ok(blocked.some(x=>x.attrs.role==="tooltip"));
assert.ok(render("indisponivel",{estado:"verificando"}).some(x=>x.textContent==="Verificando mídia…"));
assert.ok(render("indisponivel",{estado:"recusado"}).some(x=>x.textContent==="Não foi possível validar a mídia."));
const success=render("disponivel",{estado:"recuperado"},"/chat/evolution/"+selected+"/midia/"+id);
assert.ok(success.some(x=>x.tag==="audio"&&x.preload==="none"));
assert.ok(success.some(x=>x.textContent==="Áudio recuperado"));
assert.ok(!render("disponivel",{estado:"recuperado"},"https://external.invalid").some(x=>x.tag==="audio"||x.textContent==="Áudio recuperado"));
console.log("PASS");
'''
    result=subprocess.run(["node","-e",js],capture_output=True,text=True,timeout=15,check=False)
    assert result.returncode==0,result.stderr


@pytest.mark.skipif(not shutil.which("node"),reason="Node indisponível")
def test_modal_no_submission_until_explicit_confirmation_and_no_retry():
    source=(STATIC/"chat_evolution_recover.js").read_text()
    js=r'''
const assert=require("node:assert/strict"),vm=require("node:vm");
class E{
 constructor(){this.listeners={};this.dataset={};this.attrs={};this.open=false;this.disabled=false;this.hidden=true;}
 addEventListener(k,fn){this.listeners[k]=fn} setAttribute(k,v){this.attrs[k]=v}
 removeAttribute(k){delete this.attrs[k]} getAttribute(k){return this.attrs[k]} focus(){this.focused=true}
 showModal(){this.open=true} close(){this.open=false;if(this.listeners.close)this.listeners.close()}
 contains(){return true}
}
(async()=>{
const cid="11111111-1111-4111-8111-111111111111",id="22222222-2222-4222-8222-222222222222",nonce="33333333-3333-4333-8333-333333333333";
const list=new E(),messages=new E(),dialog=new E(),confirm=new E(),error=new E(),close=new E(),item=new E(),date=new E(),button=new E();
list.dataset={evoId:cid}; button.dataset={evoRecover:id,evoNonce:nonce,evoRecoverTipo:"audio",evoQuando:"2026-12-28T16:43:00Z"};
messages.querySelector=()=>button;dialog.querySelector=()=>close;dialog.querySelectorAll=()=>[close];
button.closest=s=>s==="[data-evo-recover]"?button:null;
const ids={"evo-mensagens":messages,"evo-recover-dialog":dialog,"evo-recover-submit":confirm,"evo-recover-error":error,
 "evo-recover-item":item,"evo-recover-date":date};
const document={querySelector:s=>s==="[data-evo-poll]"?list:{textContent:"Ana Exemplo"},getElementById:id=>ids[id]};
const calls=[]; let status=202;
const fetch=async(path,opts)=>{calls.push({path,opts});return {status,json:async()=>({estado:"pendente"})}};
vm.runInNewContext(SOURCE,{document,window:{mooduoCsrfToken:()=>"synthetic-csrf"},location:{pathname:"/chat/evolution/"+cid},
 AbortController,setTimeout,clearTimeout,fetch});
function open(){messages.listeners.click({target:button})}
open();assert.equal(calls.length,0);assert.equal(dialog.open,true);assert.equal(close.focused,true);
close.listeners.click();assert.equal(dialog.open,false);assert.equal(calls.length,0);
open();button.dataset.evoNonce="44444444-4444-4444-8444-444444444444";
await confirm.listeners.click();assert.equal(calls.length,0);
close.listeners.click();button.dataset.evoNonce=nonce;open();await confirm.listeners.click();
assert.equal(calls.length,1);
assert.equal(calls[0].path,"/chat/evolution/"+cid+"/midia/"+id+"/recuperar");
assert.deepEqual(JSON.parse(calls[0].opts.body),{nonce,confirmar:true});
assert.equal(calls[0].opts.headers["X-CSRF-Token"],"synthetic-csrf");assert.equal(dialog.open,false);
status=409;open();await confirm.listeners.click();
assert.equal(calls.length,2);assert.equal(error.hidden,false);assert.equal(confirm.disabled,true);
await confirm.listeners.click();assert.equal(calls.length,2);
console.log("PASS");
})().catch(e=>{console.error(e);process.exit(1)});
'''
    result=subprocess.run(["node","-e","const SOURCE="+json.dumps(source)+";\n"+js],capture_output=True,text=True,timeout=15,check=False)
    assert result.returncode==0,result.stderr
