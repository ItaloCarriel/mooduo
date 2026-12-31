"""Desconto na origem da OS: sem receber, faturar ou movimentar estoque."""
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal as D
from threading import Barrier
from uuid import uuid4

import pytest

from mooduo import db
from mooduo.orm import AccessError, Filter
from mooduo.orm import operacoes as O
from mooduo.orm.desconto_servico_lab import autorizar_item
from tests.qa_helpers import _admin, empresa_isolada, env_commit  # noqa: F401


@pytest.mark.parametrize("antes,depois,cab_antes,cab_depois,mudou,empresa,direito,erro", [
    (0, 5, 0, 0, False, True, False, "aumentar"),
    (0, 5, 0, 0, False, False, True, "aumentar"),
    (3, 3, 0, 0, False, True, False, None),
    (5, 3, 0, 0, False, True, False, None),
    (0, 5, 0, 0, False, True, True, None),
    (5, 0, 0, 0, True, True, True, "mover"),
    (0, 0, 5, 0, True, True, True, "mover"),
    (0, 0, 0, 5, True, True, True, "mover"),
    (0, 0, 0, 0, True, True, False, None),
])
def test_politica_item(antes, depois, cab_antes, cab_depois, mudou, empresa, direito, erro):
    if erro:
        with pytest.raises(AccessError, match=erro):
            autorizar_item(antes, depois, cab_antes, cab_depois, mudou, empresa, direito)
    else:
        assert autorizar_item(antes, depois, cab_antes, cab_depois, mudou, empresa, direito) == (depois > antes)


@pytest.mark.parametrize("valor", [-1, 101, True, "", None, "NaN", "Infinity"])
def test_percentual_invalido(valor):
    with pytest.raises(ValueError, match="percentual"):
        autorizar_item(0, valor, 0, 0, False, True, True)


@pytest.mark.parametrize("q,p,d,h,esperado", [
    (1, 100, 5, 4, D("8.8")),
    (2, 100, 4, 3, D("13.76")),
    (1, 100, 0, 10, D("10")),
    (2, 100, 0, 0, D("0")),
    ("1,00", "100,00", 5, 4, D("8.8")),
])
def test_valor_nominal_desconto(q, p, d, h, esperado):
    from mooduo.orm.desconto_servico_lab import _valores_desconto

    assert _valores_desconto(q, p, d, h) == (esperado, esperado)


def test_base_desconto_arredondamento_e_concessao():
    from mooduo.orm.desconto_servico_lab import _valores_desconto, autorizar_base

    antes = _valores_desconto(1, 100, 5, 4)
    futuro = _valores_desconto(2, 100, 4, 4)
    with pytest.raises(AccessError, match="aumentar o desconto"):
        autorizar_base(antes, futuro, True, False)
    with pytest.raises(AccessError, match="aumentar o desconto"):
        autorizar_base(antes, futuro, False, True)
    assert autorizar_base(antes, futuro, True, True)
    assert not autorizar_base(antes, _valores_desconto(1, 90, 5, 4), True, False)
    # Mesmo valor persistido, maior abatimento calculado antes do arredondamento.
    pequeno = _valores_desconto("1.00001", 100, 5, 4)
    assert pequeno[1] == antes[1] and pequeno[0] > antes[0]
    with pytest.raises(AccessError):
        autorizar_base(antes, pequeno, True, False)
    with pytest.raises(ValueError):
        _valores_desconto("NaN", 100, 5, 4)


@pytest.mark.parametrize("estado,mesma_empresa,erro", [
    ("aberta", True, None),
    ("fechada", True, "fechada"),
    ("cancelada", True, "fechada"),
    ("aberta", False, "mover ou reclassificar"),
])
def test_exclusao_revalida_pai_apos_lock(monkeypatch, estado, mesma_empresa, erro):
    from types import SimpleNamespace as NS
    from unittest.mock import Mock, call

    from mooduo.orm import desconto_servico_lab as L

    cid, oid = uuid4(), uuid4()
    item = NS(ordem_id=oid, company_id=cid)
    pai = NS(estado=estado, company_id=cid if mesma_empresa else uuid4())
    trava = Mock(return_value=([item], {oid: pai}, None))
    monkeypatch.setattr(L, "_travar_itens", trava)
    acesso = Mock()
    model = NS(_name="svc.item", env=NS(company_id=cid, acesso=acesso))
    if erro:
        with pytest.raises(AccessError, match=erro):
            L.validar_exclusao(model)
    else:
        assert L.validar_exclusao(model) == [item]
    assert acesso.exigir.call_args_list == [call("svc.item", "read"), call("svc.item", "unlink")]
    trava.assert_called_once_with(model, {}, "unlink")
    acesso.exigir.side_effect = AccessError("ACL")
    trava.reset_mock()
    with pytest.raises(AccessError, match="ACL"):
        L.validar_exclusao(model)
    trava.assert_not_called()


@pytest.mark.parametrize("vals,erro", [
    ({"subtotal": D("95")}, False),
    ({"subtotal": D("1")}, True),
    ({"subtotal": "NaN"}, True),
    ({"quantidade": D("2")}, True),
    ({"quantidade": D("2"), "subtotal": D("190")}, False),
    ({"descricao": "Texto sem efeito monetário"}, False),
])
def test_subtotal_derivado_nao_e_desconto_avulso(vals, erro):
    from types import SimpleNamespace as NS

    from mooduo.orm.desconto_servico_lab import conferir_subtotal

    item = NS(quantidade=D("1"), preco_unitario=D("100"), desconto=D("5"), subtotal=D("95"))
    if erro:
        with pytest.raises(ValueError, match="total do item"):
            conferir_subtotal(vals, item)
    else:
        conferir_subtotal(vals, item)


