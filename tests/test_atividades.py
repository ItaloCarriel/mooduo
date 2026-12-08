"""M4 — atividades: estado no fuso da empresa, terminal vence, concluir posta e move anexos, encadeamento, tarefa
pessoal e relatório."""

from __future__ import annotations

import datetime as dt

import pytest

from mooduo import clock
from mooduo.addons.mooduo_mensagens import atividades as AT
from mooduo.addons.mooduo_mensagens import servico as M
from mooduo.addons.mooduo_mensagens.acesso import MensagensErro
from mooduo.orm import AccessError
from tests.msg_helpers import como, os_, png, tecnico, usuario, voltar


def test_somar_prazo():
    seg = dt.date(2026, 12, 7)                                  # segunda
    assert AT.somar_prazo(seg, 5, "dias_uteis") == dt.date(2026, 12, 14)
    assert AT.somar_prazo(dt.date(2026, 12, 11), 1, "dias_uteis") == dt.date(2026, 12, 14)   # sexta + 1 útil
    assert AT.somar_prazo(dt.date(2026, 1, 31), 1, "meses") == dt.date(2026, 2, 28)
    assert AT.somar_prazo(seg, 2, "semanas") == dt.date(2026, 12, 21)


def test_estado_pelo_fuso_da_empresa(make_env, monkeypatch):
    from mooduo.addons.mooduo_settings.models import set_values

    with make_env("A") as env:
        set_values(env, {"geral.fuso": "America/Manaus"})
        # 02:30 UTC de 08/12 = 22:30 de 07/12 em Manaus: "hoje" ainda é 07/12
        monkeypatch.setattr(clock, "now", lambda: dt.datetime(2026, 12, 8, 2, 30, tzinfo=dt.timezone.utc))
        assert clock.hoje(env) == dt.date(2026, 12, 7)
        r = {"prazo": dt.date(2026, 12, 7)}
        assert AT.estado(env, r) == "hoje"
        assert AT.estado(env, {"prazo": dt.date(2026, 12, 6)}) == "atrasada"
        assert AT.estado(env, {"prazo": dt.date(2026, 12, 8)}) == "planejada"


def test_concluir_posta_move_anexo_arquiva_e_terminal_vence(make_env):
    with make_env("A") as env:
        o = os_(env)
        uid = usuario(env, "resp.ativ", env.company_id)
        a = AT.agendar(env, "svc.ordem", o.id, "documento", responsavel_id=uid, resumo="Pedir nota fiscal do aparelho")
        assert a.prazo == AT.somar_prazo(clock.hoje(env), 2, "dias")                       # prazo padrão do tipo
        assert env.conn.execute("SELECT count(*) FROM msg_notificacao WHERE atividade_id = %s", (a.id,)).fetchone()[0] == 1
        M._anexar(env, M.fio(env, o), [("nf.pdf", b"%PDF-1.4 nf")], atividade_id=a.id)   # anexo enviado na atividade
        r = como(env, uid)                                                                  # o responsável conclui
        res = AT.concluir(r, a.id, "Cliente mandou a nota", anexos=[("foto.png", png(b"c"))])
        voltar(env)
        assert not res["atividade"].ativo and res["atividade"].concluida_por == uid
        msg = M.mensagens(env, "svc.ordem", o.id, filtro="atividades")[0]
        assert "Pedir nota fiscal" in msg["corpo"] and "Cliente mandou a nota" in msg["corpo"]
        assert {x["nome"] for x in msg["anexos"]} == {"nf.pdf", "foto.png"}               # anexos foram para a mensagem
        with pytest.raises(MensagensErro, match="já foi concluída"):
            AT.concluir(env, a.id)
        with pytest.raises(MensagensErro):
            AT.adiar(env, a.id, 2)
        with pytest.raises(MensagensErro):
            AT.cancelar(env, a.id)
        assert AT.do_registro(env, "svc.ordem", o.id) == []


def test_encadeamento_disparar_e_sugerir(make_env):
    with make_env("A") as env:
        o = os_(env)
        ligar = env["msg.atividade_tipo"].search(__import__("mooduo.orm", fromlist=["Filter"]).Filter.eq("codigo", "ligar"))
        seguinte = env["msg.atividade_tipo"].create({"nome": "Enviar orçamento", "prazo_qtd": 1})
        disparar = env["msg.atividade_tipo"].create({"nome": "Diagnóstico", "encadeamento": "disparar",
                                                     "proximo_tipo_id": seguinte.id})
        resp = usuario(env, "resp.encad", env.company_id)
        a = AT.agendar(env, "svc.ordem", o.id, disparar.id, responsavel_id=resp)
        res = AT.concluir(env, a.id)
        assert res["proxima"] and res["proxima"].tipo_id == seguinte.id and res["proxima"].automatica
        assert res["proxima"].prazo == clock.hoje(env) + dt.timedelta(days=1)
        sugerir = env["msg.atividade_tipo"].create({"nome": "Visita", "proximo_tipo_id": ligar.id})
        b = AT.agendar(env, "svc.ordem", o.id, sugerir.id, responsavel_id=resp)
        res = AT.concluir(env, b.id)
        assert res["proxima"] is None and res["sugerida"] == ligar.id


def test_adiar_cancelar_e_quem_pode(make_env):
    with make_env("A") as env:
        uid, func = tecnico(env, "tec.ativ")
        o = os_(env, funcionario_id=func.id)
        outra = AT.agendar(env, "svc.ordem", o.id, "ligar", responsavel_id=usuario(env, "outro.resp", env.company_id))
        dele = AT.agendar(env, "svc.ordem", o.id, "visita", responsavel_id=uid)
        t = como(env, uid)
        AT.adiar(t, dele.id, 3)                                            # o responsável adia (só lê a OS)
        with pytest.raises(AccessError):
            AT.cancelar(t, outra.id)                                       # não é dele e não altera a OS
        with pytest.raises(AccessError):
            AT.agendar(t, "svc.ordem", o.id, "ligar")                       # agendar exige alterar a OS
        voltar(env)
        assert env["msg.atividade"].browse([dele.id]).prazo == dele.prazo + dt.timedelta(days=3)
        AT.cancelar(env, outra.id)
        assert env["msg.atividade"].browse([outra.id]).cancelada_em is not None


def test_tarefa_pessoal_e_minhas_atividades_e_relatorio(make_env):
    with make_env("A") as env:
        uid = usuario(env, "dono.todo", env.company_id)
        u2 = usuario(env, "outro.todo", env.company_id)
        e = como(env, uid)
        t = AT.tarefa_pessoal(e, "a_fazer", resumo="Comprar café", prazo=clock.hoje(env) - dt.timedelta(days=1))
        assert [x["resumo"] for x in AT.minhas(e)] == ["Comprar café"] and AT.minhas(e)[0]["estado"] == "atrasada"
        o2 = como(env, u2)
        with pytest.raises(AccessError, match="pessoal"):
            AT.concluir(o2, t.id)
        assert AT.minhas(o2) == []
        e = como(env, uid)
        AT.concluir(e, t.id)
        voltar(env)
        rel = {(r["tipo"], r["responsavel_id"]): r for r in AT.relatorio(env)}
        linha = rel[("A fazer", uid)]
        assert linha["concluidas"] == 1 and linha["no_prazo"] == 0 and linha["abertas"] == 0
