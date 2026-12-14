"""Log 818 (/infinitepay/contas): o índice ``infinitepay_config_ativa`` (uma conta ativa por empresa) estourava como
"Esse registro já existe." sem dizer o que fazer. Agora a validação explica e o erro é de dado, não de sistema."""

from __future__ import annotations

import pytest

from mooduo.addons.mooduo_fatura import servico as F


def _diario(env, codigo):
    conta = F.conta(env, "estoque")  # conta descartável de teste
    return env["fin.diario"].create({"nome": f"Recebível {codigo}", "codigo": codigo, "tipo": "banco",
                                     "conta_padrao_id": conta.id})


def _vals(diario, nome, ativo=True):
    return {"nome": nome, "handle": "loja-teste", "diario_id": diario.id, "segredo_ref": "IP_TESTE",
            "url_publica": "https://erp.exemplo.com", "ativo": ativo}


def test_segunda_conta_ativa_e_recusada_com_mensagem_clara(make_env):
    with make_env("A") as env:
        d = _diario(env, "INFA1")
        env.conn.execute("UPDATE infinitepay_config SET ativo = false WHERE company_id = %s", (env.company_id,))
        env["infinitepay.config"].create(_vals(d, "Primeira"))
        with pytest.raises(ValueError, match="já tem a conta InfinitePay ativa \"Primeira\""):
            env["infinitepay.config"].create(_vals(d, "Segunda"))


def test_conta_inativa_entra_e_ativar_com_outra_ativa_e_recusado(make_env):
    with make_env("A") as env:
        d = _diario(env, "INFA2")
        env.conn.execute("UPDATE infinitepay_config SET ativo = false WHERE company_id = %s", (env.company_id,))
        primeira = env["infinitepay.config"].create(_vals(d, "Ativa"))
        reserva = env["infinitepay.config"].create(_vals(d, "Reserva", ativo=False))
        with pytest.raises(ValueError, match="desmarque Ativo"):
            reserva.write({"ativo": True})
        primeira.write({"ativo": False})
        reserva.write({"ativo": True})                      # com a anterior desativada, pode
        primeira.write({"nome": "Ativa (antiga)"})          # editar a inativa sem mexer em ativo continua livre

