"""Ensaio integrado, sempre com banco/empresas/atores sintéticos."""
from decimal import Decimal

import pytest
import psycopg

from mooduo.orm import AccessError, Environment, Filter
from mooduo.orm import operacoes as O


def _usuario(env, nome, admin=False):
    return env["core.user"].create({
        "nome": nome, "login": nome, "company_id": env.company_id,
        "company_ids": [env.company_id], "nova_senha": "teste-descartavel-2026", "is_admin": admin,
    })


def _como(env, user):
    outro = Environment(env.conn, user_id=user.id, company_id=env.company_id,
                        company_ids=env.company_ids, node_id=env.node_id, node_tag=env.node_tag)
    outro.apply_db_context()
    return outro


def test_lab_pdv_grupos_explicitos_inativos_heranca_revogacao(make_env, companies, monkeypatch):
    with make_env("A") as env:
        env.conn.execute(
            """INSERT INTO core_company_module (company_id, module, ativo) VALUES (%s, 'mooduo_pos_retail', true)
               ON CONFLICT (company_id, module) DO UPDATE SET ativo=true""", (env.company_id,))
        u = _usuario(env, "liberacao.pdv")
        admin = _usuario(env, "liberacao.admin", admin=True)
        grupo_pai = env["acesso.grupo"].create({"nome": "Perfil teste", "categoria": "lab.acessos"})
        prod = env["core.produto"].create({"sku": "LAB-PERM-1", "nome": "Produto laboratório", "preco_base": 20})
        caixa = env["fin.caixa"].create({"codigo": "LAB-PERM", "nome": "Caixa fictício"})
        venda = env["pos.venda"].create({"caixa_id": caixa.id, "usuario_id": u.id})
        item = env["pos.venda_item"].create({"venda_id": venda.id, "produto_id": prod.id,
                                             "descricao": prod.nome, "quantidade": 3, "preco_unitario": 20})
        monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
        grants = O.grupos_do_lab(env.conn)
        assert set(grants) == {"pdv.retirar_item", "pdv.reduzir_quantidade", "pdv.descartar", "pdv.desconto",
                               "pdv.autorizar_desconto"}
        assert O.grupos_do_lab(env.conn) == grants
        e = _como(env, u)
        assert not O.permitido(e, "pdv.retirar_item") and not O.permitido(e, "pdv.reduzir_quantidade")
        linha = e["pos.venda_item"].browse([item.id])
        with pytest.raises(AccessError, match="reduzir quantidade"):
            linha.write({"quantidade": 2})
        with pytest.raises(AccessError, match="excluir item"):
            linha.unlink()
        assert e["pos.venda_item"].browse([item.id]).quantidade == Decimal("3")
        env.conn.execute("INSERT INTO acesso_usuario_grupo (user_id, grupo_id) VALUES (%s,%s)",
                         (u.id, grupo_pai.id))
        env.conn.execute("INSERT INTO acesso_grupo_implica (grupo_id, implica_id) VALUES (%s,%s)",
                         (grupo_pai.id, grants["pdv.reduzir_quantidade"]))
        assert O.permitido(e, "pdv.reduzir_quantidade")
        linha.write({"quantidade": 2}, motivo="Ajuste solicitado pelo cliente")
        assert e["pos.venda_item"].browse([item.id]).quantidade == Decimal("2")
        log = env.conn.execute(
            """SELECT usuario_id, operacao, quantidade_anterior, quantidade_nova,
                      subtotal_anterior, subtotal_novo, motivo
               FROM pos_auditoria_item WHERE item_id=%s""", (item.id,)
        ).fetchall()
        assert log == [(u.id, "pdv.reduzir_quantidade", Decimal("3"), Decimal("2"),
                        Decimal("60"), Decimal("40"), "Ajuste solicitado pelo cliente")]
        # Uma tentativa inválida de registrar o motivo não deixa a mutação sobreviver.
        with pytest.raises(ValueError, match="motivo"):
            linha.write({"quantidade": 1}, motivo="x")
        assert e["pos.venda_item"].browse([item.id]).quantidade == Decimal("2")
        with env.conn.transaction(force_rollback=True):
            linha.write({"quantidade": 1})
            assert env.conn.execute("SELECT count(*) FROM pos_auditoria_item WHERE item_id=%s",
                                    (item.id,)).fetchone()[0] == 2
        assert e["pos.venda_item"].browse([item.id]).quantidade == Decimal("2")
        assert env.conn.execute("SELECT count(*) FROM pos_auditoria_item WHERE item_id=%s",
                                (item.id,)).fetchone()[0] == 1
        # O objeto pode estar desatualizado: o guard deve comparar o valor persistido.
        desatualizado = e["pos.venda_item"].browse([item.id])
        linha.write({"quantidade": 4})
        env.conn.execute("UPDATE acesso_grupo SET ativo=false WHERE id=%s", (grupo_pai.id,))
        assert not O.permitido(e, "pdv.reduzir_quantidade")
        with pytest.raises(AccessError):
            linha.write({"quantidade": 1})
        with pytest.raises(AccessError, match="reduzir quantidade"):
            desatualizado.write({"quantidade": 3})
        assert e["pos.venda_item"].browse([item.id]).quantidade == Decimal("4")
        env.conn.execute("INSERT INTO acesso_usuario_grupo (user_id, grupo_id) VALUES (%s,%s)",
                         (u.id, grants["pdv.retirar_item"]))
        assert O.permitido(e, "pdv.retirar_item")
        assert not O.permitido(e, "catalogo.ver_custo")  # ainda não integrado
        env.conn.execute("UPDATE core_company_module SET ativo=false WHERE company_id=%s AND module='mooduo_pos_retail'",
                         (env.company_id,))
        assert not O.permitido(e, "pdv.retirar_item")
        assert not O.permitido(_como(env, admin), "pdv.retirar_item")
        env.conn.execute("UPDATE core_company_module SET ativo=true WHERE company_id=%s AND module='mooduo_pos_retail'",
                         (env.company_id,))
        assert O.permitido(_como(env, admin), "pdv.retirar_item")
        e.apply_db_context()
        from mooduo.addons.mooduo_pos_retail import servico
        servico.tirar_item(e, item.id, motivo="Cliente retirou o item")
        assert not e["pos.venda_item"].browse([item.id])
        log = env.conn.execute(
            """SELECT usuario_id, operacao, quantidade_anterior, quantidade_nova,
                      subtotal_anterior, subtotal_novo, motivo
               FROM pos_auditoria_item WHERE item_id=%s ORDER BY criado_em""", (item.id,)
        ).fetchall()
        assert len(log) == 2
        assert log[1] == (u.id, "pdv.retirar_item", Decimal("4"), Decimal("0"),
                          Decimal("80"), Decimal("0"), "Cliente retirou o item")
        with pytest.raises(psycopg.errors.RaiseException, match="somente para inclusão"):
            with env.conn.transaction():
                env.conn.execute("UPDATE pos_auditoria_item SET motivo='alterado' WHERE item_id=%s", (item.id,))
        with pytest.raises(psycopg.errors.RaiseException, match="somente para inclusão"):
            with env.conn.transaction():
                env.conn.execute("DELETE FROM pos_auditoria_item WHERE item_id=%s", (item.id,))
        with pytest.raises((psycopg.errors.RaiseException, psycopg.errors.InsufficientPrivilege)):
            with env.conn.transaction():
                env.conn.execute("TRUNCATE pos_auditoria_item")
        outra = Environment(env.conn, user_id=u.id, company_id=companies["B"],
                            company_ids=[companies["B"]])
        outra.apply_db_context()
        assert env.conn.execute("SELECT count(*) FROM pos_auditoria_item WHERE item_id=%s",
                                (item.id,)).fetchone()[0] == 0
        e.apply_db_context()


