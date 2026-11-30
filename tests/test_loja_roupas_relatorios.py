"""Loja de roupas, Fase C: histórico de compras do cliente, vendas por variação e curva ABC.

As vendas são faturas (``fin.movimento`` tipo venda) com linhas apontando para o produto da variação, como as que o PDV e o
pedido de venda geram. Situação, número e empresa são ajustados direto na tabela para montar cada cenário (lançada,
cancelada, estornada, de outra empresa) sem depender do plano de contas.
"""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal as D

import pytest

from mooduo.addons.mooduo_loja_roupas import relatorios as R
from mooduo.addons.mooduo_loja_roupas import servico as L

from .test_loja_roupas_fase_a import _modelo
from .test_loja_roupas_telas import _cliente, _segmento

DIA = dt.date(2026, 11, 10)


def _variacoes(env, referencia="REL"):
    """Modelo com Azul/Preto × P/M/G; devolve {(cor, tamanho): variação}."""
    modelo = _modelo(env, referencia=referencia)
    return modelo, {(v.cor, v.tamanho): v for v in L.gerar_variacoes(env, modelo.id)["criadas"]}


def _venda(env, parceiro, itens, *, data=DIA, estado="lancado", estornado=False, empresa=None):
    """Fatura de venda com ``itens`` [(variação, qtd, preço)] na situação pedida. Devolve o id."""
    mov = env["fin.movimento"].create({
        "tipo": "venda", "parceiro_id": parceiro.id, "data": data,
        "item_ids": [{"produto_id": v.produto_id, "quantidade": D(q), "preco_unitario": D(p), "tipo_linha": "produto",
                      "sequencia": (n + 1) * 10} for n, (v, q, p) in enumerate(itens)]})
    total = sum((D(q) * D(p) for _v, q, p in itens), D("0"))
    numero = "FAT/" + uuid.uuid4().hex[:8].upper()
    env.conn.execute("UPDATE fin_movimento SET estado=%s, estornado=%s, nome=%s, valor_total=%s WHERE id=%s",
                     (estado, estornado, numero, total, mov.id))
    if empresa:
        env.conn.execute("UPDATE fin_movimento SET company_id=%s WHERE id=%s", (empresa, mov.id))
        env.conn.execute("UPDATE fin_movimento_linha SET company_id=%s WHERE movimento_id=%s", (empresa, mov.id))
    return mov.id, numero


def _cliente_compartilhado(env, nome):
    return env["core.parceiro"].create({"nome": nome, "tipo_pessoa": "fisica", "eh_cliente": True, "shared": True})


# --------------------------------------------------------------------------- histórico do cliente
def test_historico_lista_so_a_empresa_ativa_e_ignora_cancelados(make_env, companies):
    with make_env("A", allowed="AB") as env:
        _m, var = _variacoes(env)
        cli = _cliente_compartilhado(env, "Cliente Histórico")
        outro = _cliente_compartilhado(env, "Outro Cliente")
        _id_ok, n_ok = _venda(env, cli, [(var[("Azul", "P")], 2, "49.90"), (var[("Preto", "G")], 1, "59.90")])
        _id_c, n_cancelada = _venda(env, cli, [(var[("Azul", "M")], 5, "49.90")], estado="cancelado")
        _id_e, n_estornada = _venda(env, cli, [(var[("Azul", "G")], 3, "49.90")], estornado=True)
        _id_b, n_outra = _venda(env, cli, [(var[("Preto", "P")], 4, "49.90")], empresa=companies["B"])
        _venda(env, outro, [(var[("Preto", "M")], 1, "49.90")])

        h = R.historico_do_cliente(env, cli.id)
        numeros = [v["numero"] for v in h["vendas"]]
        assert numeros == [n_ok]
        assert n_cancelada not in numeros and n_estornada not in numeros and n_outra not in numeros
        [venda] = h["vendas"]
        assert venda["data"] == DIA and venda["total"] == D("159.70") and venda["quantidade"] == D("3")
        itens = {(i["cor"], i["tamanho"]): i for i in venda["itens"]}
        assert set(itens) == {("Azul", "P"), ("Preto", "G")}
        assert itens[("Azul", "P")]["modelo"] == "Camiseta Básica" and itens[("Azul", "P")]["quantidade"] == D("2")
        assert itens[("Azul", "P")]["total"] == D("99.80") and itens[("Azul", "P")]["sku"] == "REL-AZUL-P"
        assert h["total"] == D("159.70")

        # a lista de clientes da loja: só quem tem venda válida nesta empresa
        nomes = {c["nome"]: c for c in R.clientes_com_compras(env)}
        assert nomes["Cliente Histórico"]["vendas"] == 1 and nomes["Cliente Histórico"]["total"] == D("159.70")
        assert "Outro Cliente" in nomes
        assert [c["nome"] for c in R.clientes_com_compras(env, "históri")] == ["Cliente Histórico"]


def test_historico_na_outra_empresa_mostra_so_a_venda_dela(make_env, companies):
    with make_env("A", allowed="AB") as env:
        _m, var = _variacoes(env, "RELB")
        cli = _cliente_compartilhado(env, "Cliente Duas Lojas")
        _venda(env, cli, [(var[("Azul", "P")], 1, "10.00")])
        _id_b, n_b = _venda(env, cli, [(var[("Preto", "P")], 2, "10.00")], empresa=companies["B"])
        env_b = type(env)(env.conn, user_id=None, company_id=companies["B"], company_ids=list(env.company_ids),
                          node_id=env.node_id, node_tag=env.node_tag)
        h = R.historico_do_cliente(env_b, cli.id)
        assert [v["numero"] for v in h["vendas"]] == [n_b]
        assert R.vendas_por_variacao(env_b, DIA, DIA) == []          # a linha da B aponta para variação da A: não conta


