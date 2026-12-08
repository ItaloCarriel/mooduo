"""Perfil de instalação ``mooduo_interno`` (base central da Mooduo): Etapas 1 e 1c do plano da base central.

* Aqui (sessão normal, sem banco novo): o mapa do perfil, o fecho de dependências sem nenhum proibido, o teste que
  quebra se um manifesto passar a puxar varejo, e o grep que pega import novo de varejo sem guarda.
* ``tests/perfil_interno/cenarios_mooduo_interno.py``: a base criada pelo ``criar-empresa --perfil mooduo_interno``
  num banco de teste próprio (``<banco de teste>_perfil``), num pytest filho sem o ``tests/conftest.py``.
"""

from __future__ import annotations

import ast
import copy
import os
import re
import secrets
import subprocess
import sys
from pathlib import Path

import pytest

from mooduo.addons.mooduo_core import segmentos as S
from mooduo.config import settings
from mooduo.modules.manifest import load_manifests

RAIZ = Path(__file__).resolve().parent.parent
PERFIL = "mooduo_interno"
VAREJO = ("mooduo_estoque", "mooduo_entrada", "mooduo_pos_base", "mooduo_pos_retail", "mooduo_escrituracao")


@pytest.fixture(scope="module")
def manifests():
    return load_manifests(settings.addons_path)


def test_mapa_e_perfis_validos(manifests):
    assert S.validar_perfis(manifests) == []
    assert S.validar_mapa(manifests) == []


def test_fecho_do_perfil_sem_proibidos_e_com_o_que_a_mooduo_usa(manifests):
    p = S.PERFIS[PERFIL]
    fecho = S.fecho_do_perfil(PERFIL, manifests)
    assert not set(fecho) & set(p["proibidos"])
    assert fecho[0] == "mooduo_core"
    for m in ("mooduo_studio", "mooduo_sync", "mooduo_service", "mooduo_fiscal_br", "mooduo_dfe", "mooduo_email",
              "mooduo_financeiro", "mooduo_fatura"):
        assert m in fecho
    assert p["ramo"] == "servicos" and S.modulos_da_atividade("servicos") == ["mooduo_service"]
    assert p["fiscal"] == {"fiscal_emite_nfse": True}


@pytest.mark.parametrize("dono, varejo", [("mooduo_service", "mooduo_entrada"), ("mooduo_email", "mooduo_estoque"),
                                          ("mooduo_studio", "mooduo_pos_base"),
                                          ("mooduo_email", "mooduo_escrituracao")])
def test_fecho_quebra_se_um_manifesto_passar_a_puxar_varejo(manifests, dono, varejo):
    falso = copy.deepcopy(manifests)
    falso[dono].depends = [*falso[dono].depends, varejo]
    erros = S.validar_perfis(falso)
    assert any(varejo in e and "fecho" in e for e in erros), erros


def test_modulo_previsto_entra_quando_existir(manifests):
    falso = copy.deepcopy(manifests)
    falso.pop("mooduo_crm", None)
    assert "mooduo_crm" not in S.modulos_do_perfil(PERFIL, falso)
    falso["mooduo_crm"] = copy.deepcopy(manifests["mooduo_email"])
    falso["mooduo_crm"].name = "mooduo_crm"
    assert "mooduo_crm" in S.modulos_do_perfil(PERFIL, falso)


def test_sem_perfil_nada_fica_escondido_nem_fora_do_env(conn, make_env):
    from mooduo.modules.installer import perfil_gravado

    S.limpar_cache()
    assert perfil_gravado(conn) is None
    assert S.apps_ocultos(conn) == set() and S.prefixos_ocultos(conn) == set() and S.menus_ocultos(conn) == set()
    with make_env("A") as env:
        assert "estoque.movimento" in env and "pos.venda" in env and "fin.caixa" in env


def test_sem_perfil_o_banco_da_sessao_tem_o_varejo_instalado(conn, manifests):
    """Regressão dos clientes: o banco dos testes (sem perfil, com MOODUO_INSTALL_ALL=1) continua com tudo."""
    inst = {r[0] for r in conn.execute("SELECT name FROM mooduo_module_state WHERE state = 'installed'")}
    assert set(VAREJO) <= inst
    assert {n for n, m in manifests.items() if m.installable} <= inst


