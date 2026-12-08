"""Caixa órfão: o computador do caixa aberto quebrou ou sumiu. O gerente (administrador ou "PDV › Administrador")
passa o caixa aberto para outro computador ou fecha de qualquer um; pede confirmação e motivo e fica no histórico."""

from __future__ import annotations

import types
import uuid

import pytest
from fastapi.testclient import TestClient

from mooduo.addons.mooduo_pos_base import caixa as C
from mooduo.addons.mooduo_pos_base import terminal as T
from mooduo.orm import AccessError, Filter
from mooduo.web.app import app
from tests.test_pdv_caixas_web import _empresa_do_admin, _entrar


def _caixa(env, nome="Caixa"):
    return env["fin.caixa"].create({"codigo": f"O{uuid.uuid4().hex[:6].upper()}", "nome": nome})


def _terminal(env, nome):
    token = T.novo_token()
    rec = T.registrar_terminal(env, token, "Mozilla/5.0 (Windows NT 10.0) Chrome/120 Safari/537", "10.0.0.9")
    rec.write({"nome": nome})
    return token, rec


def _caixa_aberto_no(env, nome_terminal="Balcão 1"):
    cx = _caixa(env, "Caixa Órfão")
    token, term = _terminal(env, nome_terminal)
    T.vincular(env, term.id, cx.id)
    sessao = C.abrir(env, cx.id, 0)
    sessao = sessao if hasattr(sessao, "id") else env["fin.sessao_caixa"].search(
        Filter.and_(Filter.eq("caixa_id", cx.id), Filter.eq("estado", "aberta")), limit=1)
    return cx, token, term, sessao


def _logs(env, sessao_id):
    return list(env["pos.log"].search(Filter.and_(Filter.eq("sessao_id", sessao_id),
                                                  Filter.eq("tipo", "computador"))))


# ---------------------------------------------------------------- quem pode
def test_gerente_e_o_administrador_ou_o_grupo_pdv_administrador(monkeypatch):
    import mooduo.addons.mooduo_core.models as core

    class Acesso:
        def __init__(self, grupos):
            self.grupos = grupos

        def tem_grupo(self, categoria, nome=None):
            return (categoria, nome) in self.grupos

    monkeypatch.setattr(core, "is_admin", lambda env: False)
    assert T.pode_gerenciar_caixas(types.SimpleNamespace(acesso=Acesso({("pdv", "Administrador")})))
    assert not T.pode_gerenciar_caixas(types.SimpleNamespace(acesso=Acesso({("pdv", "Usuário")})))
    assert not T.pode_gerenciar_caixas(types.SimpleNamespace(acesso=None))
    monkeypatch.setattr(core, "is_admin", lambda env: True)
    assert T.pode_gerenciar_caixas(types.SimpleNamespace(acesso=None))


def test_operador_comum_nao_transfere_nem_fecha_de_outro_computador(make_env, monkeypatch):
    with make_env("A") as env:
        cx, _tok, _term, sessao = _caixa_aberto_no(env)
        _tok2, outro = _terminal(env, "Balcão 2")
        monkeypatch.setattr(T, "pode_gerenciar_caixas", lambda env: False)
        with pytest.raises(AccessError, match="gerente do PDV"):
            T.transferir_caixa_aberto(env, cx.id, outro.id, "computador queimou")
        with pytest.raises(AccessError, match="gerente do PDV"):
            T.fechar_de_outro_computador(env, sessao.id, {}, "computador queimou")
        assert env["fin.caixa"].browse([cx.id]).terminal_id == _term.id
        assert env["fin.sessao_caixa"].browse([sessao.id]).estado == "aberta"
        assert len(_logs(env, sessao.id)) == 0