def test_lab_nao_habilita_banco_normal(monkeypatch):
    class ConexaoFicticia:
        def execute(self, _sql):
            return self

        def fetchone(self):
            return ("mooduo",)

    monkeypatch.delenv("MOODUO_ACESSO_OPERACIONAL_LAB", raising=False)
    assert not O.modo_lab(ConexaoFicticia())
    monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
    with pytest.raises(AccessError, match="banco de teste"):
        O.modo_lab(ConexaoFicticia())


def test_lab_descarte_preserva_itens_exige_grupo_e_exclui_vazio(make_env, monkeypatch):
    from mooduo.addons.mooduo_pos_retail import servico

    with make_env("A") as env:
        env.conn.execute(
            """INSERT INTO core_company_module (company_id, module, ativo) VALUES (%s, 'mooduo_pos_retail', true)
               ON CONFLICT (company_id, module) DO UPDATE SET ativo=true""", (env.company_id,))
        u = _usuario(env, "lab.descartar")
        prod = env["core.produto"].create({"sku": "LAB-DESC", "nome": "Item fictício", "preco_base": 20})
        caixa = env["fin.caixa"].create({"codigo": "LAB-DESC", "nome": "Caixa fictício"})
        venda = env["pos.venda"].create({"caixa_id": caixa.id, "usuario_id": u.id})
        item = env["pos.venda_item"].create({"venda_id": venda.id, "produto_id": prod.id,
                                             "descricao": prod.nome, "quantidade": 2, "preco_unitario": 20})
        monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
        grants = O.grupos_do_lab(env.conn)
        e = _como(env, u)
        with pytest.raises(AccessError, match="descartar venda"):
            servico.descartar(e, venda.id)
        with pytest.raises(AccessError, match="descartar venda"):
            e["pos.venda"].browse([venda.id]).write({"estado": "descartada"})
        assert e["pos.venda"].browse([venda.id]).estado == "rascunho"
        # Vazio automático ao retomar não exige a permissão de descartar produtos.
        e["pos.venda"].browse([venda.id]).write({"estado": "suspensa"})
        vazio = e["pos.venda"].create({"caixa_id": caixa.id, "usuario_id": u.id})
        servico.retomar(e, venda.id)
        assert e["pos.venda"].browse([vazio.id]).estado == "descartada"
        assert e["pos.venda"].browse([venda.id]).estado == "rascunho"
        assert env.conn.execute("SELECT count(*) FROM pos_auditoria_descarte WHERE venda_id=%s",
                                (vazio.id,)).fetchone()[0] == 0
        env.conn.execute("INSERT INTO acesso_usuario_grupo (user_id, grupo_id) VALUES (%s,%s)",
                         (u.id, grants["pdv.descartar"]))
        with pytest.raises(ValueError, match="Suspenda ou descarte"):
            e["pos.venda"].browse([venda.id]).write({"estado": "descartada"}, somente_vazia=True)
        with pytest.raises(ValueError, match="motivo"):
            servico.descartar(e, venda.id, motivo="x")
        assert e["pos.venda"].browse([venda.id]).estado == "rascunho"
        servico.descartar(e, venda.id, motivo="Cliente desistiu")
        assert e["pos.venda"].browse([venda.id]).estado == "descartada"
        assert e["pos.venda_item"].browse([item.id]).quantidade == Decimal("2")
        assert env.conn.execute(
            """SELECT usuario_id, estado_anterior, linhas, subtotal_itens, motivo FROM pos_auditoria_descarte
               WHERE venda_id=%s""", (venda.id,)
        ).fetchone() == (u.id, "rascunho", 1, Decimal("40"), "Cliente desistiu")
        assert not e["pos.pagamento"].search_count(Filter.eq(
            "venda_id", venda.id))
        with pytest.raises(ValueError, match="reaberta"):
            e["pos.venda"].browse([venda.id]).write({"estado": "rascunho"})
        with pytest.raises(ValueError, match="em andamento"):
            e["pos.venda_item"].create({"venda_id": venda.id, "produto_id": prod.id, "descricao": prod.nome,
                                        "quantidade": 1, "preco_unitario": 20})