@pytest.mark.parametrize("qtd,preco,desc,total,diverge", [
    ("1.23454", "1000", "0", "1234.54", True),
    ("1000", "1.2345641", "0", "1234.56", False),
    ("100000", "1.2345649", "0", "123456.49", True),
    ("100000", "1", "1.23454", "98765.46", True),
])
def test_subtotal_diverge_apos_arredondamento_do_banco(qtd, preco, desc, total, diverge):
    from mooduo.orm.desconto_servico_lab import conferir_subtotal

    row = dict(quantidade=D(qtd), preco_unitario=D(preco), desconto=D(desc), subtotal=D(total))
    if diverge:
        with pytest.raises(ValueError, match="arredondamento do banco"):
            conferir_subtotal(row)
    else:
        # Excesso de precisão sem divergência em centavos continua válido.
        conferir_subtotal(row)


def test_edicao_textual_exige_releitura_antes_dos_hooks(monkeypatch):
    from types import SimpleNamespace as NS
    from unittest.mock import Mock, call

    from mooduo.orm import desconto_servico_lab as L

    monkeypatch.setattr(L, "ativo", lambda _: True)
    atual = object()
    travar = Mock(return_value=atual)
    monkeypatch.setattr(L, "_itens", travar)
    acesso = Mock()
    model = NS(_name="svc.item", env=NS(acesso=acesso))
    vals = {"descricao": "Texto"}
    assert L.validar_mutacao(model, vals) is atual
    assert acesso.exigir.call_args_list == [call("svc.item", "read"), call("svc.item", "write")]
    travar.assert_called_once_with(model, vals, "write")


def _conceder(uid, grupo):
    with _admin() as adm:
        adm.execute("INSERT INTO acesso_usuario_grupo(user_id,grupo_id) VALUES (%s,%s) ON CONFLICT DO NOTHING",
                    (uid, grupo))


