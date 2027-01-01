"""The upload UI uses the real route, exact gate and local preview only."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = (ROOT / "mooduo/web/static/chat_evolution_upload.js").read_text()
TEMPLATE = (ROOT / "mooduo/web/templates/chat.html").read_text()


def test_attachment_gate_preview_and_protocol():
    assert 'state.anexos === true' in SOURCE and 'state.bloqueado !== false' in SOURCE
    assert 'send.addEventListener("click"' in SOURCE and '(!consented && !check.checked)' in SOURCE
    assert 'body.append("chave",nonce)' in SOURCE and 'exhausted = true' in SOURCE
    assert SOURCE.count('fetch(') == 1
    assert '"/anexos"' in SOURCE and '"X-CSRF-Token":token' in SOURCE
    assert 'MediaRecorder.isTypeSupported(ogg)' in SOURCE
    assert 'video/webm' not in SOURCE and 'audio/webm' not in SOURCE
    assert 'URL.revokeObjectURL' in SOURCE and 'track.stop()' in SOURCE
    assert 'id="evo-upload-dialog"' in TEMPLATE and 'data-evo-anexos=' in TEMPLATE
    assert 'Baixar documento TXT' in TEMPLATE


def test_attachment_user_action_and_no_retry():
    import json
    import shutil
    import subprocess

    import pytest

    if not shutil.which("node"):
        pytest.skip("Node indisponível")
    code = r'''
const assert=require("node:assert/strict"),vm=require("node:vm");
class E {
 constructor(){this.listeners={};this.dataset={};this.hidden=false;this.disabled=false;this.open=false;this.checked=false;this.textContent="";this.value="";}
 addEventListener(k,f){(this.listeners[k] ||= []).push(f)}
 async fire(k,args={}){for(const f of this.listeners[k]||[])await f({preventDefault(){},...args})}
 focus(){} setAttribute(){} replaceChildren(){} append(){} closest(){return null}
 showModal(){this.open=true} close(){this.open=false;void this.fire("close")} click(){this.clicked=(this.clicked||0)+1}
 querySelector(){return new E()}
}
(async()=>{
 const ids=["evo-composer","evo-upload-dialog","evo-upload-file","evo-upload-preview","evo-upload-status","evo-upload-name",
 "evo-upload-send","evo-upload-close","evo-upload-capture","evo-upload-stop","evo-upload-consent","evo-upload-check",
 "evo-media-reason","evo-mic-reason","evo-mic"];
 const els=Object.fromEntries(ids.map(id=>[id,new E()]));
 const form=els["evo-composer"],dialog=els["evo-upload-dialog"],file=els["evo-upload-file"],send=els["evo-upload-send"],check=els["evo-upload-check"];
 const buttons=["foto","arquivo","camera","microfone","audio"].map(kind=>{let x=new E();x.dataset.evoPick=kind;return x});
 form.dataset={evoConversa:"11111111-1111-4111-8111-111111111111",evoAnexos:"0",evoBloqueado:"0",evoConsentido:"0"};
 form.querySelectorAll=()=>buttons;
 const doc=new E(),win=new E(),posts=[];doc.getElementById=id=>els[id];doc.querySelector=()=>({content:"synthetic-token"});doc.createElement=()=>new E();
 let permission=0;
 const nav={mediaDevices:{getUserMedia:async()=>{permission++;throw Error("synthetic denied")}}};
 class FD {constructor(){this.body={}} append(k,v){this.body[k]=v}}
 vm.runInNewContext(SOURCE,{document:doc,window:win,navigator:nav,MediaRecorder:{isTypeSupported:()=>false},
 crypto:{randomUUID:()=>"22222222-2222-4222-8222-222222222222"},FormData:FD,clearTimeout(){},
 URL:{createObjectURL:()=>"blob:test",revokeObjectURL(){}},fetch:async(path,opts)=>{posts.push([path,opts]);return {ok:true,json:async()=>({estado:"incerto"})}}});
 assert(buttons.every(b=>b.disabled));assert.equal(permission,0);
 await doc.fire("mooduo:evo-composer",{detail:{anexos:true,bloqueado:false,consentido:false}});
 assert.equal(buttons[1].disabled,false);assert.equal(buttons[3].disabled,true);
 await buttons[2].fire("click");await Promise.resolve();assert.equal(permission,1);await els["evo-upload-close"].fire("click");
 await buttons[1].fire("click");file.files=[{name:"fixture.txt",size:7,type:"text/plain"}];await file.fire("change");
 assert(dialog.open);assert(send.disabled);await send.fire("click");assert.equal(posts.length,0);
 check.checked=true;await check.fire("change");assert(!send.disabled);await send.fire("click");await send.fire("click");
 assert.equal(posts.length,1);assert.equal(posts[0][0],"/chat/evolution/"+form.dataset.evoConversa+"/anexos");
 assert.equal(posts[0][1].body.body.consentimento,"1");assert.equal(posts[0][1].body.body.confirmar,"1");
 assert.equal(posts[0][1].headers["X-CSRF-Token"],"synthetic-token");assert(send.disabled);
 await els["evo-upload-close"].fire("click");assert(buttons.every(b=>b.disabled));
 console.log("PASS");
})().catch(e=>{console.error(e);process.exit(1)});
'''
    result = subprocess.run(["node", "-e", "const SOURCE=" + json.dumps(SOURCE) + ";\n" + code],
                            capture_output=True, text=True, timeout=15, check=False)
    assert result.returncode == 0, result.stderr
    assert "PASS" in result.stdout


def test_browser_attachment_dom_if_chrome_available(tmp_path):
    """Real Chrome DOM, synthetic files and intercepted fetch, no network."""
    import os
    import re
    import shutil
    import subprocess

    import pytest

    chrome = next((path for name in ("google-chrome", "chromium", "chromium-browser")
                   if (path := shutil.which(name))), None)
    if not chrome or (chrome == "/usr/bin/chromium" and not Path("/usr/lib/chromium/chromium").exists()):
        pytest.skip("Chrome/Chromium real indisponível")
    dialog = re.search(r'<input id="evo-upload-file"[\s\S]*?</dialog>', TEMPLATE).group(0)
    setup = '''
<meta name="csrf-token" content="synthetic-token">
<form id="evo-composer" data-evo-conversa="11111111-1111-4111-8111-111111111111"
 data-evo-anexos="0" data-evo-bloqueado="0" data-evo-consentido="0">
 <p id="evo-media-reason"></p><p id="evo-mic-reason"></p><details id="evo-mic"><summary>Áudio</summary></details>
 <button type="button" data-evo-pick="arquivo" disabled>Arquivo</button>
 <button type="button" data-evo-pick="microfone" disabled>Áudio</button>
</form><p id="result">PENDING</p>
<script>
window.posts=[];
window.fetch=async (path, opts)=>{window.posts.push([path,opts]);return {ok:true,json:async()=>({estado:"incerto"})}};
</script>
'''
    case = r'''
(async()=>{
 const f=document.querySelector('[data-evo-pick="arquivo"]'), file=document.getElementById("evo-upload-file");
 const send=document.getElementById("evo-upload-send"), check=document.getElementById("evo-upload-check");
 const assert=(v)=>{if(!v)throw Error("assertion")};
 assert(f.disabled);document.dispatchEvent(new CustomEvent("mooduo:evo-composer",{detail:{anexos:true,bloqueado:false,consentido:false}}));
 assert(!f.disabled);
 // Browser-native DataTransfer, File, FormData and dialog; no OS chooser needed.
 file.click=()=>{};f.click();const dt=new DataTransfer();dt.items.add(new File(["fixture"],"fixture.txt",{type:"text/plain"}));
 file.files=dt.files;file.dispatchEvent(new Event("change"));
 assert(document.getElementById("evo-upload-dialog").open);assert(send.disabled);send.click();assert(posts.length===0);
 check.checked=true;check.dispatchEvent(new Event("change"));assert(!send.disabled);send.click();send.click();
 await Promise.resolve();await Promise.resolve();assert(posts.length===1);assert(posts[0][1].body.get("confirmar")==="1");
 assert(posts[0][1].body.get("consentimento")==="1");assert(send.disabled);
 document.getElementById("result").textContent="PASS";
})().catch(e=>{document.getElementById("result").textContent="FAIL "+e.message});
'''
    page = tmp_path / "synthetic.html"
    page.write_text(setup + dialog + "<script>" + SOURCE + "</script><script>" + case + "</script>")
    # O orçamento virtual da página continua em 5s. O limite real inclui a
    # inicialização do Chrome e do perfil em runners compartilhados sob carga.
    for size in ("1280,720", "390,844"):
        proc = subprocess.run([chrome, "--headless", "--no-sandbox", "--disable-dev-shm-usage",
                               "--disable-background-networking", "--disable-component-update",
                               "--no-first-run", "--disable-sync", "--virtual-time-budget=5000",
                               "--user-data-dir=" + str(tmp_path / ("profile-" + size)),
                               "--window-size=" + size, "--dump-dom", page.as_uri()],
                              capture_output=True, text=True, timeout=90, check=False,
                              env={**os.environ, "NO_PROXY": "*"})
        assert proc.returncode == 0, proc.stderr[-1000:]
        assert '<p id="result">PASS</p>' in proc.stdout, proc.stdout[-1000:]
