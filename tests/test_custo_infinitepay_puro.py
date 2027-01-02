"""Projeção da cobrança: sem quantias, link, referência ou detalhe financeiro."""
from types import SimpleNamespace
from uuid import uuid4

import pytest

from mooduo.addons.mooduo_infinitepay.models import Cobranca
from mooduo.orm import AccessError, Filter
from mooduo.orm import custo_entrada_lab as E


def test_projecao_cobranca_e_pais(monkeypatch):
    a, b, x, y, linha, pagamento = (uuid4() for _ in range(6))
    segredos = ("referencia", "valor_centavos", "url", "detalhe")
    modelos = {"fin.movimento_linha": [linha], "fin.movimento": [pagamento]}
    chamadas = []

    def pais(env, nome):
        chamadas.append(nome)
        return modelos[nome]

    monkeypatch.setattr(E, "_ids_financeiros", pais)
    rows = [{"id": rid, "company_id": cid, "estado": "fila",
             **dict.fromkeys(segredos, "QA-reservado")}
            for rid, cid in ((x, a), (y, b))]
    model = SimpleNamespace(_name=Cobranca._name, _fields=Cobranca._fields,
                            ids=[x, y], env=SimpleNamespace(company_id=a),
                            _select=lambda *args: rows)
    assert E.projetar(model) == [{"id": x, "company_id": a, "estado": "fila"}]
    for campo in segredos:
        assert campo in Cobranca._fields
        assert E._requisitos(model, campo) is None
        for action in (
            lambda: E.escopar(model, Filter.eq(campo, None)),
            lambda: E.escopar(model, Filter.TRUE, order=campo),
            lambda: E.escopar(model, Filter.TRUE, soma=campo),
        ):
            with pytest.raises(AccessError, match="permissão insuficiente"):
                action()
    assert E.escopar(model, Filter.TRUE) == Filter.and_(
        Filter.and_(Filter.eq("company_id", a), Filter.in_("linha_id", [linha])),
        Filter.or_(Filter.is_null("pagamento_id"), Filter.in_("pagamento_id", [pagamento])),
    )
    assert chamadas == ["fin.movimento_linha", "fin.movimento"]