def test_lab_releitura_concorrente_em_duas_conexoes(make_env, monkeypatch):
    """A segunda conexão lê 3 antes do commit de 5; tentar 4 deve ser redução."""
    import threading
    from uuid import uuid4

    from mooduo import db
    from mooduo.config import settings

    tag = uuid4().hex[:10]
    with make_env("A", rollback=False) as env:
        u = _usuario(env, "lab.conc." + tag)
        prod = env["core.produto"].create({"sku": "LAB-C-" + tag, "nome": "Item concorrente", "preco_base": 20})
        caixa = env["fin.caixa"].create({"codigo": "LAB-C-" + tag, "nome": "Caixa fictício"})
        venda = env["pos.venda"].create({"caixa_id": caixa.id, "usuario_id": u.id})
        item = env["pos.venda_item"].create({"venda_id": venda.id, "produto_id": prod.id,
                                             "descricao": prod.nome, "quantidade": 3, "preco_unitario": 20})
        uid, iid, cid = u.id, item.id, env.company_id
    monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
    leu = threading.Event()
    prosseguir = threading.Event()
    resultado = []

    def worker():
        c = db.connect(settings)
        try:
            with c.transaction():
                e = Environment(c, user_id=uid, company_id=cid, company_ids=[cid])
                e.apply_db_context()
                c.execute("SET LOCAL lock_timeout='10s'")
                antigo = e["pos.venda_item"].browse([iid])
                assert antigo.quantidade == Decimal("3")
                leu.set()
                assert prosseguir.wait(10)
                try:
                    antigo.write({"quantidade": 4})
                except AccessError as exc:
                    resultado.append(exc)
                else:
                    resultado.append("aceitou")
        except Exception as exc:
            resultado.append(exc)
        finally:
            c.close()

    thread = threading.Thread(target=worker, daemon=True)
    thread.start()
    try:
        assert leu.wait(10), resultado
        with make_env("A", rollback=False) as env:
            e = _como(env, env["core.user"].browse([uid]))
            e["pos.venda_item"].browse([iid]).write({"quantidade": 5})
            prosseguir.set()
        thread.join(15)
        assert not thread.is_alive()
        assert len(resultado) == 1 and isinstance(resultado[0], AccessError), resultado
        assert "reduzir quantidade" in str(resultado[0])
        with make_env("A") as env:
            assert env["pos.venda_item"].browse([iid]).quantidade == Decimal("5")
            assert env.conn.execute("SELECT count(*) FROM pos_auditoria_item WHERE item_id=%s",
                                    (iid,)).fetchone()[0] == 0
    finally:
        prosseguir.set()
        thread.join(15)
        monkeypatch.delenv("MOODUO_ACESSO_OPERACIONAL_LAB")
        with make_env("A", rollback=False) as env:
            env["pos.venda"].browse([venda.id]).write({"estado": "descartada"})
            env["fin.caixa"].browse([caixa.id]).write({"ativo": False})
            env["core.user"].browse([uid]).write({"ativo": False})
            env["core.produto"].browse([prod.id]).archive()


