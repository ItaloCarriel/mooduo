"""Ícones de linha (macro ``ui.icon``) nas telas de contas a pagar/receber, conciliação e mensagens ao cliente."""

from __future__ import annotations

import datetime as dt
import re
from decimal import Decimal as D

import pytest

from tests.qa_helpers import empresa_isolada, env_commit, web_qa  # noqa: F401  (fixtures)
from tests.test_fix_url_publica import web  # noqa: F401  (fixture: empresa isolada com usuário administrador)
from tests.test_qa_financeiro_web import _fatura


def _ui():
    from mooduo.web.app import templates

    return templates.env.get_template("_ui.html").module


def _svg(nome: str) -> str:
    return str(_ui().icon(nome))


@pytest.mark.parametrize("nome", ["banknote", "credit-card", "file-text", "message-circle"])
def test_icones_novos_tem_desenho(nome):
    svg = _svg(nome)
    assert svg.startswith('<svg class="o-icon') and ("<path" in svg or "<rect" in svg), nome


def test_macro_icon_com_nome_desconhecido_nao_quebra():
    svg = _svg("nao-existe-esse-icone")
    assert svg.startswith('<svg class="o-icon') and svg.endswith("></svg>")
    assert re.search(r'focusable="false"></svg>$', svg)                    # svg vazio, sem erro de template


def test_painel_financeiro_mostra_icones_nos_cards(web_qa):
    _fatura(web_qa.empresa.id, "150", "W-ICO-PAINEL")
    r = web_qa.get("/financeiro/painel")
    assert r.status_code == 200
    for nome, titulo in (("banknote", "Contas a pagar"), ("credit-card", "Contas a receber"), ("wallet", "Diários"),
                         ("list", "Itens de diário"), ("file-text", "Faturas e lançamentos")):
        assert f'<span class="o-k-title">{_svg(nome)} {titulo}</span>' in r.text, titulo


def _botao_pagar(html: str) -> str:
    achado = re.search(r'<a class="o-btn o-btn-primary o-btn-sm o-pay-btn"[^>]*>(.*?)</a>', html, re.S)
    assert achado, "botão Pagar/Receber não apareceu"
    return achado.group(1)


def test_botao_receber_da_lista_de_lancamentos_tem_icone(web_qa):
    _fatura(web_qa.empresa.id, "120", "W-ICO-LISTA")
    lista = web_qa.get("/financeiro/lancamentos?f=contas_receber")
    assert lista.status_code == 200
    assert _botao_pagar(lista.text).strip() == _svg("credit-card") + " Receber"


def test_botao_receber_da_grade_da_fatura_tem_icone(web):  # noqa: F811
    """Aba Contabilizações (grade com row_pay, _arch.html): o usuário administrador da empresa isolada vê a aba."""
    d = _fatura(web.empresa.id, "130", "W-ICO-GRADE")
    fatura = web.get(f"/financeiro/movimentos/{d['mov']}")
    assert fatura.status_code == 200
    assert _botao_pagar(fatura.text).strip() == _svg("credit-card") + " Receber"


def test_formulario_de_recebimento_tem_icone_no_botao(web_qa):
    d = _fatura(web_qa.empresa.id, "150", "W-ICO-FORM")
    pagina = web_qa.get(f"/financeiro/lancamentos/{d['linha']}/pagamento")
    assert pagina.status_code == 200 and _svg("credit-card") + " Receber</button>" in pagina.text
    modal = web_qa.get(f"/financeiro/lancamentos/{d['linha']}/pagamento?modal=1")
    assert modal.status_code == 200 and _svg("credit-card") + " Receber</button>" in modal.text


def test_extrato_mostra_icone_nos_botoes_de_conciliar(web_qa):
    from mooduo.addons.mooduo_fatura import conciliacao as C
    from tests.test_extrato import _conta, _ofx, _trn, _venda

    with env_commit(web_qa.empresa.id) as env:
        cb = _conta(env)
        _venda(env, "Cliente Um Ico", D("80"), "EXT-ICO-1")
        _venda(env, "Cliente Dois Ico", D("80"), "EXT-ICO-2")
        extrato, _r = C.importar(env, cb.id, "ico.ofx", _ofx(_trn("ICO1", "80.00", "TED RECEBIDA")))
        eid = extrato.id
    r = web_qa.get(f"/financeiro/extratos-bancarios/{eid}")
    assert r.status_code == 200
    assert _svg("layers") + " Conciliar o que já bate</button>" in r.text
    assert _svg("layers") + " Conciliar</button>" in r.text


def test_mensagens_da_os_tem_icones(web):  # noqa: F811
    from mooduo.addons.mooduo_service import servico as S

    with env_commit(web.empresa.id) as env:
        S.garantir_tipos(env)
        cli = env["core.parceiro"].create({"nome": "Cliente ícones", "tipo_pessoa": "fisica", "eh_cliente": True,
                                           "telefone": "69988887777"})
        rid = env["svc.ordem"].create({"parceiro_id": cli.id, "defeito": "Ícones", "atende": "nenhum"}).id
    vazio = web.get(f"/servicos/{rid}/mensagens")
    assert vazio.status_code == 200 and "Nenhuma mensagem ainda" in vazio.text
    r = web.post(f"/servicos/{rid}/mensagens", data={"canal": "whatsapp", "texto": "Olá, tudo bem?"})
    assert r.status_code == 200
    zap = _svg("message-circle")
    assert f"<b>{zap} WhatsApp</b>" in r.text and f"{zap} Abrir no WhatsApp" in r.text
    assert _svg("check") + " Marcar como enviada</button>" in r.text


def test_mensagens_do_horario_tem_icones(web):  # noqa: F811
    from mooduo.addons.mooduo_salao import acesso as AC
    from mooduo.addons.mooduo_salao import servicos as SA
    from mooduo.addons.mooduo_service import lembrete as LB
    from mooduo.addons.mooduo_settings import acesso_padrao as AP
    from mooduo.addons.mooduo_settings.models import set_values
    from tests.test_salao_lembrete import _horario

    with env_commit(web.empresa.id) as env:
        set_values(env, {"servicos.tipo_padrao": "salao"})
        AP.garantir(env.conn, [("servicos", "Serviços")])
        AC.garantir(env.conn)
        SA.garantir_servicos(env)
        ag = _horario(env, quando=dt.datetime(2031, 8, 12, 10, 0))
        LB.preparar_mensagem(env, ag, "confirmacao")
        aid = ag.id
    r = web.get(f"/servicos/agendamentos/{aid}/mensagens", follow_redirects=False)
    assert r.status_code == 200
    assert _svg("check") + " Marcar como enviada</button>" in r.text
    canal = f"<b>{_svg('message-circle')} WhatsApp</b>" in r.text or f"<b>{_svg('mail')} E-mail</b>" in r.text
    assert canal                                                            # ícone no cabeçalho da mensagem preparada
