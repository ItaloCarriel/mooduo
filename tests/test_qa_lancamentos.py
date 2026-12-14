"""QA — lançamentos contábeis e faturas (fin.movimento / fin.movimento_linha / fin.parcela).

Cobre: partidas dobradas, valor zero/negativo/máximo, datas inválidas, numeração, trava de edição,
cancelamento, estorno, cálculo de itens (arredondamento, descontos), parcelas, comissão e totais.
Cada teste segue Arrange / Act / Assert. Os casos estão listados em docs/qa/financeiro.md.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal as D

import psycopg
import pytest

from mooduo.addons.mooduo_fatura import servico as F
from mooduo.addons.mooduo_fatura.models import totais_do_pedido
from mooduo.orm import Filter
from tests.test_entrada import _fornecedor, _produto
from tests.test_fatura import _cliente, _partidas


def _lancamento(env, debito, credito, *, d_conta=None, c_conta=None, ref="QA"):
    """Rascunho de lançamento manual com duas partidas (estoque x receita por padrão)."""
    return env["fin.movimento"].create({"tipo": "lancamento", "ref": ref, "linha_ids": [
        ("create", {"conta_id": (d_conta or F.conta(env, "estoque")).id, "nome": "D", "debito": D(str(debito))}),
        ("create", {"conta_id": (c_conta or F.conta(env, "receita")).id, "nome": "C", "credito": D(str(credito))}),
    ]})


def _venda(env, qtd="1", preco="100", desconto="0", desc_pedido="0", sku="QA-V", condicao=None, **kw):
    cli = _cliente(env)
    prod = _produto(env, sku, valor_compra=D("0"))
    ped = env["venda.pedido"].create({
        "parceiro_id": cli.id, "desconto_percentual": D(desc_pedido), "condicao_id": condicao,
        "item_ids": [("create", {"produto_id": prod.id, "descricao": "Item", "quantidade": D(qtd),
                                 "preco_unitario": D(preco), "desconto": D(desconto)})], **kw})
    return ped


def _contra(env, mov):
    return list(env["fin.movimento_linha"].search(
        Filter.and_(Filter.eq("movimento_id", mov.id), Filter.eq("tipo_linha", "contrapartida")), order="sequencia, id"))


# ------------------------------------------------------------------ lançamento manual: partidas dobradas
def test_deve_recusar_lancamento_com_uma_unica_partida(make_env):
    with make_env("A") as env:
        # Arrange
        mov = env["fin.movimento"].create({"tipo": "lancamento", "linha_ids": [
            ("create", {"conta_id": F.conta(env, "estoque").id, "debito": D("10")})]})
        # Act / Assert
        with pytest.raises(F.FaturaErro, match="pelo menos duas partidas"):
            F.lancar(env, mov)
        assert env["fin.movimento"].browse([mov.id]).estado == "rascunho"


def test_deve_recusar_lancamento_sem_nenhuma_linha(make_env):
    with make_env("A") as env:
        mov = env["fin.movimento"].create({"tipo": "lancamento"})
        with pytest.raises(F.FaturaErro, match="duas partidas"):
            F.lancar(env, mov)


def test_deve_recusar_lancamento_zerado_mesmo_balanceado(make_env):
    with make_env("A") as env:
        mov = _lancamento(env, 0, 0)
        with pytest.raises(F.FaturaErro):
            F.lancar(env, mov)
        assert env["fin.movimento"].browse([mov.id]).estado == "rascunho"


def test_deve_recusar_linha_com_debito_e_credito_ao_mesmo_tempo(make_env):
    with make_env("A") as env:
        # a regra de gravação da linha já barra na criação (não chega a haver rascunho torto)
        with pytest.raises(F.FaturaErro, match="débito ou crédito, não os dois"):
            env["fin.movimento"].create({"tipo": "lancamento", "linha_ids": [
                ("create", {"conta_id": F.conta(env, "estoque").id, "debito": D("5"), "credito": D("5")}),
                ("create", {"conta_id": F.conta(env, "receita").id, "credito": D("5")})]})


def test_deve_recusar_partida_com_valor_e_sem_conta(make_env):
    with make_env("A") as env:
        mov = env["fin.movimento"].create({"tipo": "lancamento", "linha_ids": [
            ("create", {"debito": D("5")}),
            ("create", {"conta_id": F.conta(env, "receita").id, "credito": D("5")})]})
        with pytest.raises(F.FaturaErro, match="precisa de uma conta"):
            F.lancar(env, mov)


def test_deve_ignorar_linha_vazia_sem_conta_e_secao_ou_nota(make_env):
    with make_env("A") as env:
        # Arrange: linha em branco, seção e nota entre as partidas
        mov = env["fin.movimento"].create({"tipo": "lancamento", "linha_ids": [
            ("create", {"nome": "em branco"}),
            ("create", {"tipo_linha": "secao", "nome": "Seção", "debito": D("999")}),
            ("create", {"tipo_linha": "nota", "nome": "Nota", "credito": D("999")}),
            ("create", {"conta_id": F.conta(env, "estoque").id, "debito": D("20")}),
            ("create", {"conta_id": F.conta(env, "receita").id, "credito": D("20")})]})
        # Act
        mov = F.lancar(env, mov)
        # Assert: só as duas partidas reais contam
        assert mov.estado == "lancado" and mov.valor_total == D("20.00")


@pytest.mark.parametrize("deb,cred", [("10.00", "9.99"), ("0.01", "0.02"), ("1000", "100")])
def test_deve_recusar_lancamento_desbalanceado_em_qualquer_diferenca(make_env, deb, cred):
    with make_env("A") as env:
        mov = _lancamento(env, deb, cred)
        with pytest.raises(F.FaturaErro, match="não fecham"):
            F.lancar(env, mov)


def test_deve_arredondar_partida_para_centavos_ao_conferir_o_balanco(make_env):
    with make_env("A") as env:
        # Arrange: 10.004 e 10.00 arredondam para o mesmo centavo (HALF_UP)
        mov = _lancamento(env, "10.004", "10.00")
        # Act
        mov = F.lancar(env, mov)
        # Assert
        assert mov.estado == "lancado" and mov.valor_total == D("10.00")


def test_deve_aceitar_valor_muito_alto_e_somar_sem_perder_centavos(make_env):
    with make_env("A") as env:
        grande = "9999999999999.99"
        mov = F.lancar(env, _lancamento(env, grande, grande))
        assert mov.valor_total == D(grande)


def test_deve_falhar_com_erro_claro_quando_valor_estoura_a_coluna(make_env):
    with make_env("A") as env:
        with pytest.raises(Exception):                         # numeric field overflow (banco ou ORM)
            mov = _lancamento(env, "1" + "0" * 30, "1" + "0" * 30)
            F.lancar(env, mov)


def test_deve_recusar_valores_negativos_no_lancamento(make_env):
    """Valor negativo nas partidas não pode virar lançamento válido (débito negativo = crédito disfarçado)."""
    with make_env("A") as env:
        # o banco recusa débito/crédito negativo (CHECK) antes de qualquer lançamento
        with pytest.raises((F.FaturaErro, psycopg.errors.CheckViolation)):
            _lancamento(env, "-10", "-10")


def test_deve_gravar_data_do_lancamento_nas_linhas_sem_data(make_env):
    with make_env("A") as env:
        mov = _lancamento(env, 7, 7)
        mov.write({"data": dt.date(2026, 3, 15)})
        mov = F.lancar(env, mov)
        datas = {ln.data for ln in env["fin.movimento_linha"].search(Filter.eq("movimento_id", mov.id))}
        assert mov.data == dt.date(2026, 3, 15) and datas == {dt.date(2026, 3, 15)}


def test_deve_usar_a_data_de_hoje_quando_o_lancamento_nao_tem_data(make_env):
    with make_env("A") as env:
        mov = F.lancar(env, _lancamento(env, 7, 7))
        assert mov.data == F._hoje(env) == dt.date.today()          # data local, não a do UTC (virava o dia às 20h)


def test_deve_rejeitar_data_invalida_no_cadastro_do_movimento(make_env):
    with make_env("A") as env:
        with pytest.raises(Exception):
            env["fin.movimento"].create({"tipo": "lancamento", "data": "2026-02-30"})


def test_deve_numerar_lancamentos_em_sequencia_sem_repetir(make_env):
    with make_env("A") as env:
        a = F.lancar(env, _lancamento(env, 1, 1))
        b = F.lancar(env, _lancamento(env, 2, 2))
        c = F.lancar(env, _lancamento(env, 3, 3))
        numeros = [int(m.nome.rsplit("/", 1)[1]) for m in (a, b, c)]
        assert a.nome.startswith("LCT/") and numeros == sorted(numeros) and len(set(numeros)) == 3


def test_deve_manter_o_numero_quando_o_documento_ja_tem_nome(make_env):
    with make_env("A") as env:
        mov = _lancamento(env, 4, 4)
        mov.write({"nome": "MANUAL/001"})
        assert F.lancar(env, mov).nome == "MANUAL/001"


def test_nao_deve_lancar_duas_vezes_o_mesmo_documento(make_env):
    with make_env("A") as env:
        mov = F.lancar(env, _lancamento(env, 5, 5))
        with pytest.raises(F.FaturaErro, match="Só um rascunho pode ser lançado"):
            F.lancar(env, mov)
        assert len(_partidas(env, mov)) == 2


def test_deve_travar_edicao_e_exclusao_de_linhas_de_documento_lancado(make_env):
    with make_env("A") as env:
        mov = F.lancar(env, _lancamento(env, 5, 5))
        linha = list(env["fin.movimento_linha"].search(Filter.eq("movimento_id", mov.id)))[0]
        with pytest.raises(F.FaturaErro, match="já confirmado"):
            linha.write({"debito": D("9")})
        with pytest.raises(F.FaturaErro, match="já confirmado"):
            env["fin.movimento_linha"].create({"movimento_id": mov.id, "conta_id": linha.conta_id, "debito": D("1")})
        with pytest.raises(F.FaturaErro, match="já confirmado"):
            mov.write({"valor_total": D("1")})


def test_deve_permitir_editar_rascunho_antes_de_lancar(make_env):
    with make_env("A") as env:
        mov = _lancamento(env, 5, 4)
        linha = list(env["fin.movimento_linha"].search(Filter.and_(Filter.eq("movimento_id", mov.id),
                                                                  Filter.gt("credito", 0))))[0]
        linha.write({"credito": D("5")})                      # corrige o desbalanço
        assert F.lancar(env, mov).estado == "lancado"


def test_deve_calcular_totais_e_diferenca_do_documento(make_env):
    with make_env("A") as env:
        mov = _lancamento(env, "12.50", "10.00")
        mov = env["fin.movimento"].browse([mov.id])
        assert (mov.total_debito, mov.total_credito, mov.diferenca) == (D("12.50"), D("10.00"), D("2.50"))


# ------------------------------------------------------------------ cancelamento e estorno
def test_deve_cancelar_apenas_rascunho(make_env):
    with make_env("A") as env:
        rasc = _lancamento(env, 3, 3)
        assert F.cancelar(env, rasc).estado == "cancelado"
        lan = F.lancar(env, _lancamento(env, 3, 3))
        with pytest.raises(F.FaturaErro, match="se estorna"):
            F.cancelar(env, lan)
        with pytest.raises(F.FaturaErro):
            F.cancelar(env, env["fin.movimento"].browse([rasc.id]))      # já cancelado


def test_nao_deve_lancar_documento_cancelado(make_env):
    with make_env("A") as env:
        mov = F.cancelar(env, _lancamento(env, 3, 3))
        with pytest.raises(F.FaturaErro, match="Só um rascunho"):
            F.lancar(env, mov)


def _por_conta(env, mov):
    """{conta_id: (débito, crédito)} das partidas do documento."""
    out = {}
    for ln in env["fin.movimento_linha"].search(Filter.eq("movimento_id", mov.id)):
        antigo = out.get(ln.conta_id, (D("0"), D("0")))
        out[ln.conta_id] = (antigo[0] + (ln.debito or D("0")), antigo[1] + (ln.credito or D("0")))
    return out


def test_estorno_deve_inverter_debito_e_credito_e_marcar_o_original(make_env):
    with make_env("A") as env:
        # Arrange
        mov = F.lancar(env, _lancamento(env, "33.33", "33.33"))
        # Act
        rev = F.estornar_movimento(env, mov)
        # Assert
        assert rev.estado == "lancado" and rev.estorno_de == mov.id and rev.tipo == "lancamento"
        assert _por_conta(env, rev) == {c: (k, d) for c, (d, k) in _por_conta(env, mov).items()}
        assert env["fin.movimento"].browse([mov.id]).estornado is True
        assert rev.valor_total == D("33.33")


def test_estorno_nao_deve_repetir_para_documento_ja_estornado(make_env):
    with make_env("A") as env:
        mov = F.lancar(env, _lancamento(env, 8, 8))
        assert F.estornar_movimento(env, mov) is not None
        assert F.estornar_movimento(env, env["fin.movimento"].browse([mov.id])) is None
        assert env["fin.movimento"].search_count(Filter.eq("estorno_de", mov.id)) == 1


def test_estorno_de_rascunho_deve_apenas_cancelar(make_env):
    with make_env("A") as env:
        mov = _lancamento(env, 8, 8)
        assert F.estornar_movimento(env, mov) is None
        assert env["fin.movimento"].browse([mov.id]).estado == "cancelado"


def test_estorno_de_documento_inexistente_ou_cancelado_deve_ser_ignorado(make_env):
    with make_env("A") as env:
        mov = F.cancelar(env, _lancamento(env, 8, 8))
        assert F.estornar_movimento(env, mov) is None
        assert env["fin.movimento"].search_count(Filter.eq("estorno_de", mov.id)) == 0


# ------------------------------------------------------------------ faturas: validações de entrada
def test_deve_exigir_cliente_para_lancar_fatura(make_env):
    with make_env("A") as env:
        prod = _produto(env, "QA-SEMCLI")
        mov = env["fin.movimento"].create({"tipo": "venda", "linha_ids": [("create", {
            "produto_id": prod.id, "nome": "x", "quantidade": D("1"), "preco_unitario": D("5")})]})
        with pytest.raises(F.FaturaErro, match="cliente ou o fornecedor"):
            F.lancar(env, mov)


def test_deve_exigir_ao_menos_um_item_na_fatura(make_env):
    with make_env("A") as env:
        mov = env["fin.movimento"].create({"tipo": "venda", "parceiro_id": _cliente(env).id})
        with pytest.raises(F.FaturaErro, match="pelo menos um item"):
            F.lancar(env, mov)


@pytest.mark.parametrize("qtd,preco", [("0", "10"), ("1", "0"), ("0", "0")])
def test_deve_recusar_item_com_quantidade_ou_preco_zero(make_env, qtd, preco):
    with make_env("A") as env:
        prod = _produto(env, "QA-ZERO")
        mov = env["fin.movimento"].create({"tipo": "venda", "parceiro_id": _cliente(env).id, "linha_ids": [
            ("create", {"produto_id": prod.id, "nome": "x", "quantidade": D(qtd), "preco_unitario": D(preco)})]})
        with pytest.raises(F.FaturaErro, match="informe quantidade e preço"):
            F.lancar(env, mov)


@pytest.mark.parametrize("qtd,preco", [("-1", "10"), ("1", "-10")])
def test_deve_recusar_item_com_quantidade_ou_preco_negativo(make_env, qtd, preco):
    with make_env("A") as env:
        prod = _produto(env, "QA-NEG")
        mov = env["fin.movimento"].create({"tipo": "venda", "parceiro_id": _cliente(env).id, "linha_ids": [
            ("create", {"produto_id": prod.id, "nome": "x", "quantidade": D(qtd), "preco_unitario": D(preco)})]})
        with pytest.raises(F.FaturaErro):
            F.lancar(env, mov)


@pytest.mark.parametrize("desc", ["-1", "100.01", "250"])
def test_deve_recusar_desconto_fora_de_0_a_100(make_env, desc):
    with make_env("A") as env:
        prod = _produto(env, "QA-DESC")
        cli = _cliente(env)
        # a regra do item (FaturaErro) ou o CHECK do banco barram o desconto fora da faixa
        with pytest.raises((F.FaturaErro, psycopg.errors.CheckViolation)):
            mov = env["fin.movimento"].create({"tipo": "venda", "parceiro_id": cli.id, "linha_ids": [
                ("create", {"produto_id": prod.id, "nome": "x", "quantidade": D("1"), "preco_unitario": D("10"),
                            "desconto": D(desc)})]})
            F.lancar(env, mov)


def test_deve_recusar_item_com_desconto_de_100_por_cento(make_env):
    with make_env("A") as env:
        prod = _produto(env, "QA-D100")
        mov = env["fin.movimento"].create({"tipo": "venda", "parceiro_id": _cliente(env).id, "linha_ids": [
            ("create", {"produto_id": prod.id, "nome": "x", "quantidade": D("1"), "preco_unitario": D("10"),
                        "desconto": D("100")})]})
        with pytest.raises(F.FaturaErro, match="informe quantidade e preço"):
            F.lancar(env, mov)


# ------------------------------------------------------------------ cálculo de itens e totais
@pytest.mark.parametrize("qtd,preco,desc,esperado", [
    ("1", "100", "0", "100.00"),
    ("3", "0.335", "0", "1.01"),          # 1,005 → 1,01 (HALF_UP, não o arredondamento do banqueiro)
    ("2", "49.995", "0", "99.99"),
    ("10", "9.99", "10", "89.91"),
    ("1.5", "10", "33.3333", "10.00"),    # 15 × 0,666667 = 10,000005
    ("0.0001", "1", "0", "0.00"),
])
def test_subtotal_deve_arredondar_para_centavos(qtd, preco, desc, esperado):
    # Act
    sub = F._subtotal(D(qtd), D(preco), D(desc))
    # Assert
    assert sub == D(esperado)


@pytest.mark.parametrize("item,pedido,esperado", [
    ("0", "0", "0.0000"), ("10", "0", "10.0000"), ("0", "10", "10.0000"),
    ("10", "10", "19.0000"), ("50", "50", "75.0000"), ("100", "0", "100.0000"),
])
def test_desconto_efetivo_compoe_item_e_pedido(item, pedido, esperado):
    assert F._desconto_efetivo(D(item), D(pedido)) == D(esperado)


def test_totais_do_pedido_somam_itens_com_desconto_de_item_e_de_pedido(make_env):
    with make_env("A") as env:
        # Arrange: 2 itens (2 × 50 com 10% e 1 × 30 sem desconto) + 5% no pedido
        cli = _cliente(env)
        p1, p2 = _produto(env, "QA-T1"), _produto(env, "QA-T2")
        ped = env["venda.pedido"].create({"parceiro_id": cli.id, "desconto_percentual": D("5"), "item_ids": [
            ("create", {"produto_id": p1.id, "descricao": "a", "quantidade": D("2"), "preco_unitario": D("50"),
                        "desconto": D("10")}),
            ("create", {"produto_id": p2.id, "descricao": "b", "quantidade": D("1"), "preco_unitario": D("30")})]})
        # Act
        t = totais_do_pedido(env["venda.pedido"].browse([ped.id]), "venda.item")
        # Assert: bruto 130 − 10 (item) = 120; − 5% (6) = 114
        assert t == {"subtotal": D("130.00"), "desconto_valor": D("16.00"), "cupom": D("0.00"), "frete": D("0.00"),
                     "total_mercadorias": D("114.00"), "total": D("114.00")}


def test_pedido_sem_itens_deve_ter_totais_zerados(make_env):
    with make_env("A") as env:
        ped = env["venda.pedido"].create({"parceiro_id": _cliente(env).id})
        ped = env["venda.pedido"].browse([ped.id])
        assert (ped.subtotal, ped.desconto_valor, ped.total) == (D("0.00"), D("0.00"), D("0.00"))


def test_item_deve_calcular_o_subtotal_ao_gravar(make_env):
    with make_env("A") as env:
        ped = _venda(env, qtd="3", preco="19.99", desconto="10")
        it = list(env["venda.item"].search(Filter.eq("pedido_id", ped.id)))[0]
        assert it.subtotal == D("53.97")                       # 3 × 19.99 × 0.9 = 53.973


def test_item_com_produto_deve_herdar_descricao_preco_e_quantidade(make_env):
    with make_env("A") as env:
        prod = _produto(env, "QA-HERDA")
        ped = env["venda.pedido"].create({"parceiro_id": _cliente(env).id, "item_ids": [("create", {
            "produto_id": prod.id})]})
        it = list(env["venda.item"].search(Filter.eq("pedido_id", ped.id)))[0]
        assert it.descricao == prod.nome and it.quantidade == D("1") and it.preco_unitario == D("200")


def test_fatura_de_venda_deve_aplicar_desconto_do_pedido_nos_itens(make_env):
    with make_env("A") as env:
        # Arrange: 100 com 10% no item e 10% no pedido → 81,00
        ped = F.confirmar_venda(env, _venda(env, preco="100", desconto="10", desc_pedido="10", sku="QA-DP"))
        # Act
        fat = F.lancar(env, F.faturar_venda(env, ped))
        # Assert
        assert fat.valor_total == D("81.00")
        contra = _contra(env, fat)[0]
        assert contra.debito == D("81.00")


def test_fatura_com_varios_itens_deve_fechar_debito_e_credito(make_env):
    with make_env("A") as env:
        cli = _cliente(env)
        itens = [("create", {"produto_id": _produto(env, f"QA-M{i}", valor_compra=D("3.33")).id, "descricao": f"i{i}",
                             "quantidade": D(str(i)), "preco_unitario": D("7.77")}) for i in range(1, 6)]
        ped = F.confirmar_venda(env, env["venda.pedido"].create({"parceiro_id": cli.id, "item_ids": itens}))
        fat = F.lancar(env, F.faturar_venda(env, ped))
        deb = sum(d for _c, d, _k, _t in _partidas(env, fat))
        cred = sum(k for _c, _d, k, _t in _partidas(env, fat))
        assert deb == cred and fat.valor_total == sum(
            (F._subtotal(D(str(i)), D("7.77"), D("0")) for i in range(1, 6)), D("0"))


# ------------------------------------------------------------------ parcelas
def test_fatura_sem_condicao_deve_ter_uma_parcela_com_todo_o_valor(make_env):
    with make_env("A") as env:
        fat = F.lancar(env, F.faturar_venda(env, F.confirmar_venda(env, _venda(env, preco="150", sku="QA-P1"))))
        ps = list(env["fin.parcela"].search(Filter.eq("movimento_id", fat.id)))
        assert len(ps) == 1 and ps[0].valor == D("150.00") and ps[0].saldo == D("150.00") and ps[0].situacao == "aberta"
        assert ps[0].numero == 1 and ps[0].pago == D("0")


def test_fatura_com_condicao_30_60_90_deve_gerar_tres_parcelas_que_somam_o_total(make_env):
    from mooduo.addons.mooduo_settings import pagamento as P

    with make_env("A") as env:
        P.garantir_padroes(env)
        cond = env["pgto.condicao"].search(Filter.eq("nome", "30/60/90 dias"), limit=1)
        ped = F.confirmar_venda(env, _venda(env, preco="100", sku="QA-P3", condicao=cond.id))
        fat = F.lancar(env, F.faturar_venda(env, ped))
        ps = list(env["fin.parcela"].search(Filter.eq("movimento_id", fat.id), order="numero"))
        assert [p.valor for p in ps] == [D("33.33"), D("33.33"), D("33.34")]      # a última absorve o arredondamento
        assert sum(p.valor for p in ps) == fat.valor_total == D("100.00")
        assert fat.data_vencimento == ps[0].vencimento
        assert len(_contra(env, fat)) == 1                                       # uma contrapartida; as parcelas ficam ao lado


def test_deve_recusar_lancar_quando_as_parcelas_nao_somam_o_total(make_env):
    with make_env("A") as env:
        fat = F.faturar_venda(env, F.confirmar_venda(env, _venda(env, preco="100", sku="QA-PS")))
        env["fin.parcela"].create({"movimento_id": fat.id, "numero": 1, "valor": D("40"),
                                   "vencimento": dt.date(2026, 1, 10)})
        with pytest.raises(F.FaturaErro, match="As parcelas somam"):
            F.lancar(env, fat)


def test_parcela_deve_guardar_conta_do_parceiro_e_saldo(make_env):
    with make_env("A") as env:
        fat = F.lancar(env, F.faturar_venda(env, F.confirmar_venda(env, _venda(env, preco="75", sku="QA-PC"))))
        p = list(env["fin.parcela"].search(Filter.eq("movimento_id", fat.id)))[0]
        assert p.parceiro_id == fat.parceiro_id and p.conta_id == _contra(env, fat)[0].conta_id
        p.write({"pago": D("25")})
        assert env["fin.parcela"].browse([p.id]).saldo == D("50.00")
        p.write({"situacao": "cancelada"})
        assert env["fin.parcela"].browse([p.id]).saldo == D("0")


def test_parcela_paga_a_mais_nao_deve_ter_saldo_negativo(make_env):
    with make_env("A") as env:
        fat = F.lancar(env, F.faturar_venda(env, F.confirmar_venda(env, _venda(env, preco="75", sku="QA-PN"))))
        p = list(env["fin.parcela"].search(Filter.eq("movimento_id", fat.id)))[0]
        p.write({"pago": D("90"), "situacao": "paga"})              # aberta e quitada é recusada (D2 do Contador)
        assert env["fin.parcela"].browse([p.id]).saldo == D("0")


def test_fatura_de_compra_deve_apontar_a_conta_a_pagar_na_parcela(make_env):
    with make_env("A") as env:
        forn = _fornecedor(env)
        prod = _produto(env, "QA-CPG")
        ped = env["compra.pedido"].create({"parceiro_id": forn.id, "item_ids": [("create", {
            "produto_id": prod.id, "descricao": "x", "quantidade": D("2"), "preco_unitario": D("12.5")})]})
        fat = F.lancar(env, F.confirmar_compra(env, ped))
        p = list(env["fin.parcela"].search(Filter.eq("movimento_id", fat.id)))[0]
        conta_forn = env["core.parceiro"].browse([forn.id]).conta_pagamento_id
        assert p.conta_id == conta_forn and p.valor == D("25.00") and F.acao_da_linha(fat.tipo) == "pagar"


# ------------------------------------------------------------------ pedidos
def test_deve_recusar_confirmar_pedido_sem_cliente_ou_sem_itens(make_env):
    with make_env("A") as env:
        sem_cli = env["venda.pedido"].create({"item_ids": [("create", {"descricao": "x", "quantidade": D("1"),
                                                                         "preco_unitario": D("1")})]})
        with pytest.raises(F.FaturaErro, match="Informe o cliente"):
            F.confirmar_venda(env, sem_cli)
        vazio = env["venda.pedido"].create({"parceiro_id": _cliente(env).id})
        with pytest.raises(F.FaturaErro, match="pelo menos um item"):
            F.confirmar_venda(env, vazio)


def test_deve_recusar_item_de_pedido_sem_produto_e_sem_descricao(make_env):
    with make_env("A") as env:
        ped = env["venda.pedido"].create({"parceiro_id": _cliente(env).id, "item_ids": [("create", {
            "quantidade": D("1"), "preco_unitario": D("5")})]})
        with pytest.raises(F.FaturaErro, match="produto ou descrição"):
            F.confirmar_venda(env, ped)


def test_deve_recusar_item_de_pedido_com_quantidade_zero(make_env):
    with make_env("A") as env:
        ped = env["venda.pedido"].create({"parceiro_id": _cliente(env).id, "item_ids": [("create", {
            "descricao": "x", "quantidade": D("0"), "preco_unitario": D("5")})]})
        with pytest.raises(F.FaturaErro, match="maior que zero"):
            F.confirmar_venda(env, ped)


def test_nao_deve_confirmar_pedido_duas_vezes(make_env):
    with make_env("A") as env:
        ped = F.confirmar_venda(env, _venda(env, sku="QA-C2"))
        with pytest.raises(F.FaturaErro, match="em rascunho"):
            F.confirmar_venda(env, ped)


def test_nao_deve_faturar_pedido_em_rascunho_ou_cancelado(make_env):
    with make_env("A") as env:
        ped = _venda(env, sku="QA-FR")
        with pytest.raises(F.FaturaErro, match="Confirme o pedido"):
            F.faturar_venda(env, ped)


def test_faturar_duas_vezes_deve_devolver_a_mesma_fatura(make_env):
    with make_env("A") as env:
        ped = F.confirmar_venda(env, _venda(env, sku="QA-F2"))
        a = F.faturar_venda(env, ped)
        b = F.faturar_venda(env, ped)
        assert a.id == b.id and env["fin.movimento"].search_count(Filter.eq("venda_id", ped.id)) == 1


def test_apos_cancelar_a_fatura_o_pedido_pode_ser_faturado_de_novo(make_env):
    with make_env("A") as env:
        ped = F.confirmar_venda(env, _venda(env, sku="QA-F3"))
        a = F.faturar_venda(env, ped)
        F.cancelar(env, a)
        b = F.faturar_venda(env, ped)
        assert b.id != a.id and env["venda.pedido"].browse([ped.id]).faturas_qtd == 1


def test_cliente_bloqueado_nao_deve_confirmar_venda(make_env):
    with make_env("A") as env:
        cli = _cliente(env)
        if "solicitar_autorizacao_venda" not in env["core.parceiro"]._fields:
            pytest.skip("campo de bloqueio não existe neste ambiente")
        cli.write({"solicitar_autorizacao_venda": True})
        ped = env["venda.pedido"].create({"parceiro_id": cli.id, "item_ids": [("create", {
            "descricao": "x", "quantidade": D("1"), "preco_unitario": D("5")})]})
        with pytest.raises(F.FaturaErro, match="bloqueado"):
            F.confirmar_venda(env, ped)


def test_compra_deve_exigir_fornecedor_e_nao_confirmar_duas_vezes(make_env):
    with make_env("A") as env:
        sem = env["compra.pedido"].create({"item_ids": [("create", {"descricao": "x", "quantidade": D("1"),
                                                                      "preco_unitario": D("1")})]})
        with pytest.raises(F.FaturaErro, match="fornecedor"):
            F.confirmar_compra(env, sem)
        forn = _fornecedor(env)
        ped = env["compra.pedido"].create({"parceiro_id": forn.id, "item_ids": [("create", {
            "descricao": "x", "quantidade": D("1"), "preco_unitario": D("9")})]})
        fat = F.confirmar_compra(env, ped)
        assert F.confirmar_compra(env, env["compra.pedido"].browse([ped.id])).id == fat.id     # idempotente
        sem_fat = env["compra.pedido"].create({"parceiro_id": forn.id, "item_ids": [("create", {
            "descricao": "x", "quantidade": D("1"), "preco_unitario": D("9")})]})
        assert F.confirmar_compra(env, sem_fat, gerar_fatura=False) is None
        assert env["compra.pedido"].browse([sem_fat.id]).estado == "confirmado"


def test_confirmar_e_faturar_deve_devolver_fatura_em_rascunho(make_env):
    with make_env("A") as env:
        fat = F.confirmar_e_faturar_venda(env, _venda(env, sku="QA-CF"))
        assert fat.estado == "rascunho" and fat.tipo == "venda"


def test_aviso_de_credito_so_aparece_quando_o_pedido_passa_do_limite(make_env):
    with make_env("A") as env:
        cli = _cliente(env)
        campos = env["core.parceiro"]._fields
        if "credito_autorizado" not in campos:
            pytest.skip("cliente sem controle de crédito")
        ped = env["venda.pedido"].create({"parceiro_id": cli.id, "item_ids": [("create", {
            "descricao": "x", "quantidade": D("1"), "preco_unitario": D("1000")})]})
        assert F.aviso_de_credito(env, ped) is None                      # sem crédito autorizado: não avisa
        cli.write({"credito_autorizado": True})
        cli2 = env["core.parceiro"].browse([cli.id])
        msg = F.aviso_de_credito(env, ped)
        if D(str(getattr(cli2, "credito_restante", 0) or 0)) < D("1000"):
            assert msg and "passa do crédito" in msg and "R$ 1.000,00" in msg
        else:
            assert msg is None


# ------------------------------------------------------------------ devolução (estorno de fatura)
def test_estorno_de_venda_deve_gerar_devolucao_com_partidas_invertidas_inclusive_custo(make_env):
    with make_env("A") as env:
        cli = _cliente(env)
        prod = _produto(env, "QA-DEV", valor_compra=D("4.00"))
        ped = F.confirmar_venda(env, env["venda.pedido"].create({"parceiro_id": cli.id, "item_ids": [(
            "create", {"produto_id": prod.id, "descricao": "i", "quantidade": D("3"), "preco_unitario": D("10")})]}))
        fat = F.lancar(env, F.faturar_venda(env, ped))
        rev = F.estornar_movimento(env, fat)
        assert rev.tipo == "devolucao_venda" and rev.estorno_de == fat.id and rev.venda_id == ped.id
        orig = {}
        for c, d, k, _t in _partidas(env, fat):
            orig[c] = (orig.get(c, (D("0"), D("0")))[0] + d, orig.get(c, (D("0"), D("0")))[1] + k)
        inv = {}
        for c, d, k, _t in _partidas(env, rev):
            inv[c] = (inv.get(c, (D("0"), D("0")))[0] + d, inv.get(c, (D("0"), D("0")))[1] + k)
        assert inv == {c: (k, d) for c, (d, k) in orig.items()}        # cada conta com débito e crédito trocados
        assert env["fin.movimento"].browse([fat.id]).estornado


def test_estorno_de_compra_deve_gerar_devolucao_de_compra(make_env):
    with make_env("A") as env:
        ped = env["compra.pedido"].create({"parceiro_id": _fornecedor(env).id, "item_ids": [("create", {
            "descricao": "x", "quantidade": D("2"), "preco_unitario": D("8")})]})
        fat = F.lancar(env, F.confirmar_compra(env, ped))
        rev = F.estornar_movimento(env, fat)
        assert rev.tipo == "devolucao_compra" and rev.valor_total == D("16.00")
        assert F.acao_da_linha(rev.tipo) == "receber"


# ------------------------------------------------------------------ comissão
def _vendedor(env, nome="Vend QA"):
    return env["core.parceiro"].create({"nome": nome, "tipo_pessoa": "fisica", "eh_funcionario": True, "eh_vendedor": True})


@pytest.mark.parametrize("pct,esperado", [("0", None), ("10", "15.00"), ("0.5", "0.75"), ("33.3333", "50.00")])
def test_comissao_deve_calcular_percentual_sobre_o_total_da_fatura(make_env, pct, esperado):
    with make_env("A") as env:
        ped = F.confirmar_venda(env, _venda(env, preco="150", sku=f"QA-CM{pct}",
                                            vendedor_id=_vendedor(env).id, comissao_percentual=D(pct)))
        fat = F.lancar(env, F.faturar_venda(env, ped))
        n = env["fin.movimento_linha"].search_count(Filter.and_(Filter.eq("movimento_id", fat.id),
                                                                Filter.eq("tipo_linha", "comissao")))
        if esperado is None:
            assert n == 0 and fat.comissao_valor == D("0")
        else:
            assert n == 2 and fat.comissao_valor == D(esperado)


def test_comissao_sem_vendedor_nao_deve_provisionar(make_env):
    with make_env("A") as env:
        ped = F.confirmar_venda(env, _venda(env, preco="150", sku="QA-CSV", comissao_percentual=D("10")))
        fat = F.lancar(env, F.faturar_venda(env, ped))
        assert env["fin.movimento_linha"].search_count(Filter.and_(
            Filter.eq("movimento_id", fat.id), Filter.eq("tipo_linha", "comissao"))) == 0


def test_comissao_de_compra_deve_usar_o_comprador_e_a_provisao_de_compras(make_env):
    with make_env("A") as env:
        comprador = env["core.parceiro"].create({"nome": "Compr QA", "tipo_pessoa": "fisica",
                                                 "eh_funcionario": True, "eh_comprador": True})
        ped = env["compra.pedido"].create({"parceiro_id": _fornecedor(env).id, "comprador_id": comprador.id,
                                           "comissao_percentual": D("5"), "item_ids": [("create", {
                                               "descricao": "x", "quantidade": D("1"), "preco_unitario": D("200")})]})
        fat = F.lancar(env, F.confirmar_compra(env, ped))
        nomes = {ln.nome: (ln.debito, ln.credito) for ln in env["fin.movimento_linha"].search(Filter.and_(
            Filter.eq("movimento_id", fat.id), Filter.eq("tipo_linha", "comissao")))}
        assert nomes["PROVISAO COMISSAO DE COMPRAS"] == (D("0"), D("10.00")) and fat.comissao_valor == D("10.00")


def test_fatura_de_comissao_deve_gerar_uma_fatura_por_vendedor(make_env):
    with make_env("A") as env:
        provisoes = []
        for i, nome in enumerate(("Vend Um", "Vend Dois")):
            ped = F.confirmar_venda(env, _venda(env, preco="100", sku=f"QA-2V{i}", vendedor_id=_vendedor(env, nome).id,
                                                comissao_percentual=D("10")))
            fat = F.lancar(env, F.faturar_venda(env, ped))
            provisoes.append(list(env["fin.movimento_linha"].search(Filter.and_(
                Filter.eq("movimento_id", fat.id), Filter.eq("tipo_linha", "comissao"), Filter.gt("credito", 0))))[0].id)
        faturas = F.gerar_fatura_comissao(env, provisoes)
        assert len(faturas) == 2 and {f.valor_total for f in faturas} == {D("10.00")}


def test_comissao_deve_recusar_linha_que_nao_e_provisao_ou_lista_vazia(make_env):
    with make_env("A") as env:
        with pytest.raises(F.FaturaErro, match="pelo menos uma comissão"):
            F.gerar_fatura_comissao(env, [])
        fat = F.lancar(env, F.faturar_venda(env, F.confirmar_venda(env, _venda(env, sku="QA-CNP"))))
        contra = _contra(env, fat)[0]
        with pytest.raises(F.FaturaErro, match="Selecione só as provisões"):
            F.gerar_fatura_comissao(env, [contra.id])


def test_comissao_nao_deve_ser_faturada_de_fatura_ainda_em_rascunho(make_env):
    with make_env("A") as env:
        vend = _vendedor(env)
        rasc = env["fin.movimento"].create({"tipo": "lancamento", "linha_ids": [("create", {
            "tipo_linha": "comissao", "conta_id": F.conta(env, "despesa_comissao").id, "parceiro_id": vend.id,
            "credito": D("10")})]})
        prov = list(env["fin.movimento_linha"].search(Filter.eq("movimento_id", rasc.id)))[0]
        with pytest.raises(F.FaturaErro, match="ainda não foi lançada"):
            F.comissoes_a_faturar(env, [prov.id])
