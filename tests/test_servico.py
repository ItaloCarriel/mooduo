"""Ordem de serviço: orçamento separado e recebimento pela fatura de cliente."""

from __future__ import annotations

import uuid

from decimal import Decimal as D

import pytest
from fastapi.testclient import TestClient
from starlette.requests import Request

from mooduo.addons.mooduo_fatura import servico as F
from mooduo.addons.mooduo_service import servico as S
from mooduo.orm import Filter


def _cliente(env, nome="Cliente da oficina", documento=None):
    vals = {"nome": nome, "tipo_pessoa": "fisica", "eh_cliente": True}
    if documento:
        vals["cpf_cnpj"] = documento
    return env["core.parceiro"].create(vals)


def _produto(env, sku, **kw):
    return env["core.produto"].create({"sku": sku, "nome": f"Produto {sku}", "preco_base": D("10"), **kw})


def _os(env, cliente, **kw):
    vals = {"parceiro_id": cliente.id, "defeito": "Não liga", "atende": "equipamento", **kw}
    return env["svc.ordem"].create(vals)


def _req(qs: str) -> Request:
    return Request({"type": "http", "query_string": qs.encode(), "headers": [], "method": "GET", "path": "/servicos"})


def _partidas(env, mov):
    out = []
    for ln in env["fin.movimento_linha"].search(Filter.eq("movimento_id", mov.id), order="sequencia"):
        conta = env["fin.conta"].browse([ln.conta_id]) if ln.conta_id else None
        out.append((conta.codigo if conta else None, ln.debito or D("0"), ln.credito or D("0"), ln.tipo_linha))
    return out


def test_abrir_separa_peca_e_servico_e_acha_codigo_original(make_env):
    with make_env("A") as env:
        cli = _cliente(env)
        peca = _produto(env, "OS-PECA", codigo_original="ORIG-77", localizacao="Prateleira A")
        mao = _produto(env, "OS-MO", mao_de_obra=True, preco_base=D("30"))
        ordem = _os(env, cli, item_ids=[
            ("create", {"codigo": "ORIG-77", "quantidade": D("2"), "preco_unitario": D("10")}),
            ("create", {"produto_id": mao.id, "quantidade": D("1")}),
        ])
        ordem = env["svc.ordem"].browse([ordem.id])
        assert ordem.nome.startswith("OS/") and ordem.estado == "aberta"
        assert ordem.previsao_entrega > ordem.data_entrada
        itens = list(env["svc.item"].search(Filter.eq("ordem_id", ordem.id), order="sequencia"))
        assert itens[0].produto_id == peca.id and itens[0].tipo == "peca" and itens[0].localizacao == "Prateleira A"
        assert itens[1].tipo == "servico" and itens[1].preco_unitario == D("30")
        assert ordem.tem_peca and ordem.tem_servico
        assert ordem.subtotal_peca == D("20.00") and ordem.total_servico == D("30.00") and ordem.total == D("50.00")
        sit = env["svc.situacao"].search(Filter.eq("codigo", "aberta"), limit=1)
        assert sit and sit.cor


def test_desconto_respeita_o_teto_e_precadastro_obedece_a_configuracao(make_env):
    with make_env("A") as env:
        from mooduo.addons.mooduo_settings.models import set_values

        cli = _cliente(env, documento="12345678909")
        sem_doc = _cliente(env, nome="Pré-cadastro")
        set_values(env, {"servicos.desconto_max_peca": 10, "servicos.permite_precadastro": False})
        with pytest.raises(S.OsErro, match="Pré-cadastro"):
            _os(env, sem_doc)
        ordem = _os(env, cli)
        with pytest.raises(S.OsErro, match="máximo"):
            env["svc.item"].create({"ordem_id": ordem.id, "descricao": "Parafuso", "tipo": "peca",
                                    "quantidade": D("1"), "preco_unitario": D("10"), "desconto": D("50")})
        with pytest.raises(S.OsErro, match="máximo"):
            ordem.write({"desconto_peca": D("40")})
        ordem.write({"desconto_peca": D("10")})
        assert env["svc.ordem"].browse([ordem.id]).desconto_peca == D("10")


