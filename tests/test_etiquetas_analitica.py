"""Etiquetas gerenciais (N:N) e conta analítica automática (rastreio do pedido até os lançamentos da fatura)."""

from __future__ import annotations

from decimal import Decimal as D

from mooduo.addons.mooduo_fatura import servico as F
from mooduo.orm import Filter
from tests.test_entrada import _produto


def _cliente(env):
    return env["core.parceiro"].create({"nome": "Cliente analítica", "tipo_pessoa": "fisica", "eh_cliente": True})


def _etiqueta(env, nome):
    return env["etiqueta.gerencial"].create({"nome": nome})


def test_pedido_guarda_etiquetas_gerenciais(make_env):
    with make_env("A") as env:
        cli = _cliente(env)
        a, b = _etiqueta(env, "Projeto Norte"), _etiqueta(env, "Manutenção")
        ped = env["venda.pedido"].create({"parceiro_id": cli.id, "ref": "PV", "etiqueta_ids": [a.id, b.id]})
        ped = env["venda.pedido"].browse([ped.id])
        assert set(ped.etiqueta_ids) == {a.id, b.id}
        compra = env["compra.pedido"].create({"ref": "PC", "etiqueta_ids": [b.id]})
        assert set(env["compra.pedido"].browse([compra.id]).etiqueta_ids) == {b.id}


def test_confirmar_cria_analitica_distribui_aos_itens_e_a_fatura_herda(make_env):
    with make_env("A") as env:
        cli = _cliente(env)
        prod = _produto(env, "ANAL-1", valor_compra=D("4.00"))
        ped = env["venda.pedido"].create({"parceiro_id": cli.id, "ref": "PV", "item_ids": [("create", {
            "produto_id": prod.id, "descricao": "Item analítico", "quantidade": D("2"), "preco_unitario": D("10"),
        })]})
        assert env["venda.pedido"].browse([ped.id]).analitica_id is None  # rascunho ainda não tem conta analítica
        ped = F.confirmar_venda(env, ped)
        ped = env["venda.pedido"].browse([ped.id])
        an = ped.analitica_id
        assert an, "a conta analítica nasce sozinha na confirmação"
        conta = env["fin.analitica"].browse([an])
        assert conta.venda_id == ped.id
        assert conta.nome.startswith("ET") and conta.nome.endswith(" - Cliente analítica"), conta.nome

        F.faturar_venda(env, ped)                  # a fatura do pedido é gerada no faturamento
        itens = list(env["venda.item"].search(Filter.eq("pedido_id", ped.id)))
        assert itens and all(it.analitica_id == an for it in itens), "a conta é distribuída aos itens"

        mov = env["fin.movimento"].browse([list(env["fin.movimento"].search(Filter.eq("venda_id", ped.id)))[0].id])
        assert mov.analitica_id == an, "a fatura do pedido herda a conta analítica"
        linhas = list(env["fin.movimento_linha"].search(Filter.eq("movimento_id", mov.id)))
        assert linhas and all(ln.analitica_id == an for ln in linhas), "cada linha de diário leva a conta (rastreio)"


def test_pedido_antigo_sem_analitica_ganha_no_faturamento(make_env):
    with make_env("A") as env:
        cli = _cliente(env)
        prod = _produto(env, "ANAL-2", valor_compra=D("4.00"))
        ped = env["venda.pedido"].create({"parceiro_id": cli.id, "ref": "PV", "item_ids": [("create", {
            "produto_id": prod.id, "descricao": "Antigo", "quantidade": D("1"), "preco_unitario": D("9"),
        })]})
        ped = F.confirmar_venda(env, ped)
        # simula um pedido confirmado antes desta regra: o banco não tem conta analítica nele nem nos itens
        env.conn.execute("UPDATE venda_pedido SET analitica_id = NULL WHERE id = %s", (ped.id,))
        env.conn.execute("UPDATE venda_item SET analitica_id = NULL WHERE pedido_id = %s", (ped.id,))
        env.conn.execute("UPDATE fin_movimento SET analitica_id = NULL WHERE venda_id = %s", (ped.id,))
        F.faturar_venda(env, env["venda.pedido"].browse([ped.id]))  # devolve a fatura já aberta, mas garante a conta
        pedido = env["venda.pedido"].browse([ped.id])
        assert pedido.analitica_id, "pedido sem conta analítica ganha uma ao ser faturado"
        assert env["fin.analitica"].browse([pedido.analitica_id]).venda_id == pedido.id


def test_etiqueta_cria_na_hora_e_tem_cor_indice(make_env):
    """Como o crm.tag do Odoo: digitou e aparece "Criar", a cor é um índice de 0 a 11, e a empresa sai sozinha."""
    import mooduo.web.app  # noqa: F401  (carrega a web antes, como no app)
    from mooduo.web.records import criar_relacao, meta_relacao

    with make_env("A") as env:
        assert meta_relacao("etiqueta.gerencial")["criar"] is True
        r = criar_relacao(env, "etiqueta.gerencial", "Urgente")
        tag = env["etiqueta.gerencial"].browse([r["id"]])
        assert tag.nome == "Urgente" and tag.ativo is True
        assert 0 <= tag.cor <= 11
        assert tag.company_id == env.company_id


def test_partida_do_lancamento_contabil_aceita_etiquetas(make_env):
    from mooduo.addons.mooduo_fatura import servico as FS

    with make_env("A") as env:
        estoque, receita = FS.conta(env, "estoque"), FS.conta(env, "receita")
        mov = env["fin.movimento"].create({"tipo": "lancamento", "ref": "Ajuste etiquetado", "linha_ids": [
            ("create", {"conta_id": estoque.id, "nome": "Entra", "debito": D("15.00")}),
            ("create", {"conta_id": receita.id, "nome": "Sai", "credito": D("15.00")}),
        ]})
        partida = list(env["fin.movimento_linha"].search(Filter.eq("movimento_id", mov.id), order="sequencia"))[0]
        tag = _etiqueta(env, "Obra X")
        env["fin.movimento_linha"].browse([partida.id]).write({"etiqueta_ids": [tag.id]})
        assert set(env["fin.movimento_linha"].browse([partida.id]).etiqueta_ids) == {tag.id}
