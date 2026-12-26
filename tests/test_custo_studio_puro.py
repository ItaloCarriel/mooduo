from types import SimpleNamespace

import pytest

from mooduo.orm import fields as F, Filter
from mooduo.orm import custo_studio_lab as C
from mooduo.orm.safe_eval import SandboxError


class Produto:
    _name = "core.produto"
    _fields = {"nome": F.Char(), "valor_compra": F.Numeric(),
               "company_id": F.Many2one("core.company"), "x_copia": F.Numeric(custom=True)}


def test_studio_politica_conservadora(monkeypatch):
    p = Produto()
    p.env = SimpleNamespace(conn=None)
    monkeypatch.setattr(C, "modo_lab", lambda _conn: True)
    C.validar_campos(p, ["nome"])
    C.validar_campos(p, ["display_name"], leitura=True)
    C.validar_consulta(p, Filter.eq("nome", "Produto"), "nome desc")
    for campo in ("valor_compra", "company_id", "x_copia"):
        with pytest.raises(SandboxError):
            C.validar_campos(p, [campo], leitura=True)
        with pytest.raises(SandboxError):
            C.validar_consulta(p, Filter.eq(campo, 1))
    with pytest.raises(SandboxError):
        C.validar_consulta(p, Filter.TRUE, "valor_compra desc")
    monkeypatch.setattr(C, "modo_lab", lambda _conn: False)
    C.validar_campos(p, ["valor_compra"])
