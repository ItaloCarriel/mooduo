"""Melhorias do fechamento/área do cliente: vínculo ao cliente, CEP, cupom,
retirada, frete grátis, janelas, avaliação por item e linha do tempo."""

from __future__ import annotations

import uuid
from datetime import date, timedelta
from decimal import Decimal

import pytest

from mooduo import db
from mooduo.addons.mooduo_entregas import conta_cliente as CONTA
from mooduo.addons.mooduo_entregas import cupom as CUP
from mooduo.addons.mooduo_entregas import entrega_padrao as PAD
from mooduo.addons.mooduo_entregas import fechamento as FEC
from mooduo.orm import Environment, Filter
from tests.qa_helpers import _admin, empresa_isolada  # noqa: F401  (fixture)

ENDERECO = {
    "cep": "76825-481", "logradouro": "Av. Calama", "numero": "1000", "complemento": "",
    "bairro": "Planalto", "cidade": "Porto Velho", "uf": "RO",
}


def _metodo(env, **kw):
    vals = {"nome": "Entrega padrão", "padrao": True, "prazo": "hoje", "ativo": True}
    vals.update(kw)
    metodo = env["entrega.metodo"].create(vals)
    env["entrega.metodo_local"].create({
        "metodo_id": metodo.id, "cidade": "Porto Velho", "uf": "RO",
        "bairro": "Planalto", "valor": Decimal("9.90"), "ativo": True})
    return metodo


def _cliente(env, nome="Cliente Portal"):
    return env["core.parceiro"].create({
        "nome": nome, "eh_cliente": True, "cep": "76825-481", "logradouro": "Av. Calama",
        "numero": "1000", "bairro": "Planalto", "cidade": "Porto Velho", "estado": "RO"})


def _pedido(env, cliente, valor="100.00"):
    return env["venda.pedido"].create({"parceiro_id": cliente.id, "item_ids": [
        ("create", {"descricao": "Produto", "quantidade": Decimal("1"),
                    "preco_unitario": Decimal(valor)})]})


def _como(env, usuario):
    node_id, tag = db.node_identity(env.conn)
    e = Environment(env.conn, user_id=usuario.id, company_id=env.company_id,
                    company_ids=list(env.company_ids), node_id=node_id, node_tag=tag)
    e.apply_db_context()
    return e


def _usuario_cliente(env, cliente, login):
    usuario = env["core.user"].create({
        "login": login, "nome": cliente.nome, "company_id": env.company_id,
        "company_ids": [env.company_id], "nova_senha": "senha-teste"})
    usuario.write({"parceiro_id": cliente.id})
    return usuario


# --------------------------------------------------------------------------- 1. fechamento amarrado ao cliente
def test_cliente_so_fecha_o_proprio_pedido(make_env):
    with make_env("A") as env:
        _metodo(env)
        ana, bia = _cliente(env, "Ana"), _cliente(env, "Bia")
        ped_ana, ped_bia = _pedido(env, ana), _pedido(env, bia)
        forma = env["pgto.forma"].create({"nome": "PIX melhorias", "tipo": "pix", "ativo": True})
        env_ana = _como(env, _usuario_cliente(env, ana, "ana.cliente"))

        # pedido alheio não existe para a cliente: nem vê, nem calcula, nem finaliza
        assert FEC.preparar(env_ana, ped_bia.id) is None
        assert FEC.resumo(env_ana, ped_bia.id) is None
        with pytest.raises(FEC.FechamentoErro, match="não encontrado"):
            FEC.calcular_entrega(env_ana, ped_bia.id, ENDERECO)
        with pytest.raises(FEC.FechamentoErro, match="não encontrado"):
            FEC.finalizar(env_ana, ped_bia.id, forma_pagamento_id=str(forma.id), endereco=ENDERECO)
        with pytest.raises(FEC.FechamentoErro, match="não encontrado"):
            FEC.aplicar_cupom(env_ana, ped_bia.id, "X")

        # o próprio pedido fecha normalmente
        resultado = FEC.finalizar(env_ana, ped_ana.id, forma_pagamento_id=str(forma.id),
                                  endereco=ENDERECO)
        assert resultado["pedido"].estado == "faturado"
        # operador (sistema/admin) continua fechando qualquer pedido
        assert FEC.resumo(env, ped_bia.id) is not None


