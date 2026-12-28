"""Minuta fiscal de brinde: sem emissão, cobrança ou movimento."""
from datetime import timedelta
from uuid import uuid4

import pytest
from psycopg.errors import InsufficientPrivilege

from mooduo import clock
from mooduo.addons.mooduo_entrada import promocoes_brinde_fiscal as F
from mooduo.orm import AccessError, Environment
from tests.test_promocoes_brinde_admissao import _cenario_admissao


def _dados():
    # Dados artificiais para validar o contrato, não recomendação tributária.
    return {"natureza": "REMESSA TESTE", "cfop": "5910", "valor_unitario": "8.20",
            "fundamento": "Somente cenário sintético, sem emissão",
            "icms": {"cst": "102", "orig": "0"},
            "pis": {"cst": "08"}, "cofins": {"cst": "08"}, "ipi": None, "ibscbs": None}


def _norm(dados, **kw):
    return F.normalizar(dados, **{"crt": 1, "uf_origem": "RO", "uf_destino": "RO",
                                "ind_ie": 9, "ind_final": True, **kw})


def test_minuta_exige_parametros_explicitos_e_rejeita_dados_incompativeis():
    d = _dados()
    assert _norm(d)["valor_unitario"] == "8.2"
    for alteracao in ({"valor_unitario": "0"}, {"valor_unitario": "NaN"}, {"valor_unitario": "1.0000001"},
                      {"cfop": "5102"}, {"cfop": "6910"}, {"icms": {"cst": "00", "orig": "0"}},
                      {"ipi": {}}, {"fundamento": ""}, {"pis": {"cst": "01"}}):
        with pytest.raises(ValueError):
            _norm({**d, **alteracao})
    with pytest.raises(ValueError):
        _norm({k: v for k, v in d.items() if k != "cofins"})
    with pytest.raises(ValueError):
        _norm(d, crt=3)
    with pytest.raises(ValueError):
        _norm(d, uf_destino="AC")
    assert _norm({**d, "cfop": "6910"}, uf_destino="AC", ind_ie=1, ind_final=False)["cfop"] == "6910"


def test_regime_normal_exige_grupos_explicitos_sem_converter_icms_da_venda():
    d = {**_dados(), "icms": {"cst": "20", "orig": "0", "mod_bc": "3", "base_unitaria": "4.1",
                            "aliquota": "10", "reducao_base": "50"},
         "ibscbs": {"cst": "000", "c_class_trib": "000001", "base_unitaria": "8.2",
                    "ibs_uf": ".1", "ibs_mun": "0", "cbs": ".9"}}
    assert _norm(d, crt=3)["ibscbs"]["ibs_uf"] == "0.1"
    for g in (None, {**d["ibscbs"], "ibs_uf": "-1"}, {**d["ibscbs"], "c_class_trib": "200001"}):
        with pytest.raises(ValueError):
            _norm({**d, "ibscbs": g}, crt=3)


