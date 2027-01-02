from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

import pytest

from mooduo.addons.mooduo_fatura.models import Linha, Movimento, Parcela, ParcelaBaixa, ParcelaBoleto
from mooduo.orm import AccessError, Filter
from mooduo.orm import custo_entrada_lab as E
from mooduo.orm.domain import Raw


def test_financeiro_projecao_nunca_expoe_valores_ou_documentos(monkeypatch):
    a, b, x, y = (uuid4() for _ in range(4))
    pai, parcela = uuid4(), uuid4()
    monkeypatch.setattr(E, "_ids_financeiros", lambda env, model: [pai] if model == "fin.movimento" else [parcela])
    for cls, metadado, valor, sigilos in (
        (Movimento, "tipo", "compra", ("nome", "valor_total", "ref", "comissao_valor", "total_debito")),
        (Linha, "tipo_linha", "custo", ("nome", "preco_unitario", "custo_adicional", "debito", "credito", "total")),
        (Parcela, "situacao", "aberta", ("valor", "saldo", "pago", "boleto_codigo")),
        (ParcelaBaixa, "estornada", False, ("valor",)),
        (ParcelaBoleto, "id", x, ("nome", "pdf")),
    ):
        rows = [
            {"id": x, "company_id": a, metadado: valor, **dict.fromkeys(sigilos, Decimal("873.15"))},
            {"id": y, "company_id": b},
        ]
        model = SimpleNamespace(
            _name=cls._name, _fields=cls._fields, ids=[x, y], env=SimpleNamespace(company_id=a),
            _select=lambda *args: rows,
        )
        assert E.projetar(model) == [{"id": x, "company_id": a, metadado: valor}]
        for campo in sigilos:
            assert E._requisitos(model, campo) is None
            for kwargs in ({"order": campo}, {"soma": campo}):
                with pytest.raises(AccessError):
                    E.escopar(model, Filter.TRUE, **kwargs)
            with pytest.raises(AccessError):
                E.escopar(model, Filter.eq(campo, "QA"))
        with pytest.raises(AccessError):
            E.escopar(model, Raw("TRUE"))
        esperado = Filter.eq("company_id", a)
        if cls in (Linha, Parcela):
            esperado = Filter.and_(esperado, Filter.in_("movimento_id", [pai]))
        elif cls in (ParcelaBaixa, ParcelaBoleto):
            esperado = Filter.and_(esperado, Filter.in_("parcela_id", [parcela]))
            if cls is ParcelaBaixa:
                esperado = Filter.and_(esperado, Filter.in_("pagamento_id", [pai]))
        assert E.escopar(model, Filter.TRUE) == esperado
        assert rows[0][sigilos[0]] == Decimal("873.15")


def test_pais_financeiros_consulta_acl_sem_extras_e_limite():
    cid, mid = uuid4(), uuid4()
    calls = []

    def select(*args):
        calls.append(args)
        return [{"id": mid}]

    env = {"fin.movimento": SimpleNamespace(_select=select)}
    class Env(dict):
        company_id = cid

    wrapped = Env(env)
    assert E._ids_financeiros(wrapped, "fin.movimento") == [mid]
    assert calls == [(Filter.eq("company_id", cid), "id", 5001, None)]
    wrapped["fin.movimento"]._select = lambda *args: [{"id": mid}] * 5001
    with pytest.raises(AccessError, match="5000"):
        E._ids_financeiros(wrapped, "fin.movimento")
