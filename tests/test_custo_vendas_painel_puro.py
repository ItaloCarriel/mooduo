from types import SimpleNamespace

import pytest

from mooduo.orm import AccessError
from mooduo.web import painel_comercial_executivo as E
from mooduo.web import painel_modulos as P


def test_builder_cruzado_recusa_antes_de_consultar(monkeypatch):
    env = SimpleNamespace(conn=object())
    monkeypatch.setattr(E, "modo_lab", lambda conn: conn is env.conn)
    for modelo in ("venda.pedido", "compra.pedido"):
        with pytest.raises(AccessError):
            E.dominio_comercial(env, modelo, None, None)
        with pytest.raises(AccessError):
            E.dados(env, modelo, None, None, recorte=None, cruzar=None)
        # Nem vazio ou facet de link antigo pode contornar o bloqueio.
        with pytest.raises(AccessError):
            P.filtro_lista(env, modelo, {"dp": "1", "dp_vazio": "1"})
        with pytest.raises(AccessError):
            P.facet_lista(env, modelo, {"dp": "1"})
    monkeypatch.setattr(E, "modo_lab", lambda conn: False)
    E.exigir_painel_executivo(env)