# --------------------------------------------------------------------------- 2. CEP
def test_completar_pelo_cep_sem_travar():
    def consulta_ok(cep):
        assert cep == "76825481"
        return {"logradouro": "Avenida Calama", "bairro": "Planalto",
                "municipio": "Porto Velho", "uf": "RO"}

    e = PAD.completar_pelo_cep({"cep": "76825-481", "numero": "1000"}, consultar=consulta_ok)
    assert e == {"cep": "76825481", "logradouro": "Avenida Calama", "numero": "1000",
                 "complemento": "", "bairro": "Planalto", "cidade": "Porto Velho", "uf": "RO"}
    # o que a pessoa digitou ganha da consulta
    e = PAD.completar_pelo_cep({**ENDERECO, "bairro": "Meu Bairro"}, consultar=consulta_ok)
    assert e["bairro"] == "Meu Bairro"

    def consulta_fora(cep):
        raise RuntimeError("offline")

    e = PAD.completar_pelo_cep({"cep": "76825481"}, consultar=consulta_fora)
    assert e["cidade"] == ""  # degrada gracioso: segue manual, sem exceção


# --------------------------------------------------------------------------- 3. cupom
def test_cupom_percentual_e_valor_compoem_total_e_fatura(make_env):
    with make_env("A") as env:
        _metodo(env)
        cli = _cliente(env)
        forma = env["pgto.forma"].create({"nome": "PIX melhorias", "tipo": "pix", "ativo": True})
        env["entrega.cupom"].create({"codigo": "bemvindo10", "tipo": "percentual",
                                     "valor": Decimal("10"), "ativo": True})
        ped = _pedido(env, cli, "100.00")
        aplicado = FEC.aplicar_cupom(env, ped.id, " BEMVINDO10 ")
        assert aplicado["cupom_resultado"]["desconto"] == Decimal("10.00")
        ped = env["venda.pedido"].browse([ped.id])
        assert ped.cupom_codigo == "BEMVINDO10" and ped.desconto_valor == Decimal("10.00")

        resultado = FEC.finalizar(env, ped.id, forma_pagamento_id=str(forma.id), endereco=ENDERECO)
        # 100 - 10 (cupom) + 9,90 (entrega) = 99,90 no pedido e na fatura
        assert resultado["total"] == Decimal("99.90")
        assert Decimal(str(resultado["fatura"].valor_total)) == Decimal("99.90")
        assert Decimal(str(resultado["parcelas"][0].valor)) == Decimal("99.90")

        # cupom de valor fixo, removível antes de fechar
        env["entrega.cupom"].create({"codigo": "MENOS20", "tipo": "valor",
                                     "valor": Decimal("20"), "ativo": True})
        ped2 = _pedido(env, cli, "50.00")
        FEC.aplicar_cupom(env, ped2.id, "MENOS20")
        assert env["venda.pedido"].browse([ped2.id]).total == Decimal("30.00")
        FEC.remover_cupom(env, ped2.id)
        ped2 = env["venda.pedido"].browse([ped2.id])
        assert not ped2.cupom_codigo and ped2.total == Decimal("50.00")