# --------------------------------------------------------------------------- curva ABC
def test_abc_classifica_pelo_acumulado():
    linhas = [{"sku": s, "valor": D(v)} for s, v in
              (("F", "2"), ("B", "30"), ("D", "5"), ("A", "50"), ("E", "3"), ("C", "10"))]
    out = R.classificar_abc(linhas)
    assert [r["sku"] for r in out] == ["A", "B", "C", "D", "E", "F"]
    assert [r["acumulado"] for r in out] == [D("50.00"), D("80.00"), D("90.00"), D("95.00"), D("98.00"), D("100.00")]
    assert [r["classe"] for r in out] == ["A", "A", "B", "B", "C", "C"]
    assert [r["percentual"] for r in out] == [D("50.00"), D("30.00"), D("10.00"), D("5.00"), D("3.00"), D("2.00")]
    assert linhas[0] == {"sku": "F", "valor": D("2")}                  # não mexe na entrada


def test_abc_empate_zero_e_lista_vazia():
    assert R.classificar_abc([]) == []
    out = R.classificar_abc([{"sku": "Z", "valor": D("0")}, {"sku": "B", "valor": D("10")}, {"sku": "A", "valor": D("10")}])
    assert [(r["sku"], r["classe"]) for r in out] == [("A", "A"), ("B", "C"), ("Z", "C")]   # 50% A; 100% C; zero é C
    so_zero = R.classificar_abc([{"sku": "X", "valor": D("0")}])
    assert so_zero[0]["classe"] == "C" and so_zero[0]["acumulado"] == D("0.00")


def test_vendas_por_variacao_no_periodo_com_abc(make_env):
    with make_env("A") as env:
        modelo, var = _variacoes(env, "ABC")
        cli = _cliente_compartilhado(env, "Cliente ABC")
        _venda(env, cli, [(var[("Azul", "P")], 10, "50.00"), (var[("Azul", "M")], 6, "50.00")])   # 500 e 300
        _venda(env, cli, [(var[("Azul", "G")], 2, "50.00"), (var[("Preto", "P")], 1, "50.00")],   # 100 e 50
               data=DIA + dt.timedelta(days=5))
        _venda(env, cli, [(var[("Preto", "M")], 1, "30.00"), (var[("Preto", "G")], 1, "20.00")])   # 30 e 20
        _venda(env, cli, [(var[("Azul", "P")], 99, "50.00")], estado="cancelado")                  # não conta
        _venda(env, cli, [(var[("Azul", "P")], 99, "50.00")], estornado=True)                      # não conta
        _venda(env, cli, [(var[("Preto", "G")], 50, "50.00")], data=DIA - dt.timedelta(days=30))  # fora do período

        doc = R.resumo_vendas(env, DIA, DIA + dt.timedelta(days=5))
        assert doc["inicio"] == DIA and doc["empresa"]
        assert doc["total_valor"] == D("1000.00") and doc["total_quantidade"] == D("21") and doc["vendas"] == 3
        classe = {r["sku"]: r["classe"] for r in doc["linhas"]}
        assert classe == {"ABC-AZUL-P": "A", "ABC-AZUL-M": "A", "ABC-AZUL-G": "B", "ABC-PRETO-P": "B",
                          "ABC-PRETO-M": "C", "ABC-PRETO-G": "C"}
        assert doc["por_classe"]["A"] == {"variacoes": 2, "valor": D("800.00")}

        # filtro de modelo: outro modelo não aparece
        outro, var2 = _variacoes(env, "OUT")
        _venda(env, cli, [(var2[("Azul", "P")], 1, "999.00")])
        so_abc = R.resumo_vendas(env, DIA, DIA + dt.timedelta(days=5), modelo.id)
        assert {r["sku"] for r in so_abc["linhas"]} == set(classe) and so_abc["total_valor"] == D("1000.00")
        so_out = R.resumo_vendas(env, DIA, DIA, outro.id)
        assert [r["sku"] for r in so_out["linhas"]] == ["OUT-AZUL-P"] and so_out["vendas"] == 1


def test_periodo_invalido_e_invertido():
    assert R.ler_periodo("2026-11-30", "2026-11-01") == (dt.date(2026, 11, 1), dt.date(2026, 11, 30))
    i, f = R.ler_periodo("", "")
    assert i.day == 1 and f >= i
    with pytest.raises(R.RelatorioErro):
        R.ler_periodo("30/11/2026", "")


# --------------------------------------------------------------------------- telas
def test_telas_de_clientes_e_relatorios_abrem_com_empresa_e_periodo(conn, companies):
    with _segmento(conn, companies, "vestuario"), _cliente() as c:
        r = c.get("/loja-roupas/relatorios?inicio=2026-11-01&fim=2026-11-30")
        assert r.status_code == 200
        assert "01/11/2026 a 30/11/2026" in r.text and "data-empresa" in r.text
        assert 'href="/loja-roupas/estoque"' in r.text and "Curva ABC" in r.text
        assert c.get("/loja-roupas/relatorios?inicio=xx", follow_redirects=False).status_code == 303
        r = c.get("/loja-roupas/clientes")
        assert r.status_code == 200 and "Clientes" in r.text
        assert 'href="/loja-roupas/relatorios"' in r.text                    # menu do app
        assert c.get(f"/loja-roupas/clientes/{uuid.uuid4()}/compras", follow_redirects=False).status_code == 303


@pytest.mark.parametrize("rota", ["/loja-roupas/clientes", "/loja-roupas/relatorios"])
def test_telas_novas_respeitam_o_segmento(conn, companies, rota):
    with _segmento(conn, companies, "varejo"), _cliente() as c:
        assert c.get(rota, follow_redirects=False).status_code == 404
