"""QA — API limitada do sandbox (mooduo/orm/safe_api.py): filtro tipado, SafeRecords, SafeModel, SafeEnv.

O código do Studio só enxerga ``record``/``records``/``env`` por estes proxies. Os testes provam que: leitura e
escrita passam pelo ORM (empresa/RLS valem), modelos e campos internos ficam bloqueados e os limites seguram.
Casos em docs/qa/orm.md.
"""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal as D

import pytest

from mooduo.orm import Filter
from mooduo.orm.domain import DomainError
from mooduo.orm.safe_api import (DENIED_FIELDS, MAX_SEARCH, SafeEnv, SafeModel, SafeRecords, names_for,
                                 parse_domain)
from mooduo.orm.safe_eval import SandboxError, safe_eval, safe_exec


def _produto(env, sku=None, **kw):
    return env["core.produto"].create({"sku": sku or "QS-" + uuid.uuid4().hex[:6], "nome": kw.pop("nome", "Prod QA"),
                                       "preco_base": kw.pop("preco_base", D("10")), **kw})


def _nomes(env, recs, writable=False, log=None):
    return names_for(env, recs, writable=writable, log=log)


# ------------------------------------------------------------------ parse_domain (filtro tipado)
@pytest.mark.parametrize("vazio", [None, "", [], {}])
def test_deve_aceitar_todos_quando_filtro_vazio(make_env, vazio):
    with make_env("A") as env:
        assert parse_domain(vazio, env) == Filter.TRUE


def test_deve_montar_condicao_simples_e_encadear_com_and(make_env):
    with make_env("A") as env:
        _produto(env, "QD-1", preco_base=D("5"))
        _produto(env, "QD-2", preco_base=D("50"))
        M = env["core.produto"]
        simples = M.search(parse_domain(["sku", "=", "QD-1"], env, type(M)))
        assert [p.sku for p in simples] == ["QD-1"]
        # lista de listas = todas as condições valem
        ambas = M.search(parse_domain([["sku", "contém", "QD-"], ["preco_base", ">", 10]], env, type(M)))
        assert [p.sku for p in ambas] == ["QD-2"]


@pytest.mark.parametrize("op,valor,esperados", [
    ("=", 20, {"QO-2"}), ("!=", 20, {"QO-1", "QO-3"}), (">", 20, {"QO-3"}), (">=", 20, {"QO-2", "QO-3"}),
    ("<", 20, {"QO-1"}), ("<=", 20, {"QO-1", "QO-2"}),
])
def test_deve_aplicar_cada_operador_de_comparacao(make_env, op, valor, esperados):
    with make_env("A") as env:
        _produto(env, "QO-1", preco_base=D("5"))
        _produto(env, "QO-2", preco_base=D("20"))
        _produto(env, "QO-3", preco_base=D("500"))
        M = env["core.produto"]
        dom = [["sku", "contém", "QO-"], ["preco_base", op, valor]]
        assert {p.sku for p in M.search(parse_domain(dom, env, type(M)))} == esperados


def test_deve_aceitar_in_not_in_vazio_preenchido_e_ou_nao(make_env):
    with make_env("A") as env:
        _produto(env, "QI-1", gtin="7891000100103")
        _produto(env, "QI-2")
        _produto(env, "QI-3", gtin="036000291452")
        M = env["core.produto"]
        base = ["sku", "contém", "QI-"]

        def achar(*conds):
            dom = [base, *conds] if conds else base
            return {p.sku for p in M.search(parse_domain(dom, env, type(M)))}
        assert achar(["sku", "in", ["QI-1", "QI-2"]]) == {"QI-1", "QI-2"}
        assert achar(["sku", "not in", ["QI-1"]]) == {"QI-2", "QI-3"}
        assert achar(["gtin", "vazio", None]) == {"QI-2"}
        assert achar(["gtin", "preenchido", None]) == {"QI-1", "QI-3"}
        assert achar({"ou": [["sku", "=", "QI-1"], ["sku", "=", "QI-3"]]}) == {"QI-1", "QI-3"}
        assert {p.sku for p in M.search(parse_domain({"or": [["sku", "=", "QI-1"]]}, env, type(M)))} == {"QI-1"}
        nao = parse_domain([base, {"nao": ["sku", "=", "QI-1"]}], env, type(M))
        assert {p.sku for p in M.search(nao)} == {"QI-2", "QI-3"}
        nao_en = parse_domain([base, {"not": ["sku", "=", "QI-1"]}], env, type(M))
        assert {p.sku for p in M.search(nao_en)} == {"QI-2", "QI-3"}


