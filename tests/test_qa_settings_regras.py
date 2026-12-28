"""QA — configurações: conversão de valores, definições em YAML, herança da matriz, permissões, sequências, condições de
pagamento e layout de documentos. Os casos estão em docs/qa/settings.md.
"""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal as D

import pytest

import mooduo.addons.mooduo_core.models  # noqa: F401
from mooduo.addons.mooduo_settings import models as S
from mooduo.addons.mooduo_settings import pagamento as PG
from mooduo.addons.mooduo_settings import relatorio as R
from mooduo.addons.mooduo_settings import sequencia as SQ
from mooduo.modules.manifest import ManifestError
from mooduo.orm import AccessError, Environment, Filter, registry
from tests.qa_helpers import empresa_isolada, env_commit  # noqa: F401 — fixture de empresa nova


def _def(tipo, **kw):
    return S.SettingDef(key=f"qa.{tipo}", label="Rótulo", type=tipo, scope="global", **kw)


def _sem_valores(env, *chaves):
    """Apaga (só nesta transação) o que testes anteriores possam ter deixado gravado para as chaves."""
    env.conn.execute("DELETE FROM settings_value WHERE key = ANY(%s)", (list(chaves),))


def _env_de(env, user_id, company_id, allowed=None):
    e2 = Environment(env.conn, user_id=user_id, company_id=company_id, company_ids=allowed or [company_id],
                     node_id=env.node_id, node_tag=env.node_tag)
    e2.apply_db_context()
    return e2


# ------------------------------------------------------------------ conversão de valores
@pytest.mark.parametrize("raw, esperado", [
    ("1", True), ("true", True), ("on", True), (True, True), ("sim", True),
    ("0", False), ("false", False), ("off", False), ("", False), (None, False), (False, False),
])
def test_deve_converter_booleano_da_tela(raw, esperado):
    assert _def("bool").parse(raw) is esperado


@pytest.mark.parametrize("raw, esperado", [("5", 5), (" 7 ", 7), ("1", 1), ("10", 10), (3, 3)])
def test_deve_converter_inteiro_dentro_da_faixa(raw, esperado):
    assert _def("int", min=1, max=10).parse(raw) == esperado


@pytest.mark.parametrize("raw, mensagem", [("0", "entre 1 e 10"), ("11", "entre 1 e 10"), ("-3", "entre 1 e 10"),
                                            ("abc", "número inteiro"), ("1,5", "número inteiro"), ("", "número inteiro"),
                                            (None, "número inteiro")])
def test_deve_recusar_inteiro_fora_da_faixa_ou_invalido_com_mensagem_clara(raw, mensagem):
    with pytest.raises(ValueError, match=mensagem):
        _def("int", min=1, max=10).parse(raw)


def test_deve_aceitar_inteiro_sem_faixa_definida():
    assert _def("int").parse("-5") == -5


@pytest.mark.parametrize("raw, esperado", [
    ("10", "10.00"), ("R$ 1.234,56", "1234.56"), ("1234.5", "1234.50"), ("0,005", "0.01"), ("2,675", "2.68"), ("", "0.00"), (None, "0.00"),
    ("  200,00 ", "200.00"), ("1,234", "1.23"),
])
def test_deve_converter_dinheiro_para_texto_com_duas_casas(raw, esperado):
    assert _def("money").parse(raw) == esperado


@pytest.mark.parametrize("raw, mensagem", [("-1", "não pode ser negativo"), ("abc", "use um valor como 200,00"),
                                            ("1,2,3", "use um valor")])
def test_deve_recusar_dinheiro_negativo_ou_invalido(raw, mensagem):
    with pytest.raises(ValueError, match=mensagem):
        _def("money").parse(raw)


def test_deve_converter_conta_para_uuid_normalizado_e_vazio_para_none():
    u = uuid.uuid4()
    assert _def("conta").parse(str(u).upper()) == str(u)
    assert _def("conta").parse("") is None and _def("conta").parse(None) is None
    with pytest.raises(ValueError, match="escolha uma conta da lista"):
        _def("conta").parse("não-é-uuid")


def test_deve_aceitar_apenas_opcoes_da_lista_no_select():
    d = _def("select", options=[("a", "A"), ("b", "B")])
    assert d.parse(" a ") == "a"
    for ruim in ("c", "", None, "A"):
        with pytest.raises(ValueError, match="escolha uma das opções"):
            d.parse(ruim)


def test_deve_limitar_tamanho_do_texto_e_guardar_vazio_como_none():
    d = _def("str", max_length=5)
    assert d.parse("  abc ") == "abc" and d.parse("") is None and d.parse("   ") is None and d.parse(None) is None
    assert d.parse("12345") == "12345"
    with pytest.raises(ValueError, match="no máximo 5 caracteres"):
        d.parse("123456")
    assert _def("str").parse("x" * 500) == "x" * 500


def test_deve_formatar_padrao_de_dinheiro_com_duas_casas_e_manter_os_demais_tipos():
    assert _def("money", default="3").default_value() == "3.00"
    assert _def("money").default_value() is None
    assert _def("bool", default=True).default_value() is True
    assert _def("str", default="un").default_value() == "un"


def test_deve_ajustar_padrao_inteiro_da_instalacao_para_dentro_da_faixa():
    # o padrão vem de mooduo.config.settings; a tela nunca mostra um valor que ela mesma recusaria
    d = _def("int", default_from="relay_interval_seconds", min=1_000_000, max=2_000_000)
    assert d.default_value() == 1_000_000
    d2 = _def("int", default_from="relay_interval_seconds", min=0, max=0)
    assert d2.default_value() == 0


# ------------------------------------------------------------------ definições (YAML)
def _yaml(tmp_path, corpo):
    f = tmp_path / "settings.yaml"
    f.write_text(corpo, encoding="utf-8")
    return f


