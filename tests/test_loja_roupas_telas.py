"""Loja de roupas: telas de Modelos, Variações e Estoque (lista, formulário, gerar variações, filtro abaixo do mínimo).

As telas gravam de verdade (o TestClient usa outra conexão): cada teste cria com referência própria e apaga no fim.
"""

from __future__ import annotations

import contextlib
import re
import uuid
from decimal import Decimal as D

import pytest
from fastapi.testclient import TestClient

from mooduo import clock
from mooduo.addons.mooduo_entrada.importacao import ponto_padrao
from mooduo.addons.mooduo_loja_roupas import servico as L
from mooduo.orm import Filter
from mooduo.seed import ADMIN_PASSWORD  # senha descartável dos testes (tests/conftest.py)

MODULO = "mooduo_loja_roupas"
ROTAS = ("/loja-roupas/modelos", "/loja-roupas/variacoes", "/loja-roupas/estoque")


def _chave_do_admin(conn, companies) -> str:
    cid = conn.execute("SELECT company_id FROM core_user WHERE login = 'admin'").fetchone()[0]
    return next(k for k, v in companies.items() if v == cid)


@contextlib.contextmanager
def _segmento(conn, companies, segmento: str):
    """Liga ("vestuario", o ramo Varejo › Loja de roupas) ou desliga a Loja de roupas para a empresa ativa do admin
    (core_company_module, gravado de verdade: o TestClient usa outra conexão) e desfaz no fim."""
    from mooduo.addons.mooduo_core import segmentos as SEG

    cid = companies[_chave_do_admin(conn, companies)]
    antes = conn.execute("SELECT module, ativo, origem FROM core_company_module WHERE company_id = %s", (cid,)).fetchall()
    with conn.transaction():
        conn.execute("""INSERT INTO core_company_module (company_id, module, ativo, origem) VALUES (%s, %s, %s, 'manual')
                        ON CONFLICT (company_id, module) DO UPDATE SET ativo = EXCLUDED.ativo, origem = 'manual'""",
                     (cid, MODULO, segmento == "vestuario"))
    SEG.limpar_cache()
    try:
        yield cid
    finally:
        with conn.transaction():
            conn.execute("DELETE FROM core_company_module WHERE company_id = %s", (cid,))
            for m, a, o in antes:
                conn.execute("INSERT INTO core_company_module (company_id, module, ativo, origem) VALUES (%s,%s,%s,%s)",
                             (cid, m, a, o))
        SEG.limpar_cache()


@contextlib.contextmanager
def _cliente():
    from mooduo.web import app as W

    W.carregar_rotas(MODULO)
    with TestClient(W.app) as c:
        c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
        yield c


@pytest.fixture()
def limpar(make_env, conn, companies):
    """Apaga, no fim, os modelos (e o que nasceu deles) cuja referência começa com o prefixo do teste."""
    prefixo = "T" + uuid.uuid4().hex[:6].upper()
    yield prefixo
    with make_env(_chave_do_admin(conn, companies), rollback=False) as env:
        c = env.conn
        modelos = [r[0] for r in c.execute("SELECT id FROM loja_modelo WHERE referencia LIKE %s", (prefixo + "%",))]
        produtos = [r[0] for r in c.execute("SELECT produto_id FROM loja_variacao WHERE modelo_id = ANY(%s)", (modelos,))]
        c.execute("DELETE FROM estoque_movimento WHERE produto_id = ANY(%s)", (produtos,))
        c.execute("DELETE FROM loja_variacao WHERE modelo_id = ANY(%s)", (modelos,))
        try:
            with c.transaction():
                c.execute("DELETE FROM core_produto WHERE id = ANY(%s)", (produtos,))
        except Exception:  # noqa: BLE001 — produto referenciado em outra tabela: fica arquivado
            c.execute("UPDATE core_produto SET deleted_at = now() WHERE id = ANY(%s)", (produtos,))
        c.execute("DELETE FROM loja_modelo WHERE id = ANY(%s)", (modelos,))


