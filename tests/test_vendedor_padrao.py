"""Vendedor, comprador e técnico nascem com o usuário logado (SM-33).

Vale na criação (tela e código), só quando o campo não veio; valor informado, inclusive vazio
de propósito, fica. Usuário sem pessoa ligada (ou sem a marca do papel) deixa o campo vazio.
"""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal as D

from mooduo import db
from mooduo.addons.mooduo_core.usuario_padrao import padroes_do_formulario, parceiro_do_usuario
from mooduo.addons.mooduo_fatura import servico as F
from mooduo.orm import Environment, Filter
from mooduo.orm.registry import registry


def _pessoa(env, nome, **marcas):
    vals = {"nome": nome, "tipo_pessoa": "fisica", "eh_funcionario": True, **marcas}
    return env["core.parceiro"].create(vals)


def _usuario(env, pessoa=None):
    login = f"vend{uuid.uuid4().hex[:6]}"
    u = env["core.user"].create({"login": login, "nome": login, "company_ids": [env.company_id],
                                 "company_id": env.company_id, "is_admin": True, "nova_senha": "senha123"})
    if pessoa is None:                       # o cadastro do usuário costuma criar a pessoa; aqui, sem ligação nenhuma
        env.conn.execute("UPDATE core_user SET parceiro_id = NULL WHERE id = %s", (u.id,))
    else:
        env.conn.execute("UPDATE core_user SET parceiro_id = %s WHERE id = %s", (pessoa.id, u.id))
    return u


def _como(env, usuario):
    node_id, tag = db.node_identity(env.conn)
    e = Environment(env.conn, user_id=usuario.id if usuario else None, company_id=env.company_id,
                    company_ids=list(env.company_ids), node_id=node_id, node_tag=tag)
    e.apply_db_context()
    return e


def _cliente(env):
    return env["core.parceiro"].create({"nome": "Cliente vendedor padrão", "tipo_pessoa": "fisica", "eh_cliente": True})


def _produto(env):
    return env["core.produto"].create({"sku": f"VP-{uuid.uuid4().hex[:6]}", "nome": "Produto VP", "preco_base": D("10")})


# ------------------------------------------------------------------ venda.pedido
def test_venda_nasce_com_vendedor_logado_e_fatura_herda(make_env):
    with make_env("A") as env:
        vend = _pessoa(env, "Vendedora Logada", eh_vendedor=True)
        e = _como(env, _usuario(env, vend))
        cli, prod = _cliente(e), _produto(e)
        ped = e["venda.pedido"].create({"parceiro_id": cli.id, "item_ids": [("create", {
            "produto_id": prod.id, "descricao": "Item", "quantidade": D("1"), "preco_unitario": D("10")})]})
        assert ped.vendedor_id == vend.id
        fat = F.faturar_venda(e, F.confirmar_venda(e, ped))
        assert fat.vendedor_id == vend.id                                  # a fatura herda da venda


def test_venda_nao_troca_valor_informado_nem_vazio_de_proposito(make_env):
    with make_env("A") as env:
        logado = _pessoa(env, "Logado", eh_vendedor=True)
        outro = _pessoa(env, "Outro vendedor", eh_vendedor=True)
        e = _como(env, _usuario(env, logado))
        assert e["venda.pedido"].create({"vendedor_id": outro.id}).vendedor_id == outro.id
        assert e["venda.pedido"].create({"vendedor_id": None}).vendedor_id is None


def test_fatura_da_venda_sem_vendedor_herda_vazio(make_env):
    with make_env("A") as env:
        cli, prod = _cliente(env), _produto(env)
        ped = env["venda.pedido"].create({"parceiro_id": cli.id, "item_ids": [("create", {
            "produto_id": prod.id, "descricao": "Item", "quantidade": D("1"), "preco_unitario": D("10")})]})
        e = _como(env, _usuario(env, _pessoa(env, "Logado", eh_vendedor=True)))
        fat = F.faturar_venda(e, F.confirmar_venda(e, e["venda.pedido"].browse([ped.id])))
        assert fat.vendedor_id is None                                     # origem manda, não o logado


def test_sem_pessoa_ligada_ou_sem_marca_fica_vazio(make_env):
    with make_env("A") as env:
        sem_ligacao = _como(env, _usuario(env))
        assert sem_ligacao["venda.pedido"].create({}).vendedor_id is None
        sem_marca = _como(env, _usuario(env, _pessoa(env, "Só funcionário")))
        assert sem_marca["venda.pedido"].create({}).vendedor_id is None
        inativo = _pessoa(env, "Inativo", eh_vendedor=True)
        u = _usuario(env, inativo)
        inativo.write({"ativo": False})
        assert _como(env, u)["venda.pedido"].create({}).vendedor_id is None
        assert env["venda.pedido"].create({}).vendedor_id is None          # sistema (sem usuário)