def test_deve_resolver_placeholders_empresa_e_hoje(make_env, companies):
    with make_env("A") as env:
        assert parse_domain(["company_id", "=", "$empresa"], env) == Filter.eq("company_id", companies["A"])
        assert parse_domain(["data", "=", "$hoje"], env) == Filter.eq("data", dt.date.today())
        # dentro de in também
        assert parse_domain(["company_id", "in", ["$empresa"]], env) == Filter.in_("company_id", [companies["A"]])
        # texto comum que não é placeholder passa como está
        assert parse_domain(["nome", "=", "$outro"], env) == Filter.eq("nome", "$outro")


def test_deve_resolver_placeholders_fiscais(make_env):
    with make_env("A") as env:
        uf = parse_domain(["uf", "=", "$uf_empresa"], env)
        reg = parse_domain(["regime", "=", "$regime_grupo"], env)
        assert uf != Filter.TRUE and reg != Filter.TRUE


@pytest.mark.parametrize("dom,msg", [
    ({"foo": 1}, "filtro inválido"),
    (42, "filtro inválido"),
    ("texto", "filtro inválido"),
    (["campo", "~~", 1], "filtro inválido"),                  # operador desconhecido cai como lista de condições inválidas
    (["campo_que_nao_existe", "=", 1], "não existe"),
    (["sku", "like", "x"], "filtro inválido"),
])
def test_deve_recusar_filtro_malformado(make_env, dom, msg):
    with make_env("A") as env:
        with pytest.raises(DomainError, match=msg):
            parse_domain(dom, env, type(env["core.produto"]))


def test_deve_recusar_campo_nao_guardado_no_filtro(make_env):
    with make_env("A") as env:
        M = env["core.produto"]
        with pytest.raises(DomainError, match="não existe ou não é guardado"):
            parse_domain(["display_name", "=", "x"], env, type(M))


# ------------------------------------------------------------------ SafeRecords: leitura
def test_deve_ler_campos_simples_e_display_name(make_env):
    with make_env("A") as env:
        p = _produto(env, "QR-1", nome="Caneta")
        n = _nomes(env, p)
        assert safe_eval("record.sku", n) == "QR-1" and safe_eval("record.nome", n) == "Caneta"
        assert safe_eval("record.preco_base", n) == D("10")
        assert safe_eval("record.display_name", n) == "[QR-1] Caneta"
        assert safe_eval("record.id", n) == p.id
        assert safe_eval("str(record)", n) == "[QR-1] Caneta"


def test_deve_recusar_campo_inexistente_e_campos_proibidos(make_env):
    with make_env("A") as env:
        n = _nomes(env, _produto(env))
        with pytest.raises(SandboxError, match="não tem o campo"):
            safe_eval("record.nao_existe", n)
        assert "password_hash" in DENIED_FIELDS
        with pytest.raises(SandboxError, match="não está disponível"):
            safe_eval("record.password_hash", n)
        with pytest.raises(SandboxError, match="_"):
            safe_eval("record._records", n)


def test_deve_resolver_many2one_para_proxy_navegavel(make_env):
    with make_env("A") as env:
        n = _nomes(env, _produto(env))
        assert safe_eval("record.company_id.razao_social", n)
        assert safe_eval("len(record.company_id)", n) == 1


def test_deve_devolver_vazio_ao_ler_many2one_sem_valor(make_env):
    with make_env("A") as env:
        M = env["core.produto"]
        if "ncm_id" not in M._fields:
            pytest.skip("campo ncm_id não instalado")
        p = _produto(env)
        assert safe_eval("bool(record.ncm_id)", _nomes(env, p)) is False
        assert safe_eval("len(record.ncm_id)", _nomes(env, p)) == 0


def test_deve_ler_ids_e_tratar_recordset_vazio(make_env):
    with make_env("A") as env:
        vazio = env["core.produto"].browse([])
        n = _nomes(env, vazio)
        assert "record" not in n                                  # só existe com exatamente 1 registro
        assert safe_eval("records.ids", n) == [] and safe_eval("len(records)", n) == 0
        assert safe_eval("bool(records)", n) is False
        assert safe_eval("records.sku", n) is None                # campo de recordset vazio = None
        assert safe_eval("str(records)", n) == "core.produto(0)"