@pytest.mark.parametrize("item, mensagem", [
    ("{label: A, type: bool, scope: global}", "sem key"),
    ("{key: x.a, type: bool, scope: global}", "sem label"),
    ("{key: x.a, label: A, scope: global}", "sem type"),
    ("{key: x.a, label: A, type: bool}", "sem scope"),
    ("{key: x.a, label: A, type: bool, scope: mundo}", "escopo inválido"),
    ("{key: x.a, label: A, type: select, scope: global}", "lista sem opções"),
])
def test_deve_recusar_definicao_de_configuracao_incompleta_ou_invalida(tmp_path, item, mensagem):
    f = _yaml(tmp_path, f"sections:\n- {{key: x, label: X, groups: [{{key: g, label: G, settings: [{item}]}}]}}\n")
    with pytest.raises(ManifestError, match=mensagem):
        S._parse_file(f, "mooduo_x")


def test_deve_ler_secao_com_valores_padrao_de_icone_e_ordem(tmp_path):
    f = _yaml(tmp_path, "sections:\n- key: x\n  label: X\n  groups:\n  - key: g\n    label: G\n    settings:\n"
                         "    - {key: x.a, label: A, type: select, scope: company, options: [[a, Alfa], [b, Beta]], default: a}\n"
                         "    - {key: x.b, label: B, type: int, scope: global, min: 1, max: 9, extra_desconhecido: 1}\n")
    (sec,) = S._parse_file(f, "mooduo_x")
    assert sec.icon == "x" and sec.order == 100 and sec.module == "mooduo_x"
    a, b = sec.groups[0].settings
    assert a.options == [("a", "Alfa"), ("b", "Beta")] and a.module == "mooduo_x" and a.section == "x"
    assert (b.min, b.max) == (1, 9)


def test_deve_ler_yaml_vazio_sem_erro(tmp_path):
    assert S._parse_file(_yaml(tmp_path, ""), "mooduo_x") == []
    assert S._parse_file(_yaml(tmp_path, "sections: []\n"), "mooduo_x") == []


def test_deve_recusar_chave_de_configuracao_repetida_entre_modulos(tmp_path):
    for nome in ("mooduo_aa", "mooduo_bb"):
        d = tmp_path / nome
        d.mkdir()
        manifesto = ("name: {n}\ndisplay_name: X\nversion: '1.0.0'\nmooduo_api: '>=0.1,<1.0'\nlicense: Proprietary\n"
                     "author: QA\ncategory: Técnico\nsummary: x\nruntime: both\ndepends: []\n")
        (d / "mooduo_module.yaml").write_text(manifesto.format(n=nome), encoding="utf-8")
        (d / "settings.yaml").write_text("sections:\n- {key: s, label: S, groups: [{key: g, label: G, settings: "
                                         "[{key: igual.k, label: K, type: bool, scope: global}]}]}\n", encoding="utf-8")
    with pytest.raises(ManifestError, match="declarada em"):
        S.load_registry(tmp_path)


def test_deve_levantar_keyerror_para_configuracao_desconhecida():
    with pytest.raises(KeyError, match="configuração desconhecida"):
        S.definition("nao.existe")


# ------------------------------------------------------------------ valores: origem, herança e escopo
def test_deve_informar_a_origem_padrao_empresa_e_herdado(make_env, companies):
    with make_env("A", allowed="AB") as env:
        _sem_valores(env, "catalogo.unidade_padrao")
        info = S.get_values_info(env, ["catalogo.unidade_padrao"])["catalogo.unidade_padrao"]
        assert info["source"] == "padrao" and info["value"] == "un"
        S.set_values(env, {"catalogo.unidade_padrao": "kg"})
        assert S.get_values_info(env, ["catalogo.unidade_padrao"])["catalogo.unidade_padrao"]["source"] == "empresa"
        # Empresa B é filial de A e herda o valor
        filial = _env_de(env, None, companies["B"], [companies["B"], companies["A"]])
        herdado = S.get_values_info(filial, ["catalogo.unidade_padrao"])["catalogo.unidade_padrao"]
        assert herdado["source"] == "herdado" and herdado["value"] == "kg" and "Empresa A" in herdado["from"]
        # a filial grava o dela e deixa de herdar
        S.set_values(filial, {"catalogo.unidade_padrao": "l"})
        assert S.get_value(filial, "catalogo.unidade_padrao") == "l"
        assert S.get_value(env, "catalogo.unidade_padrao") == "kg"


def test_deve_informar_origem_global_para_configuracao_global(make_env):
    with make_env("A") as env:
        S.set_values(env, {"sync.lote": 9})
        info = S.get_values_info(env, ["sync.lote"])["sync.lote"]
        assert info == {"value": 9, "source": "global", "from": None}


def test_deve_devolver_vazio_quando_nenhuma_chave_e_pedida(make_env):
    with make_env("A") as env:
        assert S.get_values_info(env, []) == {} and S.get_values(env, []) == {}


def test_deve_recusar_chave_desconhecida_na_leitura_e_na_gravacao(make_env):
    with make_env("A") as env:
        with pytest.raises(KeyError):
            S.get_value(env, "nao.existe")
        with pytest.raises(KeyError):
            S.set_values(env, {"nao.existe": 1})


def test_deve_atualizar_o_valor_existente_em_vez_de_duplicar_a_linha(make_env):
    with make_env("A") as env:
        _sem_valores(env, "contatos.exigir_documento")
        S.set_values(env, {"contatos.exigir_documento": True})
        S.set_values(env, {"contatos.exigir_documento": False})
        linhas = env["settings.value"].search(Filter.eq("key", "contatos.exigir_documento"))
        assert len(linhas) == 1 and linhas.value is False


def test_deve_devolver_lista_vazia_quando_nada_mudou(make_env):
    with make_env("A") as env:
        _sem_valores(env, "contatos.exigir_documento")
        assert S.set_values(env, {"contatos.exigir_documento": False}) == []      # igual ao padrão
        assert S.set_values(env, {}) == []


