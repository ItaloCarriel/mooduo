"""Synthetic DOM regression for the real local inbox script (no network)."""
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.skipif(not shutil.which("node"), reason="sem Node no ambiente")
def test_local_state_only_exposure_and_explicit_favorite():
    source = (ROOT / "mooduo/web/static/chat_evolution_state.js").read_text()
    script = r"""
const assert=require("node:assert/strict");
const cid="11111111-1111-1111-1111-111111111111";
const first="22222222-2222-2222-2222-222222222222";
const second="33333333-3333-3333-3333-333333333333";
const outgoing="44444444-4444-4444-4444-444444444444";
const rect=(top)=>({top,bottom:top+50,left:10,right:150,height:50});
const mk=(id,direction,top)=>{
 const row={dataset:{evoId:id,evoDirecao:direction}};
 const bubble={top,getBoundingClientRect(){return rect(this.top);},
    closest(){return direction==="entrada"?row:null;},contains(el){return el===this}};
 row.querySelector=()=>bubble;return {row,bubble};
};
const a=mk(first,"entrada",20), b=mk(second,"entrada",500), c=mk(outgoing,"saida",70);
const pane={getBoundingClientRect:()=>({top:0,bottom:200,left:0,right:200}),getClientRects:()=>[{}]};
const list={dataset:{evoId:cid}}, filter={hidden:false}, events={}, windowEvents={}, calls=[];
const messages={parentElement:pane,isConnected:true,dataset:{evoVistosToken:"synthetic"},
 querySelectorAll:()=>[a.row,b.row,c.row],contains:el=>[a.bubble,b.bubble,c.bubble].includes(el)};
const favorite={hidden:false,disabled:false,attrs:{"aria-pressed":"false"},
 addEventListener(n,f){this[n]=f;},setAttribute(k,v){this.attrs[k]=v;},
 getAttribute(k){return this.attrs[k]},removeAttribute(k){delete this.attrs[k]}};
global.location={pathname:"/chat/evolution/"+cid};global.innerHeight=200;global.innerWidth=200;
global.document={visibilityState:"visible",hasFocus:()=>true,
 querySelector:s=>s==="[data-evo-poll]"?list:s.includes("favoritas")?filter:null,
 getElementById:s=>s==="evo-mensagens"?messages:s==="evo-favorita"?favorite:null,
 addEventListener(n,f){events[n]=f;},
 elementFromPoint(x,y){return b.bubble.top<200&&y>=b.bubble.top&&y<b.bubble.top+50?b.bubble:a.bubble;}};
let obs;
global.IntersectionObserver=class {
 constructor(cb){this.cb=cb;this.items=[];obs=this;}observe(el){this.items.push(el)}disconnect(){this.items=[]}
};
global.window={IntersectionObserver,mooduoCsrfToken:()=>"synthetic-csrf",addEventListener(n,f){windowEvents[n]=f}};
global.fetch=async(url,opts)=>{
  assert.equal(opts.method,"POST");assert.equal(opts.headers["X-CSRF-Token"],"synthetic-csrf");
  const body=JSON.parse(opts.body);calls.push({url,body});
  return {ok:true,json:async()=>url.endsWith("/favorita")?body:{ok:true}};
};
""" + source + r"""
(async()=>{
 assert.equal(obs.items.length,3);
 obs.cb([{target:a.bubble,isIntersecting:true},{target:b.bubble,isIntersecting:true},{target:c.bubble,isIntersecting:true}]);
 await new Promise(r=>setTimeout(r,500));
 assert.equal(calls.length,1);assert.ok(calls[0].url.endsWith("/lidas"));
 assert.deepEqual(calls[0].body,{snapshot:"synthetic",entradas:[first]});
 obs.cb([{target:a.bubble,isIntersecting:true}]);await new Promise(r=>setTimeout(r,430));assert.equal(calls.length,1);
 document.visibilityState="hidden";events.visibilitychange();b.bubble.top=20;
 obs.cb([{target:b.bubble,isIntersecting:true}]);await new Promise(r=>setTimeout(r,430));assert.equal(calls.length,1);
 document.visibilityState="visible";events.visibilitychange();
 obs.cb([{target:b.bubble,isIntersecting:true}]);await new Promise(r=>setTimeout(r,500));
 assert.equal(calls.length,2);assert.deepEqual(calls[1].body.entradas,[second]);
 await favorite.click();assert.equal(calls.length,3);assert.ok(calls[2].url.endsWith("/favorita"));
 assert.deepEqual(calls[2].body,{favorita:true});assert.equal(favorite.attrs["aria-pressed"],"true");
 events["mooduo:evo-local"]({detail:{active:false,conversa:null}});
 assert.equal(favorite.hidden,true);assert.equal(filter.hidden,true);
 windowEvents.pagehide();
})().catch(e=>{console.error(e);process.exitCode=1});
"""
    result = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=10, check=False)
    assert result.returncode == 0, result.stderr
