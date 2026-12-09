"""Telas da conversa e das atividades da O.S. (HTTP): nota com anexo, download protegido, atividade agendada e concluída,
botão na ficha, acesso pelo registro pai (outra empresa: nada) e módulo desinstalado: 404."""

from __future__ import annotations

import re

import pytest

from tests.msg_helpers import os_, png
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


def _os(cid):
    with env_commit(cid) as env:
        return os_(env, "Tela da conversa").id


def _uid(web):
    return web.empresa.user_id


def test_nota_anexo_atividade_e_botao(web_qa):
    cid = web_qa.empresa.id
    rid = _os(cid)
    r = web_qa.get(f"/servicos/{rid}")
    assert r.status_code == 200 and f"/servicos/{rid}/conversa" in r.text           # botão na ficha da OS
    r = web_qa.get(f"/servicos/{rid}/conversa")
    assert r.status_code == 200 and "Conversa e atividades" in r.text and ">Registro</button>" in r.text
    r = web_qa.post(f"/servicos/{rid}/conversa/nota", data={"corpo": "Cliente pediu orçamento por escrito"},
                    files=[("arquivo", ("porta.png", png(b"web"), "image/png"))], follow_redirects=False)
    assert r.status_code == 303
    pagina = web_qa.get(f"/servicos/{rid}/conversa").text
    assert "Cliente pediu orçamento por escrito" in pagina and "Nota interna" in pagina
    assert 'class="cv-dia"' in pagina and ">Registro</button>" in pagina                        # separador por dia
    assert re.search(r"OS/\d{4}/\d+ aberta", pagina) and "OS OS/" not in pagina               # abertura sem "OS" dobrado
    aid = re.search(r"/servicos/conversa/anexos/([0-9a-f-]{36})", pagina).group(1)
    arq = web_qa.get(f"/servicos/conversa/anexos/{aid}")
    assert arq.status_code == 200 and arq.headers["content-type"] == "image/png"
    assert arq.headers["x-content-type-options"] == "nosniff" and arq.content.startswith(b"\x89PNG")
    # anexo HTML disfarçado: recusado pelo conteúdo
    web_qa.post(f"/servicos/{rid}/conversa/nota", data={"corpo": "x"},
                files=[("arquivo", ("foto.png", b"<html><script>alert(1)</script>", "image/png"))])
    assert "alert(1)" not in web_qa.get(f"/servicos/{rid}/conversa").text

    r = web_qa.post(f"/servicos/{rid}/conversa/atividade", data={
        "tipo_id": _tipo(cid, "ligar"), "resumo": "Ligar para aprovar", "responsavel_id": str(_uid(web_qa))},
        follow_redirects=False)
    assert r.status_code == 303
    pagina = web_qa.get(f"/servicos/{rid}/conversa").text
    assert "Ligar para aprovar" in pagina
    atv = re.search(r"/servicos/atividades/([0-9a-f-]{36})/concluir", pagina).group(1)
    assert "Ligar para aprovar" in web_qa.get("/servicos/atividades").text                       # minhas atividades
    web_qa.post(f"/servicos/atividades/{atv}/concluir", data={"retorno": "Aprovado por telefone",
                                                               "volta": f"/servicos/{rid}/conversa"})
    pagina = web_qa.get(f"/servicos/{rid}/conversa?filtro=atividades").text
    assert "Atividade concluída" in pagina and "Aprovado por telefone" in pagina
    r = web_qa.post(f"/servicos/atividades/{atv}/concluir", data={"volta": "https://fora.example/x"},
                    follow_redirects=False)
    assert r.headers["location"] == "/servicos/atividades"                                       # sem redirecionar para fora


def test_barra_de_acoes_e_campos_como_no_odoo(web_qa):
    rid = _os(web_qa.empresa.id)
    pagina = web_qa.get(f"/servicos/{rid}/conversa").text
    for rotulo in ("Enviar mensagem", "Notas internas", "Atividades"):                          # botões da barra de ações
        assert f">{rotulo}</button>" in pagina
    assert 'class="cv-acao cv-ativo" data-cv-modo="mensagem" aria-pressed="true"' in pagina    # o ativo fica destacado
    for marca in ("data-cv-lupa", "data-cv-anexos", "data-cv-seguidores"):                       # lupa, clipe, seguidores
        assert marca in pagina
    assert "Para:" in pagina and 'placeholder="Envie uma mensagem para os seguidores..."' in pagina
    assert ">Enviar</button>" in pagina                                                          # envio de mensagem
    assert 'placeholder="Registrar uma nota interna..."' in pagina and ">Registro</button>" in pagina
    assert re.search(r'data-cv-composer="nota"[^>]*\shidden>', pagina)                          # nota espera a vez
    assert "/static/conversa.js" in pagina


