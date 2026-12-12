"""Portal do cliente: entrega padrão por cidade/bairro, fechamento em etapas e minha conta."""

from __future__ import annotations

from decimal import Decimal

import pytest

from mooduo import db
from mooduo.addons.mooduo_entregas import conta_cliente as CONTA
from mooduo.addons.mooduo_entregas import entrega_padrao as PAD
from mooduo.addons.mooduo_entregas import fechamento as FEC
from mooduo.orm import AccessError, Environment, Filter
from tests.qa_helpers import _admin, empresa_isolada  # noqa: F401  (fixture)

ENDERECO = {
    "cep": "76825-481", "logradouro": "Av. Calama", "numero": "1000", "complemento": "",
    "bairro": "Planalto", "cidade": "Porto Velho", "uf": "RO",
}


def _metodo(env, *, com_locais=True):
    metodo = env["entrega.metodo"].create({
        "nome": "Entrega padrão", "padrao": True, "prazo": "hoje, em até 2 horas", "ativo": True})
    if com_locais:
        env["entrega.metodo_local"].create({
            "metodo_id": metodo.id, "cidade": "Porto Velho", "uf": "RO",
            "bairro": None, "valor": Decimal("15.00"), "ativo": True})
        env["entrega.metodo_local"].create({
            "metodo_id": metodo.id, "cidade": "Porto Velho", "uf": "RO",
            "bairro": "Planalto", "valor": Decimal("9.90"), "ativo": True})
    return metodo


def _cliente(env, nome="Cliente Portal", **kw):
    vals = {"nome": nome, "eh_cliente": True, "cep": "76825-481", "logradouro": "Av. Calama",
            "numero": "1000", "bairro": "Planalto", "cidade": "Porto Velho", "estado": "RO"}
    vals.update(kw)
    return env["core.parceiro"].create(vals)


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


def test_bairro_definido_puxa_valor_e_compoe_total(make_env):
    with make_env("A") as env:
        _metodo(env)
        ped = _pedido(env, _cliente(env))
        prep = FEC.preparar(env, ped.id)
        assert prep["entrega_resultado"]["situacao"] == "aplicado"
        assert prep["entrega_resultado"]["valor"] == Decimal("9.90")
        ped = env["venda.pedido"].browse([ped.id])
        assert ped.frete_transportadora == "padrao"
        assert ped.frete_servico == "Entrega padrão"
        assert ped.total == Decimal("109.90")


def test_cidade_sem_bairro_listado_usa_padrao_da_cidade_com_normalizacao(make_env):
    with make_env("A") as env:
        _metodo(env)
        achado = PAD.buscar_valor(env, env.company_id, {
            "cidade": "  PORTO   VELHO ", "bairro": "Bairro Não Listado", "uf": "ro"})
        assert achado["valor"] == Decimal("15.00")
        assert achado["bairro_especifico"] is False
        # UF diferente não casa cidade homônima; sem UF, linha com UF também não arrisca
        assert PAD.buscar_valor(env, env.company_id, {
            "cidade": "Porto Velho", "bairro": "Planalto", "uf": "AC"}) is None
        assert PAD.buscar_valor(env, env.company_id, {
            "cidade": "Porto Velho", "bairro": "Planalto", "uf": ""}) is None


def test_sem_correspondencia_nao_quebra_e_limpa_valor_padrao_antigo(make_env):
    with make_env("A") as env:
        _metodo(env)
        ped = _pedido(env, _cliente(env))
        FEC.calcular_entrega(env, ped.id, ENDERECO)
        assert env["venda.pedido"].browse([ped.id]).total == Decimal("109.90")

        outro = {**ENDERECO, "cidade": "Ji-Paraná", "bairro": "Centro", "cep": "76900-000"}
        calculo = FEC.calcular_entrega(env, ped.id, outro)
        assert calculo["entrega_resultado"]["situacao"] == "sem_correspondencia"
        assert "entrega a combinar" in calculo["entrega_resultado"]["mensagem"]
        ped = env["venda.pedido"].browse([ped.id])
        assert not ped.frete_valor and ped.total == Decimal("100.00")


def test_fechamento_endereco_entrega_pagamento_e_lancamentos(make_env):
    with make_env("A") as env:
        _metodo(env)
        cli = _cliente(env)
        forma = env["pgto.forma"].create({"nome": "PIX portal", "tipo": "pix", "ativo": True})
        ped = _pedido(env, cli)
        resultado = FEC.finalizar(
            env, ped.id, forma_pagamento_id=str(forma.id), endereco=ENDERECO,
            salvar_endereco=True, rotulo_endereco="Casa")
        assert resultado["entrega_resultado"]["valor"] == Decimal("9.90")
        assert resultado["pedido"].estado == "faturado"
        assert resultado["fatura"].estado == "lancado"
        assert Decimal(str(resultado["fatura"].valor_total)) == Decimal("109.90")
        assert len(resultado["parcelas"]) == 1
        assert Decimal(str(resultado["parcelas"][0].valor)) == Decimal("109.90")
        assert resultado["carrinho"] is not None
        linhas = env["fin.movimento_linha"].search(
            Filter.eq("movimento_id", resultado["fatura"].id))
        assert any("Frete — Entrega padrão" in (ln.nome or "") for ln in linhas)
        salvos = PAD.enderecos_do_cliente(env, cli.id, env.company_id)
        assert len(salvos) == 1 and salvos[0]["padrao"] is True
        # finalizar de novo não duplica
        de_novo = FEC.finalizar(env, ped.id, forma_pagamento_id=str(forma.id))
        assert de_novo["fatura"].id == resultado["fatura"].id
        assert env["fin.movimento"].search_count(Filter.eq("venda_id", ped.id)) == 1


