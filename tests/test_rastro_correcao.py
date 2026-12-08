"""Plano A Pagar/A Receber, etapa 2: correção dos títulos antigos (``python -m mooduo contabil titulos``), com reverso."""

from __future__ import annotations

import types
from decimal import Decimal as D

from mooduo.addons.mooduo_fatura import devolucao as DV
from mooduo.addons.mooduo_fatura import rastro_titulos as RT
from mooduo.addons.mooduo_fatura import servico as F
from mooduo.orm import Filter
from tests.test_devolucao_modulos import _linha, _venda


def _args(aplicar=True):
    return types.SimpleNamespace(aplicar=aplicar, por="teste")


def test_correcao_grava_rastro_da_devolucao_antiga_e_reverte_sem_apagar(make_env):
    with make_env("A") as env:
        fat, _p, _c = _venda(env)
        dev = DV.devolver(env, fat.id, {_linha(env, fat): "3"}, "Produto com defeito")
        # devolução antiga: abateu o pago sem baixa (simulado marcando as baixas como estornadas)
        env.conn.execute("UPDATE fin_parcela_baixa SET estornada = true WHERE pagamento_id = %s", (dev.id,))
        doc = RT.corrigir(env, env.company_id, _args())
        assert doc["baixas_de_devolucao"] == 2 and not doc["devolucoes_parciais"]
        vivas = list(env["fin.parcela_baixa"].search(Filter.and_(Filter.eq("pagamento_id", dev.id),
                                                                 Filter.eq("estornada", False)), limit=10))
        assert sorted(b.valor for b in vivas) == [D("30.00"), D("30.00")]
        assert RT.corrigir(env, env.company_id, _args())["baixas_de_devolucao"] == 0      # idempotente
        rev = RT.reverter(env, env.company_id, _args())
        assert rev["baixas_estornadas"] == 2
        assert env["fin.parcela_baixa"].search_count(Filter.eq("pagamento_id", dev.id)) == 4  # nada apagado
        [orig] = env["fin.parcela"].search(Filter.eq("movimento_id", fat.id))
        assert orig.pago == D("30.00")                                                         # o pago nunca mudou


def test_correcao_devolve_o_valor_da_parcela_de_crediario_reduzida_e_reverte(make_env):
    import pytest

    from mooduo.addons.mooduo_pos_retail import servico as S
    from tests.test_pdv_fluxo import _forma, _loja, _venda_com_itens
    from tests.test_pdv_fluxo import _produto as _produto_pdv

    with make_env("A") as env:
        if "movimento_id" not in env["pos.venda"]._fields:
            pytest.skip("venda do PDV ainda não vira fatura nesta versão")
        pix, cred = _forma(env, "pix", "PIX"), _forma(env, "crediario", "Crediário (loja)")
        cliente = env["core.parceiro"].create({"nome": "Cliente crediário antigo"})
        caixa, _s, _p = _loja(env)
        venda = _venda_com_itens(env, caixa, (_produto_pdv(env), 2))                        # 20,00
        S.definir_cliente(env, venda.id, cliente.id)
        S.finalizar(env, venda.id, [{"forma_id": pix.id, "valor": "5.00"}, {"forma_id": cred.id, "valor": "15.00"}],
                    ignorar_bloqueio=True)
        fatura_id = env["pos.venda"].browse([venda.id]).movimento_id
        [p] = env["fin.parcela"].search(Filter.eq("movimento_id", fatura_id), limit=5)
        # como a regra antiga deixava: valor reduzido pelo que foi pago no caixa, sem baixa
        env.conn.execute("UPDATE fin_parcela_baixa SET estornada = true WHERE parcela_id = %s", (p.id,))
        with F.permitir_valor_de_parcela_lancada():                                         # o comando libera assim
            p.write({"valor": D("15.00"), "pago": D("0")})
        with F.permitir_valor_de_parcela_lancada():
            doc = RT.corrigir(env, env.company_id, _args())
        assert len(doc["crediario_pdv"]) == 1
        p = env["fin.parcela"].browse([p.id])
        assert (p.valor, p.pago, p.saldo, p.situacao) == (D("20.00"), D("5.00"), D("15.00"), "aberta")
        assert RT.corrigir(env, env.company_id, _args())["crediario_pdv"] == []              # idempotente
        with F.permitir_valor_de_parcela_lancada():
            RT.reverter(env, env.company_id, _args())
        p = env["fin.parcela"].browse([p.id])
        assert (p.valor, p.pago, p.saldo) == (D("15.00"), D("0"), D("15.00"))
