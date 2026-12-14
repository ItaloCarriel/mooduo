"""Locação, fase 1 (mooduo_locacao): reserva por período (com a trava do banco), cópia das cláusulas ao assinar, medidor
que não volta, retirada e devolução no estoque, módulo oculto quando desligado e acesso ao cliente.

Os testes de serviço rodam no make_env (transação desfeita no fim). O teste de módulo liga e desliga o app de verdade
(core_company_module), como o de Entregas, e desfaz no fim."""

from __future__ import annotations

import contextlib
import datetime as dt
from decimal import Decimal as D

import psycopg
import pytest
from fastapi.testclient import TestClient

from mooduo.addons.mooduo_core import segmentos as SEG
from mooduo.addons.mooduo_estoque import servico as E
from mooduo.addons.mooduo_locacao import servico as LS
from mooduo.orm import AccessError, Environment, Filter
from mooduo import db
from mooduo.seed import ADMIN_PASSWORD  # senha descartável dos testes (tests/conftest.py)

MODULO = "mooduo_locacao"
INI, FIM = dt.date(2027, 1, 10), dt.date(2027, 1, 20)


# --------------------------------------------------------------------------- fábricas
def _produto(env, sku):
    return env["core.produto"].create({"sku": sku, "nome": f"Produto {sku}", "preco_base": D("100")})


def _bem(env, produto, ident, tipo="impressora"):
    return env["loc.bem"].create({"produto_id": produto.id, "tipo": tipo, "identificacao": ident})


def _cliente(env, nome):
    return env["core.parceiro"].create({"nome": nome, "tipo_pessoa": "fisica"})


def _modelo(env):
    """Um modelo com uma seção e uma cláusula que usa todas as variáveis. Devolve (modelo, cláusula)."""
    cl = env["loc.clausula"].create({"titulo": "Objeto",
                                     "texto": "{cliente} recebe {bem} de {inicio} a {fim}. Contrato {numero}."})
    s = env["loc.secao"].create({"nome": "Objeto"})
    env["loc.secao_clausula"].create({"secao_id": s.id, "clausula_id": cl.id, "ordem": 1})
    m = env["loc.modelo"].create({"nome": "Locação de impressora"})
    env["loc.modelo_secao"].create({"modelo_id": m.id, "secao_id": s.id, "ordem": 1})
    return m, cl


def _contrato(env, cliente, modelo, bens, inicio=INI, fim=FIM):
    """Contrato com os bens na mesma chamada, como a tela manda: a linha de bem só traz o bem, sem datas."""
    return env["loc.contrato"].create({"cliente_id": cliente.id, "modelo_id": modelo.id, "inicio": inicio, "fim": fim,
                                       "item_ids": [{"bem_id": bem.id} for bem in bens]})


def _itens(env, contrato):
    return list(env["loc.contrato_item"].search(Filter.eq("contrato_id", contrato.id), order="id"))


def _estoque(env, produto, qtd="1"):
    E.lancar(env, produto_id=produto.id, tipo="entrada", quantidade_=D(qtd), motivo="compra")


def _usuario(env, login):
    return env["core.user"].create({"login": login, "nome": login.title(), "company_ids": [env.company_id],
                                    "company_id": env.company_id, "is_admin": False, "nova_senha": "senha123"})


def _grupo(env, nome):
    return env["acesso.grupo"].create({"nome": nome, "categoria": "locacao_teste"})


def _perm(env, grupo, modelo, r=0, w=0, c=0, u=0):
    return env["acesso.permissao"].create({"grupo_id": grupo.id, "model": modelo, "perm_read": bool(r), "perm_write": bool(w),
                                           "perm_create": bool(c), "perm_unlink": bool(u)})


def _como(env, usuario):
    node_id, tag = db.node_identity(env.conn)
    e = Environment(env.conn, user_id=usuario.id, company_id=env.company_id, company_ids=list(env.company_ids),
                    node_id=node_id, node_tag=tag)
    e.apply_db_context()
    return e


