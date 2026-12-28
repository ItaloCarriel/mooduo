"""Regressões do layout de configurações sem alterar regras ou valores."""
from pathlib import Path
from types import SimpleNamespace as NS
import re

import jinja2

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = ROOT / "mooduo/web/templates/configuracoes.html"


def render(*, can_edit=True, errors=None, installed=True, users=()):
    source = TEMPLATE.read_text(encoding="utf-8")
    env = jinja2.Environment(
        loader=jinja2.DictLoader({"configuracoes.html": source, "base.html": "{% block content %}{% endblock %}"}),
        autoescape=True,
    )
    env.filters["initials"] = lambda name: name[:1]
    ui = NS(breadcrumbs=lambda labels: labels[0][0], app_icon=lambda *_: "", icon=lambda *_: "")
    defs = [NS(key="geral.url_publica", label="Endereço público do sistema", type="str", scope="company",
               help="Endereço dos links.", max_length=200, placeholder="https://exemplo.com"),
            NS(key="geral.exigir_justificativa", label="Exigir justificativa", type="bool",
               scope="company", help="Justificativa no histórico."),
            NS(key="geral.critico", label="Campo crítico", type="str", scope="global",
               help="Aviso crítico de validação.", max_length=30, placeholder="Exemplo")]
    secs = [NS(key="geral", label="Geral", icon="configuracoes", installed=installed,
               groups=[NS(label="Endereço do sistema", settings=defs)]),
            NS(key="inativo", label="Módulo inativo", icon="configuracoes", installed=False,
               groups=[NS(label="Inativo", settings=[NS(key="inativo.campo", label="Não mostrar")])])]
    return env.get_template("configuracoes.html").render(
        sections=secs, can_edit=can_edit, values={"geral.url_publica": "https://exemplo.com",
        "geral.exigir_justificativa": True, "geral.critico": "valor"}, errors=errors or {},
        ctx=NS(user=NS(is_developer=False), company_id="123", active_company="Empresa"),
        ui=ui, chave_travada=lambda key: key == "geral.critico", herdados={},
        company=NS(nome="Fantasia", razao_social="Razão social", cnpj="123", segmento="Varejo", uf="RO"),
        users=users, plural=lambda n, s, p: f"{n} {s if n == 1 else p}",
        settings_action="/configuracoes", settings_title="Configurações",
    )


def test_somente_modulos_instalados_e_o_mesmo_formulario():
    html = render()
    assert 'data-settings-tab="geral"' in html
    assert 'data-settings-section="geral"' in html
    assert 'aria-current="location"' in html
    assert 'data-settings-tab="inativo"' not in html
    assert 'data-settings-section="inativo"' not in html
    assert 'name="inativo.campo"' not in html and "Em breve" not in html
    assert re.findall(r'name="__keys" value="([^"]+)"', html) == ["geral.url_publica", "geral.exigir_justificativa"]
    assert 'name="geral.url_publica" value="https://exemplo.com"' in html


def test_ajuda_contextual_sem_ocultar_alertas_e_rejeicoes():
    html = render(errors={"geral.url_publica": "Endereço inválido"})
    assert 'data-context-help>Endereço dos links.' in html
    assert 'data-context-help>Justificativa no histórico.' in html
    assert 'class="o-setting-help">Aviso crítico de validação.' in html
    assert 'class="o-field-error">Endereço inválido' in html
    assert "Ambiente travado pela instalação" in html
    assert "Não foi salvo" in html


def test_somente_leitura_e_modulo_ausente():
    html = render(can_edit=False)
    assert "Somente leitura" in html and 'name="__keys"' not in html
    assert 'form="settings-form"' not in html
    html = render(installed=False)
    assert "Nenhum módulo com configurações disponíveis está instalado." in html
    assert 'data-settings-tab="geral"' not in html


def test_acoes_de_usuarios_podem_ser_buscadas_sem_usuarios():
    html = render()
    assert 'data-settings-search-item data-search="usuários empresas gerenciar convidar filial matriz"' in html
    assert "Gerenciar usuários" in html


def test_busca_em_acoes_e_campo_com_erro(tmp_path):
    import shutil
    import subprocess

    import pytest

    node = shutil.which("node")
    if not node:
        pytest.skip("Node indisponível")
    js = (ROOT / "mooduo/web/static/mooduo.js").read_text(encoding="utf-8")
    actual = js[js.index('  var sSearch = $("[data-settings-search]");'):
                js.index("  // Indicador de sincronização:")]
    harness = r"""
const assert = require('node:assert/strict');
const listeners = {};
const elem = (data={}, classes=[]) => {
  const attrs = new Map(), cls = new Set(classes);
  return {dataset:data, hidden:false, attrs,
    classList:{contains:c=>cls.has(c),toggle:(c,on)=>on?cls.add(c):cls.delete(c)},
    setAttribute:(k,v)=>attrs.set(k,v),removeAttribute:k=>attrs.delete(k),
    addEventListener:(n,f)=>{listeners[n]=f;}};
};
const input = elem(), empty = elem();
const a = elem({search:'Endereço do sistema'}), b = elem({search:'Fiscal'}, ['has-error']),
      c = elem({search:'Gerenciar usuários empresas'});
const ga = elem(), gb = elem(), gc = elem();
ga.children=[a]; gb.children=[b]; gc.children=[c];
const geral=elem({settingsSection:'geral'}), fiscal=elem({settingsSection:'fiscal'});
geral.children=[ga,gc]; fiscal.children=[gb];
const tg=elem({settingsTab:'geral'},['active']), tf=elem({settingsTab:'fiscal'});
const fixtureBoxes=[a,b,c], groups=[ga,gb,gc], fixtureTabs=[tg,tf], secs=[geral,fiscal];
const $=(sel)=>sel==='[data-settings-search]'?input:sel==='[data-settings-empty]'?empty:
 sel.includes("'geral'")?tg:tf;
const $$=(sel,root)=>root?root.children:
 sel==='[data-settings-group]'?groups:sel==='[data-settings-tab]'?fixtureTabs:
 sel==='[data-settings-section]'?secs:fixtureBoxes;
const window = {};
"""
    checks = r"""
input.value='gerenciar usuarios'; listeners.input();
assert.equal(a.hidden,true);assert.equal(c.hidden,false);
assert.equal(gc.hidden,false);assert.equal(geral.hidden,false);
assert.equal(b.hidden,false);assert.equal(fiscal.hidden,false);
input.value='fiscal';listeners.input();
assert.equal(geral.hidden,true);assert.equal(tg.hidden,true);
assert.equal(tf.classList.contains('active'),true);
assert.equal(tf.attrs.get('aria-current'),'location');
input.value='zzzz';listeners.input();
assert.equal(empty.hidden,true); // erro crítico continua visível
b.classList.toggle('has-error',false);listeners.input();
assert.equal(empty.hidden,false);assert.equal(tf.classList.contains('active'),false);
input.value='';listeners.input();
assert.equal(empty.hidden,true);assert.equal(a.hidden,false);
assert.equal(c.hidden,false);assert.equal(geral.hidden,false);
assert.equal(tg.classList.contains('active'),true);
"""
    path = tmp_path / "busca.js"
    path.write_text(harness + actual + checks, encoding="utf-8")
    subprocess.run([node, str(path)], check=True, capture_output=True, text=True, timeout=10)