def test_receber_lanca_fatura_com_receita_de_peca_e_de_servico(make_env):
    with make_env("A") as env:
        from mooduo.addons.mooduo_entrada.importacao import saldo

        cli = _cliente(env, documento="12345678909")
        peca = _produto(env, "OS-ESTOQUE", valor_compra=D("4"))
        mao = _produto(env, "OS-MAO", mao_de_obra=True)
        ponto = env["estoque.ponto"].create({"nome": "Oficina", "padrao": True})
        ordem = _os(env, cli, desconto_peca=D("10"), item_ids=[
            ("create", {"produto_id": peca.id, "tipo": "peca", "quantidade": D("2"), "preco_unitario": D("10")}),
            ("create", {"produto_id": mao.id, "tipo": "servico", "quantidade": D("1"), "preco_unitario": D("30")}),
        ])
        mov = S.receber(env, ordem)
        assert mov.estado == "lancado" and mov.tipo == "venda" and mov.origem == ordem.nome
        assert mov.valor_total == D("48.00")
        ordem = env["svc.ordem"].browse([ordem.id])
        assert ordem.estado == "fechada" and ordem.movimento_id == mov.id
        por_conta = {}
        for codigo, debito, credito, _tipo in _partidas(env, mov):
            por_conta.setdefault(codigo, [D("0"), D("0")])
            por_conta[codigo][0] += debito
            por_conta[codigo][1] += credito
        assert por_conta["3.1.01.001.001"][1] == D("18.00")
        assert por_conta["3.1.01.002.001"][1] == D("30.00")
        assert sum(d for d, _c in por_conta.values()) == sum(c for _d, c in por_conta.values())
        assert saldo(env, peca.id, ponto.id) == D("-2")
        with pytest.raises(S.OsErro, match="fechada ou cancelada"):
            ordem.write({"defeito": "outro"})
        S.estornar(env, ordem)
        ordem = env["svc.ordem"].browse([ordem.id])
        assert ordem.estado == "aberta" and not ordem.movimento_id
        assert saldo(env, peca.id, ponto.id) == D("0")
        assert env["fin.movimento"].browse([mov.id]).estornado
        de_novo = S.receber(env, ordem)
        assert de_novo.id != mov.id and de_novo.estado == "lancado"


def test_equipamento_e_checklist_e_comissao(make_env):
    with make_env("A") as env:
        from mooduo.addons.mooduo_entrada.importacao import saldo
        from mooduo.addons.mooduo_settings.models import set_values

        cli = _cliente(env, documento="12345678909")
        func = env["core.parceiro"].create({
            "nome": "Técnico", "tipo_pessoa": "fisica", "eh_funcionario": True, "ativo": True,
            "comissao_extra_servico": D("10"),
        })
        prod = _produto(env, "OS-EQ", valor_compra=D("5"))
        env["estoque.ponto"].create({"nome": "Oficina", "padrao": True})
        equip = env["svc.equipamento"].create({
            "cliente_id": cli.id, "nome": "Gerador", "modelo": "G1", "placa": "ABC1D23",
            "marca": "Acme", "ano": 2019, "produto_id": prod.id,
        })
        set_values(env, {"servicos.equipamento_do_cadastro": True, "servicos.baixar_estoque_equipamento": True})
        with pytest.raises(S.OsErro, match="equipamento"):
            _os(env, cli)
        ordem = _os(env, cli, equipamento_id=equip.id, funcionario_id=func.id, item_ids=[
            ("create", {"descricao": "Mão de obra", "tipo": "servico", "quantidade": D("1"), "preco_unitario": D("80")}),
        ])
        ordem = env["svc.ordem"].browse([ordem.id])
        assert ordem.equipamento == "Gerador" and ordem.placa == "ABC1D23" and ordem.ano == 2019
        env["svc.checklist"].create({"descricao": "Óleo", "grupo": "Motor", "ativo": False})
        env["svc.checklist"].create({"descricao": "Filtro", "grupo": "Motor"})
        S.abrir_checklist(env, ordem)
        linhas = list(env["svc.ordem_check"].search(Filter.eq("ordem_id", ordem.id)))
        assert [ln.descricao for ln in linhas] == ["Filtro"]
        S.lancar_comissao(env, ordem)
        item = env["svc.item"].search(Filter.eq("ordem_id", ordem.id), limit=1)
        assert item.comissao_percentual == D("10") and item.comissao_valor == D("8.00")
        S.receber(env, ordem)
        assert not env["svc.equipamento"].browse([equip.id]).ativo
        assert saldo(env, prod.id) == D("-1")
        vazio = env["svc.ordem"].search(S.periodo(_req("de=2099-01-01&ate=2099-01-02&qual=entrada"), env), limit=10)
        assert not vazio


