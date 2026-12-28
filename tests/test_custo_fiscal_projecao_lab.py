"""Projeção de documentos emitidos sintéticos, sem transmitir ou gerar PDF/XML."""
from datetime import datetime, timezone
from uuid import uuid4

import pytest

from mooduo.orm import AccessError, Environment, Filter, operacoes as O, registry
from mooduo.orm import custo_entrada_lab as E, custo_studio_lab as ST
from mooduo.orm.politica_custo import VER_CUSTO, VER_MARGEM
from mooduo.orm.safe_api import SafeModel
from mooduo.orm.safe_eval import SandboxError
from mooduo.web import custo_exportacao_lab as EX


def test_fiscal_metadados_empresa_ativa_e_acl_pai(make_env, companies, monkeypatch):
    with make_env("A", allowed="AB") as env:
        ids = {m: [] for m in E.MODELOS_FISCAL_EMITIDO}
        docs = []
        for cid in (companies["A"], companies["B"]):
            e = env.with_company(cid)
            chave = "QA-" + uuid4().hex
            doc = e["fiscal.emitido"].create({"documento": "nfce", "chave": chave,
                "ambiente": 2, "situacao": "contingencia", "xml_assinado": "QA-sigilo"})
            docs.append(doc)
            ids["fiscal.emitido"].append(doc.id)
            ev = e["fiscal.evento"].create({"documento": "nfce", "chave": chave,
                "tp_evento": "QA-evento", "xml": "QA-segredo", "motivo": "QA-motivo"})
            ids["fiscal.evento"].append(ev.id)
            t = e["fiscal.tentativa"].create({"documento": "nfce", "chave": chave,
                "etapa": "QA-etapa", "motivo": "QA-motivo"})
            ids["fiscal.tentativa"].append(t.id)
            fila = e["fiscal.fila_nfce"].create({"emitido_id": doc.id, "chave": chave,
                "dh_emi": datetime.now(timezone.utc), "ultimo_erro": "QA-erro"})
            ids["fiscal.fila_nfce"].append(fila.id)
        # Uma tentativa sem pai e um evento cujo tipo diverge não são vinculados.
        a = env.with_company(companies["A"])
        extra = a["fiscal.tentativa"].create({"documento": "nfce", "chave": "QA-orfao-" + uuid4().hex,
                                               "etapa": "QA-etapa"}).id
        ids["fiscal.tentativa"].append(extra)
        extra = a["fiscal.evento"].create({"documento": "nfe", "chave": docs[0].chave,
                                           "tp_evento": "QA-evento"}).id
        ids["fiscal.evento"].append(extra)
        # A fila tem uma segunda FK opcional, sem check_company no modelo.
        extra = a["fiscal.fila_nfce"].create({"emitido_id": docs[0].id, "normal_emitido_id": docs[1].id,
                "chave": "QA-" + uuid4().hex, "dh_emi": datetime.now(timezone.utc)}).id
        ids["fiscal.fila_nfce"].append(extra)
        u = env["core.user"].create({"nome": "QA Fiscal", "login": "lab.emitido." + uuid4().hex[:10],
                "company_id": companies["A"], "company_ids": [companies["A"], companies["B"]],
                "nova_senha": "descartavel-fiscal-lab"})
        env.conn.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=%s", (u.id,))
        grupo = uuid4()
        env.conn.execute("INSERT INTO acesso_grupo(id,nome,categoria,nivel,ativo) VALUES (%s,%s,%s,10,true)",
                         (grupo, "QA Emitidos", "qa-em-" + uuid4().hex[:8]))
        for modelo in ids:
            env.conn.execute("INSERT INTO acesso_permissao(id,grupo_id,model,perm_read) VALUES (%s,%s,%s,true)",
                             (uuid4(), grupo, modelo))
        env.conn.execute("INSERT INTO acesso_usuario_grupo(user_id,grupo_id) VALUES (%s,%s)", (u.id, grupo))
        monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
        gids = O.grupos_custo_parcial_do_lab(env.conn)
        actor = Environment(env.conn, user_id=u.id, company_id=companies["A"],
                            company_ids=[companies["A"], companies["B"]], node_id=env.node_id)
        guardas = {
            "fiscal.emitido": {"xml_assinado", "xml_autorizado", "chave", "motivo"},
            "fiscal.evento": {"xml", "chave", "motivo"},
            "fiscal.tentativa": {"chave", "motivo", "etapa"},
            "fiscal.fila_nfce": {"chave", "emitido_id", "normal_emitido_id", "ultimo_erro"},
        }
        for grant in (False, True):
            if grant:
                for k in (VER_CUSTO, VER_MARGEM):
                    env.conn.execute("INSERT INTO acesso_usuario_grupo(user_id,grupo_id) VALUES (%s,%s)",
                                     (u.id, gids[k]))
            actor.apply_db_context()
            for modelo, valores in ids.items():
                M = actor[modelo]
                dom = Filter.in_("id", valores)
                assert M.search(dom).ids == valores[:1] and M.search_count(dom) == 1
                rows = M.browse(valores).read()
                assert [r["id"] for r in rows] == valores[:1]
                assert not guardas[modelo] & rows[0].keys()
                for campo in guardas[modelo]:
                    with pytest.raises(AccessError):
                        M.search(Filter.eq(campo, None))
                cls = registry.get(modelo)
                assert ST.ativo(M)
                assert all(not EX.caminho_permitido(actor, cls, n) for n in cls._fields)
                with pytest.raises(SandboxError, match=E.MENSAGEM_FISCAL_EMITIDO):
                    SafeModel(actor, modelo, writable=True)._create({})
            env.apply_db_context()
        env.conn.execute("UPDATE acesso_permissao SET perm_read=false WHERE grupo_id=%s AND model=%s",
                         (grupo, "fiscal.emitido"))
        actor = Environment(env.conn, user_id=u.id, company_id=companies["A"],
                            company_ids=[companies["A"], companies["B"]], node_id=env.node_id)
        actor.apply_db_context()
        for modelo in ("fiscal.evento", "fiscal.tentativa", "fiscal.fila_nfce"):
            with pytest.raises(AccessError):
                actor[modelo].search(Filter.in_("id", ids[modelo]))
            with pytest.raises(AccessError):
                actor[modelo].search_count(Filter.in_("id", ids[modelo]))
            with pytest.raises(AccessError):
                actor[modelo].browse(ids[modelo]).read()
        env.apply_db_context()