# --------------------------------------------------------------------------- reserva
def test_reserva_dupla_e_recusada_e_periodo_livre_passa(make_env):
    with make_env("A") as env:
        m, _ = _modelo(env)
        bem = _bem(env, _produto(env, "LOC-RES-1"), "BRN-RES-1")
        c1 = _contrato(env, _cliente(env, "Ana Reserva"), m, [bem])
        c2 = _contrato(env, _cliente(env, "Bia Reserva"), m, [bem], inicio=dt.date(2027, 1, 15), fim=dt.date(2027, 1, 25))
        LS.assinar(env, c1)
        with pytest.raises(LS.LocacaoErro, match="já está reservado no contrato LOC-"):
            LS.assinar(env, c2)
        assert env["loc.contrato"].browse([c2.id]).estado == "rascunho"      # nada foi gravado no segundo contrato

        c3 = _contrato(env, _cliente(env, "Caio Reserva"), m, [bem], inicio=dt.date(2027, 2, 1), fim=dt.date(2027, 2, 5))
        LS.assinar(env, c3)                                                  # período sem sobreposição: passa
        assert env["loc.contrato"].browse([c3.id]).estado == "assinado"


def test_trava_do_banco_recusa_reserva_mesmo_fora_do_servico(make_env):
    """A trava fica no banco: um UPDATE direto que tentasse reservar o mesmo bem nas mesmas datas é recusado."""
    with make_env("A") as env:
        m, _ = _modelo(env)
        bem = _bem(env, _produto(env, "LOC-RES-2"), "BRN-RES-2")
        LS.assinar(env, _contrato(env, _cliente(env, "Dani Trava"), m, [bem]))
        c2 = _contrato(env, _cliente(env, "Eva Trava"), m, [bem])
        item2 = list(env["loc.contrato_item"].search(Filter.eq("contrato_id", c2.id)))[0]
        with pytest.raises(psycopg.errors.CheckViolation, match="já reservado"):
            with env.conn.transaction():                                     # savepoint: o erro desfaz só este UPDATE
                env.conn.execute("UPDATE loc_contrato_item SET travado = true WHERE id = %s", (item2.id,))


def test_disponibilidade_mostra_reserva_e_cancelar_libera(make_env):
    with make_env("A") as env:
        m, _ = _modelo(env)
        bem = _bem(env, _produto(env, "LOC-DISP-1"), "BRN-DISP-1")
        c = _contrato(env, _cliente(env, "Fabi Disp"), m, [bem])
        LS.assinar(env, c)
        linha = [x for x in LS.disponibilidade(env, dt.date(2027, 1, 12), dt.date(2027, 1, 14)) if x["id"] == bem.id][0]
        assert not linha["livre"] and linha["situacao"].startswith("Reservado (LOC-")
        LS.cancelar(env, env["loc.contrato"].browse([c.id]))
        linha = [x for x in LS.disponibilidade(env, dt.date(2027, 1, 12), dt.date(2027, 1, 14)) if x["id"] == bem.id][0]
        assert linha["livre"]


# --------------------------------------------------------------------------- datas do cabeçalho
def test_contrato_novo_salva_sem_datas_nos_bens_e_os_bens_herdam_o_cabecalho(make_env):
    with make_env("A") as env:
        m, _ = _modelo(env)
        bem = _bem(env, _produto(env, "LOC-DAT-1"), "BRN-DAT-1")
        c = _contrato(env, _cliente(env, "Juca Datas"), m, [bem])
        (item,) = _itens(env, c)
        assert (item.inicio, item.fim) == (INI, FIM)
        # Uma data mandada na linha não vale: o servidor copia a do cabeçalho.
        env["loc.contrato_item"].browse([item.id]).write({"inicio": dt.date(2030, 1, 1), "fim": dt.date(2030, 1, 2)})
        item = env["loc.contrato_item"].browse([item.id])
        assert (item.inicio, item.fim) == (INI, FIM)


def test_mudar_o_cabecalho_em_rascunho_leva_as_datas_a_todos_os_bens(make_env):
    with make_env("A") as env:
        m, _ = _modelo(env)
        b1 = _bem(env, _produto(env, "LOC-DAT-2"), "BRN-DAT-2")
        b2 = _bem(env, _produto(env, "LOC-DAT-3"), "BRN-DAT-3")
        c = _contrato(env, _cliente(env, "Lia Datas"), m, [b1, b2])
        novo_ini, novo_fim = dt.date(2027, 3, 1), dt.date(2027, 3, 31)
        env["loc.contrato"].browse([c.id]).write({"inicio": novo_ini, "fim": novo_fim})
        itens = _itens(env, c)
        assert len(itens) == 2
        assert all((i.inicio, i.fim) == (novo_ini, novo_fim) for i in itens)


