"""Native new-message chooser: static accessibility and synthetic browser events."""
import shutil
import subprocess
from pathlib import Path

import pytest
from jinja2 import Environment

ROOT = Path(__file__).resolve().parents[1]


def test_primary_message_action_and_secondary_paths():
    html = (ROOT / "mooduo/web/templates/chat.html").read_text()
    Environment().parse(html)
    for marker in (
        'aria-label="Nova mensagem"', 'id="ch-nova-dialog"', 'role="tablist"',
        'data-ch-nova-tab="cliente"', 'data-ch-nova-tab="numero"',
        'role="tabpanel"', 'data-ch-nova-cliente', 'data-ch-nova-interna',
        'aria-describedby="ch-nova-ajuda-numero"', 'role="tooltip"',
        'action="/chat/direto"', 'href="/chat/novo"', 'name="parceiro"',
        'name="campo"', 'name="numero"', '{{ csrf_campo() }}',
    ):
        assert marker in html
    assert html.count('id="ch-direto-pessoa"') == 1


@pytest.mark.skipif(not shutil.which("node"), reason="sem Node no ambiente")
def test_recipient_tabs_search_and_phone_selection_no_network():
    source = (ROOT / "mooduo/web/static/chat_nova.js").read_text()
    setup = r"""
const assert = require("node:assert/strict");
const elem = (extras={}) => Object.assign({
  handlers: {}, attrs: {}, hidden: false, children: [], value: "", disabled: false, dataset: {},
  addEventListener(n,f){this.handlers[n]=f},
  setAttribute(k,v){this.attrs[k]=v},
  getAttribute(k){return this.attrs[k]||""},
  focus(){this.focused=true},
  append(...nodes){this.children.push(...nodes)},
  replaceChildren(...nodes){this.children=nodes.flatMap(n=>n.fragment?n.children:[n]);this.value=""},
  querySelector(){return null},
  querySelectorAll(){return []}
},extras);
const trigger=elem(), close=elem(), internal=elem(), ajuda=elem(), search=elem(), select=elem(), submit=elem();
const phone=elem(), person=elem(), error=elem(), partner=elem();
const results=elem({querySelectorAll:()=>results.children});
const tabs=["cliente","numero"].map(chNovaTab=>elem({dataset:{chNovaTab}}));
const panels=["cliente","numero","interno"].map((chNovaPanel,i)=>elem({dataset:{chNovaPanel},querySelector:()=>[search,phone,person][i]}));
const form=elem({elements:{parceiro:partner},querySelector:s=>s==="[type=submit]"?submit:error});
const dialog=elem({open:false,showModal(){this.open=true},close(){this.open=false;this.handlers.close()},
  querySelector:s=>({"[data-ch-nova-cliente]":form,"[data-ch-nova-interna]":internal}[s]),
  querySelectorAll:s=>({"[data-ch-nova-tab]":tabs,"[data-ch-nova-panel]":panels,
    "[data-ch-nova-fechar]":[close],"[data-ch-nova-ajuda]":[ajuda]}[s]||[])});
global.document={
 querySelector:()=>trigger,
 getElementById:s=>({"ch-nova-dialog":dialog,"ch-nova-buscar":search,
   "ch-nova-resultados":results,"ch-nova-telefone":select}[s]),
 createElement:()=>elem(),
 createDocumentFragment:()=>elem({fragment:true})
};
const cid="00000000-0000-0000-0000-000000000001";
const calls=[];
global.fetch=async (path,opts)=>{
 calls.push(path);assert.equal(opts.cache,"no-store");
 return {ok:true,json:async()=>path.includes("?q=")?
    {clientes:[{id:cid,nome:"Cliente sintético"}]}:
    {telefones:[{campo:"telefone",numero:"+5569999990001",rotulo:"Principal"},
                 {campo:"telefone_2",numero:"+5569999990002",rotulo:"Segundo"}]}};
};
"""
    verify = r"""
(async ()=>{
 trigger.handlers.click();
 assert.equal(dialog.open,true);assert.equal(panels[0].hidden,false);assert.equal(panels[1].hidden,true);
 tabs[0].handlers.keydown({key:"ArrowRight",preventDefault(){}});
 assert.equal(panels[1].hidden,false);assert.equal(tabs[1].getAttribute("aria-selected"),"true");
 ajuda.handlers.click();assert.equal(ajuda.getAttribute("aria-expanded"),"true");
 ajuda.handlers.blur();assert.equal(ajuda.getAttribute("aria-expanded"),"false");
 tabs[0].handlers.click();search.value="Cliente";search.handlers.input();
 await new Promise(r=>setTimeout(r,400));
 assert.equal(results.children.length,1);assert.equal(calls[0],"/chat/evolution/clientes?q=Cliente");
 await results.children[0].handlers.click();
 assert.equal(calls[1],"/chat/evolution/clientes/"+cid);
 assert.equal(partner.value,cid);assert.equal(select.disabled,false);
 assert.equal(select.children.length,3);assert.equal(submit.disabled,true);
 select.value="telefone_2";select.handlers.change();assert.equal(submit.disabled,false);
 internal.handlers.click();assert.equal(panels[2].hidden,false);
 close.handlers.click();assert.equal(dialog.open,false);assert.equal(trigger.focused,true);
 assert.equal(partner.value,"");assert.equal(select.disabled,true);
})().catch(e=>{console.error(e); process.exitCode=1});
"""
    r = subprocess.run(["node", "-e", setup + source + verify], capture_output=True, text=True, timeout=10, check=False)
    assert r.returncode == 0, r.stderr
