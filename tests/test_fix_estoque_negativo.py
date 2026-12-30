"""Venda sem estoque no PDV: escolha por empresa entre permitir (padrão, como sempre foi), avisar e bloquear."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest

from mooduo.addons.mooduo_pos_retail import servico as S
from mooduo.addons.mooduo_settings.models import definition, set_values
from mooduo.orm import Filter

from tests.test_pdv_fluxo import _estoque, _forma, _loja, _produto, _saldo
from tests.test_pdv_tela_web import cenario, web_admin  # noqa: F401  (fixtures da tela do caixa)

AJAX = {"X-PDV-Ajax": "1"}
CHAVE = "pdv.estoque_negativo"
ANTIGA = "pdv.bloquear_sem_estoque"


def _limpa(env):
    env.conn.execute("DELETE FROM settings_value WHERE key = ANY(%s)", ([CHAVE, ANTIGA],))


def test_padrao_e_permitir_e_a_opcao_declara_os_tres_modos():
    d = definition(CHAVE)
    assert d.type == "select" and d.default == "permitir" and d.scope == "company"
    assert [o[0] for o in d.options] == ["permitir", "avisar", "bloquear"]


def test_permitir_vende_sem_estoque_e_nao_avisa(make_env):
    with make_env("A") as env:
        _limpa(env)
        dinheiro = _forma(env, "dinheiro", "Dinheiro")
        arroz = _produto(env)
        caixa, _s, ponto = _loja(env)
        _estoque(env, arroz, ponto, 1)
        assert S.modo_estoque_negativo(env) == "permitir"
        venda = S.venda_do_caixa(env, caixa.id)
        S.incluir_item(env, venda.id, arroz.id, 3)
        assert not getattr(env, "avisos_estoque", [])
        S.finalizar(env, venda.id, [{"forma_id": dinheiro.id, "valor": "30.00"}])
        assert _saldo(env, arroz, ponto) == Decimal("-2")


def test_opcao_do_caixa_bloqueia_independentemente_do_padrao_da_empresa(make_env):
    with make_env("A") as env:
        _limpa(env)
        arroz = _produto(env)
        caixa, _s, ponto = _loja(env)
        assert caixa.validar_estoque is False
        caixa.write({"validar_estoque": True})
        venda = S.venda_do_caixa(env, caixa.id)
        with pytest.raises(ValueError, match="Sem estoque"):
            S.incluir_item(env, venda.id, arroz.id, 1)
        _estoque(env, arroz, ponto, 1)
        S.incluir_item(env, venda.id, arroz.id, 1)
        env["estoque.movimento"].create({"ponto_id": ponto.id, "produto_id": arroz.id, "tipo": "saida",
                                         "quantidade": Decimal("-1"), "origem": "teste"})
        dinheiro = _forma(env, "dinheiro", "Dinheiro")
        with pytest.raises(ValueError, match="Sem estoque"):
            S.finalizar(env, venda.id, [{"forma_id": dinheiro.id, "valor": "10.00"}])
        assert env["pos.venda"].browse([venda.id]).estado == "rascunho"


def test_caixa_valida_soma_de_linhas_do_mesmo_produto(make_env):
    with make_env("A") as env:
        _limpa(env)
        arroz = _produto(env)
        caixa, _s, ponto = _loja(env)
        caixa.write({"validar_estoque": True})
        _estoque(env, arroz, ponto, 1)
        venda = S.venda_do_caixa(env, caixa.id)
        S.incluir_item(env, venda.id, arroz.id, 1)
        S.incluir_item(env, venda.id, arroz.id, 1)
        dinheiro = _forma(env, "dinheiro", "Dinheiro")
        with pytest.raises(ValueError, match="Sem estoque"):
            S.finalizar(env, venda.id, [{"forma_id": dinheiro.id, "valor": "20.00"}])
        assert _saldo(env, arroz, ponto) == Decimal("1")


def test_avisar_vende_deixa_negativo_e_guarda_o_aviso(make_env):
    with make_env("A") as env:
        _limpa(env)
        set_values(env, {CHAVE: "avisar"})
        dinheiro = _forma(env, "dinheiro", "Dinheiro")
        arroz = _produto(env, nome="Arroz do aviso")
        caixa, _s, ponto = _loja(env)
        _estoque(env, arroz, ponto, 1)
        venda = S.venda_do_caixa(env, caixa.id)
        S.incluir_item(env, venda.id, arroz.id, 3)
        (aviso,) = env.avisos_estoque
        assert "Arroz do aviso" in aviso and "saldo 1 un" in aviso and "negativo" in aviso
        S.finalizar(env, venda.id, [{"forma_id": dinheiro.id, "valor": "30.00"}])
        assert _saldo(env, arroz, ponto) == Decimal("-2")


def test_avisar_com_saldo_suficiente_nao_avisa(make_env):
    with make_env("A") as env:
        _limpa(env)
        set_values(env, {CHAVE: "avisar"})
        arroz = _produto(env)
        caixa, _s, ponto = _loja(env)
        _estoque(env, arroz, ponto, 5)
        venda = S.venda_do_caixa(env, caixa.id)
        S.incluir_item(env, venda.id, arroz.id, 5)
        assert not getattr(env, "avisos_estoque", [])


def test_bloquear_recusa_o_item_e_a_finalizacao(make_env):
    with make_env("A") as env:
        _limpa(env)
        set_values(env, {CHAVE: "bloquear"})
        dinheiro = _forma(env, "dinheiro", "Dinheiro")
        arroz = _produto(env)
        caixa, _s, ponto = _loja(env)
        _estoque(env, arroz, ponto, 1)
        venda = S.venda_do_caixa(env, caixa.id)
        with pytest.raises(ValueError, match="Sem estoque"):
            S.incluir_item(env, venda.id, arroz.id, 3)
        S.incluir_item(env, venda.id, arroz.id, 1)
        item = list(env["pos.venda_item"].search(Filter.eq("venda_id", venda.id), limit=5))[0]
        with pytest.raises(ValueError, match="Sem estoque"):
            S.alterar_quantidade(env, item.id, 2)
        S.finalizar(env, venda.id, [{"forma_id": dinheiro.id, "valor": "10.00"}])
        assert _saldo(env, arroz, ponto) == Decimal("0")


def _migrar(env):
    """Roda a migração do módulo (a que troca a opção antiga pela nova) na transação do teste."""
    sql = (Path(S.__file__).parent / "migrations" / "0003_estoque_negativo_por_empresa.sql").read_text(encoding="utf-8")
    env.conn.execute(sql)


def _linha(env, chave):
    return env.conn.execute("SELECT value, deleted_at FROM settings_value WHERE key = %s AND company_id = %s",
                            (chave, env.company_id)).fetchone()


def test_migracao_leva_quem_bloqueava_para_bloquear(make_env):
    with make_env("A") as env:
        _limpa(env)
        env["settings.value"].create({"key": ANTIGA, "value": True, "company_id": env.company_id})
        assert S.modo_estoque_negativo(env) == "permitir"        # antes da migração a chave nova não existe
        _migrar(env)
        assert S.modo_estoque_negativo(env) == "bloquear"
        assert _linha(env, ANTIGA) is None                       # a chave virou a nova (mesma linha, mesmo id)


def test_migracao_mantem_o_padrao_de_quem_tinha_desligado_e_arquiva_o_valor_antigo(make_env):
    with make_env("A") as env:
        _limpa(env)
        env["settings.value"].create({"key": ANTIGA, "value": False, "company_id": env.company_id})
        _migrar(env)
        assert S.modo_estoque_negativo(env) == "permitir"
        valor, apagado = _linha(env, ANTIGA)                     # arquivado, não apagado
        assert valor is False and apagado is not None
        assert _linha(env, CHAVE) is None


def test_migracao_nao_pisa_numa_escolha_nova_ja_feita(make_env):
    with make_env("A") as env:
        _limpa(env)
        set_values(env, {CHAVE: "avisar"})
        env["settings.value"].create({"key": ANTIGA, "value": True, "company_id": env.company_id})
        _migrar(env)
        assert S.modo_estoque_negativo(env) == "avisar"


def test_venda_sincronizada_do_offline_nao_e_recusada_nem_avisada(make_env):
    with make_env("A") as env:
        _limpa(env)
        set_values(env, {CHAVE: "bloquear"})
        set_values(env, {"estoque.validar_saida": True})
        dinheiro = _forma(env, "dinheiro", "Dinheiro")
        arroz = _produto(env)
        caixa, sessao, _p = _loja(env)
        dados = {"uuid": "6f7f5b2c-3b2a-4d6e-9d57-0a1b2c3d4e5f", "caixa_id": str(caixa.id), "sessao_id": str(sessao.id),
                 "itens": [{"produto_id": str(arroz.id), "quantidade": "3"}],
                 "pagamentos": [{"forma_id": str(dinheiro.id), "valor": "30.00", "valor_recebido": "30.00"}]}
        assert S.sincronizar_venda(env, dados)["numero"]         # a venda já aconteceu na loja: entra mesmo sem saldo


def _modo_commitado(make_env, modo):
    with make_env("A", rollback=False) as env:
        _limpa(env)
        if modo:
            set_values(env, {CHAVE: modo})


def test_tela_do_caixa_mostra_o_aviso_e_nao_recusa(web_admin, cenario, make_env):
    caixa = cenario["caixa_id"]
    try:
        _modo_commitado(make_env, "avisar")
        r = web_admin.post(f"/pdv/caixa/{caixa}/item", data={"produto_id": cenario["produto_id"], "quantidade": "2"},
                           headers=AJAX, follow_redirects=False)
        corpo = r.json()
        assert corpo["ok"] is True and "negativo" in corpo["aviso"] and cenario["produto"] in corpo["aviso"]
    finally:
        _modo_commitado(make_env, None)


def test_tela_do_caixa_no_padrao_adiciona_sem_aviso_e_no_bloqueio_recusa(web_admin, cenario, make_env):
    caixa = cenario["caixa_id"]
    try:
        _modo_commitado(make_env, None)
        r = web_admin.post(f"/pdv/caixa/{caixa}/item", data={"produto_id": cenario["produto_id"], "quantidade": "2"},
                           headers=AJAX, follow_redirects=False)
        assert r.json()["ok"] is True and r.json()["aviso"] == ""
        _modo_commitado(make_env, "bloquear")
        r = web_admin.post(f"/pdv/caixa/{caixa}/item", data={"produto_id": cenario["produto_id"], "quantidade": "2"},
                           headers=AJAX, follow_redirects=False)
        assert r.json()["ok"] is False and "Sem estoque" in r.json()["aviso"]
    finally:
        _modo_commitado(make_env, None)