def test_cabecalho_sem_inicio_ou_fim_ou_com_fim_antes_do_inicio_recusa_no_cabecalho(make_env):
    with make_env("A") as env:
        m, _ = _modelo(env)
        bem = _bem(env, _produto(env, "LOC-DAT-4"), "BRN-DAT-4")
        cli = _cliente(env, "Mara Datas")
        with pytest.raises(ValueError, match="Preencha o início e o fim do contrato"):
            env["loc.contrato"].create({"cliente_id": cli.id, "modelo_id": m.id, "inicio": None, "fim": FIM,
                                        "item_ids": [{"bem_id": bem.id}]})
        c = _contrato(env, cli, m, [bem])
        with pytest.raises(ValueError, match="Preencha o início e o fim do contrato"):
            env["loc.contrato"].browse([c.id]).write({"fim": ""})
        with pytest.raises(ValueError, match="fim do contrato tem de ser igual ou depois do início"):
            env["loc.contrato"].browse([c.id]).write({"inicio": dt.date(2027, 2, 1)})
        c_banco = env["loc.contrato"].browse([c.id])
        assert (c_banco.inicio, c_banco.fim) == (INI, FIM)                 # nada foi gravado
        (item,) = _itens(env, c)
        assert (item.inicio, item.fim) == (INI, FIM)


def test_assinado_nao_muda_o_periodo_e_os_bens_seguem_reservados(make_env):
    with make_env("A") as env:
        m, _ = _modelo(env)
        bem = _bem(env, _produto(env, "LOC-DAT-5"), "BRN-DAT-5")
        c = _contrato(env, _cliente(env, "Nuno Datas"), m, [bem])
        LS.assinar(env, c)
        with pytest.raises(ValueError, match="Contrato assinado"):
            env["loc.contrato"].browse([c.id]).write({"fim": dt.date(2027, 2, 28)})
        c_banco = env["loc.contrato"].browse([c.id])
        assert (c_banco.inicio, c_banco.fim) == (INI, FIM)
        (item,) = _itens(env, c)
        assert (item.inicio, item.fim) == (INI, FIM) and item.travado
        # O formulário reenvia o período travado com o mesmo valor: isso não é alteração e passa.
        env["loc.contrato"].browse([c.id]).write({"inicio": INI, "fim": FIM})
        linha = [x for x in LS.disponibilidade(env, dt.date(2027, 1, 12), dt.date(2027, 1, 14)) if x["id"] == bem.id][0]
        assert not linha["livre"]
        assert LS.conflito(env, bem.id, dt.date(2027, 2, 1), dt.date(2027, 2, 5)) is None


def test_reserva_dupla_pelas_datas_do_cabecalho_e_recusada(make_env):
    """Dois contratos em rascunho, sem datas nos bens: o período do cabeçalho é o que reserva o bem."""
    with make_env("A") as env:
        m, _ = _modelo(env)
        bem = _bem(env, _produto(env, "LOC-DAT-6"), "BRN-DAT-6")
        c1 = _contrato(env, _cliente(env, "Olga Datas"), m, [bem])
        c2 = _contrato(env, _cliente(env, "Paulo Datas"), m, [bem])     # mesmo período do c1
        LS.assinar(env, c1)
        with pytest.raises(LS.LocacaoErro, match="já está reservado no contrato LOC-"):
            LS.assinar(env, c2)
        # Ao mudar o cabeçalho do c2 para um período livre, os bens acompanham e o contrato assina.
        env["loc.contrato"].browse([c2.id]).write({"inicio": dt.date(2027, 2, 1), "fim": dt.date(2027, 2, 5)})
        LS.assinar(env, c2)
        assert env["loc.contrato"].browse([c2.id]).estado == "assinado"