def test_lab_disputa_inclusao_descarte_e_estado_terminal(make_env, monkeypatch):
    """Dois clientes PG disputam o mesmo pai; lock_timeout prova contenção real.

    O estado paga é uma fixture de transição, não uma finalização financeira.
    Nenhuma cobrança, emissão fiscal ou movimentação é feita.
    """
    from uuid import uuid4

    from mooduo import db
    from mooduo.addons.mooduo_pos_retail import servico
    from mooduo.config import settings

    tag = uuid4().hex[:10]
    with make_env("A", rollback=False) as env:
        u = _usuario(env, "lab.disputa." + tag)
        prod = env["core.produto"].create({"sku": "LAB-D-" + tag, "nome": "Produto fictício", "preco_base": 20})
        # Um rascunho por terminal é uma restrição nativa do PDV.
        caixas = [env["fin.caixa"].create({"codigo": f"LAB-D-{tag}-{n}", "nome": "Caixa fictício"})
                  for n in range(3)]
        vendas = [env["pos.venda"].create({"caixa_id": caixa.id, "usuario_id": u.id}) for caixa in caixas]
        uid, pid, cid = u.id, prod.id, env.company_id
        a, b, c = [v.id for v in vendas]
        # O CHECK de venda paga exige sessão e timestamp; a fixture não abre
        # caixa pelo serviço, não gera movimento nem recebe pagamento.
        sessao = env["fin.sessao_caixa"].create({"caixa_id": caixas[2].id, "fundo_troco": 0,
                                                "aberta_por": uid})
        sid = sessao.id
        item = env["pos.venda_item"].create({"venda_id": c, "produto_id": pid,
                                             "descricao": prod.nome, "quantidade": 2, "preco_unitario": 20})
        iid = item.id
    monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
    segunda = db.connect(settings)
    try:
        def contexto_segunda():
            e = Environment(segunda, user_id=uid, company_id=cid, company_ids=[cid])
            e.apply_db_context()
            segunda.execute("SET LOCAL lock_timeout='500ms'")
            return e

        def incluir(e, vid):
            return e["pos.venda_item"].create({"venda_id": vid, "produto_id": pid,
                                                "descricao": "Produto fictício", "quantidade": 1,
                                                "preco_unitario": 20})

        # A inclusão ganha: a segunda conexão não pode ler "vazia" e descartar.
        with make_env("A", rollback=False) as env:
            e = _como(env, env["core.user"].browse([uid]))
            incluir(e, a)
            with pytest.raises(psycopg.errors.LockNotAvailable), segunda.transaction():
                s = contexto_segunda()
                s["pos.venda"].browse([a]).write({"estado": "descartada"}, somente_vazia=True)
        with segunda.transaction():
            s = contexto_segunda()
            with pytest.raises(ValueError, match="Suspenda ou descarte"):
                s["pos.venda"].browse([a]).write({"estado": "descartada"}, somente_vazia=True)
            assert s["pos.venda"].browse([a]).estado == "rascunho"
            assert s["pos.venda_item"].search_count(Filter.eq("venda_id", a)) == 1

        # O descarte vazio ganha: nenhuma inclusão tardia pode reabrir a venda.
        with make_env("A", rollback=False) as env:
            e = _como(env, env["core.user"].browse([uid]))
            e["pos.venda"].browse([b]).write({"estado": "descartada"}, somente_vazia=True)
            with pytest.raises(psycopg.errors.LockNotAvailable), segunda.transaction():
                incluir(contexto_segunda(), b)
        with segunda.transaction():
            s = contexto_segunda()
            with pytest.raises(ValueError, match="em andamento"):
                incluir(s, b)
            with pytest.raises(ValueError, match="em andamento"):
                servico.finalizar(s, b, [])
            assert not s["pos.venda_item"].search_count(Filter.eq("venda_id", b))

        # Estado terminal sintético, sem executar pagamentos ou efeitos fiscais.
        with make_env("A", rollback=False) as env:
            e = _como(env, env["core.user"].browse([uid]))
            e["pos.venda"].browse([c]).write({"estado": "paga", "sessao_id": sid,
                                              "total_bruto": 40, "total_liquido": 40})
            with pytest.raises(psycopg.errors.LockNotAvailable), segunda.transaction():
                contexto_segunda()["pos.venda_item"].browse([iid]).write({"quantidade": 3})
        with segunda.transaction():
            s = contexto_segunda()
            with pytest.raises(AccessError, match="em andamento"):
                s["pos.venda_item"].browse([iid]).write({"quantidade": 3})
            with pytest.raises(AccessError, match="em andamento"):
                s["pos.venda_item"].browse([iid]).unlink()
            with pytest.raises(ValueError, match="em andamento"):
                servico.finalizar(s, c, [])
            assert s["pos.venda_item"].browse([iid]).quantidade == Decimal("2")
            with pytest.raises(ValueError, match="reaberta"):
                s["pos.venda"].browse([c]).write({"estado": "rascunho"})
            with pytest.raises(ValueError, match="reaberta"):
                s["pos.venda"].browse([c]).write({"estado": "suspensa"})
            encerrada = s["pos.venda"].browse([c])
            assert encerrada.estado == "paga" and encerrada.sessao_id == sid and encerrada.paga_em
            assert not s["fin.movimento_caixa"].search_count(Filter.eq("sessao_id", sid))
            for vid in (a, b, c):
                assert not s["pos.pagamento"].search_count(Filter.eq("venda_id", vid))
            assert segunda.execute("SELECT count(*) FROM pos_auditoria_item WHERE item_id=%s",
                                   (iid,)).fetchone()[0] == 0
    finally:
        segunda.close()
        monkeypatch.delenv("MOODUO_ACESSO_OPERACIONAL_LAB")
        with make_env("A", rollback=False) as env:
            # Todos os registros são sintéticos e ficam inativos ao fim do ensaio.
            for vid in (a, b, c):
                registro = env["pos.venda"].browse([vid])
                if registro.estado == "paga":
                    # Respeita a imutabilidade nativa até na limpeza do
                    # estado sintético; não invoca cancelamento financeiro.
                    registro.write({"estado": "cancelada", "justificativa": "Limpeza do ensaio sintético"})
                elif registro.estado in ("rascunho", "suspensa"):
                    registro.write({"estado": "descartada"})
            env["fin.sessao_caixa"].browse([sid]).write({"estado": "fechada"})
            for caixa in caixas:
                env["fin.caixa"].browse([caixa.id]).write({"ativo": False})
            env["core.user"].browse([uid]).write({"ativo": False})
            env["core.produto"].browse([pid]).archive()


