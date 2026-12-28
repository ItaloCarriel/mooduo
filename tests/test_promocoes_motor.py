from dataclasses import replace
from datetime import datetime, timedelta, timezone
from decimal import Decimal as D

import pytest

from mooduo.addons.mooduo_catalogo.promocoes import Campanha, Contexto, Item, Regra, simular

AGORA = datetime(2026, 12, 22, 12, tzinfo=timezone.utc)
C = Campanha("a", "empresa-a", "Natal", AGORA, AGORA + timedelta(days=1), estado="liberada")
CTX = Contexto("empresa-a", "pdv", AGORA)
I = Item("i", "p", "cat", D("3"), D("20"), D("10"))
R = Regra("r", C, "percentual", produto="p", valor=D("10"))


def test_fim_exclusivo_e_agendamento():
    assert C.situacao(AGORA - timedelta(seconds=1)) == "agendada"
    assert C.situacao(AGORA) == "ativa"
    assert C.situacao(C.fim) == "encerrada"
    assert simular([I], [R], replace(CTX, agora=C.fim)).liquido == D("60")
    assert simular([I], [R], CTX).liquido == D("54")


@pytest.mark.parametrize("tipo,valor,leve,pague,liquido", [
    ("percentual", "10", 0, 0, "54"), ("valor", "2", 0, 0, "54"),
    ("preco", "17", 0, 0, "51"), ("progressivo", "0", 3, 2, "40"),
])
def test_tipos(tipo, valor, leve, pague, liquido):
    r = replace(R, tipo=tipo, valor=D(valor), leve=leve, pague=pague)
    assert simular([I], [r], CTX).liquido == D(liquido)


def test_empresa_canal_cliente_pagamento_cupom_e_valor_minimo():
    r = replace(R, campanha=replace(C, grupos_clientes=frozenset({"vip"}), canais=frozenset({"ecommerce"}),
                                   formas_pagamento=frozenset({"pix"}), cupom="BOAS", valor_minimo_pedido=D("50")))
    ctx = replace(CTX, grupos_clientes=frozenset({"vip"}), canal="ecommerce", formas_pagamento=frozenset({"pix"}), cupom="boas")
    assert simular([I], [r], ctx).liquido == D("54")
    for errado in [replace(ctx, empresa="empresa-b"), replace(ctx, canal="pdv"), replace(ctx, cupom=""),
                    replace(ctx, grupos_clientes=frozenset()), replace(ctx, formas_pagamento=frozenset({"pix", "cartao"}))]:
        assert simular([I], [r], errado).liquido == D("60")
    assert simular([replace(I, quantidade=D("2"))], [r], ctx).liquido == D("40")


def test_conflitos_e_acumulo():
    alto = replace(R, campanha=replace(C, id="b", prioridade=20), id="r2", valor=D("20"))
    assert simular([I], [R, alto], CTX).liquido == D("48")
    ambos = [replace(r, campanha=replace(r.campanha, acumulavel=True)) for r in [R, alto]]
    assert simular([I], ambos, CTX).liquido == D("43.20")
    categoria = replace(R, id="a-regra", produto="", categoria="cat", valor=D("70"))
    assert simular([I], [categoria, R], CTX).liquido == D("54")


def test_limite_consumo_em_duas_linhas():
    r = replace(R, limite_itens=D("4"))
    assert simular([I], [r], CTX).liquido == D("60")
    res = simular([I, replace(I, id="outro")], [r], CTX, saldo_limites={"r": D("4")})
    assert res.liquido == D("112")
    assert sum(b.quantidade for b in res.descontos) == D("4")


def test_preco_minimo_margem_e_brinde():
    r = replace(R, valor=D("80"), margem_minima=D("10"))
    assert simular([I], [r], CTX).alertas == ("r:i:preco_minimo",)
    assert simular([replace(I, custo_unitario=None)], [r], CTX).alertas == ("r:i:custo_ausente",)
    r = replace(R, tipo="brinde", produto_brinde="outro-produto", quantidade_brinde=D("1"))
    res = simular([I], [r], CTX)
    assert res.liquido == D("60") and res.brindes[0].produto == "outro-produto"


