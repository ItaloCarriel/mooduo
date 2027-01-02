"""Expressões, relações e regras Studio com dados de custo fictícios em PostgreSQL."""
from decimal import Decimal
from uuid import uuid4

import pytest

from mooduo.addons.mooduo_studio import actions as A
from mooduo.addons.mooduo_studio import models as S
from mooduo.orm import Environment, operacoes as O
from mooduo.orm.politica_custo import ALTERAR_CUSTO, VER_CUSTO, VER_MARGEM
from mooduo.orm.safe_api import names_for
from mooduo.orm.safe_eval import SandboxError, safe_eval, safe_exec
from tests.qa_helpers import _admin, empresa_isolada, env_commit, web_qa  # noqa: F401


def test_lab_studio_nao_persiste_ou_registra_custo_mesmo_com_leitura_direta(make_env, companies, monkeypatch):
    with make_env("A", allowed="AB") as env:
        u = env["core.user"].create({"nome": "Studio custo fictício", "login": "lab.studio.custo",
                                     "company_id": env.company_id, "company_ids": [companies["A"], companies["B"]],
                                     "nova_senha": "descartavel-lab-27"})
        m = env["core.produto"]
        a = m.create({"sku": "LAB-STUDIO-A", "nome": "Produto A", "preco_base": 30, "valor_compra": 20})
        b = m.create({"sku": "LAB-STUDIO-B", "nome": "Produto B", "preco_base": 80, "valor_compra": 40,
                      "company_id": companies["B"]})
        # Relação real de outro cadastro (não uma propriedade artificial).
        eq = env["svc.equipamento"].create({"nome": "Equipamento laboratório", "produto_id": a.id})
        monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
        gids = O.grupos_custo_parcial_do_lab(env.conn)
        e = Environment(env.conn, user_id=u.id, company_id=companies["A"],
                        company_ids=[companies["A"], companies["B"]], node_id=env.node_id, node_tag=env.node_tag)
        e.apply_db_context()
        p = e["core.produto"].browse(a.id)
        names = names_for(e, p, writable=True)
        log = []
        names_log = names_for(e, p, writable=True, log=log)
        for phase in ("sem", "com"):
            if phase == "com":
                for c in (VER_CUSTO, VER_MARGEM, ALTERAR_CUSTO):
                    env.conn.execute("INSERT INTO acesso_usuario_grupo (user_id,grupo_id) VALUES (%s,%s)", (u.id, gids[c]))
                assert p.read()[0]["valor_compra"] == 20
            else:
                assert "valor_compra" not in p.read()[0]
            assert safe_eval("record.preco_base", names) == 30
            assert safe_eval("record.display_name", names) == "[LAB-STUDIO-A] Produto A"
            assert safe_eval("str(record)", names) == "[LAB-STUDIO-A] Produto A"
            assert safe_eval("env['core.produto'].browse(pid).nome", {**names, "pid": b.id}) == "Produto B"
            for expr in ("record.valor_compra", "record['margem_varejo']", "records.mapped('custo_varejo')",
                         "record[0].valor_compra", "record.company_id", "record.x_custo_copiado",
                         "env['core.produto'].search_count([['valor_compra','>',0]])",
                         "env['core.produto'].search(order='margem_varejo desc')",
                         "env['core.produto'].browse(pid).valor_compra"):
                with pytest.raises(SandboxError):
                    safe_eval(expr, {**names, "pid": b.id})
            with pytest.raises(SandboxError):
                safe_exec("log(record.valor_compra)", names_log)
            assert log == []
            # A relação atravessa o mesmo proxy; nem usuário com grants pode
            # materializar o custo em um campo/log de outro cadastro.
            rel = names_for(e, e["svc.equipamento"].browse(eq.id), writable=False)
            assert safe_eval("record.produto_id.nome", rel) == "Produto A"
            with pytest.raises(SandboxError):
                safe_eval("record.produto_id.valor_compra", rel)
            with pytest.raises(SandboxError):
                safe_exec("record.write({'valor_compra': 99})", names)
            with pytest.raises(SandboxError):
                safe_exec("env['core.produto'].create({'nome':'Não criar','sku':'LAB-NEG','valor_compra':1})", names)
            assert e["core.produto"].browse(a.id)._records[0]["valor_compra"] == Decimal("20")
        # Expressão relacionada declarada não é aceita para novo campo.
        with pytest.raises(S.StudioError, match="indisponível"):
            S.field_payload(env.conn, "svc.equipamento",
                            {"label": "Custo relacionado", "related": "produto_id.valor_compra"})
        assert S.field_payload(env.conn, "svc.equipamento",
                               {"label": "Nome relacionado", "related": "produto_id.nome"})["related"] == "produto_id.nome"
        # Ações declarativas verificam domínio e campo antes de comparar/gravar.
        base = {"id": uuid4(), "name": "Ação fictícia", "active": True, "model": "core.produto",
                "domain": [], "kind": "atualizar", "assignments": []}
        for action in ({**base, "domain": [["valor_compra", ">", 0]]},
                       {**base, "assignments": [{"campo": "valor_compra", "tipo": "literal", "valor": 99}]},
                       {**base, "kind": "enviar"}):
            with pytest.raises(S.StudioError, match="indisponível"):
                A.run_action(e, action, p, manual=True)
        # A conta com permissão direta continua usando o fluxo nativo de custo.
        p.write({"valor_compra": 21})
        assert p.read()[0]["valor_compra"] == 21
        safe_exec("record.write({'preco_base': 33})", names)
        assert e["core.produto"].browse(a.id).preco_base == 33
        for c in (VER_CUSTO, VER_MARGEM, ALTERAR_CUSTO):
            env.conn.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=%s AND grupo_id=%s", (u.id, gids[c]))
        assert "valor_compra" not in p.read()[0]
        with pytest.raises(SandboxError):
            safe_eval("record.valor_compra", names)