def test_os_origem_desconto_limite_grade_hook_e_revogacao(empresa_isolada, monkeypatch):  # noqa: F811
    from mooduo.addons.mooduo_settings.models import set_values

    cid, uid = empresa_isolada.id, empresa_isolada.user_id
    monkeypatch.delenv("MOODUO_ACESSO_OPERACIONAL_LAB", raising=False)
    with env_commit(cid) as env:
        cli = env["core.parceiro"].create({"nome": "QA OS Cliente", "eh_cliente": True})
        set_values(env, {"servicos.permite_precadastro": True, "servicos.desconto_max_peca": 20,
                         "servicos.desconto_max_servico": 20})
        env.conn.execute("UPDATE core_user SET desconto_maximo_percentual=10 WHERE id=%s", (uid,))
        vals = {"parceiro_id": cli.id, "defeito": "QA OS", "atende": "nenhum"}
        ordem = env["svc.ordem"].create(vals)
        outra = env["svc.ordem"].create(vals)
        linha = env["svc.item"].create({"ordem_id": ordem.id, "tipo": "peca", "descricao": "Peça QA",
                                       "quantidade": D("1"), "preco_unitario": D("100")})
        oid, dest, iid = ordem.id, outra.id, linha.id
        dados = {"tipo": "peca", "descricao": "Linha QA", "quantidade": D("1"), "preco_unitario": D("100")}
    monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
    with env_commit(cid) as env:
        grupo = O.grupos_desconto_servico_parcial_do_lab(env.conn)["servicos.desconto"]
        vendas = O.grupos_desconto_pedido_parcial_do_lab(env.conn)["vendas.desconto"]
    with _admin() as adm:
        base = adm.execute("SELECT id FROM acesso_grupo WHERE categoria='servicos' AND nome='Usuário' AND ativo").fetchone()
        assert base, "grupo nativo de Serviços deve existir"
    _conceder(uid, base[0])
    _conceder(uid, vendas)
    try:
        with db.pooled_env(user_id=uid, company_id=cid, company_ids=[cid]) as actor:
            M, I = actor["svc.ordem"], actor["svc.item"]
            assert O.desconto_pedido_parcial_no_lab(actor) is True
            assert O.desconto_servico_parcial_no_lab(actor) is False
            with pytest.raises(AccessError, match="aumentar o desconto"):
                M.create({**vals, "desconto_peca": D("5")})
            with pytest.raises(AccessError, match="aumentar o desconto"):
                M.browse([oid]).write({"desconto_peca": D("5")})
            with pytest.raises(AccessError, match="aumentar o desconto"):
                I.browse([iid]).write({"desconto": D("5")})
            with pytest.raises(AccessError, match="aumentar o desconto"):
                I.create({**dados, "ordem_id": oid, "desconto": D("5")})
            with pytest.raises(AccessError, match="aumentar o desconto"):
                M.browse([oid]).write({"item_ids": [("update", iid, {"descricao": "Não persistir"}),
                                                  ("update", iid, {"desconto": D("5")})]})
            assert I.browse([iid]).descricao == "Peça QA"
            def injetar(_model, vals, rec):
                return {**vals, "desconto": D("5")}
            with monkeypatch.context() as mp:
                mp.setattr(type(I), "_vals_hooks", [*type(I)._vals_hooks, injetar])
                with pytest.raises(AccessError, match="aumentar o desconto"):
                    I.create({**dados, "ordem_id": oid, "desconto": 0})
            assert I.browse([iid]).desconto == 0
        _conceder(uid, grupo)
        with db.pooled_env(user_id=uid, company_id=cid, company_ids=[cid]) as actor:
            M, I = actor["svc.ordem"], actor["svc.item"]
            assert O.desconto_servico_parcial_no_lab(actor) is True
            # A mesma linha foi transferida sem desconto. O registro antigo
            # não pode conceder desconto sobre o novo pai silenciosamente.
            antigo = I.browse([iid])
            I.browse([iid]).write({"ordem_id": dest})
            with pytest.raises(AccessError, match="mover ou reclassificar"):
                antigo.write({"desconto": D("5")})
            assert I.browse([iid]).ordem_id == dest and I.browse([iid]).desconto == 0
            # A exclusão stale usa vínculo e locks iguais aos da edição;
            # mesmo com ACL nativa, não pode apagar a linha movida.
            with pytest.raises(AccessError):
                antigo.unlink()
            assert I.browse([iid]).ordem_id == dest
            I.browse([iid]).write({"ordem_id": oid})
            with pytest.raises(AccessError):
                I.create({**dados, "ordem_id": uuid4(), "desconto": 5})
            with pytest.raises(AccessError):
                I.create({**dados, "ordem_id": oid, "company_id": uuid4(), "desconto": 5})
            with pytest.raises(ValueError, match="seu limite"):
                M.browse([oid]).write({"desconto_peca": D("6"), "item_ids": [("update", iid, {"desconto": D("6")})]})
            assert M.browse([oid]).desconto_peca == 0
            assert I.browse([iid]).desconto == 0
            I.browse([iid]).write({"desconto": D("5")})
            with pytest.raises(ValueError, match="seu limite"):
                M.browse([oid])._do_write({"desconto_peca": D("6")}, "alterado")
            M.browse([oid]).write({"desconto_peca": D("4")})
            I.browse([iid]).write({"quantidade": D("2")})
            assert I.browse([iid]).quantidade == D("2")
            I.browse([iid]).write({"quantidade": D("1")})
            with pytest.raises(AccessError, match="mover ou reclassificar"):
                I.browse([iid]).write({"ordem_id": dest})
            with pytest.raises(AccessError, match="mover ou reclassificar"):
                I.browse([iid])._do_write({"tipo": "servico"}, "alterado")
            with actor.acesso.sistema():
                with pytest.raises(AccessError, match="aumentar o desconto"):
                    I.browse([iid]).write({"desconto": D("6")})
        with _admin() as adm:
            adm.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=%s AND grupo_id=%s", (uid, grupo))
        with db.pooled_env(user_id=uid, company_id=cid, company_ids=[cid]) as actor:
            M, I = actor["svc.ordem"], actor["svc.item"]
            with pytest.raises(AccessError, match="aumentar o desconto"):
                I.browse([iid]).write({"desconto": D("6")})
            # Percentual igual/reduzido não autoriza ampliar o abatimento
            # nominal por quantidade, preço, grade ou hook.
            with pytest.raises(AccessError, match="aumentar o desconto"):
                I.browse([iid]).write({"quantidade": D("2")})
            with pytest.raises(AccessError, match="aumentar o desconto"):
                I.browse([iid]).write({"preco_unitario": D("200"), "desconto": D("4")})
            with pytest.raises(AccessError, match="aumentar o desconto"):
                M.browse([oid]).write({"item_ids": [("update", iid, {"quantidade": D("2")})]})
            def injetar_base(_model, vals, rec):
                return {**vals, "quantidade": D("2")}
            with monkeypatch.context() as mp:
                mp.setattr(type(I), "_vals_hooks", [*type(I)._vals_hooks, injetar_base])
                with pytest.raises(AccessError, match="aumentar o desconto"):
                    I.browse([iid]).write({"descricao": "Não persistir hook"})
            assert I.browse([iid]).descricao == "Peça QA"
            assert I.browse([iid]).quantidade == D("1")
            assert I.browse([iid]).preco_unitario == D("100")
            # Registro antigo não pode sobrescrever o subtotal calculado a partir
            # do preço atual com uma simples alteração de descrição.
            antigo = I.browse([iid])
            I.browse([iid]).write({"preco_unitario": D("90")})
            antigo.write({"descricao": "Peça QA atualizada"})
            assert I.browse([iid]).subtotal == D("85.50")
            # Redução nominal não requer nova concessão, mas não pode gravar
            # um total incompatível com a precisão efetiva da coluna.
            with pytest.raises(ValueError, match="arredondamento do banco"):
                I.browse([iid]).write({"quantidade": D("0.12345")})
            assert I.browse([iid]).quantidade == D("1")
            assert I.browse([iid]).subtotal == D("85.50")
            with pytest.raises(ValueError, match="arredondamento do banco"):
                I.create({**dados, "ordem_id": dest, "quantidade": D("1.23454"),
                          "preco_unitario": D("1000")})
            assert I.search_count(Filter.eq("ordem_id", dest)) == 0
            compativel = I.create({**dados, "ordem_id": dest, "quantidade": D("1000"),
                                  "preco_unitario": D("1.2345641")})
            gravado = I.browse([compativel.id])
            assert gravado.preco_unitario == D("1.234564")
            assert gravado.subtotal == D("1234.56")
            with pytest.raises(ValueError, match="total do item"):
                I.browse([iid])._do_write({"subtotal": D("1")}, "alterado")
            with pytest.raises(ValueError, match="total do item"):
                I.browse([iid])._do_write({"preco_unitario": D("80")}, "alterado")
            def injetar_subtotal(_model, vals, rec):
                return {**vals, "subtotal": D("1")}
            with monkeypatch.context() as mp:
                mp.setattr(type(I), "_vals_hooks", [*type(I)._vals_hooks, injetar_subtotal])
                with pytest.raises(ValueError, match="total do item"):
                    I.browse([iid]).write({"descricao": "Não persistir subtotal"})
                with pytest.raises(ValueError, match="total do item"):
                    I.create({**dados, "ordem_id": dest})
            assert I.browse([iid]).subtotal == D("85.50")
            assert I.browse([iid]).descricao == "Peça QA atualizada"
            I.browse([iid]).write({"desconto": D("4")})
            M.browse([oid]).write({"desconto_peca": D("3")})
            assert M.browse([oid]).estado == "aberta"
            assert not M.browse([oid]).venda_id and not M.browse([oid]).movimento_id
            assert I.browse([iid]).desconto == D("4")
            assert I.search_count(Filter.eq("ordem_id", oid)) == 1
    finally:
        with _admin() as adm:
            adm.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=%s", (uid,))
        monkeypatch.delenv("MOODUO_ACESSO_OPERACIONAL_LAB", raising=False)


