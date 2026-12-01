"""Loja de roupas, Fase A: grade → variações, SKU único por empresa, aviso de estoque mínimo e isolamento entre empresas."""

from __future__ import annotations

from decimal import Decimal as D

import pytest

from mooduo import clock
from mooduo.addons.mooduo_entrada.importacao import ponto_padrao
from mooduo.addons.mooduo_estoque import servico as ESTOQUE
from mooduo.addons.mooduo_loja_roupas import servico as L
from mooduo.orm import AccessError, Environment, Filter

TAMANHOS = ["P", "M", "G"]
CORES = ["Azul", "Preto"]


def _ncm(env):
    achado = env["fiscal.ncm"].search(Filter.eq("codigo", "61091000"), limit=1)
    return achado or env["fiscal.ncm"].create({"codigo": "61091000", "descricao": "Camisetas de malha de algodão",
                                                    "shared": True})


def _modelo(env, referencia="cam bás", **kw):
    grade = ([{"tipo": "tamanho", "valor": t, "sequencia": i} for i, t in enumerate(TAMANHOS)]
             + [{"tipo": "cor", "valor": c, "sequencia": i} for i, c in enumerate(CORES)])
    cat = env["catalogo.categoria"].create({"nome": "Camisetas", "shared": bool(kw.get("shared"))})
    vals = {"nome": "Camiseta Básica", "referencia": referencia, "categoria_id": cat.id, "ncm_id": _ncm(env).id,
            "preco_base": D("49.90"), "estoque_minimo": D("2"), "grade_ids": grade, **kw}
    return env["loja.modelo"].create(vals)


def _entrada(env, produto_id, qtd):
    env["estoque.movimento"].create({"ponto_id": ponto_padrao(env).id, "produto_id": produto_id, "tipo": "entrada",
                                     "quantidade": D(str(qtd)), "origem": "manual", "motivo": "compra",
                                     "criado_em": clock.now()})


def _env_da_empresa(env, company_id):
    """Outra empresa na mesma transação (o mesmo que trocar a empresa no topo da tela)."""
    outro = Environment(env.conn, user_id=None, company_id=company_id, company_ids=[company_id],
                        node_id=env.node_id, node_tag=env.node_tag)
    outro.apply_db_context()
    return outro


def _por_sku(variacoes, env):
    return {env["core.produto"].browse(v.produto_id).sku: v for v in variacoes}


# --------------------------------------------------------------------------- grade → variações
def test_grade_gera_uma_variacao_por_cor_e_tamanho_com_produto_proprio(make_env, companies):
    with make_env("A") as env:
        modelo = _modelo(env)
        assert modelo.referencia == "CAMBAS" and len(modelo.grade_ids) == 5
        r = L.gerar_variacoes(env, modelo.id)
        assert len(r["criadas"]) == 6 and r["existentes"] == []
        skus = _por_sku(r["criadas"], env)
        assert set(skus) == {f"CAMBAS-{c.upper()}-{t}" for c in CORES for t in TAMANHOS}
        for v in r["criadas"]:
            p = env["core.produto"].browse(v.produto_id)
            assert v.company_id == companies["A"] and p.company_id == companies["A"]      # produto da empresa, não do grupo
            assert p.ncm_id == modelo.ncm_id and p.categoria_id == modelo.categoria_id     # herdados do catálogo pelo modelo
            assert p.estoque_minimo == D("2") and p.preco_base == D("49.90")
            assert p.nome == f"Camiseta Básica {v.cor} {v.tamanho}"
        # repetir não duplica nada
        de_novo = L.gerar_variacoes(env, modelo.id)
        assert de_novo["criadas"] == [] and len(de_novo["existentes"]) == 6
        # nova cor na grade: só as combinações dela nascem, com o mínimo informado
        modelo.write({"grade_ids": [{"tipo": "cor", "valor": "Verde-água", "sequencia": 9}]})
        nova = L.gerar_variacoes(env, modelo.id, cores=["verde-água"], estoque_minimo="5")
        assert sorted(_por_sku(nova["criadas"], env)) == ["CAMBAS-VERDEAGUA-G", "CAMBAS-VERDEAGUA-M", "CAMBAS-VERDEAGUA-P"]
        assert all(env["core.produto"].browse(v.produto_id).estoque_minimo == D("5") for v in nova["criadas"])


