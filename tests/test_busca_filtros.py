"""Buscas: filtros de situação/período/"meus" e agrupamentos declarados nas visões <search> abrem a lista sem erro."""

from __future__ import annotations

import datetime as dt
import uuid

import pytest
from fastapi.testclient import TestClient

from mooduo.orm.safe_api import _NINGUEM, _placeholder

# telas com filtros/agrupamentos novos (frente 2 da leva 2): modelo → filtros que precisam existir
NOVOS = {
    "venda.pedido": ["este_mes", "mes_passado", "meus"],
    "compra.pedido": ["hoje", "este_mes", "mes_passado", "meus"],
    "fin.movimento": ["hoje", "este_mes", "mes_passado", "vencidas"],
    "fin.parcela": ["vence_mes"],
    "svc.ordem": ["entrada_mes", "meus"],
    "core.parceiro": ["meus"],
    "ped.carrinho": ["hoje", "este_mes", "mes_passado"],
    "fin.diario": ["tipo_venda", "tipo_compra"],
    "pgto.forma": ["tipo_pix", "arquivados"],
    "catalogo.marca": ["minha", "compartilhados"],
}


class _Conn:
    def __init__(self, row):
        self.row = row

    def execute(self, *_a):
        row = self.row

        class R:
            def fetchone(self):
                return row
        return R()


class _Env:
    def __init__(self, user_id, row):
        self.user_id, self.company_id, self.conn = user_id, None, _Conn(row)


def test_placeholders_de_data_e_pessoa():
    hoje = dt.date.today()
    env = _Env(uuid.uuid4(), None)
    assert _placeholder("$inicio_mes", env) == hoje.replace(day=1)
    assert _placeholder("$amanha", env) == hoje + dt.timedelta(days=1)
    passado = _placeholder("$inicio_mes_passado", env)
    assert passado.day == 1 and passado < hoje.replace(day=1) and (hoje.replace(day=1) - passado).days <= 31
    assert _placeholder("$inicio_ano", env) == hoje.replace(month=1, day=1)
    assert _placeholder("$usuario", env) == env.user_id
    # sem parceiro ligado ao usuário: "meus" não traz nada (id que não existe), nunca "todos"
    assert _placeholder("$meu_parceiro", env) == _NINGUEM
    p = uuid.uuid4()
    assert _placeholder("$meu_parceiro", _Env(uuid.uuid4(), (p,))) == p
    assert _placeholder("$meu_parceiro", _Env(None, (p,))) == _NINGUEM


@pytest.fixture()
def web():
    from mooduo.web.app import app

    with TestClient(app) as c:
        yield c


def _spec(model):
    from mooduo.orm.registry import registry
    from mooduo.views import file_views, parse_arch, primary_view
    from pathlib import Path

    import mooduo
    views = file_views(Path(mooduo.__file__).parent / "addons")
    from mooduo.web.renderer import SearchSpec
    return SearchSpec(parse_arch(primary_view(views, model, "search").arch), registry.get(model))


def test_filtros_novos_estao_nas_buscas():
    for model, nomes in NOVOS.items():
        spec = _spec(model)
        for nome in nomes:
            assert nome in spec.filters, f"{model}: filtro {nome} sumiu da busca"


# Telas de serviço ficam de fora do teste web: abrir a lista cria os tipos de atendimento do ramo (garantir_tipos)
# e mudaria o ponto de partida de tests/test_servico_tipos.py.
WEB = sorted(m for m in NOVOS if not m.startswith("svc."))


@pytest.mark.parametrize("model", WEB)
def test_filtros_e_agrupamentos_abrem_a_lista(web, model):
    from mooduo.web.records import CONFIG

    web.post("/login", data={"login": "bruno", "senha": "mooduo"})
    base = CONFIG[model]["base"]
    if web.get(base).status_code != 200:
        pytest.skip(f"{base} não abre para este usuário/instalação")
    spec = _spec(model)
    for nome in spec.filters:
        r = web.get(base, params={"f": nome})
        assert r.status_code == 200, f"{base}?f={nome} → {r.status_code}"
    for g in spec.groups:
        r = web.get(base, params={"g": g})
        assert r.status_code == 200, f"{base}?g={g} → {r.status_code}"