def test_cupom_validade_minimo_limite_e_recalculo(make_env):
    with make_env("A") as env:
        _metodo(env)
        cli = _cliente(env)
        forma = env["pgto.forma"].create({"nome": "PIX melhorias", "tipo": "pix", "ativo": True})
        ontem = date.today() - timedelta(days=1)
        env["entrega.cupom"].create({"codigo": "VENCIDO", "tipo": "valor", "valor": Decimal("5"),
                                     "validade_fim": ontem, "ativo": True})
        env["entrega.cupom"].create({"codigo": "MINIMO", "tipo": "valor", "valor": Decimal("5"),
                                     "valor_minimo": Decimal("200"), "ativo": True})
        env["entrega.cupom"].create({"codigo": "UNICO", "tipo": "valor", "valor": Decimal("5"),
                                     "limite_usos": 1, "ativo": True})
        ped = _pedido(env, cli, "100.00")
        with pytest.raises(FEC.FechamentoErro, match="venceu"):
            FEC.aplicar_cupom(env, ped.id, "VENCIDO")
        with pytest.raises(FEC.FechamentoErro, match="a partir de R\\$ 200,00"):
            FEC.aplicar_cupom(env, ped.id, "MINIMO")
        with pytest.raises(FEC.FechamentoErro, match="não encontrado"):
            FEC.aplicar_cupom(env, ped.id, "NAOEXISTE")

        FEC.aplicar_cupom(env, ped.id, "UNICO")
        FEC.finalizar(env, ped.id, forma_pagamento_id=str(forma.id), endereco=ENDERECO)
        ped2 = _pedido(env, cli, "100.00")
        with pytest.raises(FEC.FechamentoErro, match="limite de usos"):
            FEC.aplicar_cupom(env, ped2.id, "UNICO")

        # percentual recalcula quando os itens mudam; inválido sai com aviso ao abrir
        env["entrega.cupom"].create({"codigo": "DEZ", "tipo": "percentual",
                                     "valor": Decimal("10"), "valor_minimo": Decimal("80"),
                                     "ativo": True})
        ped3 = _pedido(env, cli, "100.00")
        FEC.aplicar_cupom(env, ped3.id, "DEZ")
        item = env["venda.item"].search(Filter.eq("pedido_id", ped3.id), limit=1)
        item.write({"preco_unitario": Decimal("50.00")})  # cai abaixo do mínimo
        prep = FEC.preparar(env, ped3.id)
        assert prep["cupom_resultado"]["removido"] is True
        assert not env["venda.pedido"].browse([ped3.id]).cupom_codigo


def test_cupom_so_admin_configura(make_env):
    with make_env("A") as env:
        cli = _cliente(env)
        env_cli = _como(env, _usuario_cliente(env, cli, "cli.cupom"))
        with pytest.raises(Exception, match="administradores"):
            env_cli["entrega.cupom"].create({"codigo": "X1", "tipo": "valor",
                                             "valor": Decimal("5"), "ativo": True})


def test_cupom_respeita_limite_de_desconto_do_operador(make_env):
    with make_env("A") as env:
        _metodo(env)
        cli = _cliente(env)
        env["entrega.cupom"].create({"codigo": "DEZ", "tipo": "percentual",
                                     "valor": Decimal("10"), "ativo": True})
        env["entrega.cupom"].create({"codigo": "CINCO", "tipo": "percentual",
                                     "valor": Decimal("5"), "ativo": True})
        operador = env["core.user"].create({
            "login": "operador.limite", "nome": "Operador", "company_id": env.company_id,
            "company_ids": [env.company_id], "nova_senha": "senha-teste",
            "desconto_maximo_percentual": Decimal("5")})
        env_op = _como(env, operador)
        ped = _pedido(env, cli, "100.00")
        with pytest.raises(FEC.FechamentoErro, match="passa do seu limite"):
            FEC.aplicar_cupom(env_op, ped.id, "DEZ")
        aplicado = FEC.aplicar_cupom(env_op, ped.id, "CINCO")
        assert aplicado["cupom_resultado"]["desconto"] == Decimal("5.00")