def test_os_item_e_cabecalho_concorrentes_preservam_limite(empresa_isolada, monkeypatch):  # noqa: F811
    """Duas concessões de 6% concorrentes não podem resultar em 11,64%."""
    from mooduo.addons.mooduo_core.desconto import desconto_efetivo
    from mooduo.addons.mooduo_settings.models import set_values

    cid, uid = empresa_isolada.id, empresa_isolada.user_id
    monkeypatch.delenv("MOODUO_ACESSO_OPERACIONAL_LAB", raising=False)
    with env_commit(cid) as env:
        cli = env["core.parceiro"].create({"nome": "QA OS Concorrente", "eh_cliente": True})
        set_values(env, {"servicos.permite_precadastro": True, "servicos.desconto_max_peca": 20})
        env.conn.execute("UPDATE core_user SET desconto_maximo_percentual=10 WHERE id=%s", (uid,))
        ordem = env["svc.ordem"].create({"parceiro_id": cli.id, "defeito": "QA concorrente", "atende": "nenhum"})
        item = env["svc.item"].create({"ordem_id": ordem.id, "tipo": "peca", "descricao": "Peça QA",
                                      "quantidade": D("1"), "preco_unitario": D("100")})
        oid, iid = ordem.id, item.id
    monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
    with env_commit(cid) as env:
        grupo = O.grupos_desconto_servico_parcial_do_lab(env.conn)["servicos.desconto"]
    with _admin() as adm:
        base = adm.execute("SELECT id FROM acesso_grupo WHERE categoria='servicos' AND nome='Usuário' AND ativo").fetchone()
        assert base
    _conceder(uid, base[0])
    _conceder(uid, grupo)
    try:
        barreira = Barrier(2, timeout=10)

        def gravar(modelo, rid, campo):
            try:
                with db.pooled_env(user_id=uid, company_id=cid, company_ids=[cid]) as actor:
                    actor.conn.execute("SET LOCAL lock_timeout='10s'")
                    actor.conn.execute("SET LOCAL statement_timeout='15s'")
                    rec = actor[modelo].browse([rid])
                    assert getattr(rec, campo) == 0
                    barreira.wait()
                    rec.write({campo: D("6")})
                return "ok"
            except ValueError as exc:
                assert "seu limite de 10%" in str(exc)
                return "limite"

        with ThreadPoolExecutor(max_workers=2) as pool:
            a = pool.submit(gravar, "svc.ordem", oid, "desconto_peca")
            b = pool.submit(gravar, "svc.item", iid, "desconto")
            assert sorted([a.result(timeout=25), b.result(timeout=25)]) == ["limite", "ok"]
        with env_commit(cid) as env:
            ordem, item = env["svc.ordem"].browse([oid]), env["svc.item"].browse([iid])
            assert sorted([ordem.desconto_peca, item.desconto]) == [D("0"), D("6")]
            assert desconto_efetivo(item.desconto, ordem.desconto_peca) == D("6")
            assert ordem.estado == "aberta" and not ordem.venda_id and not ordem.movimento_id
    finally:
        with _admin() as adm:
            adm.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=%s", (uid,))
        monkeypatch.delenv("MOODUO_ACESSO_OPERACIONAL_LAB", raising=False)