def test_so_admin_altera_metodo_e_valores(make_env):
    with make_env("A") as env:
        metodo = _metodo(env)
        usuario = env["core.user"].create({
            "login": "operador.entregas", "nome": "Operador", "company_ids": [env.company_id],
            "company_id": env.company_id, "is_admin": False, "nova_senha": "senha123"})
        e = _como(env, usuario)
        with pytest.raises(AccessError, match="Só administradores"):
            e["entrega.metodo"].create({"nome": "Outra", "padrao": False})
        with pytest.raises(AccessError, match="Só administradores"):
            e["entrega.metodo"].browse([metodo.id]).write({"prazo": "amanhã"})
        local = e["entrega.metodo_local"].search(Filter.eq("metodo_id", metodo.id), limit=1)
        with pytest.raises(AccessError, match="Só administradores"):
            local.write({"valor": Decimal("1.00")})


def test_valor_duplicado_e_negativo_sao_recusados(make_env):
    with make_env("A") as env:
        metodo = _metodo(env)
        with pytest.raises(ValueError, match="Já existe valor"):
            env["entrega.metodo_local"].create({
                "metodo_id": metodo.id, "cidade": "porto velho", "uf": "RO",
                "bairro": "PLANALTO", "valor": Decimal("5.00")})
        with pytest.raises(ValueError, match="não pode ser negativo"):
            env["entrega.metodo_local"].create({
                "metodo_id": metodo.id, "cidade": "Candeias do Jamari", "uf": "RO",
                "bairro": None, "valor": Decimal("-1.00")})


def test_minha_conta_isola_clientes_e_cobre_entrega_endereco_pagamento_avaliacao(make_env):
    with make_env("A") as env:
        _metodo(env)
        ana = _cliente(env, "Ana Cliente")
        bia = _cliente(env, "Bia Cliente")
        forma = env["pgto.forma"].create({"nome": "PIX conta", "tipo": "pix", "ativo": True})

        ped_ana = _pedido(env, ana)
        resultado = FEC.finalizar(env, ped_ana.id, forma_pagamento_id=str(forma.id),
                                  endereco=ENDERECO, salvar_endereco=True)
        ped_bia = _pedido(env, bia, "50.00")
        FEC.finalizar(env, ped_bia.id, forma_pagamento_id=str(forma.id), endereco=ENDERECO)

        # isolamento: Ana não vê nem detalha a compra da Bia
        assert [c["id"] for c in CONTA.compras(env, ana)] == [str(ped_ana.id)]
        assert CONTA.compra(env, ana, ped_bia.id) is None
        assert [c["id"] for c in CONTA.a_caminho(env, ana)] == [str(ped_ana.id)]
        assert CONTA.para_avaliar(env, ana) == []
        with pytest.raises(CONTA.ContaClienteErro, match="depois que a entrega"):
            CONTA.avaliar(env, ana, ped_ana.id, 5)

        # endereço salvo no fechamento é reaproveitado e vira padrão
        enderecos = CONTA.enderecos(env, ana)
        assert len(enderecos) == 1 and enderecos[0]["padrao"] is True
        outro = CONTA.salvar_endereco(env, ana, {**ENDERECO, "numero": "2000", "bairro": "Centro"},
                                      rotulo="Trabalho", padrao=True)
        assert outro["padrao"] is True
        assert [e["padrao"] for e in CONTA.enderecos(env, ana)].count(True) == 1
        with pytest.raises(Exception, match="não está entre os seus endereços"):
            CONTA.remover_endereco(env, bia, outro["id"])

        # preferência de pagamento sem dado sensível vira padrão do fechamento
        pref = CONTA.salvar_preferencia_pagamento(env, ana, forma.id, apelido="Meu Pix", padrao=True)
        assert pref["padrao"] is True
        novo = _pedido(env, ana, "20.00")
        resumo = FEC.resumo(env, novo.id)
        assert resumo["forma_id"] == str(forma.id)
        assert resumo["endereco_id"] == outro["id"]  # endereço padrão reaproveitado

        # entrega concluída abre avaliação, uma só
        carrinho = resultado["carrinho"]
        for item in env["ped.carrinho_item"].search(Filter.eq("carrinho_id", carrinho.id)):
            item.write({"quantidade_feita": item.quantidade})
        assert [c["id"] for c in CONTA.para_avaliar(env, ana)] == [str(ped_ana.id)]
        avaliacao = CONTA.avaliar(env, ana, ped_ana.id, 5, "Chegou rápido")
        assert avaliacao == {"nota": 5, "comentario": "Chegou rápido"}
        assert CONTA.para_avaliar(env, ana) == []
        with pytest.raises(CONTA.ContaClienteErro, match="já foi avaliada"):
            CONTA.avaliar(env, ana, ped_ana.id, 4)
        with pytest.raises(CONTA.ContaClienteErro, match="não encontrada"):
            CONTA.avaliar(env, bia, ped_ana.id, 5)