def test_lab_desconto_manual_orm_servico_limites_e_historico(make_env, companies, monkeypatch):
    from mooduo.addons.mooduo_pos_retail import servico
    from mooduo.addons.mooduo_settings.models import set_values

    with make_env("A") as env:
        env.conn.execute(
            """INSERT INTO core_company_module (company_id, module, ativo) VALUES (%s, 'mooduo_pos_retail', true)
               ON CONFLICT (company_id, module) DO UPDATE SET ativo=true""", (env.company_id,))
        set_values(env, {"pdv.limite_desconto": 10})
        u = _usuario(env, "lab.desconto")
        u.write({"desconto_maximo_percentual": 15})
        prod = env["core.produto"].create({"sku": "LAB-DESCONTO", "nome": "Item fictício", "preco_base": 50})
        caixa = env["fin.caixa"].create({"codigo": "LAB-DESCONTO", "nome": "Caixa fictício"})
        venda = env["pos.venda"].create({"caixa_id": caixa.id, "usuario_id": u.id})
        item_vals = {"venda_id": venda.id, "produto_id": prod.id,
                     "descricao": prod.nome, "quantidade": 2, "preco_unitario": 50}
        item = env["pos.venda_item"].create(item_vals)
        outro_item = env["pos.venda_item"].create(item_vals)
        monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
        grants = O.grupos_do_lab(env.conn)
        e = _como(env, u)
        iv = e["pos.venda_item"]
        vv = e["pos.venda"]
        pct5 = {"desconto_tipo": "percentual", "desconto_percentual": 5}
        with pytest.raises(AccessError, match="desconto manual"):
            iv.browse([item.id]).write(pct5)
        with pytest.raises(AccessError, match="desconto manual"):
            servico.desconto_venda(e, venda.id, "percentual", 5)
        with pytest.raises(AccessError, match="desconto manual"):
            iv.create({**item_vals, **pct5})
        with pytest.raises(AccessError, match="desconto manual"):
            vv.browse([venda.id]).write({"item_ids": [("update", str(item.id), pct5)]})
        assert iv.browse([item.id]).desconto == 0
        assert vv.browse([venda.id]).desconto_tipo == "nenhum"
        assert env.conn.execute("SELECT count(*) FROM pos_venda_item WHERE venda_id=%s", (venda.id,)).fetchone()[0] == 2
        assert env.conn.execute("SELECT count(*) FROM pos_auditoria_desconto WHERE venda_id=%s",
                                (venda.id,)).fetchone()[0] == 0
        env.conn.execute("INSERT INTO acesso_usuario_grupo (user_id, grupo_id) VALUES (%s,%s)",
                         (u.id, grants["pdv.desconto"]))
        linha = iv.browse([item.id])
        linha.write(pct5, motivo="Desconto combinado")
        assert iv.browse([item.id]).desconto == Decimal("5")
        row = env.conn.execute(
            "SELECT usuario_id, antes, depois, motivo FROM pos_auditoria_desconto WHERE venda_id=%s",
            (venda.id,),
        ).fetchone()
        assert row[0] == u.id and row[3] == "Desconto combinado"
        assert Decimal(row[1]["desconto_total"]) == 0 and Decimal(row[2]["desconto_total"]) == 5
        # 5% na linha + 11% no cupom = 15,45%: teto individual prevalece.
        with pytest.raises(ValueError, match="seu limite"):
            vv.browse([venda.id]).write({"desconto_tipo": "percentual", "desconto_percentual": 11})
        # O componente 12% ainda está abaixo de 15% individual, mas acima do teto da empresa.
        with pytest.raises(ValueError, match="autorização"):
            iv.browse([outro_item.id]).write({"desconto_tipo": "percentual", "desconto_percentual": 12})
        with pytest.raises(ValueError, match="motivo"):
            linha.write({"desconto_percentual": 6}, motivo="x")
        assert iv.browse([item.id]).desconto == 5
        with env.conn.transaction(force_rollback=True):
            servico.desconto_venda(e, venda.id, "percentual", 5)
            assert vv.browse([venda.id]).desconto_percentual == 5
        assert vv.browse([venda.id]).desconto_percentual == 0
        assert env.conn.execute("SELECT count(*) FROM pos_auditoria_desconto WHERE venda_id=%s",
                                (venda.id,)).fetchone()[0] == 1
        # Fixo no total: retirar linha aumenta percentual, mesmo sem editar o desconto.
        linha.write({"desconto_tipo": "nenhum", "desconto_percentual": 0})
        servico.desconto_venda(e, venda.id, "valor", valor=10)
        env.conn.execute("INSERT INTO acesso_usuario_grupo (user_id, grupo_id) VALUES (%s,%s)",
                         (u.id, grants["pdv.retirar_item"]))
        env.conn.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=%s AND grupo_id=%s",
                         (u.id, grants["pdv.desconto"]))
        with pytest.raises(AccessError, match="desconto manual"):
            iv.browse([outro_item.id]).unlink()
        assert iv.browse([outro_item.id])
        env.conn.execute("INSERT INTO acesso_usuario_grupo (user_id, grupo_id) VALUES (%s,%s)",
                         (u.id, grants["pdv.desconto"]))
        iv.browse([outro_item.id]).unlink()
        assert not iv.browse([outro_item.id])
        assert env.conn.execute("SELECT count(*) FROM pos_auditoria_desconto WHERE venda_id=%s",
                                (venda.id,)).fetchone()[0] == 3
        with pytest.raises(psycopg.errors.RaiseException, match="somente para inclusão"):
            with env.conn.transaction():
                env.conn.execute("UPDATE pos_auditoria_desconto SET motivo='x' WHERE venda_id=%s", (venda.id,))
        outra = Environment(env.conn, user_id=u.id, company_id=companies["B"], company_ids=[companies["B"]])
        outra.apply_db_context()
        assert not O.permitido(outra, "pdv.desconto")
        assert env.conn.execute("SELECT count(*) FROM pos_auditoria_desconto WHERE venda_id=%s",
                                (venda.id,)).fetchone()[0] == 0
        e.apply_db_context()