def test_rejeita_item_zero_e_desconto_integral():
    with pytest.raises(ValueError, match="positivos"):
        replace(I, preco_unitario=D("0"))
    with pytest.raises(ValueError):
        replace(R, valor=D("100"))
    r = replace(R, tipo="valor", valor=D("25"))
    assert simular([I], [r], CTX).liquido == D("60")


@pytest.mark.parametrize("estado", ["rascunho", "pausada", "encerrada", "cancelada"])
def test_nao_liberada_nao_aplica(estado):
    assert simular([I], [replace(R, campanha=replace(C, estado=estado))], CTX).liquido == D("60")


def test_precedencia_oferta_legada_nao_acumula_campanha():
    from mooduo.addons.mooduo_catalogo.promocoes_precos import preco_legado

    cadastro = {"em_promocao": True, "preco_promocao": D(90),
                "promocao_inicio": AGORA.date(), "promocao_fim": AGORA.date()}
    for instante in (AGORA - timedelta(seconds=1), AGORA, C.fim):
        preco, legado = preco_legado(D(100), cadastro, AGORA.date())
        assert preco == D(90) and legado
        item = Item("i", "p", "cat", D(1), preco, bloqueado=legado)
        assert simular([item], [R], replace(CTX, agora=instante)).liquido == D(90)
    preco, legado = preco_legado(D(100), cadastro, AGORA.date()+timedelta(days=1))
    assert preco == D(100) and not legado
    item = Item("i", "p", "cat", D(1), preco)
    assert simular([item], [R], replace(CTX, agora=AGORA-timedelta(seconds=1))).liquido == D(100)
    assert simular([item], [R], CTX).liquido == D(90)
    assert simular([item], [R], replace(CTX, agora=C.fim)).liquido == D(100)
    assert preco_legado(D(0), cadastro, AGORA.date()) == (D(0), False)

def test_acumulo_nao_revoga_preco_minimo_de_campanha_anterior():
    # Alto desconto 5% sobre R$20, piso R$18. Baixo desconto 10%
    # teria preço R$17,10 e deve ser integralmente recusado.
    alta = replace(R, campanha=replace(C, prioridade=20, acumulavel=True),
                   valor=D("5"), preco_minimo=D("18"))
    baixa = replace(R, id="r2", campanha=replace(C, id="b", prioridade=10, acumulavel=True),
                    valor=D("10"))
    r = simular([I], [baixa, alta], CTX)
    assert r.liquido == D("57")
    assert [b.regra for b in r.descontos] == ["r"]
    assert r.alertas == ("r2:i:preco_minimo",)
    # Benefício que chega exatamente ao piso continua permitido.
    baixa = replace(baixa, tipo="preco", valor=D("18"))
    permitido = simular([I], [baixa, alta], CTX)
    assert permitido.liquido == D("54")
    assert [b.regra for b in permitido.descontos] == ["r", "r2"]
    assert not permitido.alertas


def test_acumulo_preserva_margem_anterior_e_nao_consume_cota_recusada():
    alta = replace(R, campanha=replace(C, prioridade=20, acumulavel=True),
                   valor=D("5"), margem_minima=D("40"))
    baixa = replace(R, id="r2", campanha=replace(C, id="b", prioridade=10, acumulavel=True),
                    valor=D("20"), limite_itens=D("3"))
    # Custo R$10 => piso R$16,666...; R$15,20 viola a margem.
    # A segunda linha, de outro custo e não alcançada pela alta, pode usar
    # toda a cota da campanha baixa.
    outra = replace(I, id="outra", produto="p", custo_unitario=D("5"))
    r = simular([I, outra], [alta, baixa], CTX, saldo_limites={"r2": D("3")})
    assert r.totais_itens == {"i": D("57"), "outra": D("45.60")}
    assert r.alertas == ("r2:i:preco_minimo",)
    assert [(b.item, b.quantidade) for b in r.descontos if b.regra == "r2"] == [("outra", D("3"))]


