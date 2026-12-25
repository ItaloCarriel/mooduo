"""Cota previamente reservada: somente dados sintéticos, sem cobrar offline."""
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from decimal import Decimal as D
from uuid import uuid4

import pytest
from psycopg.errors import CheckViolation

from mooduo import clock
from mooduo.addons.mooduo_catalogo import promocoes_offline as O, promocoes_uso as U
from tests.test_promocoes_uso import _cenario, _pedido


def _dinheiro_padrao(env):
    # Fixtures com commit não devem deixar formas extras na empresa A da suíte.
    from mooduo.addons.mooduo_settings import pagamento as PG
    from mooduo.orm import Filter

    PG.garantir_padroes(env)
    forma = env["pgto.forma"].search(Filter.and_(
        Filter.eq("company_id", env.company_id), Filter.eq("nome", "Dinheiro")), limit=1)
    assert forma and forma.tipo == "dinheiro" and forma.ativo
    return forma


def _dados(env, *, persistente=False):
    regra, prod = _cenario(env)
    itens, ctx = _pedido(env, prod)
    forma = _dinheiro_padrao(env) if persistente else env["pgto.forma"].create({"nome": "Dinheiro offline " + uuid4().hex,
                                     "tipo": "dinheiro", "ativo": True})
    ctx = replace(ctx, formas_pagamento=frozenset({str(forma.id)}))
    return regra, itens, ctx, dict(caixa_id=uuid4(), sessao_id=uuid4(), venda_id=uuid4(),
                                  uuid_local=uuid4(), total_esperado=D("90"))


def test_cota_offline_reservada_e_nao_reciclada_ao_expirar(make_env, monkeypatch):
    with make_env("A") as env:
        regra, itens, ctx, dados = _dados(env)
        agora = clock.now()
        monkeypatch.setattr(clock, "now", lambda: agora)
        r = O._preparar(env, itens, ctx, **dados)
        assert r["vigente"] and not r["permite_cobrar_offline"]
        assert O._preparar(env, itens, ctx, **dados) == r
        assert r["expira_em"] == O._instante(agora + timedelta(minutes=30))
        assert U.prever(env, itens, ctx).liquido == D("100")
        with pytest.raises(ValueError, match="outros dados"):
            O._preparar(env, itens, ctx, **{**dados, "caixa_id": uuid4()})
        with pytest.raises(ValueError, match="já possui"):
            O._preparar(env, itens, ctx, **{**dados, "uuid_local": uuid4()})
        with pytest.raises(ValueError, match="total aceito"):
            O._preparar(env, itens, ctx, **{**dados, "uuid_local": uuid4(), "venda_id": uuid4()})
        monkeypatch.setattr(clock, "now", lambda: agora + timedelta(minutes=30))
        assert not O._preparar(env, itens, ctx, **dados)["vigente"]
        assert U.prever(env, itens, ctx).liquido == D("100")
        with pytest.raises(ValueError, match="conciliação"):
            U.transicionar(env, "pdv", r["referencia"], "liberado")
        with pytest.raises(ValueError, match="preparação"):
            U.reservar(env, r["referencia"], itens, ctx, total_esperado=90)
        with pytest.raises(CheckViolation), env.conn.transaction():
            env.conn.execute("UPDATE catalogo_promocao_consumo SET quantidade=1 "
                             "WHERE regra_id=%s", (regra,))
        with pytest.raises(CheckViolation), env.conn.transaction():
            env.conn.execute("UPDATE catalogo_promocao_uso SET estado='liberado',encerrado_em=now() "
                             "WHERE id=%s", (r["uso_id"],))
        with pytest.raises(CheckViolation), env.conn.transaction():
            env.conn.execute("DELETE FROM catalogo_promocao_consumo WHERE uso_id=%s", (r["uso_id"],))


def test_sem_cota_offline_para_pix_cupom_cliente_ou_preco_legado(make_env):
    with make_env("A") as env:
        _, itens, ctx, dados = _dados(env)
        pix = env["pgto.forma"].create({"nome": "Pix offline " + uuid4().hex, "tipo": "pix", "ativo": True})
        for contexto in (replace(ctx, cupom="TESTE"), replace(ctx, grupos_clientes=frozenset({"1"})),
                         replace(ctx, formas_pagamento=frozenset())):
            with pytest.raises(ValueError, match="sem cupom"):
                O._preparar(env, itens, contexto, **dados)
        with pytest.raises(ValueError, match="dinheiro"):
            O._preparar(env, itens, replace(ctx, formas_pagamento=frozenset({str(pix.id)})), **dados)
        with pytest.raises(ValueError, match="legado"):
            O._preparar(env, [replace(itens[0], bloqueado=True)], ctx, **dados)
        assert U.prever(env, itens, ctx).liquido == D("90")


def test_adaptador_pdv_nao_altera_venda_nem_recebe_pagamento(make_env):
    from mooduo.addons.mooduo_pos_retail import promocoes_offline as P, servico as S
    from tests.test_pdv_fluxo import _estoque, _loja, _venda_com_itens

    with make_env("A") as env:
        _, prod = _cenario(env)
        prod = env["core.produto"].browse(prod)
        caixa, _, ponto = _loja(env)
        _estoque(env, prod, ponto, 10)
        venda = _venda_com_itens(env, caixa, (prod, D("2")))
        forma = env["pgto.forma"].create({"nome": "Dinheiro PDV " + uuid4().hex,
                                         "tipo": "dinheiro", "ativo": True})
        args = dict(uuid_local=uuid4(), forma_id=forma.id, total_esperado=D("90"))
        r = P.preparar(env, venda.id, **args)
        assert P.preparar(env, venda.id, **args) == r
        assert env["pos.venda"].browse(venda.id).estado == "rascunho"
        assert S.totais(env, venda.id)["total_liquido"] == D("100")
        assert env.conn.execute("SELECT count(*) FROM pos_pagamento WHERE venda_id=%s",
                                (venda.id,)).fetchone()[0] == 0


def test_online_e_offline_disputam_mesma_cota(make_env):
    from concurrent.futures import ThreadPoolExecutor

    from mooduo import db
    from mooduo.orm import Environment

    with make_env("A", rollback=False) as env:
        _, itens, ctx, dados = _dados(env, persistente=True)
        cid = env.company_id

    def reservar(modo):
        with db.connect() as conn, conn.transaction():
            e = Environment(conn, user_id=None, company_id=cid, company_ids=[cid])
            e.apply_db_context()
            try:
                if modo == "offline":
                    O._preparar(e, itens, ctx, **dados)
                else:
                    U.reservar(e, uuid4().hex, itens, ctx, total_esperado=90)
            except ValueError as exc:
                assert "total aceito" in str(exc) or "preço mudou" in str(exc)
                return "recalcular"
            return "reservado"

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(reservar, ["offline", "online"])) == ["recalcular", "reservado"]


def test_prazo_inclusivo_inicio_exclusivo_fim_nao_autoriza_cobranca():
    agora = datetime(2026, 12, 24, 12, tzinfo=timezone.utc)
    fim = agora + timedelta(minutes=2)
    uso = {"id": uuid4(), "referencia": "offline:" + str(uuid4()), "impressao": "a"*64,
           "snapshot": {"documento": {"expira_em": O._instante(fim)}}}
    for instante, vigente in ((agora, True), (fim - timedelta(microseconds=1), True),
                              (fim, False), (fim + timedelta(seconds=1), False)):
        metadados = O._metadados(uso, instante)
        assert metadados["vigente"] == vigente
        assert metadados["permite_cobrar_offline"] is False