@pytest.mark.parametrize("balcao", [False, True])
@pytest.mark.parametrize("direito,desconto,empresa_certa,acl,limite,erro", [
    (False, 5, True, True, 10, "copiar o desconto"),
    (True, 5, False, True, 10, "copiar o desconto"),
    (True, 5, True, False, 10, "ACL"),
    (True, 11, True, True, 10, "limite"),
    (True, 5, True, True, 10, None),
    (False, 0, True, False, 0, None),
])
def test_copia_recusa_antes_da_conta_servico(monkeypatch, balcao, direito, desconto, empresa_certa, acl, limite, erro):
    from types import SimpleNamespace as NS
    from unittest.mock import Mock

    from mooduo.addons.mooduo_core import desconto as core
    from mooduo.addons.mooduo_service import balcao as B, servico as S
    from mooduo.orm import desconto_pedido_lab as V, desconto_servico_lab as L
    from mooduo.orm import receber_servico_lab as R

    cid, oid = uuid4(), uuid4()
    ordem = NS(id=oid, company_id=cid if empresa_certa else uuid4(), estado="aberta",
               parceiro_id=uuid4(), forma_pagamento_id=None, desconto_peca=D(desconto), desconto_servico=D(0))
    item = NS(ordem_id=oid, company_id=ordem.company_id, tipo="peca", desconto=D(0))
    acesso = Mock()
    if not acl:
        acesso.exigir.side_effect = AccessError("ACL")
    class Env:
        from contextlib import nullcontext

        conn = NS(transaction=nullcontext)
        company_id = cid

        def __getitem__(self, model):
            assert model in ("svc.ordem", "core.parceiro")
            return NS(browse=lambda _ids: ordem if model == "svc.ordem" else NS())

    env = Env()
    env.acesso = acesso
    monkeypatch.setattr(O, "modo_lab", lambda _conn: True)
    monkeypatch.setattr(L, "_pais", lambda _env, ids: {oid: ordem} if ids == {oid} else {})
    # Este teste isola a concessão de desconto na cópia; a autoridade
    # de entrada no recebimento é exercitada nos testes específicos.
    monkeypatch.setattr(R, "validar_entrada", lambda _env, r, **_kw: r)
    monkeypatch.setattr(V, "_direito", lambda _env: direito)
    monkeypatch.setattr(core, "limite_desconto", lambda _env: D(limite))
    monkeypatch.setattr(S, "_conferir_cliente", Mock())
    monkeypatch.setattr(S, "_conferir_forma", Mock())
    monkeypatch.setattr(S, "_itens", lambda *_: [item])
    monkeypatch.setattr(S, "falta_para_receber", lambda *_: None)
    class PararAntesDeEfeito(Exception):
        pass
    conta = Mock(side_effect=PararAntesDeEfeito)
    monkeypatch.setattr(S, "_conta_servico", conta)
    for nome in ("confirmar_venda", "faturar_venda", "lancar", "_baixar_estoque", "emitir_nfse_automatica"):
        monkeypatch.setattr(S, nome, Mock(side_effect=AssertionError("efeito proibido")))
    comissao = Mock(side_effect=PararAntesDeEfeito)
    caixa = NS(sessao_para_receber=Mock(return_value=NS(id=uuid4())),
               receber_titulo=Mock(side_effect=AssertionError("efeito proibido")))
    monkeypatch.setattr(B, "_caixa", lambda *_: caixa)
    monkeypatch.setattr(S, "ramo", lambda *_: next(iter(S.RAMOS_ATENDIMENTO)))
    monkeypatch.setattr(S, "lancar_comissao", comissao)
    def executar():
        if balcao:
            return B.receber_no_balcao(env, oid, [(uuid4(), "1.00")], uuid4())
        return S.receber(env, ordem)
    if erro:
        with pytest.raises((AccessError, ValueError), match=erro):
            executar()
        conta.assert_not_called()
        comissao.assert_not_called()
    else:
        with pytest.raises(PararAntesDeEfeito):
            executar()
        if balcao:
            comissao.assert_called_once_with(env, ordem)
            conta.assert_not_called()
        else:
            conta.assert_called_once_with(env)
            comissao.assert_not_called()
    caixa.receber_titulo.assert_not_called()
    for nome in ("confirmar_venda", "faturar_venda", "lancar", "_baixar_estoque", "emitir_nfse_automatica"):
        getattr(S, nome).assert_not_called()


