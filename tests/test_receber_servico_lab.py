"""Autoridade de entrada da OS: nenhuma fatura, dinheiro ou comissão real."""
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from mooduo.orm import AccessError
from mooduo.orm import receber_servico_lab as R


@pytest.mark.parametrize("modo,grant,sistema,empresa,papel,balcao,operador,revogado,erro", [
    (False, False, True, False, False, True, False, False, None),
    (True, False, False, True, True, False, True, False, "receber a ordem"),
    (True, True, True, True, True, False, True, False, "receber a ordem"),
    (True, True, False, False, True, False, True, False, "receber a ordem"),
    (True, True, False, True, False, False, True, False, "receber a ordem"),
    (True, True, False, True, True, True, False, False, "próprio usuário"),
    (True, True, False, True, True, False, True, True, "receber a ordem"),
    (True, True, False, True, True, False, True, False, None),
    (True, True, False, True, True, True, True, False, None),
])
def test_autoridade_entrada_e_releitura(monkeypatch, modo, grant, sistema, empresa, papel,
                                       balcao, operador, revogado, erro):
    from mooduo.addons.mooduo_service import acesso as A
    from mooduo.orm import desconto_servico_lab as L

    env = NS(conn=object(), user_id="u", company_id="c", acesso=NS(_sistema=sistema))
    ordem = NS(id="o", company_id="c" if empresa else "outra")
    atual = NS(id="o", company_id="c", estado="fechada")
    concedido = Mock(side_effect=[grant, not revogado])
    papel_nativo = Mock(return_value=papel)
    lock = Mock(return_value={"o": atual})
    monkeypatch.setattr(R, "modo_lab", lambda _conn: modo)
    monkeypatch.setattr(R, "receber_servico_parcial_no_lab", concedido)
    monkeypatch.setattr(A, "pode_receber_pagamento", papel_nativo)
    monkeypatch.setattr(L, "_pais", lock)
    if erro:
        with pytest.raises(AccessError, match=erro):
            R.validar_entrada(env, ordem, usuario_caixa="u" if operador else "outro", balcao=balcao)
    else:
        assert R.validar_entrada(env, ordem, usuario_caixa="u" if operador else "outro",
                                 balcao=balcao) is (atual if modo else ordem)
    if not modo:
        concedido.assert_not_called()
        papel_nativo.assert_not_called()
    if modo and grant and not sistema and empresa and papel and (not balcao or operador):
        lock.assert_called_once_with(env, {"o"})
        assert concedido.call_count == 2
    else:
        lock.assert_not_called()


def test_empresa_muda_depois_do_lock(monkeypatch):
    from mooduo.addons.mooduo_service import acesso as A
    from mooduo.orm import desconto_servico_lab as L

    env = NS(conn=object(), user_id="u", company_id="c", acesso=NS(_sistema=False))
    ordem = NS(id="o", company_id="c")
    monkeypatch.setattr(R, "modo_lab", lambda _conn: True)
    monkeypatch.setattr(R, "receber_servico_parcial_no_lab", lambda _env: True)
    monkeypatch.setattr(A, "pode_receber_pagamento", lambda _env: True)
    monkeypatch.setattr(L, "_pais", lambda *_: {"o": NS(id="o", company_id="outra")})
    with pytest.raises(AccessError, match="receber a ordem"):
        R.validar_entrada(env, ordem)


def test_efeitos_fechamento_escopo_exato(monkeypatch):
    class Env(NS):
        def __getitem__(self, key):
            assert key == "svc.situacao"
            return NS(browse=lambda ids: NS(id=ids[0], company_id="c", fase="fechada"))

    env = Env(conn=object(), company_id="c")
    ordem = NS(id="o", estado="aberta")
    model = NS(env=env, ids=["o"])
    vals = {"estado": "fechada", "situacao_id": "s", "venda_id": "v",
            "movimento_id": "m", "orcamento_enviado": True}
    pais = {"o": ordem}
    monkeypatch.setattr(R, "modo_lab", lambda _: True)
    autoridade = Mock(return_value=ordem)
    monkeypatch.setattr(R, "validar_entrada", autoridade)
    with pytest.raises(AccessError, match="Use o recebimento"):
        R.validar_escrita_aberta(model, vals, pais)
    with R.escrita_da_acao(env, ordem, vals, data_situacao="hoje"):
        R.validar_escrita_aberta(model, vals, pais)
        R.validar_escrita_aberta(model, dict(vals, data_situacao="hoje"), pais)
        for alterado in (dict(vals, movimento_id="outro"), dict(vals, data_situacao="ontem"),
                         dict(vals, equipamento_inativado=True), dict(vals, parceiro_id="outro"), {}):
            with pytest.raises(AccessError, match="Use o recebimento"):
                R.validar_escrita_aberta(model, alterado, pais)
        with pytest.raises(AccessError, match="Use o recebimento"):
            R.validar_escrita_aberta(NS(env=env, ids=["o", "p"]), vals, pais)
        with pytest.raises(AccessError, match="Use o recebimento"):
            R.validar_escrita_aberta(NS(env=Env(conn=env.conn, company_id="c"), ids=["o"]), vals, pais)
        autoridade.side_effect = AccessError("permissão revogada")
        with pytest.raises(AccessError, match="revogada"):
            R.validar_escrita_aberta(model, vals, pais)
    assert R._ORIGEM.get() is None


