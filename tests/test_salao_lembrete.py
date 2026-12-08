"""SM-43: lembrete e confirmação do horário do salão (mensagem na fila e link público). Nada é enviado."""

from __future__ import annotations

import datetime as dt

import pytest

from mooduo.addons.mooduo_service import agenda as AG
from mooduo.addons.mooduo_service import envio as EV
from mooduo.addons.mooduo_service import lembrete as LB
from mooduo.addons.mooduo_service import mensagens as MS
from mooduo.addons.mooduo_service.servico import OsErro
from mooduo.orm import Filter
from tests.test_salao_comissao import _func, salao  # noqa: F401
from tests.test_salao_servico import _tipo


def _horario(env, quando=dt.datetime(2031, 6, 10, 14, 30), telefone="(92) 99999-1234", email=None, **kw):
    cli = env["core.parceiro"].create({"nome": "maria souza", "tipo_pessoa": "fisica", "eh_cliente": True,
                                       "telefone": telefone, "email": email})
    pro = _func(env, nome="Ana Profissional")
    tipo = _tipo(env)
    return env["svc.agendamento"].create({"tipo_id": tipo.id, "tecnico_id": pro.id, "inicio": quando,
                                          "cliente_id": cli.id, **kw})


def test_confirmacao_e_lembrete_ficam_na_fila_com_texto_e_link(salao):  # noqa: F811
    env = salao
    ag = _horario(env)
    n = LB.preparar_mensagem(env, ag, "confirmacao")
    ag = env["svc.agendamento"].browse([ag.id])
    assert n.estado == "pendente" and n.canal == "whatsapp" and n.destino == "92999991234"
    assert n.agendamento_id == ag.id and not n.ordem_id and ag.token_confirmacao
    assert n.link == f"/aprovar/horario/{ag.company_id}/{ag.token_confirmacao}"
    texto = MS.texto_final(n, "https://sistema.exemplo")
    assert "Maria" in texto and "terça-feira, 10/06" in texto and "14:30" in texto and "com Ana Profissional" in texto
    assert f"https://sistema.exemplo{n.link}" in texto and "{" not in texto
    assert MS.url_de_envio(n, "https://sistema.exemplo").startswith("https://wa.me/5592999991234?text=")
    lembrete = LB.preparar_mensagem(env, ag, "lembrete")
    assert lembrete.id != n.id and "lembrar" in lembrete.texto
    assert LB.preparar_mensagem(env, ag, "lembrete").id == lembrete.id         # não repete o que já espera envio
    assert len(LB.mensagens_do_agendamento(env, ag.id)) == 2


def test_nada_e_enviado_sem_canal_ligado(salao):  # noqa: F811
    env = salao
    ag = _horario(env)
    n = LB.preparar_mensagem(env, ag, "lembrete")
    assert EV.canais_ligados(env) == set()
    assert EV.enviar_pendentes(env) == {"enviadas": 0, "falhas": 0}
    assert env["svc.notificacao"].browse([n.id]).estado == "pendente"


def test_cliente_sem_telefone_usa_email_e_sem_contato_fica_sem_destino(salao):  # noqa: F811
    env = salao
    com_email = _horario(env, telefone=None, email="maria@exemplo.com")
    n = LB.preparar_mensagem(env, com_email, "confirmacao")
    assert n.canal == "email" and n.destino == "maria@exemplo.com"
    sem = _horario(env, quando=dt.datetime(2031, 6, 11, 9, 0), telefone=None)
    n2 = LB.preparar_mensagem(env, sem, "lembrete")
    assert not n2.destino and MS.url_de_envio(n2, "https://x") is None


def test_so_horario_agendado_com_cliente_recebe_mensagem(salao):  # noqa: F811
    env = salao
    ag = _horario(env)
    AG.mudar_estado(env, ag, "cancelado")
    with pytest.raises(OsErro, match="Só horário agendado"):
        LB.preparar_mensagem(env, ag, "lembrete")
    with pytest.raises(OsErro, match="Modelo"):
        LB.preparar_mensagem(env, _horario(env, quando=dt.datetime(2031, 7, 1, 9, 0)), "outro")
    sem_cliente = env["svc.agendamento"].create({"tipo_id": _tipo(env).id, "inicio": dt.datetime(2031, 7, 2, 9, 0)})
    with pytest.raises(OsErro, match="Informe o cliente"):
        LB.preparar_mensagem(env, sem_cliente, "lembrete")


