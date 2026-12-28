"""Reserva física de brinde: exclusivamente estoque e utilizações sintéticos."""
from uuid import uuid4

import pytest
from psycopg.errors import CheckViolation, ForeignKeyViolation, LockNotAvailable

from mooduo import db
from mooduo.addons.mooduo_catalogo.promocoes_uso import reservar
from mooduo.orm import Environment
from tests.test_promocoes_uso import _cenario, _cenario_brinde, _pedido


def _intencao(env, regra, produto, compra, item="1", qtd=2):
    itens, ctx = _pedido(env, compra, quantidade="1")
    uso = reservar(env, uuid4().hex, itens, ctx, total_esperado=45)
    env.conn.execute(
        "INSERT INTO catalogo_promocao_brinde "
        "(company_id,uso_id,regra_id,item,produto_id,quantidade_elegivel,quantidade_brinde,custo_unitario) "
        "VALUES (%s,%s,%s,%s,%s,1,%s,3.5)",
        (env.company_id, uso["id"], regra, item, produto, qtd))
    return uso["id"]


def _cenario_fisico(env):
    _, compra = _cenario(env)
    _, regra, produto = _cenario_brinde(env, compra)
    ponto = env["estoque.ponto"].create({"nome": "Teste brinde " + uuid4().hex})
    # 2 utilizações de uma unidade cada esgotam a cota de desconto original,
    # mas a quantidade de presentes é independente da quantidade elegível.
    u1 = _intencao(env, regra.id, produto.id, compra)
    u2 = _intencao(env, regra.id, produto.id, compra)
    return ponto.id, produto.id, regra.id, u1, u2


def _mov(env, ponto, produto, qtd, *, lote=None):
    id_ = uuid4()
    env.conn.execute(
        "INSERT INTO estoque_movimento(id,company_id,ponto_id,produto_id,tipo,quantidade,lote,origem) "
        "VALUES (%s,%s,%s,%s,%s,%s,%s,'teste_brinde')",
        (id_, env.company_id, ponto, produto, "entrada" if qtd > 0 else "saida", qtd, lote))
    return id_


def _hold(env, ponto, produto, regra, uso, qtd=2):
    env.conn.execute(
        "INSERT INTO estoque_promocao_brinde(company_id,uso_id,regra_id,item,ponto_id,produto_id,quantidade) "
        "VALUES (%s,%s,%s,'1',%s,%s,%s)", (env.company_id, uso, regra, ponto, produto, qtd))


def test_reserva_fisica_protege_movimentos_e_nao_cria_saida(make_env):
    with make_env("A") as env:
        ponto, produto, regra, u1, u2 = _cenario_fisico(env)
        entrada = _mov(env, ponto, produto, 3)
        with pytest.raises(ForeignKeyViolation), env.conn.transaction():
            _hold(env, ponto, produto, regra, u1, qtd=1)
        _hold(env, ponto, produto, regra, u1)
        assert env.conn.execute("SELECT sum(quantidade) FROM estoque_movimento WHERE id=%s",
                                (entrada,)).fetchone()[0] == 3
        with pytest.raises(CheckViolation, match="insuficiente"), env.conn.transaction():
            _hold(env, ponto, produto, regra, u2)
        _mov(env, ponto, produto, -1)
        for sql, params in (
            ("UPDATE estoque_movimento SET quantidade=2 WHERE id=%s", (entrada,)),
            ("UPDATE estoque_movimento SET lote='L1' WHERE id=%s", (entrada,)),
            ("DELETE FROM estoque_movimento WHERE id=%s", (entrada,)),
        ):
            with pytest.raises(CheckViolation, match="insuficiente"), env.conn.transaction():
                env.conn.execute(sql, params)
        with pytest.raises(CheckViolation, match="insuficiente"), env.conn.transaction():
            _mov(env, ponto, produto, -1)
        with pytest.raises(CheckViolation, match="conciliação"), env.conn.transaction():
            env.conn.execute("DELETE FROM estoque_promocao_brinde WHERE uso_id=%s", (u1,))
        # Não bloqueia o saldo negativo legado de outro produto/ponto.
        outro = env["estoque.ponto"].create({"nome": "Outro brinde " + uuid4().hex})
        _mov(env, outro.id, produto, -4)
        # Mais entrada libera nova admissão, mas não vende o estoque reservado.
        _mov(env, ponto, produto, 2)
        _hold(env, ponto, produto, regra, u2)
        with pytest.raises(CheckViolation, match="insuficiente"), env.conn.transaction():
            _mov(env, ponto, produto, -1)