def test_os_copia_desconto_sem_vendas_nao_inicia_recebimento(empresa_isolada, monkeypatch):  # noqa: F811
    from unittest.mock import Mock
    from types import SimpleNamespace as NS

    from mooduo.addons.mooduo_service import acesso as A, balcao as B, servico as S
    from mooduo.addons.mooduo_settings.models import set_values

    cid, uid = empresa_isolada.id, empresa_isolada.user_id
    monkeypatch.delenv("MOODUO_ACESSO_OPERACIONAL_LAB", raising=False)
    with env_commit(cid) as env:
        cli = env["core.parceiro"].create({"nome": "QA OS Cópia", "eh_cliente": True})
        set_values(env, {"servicos.permite_precadastro": True, "servicos.desconto_max_peca": 20})
        env.conn.execute("UPDATE core_user SET desconto_maximo_percentual=10 WHERE id=%s", (uid,))
        ordem = env["svc.ordem"].create({"parceiro_id": cli.id, "defeito": "QA sem receber", "atende": "nenhum",
                                        "desconto_peca": D("5")})
        item = env["svc.item"].create({"ordem_id": ordem.id, "tipo": "peca", "descricao": "Peça QA",
                                      "quantidade": D("1"), "preco_unitario": D("100")})
        oid, iid = ordem.id, item.id
    monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
    with env_commit(cid) as env:
        grupo = O.grupos_desconto_servico_parcial_do_lab(env.conn)["servicos.desconto"]
        venda = O.grupos_desconto_pedido_parcial_do_lab(env.conn)["vendas.desconto"]
        receber = O.grupos_receber_servico_parcial_do_lab(env.conn)["servicos.receber"]
    with _admin() as adm:
        bases = adm.execute("SELECT id FROM acesso_grupo WHERE categoria IN ('servicos','vendas') "
                            "AND nome='Usuário' AND ativo").fetchall()
        assert len(bases) == 2
    for gid in [grupo, *(b[0] for b in bases)]:
        _conceder(uid, gid)
    class PararAntesDeEfeito(Exception):
        pass
    conta = Mock(side_effect=PararAntesDeEfeito)
    monkeypatch.setattr(S, "_conta_servico", conta)
    comissao = Mock(side_effect=PararAntesDeEfeito)
    caixa = NS(sessao_para_receber=Mock(return_value=NS(id=uuid4())),
               receber_titulo=Mock(side_effect=AssertionError("efeito proibido")))
    monkeypatch.setattr(B, "_caixa", lambda *_: caixa)
    monkeypatch.setattr(S, "ramo", lambda *_: next(iter(S.RAMOS_ATENDIMENTO)))
    monkeypatch.setattr(S, "lancar_comissao", comissao)
    # Não testar fluxos de aprovação/checklist neste recorte.
    monkeypatch.setattr(S, "falta_para_receber", lambda *_: None)
    # O fixture simula o papel nativo da recepção para testar a nova
    # concessão independente. Nenhuma baixa ou comissão é executada.
    papel = Mock(return_value=True)
    monkeypatch.setattr(A, "pode_receber_pagamento", papel)
    try:
        with db.pooled_env(user_id=uid, company_id=cid, company_ids=[cid]) as actor:
            ordem = actor["svc.ordem"].browse([oid])
            assert not O.receber_servico_parcial_no_lab(actor)
            with pytest.raises(AccessError, match="receber a ordem"):
                S.receber(actor, ordem, emitir_nfse=False)
            with pytest.raises(AccessError, match="receber a ordem"):
                B.receber_no_balcao(actor, oid, [(uuid4(), "1.00")], uid)
            conta.assert_not_called()
            comissao.assert_not_called()
            caixa.sessao_para_receber.assert_not_called()
        _conceder(uid, receber)
        with db.pooled_env(user_id=uid, company_id=cid, company_ids=[cid]) as actor:
            assert O.receber_servico_parcial_no_lab(actor)
            ordem = actor["svc.ordem"].browse([oid])
            papel.return_value = False
            with pytest.raises(AccessError, match="receber a ordem"):
                S.receber(actor, ordem)
            papel.return_value = True
            with pytest.raises(AccessError, match="próprio usuário"):
                B.receber_no_balcao(actor, oid, [(uuid4(), "1.00")], uuid4())
            assert O.desconto_servico_parcial_no_lab(actor)
            assert not O.desconto_pedido_parcial_no_lab(actor)
            ordem = actor["svc.ordem"].browse([oid])
            with pytest.raises(AccessError, match="copiar o desconto"):
                S.receber(actor, ordem, emitir_nfse=False)
            with pytest.raises(AccessError, match="copiar o desconto"):
                B.receber_no_balcao(actor, oid, [(uuid4(), "1.00")], uid)
            comissao.assert_not_called()
            caixa.receber_titulo.assert_not_called()
            conta.assert_not_called()
            assert ordem.estado == "aberta"
            assert not ordem.venda_id and not ordem.movimento_id
        _conceder(uid, venda)
        with db.pooled_env(user_id=uid, company_id=cid, company_ids=[cid]) as actor:
            assert O.desconto_pedido_parcial_no_lab(actor)
            ordem = actor["svc.ordem"].browse([oid])
            with actor.acesso.sistema():
                with pytest.raises(AccessError, match="receber a ordem"):
                    S.receber(actor, ordem, emitir_nfse=False)
            conta.assert_not_called()
            with pytest.raises(PararAntesDeEfeito):
                S.receber(actor, ordem, emitir_nfse=False)
            conta.assert_called_once_with(actor)
            with pytest.raises(PararAntesDeEfeito):
                B.receber_no_balcao(actor, oid, [(uuid4(), "1.00")], uid)
            comissao.assert_called_once()
            caixa.receber_titulo.assert_not_called()
            conta.assert_called_once_with(actor)
            assert actor["svc.item"].browse([iid]).desconto == 0
            assert not ordem.venda_id and not ordem.movimento_id
    finally:
        with _admin() as adm:
            adm.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=%s", (uid,))
        monkeypatch.delenv("MOODUO_ACESSO_OPERACIONAL_LAB", raising=False)


@pytest.mark.parametrize("modo", [False, True])
def test_prevalidacao_balcao_rele_estado_ou_preserva_modo_normal(monkeypatch, modo):
    from types import SimpleNamespace as NS
    from unittest.mock import Mock

    from mooduo.addons.mooduo_service import servico as S
    from mooduo.orm import desconto_servico_lab as L

    oid = uuid4()
    env = NS(conn=object())
    anterior = NS(id=oid, estado="aberta")
    atual = NS(id=oid, estado="fechada")
    pais = Mock(return_value={oid: atual})
    linhas = Mock(side_effect=AssertionError("não ler itens neste estado"))
    monkeypatch.setattr(O, "modo_lab", lambda _conn: modo)
    monkeypatch.setattr(L, "_pais", pais)
    monkeypatch.setattr(S, "_itens", linhas)
    if modo:
        with pytest.raises(S.OsErro, match="fechada"):
            S.prevalidar_descontos_balcao_lab(env, anterior)
        pais.assert_called_once_with(env, {oid})
    else:
        assert S.prevalidar_descontos_balcao_lab(env, anterior) is anterior
        pais.assert_not_called()
    linhas.assert_not_called()