# ---------------------------------------------------------------- transferir
def test_transfere_caixa_aberto_para_outro_computador_e_registra_no_historico(make_env):
    with make_env("A") as env:
        cx, tok1, term1, sessao = _caixa_aberto_no(env, "Balcão 1")
        tok2, term2 = _terminal(env, "Balcão 2")
        # a troca comum continua recusada com o caixa aberto
        with pytest.raises(ValueError, match="está aberto"):
            T.vincular(env, term2.id, cx.id)
        T.transferir_caixa_aberto(env, cx.id, term2.id, "  o Balcão 1 queimou  ", None)
        cx = env["fin.caixa"].browse([cx.id])
        assert cx.terminal_id == term2.id
        assert env["pos.terminal"].browse([term1.id]).estado == "pendente"
        assert env["pos.terminal"].browse([term2.id]).estado == "ativo"
        # o mesmo turno continua aberto, agora no computador novo
        assert env["fin.sessao_caixa"].browse([sessao.id]).estado == "aberta"
        assert T.verificar_acesso(env, tok2, cx.id) is None
        assert "não está vinculado" in T.verificar_acesso(env, tok1, cx.id)
        logs = _logs(env, sessao.id)
        assert len(logs) == 1 and logs[0].justificativa == "o Balcão 1 queimou"
        assert logs[0].detalhe["acao"] == "transferir" and logs[0].detalhe["de"] == "Balcão 1" \
            and logs[0].detalhe["para"] == "Balcão 2"
        hist = C.relatorio(env, sessao.id)["historico"]
        assert len(hist) == 1 and "de Balcão 1 para Balcão 2" in hist[0]["texto"]
        # o gancho voltou a valer: troca comum com o caixa aberto segue recusada
        with pytest.raises(ValueError, match="está aberto"):
            cx.write({"terminal_id": term1.id})


def test_transferir_recusa_motivo_curto_caixa_fechado_destino_bloqueado_ou_ocupado(make_env):
    with make_env("A") as env:
        cx, _tok, term1, sessao = _caixa_aberto_no(env, "Balcão 1")
        _t2, term2 = _terminal(env, "Balcão 2")
        with pytest.raises(ValueError, match="motivo"):
            T.transferir_caixa_aberto(env, cx.id, term2.id, "ok")
        with pytest.raises(ValueError, match="já está em"):
            T.transferir_caixa_aberto(env, cx.id, term1.id, "computador queimou")
        T.bloquear(env, term2.id)
        with pytest.raises(ValueError, match="bloqueado"):
            T.transferir_caixa_aberto(env, cx.id, term2.id, "computador queimou")
        # destino operando outro caixa aberto: recusa; com aquele caixa fechado, o destino é liberado dele
        outro = _caixa(env, "Caixa Vizinho")
        _t3, term3 = _terminal(env, "Balcão 3")
        T.vincular(env, term3.id, outro.id)
        s_outro = C.abrir(env, outro.id, 0)
        with pytest.raises(ValueError, match="Caixa Vizinho aberto"):
            T.transferir_caixa_aberto(env, cx.id, term3.id, "computador queimou")
        assert {d["nome"] for d in T.destinos_para_transferir(env, cx.id)} >= set() and \
            "Balcão 3" not in {d["nome"] for d in T.destinos_para_transferir(env, cx.id)}
        C.fechar_sessao(env, s_outro.id if hasattr(s_outro, "id") else T._sessao_aberta(env, outro.id).id, {})
        assert "Balcão 3" in {d["nome"] for d in T.destinos_para_transferir(env, cx.id)}
        T.transferir_caixa_aberto(env, cx.id, term3.id, "computador queimou")
        assert env["fin.caixa"].browse([outro.id]).terminal_id is None
        assert env["fin.caixa"].browse([cx.id]).terminal_id == term3.id
        assert len(_logs(env, sessao.id)) == 1
        # caixa fechado não usa esta ação (usa Vincular)
        C.fechar_sessao(env, sessao.id, {})
        with pytest.raises(ValueError, match="está fechado"):
            T.transferir_caixa_aberto(env, cx.id, term1.id, "computador queimou")