def _modelo_com_variacoes(make_env, conn, companies, referencia: str, *, saldo_p: int = 0):
    """Modelo com Azul × P/M, mínimo 2, e entrada de ``saldo_p`` na variação P. Devolve {sku: variação_id}."""
    with make_env(_chave_do_admin(conn, companies), rollback=False) as env:
        modelo = env["loja.modelo"].create({
            "nome": f"Camiseta {referencia}", "referencia": referencia, "preco_base": D("39.90"), "estoque_minimo": D("2"),
            "grade_ids": [{"tipo": "tamanho", "valor": "P", "sequencia": 1}, {"tipo": "tamanho", "valor": "M", "sequencia": 2},
                          {"tipo": "cor", "valor": "Azul", "sequencia": 1}]})
        criadas = L.gerar_variacoes(env, modelo.id)["criadas"]
        por_sku = {v.sku: v for v in criadas}
        if saldo_p:
            p = por_sku[f"{referencia}-AZUL-P"]
            env["estoque.movimento"].create({"ponto_id": ponto_padrao(env).id, "produto_id": p.produto_id,
                                             "tipo": "entrada", "quantidade": D(saldo_p), "origem": "manual",
                                             "motivo": "compra", "criado_em": clock.now()})
        return modelo.id, {sku: v.id for sku, v in por_sku.items()}


# --------------------------------------------------------------------------- as três telas
def test_telas_abrem_com_a_loja_ligada_e_listam_a_variacao(make_env, conn, companies, limpar):
    ref = limpar + "A"
    modelo_id, skus = _modelo_com_variacoes(make_env, conn, companies, ref, saldo_p=5)
    sku_p = f"{ref}-AZUL-P"
    with _segmento(conn, companies, "vestuario"), _cliente() as c:
        r = c.get("/loja-roupas/modelos")
        assert r.status_code == 200 and f"Camiseta {ref}" in r.text
        assert "f=ativos" in str(r.url)                                    # filtro Ativos ligado ao abrir
        assert c.get(f"/loja-roupas/modelos?q={ref}&f=ativos").text.count(f"Camiseta {ref}") >= 1
        r = c.get("/loja-roupas/variacoes")
        assert r.status_code == 200 and sku_p in r.text and f"{ref}-AZUL-M" in r.text
        r = c.get("/loja-roupas/estoque")
        assert r.status_code == 200 and sku_p in r.text
        # formulário da variação: SKU e produto só para leitura
        r = c.get(f"/loja-roupas/variacoes/{skus[sku_p]}")
        assert r.status_code == 200 and sku_p in r.text
        assert not re.search(r'<(input|select|textarea)[^>]*\sname="(sku|produto_id|modelo_id|cor|tamanho)"', r.text)
        assert "Camiseta" in r.text                                         # rótulo do produto (vínculo com core.produto)
        # formulário do modelo: grade e botão de gerar
        r = c.get(f"/loja-roupas/modelos/{modelo_id}")
        assert r.status_code == 200 and "Gerar variações" in r.text and "Variações (2)" in r.text
        # menu do app: deixa de ser "Em breve"
        assert 'href="/loja-roupas/estoque"' in r.text


@pytest.mark.parametrize("segmento", ["varejo", "restaurante"])
def test_outro_segmento_recebe_404_nas_telas(conn, companies, segmento):
    with _segmento(conn, companies, segmento), _cliente() as c:
        for rota in ROTAS + ("/loja-roupas", "/loja-roupas/modelos/novo"):
            assert c.get(rota, follow_redirects=False).status_code == 404, rota


