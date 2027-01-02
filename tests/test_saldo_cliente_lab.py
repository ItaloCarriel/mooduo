"""Saldos protegidos no ORM de laboratório; nenhuma baixa financeira simulada."""
from decimal import Decimal as D
from uuid import uuid4

import pytest

from mooduo.orm import AccessError, Environment
from mooduo.orm import operacoes as O
from mooduo.orm.credito_cliente_lab import SALDOS
from mooduo.orm.registry import pre_write_hooks


def test_saldos_nao_sao_direito_credito(make_env, companies, monkeypatch):
    from mooduo.orm.safe_api import SafeModel
    from mooduo.orm.safe_eval import SandboxError
    from mooduo.web.io_dados import campos_importaveis, importar_linhas

    monkeypatch.delenv("MOODUO_ACESSO_OPERACIONAL_LAB", raising=False)
    with make_env("A", allowed="AB") as env:
        a, b = companies["A"], companies["B"]
        # Dados históricos sintéticos preexistentes, antes da política de laboratório.
        assert not O.modo_lab(env.conn)
        rec = env["core.parceiro"].create({"nome": "QA Saldos A", **dict.fromkeys(SALDOS, D("30"))})
        outro = env.with_company(b)["core.parceiro"].create({"nome": "QA Saldos B", "duplicata_aberta": D("50")})
        env.apply_db_context()
        uid = env["core.user"].create({"nome": "QA Saldos", "login": "qa.saldo." + uuid4().hex[:10],
                                      "company_id": a, "company_ids": [a,b],
                                      "nova_senha": "qa-descartavel-saldos"}).id
        env.conn.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=%s", (uid,))
        gid = uuid4()
        env.conn.execute("INSERT INTO acesso_grupo(id,nome,categoria,nivel,ativo) VALUES (%s,%s,%s,10,true)",
                         (gid, "QA Saldos", "qa-saldos-" + uuid4().hex[:8]))
        env.conn.execute("INSERT INTO acesso_permissao(id,grupo_id,model,perm_read,perm_write,perm_create,perm_unlink) "
                         "VALUES (%s,%s,'core.parceiro',true,true,true,true)", (uuid4(),gid))
        env.conn.execute("INSERT INTO acesso_usuario_grupo(user_id,grupo_id) VALUES (%s,%s)", (uid,gid))
        monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
        direito = O.grupos_credito_cliente_parcial_do_lab(env.conn)["clientes.credito"]
        env.conn.execute("INSERT INTO acesso_usuario_grupo(user_id,grupo_id) VALUES (%s,%s)", (uid,direito))
        actor = Environment(env.conn, user_id=uid, company_id=a, company_ids=[a,b], node_id=env.node_id)
        actor.apply_db_context()
        M = actor["core.parceiro"]
        r = M.browse([rec.id])
        r.write({"nome":"QA Saldos atualizado", "credito_autorizado": True, "limite_credito": D("200"),
                 **dict.fromkeys(SALDOS, D("30.00"))})
        r = M.browse([rec.id])
        assert r.credito_restante == D("140") and r.situacao_credito == "Com vencidos"
        novo = M.create({"nome": "QA saldo inicial", **dict.fromkeys(SALDOS, D("0"))})
        assert novo.duplicata_aberta == 0
        for campo in SALDOS:
            with pytest.raises(AccessError, match="origem financeira"):
                r.write({campo: D("0")})
            with pytest.raises(AccessError, match="origem financeira"):
                M.create({"nome": "QA saldo rejeitado", campo: D("1")})
        with pytest.raises(AccessError, match="origem financeira"):
            M.create_batch([{"nome":"QA lote comum"}, {"nome":"QA lote negado", "duplicata_aberta":D("1")}])
        with pytest.raises(AccessError, match="origem financeira"):
            r._do_write({"duplicata_aberta": D("0")}, "alterado")
        with actor.acesso.sistema(), pytest.raises(AccessError, match="origem financeira"):
            r.write({"duplicata_aberta": D("0")})
        with pytest.raises(AccessError):
            M.browse([rec.id, outro.id]).write({"duplicata_aberta": D("30")})
        with pytest.raises(AccessError, match="revisão financeira"):
            r.write({"company_id":None})
        safe = SafeModel(actor, "core.parceiro", writable=True)
        with pytest.raises(SandboxError, match="origem financeira"):
            safe._browse([rec.id])._write({"duplicata_aberta": D("0")})
        cols = ["id", "duplicata_aberta"]
        assert "duplicata_aberta" in {c["name"] for c in campos_importaveis(type(M))}
        imp = importar_linhas(actor, "core.parceiro", cols, [[str(rec.id), "0,00"]], cols)
        assert imp["atualizados"] == 0 and "origem financeira" in imp["erros"][0]["mensagem"]
        imp = importar_linhas(actor, "core.parceiro", cols, [[str(rec.id), "30,00"]], cols)
        assert imp["atualizados"] == 1 and not imp["erros"]

        def injetar(registros, vals):
            if registros._name == "core.parceiro":
                vals["duplicata_aberta"] = D("0")
        pre_write_hooks.append(injetar)
        try:
            with pytest.raises(AccessError, match="origem financeira"):
                r.write({"nome": "QA alteração não persistida"})
        finally:
            pre_write_hooks.remove(injetar)
        r = M.browse([rec.id])
        assert r.nome == "QA Saldos atualizado"
        assert all(r._records[0][c] == D("30") for c in SALDOS)
        assert M.browse([outro.id]).duplicata_aberta == D("50")
        env.apply_db_context()
    with make_env("A") as env:
        assert env.conn.execute("SELECT id FROM acesso_grupo WHERE id=%s", (gid,)).fetchone() is None
        assert env.conn.execute("SELECT id FROM acesso_permissao WHERE grupo_id=%s", (gid,)).fetchone() is None