def test_reserva_brinde_lote_ponto_empresa(make_env):
    with make_env("A", allowed="AB") as env:
        ponto, produto, regra, u1, _ = _cenario_fisico(env)
        _mov(env, ponto, produto, 10, lote="L1")
        with pytest.raises(CheckViolation, match="insuficiente"), env.conn.transaction():
            _hold(env, ponto, produto, regra, u1)
        env.conn.execute("UPDATE core_produto SET controla_lote=true WHERE id=%s", (produto,))
        with pytest.raises(CheckViolation, match="controle de lote"), env.conn.transaction():
            _hold(env, ponto, produto, regra, u1)
        env.conn.execute("UPDATE core_produto SET controla_lote=false WHERE id=%s", (produto,))
        env.conn.execute("UPDATE estoque_ponto SET ativo=false WHERE id=%s", (ponto,))
        with pytest.raises(CheckViolation, match="Ponto"), env.conn.transaction():
            _hold(env, ponto, produto, regra, u1)
        b = next(cid for cid in env.company_ids if cid != env.company_id)
        env_b = Environment(env.conn, user_id=None, company_id=b, company_ids=[b])
        env_b.apply_db_context()
        outro = env_b["estoque.ponto"].create({"nome": "Brinde B " + uuid4().hex})
        env.apply_db_context()
        with pytest.raises(CheckViolation, match="Ponto"), env.conn.transaction():
            _hold(env, outro.id, produto, regra, u1)


def test_movimento_e_reserva_concorrentes(make_env):
    # Dados de cenário comitados; as duas transações concorrentes sempre
    # voltam atrás, não deixam reserva física artificial persistida na suíte.
    with make_env("A", rollback=False) as env:
        ponto, produto, regra, u1, u2 = _cenario_fisico(env)
        _mov(env, ponto, produto, 2)
        cid = env.company_id

    def ambiente(conn):
        e = Environment(conn, user_id=None, company_id=cid, company_ids=[cid])
        e.apply_db_context()
        return e

    with db.connect() as c1, c1.transaction(force_rollback=True):
        e1 = ambiente(c1)
        _hold(e1, ponto, produto, regra, u1)
        with db.connect() as c2, c2.transaction(force_rollback=True):
            e2 = ambiente(c2)
            with pytest.raises(LockNotAvailable), c2.transaction():
                _hold(e2, ponto, produto, regra, u2)
            with pytest.raises(LockNotAvailable), c2.transaction():
                _mov(e2, ponto, produto, -1)
    # Inverso: saída iniciada primeiro não deixa a reserva admitir saldo antigo.
    with db.connect() as c1, c1.transaction(force_rollback=True):
        _mov(ambiente(c1), ponto, produto, -1)
        with db.connect() as c2, c2.transaction(force_rollback=True):
            e2 = ambiente(c2)
            with pytest.raises(LockNotAvailable), c2.transaction():
                _hold(e2, ponto, produto, regra, u1)
    with db.connect() as c1, c1.transaction(force_rollback=True):
        _hold(ambiente(c1), ponto, produto, regra, u2)
    # O snapshot antigo do leitor não serve como prova: mesmo se a conexão
    # abriu antes de outra saída comitada, a admissão lê saldo atualizado.
    with db.connect() as c1, c1.transaction(force_rollback=True):
        e1 = ambiente(c1)
        assert c1.execute("SELECT sum(quantidade) FROM estoque_movimento WHERE ponto_id=%s AND produto_id=%s",
                          (ponto, produto)).fetchone()[0] == 2
        with db.connect() as c2, c2.transaction():
            _mov(ambiente(c2), ponto, produto, -1)
        with pytest.raises(CheckViolation, match="insuficiente"), c1.transaction():
            _hold(e1, ponto, produto, regra, u1)