def test_versao_vigente_escopo_autoria_rls_sem_fallback(make_env):
    with make_env("A", allowed="AB") as base:
        ponto, produto, _, _, _, _ = _cenario_admissao(base)
        # Ambiente sintético: empresa explicitamente no Simples.
        base.conn.execute("UPDATE core_company SET regime_tributario='simples' WHERE id=%s", (base.company_id,))
        uf, municipio = base.conn.execute("SELECT uf,municipio_ibge FROM core_company WHERE id=%s", (base.company_id,)).fetchone()
        admin = base.conn.execute("SELECT id FROM core_user WHERE login='admin'").fetchone()[0]
        env = Environment(base.conn, user_id=admin, company_id=base.company_id, company_ids=base.company_ids,
                          node_id=base.node_id, node_tag=base.node_tag)
        dia = clock.hoje(base)
        escopo = dict(produto=produto, ponto=ponto, uf_destino=uf, municipio_destino=municipio, ind_ie=9, ind_final=True)
        with pytest.raises(AccessError):
            F.cadastrar(base, **escopo, inicio=dia, fim=dia + timedelta(days=20), dados=_dados())
        env.apply_db_context()
        versao1 = F.cadastrar(env, **escopo, inicio=dia, fim=dia + timedelta(days=20), dados=_dados())
        assert F.minuta_vigente(env, **escopo, dia=dia)["id"] == str(versao1)
        versao2 = F.cadastrar(env, **escopo, inicio=dia + timedelta(days=1), fim=dia + timedelta(days=2),
                             dados={**_dados(), "valor_unitario": "9"})
        row = F.minuta_vigente(env, **escopo, dia=dia + timedelta(days=1))
        assert row["id"] == str(versao2)
        assert row["dados"]["valor_unitario"] == "9" and row["responsavel"] == str(admin)
        with pytest.raises(ValueError, match="Sem minuta"):
            F.minuta_vigente(env, **escopo, dia=dia + timedelta(days=2))
        with pytest.raises(ValueError, match="Sem minuta"):
            F.minuta_vigente(env, **{**escopo, "ind_ie": 1}, dia=dia)
        # Sem política UPDATE/DELETE, não muda nem apaga mesmo como admin ERP.
        cur = env.conn.execute("UPDATE estoque_brinde_config_fiscal SET dados='{}' WHERE id=%s", (versao1,))
        assert cur.rowcount == 0
        assert F.minuta_vigente(env, **escopo, dia=dia)["dados"]["valor_unitario"] == "8.2"
        b = next(c for c in env.company_ids if c != env.company_id)
        eb = Environment(env.conn, user_id=admin, company_id=b, company_ids=[b])
        eb.apply_db_context()
        assert not eb.conn.execute("SELECT id FROM estoque_brinde_config_fiscal WHERE id=%s", (versao1,)).fetchone()
        with pytest.raises(ValueError, match="Ponto"):
            F.minuta_vigente(eb, **escopo, dia=dia)
        # Prova RLS de escrita com identidade de outro operador, ainda que o
        # chamador tente contornar a função Python.
        env.apply_db_context()
        with pytest.raises(InsufficientPrivilege), env.conn.transaction():
            env.conn.execute(
                "INSERT INTO estoque_brinde_config_fiscal(company_id,produto_id,ponto_id,uf_origem,uf_destino,"
                "municipio_origem,municipio_destino,crt,ind_ie,ind_final,inicio,fim,dados,responsavel_id) "
                "VALUES(%s,%s,%s,%s,%s,%s,%s,1,9,true,%s,%s,'{}',%s)",
                (env.company_id, produto, ponto, uf, uf, municipio, municipio, dia + timedelta(days=3), dia + timedelta(days=4), uuid4()))
        assert env.conn.execute("SELECT count(*) FROM estoque_brinde_config_fiscal").fetchone()[0] == 2
        assert env.conn.execute("SELECT count(*) FROM estoque_promocao_brinde WHERE produto_id=%s", (produto,)).fetchone()[0] == 0


def test_rtc_tabela_oficial_exclui_classes_de_outros_cenarios():
    from datetime import date
    d = {**_dados(), "icms": {"cst": "00", "orig": "0", "mod_bc": "3", "base_unitaria": "8.2", "aliquota": "10"},
         "ibscbs": {"cst": "000", "c_class_trib": "000001", "base_unitaria": "8.2",
                    "ibs_uf": ".1", "ibs_mun": "0", "cbs": ".9"}}
    normal = _norm(d, crt=3)
    assert F._referencia_rtc(normal, date(2026, 12, 23))["nf_e"] is True
    for classe in ("000002", "000003", "000005", "000999"):
        with pytest.raises(ValueError, match="cClassTrib"):
            F._referencia_rtc(_norm({**d, "ibscbs": {**d["ibscbs"], "c_class_trib": classe}}, crt=3),
                              date(2026, 12, 23))
    with pytest.raises(ValueError, match="Atualize"):
        F._referencia_rtc(normal, date(2027, 2, 1))


