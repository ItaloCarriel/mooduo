"""Automação como no Odoo: ações do servidor (várias ações), regras de automação e ações programadas."""

from __future__ import annotations

import datetime as dt

import pytest

from mooduo.addons.mooduo_studio import actions as A
from mooduo.addons.mooduo_studio import automacao as AU
from mooduo.addons.mooduo_studio import models as S
from tests.test_studio import _module, _produto


@pytest.fixture(autouse=True)
def _reload_registry(conn):
    S.load(conn)
    yield
    conn.rollback()
    S.load(conn)
    A._cache["rows"] = None
    AU._cache.update(auto=None, cron=None)


def _campos(env, m):
    S.add_field(env, module=m, model="core.produto", label="Nota", ttype="char")
    S.add_field(env, module=m, model="core.produto", label="Contador", ttype="integer")


def _acao(env, m, nome, **kw):
    kw.setdefault("assignments", "x_nota = 'x'")
    return A.save_action(env, module=m, name=nome, model="core.produto", kind=kw.pop("kind", "atualizar"),
                         binding=False, **kw)


def _p(env, pid):
    return env["core.produto"].browse([pid])


# --------------------------------------------------------------------------- ação do servidor: várias ações
def test_varias_acoes_rodam_em_ordem_sobre_os_mesmos_registros(make_env):
    with make_env("A") as env:
        m = _module(env)
        _campos(env, m)
        a1 = _acao(env, m, "Marcar", assignments="x_nota = 'primeira'")
        a2 = _acao(env, m, "Contar", assignments="x_contador = 7")
        a3 = _acao(env, m, "Concluir", assignments="x_nota = record.x_nota + ' e segunda'")
        v = A.save_action(env, module=m, name="Tudo", model="core.produto", kind="varias", binding=True,
                          child_ids=[a1, a2, a3])
        p = _produto(env, "VAR-1")
        act = next(a for a in A.actions(env.conn) if a["id"] == v)
        assert act["child_ids"] == [a1, a2, a3]
        assert A.run_action(env, act, env["core.produto"].browse([p.id]), manual=True)["n"] == 1
        assert _p(env, p.id).x_nota == "primeira e segunda" and _p(env, p.id).x_contador == 7


def test_varias_acoes_exigem_filhas_do_mesmo_modelo_e_sem_ciclo(make_env):
    with make_env("A") as env:
        m = _module(env)
        _campos(env, m)
        a1 = _acao(env, m, "Uma")
        outra = A.save_action(env, module=m, name="Cliente", model="core.parceiro", kind="atualizar", binding=False,
                              assignments="nome = 'x'")
        with pytest.raises(S.StudioError, match="pelo menos|Escolha as ações"):
            A.save_action(env, module=m, name="Vazia", model="core.produto", kind="varias")
        with pytest.raises(S.StudioError, match="outro cadastro"):
            A.save_action(env, module=m, name="Mista", model="core.produto", kind="varias", child_ids=[a1, outra])
        v = A.save_action(env, module=m, name="V1", model="core.produto", kind="varias", child_ids=[a1])
        w = A.save_action(env, module=m, name="V2", model="core.produto", kind="varias", child_ids=[v])
        with pytest.raises(S.StudioError, match="círculo|a si mesma"):
            A.save_action(env, module=m, name="V1", model="core.produto", kind="varias", child_ids=[w], action_id=v)
        with pytest.raises(S.StudioError, match="a si mesma"):
            A.save_action(env, module=m, name="V1", model="core.produto", kind="varias", child_ids=[v], action_id=v)


def test_acao_em_uso_nao_pode_ser_removida(make_env):
    with make_env("A") as env:
        m = _module(env)
        _campos(env, m)
        a1 = _acao(env, m, "Usada")
        AU.save_automation(env, module=m, name="Regra", model="core.produto", trigger="ao_criar", action_ids=[a1])
        with pytest.raises(S.StudioError, match="usada por: Regra"):
            A.delete_action(env, a1)