def test_reserva_preserva_cadastro_compartilhado_sob_rls(make_env):
    with make_env("A", allowed="AB") as env:
        ponto, produto, regra, u1, _ = _cenario_fisico(env)
        # Tipo próprio global, produto global: o outro contexto consegue
        # editar os cadastros, mas não enxerga o hold da empresa A.
        tipo = env["catalogo.tipo_produto"].create({"nome": "Tipo " + uuid4().hex, "shared": True})
        env.conn.execute("UPDATE core_produto SET company_id=NULL,tipo_produto=%s WHERE id=%s",
                         (tipo.id, produto))
        _mov(env, ponto, produto, 3)
        _hold(env, ponto, produto, regra, u1)
        for sql, params in (
            ("UPDATE estoque_ponto SET ativo=false WHERE id=%s", (ponto,)),
            ("UPDATE core_produto SET ativo=false WHERE id=%s", (produto,)),
            ("UPDATE core_produto SET deleted_at=now() WHERE id=%s", (produto,)),
            ("UPDATE core_produto SET controla_lote=true WHERE id=%s", (produto,)),
            ("UPDATE core_produto SET mao_de_obra=true WHERE id=%s", (produto,)),
            ("UPDATE core_produto SET tipo_produto=NULL WHERE id=%s", (produto,)),
            ("UPDATE core_produto SET company_id=%s WHERE id=%s", (env.company_id, produto)),
            ("UPDATE catalogo_tipo_produto SET deleted_at=now() WHERE id=%s", (tipo.id,)),
        ):
            with pytest.raises(ForeignKeyViolation), env.conn.transaction():
                env.conn.execute(sql, params)
        b = next(cid for cid in env.company_ids if cid != env.company_id)
        env_b = Environment(env.conn, user_id=None, company_id=b, company_ids=[b])
        env_b.apply_db_context()
        assert env.conn.execute("SELECT count(*) FROM estoque_promocao_brinde WHERE uso_id=%s",
                                (u1,)).fetchone()[0] == 0
        for sql, params in (
            ("UPDATE core_produto SET ativo=false WHERE id=%s", (produto,)),
            ("UPDATE core_produto SET company_id=%s WHERE id=%s", (b, produto)),
            ("UPDATE catalogo_tipo_produto SET deleted_at=now() WHERE id=%s", (tipo.id,)),
        ):
            with pytest.raises(ForeignKeyViolation), env.conn.transaction():
                env.conn.execute(sql, params)
        # Nome e preço continuam editáveis, não congelam o cadastro inteiro.
        env.conn.execute("UPDATE core_produto SET nome='Brinde renomeado',preco_base=8 WHERE id=%s", (produto,))
        env.conn.execute("UPDATE catalogo_tipo_produto SET nome='Tipo renomeado' WHERE id=%s", (tipo.id,))
        env.apply_db_context()
        assert env.conn.execute("SELECT quantidade FROM estoque_promocao_brinde WHERE uso_id=%s",
                                (u1,)).fetchone()[0] == 2


def test_reserva_recusa_tipo_sem_estoque_no_banco(make_env):
    with make_env("A") as env:
        ponto, produto, regra, u1, _ = _cenario_fisico(env)
        tipo = env.conn.execute("SELECT id FROM catalogo_tipo_produto WHERE codigo='09' "
                                "AND company_id IS NULL AND conta_estoque_id IS NULL").fetchone()[0]
        env.conn.execute("UPDATE core_produto SET tipo_produto=%s WHERE id=%s", (tipo, produto))
        _mov(env, ponto, produto, 10)
        with pytest.raises(CheckViolation, match="Tipo de produto"), env.conn.transaction():
            _hold(env, ponto, produto, regra, u1)