def test_os_cancelamento_tem_grupo_independente(empresa_isolada, monkeypatch):  # noqa: F811
    from mooduo.addons.mooduo_service import servico as S

    cid, uid = empresa_isolada.id, empresa_isolada.user_id
    monkeypatch.delenv("MOODUO_ACESSO_OPERACIONAL_LAB", raising=False)
    with env_commit(cid) as env:
        cli = env["core.parceiro"].create({"nome": "QA OS Cancelar", "eh_cliente": True})
        dados = {"parceiro_id": cli.id, "defeito": "QA cancelar", "atende": "nenhum"}
        oid = env["svc.ordem"].create(dados).id
        cancelada_id = S.situacao(env, "cancelada").id
        from mooduo.addons.mooduo_settings.models import set_values

        set_values(env, {"servicos.exigir_justificativa": True})
    monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
    with env_commit(cid) as env:
        grupo = O.grupos_cancelar_servico_parcial_do_lab(env.conn)["servicos.cancelar"]
        grupo_reabrir = O.grupos_reabrir_servico_parcial_do_lab(env.conn)["servicos.reabrir"]
    with _admin() as adm:
        base = adm.execute("SELECT id FROM acesso_grupo WHERE categoria='servicos' AND nome='Usuário' AND ativo").fetchone()
        assert base
    _conceder(uid, base[0])
    try:
        with db.pooled_env(user_id=uid, company_id=cid, company_ids=[cid]) as actor:
            M = actor["svc.ordem"]
            ordem = M.browse([oid])
            assert not O.cancelar_servico_parcial_no_lab(actor)
            with pytest.raises(AccessError, match="cancelar a ordem"):
                S.cancelar(actor, ordem)
            with pytest.raises(AccessError, match="cancelar a ordem"):
                ordem.write({"estado": "cancelada"})
            with pytest.raises(AccessError, match="Crie a ordem aberta"):
                M.create(dict(dados, estado="cancelada"))
            assert M.browse([oid]).estado == "aberta"
        _conceder(uid, grupo)
        with db.pooled_env(user_id=uid, company_id=cid, company_ids=[cid]) as actor:
            from mooduo.orm import cancelar_servico_lab as C

            ordem = actor["svc.ordem"].browse([oid])
            assert O.cancelar_servico_parcial_no_lab(actor)
            assert not O.receber_servico_parcial_no_lab(actor)
            with monkeypatch.context() as m:
                m.setattr(C, "_papel", lambda _: False)
                with pytest.raises(AccessError, match="cancelar a ordem"):
                    S.cancelar(actor, ordem)
            # Mesmo com o grupo, edição direta não substitui ação auditada.
            for vals in ({"estado": "cancelada"},
                         {"estado": "cancelada", "situacao_id": cancelada_id},
                         {"estado": "aberta", "situacao_id": cancelada_id}):
                with pytest.raises(AccessError, match="Use a ação"):
                    ordem.write(vals)
            with pytest.raises(AccessError, match="Crie a ordem aberta"):
                actor["svc.ordem"].create(dict(dados, estado="aberta", situacao_id=cancelada_id))
            assert actor["svc.ordem"].browse([oid]).estado == "aberta"
            with pytest.raises(S.OsErro, match="justificativa"):
                S.cancelar(actor, ordem, justificativa="  ")
            from mooduo.addons.mooduo_settings import justificativa as J

            with monkeypatch.context() as m:
                def falhar_registro(*args, **kwargs):
                    raise RuntimeError("falha sintética do histórico")

                m.setattr(J, "registrar_justificativa", falhar_registro)
                with pytest.raises(RuntimeError, match="falha sintética"):
                    S.cancelar(actor, ordem, justificativa="Teste de rollback")
                assert actor["svc.ordem"].browse([oid]).estado == "aberta"
            # Hook tardio não pode esvaziar ou substituir a ação de cancelamento.
            def retirar_transicao(model, vals, rec):
                return {} if vals.get("estado") == "cancelada" else vals

            with monkeypatch.context() as m:
                m.setattr(type(ordem), "_vals_hooks", [*type(ordem)._vals_hooks, retirar_transicao])
                with pytest.raises(AccessError, match="Use a ação"):
                    S.cancelar(actor, ordem, justificativa="Teste sem transição")
            assert actor["svc.ordem"].browse([oid]).estado == "aberta"
            # A ação nativa confere justificativa; use um texto sintético.
            atual = S.cancelar(actor, ordem, justificativa="Teste isolado de permissão")
            assert atual.estado == "cancelada"
            assert atual.situacao_id == cancelada_id
            assert not atual.movimento_id and not atual.venda_id
            assert not O.reabrir_servico_parcial_no_lab(actor)
            with pytest.raises(AccessError, match="reabrir a ordem"):
                S.reabrir(actor, atual)
            with pytest.raises(AccessError, match="reabrir a ordem"):
                atual.write({"estado": "aberta"})
            assert actor["svc.ordem"].browse([oid]).estado == "cancelada"
        with _admin() as adm:
            adm.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=%s AND grupo_id=%s", (uid, grupo))
        _conceder(uid, grupo_reabrir)
        with db.pooled_env(user_id=uid, company_id=cid, company_ids=[cid]) as actor:
            atual = actor["svc.ordem"].browse([oid])
            assert O.reabrir_servico_parcial_no_lab(actor)
            assert not O.cancelar_servico_parcial_no_lab(actor)
            aberta_id = actor["svc.situacao"].search(Filter.eq("codigo", "aberta"), limit=1).id
            with pytest.raises(AccessError, match="Use a ação"):
                atual.write({"estado": "aberta", "situacao_id": aberta_id})
            def retirar_reabertura(model, vals, rec):
                return {} if vals.get("estado") == "aberta" else vals

            with monkeypatch.context() as m:
                m.setattr(type(atual), "_vals_hooks", [*type(atual)._vals_hooks, retirar_reabertura])
                with pytest.raises(AccessError, match="Use a ação"):
                    S.reabrir(actor, atual)
            assert actor["svc.ordem"].browse([oid]).estado == "cancelada"
            atual = S.reabrir(actor, atual)
            assert atual.estado == "aberta" and atual.situacao_id == aberta_id
            assert not atual.movimento_id and not atual.venda_id
    finally:
        with _admin() as adm:
            adm.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=%s", (uid,))
        monkeypatch.delenv("MOODUO_ACESSO_OPERACIONAL_LAB", raising=False)