def test_gerar_lembretes_do_dia_so_dos_agendados_com_cliente(salao):  # noqa: F811
    env = salao
    dia = dt.date(2031, 8, 5)
    a = _horario(env, quando=dt.datetime(2031, 8, 5, 9, 0))
    b = _horario(env, quando=dt.datetime(2031, 8, 5, 11, 0))
    AG.mudar_estado(env, b, "cancelado")
    outro_dia = _horario(env, quando=dt.datetime(2031, 8, 6, 9, 0))
    feitas = LB.gerar_lembretes(env, dia)
    assert [n.agendamento_id for n in feitas] == [a.id]
    assert env["svc.notificacao"].search_count(Filter.eq("agendamento_id", outro_dia.id)) == 0


def test_cliente_confirma_pelo_link_e_confirmar_de_novo_nao_da_erro(salao):  # noqa: F811
    env = salao
    ag = _horario(env)
    n = LB.preparar_mensagem(env, ag, "confirmacao")
    token = n.link.rsplit("/", 1)[1]
    r = LB.responder_horario(env, token, True)
    assert r.confirmacao == "confirmado" and r.confirmacao_em and r.estado == "agendado"
    assert LB.responder_horario(env, token, True).confirmacao == "confirmado"


def test_cliente_cancela_pelo_link_e_o_horario_fica_livre(salao):  # noqa: F811
    env = salao
    ini = dt.datetime(2031, 9, 1, 10, 0)
    ag = _horario(env, quando=ini)
    pro_id = ag.tecnico_id
    n = LB.preparar_mensagem(env, ag, "lembrete")
    token = n.link.rsplit("/", 1)[1]
    r = LB.responder_horario(env, token, False)
    assert r.estado == "cancelado" and r.confirmacao == "cancelado" and "Cancelado pela cliente" in r.observacao
    assert AG.conflitos(env, ini, ini + dt.timedelta(minutes=30), tecnico_id=pro_id) == []
    with pytest.raises(OsErro, match="já foi cancelado"):
        LB.responder_horario(env, token, True)
    with pytest.raises(OsErro, match="já foi cancelado"):
        LB.responder_horario(env, token, False)


def test_link_invalido_horario_passado_ou_atendido(salao):  # noqa: F811
    env = salao
    with pytest.raises(OsErro, match="não existe"):
        LB.responder_horario(env, "token-que-nao-existe", True)
    with pytest.raises(OsErro, match="não existe"):
        LB.responder_horario(env, "", True)
    passado = _horario(env, quando=dt.datetime(2020, 1, 10, 9, 0))
    token = LB.garantir_token(env, passado).token_confirmacao
    with pytest.raises(OsErro, match="já passou"):
        LB.responder_horario(env, token, True)
    chegou = _horario(env, quando=dt.datetime(2031, 10, 1, 9, 0))
    t2 = LB.garantir_token(env, chegou).token_confirmacao
    AG.mudar_estado(env, chegou, "chegou")
    with pytest.raises(OsErro, match="já foi atendido"):
        LB.responder_horario(env, t2, False)


def test_botoes_da_agenda_no_salao_e_o_redirecionamento_das_mensagens(salao):  # noqa: F811
    import mooduo.web.app  # noqa: F401  (carrega o app antes dos módulos web)
    from mooduo.web.agenda_web import botoes
    from mooduo.web.mensagens_web import _fila_de

    env = salao
    ag = _horario(env)
    rotulos = {b["label"]: b["url"] for b in botoes(env["svc.agendamento"].browse([ag.id]))}
    assert rotulos["Pedir confirmação"] == f"/servicos/agendamentos/{ag.id}/mensagem/confirmacao"
    assert rotulos["Enviar lembrete"].endswith("/mensagem/lembrete")
    assert rotulos["Mensagens"] == f"/servicos/agendamentos/{ag.id}/mensagens"
    n = LB.preparar_mensagem(env, ag, "lembrete")
    assert _fila_de(n) == f"/servicos/agendamentos/{ag.id}/mensagens"


@pytest.mark.parametrize("ramo", ("salao", "barbearia"))
def test_telas_do_agendamento_mostram_a_resposta_da_cliente_so_no_salao(ramo):
    from tests.test_salao_bugs import _arch, _campos

    for tipo in ("form", "list"):
        assert "confirmacao" in _campos(_arch("svc.agendamento", tipo, ramo))
        assert "confirmacao" not in _campos(_arch("svc.agendamento", tipo, "oficina"))