def test_aprovacao_revogacao_revisao_mesmo_dia_e_cadastro_fiscal(make_env):
    from mooduo.orm import Filter
    with make_env("A", allowed="AB") as base:
        ponto, produto, _, _, _, _ = _cenario_admissao(base)
        base.conn.execute("UPDATE core_company SET regime_tributario='simples' WHERE id=%s", (base.company_id,))
        uf, municipio = base.conn.execute("SELECT uf,municipio_ibge FROM core_company WHERE id=%s",
                                         (base.company_id,)).fetchone()
        admin = base.conn.execute("SELECT id FROM core_user WHERE login='admin'").fetchone()[0]
        env = Environment(base.conn, user_id=admin, company_id=base.company_id, company_ids=base.company_ids,
                          node_id=base.node_id, node_tag=base.node_tag)
        env.apply_db_context()
        dia = clock.hoje(env)
        escopo = dict(produto=produto, ponto=ponto, uf_destino=uf, municipio_destino=municipio, ind_ie=9, ind_final=True)
        cadastro = {**escopo, "inicio": dia, "fim": dia+timedelta(days=5), "dados": _dados()}
        versao1 = F.cadastrar(env, **cadastro)
        with pytest.raises(ValueError, match="não aprovada"):
            F.aprovada_vigente(env, **escopo, dia=dia)
        with pytest.raises(ValueError, match="NCM"):
            F.aprovar(env, versao1, motivo="Conferência sintética")
        ncm = env["fiscal.ncm"].search(Filter.eq("codigo", "39269090"), limit=1)
        if not ncm:
            ncm = env["fiscal.ncm"].create({"codigo": "39269090", "descricao": "NCM sintético", "company_id": env.company_id})
        env.conn.execute("UPDATE core_produto SET ncm_id=%s,origem_mercadoria='0' WHERE id=%s", (ncm.id, produto))
        id_aprov = F.aprovar(env, versao1, motivo="Conferência sintética de estrutura", cest_nao_aplicavel=True)
        snap = F.aprovada_vigente(env, **escopo, dia=dia)
        assert snap["aprovacao"] == str(id_aprov)
        assert snap["produto_fiscal"]["ncm"] == "39269090"
        env.conn.execute("UPDATE core_produto SET origem_mercadoria='1' WHERE id=%s", (produto,))
        with pytest.raises(ValueError, match="diverge"):
            F.aprovada_vigente(env, **escopo, dia=dia)
        env.conn.execute("UPDATE core_produto SET origem_mercadoria='0' WHERE id=%s", (produto,))
        assert F.aprovada_vigente(env, **escopo, dia=dia) == snap
        # Não voltar para uma versão aprovada quando a nova ainda é minuta.
        versao2 = F.cadastrar(env, **{**cadastro, "dados": {**_dados(), "valor_unitario": "9"}})
        assert F.minuta_vigente(env, **escopo, dia=dia)["revisao"] == 2
        with pytest.raises(ValueError, match="não aprovada"):
            F.aprovada_vigente(env, **escopo, dia=dia)
        with pytest.raises(ValueError, match="revisão vigente"):
            F.aprovar(env, versao1, motivo="Outro parecer")
        F.aprovar(env, versao2, motivo="Revisão do valor", cest_nao_aplicavel=True)
        assert F.aprovada_vigente(env, **escopo, dia=dia)["minuta"]["dados"]["valor_unitario"] == "9"
        rev = F.revogar(env, versao2, motivo="Revisão necessária")
        assert F.revogar(env, versao2, motivo="Repetição") == rev
        with pytest.raises(ValueError, match="revogada"):
            F.aprovada_vigente(env, **escopo, dia=dia)
        with pytest.raises(ValueError, match="já aprovada"):
            F.aprovar(env, versao2, motivo="Tentativa de reativação")
        # Prova de histórico imutável, sem alteração direta.
        assert env.conn.execute("UPDATE estoque_brinde_fiscal_evento SET motivo='mudança' WHERE id=%s", (rev,)).rowcount == 0
        assert env.conn.execute("SELECT count(*) FROM estoque_brinde_fiscal_evento WHERE company_id=%s",
                                (env.company_id,)).fetchone()[0] == 3
        b = next(c for c in env.company_ids if c != env.company_id)
        eb = Environment(env.conn, user_id=admin, company_id=b, company_ids=[b])
        eb.apply_db_context()
        with pytest.raises(AccessError):
            F.revogar(eb, versao2, motivo="Outro ambiente")