@pytest.fixture()
def web():
    from mooduo.web.app import app

    with TestClient(app) as c:
        yield c


def test_consulta_abre_a_ficha_e_o_periodo(web):
    web.post("/login", data={"login": "admin", "senha": "mooduo"})
    page = web.get("/servicos/novo")
    assert page.status_code == 200, page.text[:500]
    for texto in ("Defeito reclamado", "Orçamento", "Recebimento", "Checklist", "Serviço em campo", "Equipamento"):
        assert texto in page.text
    lista = web.get("/servicos?de=2099-01-01&ate=2099-01-02&qual=entrada")
    assert lista.status_code == 200
    assert "Filtrar período" in lista.text and "Data de entrada" in lista.text
    impressa = web.get("/servicos/listas/simples?de=2099-01-01&ate=2099-01-02")
    assert impressa.status_code == 200 and "Lista simples" in impressa.text
    assert "Nenhuma OS neste filtro." in impressa.text


def test_oficina_pede_veiculo_e_guarda_km_no_historico(make_env):
    with make_env("A") as env:
        cli = _cliente(env, nome="Dono do carro")
        with pytest.raises(S.OsErro, match="veículo"):
            _os(env, cli, atende="veiculo")
        veiculo = env["svc.veiculo"].create({
            "nome": "Civic", "placa": "ABC1D23", "modelo": "G10", "cliente_id": cli.id,
        })
        ordem = _os(env, cli, atende="veiculo", veiculo_id=veiculo.id, quilometragem=12000)
        ordem = env["svc.ordem"].browse([ordem.id])
        assert ordem.equipamento == "G10 ABC1D23" and ordem.placa == "ABC1D23" and ordem.modelo == "G10"
        log = env["svc.veiculo_km"].search(Filter.eq("ordem_id", ordem.id), limit=1)
        assert log and log.quilometragem == 12000
        ordem.write({"quilometragem": 12150})
        assert env["svc.veiculo_km"].browse([log.id]).quilometragem == 12150
        _os(env, cli, atende="veiculo", veiculo_id=veiculo.id, quilometragem=13000)
        assert env["svc.veiculo_km"].search_count(Filter.eq("veiculo_id", veiculo.id)) == 2


def test_item_puxa_codigo_de_barras_e_tipo_do_cadastro(make_env):
    with make_env("A") as env:
        cli = _cliente(env)
        S.garantir_servico_padrao(env)
        S.garantir_servico_padrao(env)                                   # só cria uma vez
        servicos = list(env["core.produto"].search(Filter.eq("sku", "SERVICOS")))
        assert len(servicos) == 1 and servicos[0].nome == "Serviços"
        peca = _produto(env, "OS-BAR", gtin="7891234567895")
        ordem = _os(env, cli, item_ids=[
            ("create", {"produto_id": peca.id, "tipo": "servico", "codigo": ""}),
            ("create", {"produto_id": servicos[0].id, "tipo": "peca"}),
        ])
        itens = list(env["svc.item"].search(Filter.eq("ordem_id", ordem.id), order="sequencia, id"))
        por_prod = {i.produto_id: i for i in itens}
        assert por_prod[peca.id].codigo == "7891234567895" and por_prod[peca.id].tipo == "peca"   # tipo 00 → peça
        assert por_prod[servicos[0].id].tipo == "servico"                                          # tipo 09 → serviço



