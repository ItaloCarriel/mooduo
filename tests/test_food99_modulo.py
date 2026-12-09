"""Módulo 99Food: manifesto, dependências e definições de configuração (sem chamadas à 99Food)."""

from pathlib import Path

import yaml

from mooduo.modules.manifest import load_manifests

ADDONS = Path(__file__).resolve().parents[1] / "mooduo" / "addons"


def _chaves(arquivo: Path) -> dict[str, dict]:
    dados = yaml.safe_load(arquivo.read_text(encoding="utf-8"))
    return {s["key"]: s for sec in dados["sections"] for g in sec["groups"] for s in g["settings"]}


def test_manifesto_do_food99_instala_sob_demanda_sem_depender_do_restaurante():
    # Sem dependência do restaurante: desinstalar o PDV não derruba a configuração da 99Food.
    m = load_manifests(ADDONS)["mooduo_food99"]
    assert m.depends == ["mooduo_core"]
    assert m.on_demand is True and m.auto_install is False


def test_configuracoes_do_food99_guardam_segredo_e_ficam_so_na_empresa():
    chaves = _chaves(ADDONS / "mooduo_food99" / "settings.yaml")
    assert set(chaves) == {"food99.client_id", "food99.client_secret", "food99.loja_id"}
    assert chaves["food99.client_secret"]["type"] == "secret"
    assert all(c["scope"] == "company" for c in chaves.values())


def test_restaurante_nao_duplica_as_credenciais_da_99food():
    chaves = _chaves(ADDONS / "mooduo_pos_restaurant" / "settings.yaml")
    assert not [k for k in chaves if "food99" in k]