# --------------------------------------------------------------------------- 4/5/6. retirada, frete grátis, janelas
def test_retirada_na_loja_sem_valor_e_sem_endereco(make_env):
    with make_env("A") as env:
        _metodo(env, permite_retirada=True, endereco_retirada="Av. Calama, 1000 — balcão")
        cli = _cliente(env)
        forma = env["pgto.forma"].create({"nome": "PIX melhorias", "tipo": "pix", "ativo": True})
        ped = _pedido(env, cli, "100.00")
        resultado = FEC.finalizar(env, ped.id, forma_pagamento_id=str(forma.id),
                                  endereco={}, opcao="retirada")
        ped = resultado["pedido"]
        assert ped.frete_transportadora == "retirada" and not ped.frete_valor
        assert resultado["total"] == Decimal("100.00")
        assert "Retire na loja" in resultado["entrega_resultado"]["mensagem"]
        compra = CONTA.compra(env, cli, ped.id)
        assert compra["retirada"] is True

        # sem a opção configurada, retirada é recusada com erro claro
        metodo = PAD.metodo_padrao(env, env.company_id)
        metodo.write({"permite_retirada": False})
        ped2 = _pedido(env, cli, "10.00")
        with pytest.raises(FEC.FechamentoErro, match="retirada na loja não está disponível"):
            FEC.calcular_entrega(env, ped2.id, {}, opcao="retirada")


def test_frete_gratis_por_faixa_de_valor(make_env):
    with make_env("A") as env:
        _metodo(env, frete_gratis_acima=Decimal("150.00"))
        cli = _cliente(env)
        ped = _pedido(env, cli, "100.00")
        calculo = FEC.calcular_entrega(env, ped.id, ENDERECO)
        assert calculo["entrega_resultado"]["situacao"] == "aplicado"
        assert calculo["entrega_resultado"]["valor"] == Decimal("9.90")

        ped2 = _pedido(env, cli, "200.00")
        calculo = FEC.calcular_entrega(env, ped2.id, ENDERECO)
        assert calculo["entrega_resultado"]["situacao"] == "frete_gratis"
        assert calculo["entrega_resultado"]["valor"] == Decimal("0.00")
        ped2 = env["venda.pedido"].browse([ped2.id])
        assert ped2.frete_servico == "Entrega padrão" and ped2.total == Decimal("200.00")


def test_janelas_de_entrega_escolha_obrigatoria_e_validada(make_env):
    with make_env("A") as env:
        metodo = _metodo(env)
        env["entrega.metodo_janela"].create({
            "metodo_id": metodo.id, "rotulo": "Manhã", "hora_inicio": "8:00",
            "hora_fim": "12:00", "sequencia": 1, "ativo": True})
        env["entrega.metodo_janela"].create({
            "metodo_id": metodo.id, "rotulo": "Tarde", "hora_inicio": "13:00",
            "hora_fim": "18:00", "sequencia": 2, "ativo": True})
        with pytest.raises(ValueError, match="terminar depois"):
            env["entrega.metodo_janela"].create({
                "metodo_id": metodo.id, "hora_inicio": "18:00", "hora_fim": "13:00"})
        cli = _cliente(env)
        forma = env["pgto.forma"].create({"nome": "PIX melhorias", "tipo": "pix", "ativo": True})
        ped = _pedido(env, cli)
        assert [j["texto"] for j in FEC.resumo(env, ped.id)["janelas"]] == \
            ["Manhã · 08:00–12:00", "Tarde · 13:00–18:00"]
        with pytest.raises(FEC.FechamentoErro, match="janela de entrega"):
            FEC.finalizar(env, ped.id, forma_pagamento_id=str(forma.id), endereco=ENDERECO)
        with pytest.raises(FEC.FechamentoErro, match="janelas de entrega disponíveis"):
            FEC.calcular_entrega(env, ped.id, ENDERECO, janela="Madrugada · 00:00–06:00")
        resultado = FEC.finalizar(env, ped.id, forma_pagamento_id=str(forma.id),
                                  endereco=ENDERECO, janela="Tarde · 13:00–18:00")
        assert resultado["pedido"].entrega_janela == "Tarde · 13:00–18:00"
        assert CONTA.compra(env, cli, ped.id)["janela"] == "Tarde · 13:00–18:00"


