"""O seletor renderiza e o vínculo só aceita funcionários elegíveis."""
from pathlib import Path
from types import SimpleNamespace
from xml.etree import ElementTree

from lxml import html
import pytest

import mooduo.addons.mooduo_ponto.models  # noqa: F401
from mooduo.orm import DomainError, registry


def test_seletor_nativo_consta_no_topo_sem_campo_texto_livre():
    from mooduo.web.app import templates
    from mooduo.web.renderer import FormHelper

    raiz = Path(__file__).resolve().parents[1] / "mooduo/addons/mooduo_ponto/views/ponto_views.xml"
    form = ElementTree.parse(raiz).getroot().find("view[@id='mooduo_ponto.vinculo_form']/form")
    env = SimpleNamespace(company_id=None)
    render = FormHelper(env, registry.get("ponto.vinculo"), form, row=None, submitted=None,
                        names={}, active_company="Teste")
    doc = html.fromstring(templates.env.get_template("_arch.html").module.form_children(form, render))
    funcionario, = doc.xpath('//*[@data-field="parceiro_id"]')
    gestor, = doc.xpath('//*[@data-field="gestor_id"]')
    assert funcionario.get("class") == gestor.get("class")
    assert funcionario.xpath('.//*[@role="combobox" and @id="f-parceiro_id"]')
    assert funcionario.xpath('.//input[@type="hidden" and @name="parceiro_id"]')
    assert funcionario.xpath('.//button[@class="o-rel-caret"]')
    assert not funcionario.xpath('.//*[contains(@class,"form-control")]')
    assert doc.xpath('//*[@data-rel]')[0] == funcionario



def test_busca_e_vinculo_restringem_funcionario_a_empresa_ativa_make_env(make_env, companies):
    from mooduo.web import app as _app  # noqa: F401
    from mooduo.web.records import buscar_relacao
    from .msg_helpers import funcionario

    with make_env("A", allowed="AB") as env:
        pessoa = funcionario(env, "Nativo funcionário A")
        cliente = env["core.parceiro"].create({"nome": "Nativo cliente A", "tipo_pessoa": "fisica"})
        fora = env["core.parceiro"].create({
            "nome": "Nativo funcionário B", "tipo_pessoa": "fisica", "eh_funcionario": True,
            "company_id": companies["B"],
        })
        jornada = env["ponto.jornada"].create({"nome": "Escala nativa"})
        retorno = buscar_relacao(env, "core.parceiro", q="Nativo", source="ponto.vinculo", field="parceiro_id")
        assert [item["id"] for item in retorno["itens"]] == [str(pessoa.id)]
        for rec in (cliente, fora):
            with pytest.raises(DomainError, match="funcionário ativo da empresa atual"):
                env["ponto.vinculo"].create({"parceiro_id": rec.id, "jornada_id": jornada.id})
        assert env["ponto.vinculo"].create({
            "parceiro_id": pessoa.id, "jornada_id": jornada.id,
        }).parceiro_id == pessoa.id
