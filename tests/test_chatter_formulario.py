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


def test_cliente_tem_chatter_nativo_com_mensagem_anexo_e_atividade(web_qa):
    from tests.msg_helpers import png

    r = web_qa.post("/clientes?tipo=fisica", data={"nome": "Cliente com Mensagens", "cpf": "12345678909"})
    ficha = str(r.url).split("testserver", 1)[-1]
    cid = ficha.rsplit("/", 1)[-1]
    base = f"/chat/registros/core.parceiro/{cid}"
    pagina = web_qa.get(ficha).text
    assert "Conversa e atividades" in pagina and f'action="{base}/nota"' in pagina
    assert "Histórico" in pagina and "Nota interna" in pagina

    r = web_qa.post(base + "/mensagem", data={"corpo": "Mensagem para a equipe"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == ficha
    r = web_qa.post(base + "/nota", data={"corpo": "Nota com comprovante"},
                    files={"arquivo": ("comprovante.png", png(b"chatter"))}, follow_redirects=False)
    assert r.status_code == 303
    with env_commit(web_qa.empresa.id) as env:
        tipo = env.conn.execute("SELECT id FROM msg_atividade_tipo WHERE company_id IS NULL AND modelo IS NULL LIMIT 1").fetchone()[0]
        ficou_interna = env.conn.execute("SELECT interno FROM msg_mensagem WHERE corpo='Mensagem para a equipe'").fetchone()
        assert ficou_interna == (True,)
    r = web_qa.post(base + "/atividade", data={"tipo_id": str(tipo), "resumo": "Revisar a ficha"}, follow_redirects=False)
    assert r.status_code == 303
    pagina = web_qa.get(ficha).text
    assert "Mensagem para a equipe" in pagina and "Nota com comprovante" in pagina and "Revisar a ficha" in pagina
    import re

    link = re.search(r'href="(/chat/anexos/[^"]+)"', pagina)
    assert link and web_qa.get(link[1]).status_code == 200
    assert web_qa.get("/chat/atividades").status_code == 200
    assert web_qa.post(base.replace("core.parceiro", "core.user") + "/nota",
                       data={"corpo": "Não deve gravar"}, follow_redirects=False).status_code == 404
