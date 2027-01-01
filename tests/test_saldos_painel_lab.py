"""Saldos do painel: direito separado, ACL nativa e empresa ativa."""
from decimal import Decimal as D
from uuid import uuid4

import pytest

from mooduo.orm import AccessError, Environment
from mooduo.orm import operacoes as O


def _criar_titulo(env, tipo, saldo, debito=0, credito=0, *, estado="lancado", estornado=False,
                  empresa_parcela=None, empresa_linha=None):
    mov, parcela = uuid4(), uuid4()
    c = env.company_id
    env.conn.execute(
        "INSERT INTO fin_movimento(id,company_id,tipo,estado,estornado) VALUES(%s,%s,%s,%s,%s)",
        (mov, c, tipo, estado, estornado))
    env.conn.execute(
        """INSERT INTO fin_parcela(id,company_id,movimento_id,numero,vencimento,valor,saldo,situacao)
           VALUES(%s,%s,%s,1,current_date,%s,%s,'aberta')""",
        (parcela, empresa_parcela or c, mov, saldo, saldo))
    if debito or credito:
        env.conn.execute(
            """INSERT INTO fin_movimento_linha(id,company_id,movimento_id,parcela_id,tipo_linha,sequencia,debito,credito)
               VALUES(%s,%s,%s,%s,'contrapartida',10,%s,%s)""",
            (uuid4(), empresa_linha or c, mov, parcela, debito, credito))
    return mov, parcela