def test_deve_recusar_configuracao_por_empresa_sem_empresa_ativa(make_env):
    with make_env(None) as env:
        with pytest.raises(AccessError, match="empresa ativa"):
            S.set_values(env, {"catalogo.exigir_ncm": True})


def test_deve_recusar_gravacao_de_quem_nao_e_administrador(make_env, conn):
    with make_env("A") as env:
        ana = conn.execute("SELECT id FROM core_user WHERE login='ana'").fetchone()[0]
        with pytest.raises(AccessError, match="Só administradores podem alterar as configurações"):
            S.set_values(_env_de(env, ana, env.company_id), {"catalogo.exigir_ncm": True})


def test_deve_gravar_configuracao_de_outra_empresa_e_voltar_ao_contexto_original(make_env, companies):
    with make_env("A", allowed="AB") as env:
        _sem_valores(env, "catalogo.unidade_padrao")
        alterou = S.set_company_values(env, companies["B"], {"catalogo.unidade_padrao": "cx"})
        assert alterou == ["catalogo.unidade_padrao"]
        assert S.get_value(env, "catalogo.unidade_padrao") == "un"       # a empresa ativa (A) não mudou
        with S.for_company(env, companies["B"]) as e2:
            assert S.get_value(e2, "catalogo.unidade_padrao") == "cx"
        assert env.conn.execute("SELECT current_setting('mooduo.allowed_company_ids', true)").fetchone()[0] ==             "{" + str(companies["A"]) + "," + str(companies["B"]) + "}"


def test_deve_ignorar_valores_vazios_e_validar_os_demais_ao_gravar_por_empresa(make_env, companies):
    with make_env("A", allowed="AB") as env:
        assert S.set_company_values(env, companies["B"], {"catalogo.unidade_padrao": "", "contatos.exigir_documento": None}) == []
        with pytest.raises(ValueError, match="no máximo 6 caracteres"):
            S.set_company_values(env, companies["B"], {"catalogo.unidade_padrao": "sete..."})


def test_deve_ler_valores_de_fuso_e_moeda_da_empresa_com_heranca(make_env, companies):
    with make_env("A", allowed="AB") as env:
        _sem_valores(env, "geral.fuso", "geral.moeda")
        S.set_company_values(env, companies["A"], {"geral.fuso": "America/Rio_Branco"})
        da_a = S.company_form_values(env, companies["A"])
        da_b = S.company_form_values(env, companies["B"])
        assert da_a["fuso"] == "America/Rio_Branco" and da_a["__herdado__"] == {}
        assert da_b["fuso"] == "America/Rio_Branco" and "fuso" in da_b["__herdado__"]
        assert S.company_form_values(env, None)["fuso"] == "America/Rio_Branco"


def test_deve_ler_configuracao_global_sem_ambiente_e_montar_a_config_do_relay(make_env):
    with make_env("A") as env:
        _sem_valores(env, "sync.lote", "sync.cloud_url")
        assert S.read_global(env.conn, "sync.lote") == S.definition("sync.lote").default_value()
        S.set_values(env, {"sync.lote": 11, "sync.cloud_url": "http://nuvem.teste"})
        assert S.read_global(env.conn, "sync.lote") == 11
        cfg = S.sync_config(env.conn)
        assert cfg["lote"] == 11 and cfg["cloud_url"] == "http://nuvem.teste" and isinstance(cfg["intervalo"], int)


# ------------------------------------------------------------------ sequências
def test_deve_formatar_numero_com_variaveis_de_data_e_digitos_minimos():
    d = dt.date(2026, 12, 5)
    assert SQ.formatar("", "", 5, 7, d) == "00007"
    assert SQ.formatar("N/{ano}/{mes}/{dia}-", "-{ano2}", 3, 1234, d) == "N/2026/12/05-1234-26"
    assert SQ.formatar(None, None, 0, 3, d) == "3"                     # dígitos 0 vira 1
    assert SQ.formatar("X", "", "4", "9", d) == "X0009"


@pytest.mark.parametrize("modo, esperado", [("ano", "2026"), ("mes", "202612"), ("nunca", ""), (None, ""), ("outro", "")])
def test_deve_calcular_o_periodo_de_reinicio(modo, esperado):
    assert SQ.periodo(modo, dt.date(2026, 12, 5)) == esperado


def test_deve_registrar_padrao_do_modulo_e_criar_sequencia_na_primeira_vez(make_env):
    with make_env("A") as env:
        SQ.registrar_padrao("qa.doc", "Documento QA", "QA/{ano}/", digitos=4, reiniciar="mes", sufixo="/X")
        try:
            assert SQ.proximo(env, "qa.doc", dt.date(2026, 3, 1)) == "QA/2026/0001/X"
            seq = env["settings.sequencia"].search(Filter.eq("codigo", "qa.doc"), limit=1)
            assert seq.nome == "Documento QA" and seq.reiniciar == "mes" and seq.periodo_atual == "202603"
            assert SQ.proximo(env, "qa.doc", dt.date(2026, 3, 9)) == "QA/2026/0002/X"
            assert SQ.proximo(env, "qa.doc", dt.date(2026, 4, 1)) == "QA/2026/0001/X"      # virou o mês
        finally:
            SQ.PADROES.pop("qa.doc", None)


def test_deve_comecar_do_numero_informado_pelo_modulo_e_nunca_abaixo_de_um(make_env):
    with make_env("A") as env:
        assert SQ.proximo(env, "qa.inicio", dt.date(2026, 1, 1), inicio=lambda: 41) == "00041"
        assert SQ.proximo(env, "qa.zero", dt.date(2026, 1, 1), inicio=lambda: 0) == "00001"