def test_deve_exigir_for_quando_ha_varios_registros(make_env):
    with make_env("A") as env:
        a, b = _produto(env, "QM-1", nome="A"), _produto(env, "QM-2", nome="B")
        recs = env["core.produto"].browse([a.id, b.id])
        n = _nomes(env, recs)
        assert "record" not in n
        with pytest.raises(SandboxError, match="há 2 registros"):
            safe_eval("records.sku", n)
        assert safe_eval("[r.sku for r in records]", n) == ["QM-1", "QM-2"]
        assert safe_eval("records.mapped('nome')", n) == ["A", "B"]
        assert safe_eval("records[1].sku", n) == "QM-2" and safe_eval("records[-1].sku", n) == "QM-2"
        assert safe_eval("records[0]['nome']", n) == "A"
        assert safe_eval("str(records)", n) == "core.produto(2)"
        assert safe_eval("records.ids", n) == [a.id, b.id]


@pytest.mark.parametrize("expr,msg", [("records[5]", "fora da lista"), ("records[-9]", "fora da lista"),
                                      ("records[1.5]", "use registros"), ("records[None]", "use registros")])
def test_deve_recusar_indice_invalido(make_env, expr, msg):
    with make_env("A") as env:
        recs = env["core.produto"].browse([_produto(env).id])
        with pytest.raises(SandboxError, match=msg):
            safe_eval(expr, _nomes(env, recs))


def test_deve_comparar_e_hashear_registros_pelo_id_e_modelo(make_env):
    with make_env("A") as env:
        a, b = _produto(env), _produto(env)
        M = env["core.produto"]
        r1, r2, r3 = SafeRecords(M.browse([a.id]), writable=False), SafeRecords(M.browse([a.id]), writable=False), \
            SafeRecords(M.browse([b.id]), writable=False)
        assert r1 == r2 and r1 != r3 and hash(r1) == hash(r2) and r1 != "x"
        assert len({r1, r2, r3}) == 2
        assert safe_eval("records == other", {"records": r1, "other": r2}) is True


def test_deve_garantir_um_registro_com_ensure_one(make_env):
    with make_env("A") as env:
        a, b = _produto(env), _produto(env)
        M = env["core.produto"]
        assert safe_eval("records.ensure_one().sku", _nomes(env, M.browse([a.id]))) == a.sku
        with pytest.raises(SandboxError, match="há 2 registros"):
            safe_eval("records.ensure_one()", _nomes(env, M.browse([a.id, b.id])))
        with pytest.raises(SandboxError, match="nenhum registro"):
            safe_eval("records.ensure_one()", _nomes(env, M.browse([])))


def test_deve_calcular_campo_derivado_nao_guardado_na_leitura(make_env):
    with make_env("A") as env:
        p = _produto(env, "QC-1", nome="Tinta")
        # display_name é computado pelo modelo; o proxy usa o valor já preenchido ou calcula
        assert safe_eval("record.display_name", _nomes(env, p)) == "[QC-1] Tinta"


# ------------------------------------------------------------------ SafeRecords: escrita
def test_deve_recusar_escrita_em_modo_leitura(make_env):
    with make_env("A") as env:
        p = _produto(env, nome="Orig")
        n = _nomes(env, p, writable=False)
        for code in ("record.write({'nome': 'x'})", "record.nome = 'x'", "record.archive()"):
            with pytest.raises(SandboxError, match="só leem dados"):
                safe_exec(code, n)
        assert env["core.produto"].browse([p.id]).nome == "Orig"


def test_deve_gravar_por_write_atribuicao_e_subscript_quando_gravavel(make_env):
    with make_env("A") as env:
        p = _produto(env, nome="Orig")
        n = _nomes(env, p, writable=True)
        safe_exec("record.write({'nome': 'Novo'})", n)
        assert env["core.produto"].browse([p.id]).nome == "Novo"
        safe_exec("record.nome = 'Outro'\nrecord['uom'] = 'kg'", _nomes(env, env["core.produto"].browse([p.id]), writable=True))
        assert env["core.produto"].browse([p.id]).nome == "Outro" and env["core.produto"].browse([p.id]).uom == "kg"


