"""M5 — planos de atividades: prazo por início do plano / conclusão do anterior, 'ao iniciar' exige responsável,
responsável pelo campo da O.S. e gatilho pela situação (uma vez)."""

from __future__ import annotations

import datetime as dt

import pytest

from mooduo import clock
from mooduo.addons.mooduo_mensagens import atividades as AT
from mooduo.addons.mooduo_mensagens import planos as PL
from mooduo.addons.mooduo_mensagens import servico as M
from mooduo.addons.mooduo_mensagens.acesso import MensagensErro
from mooduo.addons.mooduo_service import servico as S
from mooduo.orm import Filter
from tests.msg_helpers import os_, tecnico, usuario


def _tipo(env, codigo):
    return env["msg.atividade_tipo"].search(Filter.eq("codigo", codigo), limit=1).id


def _situacao(env, nome_parcial):
    S.garantir_situacoes(env)
    for s in env["svc.situacao"].search(Filter.eq("ativo", True), limit=200):
        if nome_parcial.lower() in (s.nome or "").lower():
            return s
    return env["svc.situacao"].create({"codigo": "msg_peca", "nome": "Aguardando peça", "fase": "aberta"})


def test_prazos_inicio_e_conclusao_anterior_e_ao_iniciar(make_env):
    with make_env("A") as env:
        o = os_(env)
        uid = usuario(env, "resp.plano", env.company_id)
        plano = PL.salvar_plano(env, {"nome": "Peça encomendada", "modelo": "svc.ordem"}, [
            {"tipo_id": _tipo(env, "ligar"), "resumo": "Pedir a peça", "prazo_qtd": 1},
            {"tipo_id": _tipo(env, "a_fazer"), "resumo": "Conferir chegada", "prazo_qtd": 3},
            {"tipo_id": _tipo(env, "retorno"), "resumo": "Avisar o cliente", "prazo_qtd": 2,
             "prazo_a_partir": "conclusao_anterior"},
        ])
        with pytest.raises(MensagensErro, match="responsável"):
            PL.iniciar_plano(env, "svc.ordem", o.id, plano.id)                 # 'ao iniciar' sem responsável
        inicio = dt.date(2026, 12, 7)
        exe = PL.iniciar_plano(env, "svc.ordem", o.id, plano.id, responsavel_ao_iniciar=uid, data=inicio)
        abertas = AT.do_registro(env, "svc.ordem", o.id)
        assert [(a["resumo"], a["prazo"]) for a in abertas] == [
            ("Pedir a peça", dt.date(2026, 12, 8)), ("Conferir chegada", dt.date(2026, 12, 10))]
        assert all(a["responsavel_id"] == uid for a in abertas)
        assert any(m["corpo"].startswith("Plano Peça encomendada iniciado") for m in M.mensagens(env, "svc.ordem", o.id))
        conferir = next(a for a in abertas if a["resumo"] == "Conferir chegada")
        AT.concluir(env, conferir["id"])
        avisar = [a for a in AT.do_registro(env, "svc.ordem", o.id) if a["resumo"] == "Avisar o cliente"]
        assert avisar and avisar[0]["prazo"] == clock.hoje(env) + dt.timedelta(days=2)
        assert env["msg.plano_execucao"].browse([exe.id]).gatilho == "manual"


