"""Composer consent and unavailable media controls: synthetic DOM only, no outbound."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "mooduo/web/static"
SOURCE = (STATIC / "chat_evolution_composer.js").read_text()
TEMPLATE = (ROOT / "mooduo/web/templates/chat.html").read_text()


def test_composer_defaults_to_disabled_media_until_server_gate():
    composer = TEMPLATE.split('id="evo-composer"')[1].split("</form>")[0]
    assert 'name="consentimento" value=""' in composer
    assert "Autorização do destinatário confirmada" not in composer
    assert 'id="evo-mic" hidden' in composer
    assert "Gravar áudio (indisponível)" in composer
    assert composer.count('disabled data-evo-pick=') == 3
    assert 'type="file"' not in composer
    assert 'id="evo-upload-file" type="file" hidden' in TEMPLATE
    assert 'id="evo-upload-send" disabled' in TEMPLATE
    assert "getUserMedia" not in SOURCE and "MediaRecorder" not in SOURCE
    assert "fetch(" not in SOURCE and "form.submit(" not in SOURCE
    assert "aria-describedby=\"evo-consent-description\"" in TEMPLATE
    assert 'id="evo-consent-submit" disabled' in TEMPLATE
    assert 'id="evo-consent-confirm" type="checkbox" autocomplete="off"' in TEMPLATE
    assert "chat_evolution_composer.js" in TEMPLATE
    assert 'detail: {bloqueado: value === true, consentido, anexos: anexos === true}' in (STATIC / "chat_evolution.js").read_text()


@pytest.mark.skipif(not shutil.which("node"), reason="Node indisponível")
def test_consent_dialog_and_poll_guards():
    script = r'''
const assert=require("node:assert/strict"), vm=require("node:vm");
class E {
  constructor(){this.listeners={};this.attrs={};this.checked=false;this.disabled=false;
    this.open=false;this.hidden=false;this.value="";this.focused=0;}
  addEventListener(k,fn){(this.listeners[k] ||= []).push(fn)}
  fire(k,data={}){const e={defaultPrevented:false,stop:false,
    preventDefault(){this.defaultPrevented=true},stopImmediatePropagation(){this.stop=true},...data};
    for(const fn of this.listeners[k]||[]){fn(e);if(e.stop)break}return e;}
  setAttribute(k,v){this.attrs[k]=v;}
  getAttribute(k){return this.attrs[k]||"";}
  focus(){this.focused++;}
  showModal(){this.open=true;}
  close(){this.open=false;this.fire("close");}
  contains(){return false;}
}
function lab(consented=false, blocked=false){
 const ids=["evo-composer","evo-corpo","evo-send","evo-mic","evo-consent-dialog","evo-consent-confirm",
            "evo-consent-submit","evo-consent-value"];
 const els=Object.fromEntries(ids.map(id=>[id,new E()]));
 const [form,field,send,mic,dialog,confirm,approve,consent]=ids.map(id=>els[id]);
 const media=new E(), close=new E(), help=new E(), summary=new E(),doc=new E(),wind=new E(),posts=[];
 form.dataset={evoConsentido:consented?"1":"0",evoBloqueado:blocked?"1":"0"};
 form.querySelector=s=>media;form.querySelectorAll=s=>[media,mic];
 dialog.querySelector=s=>help;dialog.querySelectorAll=s=>[close];
 media.querySelector=mic.querySelector=s=>summary;
 doc.getElementById=id=>els[id];
 wind.location={reload(){}};
 form.requestSubmit=()=>{const e=form.fire("submit");if(!e.defaultPrevented)posts.push(consent.value);};
 vm.runInNewContext(SOURCE,{document:doc,window:wind});
 function type(s){field.value=s;field.fire("input")}
 function submit(){form.requestSubmit()}
 function poll(b,c){doc.fire("mooduo:evo-composer",{detail:{bloqueado:b,consentido:c}})}
 function check(){confirm.checked=true;confirm.fire("change")}
 return {form,field,send,mic,media,dialog,confirm,approve,consent,close,help,summary,doc,posts,type,submit,poll,check};
}
let l=lab();
assert.equal(l.send.hidden,true);assert.equal(l.mic.hidden,false);
l.type("   ");l.submit();assert.equal(l.posts.length,0);assert.equal(l.dialog.open,false);
l.type("texto sintético");assert.equal(l.send.hidden,false);assert.equal(l.mic.hidden,true);
l.submit();assert.equal(l.dialog.open,true);assert.equal(l.approve.disabled,true);
assert.equal(l.confirm.checked,false);assert.equal(l.consent.value,"");assert.equal(l.posts.length,0);
l.approve.fire("click");assert.equal(l.posts.length,0);
l.check();assert.equal(l.approve.disabled,false);
l.submit();assert.equal(l.posts.length,0); // Enter on form does NOT imply confirmation.
l.close.fire("click");assert.equal(l.dialog.open,false);assert.equal(l.consent.value,"");
assert.equal(l.confirm.checked,false);assert.equal(l.field.value,"texto sintético");assert.ok(l.field.focused);
l.submit();l.check();l.dialog.fire("cancel");assert.equal(l.dialog.open,false);assert.equal(l.confirm.checked,false);
l.submit();l.check();l.poll(true,false);assert.equal(l.dialog.open,false);assert.equal(l.send.disabled,true);
l.approve.fire("click");l.submit();assert.equal(l.posts.length,0);
l.poll(false,false);l.submit();l.check();l.approve.fire("click");assert.deepEqual(l.posts,["1"]);
l.approve.fire("click");l.submit();assert.deepEqual(l.posts,["1"]); // one shot
l=lab(true);l.type("com consentimento no servidor");l.submit();assert.equal(l.dialog.open,false);
assert.deepEqual(l.posts,[""]); // does not invent/reconfirm consent
l=lab(false);l.type("consentimento alterado");l.submit();l.check();l.poll(false,true);
assert.equal(l.dialog.open,false);assert.equal(l.posts.length,0);
l.submit();assert.deepEqual(l.posts,[""]);
l=lab(true);l.poll(false,false);l.type("revogação");l.submit();assert.equal(l.dialog.open,true);
assert.equal(l.confirm.checked,false);assert.equal(l.posts.length,0);
l=lab(false,true);l.type("bloqueado");l.submit();assert.equal(l.posts.length,0);
assert.equal(l.media.hidden,true);assert.equal(l.mic.hidden,true);assert.equal(l.send.disabled,true);
l=lab();l.media.open=true;l.doc.fire("keydown",{key:"Escape"});
assert.equal(l.media.open,false);assert.ok(l.summary.focused);
console.log("PASS");
'''
    result = subprocess.run(
        ["node", "-e", "const SOURCE=" + json.dumps(SOURCE) + ";\n" + script],
        capture_output=True, text=True, timeout=15, check=False,
    )
    assert result.returncode == 0, result.stderr
    assert "PASS" in result.stdout