def test_lab_desconto_autorizador_nativo_nao_substitui_direito_nem_teto_pessoal(make_env, monkeypatch):
    from mooduo.addons.mooduo_pos_retail import servico
    from mooduo.addons.mooduo_settings.models import set_values

    with make_env("A") as env:
        env.conn.execute(
            """INSERT INTO core_company_module (company_id, module, ativo) VALUES (%s, 'mooduo_pos_retail', true)
               ON CONFLICT (company_id, module) DO UPDATE SET ativo=true""", (env.company_id,))
        set_values(env, {"pdv.limite_desconto": 10})
        u = _usuario(env, "lab.autorizador.desconto")
        u.write({"desconto_maximo_percentual": 15})
        g = env["acesso.grupo"].create({"nome": "Autorização teste", "categoria": "lab.desconto"})
        env["pos.regra_grupo"].create({"grupo_id": g.id, "pode_autorizar_desconto": True})
        env.conn.execute("INSERT INTO acesso_usuario_grupo (user_id, grupo_id) VALUES (%s,%s)", (u.id, g.id))
        prod = env["core.produto"].create({"sku": "LAB-AUT-DESC", "nome": "Item fictício", "preco_base": 100})
        caixa = env["fin.caixa"].create({"codigo": "LAB-AUT-DESC", "nome": "Caixa fictício"})
        venda = env["pos.venda"].create({"caixa_id": caixa.id, "usuario_id": u.id})
        item = env["pos.venda_item"].create({"venda_id": venda.id, "produto_id": prod.id,
                                             "descricao": prod.nome, "quantidade": 1, "preco_unitario": 100})
        monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
        grants = O.grupos_do_lab(env.conn)
        e = _como(env, u)
        linha = e["pos.venda_item"].browse([item.id])
        pct12 = {"desconto_tipo": "percentual", "desconto_percentual": 12}
        # A liberação de supervisor sozinha não concede desconto.
        env.conn.execute("INSERT INTO acesso_usuario_grupo (user_id, grupo_id) VALUES (%s,%s)",
                         (u.id, grants["pdv.autorizar_desconto"]))
        with pytest.raises(AccessError, match="desconto manual"):
            linha.write(pct12)
        env.conn.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=%s AND grupo_id=%s",
                         (u.id, grants["pdv.autorizar_desconto"]))
        env.conn.execute("INSERT INTO acesso_usuario_grupo (user_id, grupo_id) VALUES (%s,%s)",
                         (u.id, grants["pdv.desconto"]))
        # A regra nativa antiga sozinha não passa pela nova liberação.
        with pytest.raises(ValueError, match="autorização"):
            linha.write(pct12)
        with pytest.raises(ValueError, match="autorização"):
            servico.desconto_item(e, item.id, "percentual", 12)
        assert e["pos.venda_item"].browse([item.id]).desconto == 0
        env.conn.execute("INSERT INTO acesso_usuario_grupo (user_id, grupo_id) VALUES (%s,%s)",
                         (u.id, grants["pdv.autorizar_desconto"]))
        with env.conn.transaction(force_rollback=True):
            servico.desconto_item(e, item.id, "percentual", 12)
            assert e["pos.venda_item"].browse([item.id]).desconto == 12
        assert e["pos.venda_item"].browse([item.id]).desconto == 0
        assert env.conn.execute("SELECT count(*) FROM pos_auditoria_desconto WHERE venda_id=%s",
                                (venda.id,)).fetchone()[0] == 0
        servico.desconto_item(e, item.id, "percentual", 12)
        assert e["pos.venda_item"].browse([item.id]).desconto == 12
        with pytest.raises(ValueError, match="seu limite"):
            linha.write({"desconto_percentual": 16})
        env.conn.execute("UPDATE acesso_grupo SET ativo=false WHERE id=%s", (g.id,))
        with pytest.raises(ValueError, match="autorização"):
            linha.write({"desconto_percentual": 13})
        env.conn.execute("UPDATE acesso_grupo SET ativo=true WHERE id=%s", (g.id,))
        env.conn.execute("UPDATE acesso_grupo SET ativo=false WHERE id=%s", (grants["pdv.autorizar_desconto"],))
        with pytest.raises(ValueError, match="autorização"):
            linha.write({"desconto_percentual": 13})
        # Revogar autorizador não remove desconto histórico nem impede sua redução.
        linha.write({"desconto_percentual": 8})
        assert e["pos.venda_item"].browse([item.id]).desconto == 8
        assert env.conn.execute("SELECT usuario_id FROM pos_auditoria_desconto WHERE venda_id=%s",
                                (venda.id,)).fetchall() == [(u.id,)]


