"""Cancelamento da OS: autoridade, releitura e isolamento da ação."""
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from mooduo.orm import AccessError
from mooduo.orm import cancelar_servico_lab as C


@pytest.mark.parametrize("modo,direito,sistema,empresa,papel,revogado,estado,fatura,erro", [
    (False, False, True, False, False, False, "fechada", True, None),
    (True, False, False, True, True, False, "aberta", False, "permissão"),
    (True, True, True, True, True, False, "aberta", False, "permissão"),
    (True, True, False, False, True, False, "aberta", False, "permissão"),
    (True, True, False, True, False, False, "aberta", False, "permissão"),
    (True, True, False, True, True, True, "aberta", False, "permissão"),
    (True, True, False, True, True, False, "fechada", False, "aberta"),
    (True, True, False, True, True, False, "aberta", True, "fatura"),
    (True, True, False, True, True, False, "aberta", False, None),
])
def test_cancelamento_releitura(monkeypatch, modo, direito, sistema, empresa, papel, revogado, estado, fatura, erro):
    from mooduo.orm import desconto_servico_lab as L

    env = NS(conn=object(), user_id="u", company_id="c", acesso=NS(_sistema=sistema))
    ordem = NS(id="o", company_id="c" if empresa else "x")
    atual = NS(id="o", company_id="c", estado=estado, movimento_id="f" if fatura else None,
               venda_id=None, estoque_baixado=False, equipamento_inativado=False)
    concessao = Mock(side_effect=[direito, not revogado])
    lock = Mock(return_value={"o": atual})
    monkeypatch.setattr(C, "modo_lab", lambda _: modo)
    monkeypatch.setattr(C, "cancelar_servico_parcial_no_lab", concessao)
    monkeypatch.setattr(C, "_papel", lambda _: papel)
    monkeypatch.setattr(L, "_pais", lock)
    if erro:
        with pytest.raises(AccessError, match=erro):
            C.validar_cancelamento(env, ordem)
    else:
        assert C.validar_cancelamento(env, ordem) is (atual if modo else ordem)
    if modo and direito and not sistema and empresa and papel:
        lock.assert_called_once_with(env, {"o"})
        assert concessao.call_count == 2
    else:
        lock.assert_not_called()
    if not modo:
        concessao.assert_not_called()


def test_acao_nega_antes_da_justificativa_e_situacao(monkeypatch):
    from mooduo.addons.mooduo_service import servico as S

    ordem = NS(id="o")
    env = {"svc.ordem": NS(browse=lambda _: ordem)}
    guarda = Mock(side_effect=AccessError("sem permissão"))
    justificativa = Mock(side_effect=AssertionError("não executar"))
    situacao = Mock(side_effect=AssertionError("não executar"))
    monkeypatch.setattr(C, "validar_cancelamento", guarda)
    monkeypatch.setattr(S, "_justificativa_os", justificativa)
    monkeypatch.setattr(S, "situacao", situacao)
    with pytest.raises(AccessError, match="permissão"):
        S.cancelar(env, ordem)
    guarda.assert_called_once_with(env, ordem)
    justificativa.assert_not_called()
    situacao.assert_not_called()


def test_escrita_direta_revalida_lote(monkeypatch):
    from mooduo.orm import desconto_servico_lab as L

    env = NS(user_id="u", company_id="c", acesso=NS(_sistema=False))
    a = NS(id="a", company_id="c", estado="aberta", movimento_id=None,
           venda_id=None, estoque_baixado=False, equipamento_inativado=False)
    b = NS(**dict(vars(a), id="b", movimento_id="f"))
    model = NS(env=env, ids=["a", "b"], browse=Mock())
    monkeypatch.setattr(C, "_autoridade", lambda _: True)
    monkeypatch.setattr(L, "_pais", lambda *_: {"a": a, "b": b})
    with pytest.raises(AccessError, match="fatura"):
        C.validar_estado_cancelado(model, {"estado": "cancelada", "movimento_id": None})
    model.browse.assert_not_called()
    b.movimento_id = None
    with pytest.raises(AccessError, match="permissão"):
        C.validar_estado_cancelado(model, {"estado": "cancelada", "company_id": "x"})
    with pytest.raises(AccessError, match="Use a ação"):
        C.validar_estado_cancelado(model, {"estado": "cancelada"})