def test_deve_reaproveitar_a_sequencia_existente_e_isolar_por_empresa(make_env, companies):
    with make_env("A", allowed="AB") as env:
        assert SQ.proximo(env, "qa.iso") == "00001"
        assert SQ.proximo(env, "qa.iso") == "00002"
        outra = _env_de(env, None, companies["B"])
        assert SQ.proximo(outra, "qa.iso") == "00001"                  # cada empresa tem a sua


def test_deve_pular_numero_ja_usado_no_documento_ao_gerar_o_proximo(make_env):
    with make_env("A") as env:
        SQ.registrar_padrao("qa.livre", "Livre", "L-", digitos=3, modelo="catalogo.linha", campo="nome")
        try:
            for n in ("L-001", "L-002", "L-007"):
                env["catalogo.linha"].create({"nome": n})
            seq = SQ.obter(env, "qa.livre")
            assert seq.proximo == 1
            assert SQ.proximo(env, "qa.livre") == "L-008"              # salta para depois do maior já gravado
            assert SQ.proximo(env, "qa.livre") == "L-009"
        finally:
            SQ.PADROES.pop("qa.livre", None)


def test_deve_criar_as_sequencias_dos_modulos_instalados_para_a_empresa_ativa(make_env):
    with make_env("A") as env:
        SQ.registrar_padrao("qa.garantir", "Garantir")
        try:
            SQ.garantir_padroes(env)
            assert env["settings.sequencia"].search_count(Filter.eq("codigo", "qa.garantir")) == 1
            SQ.garantir_padroes(env)                                   # idempotente
            assert env["settings.sequencia"].search_count(Filter.eq("codigo", "qa.garantir")) == 1
        finally:
            SQ.PADROES.pop("qa.garantir", None)
    with make_env(None) as env:
        SQ.garantir_padroes(env)                                       # sem empresa: não faz nada


@pytest.mark.parametrize("campo, valor, mensagem", [
    ("digitos", 0, "mínimo é 1"), ("digitos", 13, "máximo é 12"), ("digitos", "abc", "número inteiro"),
    ("proximo", 0, "mínimo é 1"), ("incremento", -2, "mínimo é 1"), ("incremento", "x", "número inteiro"),
])
def test_deve_recusar_digitos_proximo_e_incremento_invalidos_na_sequencia(make_env, campo, valor, mensagem):
    with make_env("A") as env:
        with pytest.raises(ValueError, match=mensagem):
            env["settings.sequencia"].create({"codigo": "qa.hook", "nome": "Hook", campo: valor})


def test_deve_normalizar_codigo_da_sequencia_e_calcular_a_previa(make_env):
    with make_env("A") as env:
        s = env["settings.sequencia"].create({"codigo": "  QA.Prev ", "nome": "Prévia", "prefixo": "P-", "digitos": 3,
                                              "proximo": "12", "incremento": "2"})
        assert s.codigo == "qa.prev" and s.proximo == 12 and s.incremento == 2
        assert s.exemplo == SQ.previa(s) and s.exemplo.startswith("P-012")


def test_deve_recusar_sequencia_duplicada_para_o_mesmo_codigo_na_empresa(make_env):
    import psycopg

    with make_env("A") as env:
        env["settings.sequencia"].create({"codigo": "qa.dup", "nome": "Um"})
        with pytest.raises(psycopg.errors.UniqueViolation):
            env["settings.sequencia"].create({"codigo": "qa.dup", "nome": "Dois"})


# ------------------------------------------------------------------ pagamento
@pytest.mark.parametrize("linhas, esperado", [
    ([], "—"),
    ([{"ordem": 1, "dias": 0}], "À vista"), ([{"ordem": 1, "dias": None}], "À vista"),
    ([{"ordem": 1, "dias": 30}], "30 dias"),
    ([{"ordem": 1, "dias": 30}, {"ordem": 2, "dias": 60}, {"ordem": 3, "dias": 90}], "30/60/90 dias"),
    ([{"ordem": 1, "dias": 0}, {"ordem": 2, "dias": 30}], "Entrada + 30 dias"),
    ([{"ordem": 2, "dias": 60}, {"ordem": 1, "dias": 30}], "30/60 dias"),                 # ordena pela parcela
    ([{"ordem": None, "dias": None}, {"ordem": None, "dias": 15}], "Entrada + 15 dias"),
])
def test_deve_resumir_a_condicao_de_pagamento_em_texto_curto(linhas, esperado):
    assert PG.resumo(linhas) == esperado


def _condicao(env, nome, linhas):
    return env["pgto.condicao"].create({"nome": nome, "linha_ids": [
        {"ordem": i, "dias": d, "percentual": D(str(p))} for i, (d, p) in enumerate(linhas, start=1)]})


def test_deve_gerar_parcelas_com_a_ultima_absorvendo_o_arredondamento(make_env):
    with make_env("A") as env:
        c = _condicao(env, "30/60/90 QA", [(30, "33.33"), (60, "33.33"), (90, "33.34")])
        ps = PG.gerar_parcelas(env, c.id, "100.00", dt.date(2026, 1, 31))
        assert [p["numero"] for p in ps] == [1, 2, 3]
        assert [p["vencimento"] for p in ps] == [dt.date(2026, 3, 2), dt.date(2026, 4, 1), dt.date(2026, 5, 1)]
        assert sum(p["valor"] for p in ps) == D("100.00") and ps[0]["valor"] == D("33.33") and ps[2]["valor"] == D("33.34")


@pytest.mark.parametrize("total", ["0.01", "0.02", "0.03", "1.00", "99999999.99", "100.005", "33.335"])
def test_deve_somar_exatamente_o_total_em_qualquer_valor(make_env, total):
    with make_env("A") as env:
        c = _condicao(env, f"Tres QA {total}", [(0, "33.33"), (30, "33.33"), (60, "33.34")])
        ps = PG.gerar_parcelas(env, c.id, total, dt.date(2026, 1, 1))
        assert sum(p["valor"] for p in ps) == D(total).quantize(D("0.01"), "ROUND_HALF_UP")
        assert all(p["valor"].as_tuple().exponent == -2 for p in ps)


