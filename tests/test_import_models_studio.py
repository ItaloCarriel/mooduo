"""O lifespan importa os modelos de todos os módulos instalados (8f48e19). Módulo do Studio (``mooduo_x_cfop``,
gravado em ``mooduo_module_state`` pela migração 0004 da Entrada) não tem pacote Python: não pode derrubar a subida."""

from __future__ import annotations

import importlib

import pytest

from mooduo.modules.installer import import_models


def test_modulo_do_studio_sem_pacote_nao_derruba_a_importacao():
    import_models(["mooduo_core", "mooduo_x_cfop", "mooduo_x_nao_existe"])


def test_erro_de_importacao_de_verdade_continua_aparecendo(monkeypatch):
    real = importlib.import_module

    def falso(nome, *a, **k):
        if nome == "mooduo.addons.mooduo_core.models":
            raise ModuleNotFoundError("No module named 'dependencia_quebrada'", name="dependencia_quebrada")
        return real(nome, *a, **k)

    monkeypatch.setattr(importlib, "import_module", falso)
    with pytest.raises(ModuleNotFoundError):
        import_models(["mooduo_core"])