# --------------------------------------------------------------------------- regras de automação
def test_regras_ao_criar_ao_alterar_e_ao_criar_ou_alterar(make_env):
    with make_env("A") as env:
        m = _module(env)
        _campos(env, m)
        a_criar = _acao(env, m, "Criou", assignments="x_nota = 'criado'")
        a_alt = _acao(env, m, "Mudou", assignments="x_contador = (record.x_contador or 0) + 1")
        a_ambas = _acao(env, m, "Ambas", assignments="x_nota = (record.x_nota or '') + '!'")
        AU.save_automation(env, module=m, name="R1", model="core.produto", trigger="ao_criar", action_ids=[a_criar])
        AU.save_automation(env, module=m, name="R2", model="core.produto", trigger="ao_alterar", action_ids=[a_alt],
                           trigger_fields=["nome"])
        p = _produto(env, "RGR-1")
        assert _p(env, p.id).x_nota == "criado" and not _p(env, p.id).x_contador
        p.write({"preco_base": "9"})                     # outro campo: não dispara (Quando mudar = nome)
        assert not _p(env, p.id).x_contador
        p.write({"nome": "outro"})
        assert _p(env, p.id).x_contador == 1
        AU.save_automation(env, module=m, name="R3", model="core.produto", trigger="ao_criar_ou_alterar",
                           action_ids=[a_ambas])
        q = _produto(env, "RGR-2")
        # criar dispara R1 e R3; o write de R1 dispara R3 de novo (como no Odoo, uma regra enxerga as mudanças da outra)
        assert _p(env, q.id).x_nota.startswith("criado!")
        antes = len(_p(env, q.id).x_nota)
        q.write({"nome": "z"})
        assert len(_p(env, q.id).x_nota) > antes


def test_regra_antes_da_atualizacao_e_aplicar_em(make_env):
    with make_env("A") as env:
        m = _module(env)
        _campos(env, m)
        a = _acao(env, m, "Barato para caro", assignments="x_nota = 'subiu'")
        # só quando o preço ERA até 10 e DEPOIS ficou acima de 100
        AU.save_automation(env, module=m, name="Subiu", model="core.produto", trigger="ao_alterar", action_ids=[a],
                           pre_domain=[["preco_base", "<=", 10]], domain=[["preco_base", ">", 100]])
        barato, caro = _produto(env, "PRE-1", preco_base="5"), _produto(env, "PRE-2", preco_base="50")
        barato.write({"preco_base": "200"})
        caro.write({"preco_base": "300"})            # já passava de 10: pré-filtro não bate
        assert _p(env, barato.id).x_nota == "subiu" and not _p(env, caro.id).x_nota
        o = _produto(env, "PRE-3", preco_base="5")
        o.write({"preco_base": "20"})                # pré ok, mas "Aplicar em" não
        assert not _p(env, o.id).x_nota


def test_regra_ao_arquivar(make_env):
    with make_env("A") as env:
        m = _module(env)
        _campos(env, m)
        a = _acao(env, m, "Arquivou", assignments="x_nota = 'arquivado'")
        AU.save_automation(env, module=m, name="Arq", model="core.produto", trigger="ao_arquivar", action_ids=[a])
        p = _produto(env, "ARQ-1")
        p.archive()
        row = env.conn.execute("SELECT x_nota FROM core_produto WHERE id=%s", (p.id,)).fetchone()
        assert row[0] == "arquivado"


def test_regra_valida_o_que_o_usuario_escolheu(make_env):
    with make_env("A") as env:
        m = _module(env)
        _campos(env, m)
        a = _acao(env, m, "Qualquer")
        with pytest.raises(S.StudioError, match="pelo menos uma ação"):
            AU.save_automation(env, module=m, name="Sem ação", model="core.produto", trigger="ao_criar", action_ids=[])
        with pytest.raises(S.StudioError, match="só valem para"):
            AU.save_automation(env, module=m, name="X", model="core.produto", trigger="ao_criar", action_ids=[a],
                               pre_domain=[["preco_base", ">", 1]])
        with pytest.raises(S.StudioError, match="campo de data"):
            AU.save_automation(env, module=m, name="T", model="core.produto", trigger="por_tempo", action_ids=[a],
                               time_field="nome")
        with pytest.raises(Exception, match="não existe"):
            AU.save_automation(env, module=m, name="F", model="core.produto", trigger="ao_criar", action_ids=[a],
                               domain=[["senha", "=", 1]])
        with pytest.raises(S.StudioError, match="não existe"):
            AU.save_automation(env, module=m, name="Q", model="core.produto", trigger="ao_alterar", action_ids=[a],
                               trigger_fields=["zzz"])


