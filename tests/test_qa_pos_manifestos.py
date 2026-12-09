"""QA — módulos de PDV (mooduo_pos_base, mooduo_pos_retail, mooduo_pos_restaurant) e manifestos do fiscal/frete.

A base e o varejo têm caixa, venda e estoque do terminal (models e migrations). O fluxo de venda
(pagamento, troco, baixa, fechamento) fica em tests/test_pdv_*.py. O restaurante segue o próprio
módulo, independente da base. Casos antigos de manifesto vazio estão em docs/qa/pos.md.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest
import yaml

from mooduo.addons.mooduo_settings import models as SM
from mooduo.config import settings
from mooduo.modules.manifest import (CORE, MANIFEST_FILE, Manifest, ManifestError, downstream, load_manifests,
                                     resolve_order)

POS = ("mooduo_pos_base", "mooduo_pos_retail", "mooduo_pos_restaurant")
RAIZ = Path(settings.addons_path)


@pytest.fixture(scope="module")
def manifestos():
    return load_manifests(RAIZ)


# --------------------------------------------------------------------------- manifestos dos módulos de PDV
@pytest.mark.parametrize("nome", POS)
def test_modulo_de_pdv_tem_manifesto_valido_e_nome_igual_a_pasta(manifestos, nome):
    m = manifestos[nome]
    assert m.name == nome and m.path == RAIZ / nome and (RAIZ / nome / MANIFEST_FILE).is_file()
    assert m.license and m.author == "Mooduo" and m.category == "Vendas/PDV"
    assert "planejado" not in m.summary.lower()


def test_base_e_varejo_sao_instalaveis_sob_demanda_no_balcao(manifestos):
    for nome in ("mooduo_pos_base", "mooduo_pos_retail"):
        m = manifestos[nome]
        assert m.installable is True and m.on_demand is False and m.runtime == "node_first" and m.auto_install is False
    assert manifestos["mooduo_pos_base"].version == "0.1.0"
    assert manifestos["mooduo_pos_retail"].version == "0.1.0"
    assert manifestos["mooduo_pos_base"].application is False
    assert manifestos["mooduo_pos_retail"].application is True


def test_dependencias_do_pdv_base_incluem_financeiro_fatura_e_fiscal(manifestos):
    m = manifestos["mooduo_pos_base"]
    assert m.depends == [CORE, "mooduo_sync", "mooduo_settings", "mooduo_financeiro", "mooduo_fatura", "mooduo_fiscal_br"]


def test_varejo_depende_da_base_e_do_estoque(manifestos):
    m = manifestos["mooduo_pos_retail"]
    assert m.depends == [CORE, "mooduo_pos_base", "mooduo_entrada"]


def test_restaurante_e_aplicativo_e_nao_depende_da_base_do_pdv(manifestos):
    m = manifestos["mooduo_pos_restaurant"]
    assert m.application is True and m.installable is True and m.on_demand is True
    assert "mooduo_pos_base" not in m.depends
    assert "rest.comanda" in m.multi_company["transactional_models"]


def test_modelos_transacionais_da_base_cobrem_caixa_e_venda(manifestos):
    base = manifestos["mooduo_pos_base"].multi_company["transactional_models"]
    assert base == ["fin.caixa", "fin.sessao_caixa", "fin.movimento_caixa", "fin.sessao_forma",
                    "pos.venda", "pos.venda_item", "pos.pagamento", "pos.log", "pos.terminal", "pos.caixa_impressora"]
    assert manifestos["mooduo_pos_retail"].multi_company.get("transactional_models", []) == []


def test_ordem_de_instalacao_coloca_a_base_depois_do_fiscal_e_do_financeiro(manifestos):
    ordem = resolve_order(manifestos)
    assert ordem.index("mooduo_fiscal_br") < ordem.index("mooduo_pos_base")
    assert ordem.index("mooduo_financeiro") < ordem.index("mooduo_pos_base")
    assert ordem.index("mooduo_pos_base") < ordem.index("mooduo_pos_retail")
    assert ordem.index("mooduo_pos_base") < ordem.index("mooduo_pos_restaurant")


def test_desinstalar_a_base_do_pdv_derruba_o_varejo(manifestos):
    assert downstream(manifestos, "mooduo_pos_base") == ["mooduo_pos_retail"]


def test_desinstalar_o_fiscal_derruba_o_pdv_de_varejo_e_o_frete(manifestos):
    afetados = set(downstream(manifestos, "mooduo_fiscal_br"))
    assert {"mooduo_pos_base", "mooduo_pos_retail", "mooduo_frete"} <= afetados


def test_resolucao_so_do_restaurante_nao_traz_o_varejo(manifestos):
    ordem = resolve_order(manifestos, ["mooduo_pos_restaurant"])
    assert ordem[0] == CORE and ordem[-1] == "mooduo_pos_restaurant"
    assert "mooduo_pos_base" not in ordem and "mooduo_pos_retail" not in ordem


def test_pdv_dependente_de_modulo_inexistente_e_erro_de_validacao(manifestos):
    ruim = dict(manifestos)
    ruim["mooduo_pos_retail"] = Manifest.from_dict({"name": "mooduo_pos_retail", "version": "1", "license": "x", "author": "y",
                                                    "runtime": "node_first", "depends": ["mooduo_pos_fantasma"]})
    with pytest.raises(ManifestError, match="fantasma"):
        resolve_order(ruim)


def test_base_e_varejo_tem_models_e_migrations():
    for nome in ("mooduo_pos_base", "mooduo_pos_retail"):
        pasta = RAIZ / nome
        assert (pasta / "models.py").is_file()
        assert list((pasta / "migrations").glob("*.sql"))
    assert (RAIZ / "mooduo_pos_base" / "migrations" / "0001_pdv.sql").is_file()
    assert (RAIZ / "mooduo_pos_retail" / "migrations" / "0001_estoque_do_terminal.sql").is_file()


@pytest.mark.parametrize("nome", POS)
def test_init_do_pacote_nao_executa_codigo(nome):
    arvore = ast.parse((RAIZ / nome / "__init__.py").read_text(encoding="utf-8"))
    corpo = [n for n in arvore.body if not (isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant))]
    assert corpo == []


def test_a_tela_do_caixa_importa_o_pdv_de_varejo():
    donos = []
    for arq in Path(settings.addons_path).parent.rglob("*.py"):
        if any(p in arq.parts for p in POS):
            continue
        texto = arq.read_text(encoding="utf-8", errors="ignore")
        if any(f"addons.{nome}" in texto for nome in ("mooduo_pos_base", "mooduo_pos_retail")):
            donos.append(arq.name)
    # a tela do caixa, o controle de caixa, as telas do cadastro de caixas/computadores e o balcão do salão/barbearia
    # (recebe a comanda no caixa aberto, SM-43) — as únicas que conhecem o PDV
    assert sorted(donos) == ["balcao.py", "caixa_controle_web.py", "pdv_caixas_web.py", "pdv_terminal.py", "pdv_web.py"]


# --------------------------------------------------------------------------- estado no banco e no menu
def test_pdv_de_varejo_fica_instalado_na_base_de_teste(conn):
    estado = dict(conn.execute(
        "SELECT name, state FROM mooduo_module_state WHERE name IN ('mooduo_pos_base', 'mooduo_pos_retail')").fetchall())
    assert estado == {"mooduo_pos_base": "installed", "mooduo_pos_retail": "installed"}


def test_tela_de_modulos_lista_o_pdv_de_varejo_como_instalavel(conn):
    from mooduo.modules.installer import module_overview

    linhas = {m["name"]: m for m in module_overview(conn, RAIZ)}
    for nome in ("mooduo_pos_base", "mooduo_pos_retail"):
        assert linhas[nome]["installable"] is True and linhas[nome]["state"] == "installed"
    assert linhas["mooduo_pos_retail"]["depth"] > linhas["mooduo_pos_base"]["depth"]
    assert linhas["mooduo_pos_base"]["transactional_models"] == [
        "fin.caixa", "fin.sessao_caixa", "fin.movimento_caixa", "fin.sessao_forma",
        "pos.venda", "pos.venda_item", "pos.pagamento", "pos.log", "pos.terminal", "pos.caixa_impressora"]


def test_menu_do_varejo_abre_o_caixa_quando_o_modulo_esta_instalado(conn):
    from mooduo.web.app import APPS, apps_for

    prontos = {a["key"]: a["ready"] for a in apps_for({"mooduo_core", "mooduo_settings", "mooduo_pos_retail",
                                                       "mooduo_pos_restaurant"}, conn)}
    assert prontos["pdv"] is True and prontos["restaurante"] is True
    pdv = next(a for a in APPS if a["key"] == "pdv")
    rest = next(a for a in APPS if a["key"] == "restaurante")
    assert pdv["module"] == "mooduo_pos_retail" and pdv["href"] == "/pdv"
    assert rest["href"] == "/restaurante/painel"


# --------------------------------------------------------------------------- settings.yaml
def _secoes(modulo):
    return SM._parse_file(RAIZ / modulo / "settings.yaml", modulo)


def test_pdv_base_nao_declara_configuracoes():
    assert not (RAIZ / "mooduo_pos_base" / "settings.yaml").exists()


def test_varejo_declara_as_configuracoes_do_caixa():
    (sec,) = _secoes("mooduo_pos_retail")
    assert sec.key == "pdv" and sec.order == 50 and sec.module == "mooduo_pos_retail"
    defs = {d.key: d for g in sec.groups for d in g.settings}
    assert set(defs) - {"pdv.emitir_nfce"} == {"pdv.venda_offline", "pdv.pedir_cpf", "pdv.estoque_negativo",
                                               "pdv.limite_desconto", "pdv.exigir_justificativa", "pdv.controle_terminal"}
    assert defs["pdv.estoque_negativo"].type == "select" and defs["pdv.estoque_negativo"].default == "permitir"
    assert defs["pdv.limite_desconto"].type == "int" and defs["pdv.limite_desconto"].default == 10
    assert defs["pdv.venda_offline"].default is True and defs["pdv.pedir_cpf"].default is True


def test_restaurante_declara_taxa_de_servico_com_limites_e_dividir_conta():
    (sec,) = _secoes("mooduo_pos_restaurant")
    defs = {d.key: d for g in sec.groups for d in g.settings}
    taxa = defs["restaurante.taxa_servico"]
    assert taxa.type == "int" and (taxa.min, taxa.max, taxa.default) == (0, 30, 10)
    assert defs["restaurante.dividir_conta"].type == "bool" and defs["restaurante.dividir_conta"].default is True


@pytest.mark.parametrize("bruto, esperado", [("0", 0), ("10", 10), ("30", 30), (" 15 ", 15)])
def test_taxa_de_servico_aceita_valores_dentro_do_limite(bruto, esperado):
    (sec,) = _secoes("mooduo_pos_restaurant")
    taxa = next(d for g in sec.groups for d in g.settings if d.key == "restaurante.taxa_servico")
    assert taxa.parse(bruto) == esperado


@pytest.mark.parametrize("bruto", ["-1", "31", "100", "abc", "", "10,5"])
def test_taxa_de_servico_recusa_valor_fora_do_limite_ou_nao_numerico(bruto):
    (sec,) = _secoes("mooduo_pos_restaurant")
    taxa = next(d for g in sec.groups for d in g.settings if d.key == "restaurante.taxa_servico")
    with pytest.raises(ValueError):
        taxa.parse(bruto)


@pytest.mark.parametrize("bruto, esperado", [("1", True), ("true", True), ("on", True), ("0", False), ("false", False), ("", False),
                                             (None, False)])
def test_configuracoes_booleanas_do_pdv_interpretam_o_formulario(bruto, esperado):
    (sec,) = _secoes("mooduo_pos_retail")
    d = next(x for g in sec.groups for x in g.settings if x.key == "pdv.venda_offline")
    assert d.parse(bruto) is esperado


def test_chaves_do_pdv_nao_colidem_com_as_de_outros_modulos():
    # load_registry levanta ManifestError se uma chave estiver declarada em dois módulos
    registro = SM.load_registry(RAIZ)
    chaves = [d.key for s in registro for g in s.groups for d in g.settings]
    assert len(chaves) == len(set(chaves))
    assert {"pdv.venda_offline", "pdv.pedir_cpf", "pdv.estoque_negativo", "pdv.limite_desconto",
            "restaurante.taxa_servico", "restaurante.dividir_conta"} <= set(chaves)


def test_secoes_do_pdv_ficam_marcadas_como_nao_instaladas_quando_o_modulo_nao_esta():
    registro = SM.load_registry(RAIZ, installed={"mooduo_core", "mooduo_settings"})
    por_chave = {s.key: s for s in registro}
    assert por_chave["pdv"].installed is False and por_chave["restaurante"].installed is False


def test_defaults_do_pdv_sao_lidos_sem_banco_do_yaml():
    assert SM.definition("pdv.pedir_cpf").default_value() is True
    assert SM.definition("restaurante.taxa_servico").default_value() == 10


def test_grupos_do_pdv_respeitam_o_limite_de_campos_por_bloco():
    for nome in ("mooduo_pos_retail", "mooduo_pos_restaurant"):
        for sec in _secoes(nome):
            assert all(len(g.settings) <= SM.MAX_PER_GROUP for g in sec.groups)


def test_secao_do_pdv_vem_antes_da_do_restaurante_na_tela_de_configuracoes():
    chaves = [s.key for s in SM.load_registry(RAIZ)]
    assert chaves.index("pdv") < chaves.index("restaurante")


# --------------------------------------------------------------------------- manifestos de frete e fiscal (contrato)
def test_manifesto_do_frete_lista_seus_modelos_e_a_cadeia_fiscal(manifestos):
    m = manifestos["mooduo_frete"]
    assert m.application is True and m.runtime == "node_only" and m.installable is True
    assert {"mooduo_fiscal_br", "mooduo_fatura", "mooduo_clientes"} <= set(m.depends)
    esperado = {"frete.veiculo", "frete.condutor", "frete.viagem", "frete.viagem_doc", "frete.conhecimento", "frete.conhecimento_doc",
                "frete.tabela", "frete.tabela_linha", "frete.trecho", "frete.praca", "frete.viagem_praca", "frete.posicao", "frete.vale_pedagio"}
    bruto = yaml.safe_load((RAIZ / "mooduo_frete" / MANIFEST_FILE).read_text(encoding="utf-8"))
    assert set(bruto["models"]) == esperado == set(m.multi_company["transactional_models"])
    assert m.multi_company["company_field"] == "company_id"


def test_manifesto_do_fiscal_declara_certificado_no_balcao_e_nao_publica_para_a_nuvem(manifestos):
    m = manifestos["mooduo_fiscal_br"]
    assert m.runtime == "node_only" and m.application is False and m.sync["publish"] == []
    # A fila de contingência pertence à empresa, mas continua local ao balcão.
    esperado = {"fiscal.emitido", "fiscal.evento", "fiscal.tentativa", "fiscal.fila_nfce"}
    bruto = yaml.safe_load((RAIZ / "mooduo_fiscal_br" / MANIFEST_FILE).read_text(encoding="utf-8"))
    assert set(bruto["models"]) == esperado == set(m.multi_company["transactional_models"])
    assert m.depends.index("mooduo_dfe") > m.depends.index(CORE)


def test_todo_modelo_do_frete_e_do_fiscal_declarado_existe_no_orm():
    from mooduo.orm import registry

    import mooduo.addons.mooduo_fiscal_br.models  # noqa: F401
    import mooduo.addons.mooduo_frete.models  # noqa: F401

    for nome in ("frete.veiculo", "frete.condutor", "frete.viagem", "frete.viagem_doc", "frete.conhecimento",
                 "frete.conhecimento_doc", "fiscal.emitido", "fiscal.evento", "fiscal.tentativa", "fiscal.fila_nfce"):
        assert nome in registry, nome


def test_manifestos_invalidos_sao_recusados_com_mensagem_clara():
    base = {"name": "mooduo_x", "version": "1", "license": "x", "author": "y", "runtime": "node_first", "depends": []}
    with pytest.raises(ManifestError, match="mapa"):
        Manifest.from_dict(["lista"])
    with pytest.raises(ManifestError, match="obrigatórios"):
        Manifest.from_dict({k: v for k, v in base.items() if k != "license"})
    with pytest.raises(ManifestError, match="runtime"):
        Manifest.from_dict({**base, "runtime": "lua"})
    assert Manifest.from_dict(base).depends == [CORE]
