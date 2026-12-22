"""Regressão da composição do pagamento misto na interface real do caixa."""
import pathlib
import shutil
import subprocess

import pytest


def test_modal_pagamento_misto_com_centavos_e_quatro_formas():
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node indisponível")
    harness = pathlib.Path(__file__).with_name("pdv_pagamento_misto_harness.js")
    subprocess.run([node, str(harness)], check=True, timeout=20)
