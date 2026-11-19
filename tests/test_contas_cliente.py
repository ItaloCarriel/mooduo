"""Contas do cliente: a regra de automação abre recebimento e pagamento na empresa certa."""

import xml.etree.ElementTree as ET

import pytest

from mooduo.addons.mooduo_financeiro.plano_padrao import aplicar
from mooduo.addons.mooduo_studio import automacao as AU
from mooduo.addons.mooduo_studio.regras_contas import MODULO, REGRA, preencher_existentes
from mooduo.orm import Filter
from mooduo.web.renderer import FormHelper


def _conta(env, pid):
    return env["fin.conta"].browse([pid])


def _pessoa(env, rec):
    # a regra grava as contas depois do insert; o retorno do create ainda não as tem
    return env["core.parceiro"].browse([rec.id])


def _numero(codigo, prefixo):
    assert codigo.startswith(prefixo + "."), codigo
    pedaco = codigo[len(prefixo) + 1 :]
    assert pedaco.isdigit() and len(pedaco) >= 4
    return int(pedaco)


def test_regra_abre_contas_no_grupo_da_empresa(make_env):
    with make_env("A") as env:
        aplicar(env)
        pessoa = _pessoa(env, env["core.parceiro"].create({"nome": "Padaria Central", "tipo_pessoa": "fisica"}))
        receber = _conta(env, pessoa.conta_recebimento_id)
        pagar = _conta(env, pessoa.conta_pagamento_id)
        assert receber.tipo == "asset_receivable" and receber.conciliavel
        assert pagar.tipo == "liability_payable" and pagar.conciliavel
        assert receber.nome == "PADARIA CENTRAL" and pagar.nome == "PADARIA CENTRAL"
        assert receber.company_id == env.company_id and pagar.company_id == env.company_id
        n1 = _numero(receber.codigo, "1.1.02.001")
        n2 = _numero(pagar.codigo, "2.1.01.001")
        assert n1 == n2
        grupo_c = env["fin.grupo_conta"].search(Filter.eq("prefixo_inicial", "1.1.02.001"))
        grupo_f = env["fin.grupo_conta"].search(Filter.eq("prefixo_inicial", "2.1.01.001"))
        assert receber.grupo_id == grupo_c.id and grupo_c.nome == "CLIENTES A RECEBER"
        assert pagar.grupo_id == grupo_f.id and grupo_f.nome == "FORNECEDORES"
        lista = FormHelper(env, type(env["core.parceiro"]), ET.fromstring("<form/>"), row={}, submitted=None,
                           names={}, active_company="")
        rec_opts = [lbl for _, lbl in lista.options("conta_recebimento_id")]
        pag_opts = [lbl for _, lbl in lista.options("conta_pagamento_id")]
        assert rec_opts and all(lbl.startswith("1.1.02.001.") for lbl in rec_opts)
        assert pag_opts and all(lbl.startswith("2.1.01.001.") for lbl in pag_opts)
        assert not any("DEVOLU" in lbl for lbl in rec_opts)
        assert not any("ALUGUEL" in lbl or "SALÁRIO" in lbl for lbl in pag_opts)
        outra = _pessoa(env, env["core.parceiro"].create({"nome": "Oficina Norte"}))
        assert _numero(_conta(env, outra.conta_recebimento_id).codigo, "1.1.02.001") == n1 + 1
        antes = pessoa.conta_recebimento_id
        pessoa.write({"telefone": "92911112222"})
        assert pessoa.conta_recebimento_id == antes
        juridica = _pessoa(env, env["core.parceiro"].create(
            {"tipo_pessoa": "juridica", "razao_social": "Empório Central Ltda"}))
        assert _conta(env, juridica.conta_recebimento_id).nome == "EMPÓRIO CENTRAL LTDA"
        manual_r = env["fin.conta"].create({
            "codigo": "1.1.02.001.0099", "nome": "MANUAL RECEBER", "tipo": "asset_receivable"})
        manual_p = env["fin.conta"].create({
            "codigo": "2.1.01.001.0099", "nome": "MANUAL PAGAR", "tipo": "liability_payable"})
        pronta = env["core.parceiro"].create({
            "nome": "Ja tem conta", "conta_recebimento_id": manual_r.id, "conta_pagamento_id": manual_p.id})
        assert pronta.conta_recebimento_id == manual_r.id and pronta.conta_pagamento_id == manual_p.id
        fora = env["fin.conta"].search(Filter.eq("codigo", "1.1.02.003.001"), limit=1)
        with pytest.raises(ValueError, match="conta de recebimento"):
            env["core.parceiro"].create({
                "nome": "Conta errada", "conta_recebimento_id": fora.id, "conta_pagamento_id": manual_p.id})
        compartilhada = _pessoa(env, env["core.parceiro"].create({"shared": True, "nome": "Grupo Silva"}))
        assert compartilhada.company_id is None
        assert _conta(env, compartilhada.conta_recebimento_id).company_id == env.company_id

        env.conn.execute("UPDATE studio_automation SET active = false WHERE module=%s AND name=%s", (MODULO, REGRA))
        AU._cache["auto"] = None
        try:
            sem = _pessoa(env, env["core.parceiro"].create({"nome": "Sem regra"}))
            assert sem.conta_recebimento_id is None and sem.conta_pagamento_id is None
            assert preencher_existentes(env) >= 1
            sem = _pessoa(env, sem)
            assert _conta(env, sem.conta_recebimento_id).codigo.startswith("1.1.02.001.")
            assert _conta(env, sem.conta_pagamento_id).codigo.startswith("2.1.01.001.")
        finally:
            AU._cache["auto"] = None

    with make_env("B") as env:
        aplicar(env)
        pessoa = _pessoa(env, env["core.parceiro"].create({"nome": "Cantina Isolada"}))
        conta = _conta(env, pessoa.conta_recebimento_id)
        assert conta.company_id == env.company_id
        assert conta.codigo.startswith("1.1.02.001.")
        assert env.conn.execute(
            "SELECT count(*) FROM fin_conta WHERE id=%s AND company_id=%s",
            (conta.id, env.company_id)).fetchone()[0] == 1
