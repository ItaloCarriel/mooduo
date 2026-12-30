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
