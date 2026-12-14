"""Log 810 (/contas/pagar): "Uncaught SyntaxError: Unexpected end of JSON input" em mooduo.js.

A lista que desliga o exportar (iod = None) deixa ``<script id="io-dados">`` vazio; o bloco do Exportar fazia
``JSON.parse("")`` e quebrava o resto do arquivo. Agora, sem dados, o bloco simplesmente não monta o diálogo."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

JS = Path(__file__).resolve().parents[1] / "mooduo/web/static/mooduo.js"
SRC = JS.read_text(encoding="utf-8")


def _bloco_exportar() -> str:
    ini = SRC.find("// Exportar dados: campos disponíveis")
    assert ini > 0
    fim = SRC.find("})();", ini) + len("})();")
    return SRC[ini:fim]


def test_bloco_exportar_nao_faz_json_parse_sem_protecao():
    bloco = _bloco_exportar()
    assert "JSON.parse(dadosEl.textContent);" not in bloco
    assert "try { dados = JSON.parse(" in bloco and "if (!dados" in bloco


@pytest.mark.skipif(not shutil.which("node"), reason="sem node no ambiente")
def test_bloco_exportar_com_io_dados_vazio_nao_lanca():
    script = """
    var els = {"io-dados": {textContent: ""}};
    var document = {getElementById: function (id) { return els[id] || null; },
                    querySelector: function () { return {querySelector: function () { return null; }}; }};
    """ + _bloco_exportar() + "\nconsole.log('ok');"
    r = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == "ok"