def test_cor_ou_tamanho_fora_da_grade_e_barrado(make_env):
    with make_env("A") as env:
        modelo = _modelo(env)
        with pytest.raises(L.LojaErro, match="fora da grade"):
            L.gerar_variacoes(env, modelo.id, tamanhos=["GG"])
        p = env["core.produto"].create({"sku": "AVULSO-1", "nome": "Avulso"})
        with pytest.raises(ValueError, match="não está na grade"):
            env["loja.variacao"].create({"modelo_id": modelo.id, "produto_id": p.id, "cor": "Roxo", "tamanho": "P"})
        sem_tamanho = env["loja.modelo"].create({"nome": "Meia", "referencia": "MEIA",
                                                 "grade_ids": [{"tipo": "cor", "valor": "Branca"}]})
        with pytest.raises(L.LojaErro, match="pelo menos uma cor e um tamanho"):
            L.gerar_variacoes(env, sem_tamanho.id)


def _linha(env, modelo, tipo):
    return next(g for g in env["loja.grade"].search(Filter.eq("modelo_id", modelo.id)) if g.tipo == tipo)


def test_valor_repetido_na_grade_e_barrado_com_mensagem_clara(make_env):
    """Log 441: o mesmo tamanho duas vezes caía no índice loja_grade_valor ("Esse registro já existe.")."""
    with make_env("A") as env:
        M = env["loja.modelo"]
        with pytest.raises(ValueError, match=r"o tamanho P aparece mais de uma vez"):
            M.create({"nome": "Camiseta Dup", "referencia": "CAM-T2",
                      "grade_ids": [{"tipo": "tamanho", "valor": "P"}, {"tipo": "tamanho", "valor": "p "},
                                    {"tipo": "cor", "valor": "Azul"}]})
        assert not M.search(Filter.eq("referencia", "CAMT2"))           # nada gravado pela metade
        # mesma chave do SKU: "Azul-marinho" e "azul marinho" são a mesma cor
        with pytest.raises(ValueError, match=r"a cor Azul-marinho / azul marinho aparece mais de uma vez"):
            M.create({"nome": "Camiseta Dup", "referencia": "CAM-T3",
                      "grade_ids": [{"tipo": "cor", "valor": "Azul-marinho"}, {"tipo": "cor", "valor": "azul marinho"}]})
        # o mesmo texto em tipos diferentes pode (ex.: tamanho U e cor U não colidem)
        modelo = M.create({"nome": "Camiseta Ok", "referencia": "CAM-T4",
                           "grade_ids": [{"tipo": "tamanho", "valor": "P"}, {"tipo": "cor", "valor": "P"}]})
        # na alteração vale a grade como ficará: repetir uma linha existente é barrado...
        with pytest.raises(ValueError, match=r"o tamanho P aparece mais de uma vez"):
            modelo.write({"grade_ids": [{"tipo": "tamanho", "valor": "P"}]})
        linha_p = _linha(env, modelo, "tamanho")
        with pytest.raises(ValueError, match=r"o tamanho M aparece mais de uma vez"):
            modelo.write({"grade_ids": [("create", {"tipo": "tamanho", "valor": "M"}),
                                        ("update", str(linha_p.id), {"valor": "M"}),
                                        ("create", {"tipo": "tamanho", "valor": "P"})]})
        # ...mas trocar o valor (apagar P e incluir P de novo, ou P vira G e entra outro P) passa
        modelo.write({"grade_ids": [("delete", str(linha_p.id)), ("create", {"tipo": "tamanho", "valor": "P"})]})
        linha_p = _linha(env, modelo, "tamanho")
        modelo.write({"grade_ids": [("update", str(linha_p.id), {"valor": "G"}), ("create", {"tipo": "tamanho", "valor": "P"})]})
        assert sorted((g.tipo, g.valor) for g in env["loja.grade"].search(Filter.eq("modelo_id", modelo.id))) == [
            ("cor", "P"), ("tamanho", "G"), ("tamanho", "P")]