@pytest.mark.parametrize("flag,tem_servico,empresa_ordem,empresa_mov,vinculo,registra", [
    (False, True, "c", "c", "m", False),
    (True, False, "c", "c", "m", False),
    (True, True, "c", "c", "m", True),
    (True, True, "x", "c", "m", False),
    (True, True, "c", "x", "m", False),
    (True, True, "c", "c", "outro", False),
])
def test_recebimento_nao_concede_emissao_fiscal_automatica(
        monkeypatch, flag, tem_servico, empresa_ordem, empresa_mov, vinculo, registra):
    from mooduo.addons.mooduo_fiscal_br import faturamento, servico as F
    from mooduo.addons.mooduo_service import servico as S
    from mooduo.orm import operacoes as O

    env = NS(conn=NS(transaction=Mock(side_effect=AssertionError("não iniciar emissão"))), company_id="c")
    ordem = NS(id="o", company_id=empresa_ordem, movimento_id=vinculo, tem_servico=tem_servico)
    mov = NS(id="m", company_id=empresa_mov)
    monkeypatch.setattr(O, "modo_lab", lambda _: True)
    monkeypatch.setattr(S, "_tipo_da_ordem", lambda *_: NS(emite_nfse_automatica=flag))
    evento = Mock()
    emite = Mock(side_effect=AssertionError("não transmitir"))
    ambiente = Mock(side_effect=AssertionError("não consultar ambiente fiscal"))
    monkeypatch.setattr(S, "registrar_evento", evento)
    monkeypatch.setattr(faturamento, "emitir_fatura", emite)
    monkeypatch.setattr(F, "ambiente_configurado", ambiente)
    resultado = S.emitir_nfse_automatica(env, ordem, mov)
    if flag and tem_servico:
        assert "autorização fiscal ainda não validada" in resultado
    else:
        assert resultado is None
    if registra:
        evento.assert_called_once_with(env, "o", "nfse", resultado)
    else:
        evento.assert_not_called()
    emite.assert_not_called()
    ambiente.assert_not_called()
    env.conn.transaction.assert_not_called()


def test_conclusao_automatica_nao_contorna_autoridade_receber(monkeypatch):
    from contextlib import nullcontext

    from mooduo.addons.mooduo_service import servico as S
    from mooduo.orm import operacoes as O

    ordem = NS(id="o", estado="aberta")

    class Env(NS):
        def __getitem__(self, modelo):
            assert modelo == "svc.ordem"
            return NS(browse=lambda _ids: ordem)

    env = Env(conn=NS(transaction=nullcontext))
    monkeypatch.setattr(O, "modo_lab", lambda _: True)
    monkeypatch.setattr(S, "_tipo_da_ordem", lambda *_: NS(fatura_automatica=True))
    guarda = Mock(side_effect=AccessError("sem permissão para receber"))
    monkeypatch.setattr(R, "validar_entrada", guarda)
    for nome in ("_conta_servico", "confirmar_venda", "faturar_venda", "lancar",
                 "_baixar_estoque", "emitir_nfse_automatica"):
        monkeypatch.setattr(S, nome, Mock(side_effect=AssertionError("efeito proibido")))
    monkeypatch.setitem(S._CONCLUINDO, "ligado", False)
    with pytest.raises(AccessError, match="sem permissão"):
        S.concluir_automatico(env, ordem, NS(ao_concluir=True))
    guarda.assert_called_once_with(env, ordem)
    assert S._CONCLUINDO["ligado"] is False
    for nome in ("_conta_servico", "confirmar_venda", "faturar_venda", "lancar",
                 "_baixar_estoque", "emitir_nfse_automatica"):
        getattr(S, nome).assert_not_called()


def test_nfse_balcao_respeita_bloqueio_fiscal_lab(monkeypatch):
    from mooduo.addons.mooduo_fiscal_br import faturamento
    from mooduo.addons.mooduo_service import balcao as B, servico as S
    from mooduo.orm import operacoes as O

    ordem = NS(id="o", company_id="c", movimento_id="m", tem_servico=True)
    mov = NS(id="m", company_id="c")

    class Env(dict):
        conn = object()
        company_id = "c"

    env = Env({"svc.ordem": NS(browse=lambda _: ordem), "fin.movimento": NS(browse=lambda _: mov)})
    monkeypatch.setattr(O, "modo_lab", lambda _: True)
    monkeypatch.setattr(S, "_tipo_da_ordem", lambda *_: NS(emite_nfse_automatica=True))
    evento = Mock()
    emissor = Mock(side_effect=AssertionError("não transmitir pelo balcão"))
    monkeypatch.setattr(S, "registrar_evento", evento)
    monkeypatch.setattr(faturamento, "emitir_fatura", emissor)
    msg = B._nfse_depois_da_baixa(env, ordem.id)
    assert "autorização fiscal ainda não validada" in msg
    evento.assert_called_once_with(env, ordem.id, "nfse", msg)
    emissor.assert_not_called()