# --------------------------------------------------------------------------- 7/8. avaliação por item e linha do tempo
def test_avaliacao_por_item_e_linha_do_tempo(make_env):
    with make_env("A") as env:
        _metodo(env)
        ana, bia = _cliente(env, "Ana"), _cliente(env, "Bia")
        forma = env["pgto.forma"].create({"nome": "PIX melhorias", "tipo": "pix", "ativo": True})
        ped = env["venda.pedido"].create({"parceiro_id": ana.id, "item_ids": [
            ("create", {"descricao": "Produto A", "quantidade": Decimal("1"),
                        "preco_unitario": Decimal("60.00")}),
            ("create", {"descricao": "Produto B", "quantidade": Decimal("2"),
                        "preco_unitario": Decimal("20.00")})]})
        resultado = FEC.finalizar(env, ped.id, forma_pagamento_id=str(forma.id), endereco=ENDERECO)

        compra = CONTA.compra(env, ana, ped.id)
        titulos = [e["titulo"] for e in compra["linha_do_tempo"]]
        assert titulos == ["Compra confirmada", "Fatura gerada", "Preparando para entrega", "Entregue"]
        assert compra["linha_do_tempo"][2]["estado"] == "atual"
        item_a = compra["itens"][0]
        with pytest.raises(CONTA.ContaClienteErro, match="depois que a entrega"):
            CONTA.avaliar_item(env, ana, ped.id, item_a["id"], 5)

        carrinho = resultado["carrinho"]
        for item in env["ped.carrinho_item"].search(Filter.eq("carrinho_id", carrinho.id)):
            item.write({"quantidade_feita": item.quantidade})
        compra = CONTA.compra(env, ana, ped.id)
        assert compra["linha_do_tempo"][-1] == {
            "titulo": "Entregue", "estado": "atual", "data": None,
            "detalhe": "Todos os itens foram entregues."}
        assert all(i["pode_avaliar"] for i in compra["itens"])

        avaliacao = CONTA.avaliar_item(env, ana, ped.id, item_a["id"], 4, "Bom produto")
        assert avaliacao == {"nota": 4, "comentario": "Bom produto"}
        with pytest.raises(CONTA.ContaClienteErro, match="já foi avaliado"):
            CONTA.avaliar_item(env, ana, ped.id, item_a["id"], 5)
        with pytest.raises(CONTA.ContaClienteErro, match="não encontrada"):
            CONTA.avaliar_item(env, bia, ped.id, compra["itens"][1]["id"], 5)
        compra = CONTA.compra(env, ana, ped.id)
        assert compra["itens"][0]["avaliacao"]["nota"] == 4
        assert compra["itens"][1]["pode_avaliar"] is True