def test_lista_de_bens_do_contrato_so_tem_bem_situacao_e_observacao():
    """A aba "Bens e datas" não mostra Início e Fim (as datas vêm do cabeçalho) e mostra quantidade, valor e total."""
    import xml.etree.ElementTree as ET
    from pathlib import Path

    raiz = ET.parse(Path(LS.__file__).resolve().parent / "views" / "locacao_views.xml").getroot()
    form = [v for v in raiz.iter("view") if v.get("id") == "mooduo_locacao.contrato_form"][0]
    grade = [f for f in form.iter("field") if f.get("name") == "item_ids"][0]
    colunas = [f.get("name") for f in grade.find("list").findall("field")]
    assert colunas == ["bem_id", "quantidade", "periodicidade", "valor_unitario", "total", "estado", "observacao"]


# --------------------------------------------------------------------------- tabela de preços, valores e total
def _preco(env, valor="150", bem=None, tipo=None, periodicidade="mensal"):
    row = {"periodicidade": periodicidade, "valor": D(valor)}
    if bem is not None:
        row["bem_id"] = bem.id
    if tipo is not None:
        row["tipo"] = tipo
    return env["loc.preco"].create(row)


def test_valor_vem_da_tabela_e_total_por_linha_e_do_contrato(make_env):
    with make_env("A") as env:
        m, _ = _modelo(env)
        bem = _bem(env, _produto(env, "LOC-VAL-1"), "BRN-VAL-1")
        _preco(env, "150", bem=bem)
        c = _contrato(env, _cliente(env, "Vera Valor"), m, [bem])
        (item,) = _itens(env, c)
        assert item.valor_unitario == D("150") and item.periodicidade == "mensal"
        assert item.quantidade == D("1") and item.total == D("150.00")
        assert env["loc.contrato"].browse([c.id]).total == D("150.00")


def test_valor_editado_na_linha_recalcula_o_total(make_env):
    with make_env("A") as env:
        m, _ = _modelo(env)
        bem = _bem(env, _produto(env, "LOC-VAL-2"), "BRN-VAL-2")
        _preco(env, "150", bem=bem)
        c = _contrato(env, _cliente(env, "Wagner Valor"), m, [bem])
        (item,) = _itens(env, c)
        env["loc.contrato_item"].browse([item.id]).write({"valor_unitario": D("200"), "quantidade": D("3")})
        item = env["loc.contrato_item"].browse([item.id])
        assert item.valor_unitario == D("200") and item.total == D("600.00")       # editado, não o da tabela
        assert env["loc.contrato"].browse([c.id]).total == D("600.00")


def test_preco_do_tipo_vale_quando_o_bem_nao_tem_preco_proprio(make_env):
    with make_env("A") as env:
        m, _ = _modelo(env)
        bem = _bem(env, _produto(env, "LOC-VAL-3"), "BRN-VAL-3", tipo="impressora")
        _preco(env, "80", tipo="impressora")
        c = _contrato(env, _cliente(env, "Xana Valor"), m, [bem])
        (item,) = _itens(env, c)
        assert item.valor_unitario == D("80") and item.total == D("80.00")


def test_sem_preco_o_valor_fica_em_branco_e_o_total_nao_calcula(make_env):
    with make_env("A") as env:
        m, _ = _modelo(env)
        bem = _bem(env, _produto(env, "LOC-VAL-4"), "BRN-VAL-4")
        c = _contrato(env, _cliente(env, "Yuri Valor"), m, [bem])
        (item,) = _itens(env, c)
        assert item.valor_unitario is None and item.total is None
        assert env["loc.contrato"].browse([c.id]).total == D("0")


def test_total_do_contrato_soma_as_linhas_e_acompanha_a_remocao(make_env):
    with make_env("A") as env:
        m, _ = _modelo(env)
        b1 = _bem(env, _produto(env, "LOC-VAL-5"), "BRN-VAL-5")
        b2 = _bem(env, _produto(env, "LOC-VAL-6"), "BRN-VAL-6", tipo="veiculo")
        _preco(env, "150", bem=b1)
        _preco(env, "80", tipo="veiculo")
        c = _contrato(env, _cliente(env, "Zelia Valor"), m, [b1, b2])
        assert env["loc.contrato"].browse([c.id]).total == D("230.00")
        item_b2 = [i for i in _itens(env, c) if i.bem_id == b2.id][0]
        item_b2.unlink()
        assert env["loc.contrato"].browse([c.id]).total == D("150.00")