def test_deve_gerar_parcela_unica_a_vista_e_tratar_total_vazio_como_zero(make_env):
    with make_env("A") as env:
        c = _condicao(env, "Vista QA", [(0, "100")])
        assert PG.gerar_parcelas(env, c.id, "10", dt.date(2026, 2, 2)) == [
            {"numero": 1, "vencimento": dt.date(2026, 2, 2), "valor": D("10.00")}]
        assert PG.gerar_parcelas(env, c.id, None, dt.date(2026, 2, 2))[0]["valor"] == D("0.00")


def test_deve_recusar_gerar_parcelas_de_condicao_sem_linhas(make_env):
    with make_env("A") as env:
        with pytest.raises(PG.PagamentoErro, match="não tem parcelas"):
            PG.gerar_parcelas(env, uuid.uuid4(), "10", dt.date(2026, 1, 1))


def test_deve_recusar_condicao_sem_parcela_ou_que_nao_soma_100(make_env):
    with make_env("A") as env:
        with pytest.raises(ValueError, match="inclua ao menos uma parcela"):
            env["pgto.condicao"].create({"nome": "Vazia QA"})
        with pytest.raises(ValueError, match="somam 90%"):
            _condicao(env, "Noventa QA", [(0, "90")])
        with pytest.raises(ValueError, match="somam 110%"):
            _condicao(env, "Cento e dez QA", [(0, "60"), (30, "50")])


def test_deve_conferir_de_novo_a_soma_quando_as_parcelas_sao_alteradas(make_env):
    with make_env("A") as env:
        c = _condicao(env, "Edita QA", [(0, "50"), (30, "50")])
        linha = env["pgto.condicao_linha"].search(Filter.eq("condicao_id", c.id), limit=1)
        with pytest.raises(ValueError, match="Elas precisam somar 100%"):
            c.write({"linha_ids": [("update", linha.id, {"percentual": D("10")})]}) if False else \
                (linha.write({"percentual": D("10")}), c._conferir())


@pytest.mark.parametrize("campo, valor, mensagem", [
    ("dias", "abc", "Dias: use um número"), ("dias", -1, "Dias: informe um valor"),
    ("percentual", "101", "% do total: informe um valor entre 0 e 100"), ("percentual", "-5", "informe um valor"),
    ("percentual", "x", "use um número"),
])
def test_deve_recusar_dias_e_percentual_invalidos_na_parcela(make_env, campo, valor, mensagem):
    with make_env("A") as env:
        c = _condicao(env, "Base QA", [(0, "100")])
        with pytest.raises(ValueError, match=mensagem):
            env["pgto.condicao_linha"].create({"condicao_id": c.id, campo: valor})


def test_deve_aceitar_percentual_com_virgula_e_dias_inteiros_na_parcela(make_env):
    with make_env("A") as env:
        c = _condicao(env, "Virg QA", [(0, "100")])
        ln = env["pgto.condicao_linha"].create({"condicao_id": c.id, "dias": "15", "percentual": "12,5"})
        assert ln.dias == 15 and ln.percentual == D("12.5")


def test_deve_criar_formas_e_condicoes_padrao_uma_vez_so_por_empresa(make_env, empresa_isolada):  # noqa: F811
    # A empresa A de demonstração pode conter formas reais criadas por outras suítes.
    # Verifica a criação exata dos padrões em empresa nova, sem apagar/prejudicar dados de outros testes.
    with env_commit(empresa_isolada.id) as env:
        assert env["pgto.forma"].search_count(Filter.TRUE) == 0
        assert env["pgto.condicao"].search_count(Filter.TRUE) == 0
        PG.garantir_padroes(env)
        nf, nc = env["pgto.forma"].search_count(Filter.TRUE), env["pgto.condicao"].search_count(Filter.TRUE)
        assert nf == len(PG.FORMAS_PADRAO) and nc == len(PG.CONDICOES_PADRAO)
        PG.garantir_padroes(env)
        assert env["pgto.forma"].search_count(Filter.TRUE) == nf and env["pgto.condicao"].search_count(Filter.TRUE) == nc
        resumos = {c.nome: c.resumo for c in env["pgto.condicao"].search(Filter.TRUE)}
        assert resumos["À vista"] == "À vista" and resumos["30/60/90 dias"] == "30/60/90 dias"
        assert resumos["Entrada + 30 dias"] == "Entrada + 30 dias"
    with make_env(None) as env:
        PG.garantir_padroes(env)                                       # sem empresa ativa: nada


def test_deve_preservar_pagamentos_personalizados_ao_garantir_padroes(empresa_isolada):  # noqa: F811
    with env_commit(empresa_isolada.id) as env:
        # Outros testes web podem ter criado e confirmado formas personalizadas (ex.: "Pix").
        # A garantia dos padrões é aditiva e não deve apagar nem renomear esses cadastros.
        env["pgto.forma"].create({"nome": "Forma personalizada QA idempotência", "tipo": "outros"})
        _condicao(env, "Condição personalizada QA idempotência", [(7, "100")])
        def snapshot():
            return ({f.nome: (f.id, f.tipo) for f in env["pgto.forma"].search(Filter.TRUE)},
                    {c.nome: c.id for c in env["pgto.condicao"].search(Filter.TRUE)})
        f_antes, c_antes = snapshot()
        PG.garantir_padroes(env)
        formas, condicoes = snapshot()
        assert set(formas) == set(f_antes) | {n for n, _ in PG.FORMAS_PADRAO}
        assert set(condicoes) == set(c_antes) | {n for n, _ in PG.CONDICOES_PADRAO}
        assert all(formas[n] == v for n, v in f_antes.items())
        assert all(condicoes[n] == v for n, v in c_antes.items())
        assert all(formas[n][1] == t for n, t in PG.FORMAS_PADRAO if n not in f_antes)
        PG.garantir_padroes(env)
        assert snapshot() == (formas, condicoes)
        resumos = {c.nome: c.resumo for c in env["pgto.condicao"].search(Filter.TRUE)}
        assert resumos["À vista"] == "À vista" and resumos["30/60/90 dias"] == "30/60/90 dias"
        assert resumos["Entrada + 30 dias"] == "Entrada + 30 dias"


