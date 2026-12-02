"""Correções da auditoria (SM-47) no Salão: CPF da profissional fora da mensagem e da ficha, telas do balcão."""

from __future__ import annotations

import datetime as dt
from pathlib import Path

from mooduo.addons.mooduo_service import ficha as FH
from mooduo.addons.mooduo_service import lembrete as LB
from mooduo.addons.mooduo_service import mensagens as MS
from tests.test_salao_comissao import _func, salao  # noqa: F401
from tests.test_salao_servico import _tipo

CPF = "390.533.447-05"
TPL = Path(__file__).resolve().parents[1] / "mooduo" / "web" / "templates"


def _horario(env):
    cli = env["core.parceiro"].create({"nome": "maria souza", "tipo_pessoa": "fisica", "eh_cliente": True,
                                       "telefone": "(92) 99999-1234"})
    pro = _func(env, nome="Ana Profissional", cpf_cnpj=CPF)
    assert CPF in (pro.display_name or "")               # o display_name leva o CPF; a mensagem não pode levar
    ag = env["svc.agendamento"].create({"tipo_id": _tipo(env).id, "tecnico_id": pro.id, "cliente_id": cli.id,
                                        "inicio": dt.datetime(2031, 6, 10, 14, 30)})
    return cli, pro, ag


def test_mensagem_para_a_cliente_nao_leva_o_cpf_da_profissional(salao):  # noqa: F811
    env = salao
    _cli, _pro, ag = _horario(env)
    for modelo in ("confirmacao", "lembrete"):
        n = LB.preparar_mensagem(env, ag, modelo)
        texto = MS.texto_final(n, "https://sistema.exemplo")
        assert "Ana Profissional" in texto
        assert CPF not in texto and "390.533" not in texto and "39053344705" not in texto


def test_ficha_mostra_so_o_nome_da_profissional(salao):  # noqa: F811
    env = salao
    cli, _pro, _ag = _horario(env)
    f = FH.ficha_da_cliente(env, cli.id, None)
    assert f["proximos"] and all(CPF not in p["profissional"] for p in f["proximos"])
    assert f["proximos"][0]["profissional"] == "Ana Profissional"


def test_telas_do_balcao_falam_atendimentos_e_tem_margem():
    for nome in ("servicos_pagamento.html", "servicos_caixa_fechar.html", "servicos_recibo.html"):
        html = (TPL / nome).read_text("utf-8")
        assert "('Comandas'" not in html, nome           # a lista do salão e da barbearia se chama Atendimentos
        assert 'class="o-content sal-pagina"' in html, nome
    for nome in ("salao_ficha.html", "agendamento_mensagens.html"):
        assert 'class="o-content sal-pagina"' in (TPL / nome).read_text("utf-8"), nome
    css = (TPL.parent / "static" / "salao.css").read_text("utf-8")
    assert ".sal-pagina" in css
    pag = (TPL / "servicos_pagamento.html").read_text("utf-8")
    assert "'sal-falta' if st.saldo > 0" in pag               # "Falta receber R$ 0,00" não fica vermelho