def test_assinar_grava_o_valor_e_mudar_a_tabela_depois_nao_altera_o_contrato(make_env):
    with make_env("A") as env:
        m, _ = _modelo(env)
        bem = _bem(env, _produto(env, "LOC-SNAP-V1"), "BRN-SNAP-V1")
        preco = _preco(env, "150", bem=bem)
        c = _contrato(env, _cliente(env, "Bruno Snap"), m, [bem])
        LS.assinar(env, c)
        env["loc.preco"].browse([preco.id]).write({"valor": D("999")})            # a tabela muda depois de assinar
        (item,) = _itens(env, c)
        assert item.valor_unitario == D("150") and item.total == D("150.00")
        assert env["loc.contrato"].browse([c.id]).total == D("150.00")
        with pytest.raises(ValueError, match="quantidade e valor não mudam"):
            env["loc.contrato_item"].browse([item.id]).write({"valor_unitario": D("1")})
        with pytest.raises(psycopg.errors.CheckViolation, match="não mudam"):     # e o banco recusa também
            with env.conn.transaction():
                env.conn.execute("UPDATE loc_contrato_item SET quantidade = 2 WHERE id = %s", (item.id,))


def test_assinar_pega_o_valor_da_tabela_quando_a_linha_ficou_sem_valor(make_env):
    with make_env("A") as env:
        m, _ = _modelo(env)
        bem = _bem(env, _produto(env, "LOC-SNAP-V2"), "BRN-SNAP-V2")
        c = _contrato(env, _cliente(env, "Carla Snap"), m, [bem])          # sem preço na hora de criar
        (item,) = _itens(env, c)
        assert item.valor_unitario is None
        _preco(env, "120", bem=bem)                                        # o preço entra antes de assinar
        LS.assinar(env, c)
        (item,) = _itens(env, c)
        assert item.valor_unitario == D("120") and item.periodicidade == "mensal" and item.total == D("120.00")
        assert env["loc.contrato"].browse([c.id]).total == D("120.00")


def test_preco_exige_bem_ou_tipo(make_env):
    with make_env("A") as env:
        with pytest.raises(ValueError, match="Escolha o bem ou o tipo"):
            env["loc.preco"].create({"periodicidade": "mensal", "valor": D("10")})


# --------------------------------------------------------------------------- cláusulas e snapshot
def test_contrato_assinado_copia_clausulas_e_nao_muda_com_o_modelo(make_env):
    with make_env("A") as env:
        m, cl = _modelo(env)
        bem = _bem(env, _produto(env, "LOC-SNAP-1"), "BRN-SNAP-1")
        c = _contrato(env, _cliente(env, "Gil Snapshot"), m, [bem])
        LS.assinar(env, c)
        linhas = list(env["loc.contrato_clausula"].search(Filter.eq("contrato_id", c.id)))
        assert len(linhas) == 1
        texto = linhas[0].texto
        assert "Gil Snapshot" in texto and "10/01/2027" in texto and "20/01/2027" in texto
        assert "LOC-" in texto and "{" not in texto                          # variáveis trocadas no momento da assinatura

        env["loc.clausula"].browse([cl.id]).write({"texto": "Texto totalmente novo."})
        assert env["loc.contrato_clausula"].browse([linhas[0].id]).texto == texto   # o contrato assinado não muda

        with pytest.raises(ValueError, match="Contrato assinado"):
            env["loc.contrato"].browse([c.id]).write({"modelo_id": None})


