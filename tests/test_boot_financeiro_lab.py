"""Inicialização isolada: nenhum acesso ou execução automática de pendência bancária."""
from uuid import uuid4

import pytest

from mooduo.orm import AccessError, Filter


def test_backfill_bancario_vazio_nao_bloqueia_boot_lab(make_env, companies, monkeypatch):
    from mooduo.addons.mooduo_studio import regras_conta_bancaria as R
    from tests.msg_helpers import como, usuario, voltar

    with make_env(None) as env:
        monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
        assert R.preencher_existentes(env) == 0
    monkeypatch.delenv("MOODUO_ACESSO_OPERACIONAL_LAB")
    with make_env("A", allowed="AB") as env:
        uid = usuario(env, "qa.boot." + uuid4().hex[:8], companies["A"])
        assert not env.conn.execute("SELECT 1 FROM fin_conta_bancaria WHERE conta_id IS NULL").fetchone()
        monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
        assert R.preencher_existentes(env) == 0
        # Só o serviço sem ator pode constatar ausência de pendências.
        actor = como(env, uid)
        for ctx in (actor.acesso.interno(), actor.acesso.sistema()):
            with ctx, pytest.raises(AccessError):
                R.preencher_existentes(actor)
        with pytest.raises(AccessError):
            actor["fin.conta_bancaria"].search(Filter.is_null("conta_id"))
        voltar(env)
        pendente = uuid4()
        env.conn.execute("INSERT INTO fin_conta_bancaria(id,company_id,nome) VALUES (%s,%s,'QA pendente')",
                         (pendente, companies["B"]))
        # A empresa B não está no escopo deste ambiente.
        from mooduo.orm import Environment
        somente_a = Environment(env.conn, user_id=None, company_id=companies["A"],
                                company_ids=[companies["A"]], node_id=env.node_id, node_tag=env.node_tag)
        somente_a.apply_db_context()
        assert R.preencher_existentes(somente_a) == 0
        voltar(env)
        def nunca(*args, **kwargs):
            pytest.fail("A manutenção pendente não pode rodar ações do Studio no laboratório.")
        from mooduo.addons.mooduo_studio import automacao
        monkeypatch.setattr(automacao, "run_automation", nunca)
        with pytest.raises(AccessError, match="pendências bancárias"):
            R.preencher_existentes(env)
        assert env.conn.execute("SELECT conta_id FROM fin_conta_bancaria WHERE id=%s",
                                (pendente,)).fetchone() == (None,)
