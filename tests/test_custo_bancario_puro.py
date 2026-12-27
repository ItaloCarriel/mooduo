"""Teste de domínio/projeção dos modelos bancários reais, sem rede/DB externo."""
from types import SimpleNamespace
from uuid import uuid4

import pytest

from mooduo.addons.mooduo_fatura import models as M
from mooduo.orm import AccessError, Filter
from mooduo.orm import custo_entrada_lab as E
from mooduo.orm.domain import Raw


@pytest.mark.parametrize(("cls", "segredos"), [
    (M.ContaBancaria, ("agencia", "numero_conta", "titular", "nome")),
    (M.ConexaoBancaria, ("client_id", "chave_pix", "segredo_ref", "certificado_ref", "base_url", "ultima_falha")),
    (M.CobrancaPix, ("valor", "txid", "pix_copia_cola", "payload", "idempotency_key", "ultimo_erro")),
    (M.EventoWebhookBancario, ("corpo", "hash_corpo", "chave_evento", "erro")),
    (M.Extrato, ("saldo_inicial", "saldo_final", "arquivo_nome", "conta_arquivo")),
    (M.LancamentoExtratoBancario, ("descricao", "valor", "saldo", "txid", "e2eid", "documento")),
    (M.ConciliacaoBancaria, ("diferenca", "confianca", "regra", "observacao")),
])
def test_projecao_bancaria_somente_metadados(cls, segredos, monkeypatch):
    a, b, x, y, pai = (uuid4() for _ in range(5))
    monkeypatch.setattr(E, "_ids_financeiros", lambda env, model: [pai])
    assert cls._name in E.MODELOS_BANCARIOS
    rows = [
        {"id": x, "company_id": a, **dict.fromkeys(segredos, "QA-segredo")},
        {"id": y, "company_id": b, **dict.fromkeys(segredos, "QA-segredo")},
    ]
    model = SimpleNamespace(_name=cls._name, _fields=cls._fields, ids=[x, y],
                            env=SimpleNamespace(company_id=a), _select=lambda *args: rows)
    assert E.projetar(model) == [{"id": x, "company_id": a}]
    for campo in segredos:
        assert campo in cls._fields
        assert E._requisitos(model, campo) is None
        with pytest.raises(AccessError):
            E.escopar(model, Filter.eq(campo, "QA-segredo"))
        with pytest.raises(AccessError):
            E.escopar(model, Filter.TRUE, order=campo)
        with pytest.raises(AccessError):
            E.escopar(model, Filter.TRUE, soma=campo)
    with pytest.raises(AccessError):
        E.escopar(model, Raw("TRUE"))
    assert rows[0][segredos[0]] == "QA-segredo"


def test_escopo_bancario_vincula_pais_e_nulos_sem_usar_extras(monkeypatch):
    a, p = uuid4(), uuid4()
    chamadas = []
    monkeypatch.setattr(E, "_ids_financeiros", lambda env, name: chamadas.append(name) or [p])
    linha = SimpleNamespace(_name=M.LancamentoExtratoBancario._name,
                            _fields=M.LancamentoExtratoBancario._fields,
                            env=SimpleNamespace(company_id=a))
    dom = E.escopar(linha, Filter.TRUE)
    esperado = Filter.and_(Filter.eq("company_id", a), Filter.in_("conta_bancaria_id", [p]))
    for campo in ("extrato_id", "conexao_id", "movimento_id"):
        esperado = Filter.and_(esperado, Filter.or_(Filter.is_null(campo), Filter.in_(campo, [p])))
    assert dom == esperado
    assert chamadas == ["fin.conta_bancaria", "fin.extrato", "fin.conexao_bancaria", "fin.movimento"]
    chamadas.clear()
    conc = SimpleNamespace(_name=M.ConciliacaoBancaria._name, _fields=M.ConciliacaoBancaria._fields,
                            env=SimpleNamespace(company_id=a))
    assert E.escopar(conc, Filter.TRUE) == Filter.and_(
        Filter.and_(Filter.eq("company_id", a), Filter.in_("extrato_id", [p])), Filter.in_("movimento_id", [p]))
    assert chamadas == ["fin.extrato_bancario", "fin.movimento"]
