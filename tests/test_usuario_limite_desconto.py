"""Limite de desconto por usuário (cadastro do usuário → todos os processos com desconto)."""

from __future__ import annotations

from decimal import Decimal as D

import pytest

from mooduo.addons.mooduo_pos_retail import servico as PDV
from mooduo.orm import Environment, Filter


def _usuario(env, companies, login, *, limite=None, admin=False):
    return env["core.user"].create({
        "nome": f"Usuário {login}", "login": login, "nova_senha": "senha-teste-1",
        "company_ids": [companies["A"]], "company_id": companies["A"],
        "is_admin": admin, "desconto_maximo_percentual": limite,
    })


def _como(env, companies, user):
    outro = Environment(env.conn, user_id=user.id, company_id=companies["A"],
                        company_ids=[companies["A"]], node_id=env.node_id, node_tag=env.node_tag)
    outro.apply_db_context()
    return outro


def _cliente(env):
    return env["core.parceiro"].create({"nome": "Cliente desconto", "tipo_pessoa": "fisica", "eh_cliente": True})


def _produto(env, sku="DESC-1"):
    return env["core.produto"].create({"sku": sku, "nome": "Produto desconto", "preco_base": D("100")})


def test_campo_limite_no_cadastro(make_env, companies):
    with make_env("A") as env:
        u = _usuario(env, companies, "limite.campo", limite=D("10"))
        assert env["core.user"].browse([u.id]).desconto_maximo_percentual == D("10")
        sem = _usuario(env, companies, "sem.limite")
        assert env["core.user"].browse([sem.id]).desconto_maximo_percentual is None
        with pytest.raises(ValueError, match="entre 0 e 100"):
            _usuario(env, companies, "limite.invalido", limite=D("101"))


def test_pedido_venda_item_e_cabecalho(make_env, companies):
    with make_env("A") as env:
        cli, prod = _cliente(env), _produto(env)
        limitado = _como(env, companies, _usuario(env, companies, "vendedor.limite", limite=D("10")))

        ped = limitado["venda.pedido"].create({"parceiro_id": cli.id, "desconto_percentual": D("10"),
                                               "item_ids": [("create", {"produto_id": prod.id, "descricao": "Item",
                                                                        "quantidade": D("1"),
                                                                        "preco_unitario": D("100")})]})
        with pytest.raises(ValueError, match="seu limite de 10%"):
            ped.write({"desconto_percentual": D("11")})
        item = limitado["venda.item"].search(Filter.eq("pedido_id", ped.id), limit=1)
        # item 5% + pedido 10% = 14,5% efetivo: passa do limite
        with pytest.raises(ValueError, match="seu limite de 10%"):
            item.write({"desconto": D("5")})
        ped.write({"desconto_percentual": D("0")})
        item.write({"desconto": D("10")})                      # no limite: pode
        with pytest.raises(ValueError, match="seu limite de 10%"):
            item.write({"desconto": D("11")})


def test_desconto_antigo_nao_trava_e_sem_limite_e_admin_livres(make_env, companies):
    with make_env("A") as env:
        cli = _cliente(env)
        ped = env["venda.pedido"].create({"parceiro_id": cli.id, "desconto_percentual": D("15")})
        limitado = _como(env, companies, _usuario(env, companies, "vendedor.antigo", limite=D("10")))
        ped_l = limitado["venda.pedido"].browse([ped.id])
        ped_l.write({"ref": "só consultando"})                  # desconto antigo não trava outra gravação
        ped_l.write({"desconto_percentual": D("12")})           # reduzir pode, mesmo acima do limite
        with pytest.raises(ValueError, match="seu limite de 10%"):
            ped_l.write({"desconto_percentual": D("16")})       # aumentar além do limite, não

        livre = _como(env, companies, _usuario(env, companies, "vendedor.livre"))
        livre["venda.pedido"].create({"parceiro_id": cli.id, "desconto_percentual": D("50")})
        admin = _como(env, companies, _usuario(env, companies, "admin.limite", limite=D("10"), admin=True))
        admin["venda.pedido"].create({"parceiro_id": cli.id, "desconto_percentual": D("50")})


def test_fatura_linha_manual(make_env, companies):
    with make_env("A") as env:
        cli, prod = _cliente(env), _produto(env, "DESC-FAT")
        limitado = _como(env, companies, _usuario(env, companies, "fatura.limite", limite=D("10")))
        mov = limitado["fin.movimento"].create({"tipo": "venda", "parceiro_id": cli.id})
        limitado["fin.movimento_linha"].create({
            "movimento_id": mov.id, "tipo_linha": "produto", "produto_id": prod.id, "nome": "Item",
            "quantidade": D("1"), "preco_unitario": D("100"), "desconto": D("10")})
        with pytest.raises(ValueError, match="seu limite de 10%"):
            limitado["fin.movimento_linha"].create({
                "movimento_id": mov.id, "tipo_linha": "produto", "produto_id": prod.id, "nome": "Item 2",
                "quantidade": D("1"), "preco_unitario": D("100"), "desconto": D("11")})


def test_ordem_de_servico(make_env, companies):
    with make_env("A") as env:
        cli = _cliente(env)
        limitado = _como(env, companies, _usuario(env, companies, "os.limite", limite=D("10")))
        ordem = limitado["svc.ordem"].create({"parceiro_id": cli.id, "defeito": "Não liga", "atende": "nenhum"})
        ordem.write({"desconto_servico": D("10")})
        with pytest.raises(ValueError, match="seu limite de 10%"):
            ordem.write({"desconto_servico": D("11")})
        ordem.write({"desconto_servico": D("0")})
        with pytest.raises(ValueError, match="seu limite de 10%"):
            limitado["svc.item"].create({"ordem_id": ordem.id, "tipo": "servico", "descricao": "Mão de obra",
                                         "quantidade": D("1"), "preco_unitario": D("100"), "desconto": D("11")})


def test_pdv_item_e_total(make_env, companies):
    with make_env("A") as env:
        prod = _produto(env, "DESC-PDV")
        caixa = env["fin.caixa"].create({"codigo": "CX-DESC", "nome": "Caixa desconto"})
        venda = env["pos.venda"].create({"caixa_id": caixa.id})
        item = env["pos.venda_item"].create({
            "venda_id": venda.id, "produto_id": prod.id, "descricao": "Item PDV",
            "quantidade": D("1"), "preco_unitario": D("100"), "subtotal": D("100")})
        limitado = _como(env, companies, _usuario(env, companies, "pdv.limite", limite=D("10")))
        PDV.desconto_item(limitado, item.id, "percentual", percentual=D("10"))
        with pytest.raises(ValueError, match="seu limite de 10%"):
            PDV.desconto_item(limitado, item.id, "percentual", percentual=D("11"))
        with pytest.raises(ValueError, match="seu limite de 10%"):
            PDV.desconto_item(limitado, item.id, "valor", valor=D("11"))     # R$ 11 de R$ 100 = 11%
        PDV.desconto_item(limitado, item.id, "nenhum")
        PDV.desconto_venda(limitado, venda.id, "percentual", percentual=D("10"))
        with pytest.raises(ValueError, match="seu limite de 10%"):
            PDV.desconto_venda(limitado, venda.id, "percentual", percentual=D("11"))