def test_origem_exata_e_fase(monkeypatch):
    from mooduo.orm import desconto_servico_lab as L

    sit = NS(id="s", fase="cancelada", codigo="cancelada", company_id="c", ativo=True,
             tipo_id=None, ao_concluir=False)

    class Env(NS):
        def __getitem__(self, key):
            assert key == "svc.situacao"
            return NS(browse=lambda _: sit)

    env = Env(conn=object(), user_id="u", company_id="c", acesso=NS(_sistema=False))
    ordem = NS(id="o", company_id="c", estado="aberta", movimento_id=None,
               venda_id=None, estoque_baixado=False, equipamento_inativado=False)
    model = NS(env=env, ids=["o"], browse=Mock())
    monkeypatch.setattr(C, "modo_lab", lambda _: True)
    monkeypatch.setattr(C, "_autoridade", lambda _: True)
    monkeypatch.setattr(C, "fase_cancelada", lambda env, vals: vals.get("situacao_id") == "s")
    monkeypatch.setattr(L, "_pais", lambda *_: {"o": ordem})
    dados = {"estado": "cancelada", "situacao_id": "s"}
    with pytest.raises(AccessError, match="Use a ação"):
        C.validar_estado_cancelado(model, dados)
    with C.escrita_da_acao(env, ordem, sit, data_situacao="hoje"):
        assert C.validar_estado_cancelado(model, dados) is model.browse.return_value
        assert C.validar_estado_cancelado(model, dict(dados, data_situacao="hoje")) is model.browse.return_value
        for v in ({}, {"estado": "aberta"}, dict(dados, data_situacao="ontem"),
                  dict(dados, orcamento_enviado=True)):
            with pytest.raises(AccessError, match="Use a ação"):
                C.validar_estado_cancelado(model, v)
        for nome, novo in (("ativo", False), ("company_id", "x"), ("ao_concluir", True),
                           ("tipo_id", "tipo"), ("codigo", "outra")):
            anterior = getattr(sit, nome)
            setattr(sit, nome, novo)
            with pytest.raises(AccessError, match="Use a ação"):
                C.validar_estado_cancelado(model, dados)
            setattr(sit, nome, anterior)
        for campo in ("venda_id", "estoque_baixado", "equipamento_inativado"):
            anterior = getattr(ordem, campo)
            setattr(ordem, campo, True)
            with pytest.raises(AccessError, match="venda ou estoque"):
                C.validar_estado_cancelado(model, dados)
            setattr(ordem, campo, anterior)
        with pytest.raises(AccessError, match="Use a ação"):
            C.validar_estado_cancelado(model, {"estado": "aberta", "situacao_id": "s"})
        with pytest.raises(AccessError, match="Use a ação"):
            C.validar_estado_cancelado(model, {"estado": "cancelada", "situacao_id": "outra"})
        with pytest.raises(AccessError, match="Use a ação"):
            C.validar_estado_cancelado(model, {"situacao_id": "s"})
        with pytest.raises(AccessError, match="Use a ação"):
            with C.escrita_da_acao(env, ordem, sit):
                pass
    assert C._ORIGEM.get() is None
    with pytest.raises(AccessError, match="Use a ação"):
        C.validar_estado_cancelado(model, dados)


