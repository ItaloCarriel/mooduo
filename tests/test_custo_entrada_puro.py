from types import SimpleNamespace

import pytest

from mooduo.orm import AccessError
from mooduo.orm.custo_entrada_lab import MODELOS_ENTRADA as MODELOS
from mooduo.orm.custo_entrada_lab import exigir_web, modelo_relacionado


class Conn:
    def __init__(self, db):
        self.db = db
        self.calls = []

    def execute(self, sql):
        self.calls.append(sql)
        assert sql == "SELECT current_database()"
        return self

    def fetchone(self):
        return (self.db,)


def test_entrada_recusa_apenas_em_lab_e_sem_consulta_de_documentos(monkeypatch):
    env = SimpleNamespace(conn=Conn("mooduo_test_entrada"))
    monkeypatch.delenv("MOODUO_ACESSO_OPERACIONAL_LAB", raising=False)
    for model in MODELOS:
        exigir_web(env, model)
    assert env.conn.calls == []
    monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
    for model in MODELOS:
        with pytest.raises(AccessError, match="Entrada de mercadoria"):
            exigir_web(env, "core.produto", model)
    assert len(env.conn.calls) == len(MODELOS)
    exigir_web(env, "entrada.cfop", "entrada.cfop_regra", "core.produto")
    assert len(env.conn.calls) == len(MODELOS)
    with pytest.raises(AccessError, match="banco de teste"):
        exigir_web(SimpleNamespace(conn=Conn("mooduo_producao")), "entrada.nota")


def test_resolve_vinculo_uuid_e_many2one_nativos():
    from mooduo.addons.mooduo_fatura.models import Movimento, PedidoCompra

    assert modelo_relacionado(PedidoCompra, "nota_entrada_id") == "entrada.nota"
    assert modelo_relacionado(Movimento, "entrada_nota_id") == "entrada.nota"
    assert modelo_relacionado(PedidoCompra, "nome") is None
    assert modelo_relacionado(Movimento, "nao_existe") is None


def test_projecao_campo_nativo_direitos_e_empresa(monkeypatch):
    from decimal import Decimal
    from uuid import uuid4

    from mooduo.addons.mooduo_entrada.models import Item, Nota
    from mooduo.orm import Filter
    from mooduo.orm import custo_entrada_lab as E
    from mooduo.orm.politica_custo import VER_CUSTO, VER_MARGEM

    a, b, i, j, na, nb = (uuid4() for _ in range(6))
    direitos = set()
    monkeypatch.setattr(E, "_direitos", lambda env: direitos)
    monkeypatch.setattr(E, "_notas_autorizadas", lambda env, ids=None: [na])
    rows = [
        {"id": i, "company_id": a, "nota_id": na, "n": 1, "descricao": "QA", "valor_unitario": Decimal("12"),
         "margem_varejo": Decimal("25"), "calculo": {"valor": 12}, "x_custo": Decimal("12")},
        {"id": j, "company_id": b, "nota_id": nb, "n": 1, "descricao": "QB", "valor_unitario": Decimal("98")},
    ]
    model = SimpleNamespace(_name=Item._name, _fields=Item._fields, ids=[i, j],
                            env=SimpleNamespace(company_id=a),
                            _select=lambda *args: rows)
    assert all("valor_unitario" not in r for r in E.projetar(model))
    with pytest.raises(AccessError):
        E.escopar(model, Filter.TRUE, order="valor_unitario")
    direitos.add(VER_CUSTO)
    out = E.projetar(model)
    assert out[0]["valor_unitario"] == 12 and "valor_unitario" not in out[1]
    assert "margem_varejo" not in out[0] and "calculo" not in out[0] and "x_custo" not in out[0]
    assert E.escopar(model, Filter.TRUE, order="valor_unitario") == Filter.and_(Filter.eq("company_id", a), Filter.in_("nota_id", [na]))
    rows[0]["nota_id"] = nb
    assert "valor_unitario" not in E.projetar(model)[0]
    rows[0]["nota_id"] = na
    direitos.add(VER_MARGEM)
    assert E.projetar(model)[0]["margem_varejo"] == 25
    direitos.remove(VER_CUSTO)
    assert "margem_varejo" not in E.projetar(model)[0]
    assert rows[0]["valor_unitario"] == 12 and rows[0]["calculo"] == {"valor": 12}
    assert E._requisitos(Nota, "xml") is None
    assert E._requisitos(Nota, "compra_id", filtro=True) == frozenset()
    assert E._requisitos(Nota, "compra_id") is None


def test_dfe_projecao_nativa_sem_valor_erro_e_conteudo():
    from uuid import uuid4

    from mooduo.addons.mooduo_dfe.models import Documento, Erro, Ponteiro
    from mooduo.addons.mooduo_entrada.models import Nota
    from mooduo.orm import Filter
    from mooduo.orm import custo_entrada_lab as E

    a, b, x, y = (uuid4() for _ in range(4))
    assert E.modelo_relacionado(Nota, "documento_id") == "dfe.documento"
    for cls, secretos in ((Documento, ("valor", "xml", "pdf", "sha256")),
                          (Erro, ("mensagem", "detalhe", "conteudo")),
                          (Ponteiro, ("ultimo_motivo",))):
        rows = [{"id": x, "company_id": a, **dict.fromkeys(secretos, "QA")},
                {"id": y, "company_id": b}]
        model = SimpleNamespace(_name=cls._name, _fields=cls._fields, ids=[x, y],
                                env=SimpleNamespace(company_id=a),
                                _select=lambda *args: rows)
        assert E.projetar(model) == [{"id": x, "company_id": a}]
        assert E.escopar(model, Filter.TRUE) == Filter.and_(Filter.TRUE, Filter.eq("company_id", a))
        for campo in secretos:
            assert E._requisitos(model, campo) is None
            with pytest.raises(AccessError):
                E.escopar(model, Filter.eq(campo, "QA"))