def test_regra_por_tempo_dispara_na_janela_e_so_uma_vez(make_env, conn, monkeypatch):
    with make_env("A") as env:
        m = _module(env)
        S.add_field(env, module=m, model="core.produto", label="Vence em", ttype="datetime")
        S.add_field(env, module=m, model="core.produto", label="Nota", ttype="char")
        a = _acao(env, m, "Vencido", assignments="x_nota = 'vencido'")
        agora = dt.datetime(2026, 11, 17, 12, 0, tzinfo=dt.timezone.utc)
        auto = AU.save_automation(env, module=m, name="Venceu", model="core.produto", trigger="por_tempo",
                                  action_ids=[a], time_field="x_vence_em", delay_number=2, delay_unit="horas",
                                  delay_direction="depois")
        env.conn.execute("UPDATE studio_automation SET last_run=%s WHERE id=%s", (agora - dt.timedelta(hours=1), auto))
        AU._cache["auto"] = None
        # vence_em + 2h cai entre 11:00 e 12:00  =>  vence_em entre 09:00 e 10:00
        dentro = _produto(env, "TMP-1", x_vence_em=agora - dt.timedelta(hours=2, minutes=30))
        dentro2 = _produto(env, "TMP-4", x_vence_em=agora - dt.timedelta(hours=2, minutes=15))
        monkeypatch.setattr(AU, "MAX_RECORDS", 1)
        fora_antes = _produto(env, "TMP-2", x_vence_em=agora - dt.timedelta(hours=5))
        fora_depois = _produto(env, "TMP-3", x_vence_em=agora - dt.timedelta(minutes=30))
        env.conn.execute("UPDATE core_produto SET x_nota=NULL")
        n = AU.run_time_automations(env.conn, now=agora, company_ids=[env.company_id])
        assert n == 2
        assert _p(env, dentro.id).x_nota == _p(env, dentro2.id).x_nota == "vencido"
        assert not _p(env, fora_antes.id).x_nota and not _p(env, fora_depois.id).x_nota
        assert AU.run_time_automations(env.conn, now=agora, company_ids=[env.company_id]) == 0   # janela já consumida


# --------------------------------------------------------------------------- ações programadas
def test_intervalos_de_tempo():
    base = dt.datetime(2026, 1, 31, 8, 0, tzinfo=dt.timezone.utc)
    assert AU.add_interval(base, 90, "minutos") == base + dt.timedelta(minutes=90)
    assert AU.add_interval(base, 1, "meses").date() == dt.date(2026, 2, 28)     # fim de mês não estoura
    assert AU.add_interval(base, 2, "semanas") == base + dt.timedelta(weeks=2)
    agora = base + dt.timedelta(days=3, hours=1)
    assert AU.next_after(base, 1, "dias", agora) == base + dt.timedelta(days=4)  # não acumula atrasos


def test_acao_programada_roda_quando_vence_e_avanca_a_proxima(make_env, conn):
    with make_env("A") as env:
        m = _module(env)
        _campos(env, m)
        a = _acao(env, m, "Zerar", assignments="x_nota = 'rodou'")
        agora = dt.datetime(2026, 11, 17, 12, 0, tzinfo=dt.timezone.utc)
        cid = AU.save_cron(env, module=m, name="Zerar de hora em hora", action_id=a, company_id=env.company_id,
                           interval_number=1, interval_type="horas", next_run=agora - dt.timedelta(minutes=5))
        p = _produto(env, "CRN-1")
        env.conn.execute("UPDATE core_produto SET x_nota=NULL")
        res = AU.run_due_crons(env.conn, now=agora)
        assert res and all(r["status"] == "ok" for _n, r in res) and res[-1][1]["n"] >= 1
        assert _p(env, p.id).x_nota == "rodou"
        c = next(c for c in AU.crons(env.conn) if c["id"] == cid)
        assert c["last_status"] == "ok" and c["last_run"] == agora and c["next_run"] == agora + dt.timedelta(minutes=55)
        assert AU.run_cron(env.conn, cid, now=agora)["status"] == "ignorada"
        assert AU.run_due_crons(env.conn, now=agora) == []      # ainda não venceu de novo


def test_acao_programada_que_falha_desfaz_a_execucao_e_guarda_o_erro(make_env):
    with make_env("A") as env:
        m = _module(env)
        _campos(env, m)
        a = A.save_action(env, module=m, name="Quebra", model="core.produto", kind="codigo", binding=False,
                          code="for r in records:\n    r.x_nota = 'parcial'\nx = 1 / 0")
        agora = dt.datetime(2026, 11, 17, 12, 0, tzinfo=dt.timezone.utc)
        cid = AU.save_cron(env, module=m, name="Falha", action_id=a, company_id=env.company_id, interval_type="dias",
                           next_run=agora)
        p = _produto(env, "CRN-2")
        r = AU.run_cron(env.conn, cid, now=agora)
        assert r["status"] == "erro" and r["erro"]
        assert not _p(env, p.id).x_nota                       # nada da execução ficou gravado
        c = next(c for c in AU.crons(env.conn) if c["id"] == cid)
        assert c["last_status"] == "erro" and c["last_error"] and c["next_run"] == agora + dt.timedelta(days=1)