def test_piso_de_campanha_nao_aplicada_nao_contamina_outra():
    alta = replace(R, campanha=replace(C, prioridade=20, acumulavel=True),
                   valor=D("50"), preco_minimo=D("19"))
    baixa = replace(R, id="r2", campanha=replace(C, id="b", prioridade=10, acumulavel=True),
                    valor=D("20"))
    r = simular([I], [alta, baixa], CTX)
    assert r.liquido == D("48")
    assert [b.regra for b in r.descontos] == ["r2"]
    assert r.alertas == ("r:i:preco_minimo",)


@pytest.mark.parametrize("q,todas,excedentes,beneficiadas", [
    ("4.999", "99.98", "99.98", "0"), ("5", "90", "100", "0"),
    ("5.5", "99", "109", "0.5"), ("10", "160", "190", "5"),
    ("12", "192", "222", "7"), ("20", "320", "350", "15"),
])
def test_faixas_limites_e_fractionais(q, todas, excedentes, beneficiadas):
    r = replace(R, tipo="faixas", faixas=((D(5), D(10)), (D(10), D(20))))
    i = replace(I, quantidade=D(q))
    assert simular([i], [r], CTX).liquido == D(todas)
    res = simular([i], [replace(r, modo_faixas="excedentes")], CTX)
    assert res.liquido == D(excedentes)
    assert sum(b.quantidade for b in res.descontos) == D(beneficiadas)


def test_faixas_cota_integral_piso_e_conflito():
    i = replace(I, quantidade=D(12))
    r = replace(R, tipo="faixas", faixas=((D(5), D(10)), (D(10), D(20))),
                limite_itens=D(7), modo_faixas="excedentes")
    assert simular([i], [r], CTX, saldo_limites={"r": D(6)}).liquido == D(240)
    res = simular([i, replace(i, id="i2")], [r], CTX, saldo_limites={"r": D(7)})
    assert res.liquido == D(462)
    assert len(res.descontos)==1 and res.descontos[0].quantidade==D(7)
    baixo = replace(R, id="outra", campanha=replace(C,id="b",prioridade=1))
    r = replace(r, preco_minimo=D(19))
    res = simular([i], [r, baixo], CTX, saldo_limites={"r": D(7)})
    assert res.liquido == D(216) and res.descontos[0].regra=="outra"
    todas = replace(r, modo_faixas="todas", preco_minimo=D(1))
    assert simular([i], [todas], CTX, saldo_limites={"r": D(7)}).liquido == D(240)


@pytest.mark.parametrize("faixas", [(), ((D(5),D(10)),(D(5),D(20))),
    ((D(5),D(20)),(D(10),D(10))), ((D(0),D(10)),), ((D(5),D(100)),)])
def test_faixas_invalidas(faixas):
    with pytest.raises(ValueError, match="[Ff]aixas"):
        replace(R, tipo="faixas", faixas=faixas)


def test_cliente_identificado_e_condicoes_cumulativas():
    campanha = replace(C, exige_cliente_identificado=True, grupos_clientes=frozenset({"fieis"}))
    r = replace(R, campanha=campanha)
    assert simular([I], [r], replace(CTX, grupos_clientes=frozenset({"fieis"}))).liquido == I.bruto
    assert simular([I], [r], replace(CTX, cliente_id="cliente")).liquido == I.bruto
    assert simular([I], [r], replace(CTX, cliente_id="cliente", grupos_clientes=frozenset({"fieis"}))).liquido < I.bruto
    # A regra não muda descontos de campanhas que não exigem identificação.
    assert simular([I], [R], CTX).liquido < I.bruto