# --------------------------------------------------------------------------- telas
def test_telas_cupons_e_fechamento_com_melhorias(empresa_isolada):
    from fastapi.testclient import TestClient

    import mooduo.web.app as A

    # empresa isolada: forma/fatura gravadas de verdade nao sujam a empresa A
    _admin().execute("UPDATE core_user SET is_admin = true WHERE id = %s", (empresa_isolada.user_id,))
    sufixo = uuid.uuid4().hex[:6]
    with db.init_pool().connection() as conn:
        cid = empresa_isolada.id
        with db.env_transaction(conn, user_id=None, company_id=cid, company_ids=[cid]) as env:
            metodo = env["entrega.metodo"].create({
                "nome": f"Entrega padrão {sufixo}", "padrao": True, "ativo": True,
                "permite_retirada": True, "endereco_retirada": "Av. Calama, 1000",
                "frete_gratis_acima": Decimal("150.00")})
            env["entrega.metodo_local"].create({
                "metodo_id": metodo.id, "cidade": "Porto Velho", "uf": "RO",
                "bairro": "Planalto", "valor": Decimal("9.90"), "ativo": True})
            env["entrega.metodo_janela"].create({
                "metodo_id": metodo.id, "rotulo": "Manhã", "hora_inicio": "08:00",
                "hora_fim": "12:00", "ativo": True})
            env["entrega.cupom"].create({
                "codigo": f"BEMVINDO{sufixo}".upper(), "tipo": "percentual",
                "valor": Decimal("10"), "ativo": True})
            cli = _cliente(env, f"Cliente Web {sufixo}")
            forma = env["pgto.forma"].create({"nome": f"PIX {sufixo}", "tipo": "pix", "ativo": True})
            ped = _pedido(env, cli, "100.00")
            pedido_id, forma_id = ped.id, forma.id
            codigo = f"BEMVINDO{sufixo}".upper()

    c = TestClient(A.app)
    assert c.post("/login", data={"login": empresa_isolada.login, "senha": empresa_isolada.senha}).status_code == 200
    r = c.get("/entregas/cupons")
    assert r.status_code == 200 and "Cupons de desconto" in r.text
    r = c.get("/entregas/cupons/novo")
    assert r.status_code == 200 and "Código do cupom" in r.text
    r = c.get("/entregas/metodos/novo")
    assert r.status_code == 200 and "Janelas de entrega" in r.text

    r = c.get(f"/entregas/fechamento/{pedido_id}")
    assert r.status_code == 200
    for texto in ("Retirar na loja", "Janela de entrega", "Manhã · 08:00–12:00",
                  "Frete grátis em compras a partir de R$ 150,00", "Tem um cupom?"):
        assert texto in r.text, texto

    r = c.post(f"/entregas/fechamento/{pedido_id}/cupom",
               data={**ENDERECO, "cupom": codigo, "forma_pagamento_id": str(forma_id)})
    assert r.status_code == 200 and f"Cupom {codigo} aplicado" in r.text and "R$ 99,90" in r.text

    r = c.post(f"/entregas/fechamento/{pedido_id}/finalizar",
               data={**ENDERECO, "forma_pagamento_id": str(forma_id),
                     "janela": "Manhã · 08:00–12:00"},
               follow_redirects=False)
    assert r.status_code == 303
    r = c.get(r.headers["location"])
    assert r.status_code == 200 and "Compra confirmada" in r.text
    assert "Manhã · 08:00–12:00" in r.text and codigo in r.text


def test_usuario_sem_vinculo_nao_vira_operador(make_env):
    with make_env("A") as env:
        _metodo(env)
        cli = _cliente(env)
        ped = _pedido(env, cli)
        usuario = env["core.user"].create({
            "login": "sem.vinculo", "nome": "Sem Vínculo", "company_id": env.company_id,
            "company_ids": [env.company_id], "nova_senha": "senha-teste"})
        # desfaz o vínculo direto no banco (pelo ORM o cadastro automático
        # religa): abrir o fechamento não pode criar vínculo nem virar equipe
        env.conn.execute("UPDATE core_user SET parceiro_id = NULL WHERE id = %s", (usuario.id,))
        env_user = _como(env, usuario)
        assert FEC.resumo(env_user, ped.id) is None
        row = env.conn.execute(
            "SELECT parceiro_id FROM core_user WHERE id = %s", (usuario.id,)).fetchone()
        assert row[0] is None


def test_cupom_reavalia_frete_gratis(make_env):
    with make_env("A") as env:
        _metodo(env, frete_gratis_acima=Decimal("150.00"))
        cli = _cliente(env)
        env["entrega.cupom"].create({"codigo": "MENOS30", "tipo": "valor",
                                     "valor": Decimal("30"), "ativo": True})
        ped = _pedido(env, cli, "160.00")
        calculo = FEC.calcular_entrega(env, ped.id, ENDERECO)
        assert calculo["entrega_resultado"]["situacao"] == "frete_gratis"
        # cupom derruba a mercadoria para 130: o frete volta a ser cobrado
        FEC.aplicar_cupom(env, ped.id, "MENOS30")
        ped = env["venda.pedido"].browse([ped.id])
        assert Decimal(str(ped.frete_valor)) == Decimal("9.90")
        assert ped.total == Decimal("139.90")
        # remover o cupom devolve o frete grátis
        FEC.remover_cupom(env, ped.id)
        ped = env["venda.pedido"].browse([ped.id])
        assert not ped.frete_valor and ped.total == Decimal("160.00")