@pytest.mark.parametrize("direito,empresa,papel,revogado,fatura,erro", [
    (False, True, True, False, False, "permissão"),
    (True, False, True, False, False, "permissão"),
    (True, True, False, False, False, "permissão"),
    (True, True, True, True, False, "permissão"),
    (True, True, True, False, True, "financeiro"),
    (True, True, True, False, False, None),
])
def test_reabertura_releitura(monkeypatch, direito, empresa, papel, revogado, fatura, erro):
    from mooduo.orm import desconto_servico_lab as L

    env = NS(conn=object(), user_id="u", company_id="c", acesso=NS(_sistema=False))
    ordem = NS(id="o", company_id="c" if empresa else "x", estado="cancelada", movimento_id=None,
               venda_id=None, estoque_baixado=False, equipamento_inativado=False)
    atual = NS(**vars(ordem))
    atual.movimento_id = "f" if fatura else None
    lock = Mock(return_value={"o": atual})
    monkeypatch.setattr(C, "modo_lab", lambda _: True)
    monkeypatch.setattr(C, "reabrir_servico_parcial_no_lab", Mock(side_effect=[direito, not revogado]))
    monkeypatch.setattr(C, "_papel", lambda _: papel)
    monkeypatch.setattr(L, "_pais", lock)
    if erro:
        with pytest.raises(AccessError, match=erro):
            C.validar_reabertura(env, ordem)
    else:
        assert C.validar_reabertura(env, ordem) is atual
    if direito and empresa and papel:
        lock.assert_called_once_with(env, {"o"})
    else:
        lock.assert_not_called()


def test_reabrir_so_pela_acao_e_sem_alterar_vinculo(monkeypatch):
    from mooduo.orm import desconto_servico_lab as L

    sit = NS(id="s", codigo="aberta", fase="aberta", company_id="c", ativo=True,
             tipo_id=None, ao_concluir=False)

    class Env(NS):
        def __getitem__(self, key):
            assert key == "svc.situacao"
            return NS(browse=lambda _: sit)

    env = Env(conn=object(), user_id="u", company_id="c", acesso=NS(_sistema=False))
    ordem = NS(id="o", company_id="c", estado="cancelada", movimento_id=None,
               venda_id=None, estoque_baixado=False, equipamento_inativado=False)
    model = NS(env=env, ids=["o"], browse=Mock())
    monkeypatch.setattr(C, "modo_lab", lambda _: True)
    monkeypatch.setattr(C, "_autoridade_reabertura", lambda _: True)
    monkeypatch.setattr(C, "fase_cancelada", lambda *_: False)
    monkeypatch.setattr(L, "_pais", lambda *_: {"o": ordem})
    vals = {"estado": "aberta", "situacao_id": "s"}
    with pytest.raises(AccessError, match="Use a ação"):
        C.validar_estado_cancelado(model, vals)
    with C.escrita_da_reabertura(env, ordem, sit):
        assert C.validar_estado_cancelado(model, vals) is model.browse.return_value
        for v in ({}, {"estado": "aberta"}, {"situacao_id": "s"}, dict(vals, movimento_id=None),
                  dict(vals, situacao_id="outra")):
            with pytest.raises(AccessError, match="Use a ação"):
                C.validar_estado_cancelado(model, v)
        ordem.estado = "aberta"
        with pytest.raises(AccessError, match="Use a ação"):
            C.validar_estado_cancelado(model, vals)
        ordem.estado = "cancelada"
        sit.ao_concluir = True
        with pytest.raises(AccessError, match="Use a ação"):
            C.validar_estado_cancelado(model, vals)
        sit.ao_concluir = False
        sit.ativo = False
        with pytest.raises(AccessError, match="Use a ação"):
            C.validar_estado_cancelado(model, vals)
    assert C._REABERTURA.get() is None


def test_estorno_pendente_nega_antes_de_qualquer_efeito(monkeypatch):
    from mooduo.addons.mooduo_service import servico as S

    class Env(NS):
        def __getitem__(self, key):
            raise AssertionError(f"Não acessar modelo antes da revisão: {key}")

    env = Env(conn=object())
    monkeypatch.setattr(C, "modo_lab", lambda _: True)
    for nome in ("_justificativa_os", "estornar_movimento", "_devolver_estoque", "situacao"):
        monkeypatch.setattr(S, nome, Mock(side_effect=AssertionError("não executar")))
    with pytest.raises(AccessError, match="Estorno de ordem de serviço indisponível"):
        S.estornar(env, NS(id="o"), justificativa="Teste sintético")
    for nome in ("_justificativa_os", "estornar_movimento", "_devolver_estoque", "situacao"):
        getattr(S, nome).assert_not_called()
    monkeypatch.setattr(C, "modo_lab", lambda _: False)
    C.exigir_estorno_revisado(env)


