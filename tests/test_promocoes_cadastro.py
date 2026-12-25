"""Persistência e ciclo de vida: usar exclusivamente banco de testes do projeto."""
from datetime import timedelta
from uuid import uuid4
from decimal import Decimal as D

import pytest

from mooduo import clock
from mooduo.addons.mooduo_catalogo.promocoes_models import regras_da_campanha, dominio_situacao
from mooduo.orm import AccessError, Filter

M = "catalogo.promocao"
R = "catalogo.promocao_regra"


def criar(env, **kw):
    agora = clock.now()
    p = env[M].create({"nome": "Promoção teste", "inicio": agora - timedelta(minutes=1),
                       "fim": agora + timedelta(days=1), "tipo": "percentual", "valor": D("10"), **kw})
    produto = env["core.produto"].create({"nome": "Produto promo sintético", "sku": "PROMO-" + uuid4().hex[:10], "preco_base": D("50")})
    regra = env[R].create({"promocao_id": p.id, "produto_id": produto.id, "preco_minimo": D("1")})
    return p, regra, produto


def test_ciclo_vigencia_e_regra(make_env):
    with make_env("A") as env:
        p, r, _ = criar(env)
        assert p.situacao == "rascunho"
        assert regras_da_campanha(env, p)[0].valor == D("10")
        p.transicionar("liberada")
        p = env[M].browse(p.id)
        assert p.situacao == "ativa"
        assert env[M].search_count(Filter.and_(Filter.eq("id", p.id), dominio_situacao("ativa"))) == 1
        with pytest.raises(ValueError, match="liberadas"):
            p.write({"valor": D("5")})
        with pytest.raises(ValueError, match="rascunho"):
            r.write({"preco_minimo": D("5")})
        with pytest.raises(ValueError, match="rascunho"):
            r.unlink()
        p.transicionar("pausada")
        assert env[M].browse(p.id).situacao == "pausada"
        p.transicionar("liberada")
        p.transicionar("encerrada")
        assert env[M].browse(p.id).situacao == "encerrada"
        with pytest.raises(ValueError, match="Transição"):
            p.transicionar("liberada")


def test_mult_empresa_e_estado_direto(make_env):
    from mooduo.addons.mooduo_catalogo.promocoes_models import conflitos_potenciais

    with make_env("A", rollback=False) as env:
        p, r, prod = criar(env)
        pa, ra, produto = p.id, r.id, prod.id
        with pytest.raises(ValueError, match="liberadas"):
            p.write({"estado": "liberada"})
    with make_env("B", allowed="AB") as env:
        campanha_a = env[M].browse(pa)
        assert campanha_a
        with pytest.raises(AccessError, match="empresa ativa"):
            conflitos_potenciais(env, campanha_a)
    with make_env("B") as env:
        assert not env[M].browse(pa)
        assert not env[R].browse(ra)
        with pytest.raises((AccessError, ValueError)):
            env[R].create({"promocao_id": pa, "produto_id": produto})


def test_agendar_sem_regra_ou_preco_zero(make_env):
    with make_env("A") as env:
        agora = clock.now()
        with pytest.raises(ValueError, match="percentual"):
            env[M].create({"nome": "Sem benefício", "inicio": agora, "fim": agora + timedelta(days=1),
                           "tipo": "percentual", "valor": D("0")})
        p = env[M].create({"nome": "Sem regra", "inicio": agora, "fim": agora + timedelta(days=1),
                           "tipo": "percentual", "valor": D("10")})
        with pytest.raises(ValueError, match="Adicione produtos"):
            p.transicionar("liberada")


def test_formas_nao_aceitam_empresa_diferente_ou_inativa(make_env):
    from tests.test_pdv_fluxo import _forma

    with make_env("B", rollback=False) as env:
        outra = _forma(env, "pix", "Pix de outra empresa").id
    with make_env("A") as env:
        p, _, _ = criar(env)
        ativa = _forma(env, "pix", "Pix")
        inativa = _forma(env, "dinheiro", "Dinheiro inativo")
        inativa.write({"ativo": False})
        for forma in (outra, inativa.id):
            with pytest.raises(AccessError, match="formas ativas"):
                p.write({"forma_ids": [ativa.id, forma]})
        p.write({"forma_pagamento_id": ativa.id})  # API anterior
        assert p.browse(p.id).forma_ids == [ativa.id]
        p.write({"forma_ids": []})
        assert not p.browse(p.id).forma_ids


