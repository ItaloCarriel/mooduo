"""Logística do frete: roteirização, tabela de frete, pedágio e vale, rastreamento.

As funções puras são testadas sem banco; as de viagem usam o ORM com a transação desfeita no final (``make_env``).
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal as D

import pytest

from mooduo.addons.mooduo_frete import logistica as L
from mooduo.orm import Filter

from .test_frete import preparar

AGORA = dt.datetime(2026, 12, 2, 10, 0, tzinfo=dt.timezone.utc)


# --------------------------------------------------------------------------- puro
def test_roteirizar_vai_ao_vizinho_mais_proximo_e_soma_os_trechos():
    trechos = {("A", "B"): (D("100"), D("2")), ("B", "C"): (D("50"), D("1")), ("A", "C"): (D("300"), D("5"))}
    rota = L.roteirizar("A", ["C", "B"], trechos)
    assert rota.ordem == ["B", "C"]
    assert rota.km == D("150.00") and rota.horas == D("3.00")
    assert rota.completa


def test_roteirizar_avisa_trecho_faltante_sem_inventar_distancia():
    rota = L.roteirizar("A", ["B", "C"], {("A", "B"): (D("100"), D("2"))})
    assert rota.ordem == ["B", "C"]
    assert rota.km == D("100.00")
    assert rota.faltantes == [("B", "C")] and not rota.completa


def test_roteirizar_recusa_parada_repetida_ou_origem_na_lista():
    with pytest.raises(L.LogisticaErro):
        L.roteirizar("A", ["B", "B"], {})
    with pytest.raises(L.LogisticaErro):
        L.roteirizar("A", ["A", "B"], {})


def test_linha_mais_especifica_ganha_e_precificar_respeita_o_minimo():
    geral = L.Linha(origem_id=None, destino_id=None, destino_uf="AC", valor_fixo=D("100"), valor_km=D("2"))
    especifica = L.Linha(origem_id="PVH", destino_id="RBR", destino_uf=None, valor_fixo=D("50"), valor_kg=D("0.10"),
                         valor_km=D("1"), minimo=D("400"))
    assert L.escolher_linha([geral, especifica], "PVH", "RBR", "AC") is especifica
    assert L.escolher_linha([geral, especifica], "OUTRA", "RBR2", "AC") is geral
    assert L.escolher_linha([especifica], "OUTRA", None, "AC") is None
    # 50 + 100kg*0,10 + 600km*1 = 660
    assert L.precificar(especifica, D("100"), D("600")) == D("660.00")
    # abaixo do mínimo: vale o mínimo
    assert L.precificar(especifica, D("0"), D("10")) == D("400.00")


def test_pedagio_soma_praças_e_cobra_eixo_extra():
    pracas = [L.Praca("P1", D("10"), D("5")), L.Praca("P2", D("20"), D("5"))]
    assert L.pedagio(pracas, 2) == D("30.00")
    # 5 eixos = 3 extras: P1 10+3×5 = 25; P2 20+3×5 = 35; total 60
    assert L.pedagio(pracas, 5) == D("60.00")
    with pytest.raises(L.LogisticaErro):
        L.pedagio(pracas, 1)


def test_eixos_da_combinacao_recusa_codigo_desconhecido():
    assert L.eixos_da_combinacao(["04", "06"]) == 7
    with pytest.raises(L.LogisticaErro):
        L.eixos_da_combinacao(["99"])


def test_posicao_valida_coordenadas_evento_e_momento():
    assert L.validar_posicao("-8.76", "-63.9") == (D("-8.760000"), D("-63.900000"))
    with pytest.raises(L.LogisticaErro):
        L.validar_posicao("91", "0")
    with pytest.raises(L.LogisticaErro):
        L.validar_posicao("x", "0")
    assert L.validar_evento(None) == "posicao"
    with pytest.raises(L.LogisticaErro):
        L.validar_evento("tchau")
    assert L.momento_ou_agora(None, AGORA) == AGORA
    assert L.momento_ou_agora("2026-12-02T09:30:00Z", AGORA).hour == 9
    with pytest.raises(L.LogisticaErro):
        L.momento_ou_agora("2026-12-03T10:00:00Z", AGORA)


def test_operadora_sem_adaptador_avisa_que_nao_esta_configurada():
    with pytest.raises(L.OperadoraNaoConfigurada):
        L.operadora("nao-existe")


# --------------------------------------------------------------------------- com banco
def _cidade(env, codigo):
    c = env["clientes.cidade"].search(Filter.eq("codigo_ibge", codigo), limit=1)
    assert c, f"cidade {codigo} precisa estar carregada"
    return c


def test_tabela_de_frete_escolhe_a_linha_e_calcula(make_env):
    with make_env("A") as env:
        pvh, rbr = _cidade(env, "1100205"), _cidade(env, "1200401")
        tabela = env["frete.tabela"].create({
            "nome": "Tabela geral",
            "linha_ids": [
                ("create", {"destino_uf": "AC", "valor_fixo": D("100"), "valor_km": D("2")}),
                ("create", {"origem_cidade_id": pvh.id, "destino_cidade_id": rbr.id, "valor_fixo": D("50"),
                            "valor_kg": D("0.10"), "valor_km": D("1"), "minimo": D("400")}),
            ]})
        linhas = L.linhas_da_tabela(env, tabela.id)
        assert len(linhas) == 2
        escolhida = L.escolher_linha(linhas, str(pvh.id), str(rbr.id), "AC")
        assert escolhida.valor_kg == D("0.1000")
        assert L.precificar(escolhida, D("100"), D("600")) == D("660.00")
        assert L.trechos_da_empresa(env) == {}


def test_trechos_alimentam_a_roteirizacao(make_env):
    with make_env("A") as env:
        pvh, rbr = _cidade(env, "1100205"), _cidade(env, "1200401")
        env["frete.trecho"].create({"origem_cidade_id": pvh.id, "destino_cidade_id": rbr.id, "km": D("600"),
                                    "horas": D("11")})
        trechos = L.trechos_da_empresa(env)
        rota = L.roteirizar(str(pvh.id), [str(rbr.id)], trechos)
        assert rota.km == D("600.00") and rota.completa


def test_pedagio_da_viagem_estimado_e_compra_pela_operadora(make_env):
    with make_env("A") as env:
        v, tracao = preparar(env)                       # tração com eixos "04" = 3 eixos
        p1 = env["frete.praca"].create({"nome": "Praça 1", "rodovia": "BR-364", "tarifa_2_eixos": D("10"),
                                        "tarifa_eixo_extra": D("5")})
        p2 = env["frete.praca"].create({"nome": "Praça 2", "rodovia": "BR-364", "tarifa_2_eixos": D("20"),
                                        "tarifa_eixo_extra": D("5")})
        env["frete.viagem_praca"].create({"viagem_id": v.id, "praca_id": p1.id, "sequencia": 10})
        env["frete.viagem_praca"].create({"viagem_id": v.id, "praca_id": p2.id, "sequencia": 20})

        estimado = L.estimar_pedagio(env, v.id)
        assert estimado["eixos"] == 3 and estimado["valor"] == "40.00"

        with pytest.raises(L.OperadoraNaoConfigurada):
            L.comprar_vale(env, v.id, "sem-operadora")
        assert env["frete.vale_pedagio"].search(Filter.eq("viagem_id", v.id), limit=1).situacao == "estimado"

        class Fake(L.ValePedagioAdapter):
            codigo = "fake-teste"

            def comprar(self, *, viagem, valor, eixos, pracas):
                assert valor == D("40.00") and eixos == 3 and pracas == ["Praça 1", "Praça 2"]
                return L.CompraVale(numero="VP123", valor=valor, fornecedor_cnpj="12345678000195")

        L.registrar_operadora(Fake())
        try:
            L.comprar_vale(env, v.id, "fake-teste")
        finally:
            L._ADAPTADORES.pop("fake-teste", None)
        v2 = env["frete.viagem"].browse([v.id])
        assert v2.vale_numero == "VP123" and v2.vale_valor == D("40.00") and v2.vale_fornecedor == "12345678000195"
        vale = env["frete.vale_pedagio"].search(Filter.eq("viagem_id", v.id), limit=1)
        assert vale.situacao == "comprado"
        with pytest.raises(L.LogisticaErro):
            L.estimar_pedagio(env, v.id)                # comprado: não recalcula por cima


def test_posicoes_so_entram_em_viagem_em_andamento(make_env):
    with make_env("A") as env:
        v, tracao = preparar(env)
        with pytest.raises(L.LogisticaErro):
            L.registrar_posicao(env, v.id, latitude="-8.7", longitude="-63.9", agora=AGORA)
        v.write({"estado": "emitida"})
        r = L.registrar_posicao(env, v.id, latitude="-8.7", longitude="-63.9", velocidade="72",
                                evento="saida", origem="rastreador", agora=AGORA)
        assert r["latitude"] == "-8.700000"
        assert env["frete.posicao"].search_count(Filter.eq("viagem_id", v.id)) == 1
        posicao = env["frete.posicao"].search(Filter.eq("viagem_id", v.id), limit=1)
        assert posicao.evento == "saida" and posicao.origem == "rastreador"
        achada = L.viagem_em_andamento_da_placa(env, tracao.placa)
        assert achada and achada.id == v.id
        assert L.viagem_em_andamento_da_placa(env, "ZZZ0000") is None