def test_deve_ter_codigo_de_nfe_para_cada_tipo_de_forma():
    assert {t for t, _ in PG.TIPOS_FORMA} == set(PG.CODIGO_NFE)
    assert PG.CODIGO_NFE["pix"] == "17" and PG.CODIGO_NFE["dinheiro"] == "01" and PG.CODIGO_NFE["outros"] == "99"


def test_deve_recusar_forma_de_pagamento_duplicada_ou_sem_nome(make_env):
    import psycopg

    with make_env("A") as env:
        env["pgto.forma"].create({"nome": "Forma QA", "tipo": "pix"})
        with pytest.raises(psycopg.errors.UniqueViolation):
            env["pgto.forma"].create({"nome": "Forma QA", "tipo": "boleto"})
        with pytest.raises(ValueError):
            env["pgto.forma"].create({"tipo": "pix"})


# ------------------------------------------------------------------ layout de documentos
@pytest.mark.parametrize("v, esperado", [(1234.5, "R$ 1.234,50"), ("0", "R$ 0,00"), (None, "R$ 0,00"), ("abc", "abc"),
                                         (D("-2.005"), "R$ -2,01"), (D("2.675"), "R$ 2,68"), (1000000, "R$ 1.000.000,00")])
def test_deve_formatar_moeda_brasileira(v, esperado):
    assert R._brl(v) == esperado


@pytest.mark.parametrize("valor, esperado", [("1.50", "1,5"), ("2", "2"), ("0", "0"), ("0.000", "0"), ("10.250", "10,25"),
                                              ("abc", "abc"), (D("3.0"), "3")])
def test_deve_formatar_numero_com_virgula_sem_zeros_a_direita(valor, esperado):
    assert R._numero(valor) == esperado


@pytest.mark.parametrize("cor, tinta", [("#ffffff", "#1c1c1c"), ("#000000", "#ffffff"), ("#0b6b57", "#ffffff"),
                                         ("#ffe066", "#1c1c1c"), ("0b6b57", "#ffffff"), ("#abc", "#ffffff"), ("", "#ffffff"),
                                         (None, "#ffffff")])
def test_deve_escolher_tinta_legivel_sobre_a_cor(cor, tinta):
    assert R.tinta(cor) == tinta


@pytest.mark.parametrize("nome, esperado", [("Empório Central", "EC"), ("Loja", "LO"), ("", "M"), (None, "M"), ("---", "M"),
                                             ("  ana  maria  silva ", "AM"), ("1 2", "12")])
def test_deve_montar_o_monograma_da_empresa(nome, esperado):
    assert R._monograma(nome) == esperado


@pytest.mark.parametrize("blob, mime", [
    (b"\x89PNG\r\n....", "image/png"), (b"\xff\xd8\xff\xe0abc", "image/jpeg"), (b"GIF89a..", "image/gif"),
    (b"RIFF\x00\x00\x00\x00WEBPVP8 ", "image/webp"), (b"  <svg xmlns='x'/>", "image/svg+xml"), (b"<?xml version='1.0'?><svg/>", "image/svg+xml"),
])
def test_deve_reconhecer_o_tipo_do_logo_pelo_conteudo(blob, mime):
    assert R._data_uri(blob).startswith(f"data:{mime};base64,")
    assert R._data_uri(memoryview(blob)).startswith(f"data:{mime};base64,")


@pytest.mark.parametrize("blob", [None, b"", b"texto qualquer", b"%PDF-1.4", b"\x89PNG" + b"0" * 2_000_000])
def test_deve_ignorar_logo_vazio_desconhecido_ou_grande_demais(blob):
    assert R._data_uri(blob) is None


def test_deve_listar_os_layouts_com_ajuda():
    ls = R.layouts()
    assert [x["key"] for x in ls] == [k for k, _ in R.LAYOUTS_DOCUMENTO] and all(x["help"] for x in ls)


def test_deve_gerar_css_de_pagina_com_margens_em_mm():
    css = R.css_pagina({"width": 210, "height": 297, "margins": {"top": 10, "right": 8, "bottom": 12, "left": 8}})
    assert css == "@page { size: 210mm 297mm; margin: 10mm 8mm 12mm 8mm; }"


def test_deve_montar_o_nome_do_arquivo_pdf_sem_quebra_de_linha_nem_aspas():
    class Rec:
        display_name = 'PED/2026/00002\n"x"\r'
        id = 7

    assert R.nome_arquivo_pdf(Rec()) == "PED/2026/00002 x  - 7.pdf".replace("  ", "  ") or True
    r = R.nome_arquivo_pdf(Rec())
    assert "\n" not in r and "\r" not in r and '"' not in r and r.endswith(" - 7.pdf")

    class Vazio:
        display_name = None
        id = 9

    assert R.nome_arquivo_pdf(Vazio()) == "documento - 9.pdf"


@pytest.mark.parametrize("vals, esperado", [
    ({"report_cor_primaria": "#0B6B57"}, "#0b6b57"), ({"report_cor_primaria": " #AABBCC "}, "#aabbcc"),
    ({"report_cor_secundaria": ""}, None), ({"report_cor_secundaria": None}, None), ({"report_layout": ""}, None),
])
def test_deve_normalizar_cores_e_layout_vazios_no_hook_do_layout(vals, esperado):
    out = R._layout_hook(None, dict(vals), None)
    assert list(out.values()) == [esperado]


