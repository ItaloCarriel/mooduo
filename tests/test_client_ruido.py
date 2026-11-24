"""Erros de View Transition do navegador são ruído e não vão para o log de erros."""
import re
from pathlib import Path

JS = Path(__file__).resolve().parents[1] / "mooduo" / "web" / "static" / "mooduo.js"


def _filtro():
    m = re.search(r'unhandledrejection".*?if \(/(.+?)/i\.test', JS.read_text(encoding="utf-8"), re.S)
    assert m, "filtro de unhandledrejection não encontrado em mooduo.js"
    return re.compile(m.group(1), re.I)


def test_transicoes_de_tela_sao_ignoradas():
    filtro = _filtro()
    for msg in (
        "Transition was skipped",
        "Transition was aborted because of invalid state. ViewTransition opt-in disabled",
    ):
        assert filtro.search(msg), msg


def test_erros_reais_continuam_registrados():
    filtro = _filtro()
    for msg in ("Failed to fetch", "TypeError: x is undefined", "NetworkError when attempting to fetch resource."):
        assert not filtro.search(msg), msg
