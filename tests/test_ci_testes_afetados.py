"""Seleção e divisão dos arquivos de teste do CI (scripts/ci_testes_afetados.py). Não usa o banco."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

_CAMINHO = Path(__file__).resolve().parent.parent / "scripts" / "ci_testes_afetados.py"
_spec = importlib.util.spec_from_file_location("ci_testes_afetados", _CAMINHO)
cta = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cta)

TODOS = [
    "tests/test_agente_impressao.py",
    "tests/test_caixa.py",
    "tests/test_caixa_controle.py",
    "tests/test_caixaria.py",
    "tests/test_console.py",
    "tests/test_conversa_web.py",
    "tests/test_estoque.py",
    "tests/test_mooduo_painel.py",
    "tests/test_pos_base_venda.py",
    "tests/test_tipografia.py",
]


@pytest.fixture()
def sel(tmp_path):
    """selecionar() com os arquivos de TODOS num tests/ temporário (test_tipografia cita docs/ui/guia.md)."""
    (tmp_path / "tests").mkdir()
    for nome in TODOS:
        (tmp_path / nome).write_text("def test_x():\n    pass\n", encoding="utf-8")
    (tmp_path / "tests/test_tipografia.py").write_text('GUIA = "docs/ui/guia.md"\n', encoding="utf-8")
    return lambda alterados: cta.selecionar(alterados, TODOS, raiz=tmp_path)


@pytest.mark.parametrize("alterado", [
    "tests/conftest.py",
    "tests/_banco_teste.py",
    "tests/qa_helpers.py",
    "tests/perfil_interno/cenarios_mooduo_interno.py",
    "mooduo/db.py",
    "mooduo/orm/fields.py",
    "mooduo/seed.py",
    "mooduo/segredos.py",
    "mooduo/web/csrf.py",
    "mooduo/web/static/app.css",
    "mooduo/addons/mooduo_pos_base/caixa.py",
    "mooduo/config.py",
    "mooduo/web/app.py",
    "mooduo/web/__init__.py",
    "mooduo/addons/mooduo_core/models.py",
    "mooduo/addons/mooduo_estoque/migrations/0007_x.sql",
    "mooduo/web/templates/_ui.html",
    "mooduo/web/templates/base.html",
    "requirements.txt",
    "requirements-dev.txt",
    "pyproject.toml",
    "ruff.toml",
    ".github/workflows/ci.yml",
    ".github/CODEOWNERS",
    ".github/pull_request_template.md",
    "scripts/ci_testes_afetados.py",
])
def test_base_comum_roda_tudo(sel, alterado):
    assert sel(["docs/x.md", "tests/test_console.py", alterado]) is None


def test_barra_invertida_do_windows_tambem_roda_tudo(sel):
    assert sel(["mooduo\\db.py"]) is None


def test_codigo_sem_teste_com_o_nome_dele_roda_tudo(sel):
    assert sel(["mooduo/web/relatorios_salao.py"]) is None
    assert sel(["Dockerfile"]) is None
    assert sel(["tests/test_console.py", "mooduo/web/templates/relatorio_salao.html"]) is None


def test_teste_alterado_roda_so_ele(sel):
    assert sel(["tests/test_console.py"]) == ["tests/test_console.py"]


def test_teste_apagado_nao_entra(sel):
    assert sel(["tests/test_que_saiu.py"]) == []


def test_modulo_alterado_puxa_test_nome_e_test_nome_sufixo(sel):
    assert sel(["mooduo/web/caixa.py"]) == ["tests/test_caixa.py", "tests/test_caixa_controle.py"]


def test_nome_parecido_sem_sublinhado_nao_entra(sel):
    assert "tests/test_caixaria.py" not in sel(["mooduo/web/caixa.py"])


def test_modulo_web_casa_com_e_sem_sufixo_web(sel):
    assert sel(["mooduo/web/caixa_controle_web.py"]) == ["tests/test_caixa_controle.py"]
    assert sel(["mooduo/web/conversa_web.py"]) == ["tests/test_conversa_web.py"]


def test_template_puxa_o_teste_do_nome(sel):
    assert sel(["mooduo/web/templates/estoque.html"]) == ["tests/test_estoque.py"]


def test_arquivo_de_addon_puxa_testes_do_addon(sel):
    assert sel(["mooduo/addons/mooduo_estoque/models/qualquer.py"]) == ["tests/test_estoque.py"]


def test_pacote_fora_de_mooduo_puxa_testes_do_pacote(sel):
    assert sel(["agente_impressao/main.py"]) == ["tests/test_agente_impressao.py"]
    assert sel(["mooduo_console/janela.py"]) == ["tests/test_console.py"]
    assert "tests/test_mooduo_painel.py" in sel(["mooduo_painel/x.py"])


def test_testes_que_varrem_o_codigo_entram_em_toda_mudanca_de_codigo():
    todos = TODOS + list(cta.SEMPRE)
    assert cta.selecionar(["mooduo/web/caixa.py"], todos) == sorted(
        ["tests/test_caixa.py", "tests/test_caixa_controle.py", *cta.SEMPRE])
    assert cta.selecionar(["tests/test_console.py"], todos) == ["tests/test_console.py"]


def test_teste_em_subpasta_e_terminado_em_test_conta_como_teste(sel):
    assert sel(["tests/fiscal/test_xml.py"]) == []                    # apagado (não está em TODOS)
    assert cta.selecionar(["tests/fiscal/test_xml.py", "tests/web_test.py"],
                          ["tests/fiscal/test_xml.py", "tests/web_test.py"]) == ["tests/fiscal/test_xml.py",
                                                                              "tests/web_test.py"]


def test_arquivo_generico_de_addon_casa_so_pelo_addon(sel):
    assert sel(["mooduo/addons/mooduo_estoque/caixa.py"]) == ["tests/test_estoque.py"]   # não puxa test_caixa*
    assert sel(["mooduo/addons/mooduo_financeiro/servico.py"]) is None                   # addon sem teste: tudo


def test_addon_com_nome_em_portugues_nos_testes():
    todos = TODOS + ["tests/test_restaurante.py", "tests/test_restaurante_mesas.py"]
    assert cta.selecionar(["mooduo/addons/mooduo_pos_restaurant/models.py"], todos) == [
        "tests/test_restaurante.py", "tests/test_restaurante_mesas.py"]



def test_alias_do_addon_3d_seleciona_os_testes_do_3d():
    todos = TODOS + ["tests/test_mooduo_3d.py", "tests/test_mooduo_3d_receita.py", "tests/test_mooduo_mcp_consultas.py"]
    for arquivo in ("mooduo/addons/mooduo_3d/motor/interpretador.js", "mooduo/addons/mooduo_3d/receitas.py"):
        sel = cta.selecionar([arquivo], todos)
        assert sel != todos, arquivo   # não cai em "roda tudo"
        assert {"tests/test_mooduo_3d.py", "tests/test_mooduo_3d_receita.py"} <= set(sel)
        assert "tests/test_mooduo_mcp_consultas.py" in sel   # está em SEMPRE
        assert "tests/test_caixa.py" not in sel
    assert cta.ALIAS_ADDON["3d"] == "mooduo_3d"

@pytest.mark.parametrize("arquivo", [
    "mooduo/web/ponto_web.py",
    "mooduo/web/ponto_cadastros_web.py",
    "mooduo/web/templates/ponto_registros.html",
    "mooduo/web/templates/ponto_cadastro_painel.html",
])
def test_superficies_do_ponto_puxam_todos_os_testes_do_modulo(arquivo):
    ponto = [
        "tests/test_ponto_marcacao.py",
        "tests/test_ponto_busca_nativa.py",
        "tests/test_ponto_cadastros_rotas.py",
        "tests/test_ponto_identificacao_web.py",
        "tests/test_ponto_registros.py",
    ]
    todos = TODOS + ponto + list(cta.SEMPRE_TELAS)
    selecionados = cta.selecionar([arquivo], todos)
    assert selecionados is not None
    assert set(ponto) <= set(selecionados)
    assert "tests/test_caixa.py" not in selecionados
    if "/templates/" in arquivo:
        assert set(cta.SEMPRE_TELAS) <= set(selecionados)


def test_template_puxa_os_testes_que_varrem_as_telas():
    todos = TODOS + list(cta.SEMPRE_TELAS)
    sel = cta.selecionar(["mooduo/web/templates/estoque.html"], todos)
    assert set(cta.SEMPRE_TELAS) <= set(sel) and "tests/test_estoque.py" in sel
    assert not set(cta.SEMPRE_TELAS) & set(cta.selecionar(["mooduo/web/caixa.py"], todos))


def test_script_alterado_puxa_o_teste_de_mesmo_nome(sel):
    assert sel(["scripts/console.py"]) == ["tests/test_console.py"]


def test_documentacao_roda_so_os_testes_que_a_citam(sel):
    assert sel(["docs/PADROES.md", "README.md", ".gitignore", ".claude/x.json"]) == []
    assert sel(["docs/ui/guia.md"]) == ["tests/test_tipografia.py"]


def test_diff_vazio_seleciona_nada(sel):
    assert sel([]) == []
    assert sel(["", "  "]) == []


def test_dividir_equilibra_pelo_peso_e_mantem_ordem_alfabetica():
    pesos = {"a": 10, "b": 1, "c": 1, "d": 8, "e": 2}
    grupos = cta.dividir(list(pesos), pesos, 2)
    assert sorted(sum(grupos, [])) == sorted(pesos)
    somas = sorted(sum(pesos[a] for a in g) for g in grupos)
    assert somas == [11, 11]
    assert all(g == sorted(g) for g in grupos)


def test_dividir_nao_cria_grupo_vazio():
    assert cta.dividir(["a", "b"], {}, 4) == [["a"], ["b"]]
    assert cta.dividir([], {}, 4) == []


def test_plano_vazio_tem_um_grupo_sem_arquivos(tmp_path):
    p = cta.plano([], TODOS, 4, raiz=tmp_path)
    assert p["modo"] == "selecao"
    assert p["grupos"] == [{"grupo": 1, "total": 1, "arquivos": ""}]


def test_plano_tudo_cobre_todos_os_arquivos(tmp_path):
    (tmp_path / "tests").mkdir()
    for i, nome in enumerate(TODOS):
        (tmp_path / nome).write_text("def test_x():\n    pass\n" * (i + 1), encoding="utf-8")
    p = cta.plano(None, TODOS, 3, raiz=tmp_path)
    assert p["modo"] == "tudo"
    assert [g["grupo"] for g in p["grupos"]] == [1, 2, 3]
    assert {g["total"] for g in p["grupos"]} == {3}
    assert sorted(" ".join(g["arquivos"] for g in p["grupos"]).split()) == TODOS


def test_peso_conta_funcoes_de_teste(tmp_path):
    (tmp_path / "t.py").write_text(
        "def test_a():\n    pass\n\nclass T:\n    def test_b(self):\n        pass\n\nasync def test_c():\n    pass\n"
        "def ajuda():\n    pass\n",
        encoding="utf-8",
    )
    assert cta.peso("t.py", tmp_path) == 3
    assert cta.peso("nao_existe.py", tmp_path) == 1


def test_suite_real_tem_os_arquivos_de_teste():
    todos = cta.arquivos_de_teste()
    assert "tests/test_ci_testes_afetados.py" in todos
    assert all(cta._TESTE.fullmatch(t) for t in todos)
    assert set(cta.SEMPRE) <= set(todos) and set(cta.SEMPRE_TELAS) <= set(todos)


def test_arquivos_de_teste_inclui_subpastas_e_sufixo_test(tmp_path):
    (tmp_path / "tests" / "sub").mkdir(parents=True)
    for nome in ("tests/test_a.py", "tests/sub/test_b.py", "tests/c_test.py", "tests/qa_helpers.py"):
        (tmp_path / nome).write_text("", encoding="utf-8")
    assert cta.arquivos_de_teste(tmp_path) == ["tests/c_test.py", "tests/sub/test_b.py", "tests/test_a.py"]


def _repo_visual(tmp_path, paths):
    import subprocess

    def git(*args):
        return subprocess.run(["git", *args], cwd=tmp_path, check=True, text=True,
                              capture_output=True).stdout.strip()

    git("init", "-q")
    git("config", "user.name", "Teste")
    git("config", "user.email", "teste@example.invalid")
    git("config", "core.autocrlf", "false")
    for name, contents in paths.items():
        p = tmp_path / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(contents, encoding="utf-8")
    git("add", ".")
    git("commit", "-qm", "base")
    return git, git("rev-parse", "HEAD")


@pytest.mark.parametrize(("path", "old", "new", "quick"), [
    ("mooduo/web/static/mooduo.css", "a { color: red; }", "a { color: green; }", True),
    ("mooduo/web/static/mooduo.css", "a { color: red; }", "a { background: url(https://exemplo.invalid/a); }", False),
    ("mooduo/web/static/mooduo.css", "a { color: red; }", 'a { color: red; }\n@import "foo.css";', False),
    ("mooduo/web/templates/icones/apps/caixa.svg", '<svg xmlns="http://www.w3.org/2000/svg"><rect width="1"/></svg>',
     '<svg xmlns="http://www.w3.org/2000/svg"><rect width="2"/></svg>', True),
    ("mooduo/web/templates/icones/apps/caixa.svg", "<svg/>", "<svg><script>alert(1)</script></svg>", False),
    ("mooduo/web/templates/icones/apps/caixa.svg", "<svg/>", "<svg><rect onclick='alert(1)'/></svg>", False),
    ("mooduo/web/templates/icones/apps/caixa.svg", "<svg/>", "<svg>{{ segredo }}</svg>", False),
    ("mooduo/web/templates/estoque.html", '<h2 class="o-title">Estoque</h2>',
     '<h2 class="o-title">Produtos em estoque</h2>', True),
    ("mooduo/web/templates/estoque.html", "<h2>Estoque</h2>", "<h2>{{ campo }}</h2>", False),
    ("mooduo/web/templates/estoque.html", "<h2>Estoque</h2>", "<h2 class='novo'>Estoque</h2>", False),
    ("mooduo/web/templates/estoque.html", "<h2>Estoque</h2>", "<h2>Estoque`</h2>", False),
    ("mooduo/web/templates/base.html", "<h2>Estoque</h2>", "<h2>Produtos</h2>", False),
    ("mooduo/web/static/mooduo.js", "let x=1;", "let x=2;", False),
    ("mooduo/addons/mooduo_fiscal_br/models.py", "X=1", "X=2", False),
    (".github/workflows/ci.yml", "x: 1", "x: 2", False),
])
def test_recorte_visual_com_git_real(tmp_path, path, old, new, quick):
    git, base = _repo_visual(tmp_path, {path: old})
    (tmp_path / path).write_text(new, encoding="utf-8")
    git("add", ".")
    git("commit", "-qm", "alteração")
    sel = cta.visual_estrito(base, list(cta.VISUAL_TESTES), tmp_path)
    assert sel == (sorted(set(cta.VISUAL_TESTES)) if quick else None)


@pytest.mark.parametrize("kind", ["delete", "add", "mode", "mixed", "missing-base", "missing-test", "empty"])
def test_visual_falha_fechado(tmp_path, kind):
    path = "mooduo/web/static/mooduo.css"
    git, base = _repo_visual(tmp_path, {path: "a { color: red; }", "logica.py": "X=1"})
    todos = list(cta.VISUAL_TESTES)
    if kind == "delete":
        (tmp_path / path).unlink()
    elif kind == "add":
        (tmp_path / "mooduo/web/static/novo.css").write_text("a{}", encoding="utf-8")
    elif kind == "mode":
        (tmp_path / path).chmod(0o755)
    elif kind == "mixed":
        (tmp_path / path).write_text("a { color: green; }", encoding="utf-8")
        (tmp_path / "logica.py").write_text("X=2", encoding="utf-8")
    elif kind in {"missing-base", "missing-test"}:
        (tmp_path / path).write_text("a { color: green; }", encoding="utf-8")
    if kind != "empty":
        git("add", ".")
        git("commit", "-qm", "alteração")
    if kind == "missing-base":
        base = "f" * 40
    if kind == "missing-test":
        todos.pop()
    assert cta.visual_estrito(base, todos, tmp_path) is None


def test_fast_path_real_sem_reduzir_suite_completa():
    todos = cta.arquivos_de_teste()
    assert set(cta.VISUAL_TESTES) <= set(todos)
    # A suite completa permanece composta por todos os testes, inclusive os críticos.
    p = cta.plano(None, todos, 4)
    assert p["modo"] == "tudo"
    assert p["arquivos"] == len(todos)