# ---------------------------------------------------------------- fechar de outro computador
def test_fecha_de_outro_computador_com_motivo_e_historico(make_env):
    with make_env("A") as env:
        cx, _tok, _term, sessao = _caixa_aberto_no(env, "Balcão 1")
        assert [o["nome"] for o in T.caixas_abertos_em_outro_computador(env) if o["id"] == str(cx.id)]
        assert not [o for o in T.caixas_abertos_em_outro_computador(env, _term) if o["id"] == str(cx.id)]
        with pytest.raises(ValueError, match="motivo"):
            T.fechar_de_outro_computador(env, sessao.id, {}, "")
        assert env["fin.sessao_caixa"].browse([sessao.id]).estado == "aberta"
        T.fechar_de_outro_computador(env, sessao.id, {}, "notebook do caixa foi roubado")
        assert env["fin.sessao_caixa"].browse([sessao.id]).estado == "fechada"
        logs = _logs(env, sessao.id)
        assert len(logs) == 1 and logs[0].detalhe["acao"] == "fechar" and logs[0].detalhe["computador"] == "Balcão 1"
        assert env["pos.log"].search_count(Filter.and_(Filter.eq("sessao_id", sessao.id),
                                                       Filter.eq("tipo", "fechamento"))) >= 1
        hist = C.relatorio(env, sessao.id)["historico"]
        assert hist and "Fechado de outro computador" in hist[0]["texto"] \
            and hist[0]["motivo"] == "notebook do caixa foi roubado"
        with pytest.raises(ValueError, match="já foi fechado"):
            T.fechar_de_outro_computador(env, sessao.id, {}, "de novo, por engano")


# ---------------------------------------------------------------- telas
def _limpar(make_env, chave, caixas):
    with make_env(chave, rollback=False) as env:
        sess = "SELECT id FROM fin_sessao_caixa WHERE caixa_id = ANY(%s)"
        for cid in caixas:
            env.conn.execute("UPDATE fin_caixa SET terminal_id = NULL WHERE id = %s", (cid,))
        env.conn.execute(f"DELETE FROM pos_log WHERE sessao_id IN ({sess})", (caixas,))
        env.conn.execute("DELETE FROM pos_venda WHERE caixa_id = ANY(%s)", (caixas,))
        env.conn.execute(f"DELETE FROM fin_sessao_forma WHERE sessao_id IN ({sess})", (caixas,))
        env.conn.execute(f"DELETE FROM fin_movimento_caixa WHERE sessao_id IN ({sess})", (caixas,))
        env.conn.execute("DELETE FROM fin_sessao_caixa WHERE caixa_id = ANY(%s)", (caixas,))
        env.conn.execute("DELETE FROM fin_caixa WHERE id = ANY(%s)", (caixas,))
        env.conn.execute("UPDATE fin_caixa SET terminal_id = NULL WHERE terminal_id IN (SELECT id FROM pos_terminal "
                         "WHERE nome LIKE 'ORF-%%' OR nome = 'Computador novo do caixa' OR nome LIKE 'Computador do Caixa ORF%%' "
                         "OR ultimo_ip = 'testclient')")
        env.conn.execute("DELETE FROM pos_terminal WHERE nome LIKE 'ORF-%%' OR nome = 'Computador novo do caixa' "
                         "OR nome LIKE 'Computador do Caixa ORF%%' OR ultimo_ip = 'testclient'")