def test_lab_terminal_studio_e_autocompletar_http(web_qa, monkeypatch):
    cid, uid = web_qa.empresa.id, web_qa.empresa.user_id
    tag = "STUDIO-CUSTO-" + uuid4().hex[:9]
    with env_commit(cid) as env:
        pid = env["core.produto"].create({"nome": tag, "sku": tag, "preco_base": 15000,
                                         "valor_compra": Decimal("9817.43")}).id
    with _admin() as adm:
        adm.execute("UPDATE core_user SET is_developer=true WHERE id=%s", (uid,))
    # Recarrega o perfil de desenvolvimento por meio do login nativo.
    web_qa.post("/logout")
    assert web_qa.post("/login", data={"login": web_qa.empresa.login, "senha": web_qa.empresa.senha},
                       follow_redirects=False).status_code == 303
    monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
    with env_commit(cid) as env:
        gids = O.grupos_custo_parcial_do_lab(env.conn)
    with _admin() as adm:
        adm.execute("INSERT INTO acesso_usuario_grupo (user_id,grupo_id) VALUES (%s,%s)", (uid, gids[VER_CUSTO]))
    r = web_qa.get("/api/dev/campos", params={"model": "core.produto"})
    assert r.status_code == 200 and r.headers["Cache-Control"] == "private, no-store"
    campos = {f["name"] for f in r.json()["fields"]}
    assert "nome" in campos and "preco_base" in campos and "valor_compra" not in campos
    def terminal(codigo):
        return web_qa.post("/studio/terminal", data={"model": "core.produto", "id": str(pid), "codigo": codigo})
    r = terminal("resultado = record.valor_compra")
    assert r.status_code == 200 and "indisponível no Studio" in r.text
    assert "9817.43" not in r.text and "9.817,43" not in r.text
    r = terminal("resultado = record.nome")
    assert r.status_code == 200 and tag in r.text