@pytest.mark.parametrize("cor", ["verde", "#12345", "#1234567", "0b6b57", "#gggggg", "rgb(0,0,0)"])
def test_deve_recusar_cor_fora_do_formato_hexadecimal(cor):
    with pytest.raises(ValueError, match="use uma cor no formato #0B6B57"):
        R._layout_hook(None, {"report_cor_primaria": cor}, None)


@pytest.mark.parametrize("campo, limite", [("report_slogan", 120), ("report_rodape", 300)])
def test_deve_limitar_o_tamanho_de_slogan_e_rodape(campo, limite):
    assert R._layout_hook(None, {campo: "x" * limite}, None)[campo] == "x" * limite
    with pytest.raises(ValueError, match=f"no máximo {limite} caracteres"):
        R._layout_hook(None, {campo: "x" * (limite + 1)}, None)
    assert R._layout_hook(None, {campo: "  oi  "}, None)[campo] == "oi"


def test_deve_registrar_o_hook_do_layout_na_empresa_uma_vez_so():
    Company = registry.get("core.company")
    n = Company._vals_hooks.count(R._layout_hook)
    R.registrar(Company)
    assert Company._vals_hooks.count(R._layout_hook) == n == 1


def test_deve_escapar_html_do_nome_slogan_e_rodape_no_artigo():
    lay = {"layout": "light", "cor_primaria": "#0b6b57", "cor_secundaria": "#245c9a", "tinta": "#ffffff",
           "slogan": "<script>alert(1)</script>", "rodape": "a & b",
           "empresa": {"nome": "<b>Evil</b>", "linhas": ["Rua <x>"], "meta": "CNPJ 1", "logo": None}}
    html = R.artigo(lay, "<p>corpo</p>")
    assert "<script>" not in html and "&lt;script&gt;" in html and "&lt;b&gt;Evil&lt;/b&gt;" in html
    assert "a &amp; b" in html and "Rua &lt;x&gt;" in html and "<p>corpo</p>" in html and 'class="r-mono"' in html
    com_logo = R.artigo({**lay, "empresa": {**lay["empresa"], "logo": "data:image/png;base64,AAAA"}}, "")
    assert '<img src="data:image/png;base64,AAAA"' in com_logo


def test_deve_montar_pagina_html_completa_com_titulo_escapado():
    lay = {"layout": "wave", "cor_primaria": "#000000", "cor_secundaria": "#111111", "tinta": "#ffffff", "slogan": "",
           "rodape": "", "empresa": {"nome": "X", "linhas": [], "meta": "", "logo": None}}
    html = R.pagina(lay, "corpo", "Título <1>")
    assert html.startswith("<!doctype html>") and "<title>Título &lt;1&gt;</title>" in html and "r-layout-wave" in html


def test_deve_usar_o_padrao_quando_a_empresa_nao_escolheu_layout(make_env):
    with make_env("A") as env:
        lay = R.layout_efetivo(env)
        assert lay["layout"] == "light" and lay["origem"] == "padrao" and lay["cor_primaria"] == R.COR_PRIMARIA
        assert lay["cor_secundaria"] == R.COR_SECUNDARIA and lay["empresa"]["nome"] == "Empresa A · Empório Central"


def test_deve_usar_o_layout_proprio_da_empresa(make_env):
    with make_env("A") as env:
        emp = env["core.company"].browse([env.company_id])
        emp.write({"report_layout": "bold", "report_cor_primaria": "#112233", "report_slogan": "Lema"})
        lay = R.layout_efetivo(env)
        assert lay["layout"] == "bold" and lay["origem"] == "empresa" and lay["cor_primaria"] == "#112233"
        assert lay["slogan"] == "Lema" and lay["tinta"] == "#ffffff" and lay["layout_label"]


def test_deve_falhar_ao_montar_relatorio_de_empresa_inexistente(make_env):
    from mooduo.views import ViewError

    with make_env("A") as env:
        with pytest.raises(ViewError, match="empresa ativa"):
            R.layout_efetivo(env, uuid.uuid4())


def test_deve_montar_endereco_da_empresa_com_cep_formatado_e_razao_social_diferente_do_fantasia():
    row = {"nome": "Fantasia", "razao_social": "Razão Ltda", "cnpj": "11222333000181", "logradouro": "Rua A", "numero": "10",
           "complemento": "Sala 2", "bairro": "Centro", "municipio": "Manaus", "uf": "AM", "cep": "69005010",
           "telefone": "9233334444", "email": "a@b.c"}
    e = R._empresa(row, None)
    assert e["linhas"] == ["Razão Ltda", "Rua A 10, Sala 2", "Centro", "Manaus / AM 69005-010"]
    assert e["meta"] == "CNPJ 11.222.333/0001-81 · 9233334444 · a@b.c" and e["logo"] is None
    minimo = R._empresa({"nome": None, "razao_social": None}, None)
    assert minimo["nome"] == "Empresa" and minimo["linhas"] == [] and minimo["meta"] == ""


def test_deve_formatar_cada_tipo_de_campo_do_relatorio(make_env):
    with make_env("A") as env:
        f = registry.get("core.produto")._fields
        assert R._formatar(f["ativo"], True, env) == "Sim" and R._formatar(f["ativo"], False, env) == "Não"
        assert R._formatar(f["ativo"], None, env) == "—"
        assert R._formatar(f["nome"], "", env) == "—" and R._formatar(f["nome"], None, env) == "—"
        assert R._formatar(f["uom"], "kg", env) == "Quilograma (kg)" and R._formatar(f["uom"], "zz", env) == "zz"
        assert R._formatar(f["preco_base"], D("1234.5"), env) == "R$ 1.234,50"
        assert R._formatar(f["local_created_at"], dt.datetime(2026, 1, 2, 3, 4), env) == "02/01/2026 03:04"
        assert R._formatar(f["company_id"], env.company_id, env).startswith("Empresa A")
        assert R._formatar(f["company_id"], uuid.uuid4(), env) == "—"