def test_deve_atualizar_a_linha_em_memoria_depois_de_gravar(make_env):
    with make_env("A") as env:
        p = _produto(env, nome="Orig")
        n = _nomes(env, p, writable=True)
        s = safe_exec("record.nome = 'Novo'\nlido = record.nome", n)
        assert s["lido"] == "Novo"
        assert p._records[0]["nome"] == "Novo"               # a linha do create() que disparou a regra também vê


@pytest.mark.parametrize("valor", [1, "x", None, [1]])
def test_deve_exigir_dicionario_no_write(make_env, valor):
    with make_env("A") as env:
        n = _nomes(env, _produto(env), writable=True)
        n["v"] = valor
        with pytest.raises(SandboxError, match="espera um dicionário"):
            safe_exec("record.write(v)", n)


def test_deve_traduzir_erro_de_validacao_do_orm_em_sandbox_error(make_env):
    with make_env("A") as env:
        n = _nomes(env, _produto(env), writable=True)
        with pytest.raises(SandboxError):
            safe_exec("record.write({'campo_que_nao_existe': 1})", n)
        # campo obrigatório vazio: o banco recusa; o código do usuário recebe uma frase, não o erro do psycopg,
        # e a transação continua utilizável (savepoint)
        with pytest.raises(SandboxError, match="não foi possível gravar"):
            safe_exec("record.write({'sku': None})", n)
        assert env.conn.execute("SELECT 1").fetchone() == (1,)
        with pytest.raises(SandboxError, match="obrigatório"):                  # o ORM já barra antes do banco
            safe_exec("env['core.produto'].create({'sku': 'X', 'nome': None})", n)
        assert env.conn.execute("SELECT 1").fetchone() == (1,)


def test_deve_arquivar_e_aceitar_registro_como_valor_de_many2one(make_env):
    with make_env("A") as env:
        p = _produto(env)
        safe_exec("record.archive()", _nomes(env, p, writable=True))
        assert env.conn.execute("SELECT deleted_at FROM core_produto WHERE id = %s", (p.id,)).fetchone()[0] is not None
        assert env["core.produto"].search_count(Filter.eq("id", p.id)) == 0          # arquivado some das buscas
        # registro único vira id; recordset vazio vira None
        q = _produto(env)
        n = _nomes(env, q, writable=True)
        safe_exec("record.write({'company_id': record.company_id})", n)
        assert env["core.produto"].browse([q.id]).company_id == q.company_id


# ------------------------------------------------------------------ SafeModel e SafeEnv
@pytest.mark.parametrize("modelo", ["core.user", "core.node", "core.user_company", "sync.outbox", "studio.module",
                                    "settings.geral"])
def test_deve_bloquear_modelos_internos(make_env, modelo):
    with make_env("A") as env:
        with pytest.raises(SandboxError, match="não está disponível"):
            safe_eval(f"env['{modelo}'].search()", _nomes(env, env["core.produto"].browse([])))
        with pytest.raises(SandboxError, match="não está disponível"):
            SafeModel(env, modelo, writable=True)


def test_deve_recusar_modelo_desconhecido_e_chave_nao_texto(make_env):
    with make_env("A") as env:
        n = _nomes(env, env["core.produto"].browse([]))
        with pytest.raises(SandboxError, match="modelo desconhecido"):
            safe_eval("env['nao.existe']", n)
        with pytest.raises(SandboxError, match="use env"):
            safe_eval("env[5]", n)
        with pytest.raises(SandboxError, match="não existe em env"):
            safe_eval("env['core.produto'].unlink", n)


def test_deve_buscar_contar_e_navegar_pelo_env(make_env):
    with make_env("A") as env:
        for i in range(3):
            _produto(env, f"QE-{i}", preco_base=D(str(i * 10)))
        n = _nomes(env, env["core.produto"].browse([]))
        achados = safe_eval("env['core.produto'].search([['sku', 'contém', 'QE-']], order='sku')", n)
        assert isinstance(achados, SafeRecords) and len(achados) == 3
        assert safe_eval("env['core.produto'].search_count([['sku', 'contém', 'QE-']])", n) == 3
        assert safe_eval("[r.sku for r in env['core.produto'].search([['sku', 'contém', 'QE-']], 2, 'sku')]", n) \
            == ["QE-0", "QE-1"]
        assert safe_eval("env['core.produto'].search_count()", n) >= 3
        assert safe_eval("len(env['core.produto'].search(limit=1))", n) == 1