def test_modal_agendar_atividade_com_campos_e_botoes(web_qa):
    rid = _os(web_qa.empresa.id)
    pagina = web_qa.get(f"/servicos/{rid}/conversa").text
    dlg = re.search(r'<dialog class="o-modal cv-dlg" id="cv-dlg-atividade".*?</dialog>', pagina, re.S)
    assert dlg, "o modal Agendar atividade tem de estar na página"
    modal = dlg.group(0)
    assert "Agendar atividade" in modal
    for rotulo in ("Tipo de atividade", "Resumo", "Status", "Data de vencimento", "Atribuído a", "Registrar uma nota"):
        assert f">{rotulo}</label>" in modal
    assert 'id="cv-at-status" value="' in modal and "readonly" in modal                          # status só leitura
    assert "data-prazo=" in modal                                                                 # prazo padrão do tipo
    for botao in ("Agendar", "Agendar e marcar como concluído", "Cancelar"):
        assert f">{botao}</button>" in modal
    assert 'name="acao" value="concluir"' in modal
    assert "Concluir e agendar próxima" not in pagina                                             # sem equivalente no Mooduo
    assert f'action="/servicos/{rid}/conversa/atividade"' in modal


def test_agendar_e_marcar_como_concluido_mostra_executado_por(web_qa):
    cid = web_qa.empresa.id
    rid = _os(cid)
    r = web_qa.post(f"/servicos/{rid}/conversa/atividade", data={
        "tipo_id": _tipo(cid, "ligar"), "resumo": "Ligar para aprovar", "responsavel_id": str(_uid(web_qa)),
        "acao": "concluir", "nota": "Aprovado por telefone"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].endswith(f"/servicos/{rid}/conversa")
    pagina = web_qa.get(f"/servicos/{rid}/conversa?filtro=atividades").text
    assert "Atividade concluída" in pagina and "Aprovado por telefone" in pagina
    assert re.search(r"Executado por: <b>[^<]+</b>", pagina)                                      # quem executou


def test_linha_do_tempo_com_separador_de_dia_e_hora_relativa(web_qa):
    rid = _os(web_qa.empresa.id)
    web_qa.post(f"/servicos/{rid}/conversa/nota", data={"corpo": "Primeira nota do dia"}, follow_redirects=False)
    pagina = web_qa.get(f"/servicos/{rid}/conversa").text
    assert re.search(r'<li class="cv-dia" role="separator"><span>\d{1,2} de [a-zç]{3}\. de \d{4}</span>', pagina)
    assert re.search(r"Hoje às \d{2}:\d{2}", pagina)                                              # nota de agora


def _tipo(cid, codigo):
    with env_commit(cid) as env:
        return str(env.conn.execute("SELECT id FROM msg_atividade_tipo WHERE codigo = %s AND company_id IS NULL",
                                    (codigo,)).fetchone()[0])


def _apagar_os_confirmada(rid) -> None:
    """Desfaz o que o teste confirmou na empresa de demonstração A (os outros testes contam as OS dela)."""
    adm = _admin()
    try:
        adm.execute("SET session_replication_role = replica")
        fios = [r[0] for r in adm.execute("SELECT id FROM msg_fio WHERE registro_id = %s", (rid,))]
        arqs = [r[0] for r in adm.execute("SELECT arquivo_id FROM msg_anexo WHERE fio_id = ANY(%s)", (fios,))]
        adm.execute("DELETE FROM msg_notificacao WHERE mensagem_id IN (SELECT id FROM msg_mensagem WHERE fio_id = ANY(%s))",
                    (fios,))
        if adm.execute("SELECT to_regclass('msg_atividade')").fetchone()[0]:                    # etapa M4 em diante
            adm.execute("""DELETE FROM msg_notificacao
                            WHERE atividade_id IN (SELECT id FROM msg_atividade WHERE fio_id = ANY(%s))""", (fios,))
            adm.execute("DELETE FROM msg_atividade WHERE fio_id = ANY(%s)", (fios,))
        for t in ("msg_anexo", "msg_seguidor", "msg_mensagem"):
            adm.execute(f"DELETE FROM {t} WHERE fio_id = ANY(%s)", (fios,))  # noqa: S608 — nomes fixos
        adm.execute("DELETE FROM msg_arquivo WHERE id = ANY(%s)", (arqs,))
        adm.execute("DELETE FROM msg_fio WHERE id = ANY(%s)", (fios,))
        cli = adm.execute("SELECT parceiro_id FROM svc_ordem WHERE id = %s", (rid,)).fetchone()
        for t in ("svc_evento", "svc_anexo"):
            adm.execute(f"DELETE FROM {t} WHERE ordem_id = %s", (rid,))  # noqa: S608
        adm.execute("DELETE FROM svc_ordem WHERE id = %s", (rid,))
        if cli:
            adm.execute("DELETE FROM core_parceiro WHERE id = %s", (cli[0],))
    finally:
        adm.execute("SET session_replication_role = origin")
        adm.close()


def test_outra_empresa_nao_ve_nem_baixa(web_qa, companies):
    rid_a = _os(companies["A"])
    try:
        _outra_empresa(web_qa, companies, rid_a)
    finally:
        _apagar_os_confirmada(rid_a)


def _outra_empresa(web_qa, companies, rid_a):
    with env_commit(companies["A"]) as env:
        from mooduo.addons.mooduo_mensagens import servico as M

        M.nota(env, "svc.ordem", rid_a, "Segredo da A", anexos=[("a.png", png(b"empresa A"))])
        aid = env.conn.execute("SELECT a.id FROM msg_anexo a JOIN msg_fio f ON f.id = a.fio_id WHERE f.registro_id = %s",
                               (rid_a,)).fetchone()[0]
    r = web_qa.get(f"/servicos/{rid_a}/conversa")
    assert r.status_code in (403, 404) and "Segredo da A" not in r.text
    assert web_qa.get(f"/servicos/conversa/anexos/{aid}").status_code == 404
    r = web_qa.post(f"/servicos/{rid_a}/conversa/nota", data={"corpo": "invasão"}, follow_redirects=False)
    with env_commit(companies["A"]) as env:
        assert env.conn.execute("SELECT count(*) FROM msg_mensagem WHERE corpo = 'invasão'").fetchone()[0] == 0


def test_configuracao_so_admin_e_plano_pela_tela(web_qa):
    cid = web_qa.empresa.id
    assert web_qa.get("/servicos/atividades/planos").status_code == 403
    adm = _admin()
    adm.execute("UPDATE core_user SET is_admin = true WHERE id = %s", (web_qa.empresa.user_id,))
    try:
        vazio = web_qa.get("/servicos/atividades/planos")
        assert vazio.status_code == 200 and "Nenhum plano ainda." in vazio.text and "o-app-icon" in vazio.text
        assert "Novo plano" in web_qa.get("/servicos/atividades/planos?editar=novo").text
        r = web_qa.post("/servicos/atividades/planos", data={
            "nome": "Plano da tela", "novo": "1", "linhas": "2", "p0_tipo_id": _tipo(cid, "ligar"), "p0_resumo": "Passo A",
            "p0_prazo_qtd": "1", "p0_prazo_unidade": "dias", "p0_prazo_a_partir": "inicio_plano",
            "p0_responsavel_tipo": "ao_iniciar", "p1_tipo_id": ""}, follow_redirects=False)
        assert r.status_code == 303
        assert "Plano da tela" in web_qa.get("/servicos/atividades/planos").text
        r = web_qa.post("/servicos/atividades/tipos", data={"nome": "Conferir peça", "prazo_qtd": "2",
                                                             "prazo_unidade": "dias_uteis", "encadeamento": "sugerir"})
        tipos = web_qa.get("/servicos/atividades/tipos").text
        assert "Conferir peça" in tipos and "Prazo 0 = vence no mesmo dia" in tipos                 # dica do formulário
        rid = _os(cid)
        pagina = web_qa.get(f"/servicos/{rid}/conversa").text
        pid = re.search(r'<option value="([0-9a-f-]{36})">Plano da tela', pagina).group(1)
        web_qa.post(f"/servicos/{rid}/conversa/plano", data={"plano_id": pid, "responsavel_id": str(web_qa.empresa.user_id)})
        assert "Passo A" in web_qa.get(f"/servicos/{rid}/conversa").text
    finally:
        adm.execute("UPDATE core_user SET is_admin = false WHERE id = %s", (web_qa.empresa.user_id,))
        adm.close()


def test_modulo_desinstalado_responde_404(web_qa):
    """O módulo é base (D1) e não sai pela tela; mas num banco que ainda não o tem (antes de atualizar), nada aparece."""
    rid = _os(web_qa.empresa.id)
    adm = _admin()
    adm.execute("UPDATE mooduo_module_state SET state = 'uninstalled' WHERE name = 'mooduo_mensagens'")
    try:
        assert web_qa.get(f"/servicos/{rid}/conversa").status_code == 404
        assert web_qa.get("/servicos/atividades").status_code == 404
        assert f"/servicos/{rid}/conversa" not in web_qa.get(f"/servicos/{rid}").text
    finally:
        adm.execute("UPDATE mooduo_module_state SET state = 'installed' WHERE name = 'mooduo_mensagens'")
        adm.close()


def test_telefone_do_destino_formatado():
    from mooduo.web.conversa_web import _telefone_fmt

    assert _telefone_fmt("69988887777") == "(69) 98888-7777"
    assert _telefone_fmt("+55 (92) 3234-5678") == "(92) 3234-5678"
    assert _telefone_fmt("cliente@exemplo.com") == "cliente@exemplo.com"
    assert _telefone_fmt("") == ""