def test_responsavel_pelo_campo_da_os(make_env):
    with make_env("A") as env:
        uid, func = tecnico(env, "tec.plano")
        o = os_(env, funcionario_id=func.id)
        sem_usuario = __import__("tests.msg_helpers", fromlist=["funcionario"]).funcionario(env, "Sem Usuário")
        o2 = os_(env, funcionario_id=sem_usuario.id)
        criador = usuario(env, "criador.plano", env.company_id)
        plano = PL.salvar_plano(env, {"nome": "Execução", "modelo": "svc.ordem"}, [
            {"tipo_id": _tipo(env, "visita"), "resumo": "Ir ao cliente", "responsavel_tipo": "campo",
             "responsavel_campo": "funcionario_id"}])
        PL.iniciar_plano(env, "svc.ordem", o.id, plano.id)
        assert AT.do_registro(env, "svc.ordem", o.id)[0]["responsavel_id"] == uid        # técnico via acesso aos serviços
        PL.iniciar_plano(env, "svc.ordem", o2.id, plano.id, responsavel_ao_iniciar=criador)
        assert AT.do_registro(env, "svc.ordem", o2.id)[0]["responsavel_id"] == criador
        assert any("não tem usuário ligado" in m["corpo"] for m in M.mensagens(env, "svc.ordem", o2.id))


def test_gatilho_pela_situacao_dispara_uma_vez(make_env):
    from mooduo.addons.mooduo_settings.models import set_values

    with make_env("A") as env:
        uid, func = tecnico(env, "tec.gatilho")
        o = os_(env, funcionario_id=func.id)
        sit = _situacao(env, "peça")
        outra = next(s for s in env["svc.situacao"].search(Filter.eq("ativo", True), limit=50) if s.id != sit.id)
        PL.salvar_plano(env, {"nome": "Aguardando peça", "modelo": "svc.ordem", "gatilho_campo": "situacao_id",
                              "gatilho_valor": sit.id}, [
            {"tipo_id": _tipo(env, "ligar"), "resumo": "Cobrar fornecedor", "responsavel_tipo": "campo",
             "responsavel_campo": "funcionario_id", "prazo_qtd": 2}])
        with S._transicao_livre():
            o.write({"situacao_id": sit.id})
        ativs = AT.do_registro(env, "svc.ordem", o.id)
        assert [(a["resumo"], a["responsavel_id"]) for a in ativs] == [("Cobrar fornecedor", uid)]
        assert any("Plano Aguardando peça iniciado (situação)" in m["corpo"] for m in M.mensagens(env, "svc.ordem", o.id))
        with S._transicao_livre():
            o.write({"situacao_id": outra.id})
            o.write({"situacao_id": sit.id})                                 # volta com o plano ainda aberto: não repete
            o.write({"defeito": "outra gravação"})                           # gravar outro campo: não dispara
        assert len(AT.do_registro(env, "svc.ordem", o.id)) == 1
        AT.concluir(env, ativs[0]["id"])
        set_values(env, {"mensagens.planos_por_situacao": False})               # desligado na empresa
        with S._transicao_livre():
            o.write({"situacao_id": outra.id})
            o.write({"situacao_id": sit.id})
        assert AT.do_registro(env, "svc.ordem", o.id) == []
        set_values(env, {"mensagens.planos_por_situacao": True})
        with S._transicao_livre():
            o.write({"situacao_id": outra.id})
            o.write({"situacao_id": sit.id})                                 # plano anterior concluído: inicia de novo
        assert len(AT.do_registro(env, "svc.ordem", o.id)) == 1


def test_plano_com_passo_usado_arquiva_o_passo(make_env):
    with make_env("A") as env:
        o = os_(env)
        uid = usuario(env, "resp.edit", env.company_id)
        plano = PL.salvar_plano(env, {"nome": "Editar", "modelo": "svc.ordem"},
                                [{"tipo_id": _tipo(env, "ligar"), "resumo": "Passo 1"}])
        PL.iniciar_plano(env, "svc.ordem", o.id, plano.id, responsavel_ao_iniciar=uid)
        PL.salvar_plano(env, {"nome": "Editar", "modelo": "svc.ordem"},
                        [{"tipo_id": _tipo(env, "a_fazer"), "resumo": "Passo novo"}], plano_id=plano.id)
        assert [p.resumo for p in PL.passos(env, plano.id)] == ["Passo novo"]
        assert env.conn.execute("SELECT count(*) FROM msg_plano_passo WHERE plano_id = %s", (plano.id,)).fetchone()[0] == 2
