import os

import pytest

from mooduo.config import settings
from mooduo.modules.manifest import (Manifest, ManifestError, auto_install_candidates, downstream,
                                     load_manifests, resolve_order)


def m(name, depends=(), **kw):
    return Manifest.from_dict({"name": name, "version": "1.0.0", "license": "X", "author": "T",
                               "runtime": "both", "depends": list(depends), **kw})


def test_dependencia_implicita_do_core():
    assert m("mooduo_x").depends == ["mooduo_core"]
    assert m("mooduo_core").depends == []


def test_ordem_topologica_deterministica():
    mods = {x.name: x for x in [m("mooduo_core"), m("b", ["mooduo_core"]), m("a", ["mooduo_core"]),
                                m("c", ["a", "b"])]}
    assert resolve_order(mods) == ["mooduo_core", "a", "b", "c"]
    assert resolve_order(mods, ["c"]) == ["mooduo_core", "a", "b", "c"]
    assert resolve_order(mods, ["a"]) == ["mooduo_core", "a"]


def test_ciclo_detectado():
    mods = {x.name: x for x in [m("mooduo_core"), m("a", ["b"]), m("b", ["a"])]}
    with pytest.raises(ManifestError, match="ciclo"):
        resolve_order(mods)


def test_dependencia_ausente():
    mods = {x.name: x for x in [m("mooduo_core"), m("a", ["fantasma"])]}
    with pytest.raises(ManifestError, match="fantasma"):
        resolve_order(mods)


def test_manifesto_invalido():
    with pytest.raises(ManifestError, match="obrigatórios"):
        Manifest.from_dict({"name": "x"})
    with pytest.raises(ManifestError, match="runtime"):
        m("x", runtime="marte")
    with pytest.raises(ManifestError, match="auto_install"):
        m("ponte", ["a"], auto_install=["b"])


def test_desinstalar_propaga_para_dependentes():
    mods = {x.name: x for x in [m("mooduo_core"), m("a"), m("b", ["a"]), m("c", ["b"]), m("d")]}
    assert downstream(mods, "a") == ["b", "c"]


def test_auto_install_modulo_ponte():
    mods = {x.name: x for x in [m("mooduo_core"), m("pos"), m("fiscal"),
                                m("ponte", ["pos", "fiscal"], auto_install=True)]}
    assert auto_install_candidates(mods, {"mooduo_core", "pos"}) == []
    assert auto_install_candidates(mods, {"mooduo_core", "pos", "fiscal"}) == ["ponte"]


def test_manifestos_reais_do_repositorio():
    mods = load_manifests(settings.addons_path)
    order = resolve_order(mods)
    assert order[0] == "mooduo_core"
    assert order.index("mooduo_sync") < order.index("mooduo_fiscal_br") < order.index("mooduo_pos_base")
    assert order.index("mooduo_pos_base") < order.index("mooduo_pos_restaurant")


def test_estado_dos_modulos_instalados(conn):
    st = dict(conn.execute("SELECT name, state FROM mooduo_module_state").fetchall())
    assert st["mooduo_core"] == "installed" and st["mooduo_sync"] == "installed"
    # módulo sob demanda: nos testes o conftest liga MOODUO_INSTALL_ALL=1, que instala também os sob demanda
    sob_demanda = "installed" if os.environ.get("MOODUO_INSTALL_ALL") == "1" else "uninstalled"
    assert st["mooduo_pos_restaurant"] == sob_demanda
