from pathlib import Path

from mooduo.modules import installer

ADDONS = Path(__file__).resolve().parents[1] / "mooduo" / "addons"


def test_only_installed_python_addons_are_imported(monkeypatch):
    imported = []
    monkeypatch.setattr(installer, "import_models", imported.extend)

    installer.import_bundled_models({"mooduo_x_cfop", "mooduo_core"}, ADDONS)

    assert imported == ["mooduo_core"]