# --------------------------------------------------------------------------- 1c: import de varejo sem guarda
# Imports de módulos de varejo dentro dos módulos do perfil. Cada um precisa estar dentro de função e protegido por
# ``"<modelo>" in env`` (que já responde False numa instalação com perfil). Import novo: proteja e acrescente aqui.
IMPORTS_DE_VAREJO_REVISADOS = {
    ("mooduo_catalogo/models.py", "_disponivel_do_produto", "mooduo_estoque"),
    ("mooduo_fatura/devolucao.py", "cfop_devolucao", "mooduo_entrada"),
    ("mooduo_fatura/estoque.py", "_lotes_fefo", "mooduo_entrada"),
    ("mooduo_fatura/estoque.py", "_criar", "mooduo_entrada"),
    ("mooduo_fatura/rastro_titulos.py", "_duplicatas_entrada", "mooduo_entrada"),   # guarda: "entrada.parcela" in env
    ("mooduo_service/balcao.py", "_caixa", "mooduo_pos_base"),
    ("mooduo_service/servico.py", "_garantir_estoque", "mooduo_entrada"),
}


def _imports_de_varejo(arquivo: Path):
    """(função, módulo de varejo, linha) de cada import de varejo do arquivo; função None = nível do módulo."""
    arvore = ast.parse(arquivo.read_text(encoding="utf-8"))

    def visitar(no, funcao):
        for filho in ast.iter_child_nodes(no):
            f = filho.name if isinstance(filho, (ast.FunctionDef, ast.AsyncFunctionDef)) else funcao
            nomes = []
            if isinstance(filho, ast.ImportFrom):
                nomes = [filho.module or ""] + [f"{filho.module or ''}.{a.name}" for a in filho.names]
            elif isinstance(filho, ast.Import):
                nomes = [a.name for a in filho.names]
            for v in VAREJO:
                if any(re.search(rf"(^|\.){v}(\.|$)", n) for n in nomes):
                    yield (f, v, filho.lineno)
            yield from visitar(filho, f)

    yield from visitar(arvore, None)


def test_modulos_do_perfil_nao_importam_varejo_sem_guarda(manifests):
    achados = set()
    for mod in S.fecho_do_perfil(PERFIL, manifests):
        for arq in sorted((settings.addons_path / mod).rglob("*.py")):
            rel = arq.relative_to(settings.addons_path).as_posix()
            for funcao, varejo, linha in _imports_de_varejo(arq):
                assert funcao is not None, f"{rel}:{linha} importa {varejo} no nível do módulo"
                achados.add((rel, funcao, varejo))
    novos = achados - IMPORTS_DE_VAREJO_REVISADOS
    assert not novos, f"import de varejo novo (proteja com '\"<modelo>\" in env' e revise): {sorted(novos)}"


# --------------------------------------------------------------------------- a base do perfil, num banco só dela
def test_base_mooduo_interno_em_banco_proprio():
    """Roda ``tests/perfil_interno/cenarios_mooduo_interno.py`` num pytest filho (sem o conftest da sessão)."""
    from tests._banco_teste import nome_banco_teste

    banco = nome_banco_teste() + "_perfil"
    env = dict(os.environ)
    env.pop("MOODUO_INSTALL_ALL", None)
    env.update({
        "MOODUO_PERFIL_SUITE": "1",
        "MOODUO_DB_NAME": banco,
        "MOODUO_CLOUD_DB_NAME": banco + "_cloud",
        "MOODUO_SEED_DEMO": "0",
        "MOODUO_ADMIN_PASSWORD": "perfil-" + secrets.token_urlsafe(16),
    })
    pasta = RAIZ / "tests" / "perfil_interno"
    r = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", f"--confcutdir={pasta}",
         str(pasta / "cenarios_mooduo_interno.py")],
        cwd=RAIZ, env=env, capture_output=True, text=True, timeout=1500)
    saida = (r.stdout or "") + (r.stderr or "")
    assert r.returncode == 0, saida[-8000:]
    assert " passed" in saida and " skipped" not in saida, saida[-2000:]
