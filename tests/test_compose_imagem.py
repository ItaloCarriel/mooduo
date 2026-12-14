"""A imagem dos testes nunca é a da produção (docker-compose.yml + scripts de teste).

Em 14/12/2026 um `docker compose run --build` de teste, num worktree, reescreveu `mooduo:dev`, a tag que a produção
local usava. O compose passou a ler a tag de MOODUO_IMAGEM e os scripts de teste usam `mooduo:teste-<tema>`.
"""
from __future__ import annotations

import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
PADRAO = "image: ${MOODUO_IMAGEM:-mooduo:dev}"


def _servico(compose: str, nome: str) -> str:
    m = re.search(rf"^  {nome}:\n(.*?)(?=^  \S|^\S|\Z)", compose, re.M | re.S)
    assert m, nome
    return m.group(1)


def test_app_e_cloud_leem_a_tag_de_mooduo_imagem():
    compose = (RAIZ / "docker-compose.yml").read_text(encoding="utf-8")
    for nome in ("app", "cloud"):
        assert PADRAO in _servico(compose, nome), nome
    assert "image: mooduo:dev" not in compose


def test_scripts_de_teste_usam_tag_propria_e_recusam_outra():
    sh = (RAIZ / "scripts" / "_imagem_teste.sh").read_text(encoding="utf-8")
    assert 'MOODUO_IMAGEM="mooduo:teste-$_tema"' in sh and "mooduo:teste-?*) ;;" in sh and "exit 2" in sh
    for arquivo in ("test.sh", "test_docker.sh"):
        assert "_imagem_teste.sh" in (RAIZ / "scripts" / arquivo).read_text(encoding="utf-8"), arquivo
    assert ". scripts/_imagem_teste.sh" in (RAIZ / "Makefile").read_text(encoding="utf-8")
    ps1 = (RAIZ / "scripts" / "test.ps1").read_text(encoding="utf-8")
    assert '$env:MOODUO_IMAGEM = "mooduo:teste-$tema"' in ps1 and "^mooduo:teste-" in ps1
    assert ps1.index("if (-not $env:MOODUO_IMAGEM)") < ps1.index("run --rm --no-deps --build")


def test_roteiro_de_deploy_usa_tag_de_release_fixa():
    readme = (RAIZ / "deploy" / "README.md").read_text(encoding="utf-8")
    assert "mooduo:prod-AAAAMMDD" in readme and "docker tag mooduo:candidato-<tema> mooduo:prod-AAAAMMDD" in readme
    assert readme.index("checar_fiscal_antes_do_deploy.ps1   # usa a mesma MOODUO_IMAGEM") < readme.index("docker tag mooduo:candidato")