def test_lab_desconto_disputa_rele_snapshot_persistido(make_env, monkeypatch):
    """Reduzir um desconto não libera uma nova concessão por outro operador."""
    from uuid import uuid4

    from mooduo import db
    from mooduo.config import settings

    tag = uuid4().hex[:10]
    with make_env("A", rollback=False) as env:
        caixa_user = _usuario(env, "lab.desc.caixa." + tag)
        admin = _usuario(env, "lab.desc.admin." + tag, admin=True)
        produto = env["core.produto"].create({"sku": "LAB-DC-" + tag, "nome": "Produto fictício",
                                             "preco_base": 100})
        caixa = env["fin.caixa"].create({"codigo": "LAB-DC-" + tag, "nome": "Caixa fictício"})
        venda = env["pos.venda"].create({"caixa_id": caixa.id, "usuario_id": caixa_user.id})
        item = env["pos.venda_item"].create({"venda_id": venda.id, "produto_id": produto.id,
                                            "descricao": produto.nome, "quantidade": 1, "preco_unitario": 100,
                                            "desconto_tipo": "percentual", "desconto_percentual": 8})
        uid, aid, cid = caixa_user.id, admin.id, env.company_id
        vid, iid, caixa_id, pid = venda.id, item.id, caixa.id, produto.id
    monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
    segunda = db.connect(settings)
    try:
        def operador():
            e = Environment(segunda, user_id=uid, company_id=cid, company_ids=[cid])
            e.apply_db_context()
            segunda.execute("SET LOCAL lock_timeout='500ms'")
            return e

        with segunda.transaction():
            stale = operador()["pos.venda_item"].browse([iid])
            assert stale.desconto == 8
        with make_env("A", rollback=False) as env:
            e = _como(env, env["core.user"].browse([aid]))
            e["pos.venda_item"].browse([iid]).write({"desconto_percentual": 5})
            # A segunda conexão não pode decidir a partir de 8 enquanto
            # a primeira altera 8 -> 5 e mantém a trava do cupom.
            with pytest.raises(psycopg.errors.LockNotAvailable), segunda.transaction():
                operador()
                stale.write({"desconto_percentual": 7})
        with segunda.transaction():
            e = operador()
            with pytest.raises(AccessError, match="desconto manual"):
                stale.write({"desconto_percentual": 7})
            assert e["pos.venda_item"].browse([iid]).desconto == 5
            assert segunda.execute("SELECT count(*) FROM pos_auditoria_desconto WHERE venda_id=%s",
                                   (vid,)).fetchone()[0] == 0
            assert not e["pos.pagamento"].search_count(Filter.eq("venda_id", vid))
    finally:
        segunda.close()
        monkeypatch.delenv("MOODUO_ACESSO_OPERACIONAL_LAB")
        with make_env("A", rollback=False) as env:
            env["pos.venda"].browse([vid]).write({"estado": "descartada"})
            env["fin.caixa"].browse([caixa_id]).write({"ativo": False})
            env["core.user"].browse([uid, aid]).write({"ativo": False})
            env["core.produto"].browse([pid]).archive()