def test_previa_bem_respeita_preco_periodicidade_e_nao_grava(make_env, companies, monkeypatch):
    from fastapi import FastAPI
    from mooduo.web import app as app_web

    app_web.carregar_rotas(MODULO)  # registra as rotas antes de importar o plugin diretamente
    from mooduo.web import locacao_web as web

    app = FastAPI()
    app.include_router(web.router)

    with make_env("A", allowed="AB") as env:
        bem = _bem(env, _produto(env, "LOC-PREVIA-1"), "LOC-PREVIA-1")
        _preco(env, "80", tipo="impressora", periodicidade="diaria")
        _preco(env, "143.50", bem=bem)
        bem_sem_preco = _bem(env, _produto(env, "LOC-PREVIA-2"), "LOC-PREVIA-2", tipo="veiculo")
        monkeypatch.setattr(web, "env_of", lambda _: contextlib.nullcontext(env))
        monkeypatch.setattr(web, "load_context", lambda _: {})
        base = f"/locacao/bens/{bem.id}/preenchimento"
        prod_fora = env["core.produto"].create({"sku": "LOC-PREVIA-B", "nome": "Empresa B", "company_id": companies["B"]})
        bem_fora = env["loc.bem"].create({"produto_id": prod_fora.id, "tipo": "impressora",
                                          "identificacao": "LOC-PREVIA-B", "company_id": companies["B"]})
        assert env["loc.bem"].browse(bem_fora.id)
        antes = env["loc.contrato_item"].search_count()
        with TestClient(app) as c:
            assert c.get(base).json() == {"quantidade": 1, "valor_unitario": "143.50", "periodicidade": "mensal"}
            assert c.get(base, params={"periodicidade": "diaria"}).json()["valor_unitario"] == "80.00"
            assert c.get(base, params={"periodicidade": "fora-da-lista"}).status_code == 422
            assert c.get(f"/locacao/bens/{bem_fora.id}/preenchimento").status_code == 404
            assert c.get(f"/locacao/bens/{bem_sem_preco.id}/preenchimento").json() == {
                "quantidade": 1, "valor_unitario": None, "periodicidade": None,
            }
            bem_sem_preco.write({"ativo": False})
            assert c.get(f"/locacao/bens/{bem_sem_preco.id}/preenchimento").status_code == 404
        assert env["loc.contrato_item"].search_count() == antes


def test_previa_bem_respeita_permissao_da_tabela_de_precos(make_env, monkeypatch):
    from fastapi import FastAPI
    from mooduo.web import app as app_web

    app_web.carregar_rotas(MODULO)  # registra as rotas antes de importar o plugin diretamente
    from mooduo.web import locacao_web as web

    app = FastAPI()
    app.include_router(web.router)

    with make_env("A") as env:
        bem = _bem(env, _produto(env, "LOC-PREVIA-ACL"), "LOC-PREVIA-ACL")
        _preco(env, "100", bem=bem)
        g = _grupo(env, "Leitura de contratos sem precos")
        _perm(env, g, "loc.contrato", r=1)
        _perm(env, g, "loc.bem", r=1)
        _perm(env, _grupo(env, "Gestor de precos de locacao"), "loc.preco", r=1)
        usuario = _usuario(env, "test.locacao.precos")
        env.conn.execute("DELETE FROM acesso_usuario_grupo WHERE user_id = %s", (usuario.id,))
        g.write({"usuario_ids": [usuario.id]})
        monkeypatch.setattr(web, "env_of", lambda _: contextlib.nullcontext(_como(env, usuario)))
        monkeypatch.setattr(web, "load_context", lambda _: {})
        with TestClient(app) as c:
            assert c.get(f"/locacao/bens/{bem.id}/preenchimento").status_code == 403


def test_trocar_bem_em_rascunho_atualiza_produto_sem_alterar_valor_manual(make_env):
    with make_env("A") as env:
        m, _ = _modelo(env)
        bem = _bem(env, _produto(env, "LOC-TROCA-1"), "LOC-TROCA-1")
        outro = _bem(env, _produto(env, "LOC-TROCA-2"), "LOC-TROCA-2")
        contrato = _contrato(env, _cliente(env, "Teste Troca"), m, [bem])
        (linha,) = _itens(env, contrato)
        linha.write({"bem_id": outro.id, "valor_unitario": D("45.50"), "periodicidade": "diaria"})
        (linha,) = _itens(env, contrato)
        assert linha.produto_id == outro.produto_id
        assert linha.total == D("45.50") and linha.periodicidade == "diaria"


# --------------------------------------------------------------------------- medidor
def test_leitura_menor_que_a_anterior_e_recusada(make_env):
    with make_env("A") as env:
        with pytest.raises(LS.LocacaoErro, match="não volta"):
            LS.validar_leitura(100, 99, "última leitura registrada no bem")
        LS.validar_leitura(100, 100, "última leitura registrada no bem")     # igual é aceito
        LS.validar_leitura(None, 5, "última leitura registrada no bem")      # primeira leitura

        m, _ = _modelo(env)
        p = _produto(env, "LOC-MED-1")
        _estoque(env, p)
        bem = _bem(env, p, "BRN-MED-1")
        c = _contrato(env, _cliente(env, "Hugo Medidor"), m, [bem])
        LS.assinar(env, c)
        item = LS.itens_do_contrato(env, c)[0]
        LS.retirar(env, item, leitura=500)
        item = env["loc.contrato_item"].browse([item.id])
        with pytest.raises(LS.LocacaoErro, match="menor que a leitura da retirada"):
            LS.devolver(env, item, leitura=400)
        assert env["loc.contrato_item"].browse([item.id]).estado == "retirado"   # a recusa não muda nada
        LS.devolver(env, item, leitura=650)
        assert env["loc.bem"].browse([bem.id]).medidor == 650


