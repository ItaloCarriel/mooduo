"""SM-43: preço, duração e comissão no cadastro do serviço do salão, usados no agendamento e na comanda."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal as D

import pytest

from mooduo.addons.mooduo_service.servico import OsErro, lancar_comissao
from mooduo.orm import Filter
from tests.test_salao_comissao import _como, _func, _usuario, salao  # noqa: F401


def _cli(env):
    return env["core.parceiro"].create({"nome": "Maria", "tipo_pessoa": "fisica", "eh_cliente": True})


def _tipo(env, codigo="salao_escova", **vals):
    t = env["svc.tipo"].search(Filter.eq("codigo", codigo), limit=1)
    if vals:
        t.write(vals)
    return env["svc.tipo"].browse([t.id])


def test_comanda_nasce_com_o_preco_e_a_comissao_do_servico(salao):  # noqa: F811
    env = salao
    tipo = _tipo(env, preco=D("80.00"), comissao_percentual=D("40"))
    ana = _func(env, comissao_extra_servico=30)
    os_ = env["svc.ordem"].create({"parceiro_id": _cli(env).id, "tipo_id": tipo.id, "funcionario_id": ana.id})
    itens = list(env["svc.item"].search(Filter.eq("ordem_id", os_.id)))
    assert len(itens) == 1
    it = itens[0]
    assert it.tipo == "servico" and it.descricao == tipo.nome and it.preco_unitario == D("80") and it.quantidade == 1
    assert it.comissao_percentual == D("40") and it.subtotal == D("80.00") and it.comissao_valor == D("32.00")
    assert env["svc.ordem"].browse([os_.id]).total_servico == D("80.00")
    lancar_comissao(env, os_)                                   # o % do serviço vale mais que o do cadastro
    assert env["svc.item"].browse([it.id]).comissao_percentual == D("40")


def test_sem_comissao_no_servico_vale_a_do_profissional(salao):  # noqa: F811
    env = salao
    tipo = _tipo(env, preco=D("50.00"))
    ana = _func(env, comissao_extra_servico=30)
    os_ = env["svc.ordem"].create({"parceiro_id": _cli(env).id, "tipo_id": tipo.id, "funcionario_id": ana.id})
    it = env["svc.item"].search(Filter.eq("ordem_id", os_.id), limit=1)
    assert it.comissao_percentual == 0
    lancar_comissao(env, os_)
    assert env["svc.item"].browse([it.id]).comissao_percentual == 30


def test_sem_preco_ou_com_itens_a_comanda_nao_ganha_linha(salao):  # noqa: F811
    env = salao
    tipo = _tipo(env)
    os_ = env["svc.ordem"].create({"parceiro_id": _cli(env).id, "tipo_id": tipo.id})
    assert env["svc.item"].search_count(Filter.eq("ordem_id", os_.id)) == 0
    tipo.write({"preco": D("70")})
    produto = env["core.produto"].create({"sku": "SRV-PR", "nome": "Hidratação", "preco_base": 10, "mao_de_obra": True})
    com_item = env["svc.ordem"].create({"parceiro_id": _cli(env).id, "tipo_id": tipo.id, "item_ids": [
        {"tipo": "servico", "produto_id": produto.id, "quantidade": 1, "preco_unitario": 99}]})
    assert [i.preco_unitario for i in env["svc.item"].search(Filter.eq("ordem_id", com_item.id))] == [D("99")]


def test_recepcao_abre_a_comanda_com_o_preco_mas_nao_muda_a_comissao_do_servico(salao):  # noqa: F811
    env = salao
    tipo = _tipo(env, preco=D("60"), comissao_percentual=D("25"))
    rec = _usuario(env, "rec.pr", "Recepção")
    e = _como(env, rec)
    os_ = e["svc.ordem"].create({"parceiro_id": _cli(env).id, "tipo_id": tipo.id})
    it = env["svc.item"].search(Filter.eq("ordem_id", os_.id), limit=1)
    assert it.preco_unitario == D("60") and it.comissao_percentual == D("25")
    with pytest.raises(OsErro, match="Só o gerente"):
        e["svc.tipo"].browse([tipo.id]).write({"comissao_percentual": D("90")})


def test_agendamento_mostra_valor_previsto_e_gerar_atendimento_leva_o_preco(salao):  # noqa: F811
    from mooduo.addons.mooduo_service import agenda as AG

    env = salao
    tipo = _tipo(env, preco=D("45"), duracao_min=45)
    ana = _func(env)
    ini = dt.datetime(2031, 5, 5, 9, 0)
    ag = env["svc.agendamento"].create({"tipo_id": tipo.id, "tecnico_id": ana.id, "inicio": ini, "cliente_id": _cli(env).id})
    ag = env["svc.agendamento"].browse([ag.id])
    assert ag.fim.replace(tzinfo=None) == ini + dt.timedelta(minutes=45) and ag.preco_previsto == D("45")
    os_ = AG.gerar_os(env, ag)
    assert [i.preco_unitario for i in env["svc.item"].search(Filter.eq("ordem_id", os_.id))] == [D("45")]


def test_outros_ramos_nao_ganham_linha_automatica(make_env):
    from mooduo.addons.mooduo_service import servico as S
    from mooduo.addons.mooduo_settings.models import set_values

    with make_env("A") as env:
        set_values(env, {"servicos.tipo_padrao": "oficina"})
        S.garantir_tipos(env)
        tipo = env["svc.tipo"].create({"codigo": "x_preco", "nome": "Revisão", "preco": D("100")})
        veic = env["svc.veiculo"].create({"placa": "ABC1D23", "cliente_id": _cli(env).id}) if "svc.veiculo" in env else None
        vals = {"parceiro_id": _cli(env).id, "tipo_id": tipo.id, "defeito": "Barulho"}
        if veic:
            vals["veiculo_id"] = veic.id
        os_ = env["svc.ordem"].create(vals)
        assert env["svc.item"].search_count(Filter.eq("ordem_id", os_.id)) == 0


def test_telas_do_servico_mostram_preco_e_comissao():
    from mooduo.views import resolve
    from mooduo import db
    from mooduo.web.renderer import podar_grupos

    with db.init_pool().connection() as conn:
        tipo, _p, _e = resolve(conn, "svc.tipo", "form", ramo="salao")
        oficina, _p, _e = resolve(conn, "svc.tipo", "form", ramo="oficina")
        lista, _p, _e = resolve(conn, "svc.tipo", "list", ramo="barbearia")
        ag, _p, _e = resolve(conn, "svc.agendamento", "form", ramo="salao")
    nomes = lambda r: [f.get("name") for f in r.iter("field")]  # noqa: E731
    assert "preco" in nomes(tipo) and "preco" not in nomes(oficina) and "preco" in nomes(lista) and "duracao_min" in nomes(lista)
    assert "preco_previsto" in nomes(ag)
    pode = podar_grupos(tipo, {"comissao": True})
    assert [f.get("readonly") for f in pode.iter("field") if f.get("name") == "comissao_percentual"] == [None]