def test_deve_limitar_busca_a_mil_e_minimo_um(make_env):
    with make_env("A") as env:
        m = SafeModel(env, "core.produto", writable=False)
        assert MAX_SEARCH == 1000
        _produto(env)
        assert len(m._search(None, limit=0)) >= 1             # 0 vira o padrão (80)
        assert len(m._search(None, limit=-5)) == 1            # negativo vira 1
        assert len(m._search(None, limit=10**9)) <= 1000


def test_deve_traduzir_erro_de_busca_com_ordem_invalida(make_env):
    with make_env("A") as env:
        with pytest.raises(SandboxError):
            safe_eval("env['core.produto'].search(order='campo_inexistente')", _nomes(env, env["core.produto"].browse([])))


def test_deve_buscar_por_id_com_browse_e_recusar_id_invalido(make_env):
    with make_env("A") as env:
        p = _produto(env)
        n = _nomes(env, env["core.produto"].browse([]))
        n["pid"] = str(p.id)
        assert safe_eval("env['core.produto'].browse(pid).sku", n) == p.sku
        assert safe_eval("len(env['core.produto'].browse([pid]))", n) == 1
        with pytest.raises(SandboxError, match="id inválido"):
            safe_eval("env['core.produto'].browse('nao-e-uuid')", n)


def test_deve_criar_registro_so_quando_gravavel(make_env):
    with make_env("A") as env:
        vazio = env["core.produto"].browse([])
        with pytest.raises(SandboxError, match="não criam registros"):
            safe_exec("env['core.produto'].create({'sku': 'X', 'nome': 'Y'})", _nomes(env, vazio, writable=False))
        n = _nomes(env, vazio, writable=True)
        s = safe_exec("novo = env['core.produto'].create({'sku': 'QCR-1', 'nome': 'Criado'})\nnome = novo.nome", n)
        assert s["nome"] == "Criado"
        assert env["core.produto"].search_count(Filter.eq("sku", "QCR-1")) == 1
        with pytest.raises(SandboxError, match="espera um dicionário"):
            safe_exec("env['core.produto'].create(['x'])", n)
        with pytest.raises(SandboxError):
            safe_exec("env['core.produto'].create({'nome': 'sem sku'})", n)


def test_deve_expor_empresa_ativa_no_env(make_env, companies):
    with make_env("A") as env:
        n = _nomes(env, env["core.produto"].browse([]))
        assert safe_eval("env.company_id", n) == companies["A"]
        assert safe_eval("env.company.id", n) == companies["A"]
        with pytest.raises(SandboxError, match="env.conn não existe"):
            safe_eval("env.conn", n)


def test_deve_isolar_busca_do_sandbox_por_empresa(make_env, companies):
    with make_env("A") as env:
        _produto(env, "QISO-A")
    with make_env("B") as env:
        n = _nomes(env, env["core.produto"].browse([]))
        assert safe_eval("env['core.produto'].search_count([['sku', '=', 'QISO-A']])", n) == 0


def test_deve_registrar_log_com_limites_de_quantidade_e_tamanho(make_env):
    with make_env("A") as env:
        log: list = []
        n = _nomes(env, env["core.produto"].browse([]), writable=True, log=log)
        safe_exec("log('a', 1, None)\nlog('x' * 900)", n)
        assert log[0] == "a 1 None" and len(log[1]) == 500
        safe_exec("for i in range(80):\n    log(i)", n)
        assert len(log) == 50                                      # nunca passa de 50 linhas


def test_nao_deve_oferecer_log_quando_nao_pedido(make_env):
    with make_env("A") as env:
        n = _nomes(env, env["core.produto"].browse([]))
        assert "log" not in n
        with pytest.raises(SandboxError, match="nome desconhecido"):
            safe_eval("log('x')", n)


def test_deve_construir_safeenv_diretamente(make_env, companies):
    with make_env("A") as env:
        se = SafeEnv(env, writable=False)
        assert se._safe_get("company_id") == companies["A"]
        assert isinstance(se._safe_item("core.produto"), SafeModel)