def test_executar_agora_nao_mexe_na_proxima_execucao(make_env):
    with make_env("A") as env:
        m = _module(env)
        _campos(env, m)
        a = _acao(env, m, "Marcar", assignments="x_nota = 'manual'")
        futuro = dt.datetime(2030, 1, 1, tzinfo=dt.timezone.utc)
        cid = AU.save_cron(env, module=m, name="Futura", action_id=a, company_id=env.company_id, next_run=futuro)
        p = _produto(env, "CRN-3")
        assert AU.run_cron(env.conn, cid, forced=True)["status"] == "ok"
        assert _p(env, p.id).x_nota == "manual"
        c = next(c for c in AU.crons(env.conn) if c["id"] == cid)
        assert c["next_run"] == futuro and c["last_run"] is not None


def test_acao_programada_roda_so_na_empresa_escolhida(make_env, companies):
    with make_env("A", allowed="AB") as env:
        m = _module(env)
        _campos(env, m)
        a = _acao(env, m, "Marcar", assignments="x_nota = 'so A'")
        cid = AU.save_cron(env, module=m, name="Só A", action_id=a, company_id=companies["A"])
        env["core.produto"].create({"nome": "da A", "sku": "EMP-A", "company_id": companies["A"]})
        env["core.produto"].create({"nome": "da B", "sku": "EMP-B", "company_id": companies["B"]})
        env.conn.execute("UPDATE core_produto SET x_nota=NULL")
        AU.run_cron(env.conn, cid, forced=True)
        env.apply_db_context()        # a execução trabalha só na empresa dela; aqui voltamos a enxergar A e B
        notas = dict(env.conn.execute("SELECT sku, x_nota FROM core_produto WHERE sku IN ('EMP-A','EMP-B')").fetchall())
        assert notas == {"EMP-A": "so A", "EMP-B": None}


def test_acao_programada_valida_e_exige_admin(make_env):
    with make_env("A") as env:
        m = _module(env)
        _campos(env, m)
        a = _acao(env, m, "Qualquer")
        with pytest.raises(S.StudioError, match="maior que zero"):
            AU.save_cron(env, module=m, name="Zero", action_id=a, company_id=env.company_id, interval_number=0)
        with pytest.raises(S.StudioError, match="nome"):
            AU.save_cron(env, module=m, name=" ", action_id=a, company_id=env.company_id)
        with pytest.raises(S.StudioError, match="Escolha a ação"):
            AU.save_cron(env, module=m, name="Sem ação", action_id=None, company_id=env.company_id)


# --------------------------------------------------------------------------- módulo padrão (sem exigir "criar módulo")
def test_modulo_padrao_e_criado_sozinho_e_acompanha_o_modelo(make_env):
    with make_env("A") as env:
        nome = S.ensure_default_module(env, "core.produto")
        assert nome == S.DEFAULT_MODULE and nome in S.installed_set(env.conn)
        assert S.ensure_default_module(env, "core.produto") == nome                     # idempotente
        frota = _module(env)                                                             # outro módulo, dono de um modelo
        modelo = S.create_model(env, module=frota, label="Veículo")
        assert frota not in S._closure(env.conn, nome)
        S.ensure_default_module(env, modelo)                                             # passa a depender do dono do modelo
        assert frota in S._closure(env.conn, nome)
        # dá para criar ação, regra e programada neste módulo sem ter criado nenhum módulo antes
        a = A.save_action(env, module=nome, name="Padrão", model=modelo, kind="codigo", code="log('ok')", binding=False)
        AU.save_automation(env, module=nome, name="Regra padrão", model=modelo, trigger="ao_criar", action_ids=[a])
        AU.save_cron(env, module=nome, name="Cron padrão", action_id=a, company_id=env.company_id)