def test_pessoa_de_outra_empresa_nao_entra(make_env):
    with make_env("A", allowed="AB") as env:
        vend = _pessoa(env.with_company(env.company_ids[1]), "Vendedor da B", eh_vendedor=True)
        e = _como(env, _usuario(env, vend))
        assert parceiro_do_usuario(e, "vendedor") is None
        assert e["venda.pedido"].create({}).vendedor_id is None


def test_registro_existente_nao_muda(make_env):
    with make_env("A") as env:
        ped = env["venda.pedido"].create({"ref": "antigo"})
        e = _como(env, _usuario(env, _pessoa(env, "Logado", eh_vendedor=True)))
        e["venda.pedido"].browse([ped.id]).write({"ref": "editado"})
        assert e["venda.pedido"].browse([ped.id]).vendedor_id is None


# ------------------------------------------------------------------ compra.pedido
def test_compra_nasce_com_comprador_logado(make_env):
    with make_env("A") as env:
        comp = _pessoa(env, "Comprador Logado", eh_comprador=True)
        e = _como(env, _usuario(env, comp))
        assert e["compra.pedido"].create({}).comprador_id == comp.id
        so_vendedor = _como(env, _usuario(env, _pessoa(env, "Só vende", eh_vendedor=True)))
        assert so_vendedor["compra.pedido"].create({}).comprador_id is None


# ------------------------------------------------------------------ fin.movimento
def test_fatura_manual_de_cliente_e_fornecedor(make_env):
    with make_env("A") as env:
        pessoa = _pessoa(env, "Vende e compra", eh_vendedor=True, eh_comprador=True)
        e = _como(env, _usuario(env, pessoa))
        venda = e["fin.movimento"].create({"tipo": "venda"})
        assert venda.vendedor_id == pessoa.id and venda.comprador_id is None
        compra = e["fin.movimento"].create({"tipo": "compra"})
        assert compra.comprador_id == pessoa.id and compra.vendedor_id is None
        lanc = e["fin.movimento"].create({"tipo": "lancamento"})
        assert lanc.vendedor_id is None and lanc.comprador_id is None


def test_formulario_novo_ja_abre_preenchido(make_env):
    with make_env("A") as env:
        pessoa = _pessoa(env, "Na tela", eh_vendedor=True)
        e = _como(env, _usuario(env, pessoa))
        assert registry["venda.pedido"]._fields["vendedor_id"].get_default(e) == pessoa.id
        assert padroes_do_formulario(e, registry["fin.movimento"], {"tipo": "venda"})["vendedor_id"] == pessoa.id
        assert "vendedor_id" not in padroes_do_formulario(e, registry["fin.movimento"], {"tipo": "lancamento"})


# ------------------------------------------------------------------ svc.ordem / svc.apontamento
def test_os_e_apontamento_nascem_com_o_funcionario_logado(make_env):
    with make_env("A") as env:
        func = _pessoa(env, "Técnico Logado")                             # basta ser funcionário
        e = _como(env, _usuario(env, func))
        cli = _cliente(e)
        ordem = e["svc.ordem"].create({"parceiro_id": cli.id, "defeito": "Não liga", "atende": "equipamento"})
        assert ordem.funcionario_id == func.id
        ap = e["svc.apontamento"].create({"ordem_id": ordem.id, "inicio": dt.datetime.now(dt.timezone.utc)})
        assert ap.tecnico_id == func.id
        outro = _pessoa(env, "Outro técnico")
        assert e["svc.ordem"].create({"parceiro_id": cli.id, "defeito": "x", "atende": "equipamento",
                                      "funcionario_id": outro.id}).funcionario_id == outro.id


def test_os_sem_funcionario_ligado_fica_vazia(make_env):
    with make_env("A") as env:
        e = _como(env, _usuario(env))
        ordem = e["svc.ordem"].create({"parceiro_id": _cliente(e).id, "defeito": "x", "atende": "equipamento"})
        assert ordem.funcionario_id is None


# ------------------------------------------------------------------ entrada.nota
def test_nota_de_entrada_nasce_com_o_comprador_logado(make_env):
    with make_env("A") as env:
        comp = _pessoa(env, "Comprador da nota", eh_comprador=True)
        e = _como(env, _usuario(env, comp))
        nota = e["entrada.nota"].create({"chave": "9" * 44})
        assert nota.responsavel_id == comp.id