# --------------------------------------------------------------------------- SKU único
def test_sku_ja_usado_na_empresa_ganha_sufixo_e_nunca_repete(make_env):
    with make_env("A") as env:
        env["core.produto"].create({"sku": "CAMBAS-AZUL-P", "nome": "Cadastro antigo"})
        env["core.produto"].create({"sku": "CAMBAS-AZUL-P-2", "nome": "Outro cadastro antigo"})
        modelo = _modelo(env)
        r = L.gerar_variacoes(env, modelo.id)
        skus = _por_sku(r["criadas"], env)
        assert "CAMBAS-AZUL-P-3" in skus and "CAMBAS-AZUL-P" not in skus
        assert skus["CAMBAS-AZUL-P-3"].cor == "Azul" and skus["CAMBAS-AZUL-P-3"].tamanho == "P"
        todos = [r[0] for r in env.conn.execute(
            "SELECT sku FROM core_produto WHERE company_id = %s AND sku LIKE 'CAMBAS-%%'", (env.company_id,))]
        assert len(todos) == len(set(todos)) == 8


def test_referencia_repetida_na_empresa_e_recusada_pelo_banco(make_env):
    import psycopg

    with make_env("A") as env:
        _modelo(env, referencia="REF1")
        with pytest.raises(psycopg.errors.UniqueViolation):
            with env.conn.transaction():
                env["loja.modelo"].create({"nome": "Outro", "referencia": "ref1"})


# --------------------------------------------------------------------------- alerta de estoque mínimo
def test_alerta_lista_variacoes_no_minimo_ou_abaixo_com_o_saldo_dos_movimentos(make_env):
    with make_env("A") as env:
        modelo = _modelo(env)
        sku = _por_sku(L.gerar_variacoes(env, modelo.id, estoque_minimo=3)["criadas"], env)
        _entrada(env, sku["CAMBAS-AZUL-P"].produto_id, 5)     # acima do mínimo
        _entrada(env, sku["CAMBAS-AZUL-M"].produto_id, 3)     # no mínimo: avisa (mesma regra do Estoque)
        _entrada(env, sku["CAMBAS-AZUL-G"].produto_id, 1)     # abaixo
        for s in ("CAMBAS-PRETO-P", "CAMBAS-PRETO-M", "CAMBAS-PRETO-G"):
            _entrada(env, sku[s].produto_id, 10)
        # cada variação tem o seu mínimo: a P passa a pedir 8
        env["core.produto"].browse(sku["CAMBAS-AZUL-P"].produto_id).write({"estoque_minimo": D("8")})
        # mínimo zero não avisa
        env["core.produto"].browse(sku["CAMBAS-PRETO-G"].produto_id).write({"estoque_minimo": D("0")})

        alerta = L.variacoes_abaixo_do_minimo(env, modelo.id)
        assert [(a["sku"], a["saldo"], a["minimo"], a["falta"]) for a in alerta] == [
            ("CAMBAS-AZUL-P", D("5"), D("8"), D("3")),
            ("CAMBAS-AZUL-G", D("1"), D("3"), D("2")),
            ("CAMBAS-AZUL-M", D("3"), D("3"), D("0")),
        ]
        # o saldo da variação é o do produto no Estoque (sem tabela paralela)
        for v in sku.values():
            assert L.saldo_variacao(env, v) == ESTOQUE.saldo(env, v.produto_id)
        assert {a["sku"] for a in alerta} <= {i["sku"] for i in ESTOQUE.listar(env, so_baixo=True)}
        # a saída derruba o saldo e a variação entra no aviso
        ESTOQUE.lancar(env, produto_id=sku["CAMBAS-PRETO-P"].produto_id, tipo="saida", quantidade_=D("9"), motivo="entrega")
        assert "CAMBAS-PRETO-P" in {a["sku"] for a in L.variacoes_abaixo_do_minimo(env)}