# --------------------------------------------------------------------------- visões: edição direta e herdada sem exigir módulo
def test_edicao_direta_de_visao_de_arquivo_e_restaurar(make_env):
    from mooduo import views as V

    xml_id = "mooduo_clientes.grupo_form"
    with make_env("A") as env:
        original = next(v for v in V.all_views(env.conn) if v.xml_id == xml_id)
        assert not original.modified
        nova = original.arch.replace("<form", "<form data-editado=\"1\"", 1) if "<form" in original.arch else None
        assert nova is not None
        S.save_view_override(env, xml_id, nova)
        editada = next(v for v in V.all_views(env.conn) if v.xml_id == xml_id)
        assert editada.modified and editada.source == "arquivo" and "data-editado" in editada.arch
        assert "data-editado" in V.to_string(V.resolve(env.conn, "clientes.grupo", "form")[0])  # a tela usa a edição
        # a edição é validada como qualquer visão: campo inexistente é recusado e nada é gravado
        with pytest.raises(V.ViewError, match="nao_existe|não existe"):
            S.save_view_override(env, xml_id, original.arch.replace("</sheet>", "<field name='nao_existe'/></sheet>", 1))
        assert "data-editado" in next(v for v in V.all_views(env.conn) if v.xml_id == xml_id).arch
        S.restore_view_override(env, xml_id)
        assert next(v for v in V.all_views(env.conn) if v.xml_id == xml_id).arch == original.arch
        with pytest.raises(S.StudioError, match="não foi editada"):
            S.restore_view_override(env, xml_id)
        with pytest.raises(S.StudioError, match="visões de arquivo"):
            S.save_view_override(env, "mooduo_x_nao_existe.form", "<form/>")


def test_regra_temporal_que_falha_nao_confirma_janela(make_env):
    with make_env("A") as env:
        m = _module(env)
        S.add_field(env, module=m, model="core.produto", label="Vence em", ttype="datetime")
        _campos(env, m)
        action = A.save_action(env, module=m, name="Falha temporal", model="core.produto",
                               kind="codigo", binding=False,
                               code="for r in records:\n    r.x_nota = 'parcial'\nx = 1 / 0")
        agora = dt.datetime(2027, 1, 8, 12, tzinfo=dt.timezone.utc)
        regra = AU.save_automation(env, module=m, name="Regra falha", model="core.produto",
                                   trigger="por_tempo", action_ids=[action], time_field="x_vence_em")
        antes = agora - dt.timedelta(hours=1)
        env.conn.execute("UPDATE studio_automation SET last_run=%s WHERE id=%s", (antes, regra))
        item = _produto(env, "TMP-ERRO", x_vence_em=agora - dt.timedelta(minutes=30))
        assert AU.run_time_automations(env.conn, now=agora, company_ids=[env.company_id]) == 0
        assert not _p(env, item.id).x_nota
        assert env.conn.execute("SELECT last_run FROM studio_automation WHERE id=%s", (regra,)).fetchone()[0] == antes

def test_exporta_cron_e_regra_sem_ativar_ou_exportar_estado(make_env, companies):
    import yaml

    with make_env("A") as env:
        modulo = _module(env)
        _campos(env, modulo)
        primeira = _acao(env, modulo, "Primeira")
        segunda = _acao(env, modulo, "Segunda")
        cid = AU.save_cron(env, module=modulo, name="Cron da empresa", action_id=segunda, company_id=companies["A"],
                           interval_number=2, interval_type="dias", active=True)
        rid = AU.save_automation(env, module=modulo, name="Regra por data", model="core.produto", trigger="por_tempo",
                                 action_ids=[segunda, primeira], domain=[["preco_base", ">", 0]],
                                 time_field="local_created_at", delay_number=0, active=True)
        env.conn.execute("UPDATE studio_cron SET last_error='nao publicar', last_status='erro' WHERE id=%s", (cid,))
        texto = S.export_yaml(env.conn, modulo)
        dados = yaml.safe_load(texto)["studio"]
        cron, regra = dados["scheduled_actions"][0], dados["automation_rules"][0]
        assert cron == {"name": "Cron da empresa",
                        "action": {"module": modulo, "model": "core.produto", "name": "Segunda"},
                        "interval_number": 2, "interval_type": "dias", "priority": 5,
                        "active": False, "requires_company_selection": True}
        assert [ac["name"] for ac in regra["actions"]] == ["Segunda", "Primeira"]
        assert regra["active"] is False and regra["delay_number"] == 0
        assert regra["domain"] == [["preco_base", ">", 0]]
        for segredo in (str(cid), str(rid), str(companies["A"]), "nao publicar", "last_run", "next_run"):
            assert segredo not in texto
        assert env.conn.execute("SELECT active FROM studio_cron WHERE id=%s", (cid,)).fetchone()[0]
        assert env.conn.execute("SELECT active FROM studio_automation WHERE id=%s", (rid,)).fetchone()[0]