@pytest.mark.parametrize("vals", [
    {"estado": "aberta"}, {"situacao_id": "aberta"},
    {"venda_id": None}, {"movimento_id": None},
    {"estoque_baixado": False}, {"equipamento_inativado": False},
    {"estado": "aberta", "movimento_id": None, "estoque_baixado": False},
])
def test_saida_fechada_e_vinculos_em_revisao(monkeypatch, vals):
    from mooduo.orm import desconto_servico_lab as L

    env = NS(company_id="c")
    aberta = NS(id="a", estado="aberta")
    fechada = NS(id="b", estado="fechada")
    model = NS(_name=L.ORDEM, env=env, ids=["a", "b"], browse=Mock())
    monkeypatch.setattr(L, "ativo", lambda _: True)
    monkeypatch.setattr(C, "fase_cancelada", lambda *_: False)
    lock = Mock(return_value={"a": aberta, "b": fechada})
    monkeypatch.setattr(L, "_pais", lock)
    with pytest.raises(AccessError, match="Estorno de ordem de serviço indisponível"):
        L.validar_mutacao(model, vals)
    lock.assert_called_once_with(env, {"a", "b"})
    model.browse.assert_not_called()


def test_vinculos_da_os_aberta_exigem_acao_nativa_no_lab(monkeypatch):
    from mooduo.orm import desconto_servico_lab as L

    from mooduo.orm import receber_servico_lab as R

    env = NS(company_id="c", conn=object())
    aberta = NS(id="a", estado="aberta")
    model = NS(_name=L.ORDEM, env=env, ids=["a"], browse=Mock())
    model.browse.return_value = model
    monkeypatch.setattr(L, "ativo", lambda _: True)
    monkeypatch.setattr(C, "fase_cancelada", lambda *_: False)
    monkeypatch.setattr(L, "_pais", lambda *_: {"a": aberta})
    monkeypatch.setattr(R, "modo_lab", lambda _: True)
    monkeypatch.setattr(R, "validar_entrada", lambda *_: aberta)
    vals = {"estoque_baixado": True}
    for dados in (vals, {"estado": "fechada"}, {"venda_id": None}, {"movimento_id": "m"},
                  {"equipamento_inativado": True}):
        with pytest.raises(AccessError, match="Use o recebimento"):
            L.validar_mutacao(model, dados)
    assert L.validar_mutacao(model, {"estado": "aberta"}) is model
    with R.escrita_da_acao(env, aberta, vals):
        assert L.validar_mutacao(model, vals) is model
        with pytest.raises(AccessError, match="Use o recebimento"):
            L.validar_mutacao(model, dict(vals, equipamento_inativado=True))
    with pytest.raises(AccessError, match="Use o recebimento"):
        L.validar_mutacao(model, vals)

@pytest.mark.parametrize("vals,fase,empresa,erro", [
    ({}, "aberta", "c", False),
    ({"estado": "aberta", "situacao_id": "s", "estoque_baixado": False}, "aberta", "c", False),
    ({"estado": "fechada"}, "aberta", "c", True),
    ({"estado": "cancelada"}, "aberta", "c", True),
    ({"estado": "aberta", "situacao_id": "s"}, "fechada", "c", True),
    ({"estado": "aberta", "situacao_id": "s"}, "cancelada", "c", True),
    ({"situacao_id": "s"}, "aberta", "outra", True),
    ({"situacao_id": "s"}, None, "c", True),
    ({"venda_id": "v"}, "aberta", "c", True),
    ({"movimento_id": "m"}, "aberta", "c", True),
    ({"estoque_baixado": True}, "aberta", "c", True),
    ({"equipamento_inativado": True}, "aberta", "c", True),
])
def test_criacao_os_sem_efeitos_preexistentes(vals, fase, empresa, erro):
    class Env(NS):
        def __getitem__(self, key):
            assert key == "svc.situacao"
            sit = NS(fase=fase, company_id=empresa) if fase else None
            return NS(browse=lambda _: sit)

    env = Env(company_id="c")
    if erro:
        with pytest.raises(AccessError, match="Crie a ordem aberta"):
            C.validar_criacao_aberta(env, vals)
    else:
        C.validar_criacao_aberta(env, vals)