def test_os_estorno_em_revisao_preserva_estado_e_vinculos(empresa_isolada, monkeypatch):  # noqa: F811
    from mooduo.addons.mooduo_service import servico as S
    from mooduo.orm import cancelar_servico_lab as C

    cid, uid = empresa_isolada.id, empresa_isolada.user_id
    monkeypatch.delenv("MOODUO_ACESSO_OPERACIONAL_LAB", raising=False)
    with env_commit(cid) as env:
        cli = env["core.parceiro"].create({"nome": "QA OS Estorno Vedado", "eh_cliente": True})
        oid = env["svc.ordem"].create({"parceiro_id": cli.id, "defeito": "QA estorno", "atende": "nenhum"}).id
        fechada_id = S.situacao(env, "fechada").id
        aberta_id = S.situacao(env, "aberta").id
    with _admin() as adm:
        # Estado fictício de fechamento, sem faturar, lançar estoque ou chamar SEFAZ.
        adm.execute("UPDATE svc_ordem SET estado='fechada',situacao_id=%s,estoque_baixado=true "
                    "WHERE company_id=%s AND id=%s", (fechada_id, cid, oid))
        base = adm.execute("SELECT id FROM acesso_grupo WHERE categoria='servicos' AND nome='Usuário' AND ativo").fetchone()
        assert base
    monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
    with env_commit(cid) as env:
        receber = O.grupos_receber_servico_parcial_do_lab(env.conn)["servicos.receber"]
        reabrir = O.grupos_reabrir_servico_parcial_do_lab(env.conn)["servicos.reabrir"]
    for grupo in (base[0], receber, reabrir):
        _conceder(uid, grupo)
    try:
        with db.pooled_env(user_id=uid, company_id=cid, company_ids=[cid]) as actor:
            M = actor["svc.ordem"]
            ordem = M.browse([oid])
            assert O.receber_servico_parcial_no_lab(actor) and O.reabrir_servico_parcial_no_lab(actor)
            assert ordem.estado == "fechada" and ordem.estoque_baixado
            dados = {"parceiro_id": cli.id, "defeito": "QA tentativa de criação", "atende": "nenhum"}
            for vals in ({"estado": "fechada"}, {"estado": "aberta", "situacao_id": fechada_id},
                         {"estoque_baixado": True}, {"equipamento_inativado": True},
                         {"venda_id": uuid4()}, {"movimento_id": uuid4()}):
                with pytest.raises(AccessError, match="Crie a ordem aberta"):
                    M.create(dict(dados, **vals))
            validos = dict(dados, estado="aberta", situacao_id=aberta_id)
            with pytest.raises(AccessError, match="Crie a ordem aberta"):
                M.create_batch([validos, dict(dados, estoque_baixado=True)])
            assert not M.search(Filter.eq("defeito", dados["defeito"]))

            def injetar_flag(model, vals, rec):
                return dict(vals, estoque_baixado=True)

            with monkeypatch.context() as mp:
                mp.setattr(type(M), "_vals_hooks", [*type(M)._vals_hooks, injetar_flag])
                with pytest.raises(AccessError, match="Crie a ordem aberta"):
                    M.create(validos)
            assert not M.search(Filter.eq("defeito", dados["defeito"]))
            nova = M.create(validos)
            assert nova.estado == "aberta" and not nova.estoque_baixado
            assert not nova.venda_id and not nova.movimento_id and not nova.equipamento_inativado
            for vals in ({"estado": "fechada"}, {"estado": "aberta", "situacao_id": fechada_id},
                         {"venda_id": uuid4()}, {"movimento_id": uuid4()}, {"estoque_baixado": True},
                         {"equipamento_inativado": True}):
                with pytest.raises(AccessError, match="Use o recebimento"):
                    nova.write(vals)
            with monkeypatch.context() as mp:
                mp.setattr(type(M), "_vals_hooks", [*type(M)._vals_hooks, injetar_flag])
                with pytest.raises(AccessError, match="Use o recebimento"):
                    nova.write({"estado": "aberta"})
            nova.write({"estado": "aberta", "situacao_id": aberta_id})
            assert nova.estado == "aberta" and not nova.estoque_baixado
            # Escopo nativo sintético sem movimentar estoque nem criar fatura.
            from mooduo.orm import receber_servico_lab as R
            from mooduo.addons.mooduo_service import acesso as A
            monkeypatch.setattr(A, "pode_receber_pagamento", lambda _: True)
            vals = {"estoque_baixado": True}
            with R.escrita_da_acao(actor, nova, vals):
                nova.write(vals)
            assert M.browse([nova.id]).estoque_baixado

            with pytest.raises(AccessError, match=C.ESTORNO_EM_REVISAO.split(":")[0]):
                S.estornar(actor, ordem)
            for vals in ({"estado": "aberta"}, {"situacao_id": aberta_id}, {"venda_id": None},
                         {"movimento_id": None}, {"estoque_baixado": False}, {"equipamento_inativado": False}):
                with pytest.raises(AccessError, match="Estorno de ordem de serviço indisponível"):
                    ordem.write(vals)
            atual = M.browse([oid])
            assert atual.estado == "fechada" and atual.situacao_id == fechada_id and atual.estoque_baixado
            assert not atual.venda_id and not atual.movimento_id
    finally:
        with _admin() as adm:
            adm.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=%s", (uid,))
        monkeypatch.delenv("MOODUO_ACESSO_OPERACIONAL_LAB", raising=False)