# --------------------------------------------------------------------------- formulário → gerar variações
def test_formulario_salva_modelo_e_gera_variacoes(make_env, conn, companies, limpar):
    ref = limpar + "F"
    with _segmento(conn, companies, "vestuario"), _cliente() as c:
        assert c.get("/loja-roupas/modelos/novo").status_code == 200
        r = c.post("/loja-roupas/modelos", data={
            "nome": f"Bermuda {ref}", "referencia": ref, "preco_base": "59,90", "estoque_minimo": "3",
            "grade_ids.0.tipo": "tamanho", "grade_ids.0.valor": "38", "grade_ids.0.sequencia": "1",
            "grade_ids.1.tipo": "tamanho", "grade_ids.1.valor": "40", "grade_ids.1.sequencia": "2",
            "grade_ids.2.tipo": "cor", "grade_ids.2.valor": "Preto", "grade_ids.2.sequencia": "1",
        }, follow_redirects=False)
        assert r.status_code == 303, r.text[:2000]
        modelo_id = re.search(r"/loja-roupas/modelos/([0-9a-f-]{36})", r.headers["location"]).group(1)
        # editar e salvar pelo formulário
        r = c.post(f"/loja-roupas/modelos/{modelo_id}", data={"nome": f"Bermuda jeans {ref}", "referencia": ref,
                                                              "preco_base": "59,90", "estoque_minimo": "3"},
                   follow_redirects=False)
        assert r.status_code == 303
        r = c.post(f"/loja-roupas/modelos/{modelo_id}/gerar-variacoes", follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"] == f"/loja-roupas/variacoes?modelo={modelo_id}"
        r = c.get(r.headers["location"])
        assert f"{ref}-PRETO-38" in r.text and f"{ref}-PRETO-40" in r.text
        # gerar de novo não duplica
        c.post(f"/loja-roupas/modelos/{modelo_id}/gerar-variacoes")
    with make_env(_chave_do_admin(conn, companies)) as env:
        modelo = env["loja.modelo"].browse(uuid.UUID(modelo_id))
        assert modelo.nome == f"Bermuda jeans {ref}" and len(modelo.grade_ids) == 3
        variacoes = env["loja.variacao"].search(Filter.eq("modelo_id", modelo.id))
        assert sorted(v.sku for v in variacoes) == [f"{ref}-PRETO-38", f"{ref}-PRETO-40"]
        assert all(v.estoque_minimo == D("3") and v.saldo == D("0") for v in variacoes)


def test_formulario_com_tamanho_repetido_mostra_qual_valor_repete(make_env, conn, companies, limpar):
    """Log 441: o formulário mostrava só "Esse registro já existe." (índice loja_grade_valor)."""
    ref = limpar + "D"
    with _segmento(conn, companies, "vestuario"), _cliente() as c:
        r = c.post("/loja-roupas/modelos", data={
            "nome": "Camiseta Dup", "referencia": ref,
            "grade_ids.0.tipo": "tamanho", "grade_ids.0.valor": "P",
            "grade_ids.1.tipo": "tamanho", "grade_ids.1.valor": "P",
            "grade_ids.2.tipo": "cor", "grade_ids.2.valor": "Azul",
        }, follow_redirects=False)
        assert r.status_code != 303
        assert "o tamanho P aparece mais de uma vez" in r.text
        assert "Esse registro já existe" not in r.text
    with make_env(_chave_do_admin(conn, companies)) as env:
        assert not env["loja.modelo"].search(Filter.eq("referencia", ref))


def test_variacao_nao_se_cria_pela_tela(conn, companies):
    with _segmento(conn, companies, "vestuario"), _cliente() as c:
        r = c.get("/loja-roupas/variacoes/novo", follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"] == "/loja-roupas/modelos"


# --------------------------------------------------------------------------- abaixo do mínimo
def test_filtro_abaixo_do_minimo_mostra_so_as_certas(make_env, conn, companies, limpar):
    ref = limpar + "M"
    _modelo_com_variacoes(make_env, conn, companies, ref, saldo_p=5)          # P: saldo 5 > 2; M: saldo 0 ≤ 2
    sku_p, sku_m = f"{ref}-AZUL-P", f"{ref}-AZUL-M"
    with _segmento(conn, companies, "vestuario"), _cliente() as c:
        r = c.get("/loja-roupas/variacoes?f=abaixo_minimo")
        assert r.status_code == 200 and sku_m in r.text and sku_p not in r.text
        assert "Abaixo do mínimo" in r.text                                  # faceta do filtro
        r = c.get("/loja-roupas/variacoes")
        assert sku_m in r.text and sku_p in r.text
        r = c.get("/loja-roupas/estoque")
        alerta = r.text.split("data-alertas-estoque", 1)[1].split("</div>\n  </div>", 1)[0]
        assert "o-alert-warning" in r.text and sku_m in alerta and sku_p not in alerta
        r = c.get("/loja-roupas/estoque?f=baixo")
        assert sku_m in r.text and f">{sku_p}<" not in r.text