def test_telas_transferir_e_fechar_de_outro_computador(make_env, conn, companies):
    chave = _empresa_do_admin(make_env, conn, companies)
    ids = []
    try:
        with make_env(chave, rollback=False) as env:
            cx1 = _caixa(env, "Caixa ORF1")
            cx2 = _caixa(env, "Caixa ORF2")
            ids = [cx1.id, cx2.id]
        with TestClient(app) as perdido, TestClient(app) as gerente:
            _entrar(perdido), _entrar(gerente)
            # o computador "perdido" foi vinculado ao caixa 1 pelo botão do cadastro; o do gerente nunca foi cadastrado
            perdido.post(f"/pdv/caixas/{cx1.id}/vincular-computador")
            # o computador "perdido" opera os dois caixas, um de cada vez, e os deixa abertos
            with make_env(chave, rollback=False) as env:
                tp = T.achar_terminal(env, perdido.cookies.get(T.COOKIE))
                tp.write({"nome": "ORF-perdido"})
                T.vincular(env, tp.id, cx1.id)
                s1 = C.abrir(env, cx1.id, 0)
                s1_id = s1.id if hasattr(s1, "id") else T._sessao_aberta(env, cx1.id).id
                _t, outro = _terminal(env, "ORF-outro")
                T.vincular(env, outro.id, cx2.id)
                s2 = C.abrir(env, cx2.id, 0)
                s2_id = s2.id if hasattr(s2, "id") else T._sessao_aberta(env, cx2.id).id
            # Computadores: o gerente vê os caixas abertos em outro computador, com confirmação e motivo
            r = gerente.get("/pdv/terminais")
            assert r.status_code == 200 and "Caixas abertos em outro computador" in r.text
            assert "Caixa ORF1" in r.text and 'data-justificativa="1"' in r.text and "data-confirm=" in r.text
            assert f"/pdv/controle/sessao/{s2_id}/fechar?remoto=1" in r.text
            # sem motivo: recusa e nada muda
            r = gerente.post(f"/pdv/caixas/{cx1.id}/transferir-aberto", data={"terminal_id": "este", "justificativa": ""},
                             follow_redirects=True)
            assert "Diga o motivo" in r.text
            with make_env(chave) as env:
                assert env["fin.caixa"].browse([cx1.id]).terminal_id == tp.id
            r = gerente.post(f"/pdv/caixas/{cx1.id}/transferir-aberto",
                             data={"terminal_id": "este", "justificativa": "computador do caixa queimou"},
                             follow_redirects=True)
            assert "A troca ficou no histórico do caixa" in r.text and T.COOKIE in gerente.cookies   # cadastrou este computador
            assert gerente.get(f"/pdv/caixa/{cx1.id}").status_code == 200
            r = perdido.get(f"/pdv/caixa/{cx1.id}", follow_redirects=True)
            assert "não está vinculado a um caixa" in r.text
            r = gerente.get(f"/pdv/controle/sessao/{s1_id}/relatorio")
            assert "Histórico do caixa" in r.text and "computador do caixa queimou" in r.text \
                and "ORF-perdido para Computador novo do caixa" in r.text
            # fechar de outro computador: sem remoto=1 continua barrado; com remoto=1 pede confirmação e motivo
            r = gerente.get(f"/pdv/controle/sessao/{s2_id}/fechar", follow_redirects=True)
            assert "O Caixa ORF2 é de outro computador" in r.text or "é de outro computador" in r.text
            r = gerente.get(f"/pdv/controle/sessao/{s2_id}/fechar?remoto=1")
            assert r.status_code == 200 and "de outro computador" in r.text and 'name="remoto" value="1"' in r.text
            assert 'data-justificativa="1"' in r.text and "ORF-outro" in r.text
            r = gerente.post(f"/pdv/controle/sessao/{s2_id}/fechar", data={"remoto": "1", "justificativa": ""},
                             follow_redirects=False)
            assert r.headers["location"].endswith("/fechar?remoto=1")
            r = gerente.post(f"/pdv/controle/sessao/{s2_id}/fechar",
                             data={"remoto": "1", "justificativa": "computador sumiu da loja"}, follow_redirects=True)
            assert "Caixa fechado" in r.text and "Histórico do caixa" in r.text and "computador sumiu da loja" in r.text
            # painel do controle de caixa mostra o atalho só para o caixa com computador aberto
            with make_env(chave) as env:
                assert env["fin.sessao_caixa"].browse([s2_id]).estado == "fechada"
                assert len(_logs(env, s2_id)) == 1 and len(_logs(env, s1_id)) == 1
    finally:
        _limpar(make_env, chave, ids)