def test_telas_do_portal_abrem_e_metodos_sao_so_do_admin():
    from fastapi.testclient import TestClient

    import mooduo.web.app as A
    from mooduo.seed import ADMIN_PASSWORD

    c = TestClient(A.app)
    assert c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 200
    r = c.get("/entregas/metodos")
    assert r.status_code == 200 and "Métodos de entrega" in r.text
    r = c.get("/entregas/minha-conta")
    assert r.status_code == 200 and "Minha conta" in r.text


def test_minha_conta_abre_para_cliente_comum_com_as_secoes():
    from fastapi.testclient import TestClient

    import mooduo.web.app as A

    c = TestClient(A.app)
    assert c.post("/login", data={"login": "ana", "senha": "mooduo"}).status_code == 200
    r = c.get("/entregas/minha-conta")
    assert r.status_code == 200
    for secao in ("Minhas compras", "A caminho", "Meus endereços",
                  "Minhas formas de pagamento", "Pedidos para avaliar"):
        assert secao in r.text
    assert "não guarda número de cartão" in r.text
    r = c.get("/entregas/metodos", follow_redirects=False)
    assert r.status_code in {302, 303, 403}  # configuração de valores: só administrador


def test_fechamento_web_em_etapas_calcula_entrega_e_confirma(empresa_isolada):
    import uuid

    from fastapi.testclient import TestClient

    import mooduo.web.app as A
    from mooduo import db

    # empresa isolada: forma/fatura gravadas de verdade nao sujam a empresa A
    _admin().execute("UPDATE core_user SET is_admin = true WHERE id = %s", (empresa_isolada.user_id,))
    sufixo = uuid.uuid4().hex[:6]
    with db.init_pool().connection() as conn:
        cid = empresa_isolada.id
        with db.env_transaction(conn, user_id=None, company_id=cid, company_ids=[cid]) as env:
            metodo = env["entrega.metodo"].create({
                "nome": f"Entrega padrão {sufixo}", "padrao": True,
                "prazo": "hoje, em até 2 horas", "ativo": True})
            env["entrega.metodo_local"].create({
                "metodo_id": metodo.id, "cidade": "Porto Velho", "uf": "RO",
                "bairro": "Planalto", "valor": Decimal("9.90"), "ativo": True})
            env["entrega.metodo_local"].create({
                "metodo_id": metodo.id, "cidade": "Porto Velho", "uf": "RO",
                "bairro": None, "valor": Decimal("15.00"), "ativo": True})
            cli = _cliente(env, f"Cliente Web {sufixo}")
            forma = env["pgto.forma"].create({
                "nome": f"PIX web {sufixo}", "tipo": "pix", "ativo": True})
            ped = _pedido(env, cli)
            pedido_id, forma_id = ped.id, forma.id

    c = TestClient(A.app)
    assert c.post("/login", data={"login": empresa_isolada.login, "senha": empresa_isolada.senha}).status_code == 200
    r = c.get("/entregas/metodos/novo")
    assert r.status_code == 200 and "Valores por cidade e bairro" in r.text

    r = c.get(f"/entregas/fechamento/{pedido_id}")
    assert r.status_code == 200
    for texto in ("1. Endereço de entrega", "2. Entrega", "3. Pagamento",
                  "4. Cupom de desconto", "5. Revisão", "Entrega calculada", "R$ 9,90", "R$ 109,90"):
        assert texto in r.text

    r = c.post(f"/entregas/fechamento/{pedido_id}/calcular-entrega",
               data={**ENDERECO, "bairro": "Centro", "forma_pagamento_id": str(forma_id)})
    assert r.status_code == 200 and "valor padrão da cidade" in r.text and "R$ 115,00" in r.text

    r = c.post(f"/entregas/fechamento/{pedido_id}/finalizar",
               data={**ENDERECO, "forma_pagamento_id": str(forma_id), "salvar_endereco": "1"},
               follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"] == f"/entregas/fechamento/{pedido_id}/confirmacao"
    r = c.get(r.headers["location"])
    assert r.status_code == 200 and "Compra confirmada" in r.text and "R$ 109,90" in r.text
