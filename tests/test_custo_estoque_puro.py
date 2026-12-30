from types import SimpleNamespace
from uuid import uuid4

import pytest

from mooduo.orm import AccessError, Filter
from mooduo.orm import custo_estoque_lab as E
from mooduo.orm.domain import Raw


def test_escopo_movimento_sem_zerar_custo(monkeypatch):
    a, b, x, y = [uuid4() for _ in range(4)]
    fields = {n: SimpleNamespace(column=True, custom=False)
              for n in ("id", "company_id", "quantidade", "custo_unitario", "x_custo")}
    rows = [{"id": x, "company_id": a, "quantidade": 2, "custo_unitario": 14, "x_custo": 14},
            {"id": y, "company_id": b, "quantidade": 3, "custo_unitario": 19, "x_custo": 19}]
    model = SimpleNamespace(env=SimpleNamespace(company_id=a), _fields=fields, ids=[x, y],
                            _select=lambda *_: rows)
    rights = set()
    monkeypatch.setattr(E, "leitura_economica_parcial_no_lab", lambda _, c: c in rights)
    for grant in (None, E.VALORIZACAO, E.VER_CUSTO):
        if grant:
            rights.add(grant)
        projetado = E.projetar(model)
        assert all("x_custo" not in r for r in projetado)
        assert projetado[1]["quantidade"] == 3 and "custo_unitario" not in projetado[1]
        if grant != E.VER_CUSTO:
            assert "custo_unitario" not in projetado[0]
            with pytest.raises(AccessError):
                E.escopar(model, Filter.TRUE, soma="custo_unitario")
        else:
            assert projetado[0]["custo_unitario"] == 14
            assert E.escopar(model, Filter.TRUE, soma="custo_unitario") == Filter.eq("company_id", a)
        with pytest.raises(AccessError):
            E.escopar(model, Raw("true"))
        with pytest.raises(AccessError):
            E.escopar(model, Filter.eq("x_custo", 14))
    assert rows[0]["custo_unitario"] == 14 and rows[1]["custo_unitario"] == 19


def test_preco_explicito_manual_tem_direito_independente(monkeypatch):
    env = SimpleNamespace(conn=object())
    monkeypatch.setattr(E, "modo_lab", lambda _: False)
    monkeypatch.setattr(E, "informar_custo_estoque_parcial_no_lab", lambda _: False)
    assert E.pode_informar_custo_manual(env)
    E.exigir_custo_manual(env)
    monkeypatch.setattr(E, "modo_lab", lambda _: True)
    assert not E.pode_informar_custo_manual(env)
    with pytest.raises(AccessError, match="compra manual"):
        E.exigir_custo_manual(env)
    monkeypatch.setattr(E, "informar_custo_estoque_parcial_no_lab", lambda _: True)
    E.exigir_custo_manual(env)


def test_livro_entrada_publica_e_servico_privado(monkeypatch):
    from mooduo.addons.mooduo_entrada.models import Movimento
    from mooduo.orm import Model, operacoes
    from mooduo.orm.safe_api import SafeModel
    from mooduo.orm.safe_eval import SandboxError

    a, b, rid = uuid4(), uuid4(), uuid4()
    env = SimpleNamespace(conn=object(), company_id=a, acesso=SimpleNamespace(exigir=lambda *_: None))
    m = Movimento(env, [{"id": rid}])
    calls = []
    lab = True
    monkeypatch.setattr(operacoes, "modo_lab", lambda _: lab)
    monkeypatch.setattr(Model, "create_batch", lambda _, rows: calls.append(("create", rows)) or m)
    monkeypatch.setattr(Model, "write", lambda _, vals: calls.append(("write", vals)) or m)
    row = {"company_id": a, "origem": "fatura_compra", "custo_unitario": 23}
    with pytest.raises(AccessError):
        m.create(row)
    with pytest.raises(AccessError):
        m.write({"custo_unitario": 99})
    with pytest.raises(AccessError):
        m._registrar_lote([row, {**row, "company_id": b}])
    assert calls == []
    assert m._registrar_movimento(row) is m
    assert calls == [("create", [row])]
    proxy = object.__new__(SafeModel)
    for nome in ("_registrar_lote", "_registrar_movimento", "_create_batch_validando_saida"):
        with pytest.raises(SandboxError):
            proxy._safe_get(nome)
    lab = False
    assert m.create(row) is m
    assert m.write({"custo_unitario": 99}) is m
    assert calls == [("create", [row]), ("create", [row]), ("write", {"custo_unitario": 99})]


def test_livro_nativo_preserva_validacao_de_saldo(monkeypatch):
    from decimal import Decimal

    from mooduo.addons.mooduo_entrada.models import Movimento
    from mooduo.addons.mooduo_settings import models as settings
    from mooduo.orm import Model, operacoes

    a, ponto, produto = uuid4(), uuid4(), uuid4()
    chamadas = []

    def execute(sql, params):
        chamadas.append(sql)
        return SimpleNamespace(fetchone=lambda: (Decimal("1"),))

    env = SimpleNamespace(conn=SimpleNamespace(execute=execute), company_id=a, company_ids=[a],
                          acesso=SimpleNamespace(exigir=lambda *_: None))
    env.with_company = lambda _: env
    m = Movimento(env, [])
    monkeypatch.setattr(operacoes, "modo_lab", lambda _: True)
    monkeypatch.setattr(settings, "get_value", lambda _, key: key == "estoque.validar_saida")
    monkeypatch.setattr(Model, "create_batch", lambda _, rows: chamadas.append("gravaria") or m)
    row = {"company_id": a, "produto_id": produto, "ponto_id": ponto, "tipo": "saida",
           "quantidade": Decimal("-2")}
    with pytest.raises(AccessError):
        m.create(row)
    assert not chamadas
    with pytest.raises(ValueError, match="Saldo insuficiente"):
        m._registrar_movimento(row)
    assert "gravaria" not in chamadas
    assert any("FOR UPDATE" in s for s in chamadas)
    assert m._registrar_movimento({**row, "quantidade": Decimal("-1")}) is m
    assert chamadas[-1] == "gravaria"