def test_botoes_do_cabecalho_contam_fatura_e_notas_da_os(make_env):
    with make_env("A") as env:
        cli = _cliente(env, documento="12345678909")
        mao = _produto(env, "OS-BTN-MAO", mao_de_obra=True)
        env["estoque.ponto"].create({"nome": "Oficina botões", "padrao": True})
        ordem = _os(env, cli, item_ids=[
            ("create", {"produto_id": mao.id, "tipo": "servico", "quantidade": D("1"), "preco_unitario": D("30")})])
        o = env["svc.ordem"].browse([ordem.id])
        assert (o.faturas_qtd, o.nfse_qtd, o.nfe_qtd) == (0, 0, 0)     # aberta: nada ainda
        mov = S.receber(env, ordem)
        o = env["svc.ordem"].browse([ordem.id])
        assert (o.faturas_qtd, o.nfse_qtd, o.nfe_qtd) == (1, 0, 0)     # fatura, sem notas
        env["fiscal.emitido"].create({"documento": "nfse_nacional", "chave": "N" * 50, "ambiente": 2,
                                      "origem_modelo": "fin.movimento", "origem_id": str(mov.id)})
        env["fiscal.emitido"].create({"documento": "nfce", "chave": "C" * 44, "ambiente": 2,
                                      "origem_modelo": "fin.movimento", "origem_id": str(mov.id)})
        env["fiscal.emitido"].create({"documento": "nfse_nacional", "chave": "O" * 50, "ambiente": 2,
                                      "origem_modelo": "fin.movimento", "origem_id": str(uuid.uuid4())})
        o = env["svc.ordem"].browse([ordem.id])
        assert (o.faturas_qtd, o.nfse_qtd, o.nfe_qtd) == (1, 1, 1)     # a nota de outra fatura não conta


def test_so_servico_mostra_nfse_so_peca_mostra_nfe_e_mista_mostra_as_duas(make_env):
    with make_env("A") as env:
        cli = _cliente(env, documento="12345678909")
        tipo_servico = env["catalogo.tipo_produto"].search(Filter.eq("codigo", "09"), limit=1)
        mao = _produto(env, "OS-FLAG-MAO", tipo_produto=tipo_servico.id)   # tipo 09 = serviço (vai para a NFS-e)
        peca = _produto(env, "OS-FLAG-PECA", valor_compra=D("4"))
        env["estoque.ponto"].create({"nome": "Oficina flags", "padrao": True})
        linha_servico = ("create", {"produto_id": mao.id, "tipo": "servico", "quantidade": D("1"), "preco_unitario": D("30")})
        linha_peca = ("create", {"produto_id": peca.id, "tipo": "peca", "quantidade": D("1"), "preco_unitario": D("20")})

        so_servico = _os(env, cli, item_ids=[linha_servico])
        S.receber(env, so_servico)
        o = env["svc.ordem"].browse([so_servico.id])
        assert (o.nfse_disponivel, o.nfe_disponivel) == (True, False)

        so_peca = _os(env, cli, item_ids=[linha_peca])
        S.receber(env, so_peca)
        o = env["svc.ordem"].browse([so_peca.id])
        assert (o.nfse_disponivel, o.nfe_disponivel) == (False, True)

        mista = _os(env, cli, item_ids=[linha_servico, linha_peca])
        S.receber(env, mista)
        o = env["svc.ordem"].browse([mista.id])
        assert (o.nfse_disponivel, o.nfe_disponivel) == (True, True)
