"""SM-43: ficha da cliente do salão (anamnese, alergias, preferências, fotos e histórico de atendimentos)."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal as D

import pytest

from mooduo.addons.mooduo_service import balcao as BL
from mooduo.addons.mooduo_service import ficha as FH
from mooduo.addons.mooduo_service.servico import OsErro
from mooduo.orm import Filter
from tests.test_salao_comissao import _func, _usuario, salao  # noqa: F401
from tests.test_salao_pagamento import _forma
from tests.test_salao_servico import _tipo

PNG = (b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89"
       b"\x00\x00\x00\rIDATx\x9cc\xf8\xff\xff?\x00\x05\xfe\x02\xfe\xa7\x9a\xa0\xa0\x00\x00\x00\x00IEND\xaeB`\x82")


def _cliente(env, **kw):
    return env["core.parceiro"].create({"nome": "Maria Ficha", "tipo_pessoa": "fisica", "eh_cliente": True, **kw})


def test_campos_da_ficha_gravam_e_leem_no_cadastro(salao):  # noqa: F811
    env = salao
    c = _cliente(env, salao_alergias="Amônia", salao_anamnese="Química há 6 meses",
                 salao_preferencias="Café sem açúcar")
    c = env["core.parceiro"].browse([c.id])
    assert (c.salao_alergias, c.salao_anamnese, c.salao_preferencias) == (
        "Amônia", "Química há 6 meses", "Café sem açúcar")
    assert c.atendimentos_qtd == 0


def test_ficha_reune_historico_proximos_horarios_e_fotos(salao):  # noqa: F811
    env = salao
    cliente = _cliente(env, salao_alergias=" Amônia ", telefone="(92) 98888-0000")
    pro = _func(env, nome="Ana Ficha")
    tipo = _tipo(env, preco=D("120"))
    u = _usuario(env, "rec.fh", "Recepção").id
    BL.abrir_caixa(env, u, 0)
    pix = _forma(env, "pix", "PIX")
    paga = env["svc.ordem"].create({"parceiro_id": cliente.id, "tipo_id": tipo.id, "funcionario_id": pro.id})
    BL.receber_no_balcao(env, paga.id, [(pix.id, "120.00")], u)
    aberta = env["svc.ordem"].create({"parceiro_id": cliente.id, "tipo_id": tipo.id, "funcionario_id": pro.id})
    outra = env["svc.ordem"].create({"parceiro_id": _cliente(env, nome="Outra Pessoa").id, "tipo_id": tipo.id})
    env["svc.anexo"].create({"ordem_id": paga.id, "tipo": "foto", "nome": "antes.png", "legenda": "Antes",
                             "mime": "image/png", "arquivo": PNG})
    env["svc.anexo"].create({"ordem_id": outra.id, "tipo": "foto", "nome": "outra.png", "mime": "image/png",
                             "arquivo": PNG})
    env["svc.anexo"].create({"ordem_id": paga.id, "tipo": "documento", "nome": "termo.pdf",
                             "mime": "application/pdf", "arquivo": b"%PDF"})
    futuro = env["svc.agendamento"].create({"tipo_id": tipo.id, "tecnico_id": pro.id, "cliente_id": cliente.id,
                                            "inicio": dt.datetime(2031, 3, 3, 15, 0)})
    env["svc.agendamento"].create({"tipo_id": tipo.id, "tecnico_id": pro.id, "cliente_id": cliente.id,
                                   "inicio": dt.datetime(2020, 3, 3, 15, 0)})        # passado: não é "próximo"
    f = FH.ficha_da_cliente(env, cliente.id)
    assert f["nome"] == "Maria Ficha" and f["alergias"] == "Amônia" and f["telefone"] == "(92) 98888-0000"
    assert f["resumo"]["atendimentos"] == 2 and f["resumo"]["pagos"] == 1
    assert f["resumo"]["gasto"] == D("120.00") and f["resumo"]["ticket"] == D("120.00") and f["resumo"]["ultima"]
    assert {h["id"] for h in f["historico"]} == {paga.id, aberta.id}
    h_paga = next(h for h in f["historico"] if h["id"] == paga.id)
    assert h_paga["estado"] == "fechada" and h_paga["total"] == D("120.00") and h_paga["profissional"] == "Ana Ficha"
    assert tipo.nome in h_paga["servicos"]
    assert [p["id"] for p in f["proximos"]] == [futuro.id] and f["proximos"][0]["profissional"] == "Ana Ficha"
    assert len(f["fotos"]) == 1 and f["fotos"][0]["legenda"] == "Antes" and f["fotos"][0]["ordem"] == paga.nome
    assert env["core.parceiro"].browse([cliente.id]).atendimentos_qtd == 2


def test_ficha_com_filtro_de_ordens_e_cliente_inexistente(salao):  # noqa: F811
    env = salao
    cliente = _cliente(env)
    tipo = _tipo(env, preco=D("50"))
    a = env["svc.ordem"].create({"parceiro_id": cliente.id, "tipo_id": tipo.id})
    env["svc.ordem"].create({"parceiro_id": cliente.id, "tipo_id": tipo.id})
    f = FH.ficha_da_cliente(env, cliente.id, Filter.eq("id", a.id))
    assert [h["id"] for h in f["historico"]] == [a.id]
    with pytest.raises(OsErro, match="não encontrada"):
        FH.ficha_da_cliente(env, "00000000-0000-0000-0000-000000000000")


@pytest.mark.parametrize("ramo", ("salao", "barbearia"))
def test_cadastro_da_cliente_tem_a_aba_ficha_so_no_salao(ramo):
    from tests.test_salao_bugs import _arch, _campos, _paginas

    raiz = _arch("core.parceiro", "form", ramo, "mooduo_clientes.pessoa_fisica_form")
    assert "ficha_salao" in _paginas(raiz)
    assert {"salao_alergias", "salao_anamnese", "salao_preferencias", "atendimentos_qtd"} <= _campos(raiz)
    outro = _arch("core.parceiro", "form", "oficina", "mooduo_clientes.pessoa_fisica_form")
    assert "ficha_salao" not in _paginas(outro) and "atendimentos_qtd" not in _campos(outro)