def test_aviso_de_sobreposicao_respeita_empresa_canal_periodo_e_alvo(make_env):
    from mooduo.addons.mooduo_catalogo.promocoes_models import conflitos_potenciais

    with make_env("A") as env:
        alvo, _, prod = criar(env, canal_vendas=False, canal_ecommerce=False)
        categoria = env["catalogo.categoria"].create({"nome": "Categoria sobreposição teste"})
        prod.write({"categoria_id": categoria.id})
        def outra(nome, **campos):
            p = env[M].create({"nome": nome, "inicio": alvo.inicio,
                               "fim": alvo.fim, "tipo": "percentual", "valor": D(10), **campos})
            return p

        mesma = outra("Mesmo produto")
        env[R].create({"promocao_id": mesma.id, "produto_id": prod.id})
        mesma.transicionar("liberada")
        indireta = outra("Categoria em comum")
        env[R].create({"promocao_id": indireta.id, "categoria_id": categoria.id})
        indireta.transicionar("liberada")
        canal = outra("Outro canal", canal_pdv=False, canal_vendas=True)
        env[R].create({"promocao_id": canal.id, "produto_id": prod.id})
        canal.transicionar("liberada")
        futura = outra("Vigência subsequente")
        futura.write({"inicio": alvo.fim, "fim": alvo.fim+timedelta(days=1)})
        env[R].create({"promocao_id": futura.id, "produto_id": prod.id})
        futura.transicionar("liberada")
        rascunho = outra("Rascunho")
        env[R].create({"promocao_id": rascunho.id, "produto_id": prod.id})
        _, _, outro_prod = criar(env)
        distinta = outra("Outro produto")
        env[R].create({"promocao_id": distinta.id, "produto_id": outro_prod.id})
        distinta.transicionar("liberada")
        alvo.transicionar("liberada")
        assert {c[0] for c in conflitos_potenciais(env, alvo)} == {mesma.id, indireta.id}
        mesma.transicionar("pausada")
        assert [c[0] for c in conflitos_potenciais(env, alvo)] == [indireta.id]


@pytest.mark.parametrize("modo,total,qtd", [("todas", D(480), D(12)), ("excedentes", D(555), D(7))])
def test_faixas_cadastro_reserva_imutavel(make_env, modo, total, qtd):
    from mooduo.addons.mooduo_catalogo.promocoes import Contexto, Item
    from mooduo.addons.mooduo_catalogo.promocoes_uso import reservar, prever, transicionar

    with make_env("A") as env:
        campanha, regra, produto = criar(env, tipo="faixas", modo_faixas=modo, valor=D(0))
        F = env["catalogo.promocao_faixa"]
        with pytest.raises(ValueError, match="faixas"):
            campanha.transicionar("liberada")
        campanha.write({"faixa_ids": [{
            "quantidade":D(5),"percentual":D(10),
        }, {"quantidade":D(10),"percentual":D(20)}]})
        faixa = next(iter(F.search(Filter.eq("promocao_id", campanha.id))))
        regra.write({"limite_itens":qtd})
        campanha.transicionar("liberada")
        with pytest.raises(ValueError, match="rascunho"):
            faixa.write({"percentual":D(15)})
        with pytest.raises(ValueError, match="rascunho"):
            faixa.unlink()
        with pytest.raises(ValueError, match="liberadas"):
            campanha.browse(campanha.id).write({"faixa_ids":[("delete",faixa.id)]})
        itens = [Item("1", str(produto.id), "", D(12), D(50))]
        ctx = Contexto(str(env.company_id), "pdv", clock.now())
        assert prever(env,itens,ctx).liquido==total
        ref=uuid4().hex
        uso=reservar(env,ref,itens,ctx,total_esperado=total)
        assert D(uso["snapshot"]["descontos"][0]["quantidade"])==qtd
        assert reservar(env,ref,itens,ctx,total_esperado=total)["id"]==uso["id"]
        assert prever(env,itens,ctx).liquido==D(600)
        transicionar(env,"pdv",ref,"liberado")
        assert prever(env,itens,ctx).liquido==total


def test_faixas_empresa_ativa_e_percentual_crescente(make_env):
    from mooduo.addons.mooduo_catalogo.promocoes_models import faixas_da_campanha

    with make_env("A", rollback=False) as env:
        campanha, _, _ = criar(env, tipo="faixas", valor=D(0))
        campanha.write({"faixa_ids":[{"quantidade":D(5),"percentual":D(20)},
                                    {"quantidade":D(10),"percentual":D(10)}]})
        with pytest.raises(ValueError, match="crescentes"):
            campanha.transicionar("liberada")
        cid, pid = env.company_id, campanha.id
    with make_env("B", allowed="AB") as env:
        assert not faixas_da_campanha(env, env.company_id, pid)
        with pytest.raises(AccessError, match="empresa ativa"):
            env["catalogo.promocao_faixa"].create({"promocao_id":pid,"company_id":cid,
                                                     "quantidade":D(15),"percentual":D(30)})