# --------------------------------------------------------------------------- estoque
def test_retirada_saida_e_devolucao_entrada_no_estoque(make_env):
    with make_env("A") as env:
        m, _ = _modelo(env)
        p = _produto(env, "LOC-EST-1")
        _estoque(env, p)
        bem = _bem(env, p, "VEI-EST-1", tipo="veiculo")
        c = _contrato(env, _cliente(env, "Iara Estoque"), m, [bem])
        LS.assinar(env, c)
        assert E.saldo(env, p.id) == 1

        LS.retirar(env, LS.itens_do_contrato(env, c)[0], checklist=[{"item": "Documentos", "ok": True}])
        assert E.saldo(env, p.id) == 0
        assert env["loc.bem"].browse([bem.id]).situacao == "locado"
        saidas = env.conn.execute("SELECT tipo, motivo FROM estoque_movimento WHERE produto_id = %s AND origem = 'locacao'",
                                  (p.id,)).fetchall()
        assert saidas == [("saida", "locacao")]

        item = LS.itens_do_contrato(env, c)[0]
        LS.devolver(env, item)
        assert E.saldo(env, p.id) == 1
        assert env["loc.bem"].browse([bem.id]).situacao == "disponivel"
        movs = sorted(env.conn.execute("SELECT tipo, motivo FROM estoque_movimento WHERE produto_id = %s AND origem = 'locacao'",
                                       (p.id,)).fetchall())
        assert movs == [("entrada", "devolucao_locacao"), ("saida", "locacao")]
        assert env["loc.contrato"].browse([c.id]).estado == "encerrado"
        assert env["loc.contrato_item"].browse([item.id]).estado == "devolvido"


def test_motivo_de_locacao_nao_entra_por_lancamento_manual(make_env):
    with make_env("A") as env:
        p = _produto(env, "LOC-EST-2")
        _estoque(env, p)
        with pytest.raises(E.EstoqueErro):
            E.lancar(env, produto_id=p.id, tipo="saida", quantidade_=D("1"), motivo="locacao")


def test_validar_fotos_aceita_imagem_e_recusa_o_resto():
    png = b"\x89PNG\r\n\x1a\n" + b"0" * 32
    assert LS.validar_fotos([("foto.png", png)])[0][2] == "image/png"
    with pytest.raises(LS.LocacaoErro, match="não é foto"):
        LS.validar_fotos([("virus.jpg", b"MZ" + b"0" * 32)])          # extensão enganosa: vale o conteúdo
    with pytest.raises(LS.LocacaoErro, match="grande demais"):
        LS.validar_fotos([("grande.jpg", b"\xff\xd8\xff" + b"0" * LS.LIMITE_FOTO)])


# --------------------------------------------------------------------------- acesso
def test_usuario_sem_acesso_ao_cliente_nao_ve_o_contrato(make_env):
    with make_env("A") as env:
        m, _ = _modelo(env)
        visivel = _cliente(env, "Cliente Visivel Loc")
        oculto = _cliente(env, "Cliente Oculto Loc")
        c_vis = _contrato(env, visivel, m, [_bem(env, _produto(env, "LOC-ACE-1"), "ACE-1")])
        c_oc = _contrato(env, oculto, m, [_bem(env, _produto(env, "LOC-ACE-2"), "ACE-2")])
        g = _grupo(env, "Leitor de locação")
        _perm(env, g, "core.parceiro", r=1)
        _perm(env, g, "loc.contrato", r=1)
        _perm(env, g, "loc.contrato_item", r=1)
        env["acesso.regra"].create({"nome": "so cliente visivel", "model": "core.parceiro", "grupo_id": g.id,
                                    "dominio": '[["nome", "=", "Cliente Visivel Loc"]]', "perm_write": False,
                                    "perm_create": False, "perm_unlink": False})
        ana = _usuario(env, "ana.loc")
        env.conn.execute("DELETE FROM acesso_usuario_grupo WHERE user_id = %s", (ana.id,))
        g.write({"usuario_ids": [ana.id]})
        e_ana = _como(env, ana)
        ids = {r.id for r in e_ana["loc.contrato"].search(Filter.TRUE)}
        assert c_vis.id in ids
        assert c_oc.id not in ids
        with pytest.raises(AccessError):
            e_ana["loc.contrato"].create({"cliente_id": oculto.id, "modelo_id": m.id, "inicio": INI, "fim": FIM})


