from contextlib import nullcontext
from types import SimpleNamespace
from uuid import uuid4

from fastapi import FastAPI
from fastapi.responses import RedirectResponse
from fastapi.testclient import TestClient
from starlette.middleware.sessions import SessionMiddleware

from mooduo.web import app  # noqa: F401 — inicializa o app antes do router sob demanda
from mooduo.web import ponto_cadastros_web as P  # noqa: E402


def test_identificacao_cadastro_consulta_remocao_restritos(monkeypatch):
    app_teste = FastAPI()
    app_teste.include_router(P.router)
    app_teste.add_middleware(SessionMiddleware, secret_key="teste-descartavel")
    uid, vinculo, pessoa = uuid4(), uuid4(), uuid4()
    ctx = {"user": {"id": uid, "is_admin": True}, "company_id": uuid4()}
    dados = {}
    monkeypatch.setattr(P, "load_context", lambda req: ctx)
    monkeypatch.setattr(P, "_admin_block", lambda req, ctx, cfg: None if ctx["user"]["is_admin"]
                        else RedirectResponse("/configuracoes", 303))
    monkeypatch.setattr(P, "env_of", lambda ctx: nullcontext(SimpleNamespace()))
    monkeypatch.setattr(P.fotos, "tem", lambda env, rid: rid in dados)
    monkeypatch.setattr(P.fotos, "ler", lambda env, rid: dados.get(rid))
    monkeypatch.setattr(P.fotos, "guardar", lambda env, rid, bytes_, mime, esperado: dados.update({rid: bytes_})
                        if (esperado, mime) == (pessoa, "image/jpeg") else None)
    monkeypatch.setattr(P.fotos, "remover", lambda env, rid, esperado: dados.pop(rid) if esperado == pessoa else None)
    url = f"/ponto/cadastros/vinculos/{vinculo}/identificacao"
    with TestClient(app_teste, follow_redirects=False) as cliente:
        primeiro = cliente.get(url)
        assert primeiro.status_code == 405  # somente POST; não existe página separada
        assert cliente.get(url + "/foto").status_code == 404
        envio = cliente.post(url, data={"funcionario": str(pessoa), "acao": "guardar"},
                            files={"foto": ("fake.jpg", b"foto sintetica", "image/jpeg")})
        ficha = f"/ponto/cadastros/vinculos/{vinculo}?tab=identificacao"
        assert envio.status_code == 303 and envio.headers["location"] == ficha
        imagem = cliente.get(url + "/foto")
        assert imagem.content == b"foto sintetica" and imagem.headers["cache-control"] == "private, no-store"
        ctx["user"]["is_admin"] = False
        assert cliente.get(url + "/foto").headers["location"] == "/configuracoes"
        assert cliente.post(url, data={"funcionario": str(pessoa), "acao": "remover"}).status_code == 303
        assert vinculo in dados
        ctx["user"]["is_admin"] = True
        assert cliente.post(url, data={"funcionario": str(pessoa), "acao": "remover"}).status_code == 303
        assert cliente.get(url + "/foto").status_code == 404

def test_foto_fica_na_ficha_nativa_com_formularios_irmaos(monkeypatch):
    from pathlib import Path
    from xml.etree import ElementTree as ET

    from jinja2 import ChoiceLoader, DictLoader
    from lxml import html

    import mooduo.addons.mooduo_ponto.models  # noqa: F401
    from mooduo.orm import registry
    from mooduo.web.app import templates
    from mooduo.web.renderer import FormHelper

    arvore = Path(P.__file__).resolve().parents[1] / "addons/mooduo_ponto/views/ponto_views.xml"
    form = ET.parse(arvore).getroot().find("view[@id='mooduo_ponto.vinculo_form']/form")
    vinculo, pessoa = uuid4(), uuid4()
    rec = SimpleNamespace(id=vinculo, display_name="Vínculo teste", _records=[{"ativo": True, "parceiro_id": pessoa}])
    env = SimpleNamespace(company_id=None)
    monkeypatch.setattr(P.fotos, "tem", lambda env, id: True)
    foto = P.foto_na_ficha(env, rec, form)
    foto["erro"] = "Foto inválida."
    helper = FormHelper(env, registry.get("ponto.vinculo"), form, row=None, submitted=None,
                        names={}, active_company="Teste", tab="identificacao")
    helper.extra["ponto_foto_referencia"] = foto
    jinja = templates.env.overlay(loader=ChoiceLoader([
        DictLoader({"base.html": '{% import "_ui.html" as ui with context %}{% block content %}{% endblock %}'}),
        templates.env.loader,
    ]))
    jinja.globals = dict(jinja.globals, csrf_campo=lambda: "")
    saida = jinja.get_template("record_form.html").render(
        R=helper, cfg=P._RECORDS_CONFIG["ponto.vinculo"], form_arch=form, record=rec, app_qs="",
        form_action=f"/ponto/cadastros/vinculos/{vinculo}", ctx={"active_company": "Teste"})
    doc = html.fromstring(saida)
    assert doc.xpath('//*[@data-tab="identificacao" and contains(@class,"active")]')
    assert doc.xpath('//form[@id="record-form"]//*[@form="ponto-foto-enviar" and @type="file"]')
    assert doc.xpath('//form[@id="record-form"]//*[@id="f-parceiro_id" and @role="combobox"]')
    assert doc.xpath('//form[@id="record-form"]/following-sibling::form[@id="ponto-foto-enviar"]')
    assert doc.xpath('//form[@id="record-form"]/following-sibling::form[@id="ponto-foto-remover"]')
    assert "Foto inválida." in doc.text_content()