def test_painel_saldos_escopo_e_restricoes(make_env, companies, monkeypatch):
    from mooduo.addons.mooduo_fatura.painel_saldos_lab import saldos_painel
    from mooduo.addons.mooduo_fatura.servico import contas_em_aberto
    from mooduo.orm.acesso import Acesso

    a, b = companies["A"], companies["B"]
    with make_env("A", allowed="AB") as env:
        user = env["core.user"].create({"nome": "QA saldos", "login": "lab.saldos." + uuid4().hex[:10],
                                        "company_id": a, "company_ids": [a, b], "nova_senha": "descartavel-qa"})
        uid = user.id
        env.conn.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=%s", (uid,))
        grupo, intermediario = uuid4(), uuid4()
        for gid in (grupo, intermediario):
            env.conn.execute("INSERT INTO acesso_grupo(id,nome,categoria,nivel,ativo) VALUES (%s,%s,'financeiro',10,true)",
                             (gid, "QA saldos " + gid.hex))
        env.conn.execute("INSERT INTO acesso_usuario_grupo(user_id,grupo_id) VALUES(%s,%s)", (uid, grupo))
        modelos = ("fin.movimento", "fin.movimento_linha", "fin.parcela")
        for modelo in modelos:
            env.conn.execute("INSERT INTO acesso_permissao(id,grupo_id,model,perm_read) VALUES(%s,%s,%s,true)",
                             (uuid4(), grupo, modelo))
        antes = contas_em_aberto(env)
        _criar_titulo(env, "lancamento", D("42"), debito=D("42"))
        _criar_titulo(env, "venda", D("17"), credito=D("17"))  # a partida, não o tipo
        _criar_titulo(env, "venda", D("0"))                    # saldo zero preservado
        _criar_titulo(env, "venda", D("999"), estado="rascunho")
        _criar_titulo(env, "venda", D("999"), estornado=True)
        esperado = {k: {c: v[c] for c in ("total", "quantidade")} for k,v in contas_em_aberto(env).items()}
        assert esperado["receber"]["total"] - antes["receber"]["total"] == D("42")
        assert esperado["receber"]["quantidade"] - antes["receber"]["quantidade"] == 2
        assert esperado["pagar"]["total"] - antes["pagar"]["total"] == D("17")
        # A e B são permitidas ao ator, mas somente A é ativa.
        foreign = Environment(env.conn, user_id=None, company_id=b, company_ids=[a,b], node_id=env.node_id)
        foreign.apply_db_context()
        _criar_titulo(foreign, "venda", D("1234"))
        # Parcela A aponta a documento B: nunca entra no saldo.
        _criar_titulo(foreign, "venda", D("2345"), empresa_parcela=a)
        env.apply_db_context()
        # Linha B ligada a documento/título A: não determina lado da parcela A.
        _criar_titulo(env, "venda", D("63"), credito=D("63"), empresa_linha=b)
        esperado["receber"]["total"] += D("63")
        esperado["receber"]["quantidade"] += 1
        legado = contas_em_aberto(env)
        # Reproduz a divergência antiga sem depender de uma consulta real:
        # o título com pai B é incluído e a contrapartida B muda o lado.
        assert legado["receber"]["total"] - esperado["receber"]["total"] == D("2345") - D("63")
        assert legado["pagar"]["total"] - esperado["pagar"]["total"] == D("63")
        monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")

        def actor():
            e = Environment(env.conn, user_id=uid, company_id=a, company_ids=[a,b], node_id=env.node_id)
            e.apply_db_context()
            return e

        def editar(sql, params=()):
            env.apply_db_context()
            env.conn.execute(sql, params)

        try:
            with pytest.raises(AccessError):
                saldos_painel(actor())
            with pytest.raises(AccessError):
                saldos_painel(env)
            direito = O.grupos_saldos_parcial_do_lab(env.conn)["financeiro.ver_saldos"]
            editar("INSERT INTO acesso_usuario_grupo(user_id,grupo_id) VALUES(%s,%s)", (uid, direito))
            assert saldos_painel(actor()) == esperado
            # A saída não contém dados de detalhe.
            assert set(esperado) == {"pagar", "receber"}
            # Grant não autoriza uma ACL de modelo expressamente negada.
            editar("UPDATE acesso_permissao SET perm_read=false WHERE grupo_id=%s AND model='fin.parcela'", (grupo,))
            e = actor()
            with pytest.raises(AccessError):
                saldos_painel(e)
            with e.acesso.sistema(), e.acesso.interno(), pytest.raises(AccessError):
                saldos_painel(e)
            editar("UPDATE acesso_permissao SET perm_read=true WHERE grupo_id=%s AND model='fin.parcela'", (grupo,))
            # Uma regra parcial de linha impede o agregado: não inferir lado
            # usando apenas linhas visíveis nem revelar por erro dependente dos dados.
            regra = uuid4()
            editar("""INSERT INTO acesso_regra(id,nome,model,grupo_id,dominio,perm_read)
                       VALUES(%s,'QA escopo financeiro','fin.movimento_linha',%s,%s,true)""",
                   (regra, grupo, '[["sequencia","=",999]]'))
            with pytest.raises(AccessError):
                saldos_painel(actor())
            # Regra global também bloqueia, inclusive em uma consulta vazia.
            editar("UPDATE acesso_regra SET grupo_id=NULL WHERE id=%s", (regra,))
            with pytest.raises(AccessError):
                saldos_painel(actor())
            editar("DELETE FROM acesso_regra WHERE id=%s", (regra,))
            # Acesso nativo legado herda por vértice inativo. Não aceitar essa
            # autoridade ampliada na nova projeção.
            editar("DELETE FROM acesso_usuario_grupo WHERE user_id=%s AND grupo_id=%s", (uid, grupo))
            editar("INSERT INTO acesso_usuario_grupo(user_id,grupo_id) VALUES(%s,%s)", (uid, intermediario))
            editar("INSERT INTO acesso_grupo_implica(grupo_id,implica_id) VALUES(%s,%s)", (intermediario, grupo))
            editar("UPDATE acesso_grupo SET ativo=false WHERE id=%s", (intermediario,))
            e = actor()
            assert Acesso(e).pode("fin.parcela", "read")  # documenta a herança legada
            with pytest.raises(AccessError):
                saldos_painel(e)
            editar("UPDATE acesso_grupo SET ativo=true WHERE id=%s", (intermediario,))
            assert saldos_painel(actor()) == esperado
            editar("DELETE FROM core_user_company WHERE user_id=%s AND company_id=%s", (uid, a))
            with pytest.raises(AccessError):
                saldos_painel(actor())
            editar("INSERT INTO core_user_company(user_id,company_id) VALUES(%s,%s)", (uid, a))
            editar("UPDATE core_user SET portal=true WHERE id=%s", (uid,))
            with pytest.raises(AccessError):
                saldos_painel(actor())
            editar("UPDATE core_user SET portal=false WHERE id=%s", (uid,))
            assert saldos_painel(actor()) == esperado
            editar("UPDATE core_user SET ativo=false WHERE id=%s", (uid,))
            with pytest.raises(AccessError):
                saldos_painel(actor())
            editar("UPDATE core_user SET ativo=true, is_admin=true WHERE id=%s", (uid,))
            editar("DELETE FROM acesso_usuario_grupo WHERE user_id=%s", (uid,))
            assert saldos_painel(actor()) == esperado
            # Nem administrador real sem membership recebe totais de outra
            # empresa selecionada; o ambiente não é prova de autorização.
            editar("DELETE FROM core_user_company WHERE user_id=%s AND company_id=%s", (uid, a))
            with pytest.raises(AccessError):
                saldos_painel(actor())
        finally:
            env.apply_db_context()
