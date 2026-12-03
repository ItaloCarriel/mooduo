"""Triagem dos logs de 27/11/2026: a lista de um campo com check_company e a fila de Novos na CLI."""

from __future__ import annotations

import json
import uuid

from mooduo import applog, cli
from mooduo.web.renderer import ViewHelper, filtro_empresa


def _parceiro(env, nome, cid):
    p = env["core.parceiro"].create({"nome": nome, "company_id": cid})
    env.conn.execute("UPDATE core_parceiro SET company_id=%s WHERE id=%s", (cid, p.id))
    return p.id


def test_lista_do_cliente_da_venda_so_oferece_o_que_a_gravacao_aceita(make_env, companies):
    # admin vendo as empresas A e B no seletor do topo, com a A ativa (log #39: AccessError ao salvar a venda)
    with make_env("A", allowed="AB") as env:
        sufixo = uuid.uuid4().hex[:6]
        de_a = _parceiro(env, f"Cliente A {sufixo}", companies["A"])
        de_b = _parceiro(env, f"Cliente B {sufixo}", companies["B"])
        pedido = type(env["venda.pedido"])
        h = ViewHelper(env, pedido, names={}, active_company="A")
        h.values = {"company_id": companies["A"]}
        ids = {o[0] for o in h.options("parceiro_id")}
        assert de_a in ids
        assert de_b not in ids                       # o salvar recusaria: "registro de outra empresa"


def test_filtro_empresa_nao_mexe_em_campo_sem_check_company(make_env):
    with make_env("A") as env:
        produto = type(env["core.produto"])
        campo_livre = next(f for f in produto._fields.values()
                           if getattr(f, "comodel", None) and not getattr(f, "check_company", False))
        assert filtro_empresa(campo_livre, produto, None, env).__class__.__name__ == "TrueNode"


def _novo_antigo(conn, msg):
    rid = applog.record_error(origem="server", mensagem=msg, caminho="/x-triagem", conn=conn)
    conn.execute("UPDATE mooduo_log_erro SET ultima_vez = now() - interval '3 days' WHERE id=%s", (rid,))
    conn.commit()
    return rid


def test_cli_logs_conta_os_novos_fora_da_janela(conn, capsys):
    msg = "pendente antigo " + uuid.uuid4().hex
    rid = _novo_antigo(conn, msg)
    try:
        assert cli.main(["logs", "--since", "75m", "--json"]) == 0
        dados = json.loads(capsys.readouterr().out)
        assert rid not in {e["id"] for e in dados["erros"]}                # a janela não pega
        assert dados["pendentes"]["novas_fora_da_janela"] >= 1           # mas o resumo avisa
        assert dados["pendentes"]["novas_total"] >= dados["pendentes"]["novas_fora_da_janela"]

        assert cli.main(["logs", "--pendentes", "--json"]) == 0
        dados = json.loads(capsys.readouterr().out)
        assert rid in {e["id"] for e in dados["erros"]}                    # --pendentes = o que a tela mostra
        assert dados["pendentes"]["novas_fora_da_janela"] == 0

        assert cli.main(["logs", "--since", "75m"]) == 0
        assert "fora desta janela" in capsys.readouterr().out
    finally:
        conn.execute("DELETE FROM mooduo_log_erro WHERE id=%s", (rid,))
        conn.commit()


def test_since_tudo():
    assert applog.parse_since("tudo").year == 2000


def test_rotulo_de_cadastro_sem_modelo_registrado_nao_derruba_a_tela(make_env, companies, conn):
    # log #89: KeyError "modelo 'core.company_group' não está registrado" na lista de empresas
    with make_env("A") as env:
        empresa = type(env["core.company"])
        h = ViewHelper(env, empresa, names={}, active_company="A")
        gid = conn.execute("SELECT group_id FROM core_company WHERE id=%s", (companies["A"],)).fetchone()[0]
        assert h.ref_label("core.company_group", gid) == ""
        assert h.display({"group_id": gid}, "group_id") == ""
        assert h.options("group_id") == []
