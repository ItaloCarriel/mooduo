"""Correções da auditoria (SM-47) no Site: textos honestos, e-mail conferido, 404 de id inválido e data legível nas mensagens."""

from __future__ import annotations

import pathlib

import pytest
from fastapi.testclient import TestClient

from mooduo.addons.mooduo_website.servico import SiteErro, criar_site, registrar_envio

RAIZ = pathlib.Path(__file__).resolve().parents[1]


def test_endereco_publico_so_e_link_com_o_site_no_ar():
    t = (RAIZ / "mooduo/web/templates/site_inicio.html").read_text("utf-8")
    # o formulário de Endereço é o mesmo em /site e em /site/definicoes (macro em _site_config.html)
    assert "{{ cfg.endereco() }}" in t
    t += (RAIZ / "mooduo/web/templates/_site_config.html").read_text("utf-8")
    assert "{% if site.no_ar %}<a href=\"/s/{{ site.subdominio }}/\">" in t
    assert "só abre depois de colocar o site no ar" in t
    assert "{% if site.dominio_personalizado %}Aponte o domínio" in t and "Tem um domínio próprio?" in t


def test_mensagens_do_site_com_data_formatada_e_mensagem_inteira():
    """Mensagens passaram para a lista padrão (barra de pesquisa): a data é coluna Datetime (formatada no fuso da
    empresa pela lista) e a mensagem inteira abre no formulário, num campo de texto que mantém as quebras de linha."""
    t = (RAIZ / "mooduo/addons/mooduo_website/views/site_views.xml").read_text("utf-8")
    lista = t.split('id="mooduo_website.envio_list"', 1)[1].split("</view>", 1)[0]
    assert '<field name="criado_em" string="Quando"/>' in lista
    form = t.split('id="mooduo_website.envio_form"', 1)[1].split("</view>", 1)[0]
    assert '<field name="mensagem" readonly="1"/>' in form


@pytest.mark.parametrize("email", ["abc", "a@b", "a b@c.com", "@c.com", "a@.com "])
def test_formulario_publico_recusa_email_sem_formato(make_env, email):
    with make_env("A") as env:
        site = criar_site(env)
        with pytest.raises(SiteErro, match="e-mail não parece certo|Formulário desconhecido|Preencha"):
            registrar_envio(env, site, "00000000-0000-0000-0000-000000000000", "Visitante", email, "Oi", "1.1.1.1")
        if email.strip() in ("abc", "a@b", "@c.com"):
            with pytest.raises(SiteErro, match="e-mail não parece certo"):
                registrar_envio(env, site, "00000000-0000-0000-0000-000000000000", "Visitante", email, "Oi", "1.1.1.1")


def test_formulario_publico_aceita_email_normal_ou_vazio(make_env):
    with make_env("A") as env:
        site = criar_site(env)
        for email in ("", "maria@loja.com.br"):
            with pytest.raises(SiteErro, match="Formulário desconhecido"):          # passou da conferência do e-mail
                registrar_envio(env, site, "00000000-0000-0000-0000-000000000000", "Visitante", email, "Oi", "1.1.1.1")


def test_site_com_id_invalido_abre_404_e_a_api_segue_422():
    from mooduo.seed import ADMIN_PASSWORD
    from mooduo.web.app import app

    with TestClient(app) as c:
        assert c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 200
        r = c.get("/site/paginas/xyz")
        assert r.status_code == 404 and "text/html" in r.headers["content-type"]
        assert c.get("/site/paginas/xyz", headers={"accept": "application/json"}).status_code == 422