# --------------------------------------------------------------------------- módulo ligado e desligado
@contextlib.contextmanager
def _locacao_ligada(ligado: bool):
    with db.init_pool().connection() as conn:
        with conn.transaction():
            for (cid,) in conn.execute("SELECT id FROM core_company").fetchall():
                conn.execute("""INSERT INTO core_company_module (company_id, module, ativo, origem) VALUES (%s,%s,%s,'manual')
                                ON CONFLICT (company_id, module) DO UPDATE SET ativo = EXCLUDED.ativo""", (cid, MODULO, ligado))
    SEG.limpar_cache()
    try:
        yield
    finally:
        with db.init_pool().connection() as conn:
            with conn.transaction():
                conn.execute("DELETE FROM core_company_module WHERE module = %s", (MODULO,))
        SEG.limpar_cache()


def _entrar_admin() -> TestClient:
    import mooduo.web.app as A

    c = TestClient(A.app)
    c.__enter__()
    assert c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 200
    return c


def test_modulo_oculto_quando_nao_ligado_e_aberto_quando_ligado():
    with _locacao_ligada(False):
        r = _entrar_admin().get("/locacao/contratos")
        assert r.status_code == 404
    with _locacao_ligada(True):
        c = _entrar_admin()
        assert c.get("/locacao/contratos").status_code == 200
        assert c.get("/locacao/contratos/novo").status_code == 200
        assert c.get("/locacao/precos").status_code == 200
        assert c.get("/locacao/precos/novo").status_code == 200


def test_disponibilidade_abre_com_lista_filtro_kanban_e_ficha(make_env, monkeypatch):
    from contextlib import nullcontext
    from mooduo.web import app as A, locacao_web as W

    with _locacao_ligada(True), make_env("A") as env:
        bem = _bem(env, _produto(env, "LOC-PADRAO-1"), "Unidade São José")
        outro = _bem(env, _produto(env, "LOC-PADRAO-2"), "Unidade Dois")
        modelo, _ = _modelo(env)
        LS.assinar(env, _contrato(env, _cliente(env, "Cliente da consulta"), modelo, [outro]))
        monkeypatch.setattr(W, "env_of", lambda ctx: nullcontext(env))
        with TestClient(A.app) as c:
            c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
            base = "/locacao/disponibilidade"
            lista = c.get(base)
            ficha = f"/locacao/bens/{bem.id}"
            assert lista.status_code == 200 and '<table class="o-list">' in lista.text
            assert f'data-href="{ficha}"' in lista.text and 'href="/locacao/bens/novo"' in lista.text
            assert "Filtros e agrupamentos" in lista.text and "Ver como kanban" in lista.text
            kanban = c.get(base, params={"inicio": INI.isoformat(), "fim": FIM.isoformat(), "view": "kanban"})
            assert kanban.status_code == 200 and 'class="o-kanban-grouped"' in kanban.text
            assert 'aria-label="Reservados"' in kanban.text and "Reservado (LOC-" in kanban.text
            filtrada = c.get(base, params={"inicio": INI.isoformat(), "fim": FIM.isoformat(),
                                          "view": "kanban", "q": "sao jose", "situacao": "livre"})
            assert "Unidade São José" in filtrada.text and "Unidade Dois" not in filtrada.text
            assert f'href="{ficha}"' in filtrada.text and 'aria-label="Reservados"' not in filtrada.text
            invertida = c.get(base, params={"inicio": FIM.isoformat(), "fim": INI.isoformat()})
            assert "O fim do período é antes do início" in invertida.text