# --------------------------------------------------------------------------- isolamento entre empresas
def test_modelo_da_empresa_a_nao_aparece_na_b(make_env, companies):
    with make_env("A", allowed="AB") as env:
        modelo = _modelo(env)
        variacoes = L.gerar_variacoes(env, modelo.id)["criadas"]
        b = _env_da_empresa(env, companies["B"])
        assert not b["loja.modelo"].browse(modelo.id)
        assert not b["loja.variacao"].search(Filter.eq("modelo_id", modelo.id))
        assert not b["loja.grade"].search(Filter.eq("modelo_id", modelo.id))
        with pytest.raises(L.LojaErro, match="não encontrado"):
            L.gerar_variacoes(b, modelo.id)
        # nem por SQL escrito à mão (RLS)
        ids = [str(v.id) for v in variacoes]
        assert b.conn.execute("SELECT count(*) FROM loja_variacao WHERE id = ANY(%s::uuid[])", (ids,)).fetchone()[0] == 0
        assert b.conn.execute("SELECT count(*) FROM loja_modelo WHERE id = %s", (modelo.id,)).fetchone()[0] == 0
        # a B não grava variação apontando para o produto da A
        p_b = b["core.produto"].create({"sku": "B-AVULSO", "nome": "Da B"})
        with pytest.raises((AccessError, ValueError)):
            b["loja.variacao"].create({"modelo_id": modelo.id, "produto_id": p_b.id, "cor": "Azul", "tamanho": "P"})


def test_modelo_compartilhado_cada_empresa_tem_suas_variacoes_sku_e_estoque(make_env, companies):
    with make_env("A", allowed="AB") as env:
        a = _env_da_empresa(env, companies["A"])
        modelo = _modelo(a, shared=True)
        assert modelo.company_id is None
        a_var = _por_sku(L.gerar_variacoes(a, modelo.id)["criadas"], a)

        b = _env_da_empresa(env, companies["B"])
        b_var = _por_sku(L.gerar_variacoes(b, modelo.id)["criadas"], b)
        assert set(a_var) == set(b_var)                                  # SKU único por empresa: o mesmo código nas duas
        assert {v.produto_id for v in a_var.values()}.isdisjoint({v.produto_id for v in b_var.values()})
        assert all(v.company_id == companies["B"] for v in b_var.values())
        assert all(b["core.produto"].browse(v.produto_id).company_id == companies["B"] for v in b_var.values())
        # a B não enxerga as variações da A, mesmo sendo o mesmo modelo
        assert {v.id for v in b["loja.variacao"].search(Filter.eq("modelo_id", modelo.id))} == {v.id for v in b_var.values()}

        a = _env_da_empresa(env, companies["A"])
        _entrada(a, a_var["CAMBAS-AZUL-P"].produto_id, 10)              # estoque entra só na A
        assert L.saldo_variacao(a, a_var["CAMBAS-AZUL-P"]) == D("10")
        assert "CAMBAS-AZUL-P" not in {r["sku"] for r in L.variacoes_abaixo_do_minimo(a)}

        b = _env_da_empresa(env, companies["B"])
        assert L.saldo_variacao(b, b_var["CAMBAS-AZUL-P"]) == D("0")
        alerta_b = L.variacoes_abaixo_do_minimo(b)
        assert "CAMBAS-AZUL-P" in {r["sku"] for r in alerta_b}
        assert {r["variacao_id"] for r in alerta_b} <= {v.id for v in b_var.values()}


# --------------------------------------------------------------------------- sincronização
def test_modelo_e_variacoes_publicam_eventos_na_outbox_na_mesma_transacao(make_env, companies):
    with make_env("A") as env:
        modelo = _modelo(env)
        variacoes = L.gerar_variacoes(env, modelo.id)["criadas"]
        ev = env["sync.outbox"].search(Filter.in_("aggregate_id", [modelo.id, *[v.id for v in variacoes]]), limit=100)
        tipos = sorted(e.event_type for e in ev)
        assert tipos == ["loja.modelo.criado"] + ["loja.variacao.criado"] * 6
        do_modelo = next(e for e in ev if e.event_type == "loja.modelo.criado")
        assert sorted(g["valor"] for g in do_modelo.payload["grade_ids"]) == sorted(TAMANHOS + CORES)  # a grade vai junto
        assert all(e.company_id == companies["A"] for e in ev)
        produtos = env["sync.outbox"].search(Filter.and_(Filter.eq("event_type", "core.produto.criado"),
                                                         Filter.in_("aggregate_id", [v.produto_id for v in variacoes])))
        assert len(produtos) == 6