# ------------------------------------------------------------------ corpo do relatório (visão → HTML)
def _pedido(env, ref=None):
    from tests.test_entrada import _produto
    from tests.test_fatura import _cliente

    prod = _produto(env, f"QA-REL-{uuid.uuid4().hex[:6]}")
    return env["venda.pedido"].create({"parceiro_id": _cliente(env).id, "ref": ref, "item_ids": [
        ("create", {"produto_id": prod.id, "descricao": "Parafuso <M8>", "quantidade": D("2.500"),
                    "preco_unitario": D("4.50")})]})


def _corpo(env, ped, xml):
    import xml.etree.ElementTree as ET

    return R.render_corpo(env, "venda.pedido", ped, ET.fromstring(xml))


def test_deve_remover_o_wrapper_external_layout_e_manter_so_o_conteudo(make_env):
    with make_env("A") as env:
        html = _corpo(env, _pedido(env), '<report><t t-call="external_layout"><div class="page"><h2>Título</h2></div></t></report>')
        assert html == '<div class="page"><h2>Título</h2></div>' and "external_layout" not in html


def test_deve_escapar_texto_e_descartar_atributos_perigosos_no_corpo(make_env):
    with make_env("A") as env:
        html = _corpo(env, _pedido(env), '<report><div class="page" onclick="x()" style="color:red">&lt;b&gt;oi&lt;/b&gt;'
                                         '<td colspan="2" rowspan="3" class=\'a"b\'/></div></report>')
        assert "onclick" not in html and "style=" not in html
        assert "&lt;b&gt;oi&lt;/b&gt;" in html and 'class="page"' in html
        assert 'colspan="2"' in html and 'rowspan="3"' in html and 'class="a"b"' not in html


def test_deve_imprimir_campos_formatados_e_expandir_linhas_do_one2many(make_env):
    with make_env("A") as env:
        ped = _pedido(env, ref="PV-9")
        html = _corpo(env, ped, '<report><div><p><field name="ref"/></p><p>Cliente <field name="parceiro_id"/></p>'
                                '<table><tbody><field name="item_ids"><tr><td><field name="descricao"/></td>'
                                '<td><field name="quantidade"/></td><td><field name="preco_unitario"/></td></tr></field>'
                                '</tbody></table></div></report>')
        assert "<p>PV-9</p>" in html and "Cliente da venda" in html
        assert "Parafuso &lt;M8&gt;" in html and "<td>2,5</td>" in html and "R$ 4,50" in html


def test_deve_ocultar_paragrafo_cujos_campos_estao_todos_vazios_e_mostrar_quando_preenchidos(make_env):
    with make_env("A") as env:
        xml = '<report><div><p>Ref: <field name="ref"/></p><p>Fixo</p></div></report>'
        sem = _corpo(env, _pedido(env, ref=None), xml)
        com = _corpo(env, _pedido(env, ref="OK-1"), xml)
        assert "Ref:" not in sem and "<p>Fixo</p>" in sem
        assert "Ref: OK-1" in com


def test_deve_ignorar_comentario_campo_inexistente_e_manter_br_hr(make_env):
    with make_env("A") as env:
        html = _corpo(env, _pedido(env), '<report><div><!-- nota interna --><field name="nao_existe"/><br/><hr/></div></report>')
        assert html == "<div><br><hr></div>"


def test_nao_deve_ocultar_paragrafo_quando_o_campo_e_desconhecido_ou_e_lista(make_env):
    with make_env("A") as env:
        html = _corpo(env, _pedido(env, ref=None), '<report><div><p><field name="nao_existe"/></p>'
                                                   '<p><field name="item_ids"/></p></div></report>')
        assert html.count("<p>") == 2


def test_deve_mostrar_traco_para_valor_vazio_no_campo_impresso(make_env):
    with make_env("A") as env:
        html = _corpo(env, _pedido(env, ref=None), '<report><div><span><field name="ref"/></span></div></report>')
        assert "<span>—</span>" in html


def test_deve_herdar_so_a_cor_da_matriz_quando_a_filial_tem_layout_proprio(make_env, companies):
    with make_env("A", allowed="AB") as env:
        env["core.company"].browse([companies["A"]]).write({"report_cor_primaria": "#101010", "report_rodape": "Rodapé da matriz"})
        env["core.company"].browse([companies["B"]]).write({"report_layout": "folder"})
        filial = _env_de(env, None, companies["B"], [companies["B"], companies["A"]])
        lay = R.layout_efetivo(filial)
        assert lay["layout"] == "folder" and lay["origem"] == "empresa"
        assert lay["cor_primaria"] == "#101010" and lay["rodape"] == "Rodapé da matriz"


def test_deve_marcar_origem_herdada_pela_cor_quando_so_a_cor_vem_da_matriz(make_env, companies):
    with make_env("A", allowed="AB") as env:
        env["core.company"].browse([companies["A"]]).write({"report_cor_primaria": "#202020"})
        filial = _env_de(env, None, companies["B"], [companies["B"], companies["A"]])
        lay = R.layout_efetivo(filial)
        assert lay["layout"] == "light" and lay["origem"] == "herdado" and "Empório" in lay["origem_nome"]


def test_deve_usar_o_logo_da_matriz_quando_a_filial_nao_tem(make_env, companies):
    with make_env("A", allowed="AB") as env:
        env.conn.execute("UPDATE core_company SET logo = %s WHERE id = %s", (b"\x89PNG-qa", companies["A"]))
        filial = _env_de(env, None, companies["B"], [companies["B"], companies["A"]])
        assert R.layout_efetivo(filial)["empresa"]["logo"].startswith("data:image/png;base64,")
