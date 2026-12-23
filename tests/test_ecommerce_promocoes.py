"""Campanha automática/cupom: preço mostrado, reserva e pedido sem cobranças reais."""
from decimal import Decimal as D
import secrets
from uuid import uuid4

import pytest

from mooduo.addons.mooduo_ecommerce import configuracao as C, promocoes as P, servico as S
from mooduo.addons.mooduo_website.servico import criar_site, site_da_empresa
from tests.test_promocoes_cadastro import criar


def test_cupom_carrinho_preco_confirmacao_e_cancelamento(make_env):
    with make_env("A") as env:
        site = site_da_empresa(env) or criar_site(env)
        campanha, regra, produto = criar(env, cupom="NATAL")
        regra.write({"limite_itens": D(2)})
        campanha.transicionar("liberada")
        S.publicar_produto(env, site, produto.id, ativo=True, categoria=None, descricao="Produto sintético")
        entrega = C.salvar_configuracao(env, "entregas", {
            "nome": "Retirada promoção " + uuid4().hex[:5], "tipo": "retirada", "valor": "0", "ativo": "1"})
        pagamento = C.salvar_configuracao(env, "pagamentos", {
            "nome": "Pagamento promoção " + uuid4().hex[:5], "tipo": "a_combinar", "ativo": "1"})
        S.configurar_compra_visitante(env, site, True)
        quantidades = {produto.id: 2}
        assert S.carrinho(env, site, quantidades)[1] == D(100)
        assert S.carrinho(env, site, quantidades, "outro")[1] == D(100)
        linhas, total = S.carrinho(env, site, quantidades, "natal")
        assert total == D(90) and linhas[0]["desconto_promocao"] == D(10)
        assert linhas[0]["preco_final"] == D(45)
        chave = uuid4()
        codigo = secrets.token_urlsafe(32)
        args = {"chave": chave, "quantidades": quantidades, "dados": {
            "nome": "Comprador de teste", "email": "promo@example.invalid", "telefone": "",
            "cep": "", "endereco": ""}, "entrega_id": entrega, "pagamento_id": pagamento,
            "codigo_visitante": codigo, "cupom": "natal"}
        with pytest.raises(S.LojaErro, match="total mudou"):
            S.fechar(env, site, **args, total_exibido=D(100))
        numero = S.fechar(env, site, **args, total_exibido=D(90))
        assert S.fechar(env, site, **args, total_exibido=D(90)) == numero
        pid, subtotal = env.conn.execute("SELECT id,subtotal FROM ecommerce_pedido WHERE numero=%s", (numero,)).fetchone()
        assert subtotal == D(90)
        assert env.conn.execute("SELECT estado FROM catalogo_promocao_uso WHERE referencia=%s",
                                (str(pid),)).fetchone()[0] == "reservado"
        # Cota reservada não pode ser utilizada por outro comprador.
        assert S.carrinho(env, site, quantidades, "natal")[1] == D(100)
        # Um cancelamento manual sem cobrança libera cota.
        S.situacao(env, site, pid, "cancelado")
        assert S.carrinho(env, site, quantidades, "natal")[1] == D(90)
        args.update(chave=uuid4(), codigo_visitante=secrets.token_urlsafe(32))
        numero = S.fechar(env, site, **args, total_exibido=D(90))
        pid = env.conn.execute("SELECT id FROM ecommerce_pedido WHERE numero=%s", (numero,)).fetchone()[0]
        venda = S.encaminhar(env, site, pid)
        assert env["venda.pedido"].browse(venda).total == D(90)
        from mooduo.addons.mooduo_fatura import servico as F

        interno = F.confirmar_venda(env, env["venda.pedido"].browse(venda))
        assert interno.total == D(90)
        assert F.faturar_venda(env, interno).valor_total == D(90)
        assert not env.conn.execute("SELECT 1 FROM catalogo_promocao_uso WHERE canal='vendas' AND referencia=%s",
                                    (str(venda),)).fetchone()
        with pytest.raises(ValueError, match="pedido de venda vinculado"):
            S.situacao(env, site, pid, "cancelado")
        campanha.transicionar("encerrada")
        S.situacao(env, site, pid, "pago")
        estado, liquido = env.conn.execute("SELECT estado,liquido FROM catalogo_promocao_uso WHERE referencia=%s",
                                          (str(pid),)).fetchone()
        assert (estado, liquido) == ("confirmado", D(90))


def test_preco_vitrine_com_lista_sem_expor_custo(make_env):
    with make_env("A") as env:
        site = site_da_empresa(env) or criar_site(env)
        campanha, _, produto = criar(env)
        campanha.transicionar("liberada")
        S.publicar_produto(env, site, produto.id, ativo=True, categoria=None, descricao="")
        # Outros testes de concorrência gravam utilizações na empresa A.
        # A vitrine não pode criar nem modificar nenhuma delas.
        sql = "SELECT id,estado,snapshot FROM catalogo_promocao_uso WHERE company_id=%s ORDER BY id"
        antes = env.conn.execute(sql, (env.company_id,)).fetchall()
        linhas = S.catalogo(env, site, publicar=True, produtos=[produto.id], limite=1)
        P.precos_unitarios(env, linhas)
        assert linhas[0]["preco_base"] == D(50)
        assert linhas[0]["preco_promocional"] == D(45)
        assert "custo_unitario" not in linhas[0] and "valor_compra" not in linhas[0]
        assert env.conn.execute(sql, (env.company_id,)).fetchall() == antes


def test_legado_da_ficha_prevalece_sobre_campanha_na_loja(make_env):
    from mooduo import clock
    with make_env("A") as env:
        site = site_da_empresa(env) or criar_site(env)
        campanha, _, produto = criar(env)
        hoje = clock.hoje(env)
        produto.write({"preco_base": D(100), "em_promocao": True, "preco_promocao": D(90),
                       "promocao_inicio": hoje, "promocao_fim": hoje})
        campanha.transicionar("liberada")
        S.publicar_produto(env, site, produto.id, ativo=True, categoria=None, descricao="")
        linhas = S.catalogo(env, site, publicar=True, produtos=[produto.id], limite=1)
        P.precos_unitarios(env, linhas)
        assert linhas[0]["preco_promocional"] == D(90)
        itens, total = S.carrinho(env, site, {produto.id: 1})
        assert total == D(90) and itens[0]["desconto_promocao"] == D(10)
