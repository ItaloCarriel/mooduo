"""Migração do histórico da O.S. (svc.evento e svc.anexo) para o fio genérico: contagem e hash batem, nada é apagado,
reexecução idempotente, linhas novas espelhadas e anexo removido na O.S. marcado (a cópia fica)."""

from __future__ import annotations

from mooduo.addons.mooduo_mensagens import servico as M
from mooduo.addons.mooduo_service import execucao as EX
from mooduo.addons.mooduo_service import servico as S
from tests.msg_helpers import os_, png


def _conferir(env) -> dict:
    return {r[0]: r[1:] for r in env.conn.execute("SELECT * FROM msg_conferir_legado_servicos()").fetchall()}


def test_migracao_em_lote_idempotente_e_sem_apagar(make_env):
    with make_env("A") as env:
        # histórico "antigo": gravado direto nas tabelas do Serviços, sem passar pelo espelho
        env.conn.execute("UPDATE mooduo_module_state SET state = 'uninstalled' WHERE name = 'mooduo_mensagens'")
        env.__dict__.pop("_msg_cache", None)
        o = os_(env)
        S.registrar_evento(env, o.id, "situacao", "Situação: Em execução")
        S.registrar_evento(env, o.id, "orcamento", "Orçamento enviado")
        EX.adicionar_anexo(env, o, png(b"foto antiga"), nome="porta.png", tipo="foto", legenda="Amassado")
        EX.adicionar_anexo(env, o, b"%PDF-1.4 laudo antigo", nome="laudo.pdf", tipo="documento")
        env.conn.execute("UPDATE mooduo_module_state SET state = 'installed' WHERE name = 'mooduo_mensagens'")
        env.__dict__.pop("_msg_cache", None)
        n_ev = env.conn.execute("SELECT count(*) FROM svc_evento WHERE ordem_id = %s", (o.id,)).fetchone()[0]
        n_an = env.conn.execute("SELECT count(*) FROM svc_anexo WHERE ordem_id = %s", (o.id,)).fetchone()[0]
        assert env.conn.execute("SELECT count(*) FROM msg_fio WHERE registro_id = %s", (o.id,)).fetchone()[0] == 0

        env.conn.execute("SELECT msg_migrar_legado_servicos(NULL)")
        c = _conferir(env)
        assert c["svc.evento"][0] == c["svc.evento"][1] and c["svc.evento"][2] == 0
        assert c["svc.anexo"][0] == c["svc.anexo"][1] and c["svc.anexo"][2] == 0
        primeira = env.conn.execute("SELECT count(*) FROM msg_mensagem").fetchone()[0]
        assert env.conn.execute("SELECT msg_migrar_legado_servicos(NULL)").fetchone()[0] == 0     # reexecução: nada novo
        assert env.conn.execute("SELECT count(*) FROM msg_mensagem").fetchone()[0] == primeira
        # nada apagado nas tabelas antigas
        assert env.conn.execute("SELECT count(*) FROM svc_evento WHERE ordem_id = %s", (o.id,)).fetchone()[0] == n_ev
        assert env.conn.execute("SELECT count(*) FROM svc_anexo WHERE ordem_id = %s", (o.id,)).fetchone()[0] == n_an
        corpos = [m["corpo"] for m in M.mensagens(env, "svc.ordem", o.id)]
        assert "Orçamento enviado" in corpos and "Foto anexada: Amassado" in corpos
        foto = next(m for m in M.mensagens(env, "svc.ordem", o.id) if m["corpo"] == "Foto anexada: Amassado")
        assert foto["migrada"] and foto["anexos"][0]["nome"] == "porta.png"
        assert M.anexo_para_baixar(env, foto["anexos"][0]["id"])[0] == png(b"foto antiga")


def test_linhas_novas_espelhadas_e_remocao_marcada(make_env):
    with make_env("A") as env:
        o = os_(env)
        S.registrar_evento(env, o.id, "teste", "Evento novo")            # gancho copia na hora
        a = EX.adicionar_anexo(env, o, png(b"nova"), nome="nova.png", tipo="foto")
        assert env.conn.execute("SELECT count(*) FROM msg_mensagem WHERE origem_modelo = 'svc.evento' AND corpo = 'Evento novo'"
                                ).fetchone()[0] == 1
        assert env.conn.execute("SELECT count(*) FROM msg_anexo WHERE origem_id = %s", (a.id,)).fetchone()[0] == 1
        EX.remover_anexo(env, a)                                         # removido na OS (linha de grade apagada)
        M.garantir_legado(env, "svc.ordem", o.id)                        # ao abrir o chatter
        removido, arquivo = env.conn.execute(
            "SELECT removido_em, arquivo_id FROM msg_anexo WHERE origem_id = %s", (a.id,)).fetchone()
        assert removido is not None and arquivo is not None              # a cópia fica guardada, marcada
        anexo = next(x for m in M.mensagens(env, "svc.ordem", o.id) for x in m["anexos"] if x["nome"] == "nova.png")
        assert anexo["removido"]


def test_outra_empresa_nao_migra_o_que_nao_enxerga(make_env, companies):
    with make_env("B") as envB:
        o = os_(envB)
        envB.conn.execute("UPDATE mooduo_module_state SET state = 'uninstalled' WHERE name = 'mooduo_mensagens'")
        envB.__dict__.pop("_msg_cache", None)
        S.registrar_evento(envB, o.id, "x", "Evento da B")
        envB.conn.execute("UPDATE mooduo_module_state SET state = 'installed' WHERE name = 'mooduo_mensagens'")
        envB.conn.execute("SELECT set_config('mooduo.allowed_company_ids', %s, true)", ("{%s}" % companies["A"],))
        envB.conn.execute("SELECT msg_migrar_legado_servicos(NULL)")
        envB.apply_db_context()
        assert envB.conn.execute("SELECT count(*) FROM msg_mensagem WHERE corpo = 'Evento da B'").fetchone()[0] == 0
        envB.conn.execute("SELECT msg_migrar_legado_servicos(NULL)")
        assert envB.conn.execute("SELECT count(*) FROM msg_mensagem WHERE corpo = 'Evento da B'").fetchone()[0] == 1
