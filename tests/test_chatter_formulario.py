"""Chatter no formulário: a O.S. salva mostra a aba "Conversa e atividades" no painel lateral (com a mensagem enviada),
o botão inteligente abre a aba (não leva para outra tela), quem não tem acesso ao registro não vê a conversa e um
cadastro sem ``_mensagens`` mantém só o painel de histórico."""

from __future__ import annotations

import pytest

from tests.msg_helpers import os_
from tests.qa_helpers import _admin, empresa_isolada, env_commit  # noqa: F401 — fixtures
from tests.qa_helpers import web_qa as _web_qa  # noqa: F401


@pytest.fixture()
def web_qa(_web_qa):
    """O usuário da empresa isolada com os grupos padrão de um usuário novo (como a tela de usuários cria)."""
    from mooduo.addons.mooduo_settings import acesso_padrao as AP

    adm = _admin()
    try:
        AP.grupos_padrao_para_novo_usuario(adm, _web_qa.empresa.user_id)
    finally:
        adm.close()
    return _web_qa


def _os(cid, defeito="Tela do chatter"):
    with env_commit(cid) as env:
        return os_(env, defeito).id


def test_os_salva_mostra_conversa_no_painel_com_a_mensagem(web_qa):
    rid = _os(web_qa.empresa.id)
    r = web_qa.get(f"/servicos/{rid}")
    assert r.status_code == 200
    pagina = r.text
    assert 'data-chatter-abas' in pagina and "Conversa e atividades" in pagina and "Histórico" in pagina
    assert 'data-chatter-tab="conversa"' in pagina and 'aria-selected="true"' in pagina        # conversa é a padrão
    assert "Nenhuma mensagem ainda." in pagina or 'class="o-thread cv-thread"' in pagina        # vazio ou com o histórico
    assert f'action="/servicos/{rid}/conversa/nota"' in pagina and 'name="volta"' in pagina      # o envio fica na ficha

    r = web_qa.post(f"/servicos/{rid}/conversa/nota", data={"corpo": "Cliente pediu orçamento por escrito",
                                                            "volta": f"/servicos/{rid}"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == f"/servicos/{rid}"                # volta para a ficha
    depois = web_qa.get(f"/servicos/{rid}").text
    assert "Cliente pediu orçamento por escrito" in depois and "Nota interna" in depois
    assert 'data-chatter-abas' in depois                                                        # a aba segue no formulário
    assert 'data-cv-atividade' in depois and 'id="cv-dlg-atividade"' in depois                  # barra e modal no painel
    assert "/static/conversa.js" in depois and 'data-cv-modo="nota"' in depois                  # nota e mensagem no painel


def test_botao_inteligente_abre_a_aba_e_nao_vai_para_outra_tela(web_qa):
    rid = _os(web_qa.empresa.id, "Botão da conversa")
    pagina = web_qa.get(f"/servicos/{rid}").text
    # o botão continua apontando para a conversa (sem JS vai para a tela separada); o JS intercepta o clique
    assert 'class="o-smart' in pagina and f'href="/servicos/{rid}/conversa"' in pagina
    assert '/static/chatter_formulario.js' in pagina
    assert 'o-chatter-tela' in pagina and f'href="/servicos/{rid}/conversa"' in pagina         # link secundário: tela cheia
    js = web_qa.get("/static/chatter_formulario.js")
    assert js.status_code == 200
    assert 'a.o-smart[href$="/conversa"]' in js.text and 'ativar("conversa")' in js.text
    assert "preventDefault" in js.text                                                         # não navega para a outra tela


def test_sem_acesso_ao_registro_nao_ve_a_conversa(web_qa, companies):
    from tests.test_conversa_web import _apagar_os_confirmada
    from tests.msg_helpers import png

    rid_a = _os(companies["A"], "Segredo da empresa A")
    try:
        with env_commit(companies["A"]) as env:
            from mooduo.addons.mooduo_mensagens import servico as M

            M.nota(env, "svc.ordem", rid_a, "Segredo da A", anexos=[("a.png", png(b"empresa A"))])
        r = web_qa.get(f"/servicos/{rid_a}")
        assert "Segredo da A" not in r.text
        assert "data-chatter-abas" not in r.text and "Conversa e atividades" not in r.text
        assert web_qa.get(f"/servicos/{rid_a}/conversa").status_code in (403, 404)
    finally:
        _apagar_os_confirmada(rid_a)


def test_cadastro_sem_mensagens_mantem_so_o_historico(web_qa):
    r = web_qa.post("/clientes?tipo=fisica", data={"nome": "Cliente Sem Chat", "cpf": "12345678909"})
    cid = str(r.url).rsplit("/", 1)[-1]
    pagina = web_qa.get(f"/clientes/{cid}").text
    assert "data-chatter-abas" not in pagina and "Conversa e atividades" not in pagina
    assert "Histórico" in pagina                                                               # painel de histórico como antes
    assert "chatter_formulario.js" not in pagina
