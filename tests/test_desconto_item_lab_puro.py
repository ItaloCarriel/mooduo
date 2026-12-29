from decimal import Decimal as D

import pytest

from mooduo.orm.desconto_item_lab import autorizar


def test_aumento_exige_direito_ativo():
    assert autorizar(0, D("0.001"), 0, 0, False, True, True)
    for ativa, direito in [(False, True), (True, False), (False, False)]:
        with pytest.raises(PermissionError, match="aumentar"):
            autorizar(0, 5, 0, 0, False, ativa, direito)


def test_manter_reduzir_sem_nova_concessao():
    assert not autorizar(10, 10, 10, 10, False, True, False)
    assert not autorizar(10, 5, 10, 10, False, True, False)
    assert not autorizar(0, 0, 0, 0, True, True, False)


@pytest.mark.parametrize("d", [(5, 0, 0, 0), (0, 5, 0, 0), (0, 0, 5, 0), (0, 0, 0, 5)])
def test_reparenting_com_desconto_recusado_mesmo_com_direito(d):
    with pytest.raises(PermissionError, match="transferir"):
        autorizar(*d, True, True, True)


def test_criacao_sem_concessao_nega_positivo_e_aceita_zero(monkeypatch):
    from types import SimpleNamespace
    from uuid import uuid4

    from mooduo.orm import desconto_item_lab as lab

    monkeypatch.setattr(lab, "ativo", lambda _: True)
    monkeypatch.setattr(lab, "_direito", lambda _: False)
    model = SimpleNamespace(env=SimpleNamespace(company_id=uuid4()))
    lab.validar_criacao(model, [{}, {"desconto": D("0")}])
    with pytest.raises(PermissionError, match="aumentar"):
        lab.validar_criacao(model, [{"desconto": D("5"), "ref": "OS/falsa"}])


def test_criacao_positiva_rele_pai_e_aplica_limite(monkeypatch):
    from types import SimpleNamespace
    from uuid import uuid4

    from mooduo.addons.mooduo_core import desconto
    from mooduo.orm import desconto_item_lab as lab

    cid, pid = uuid4(), uuid4()
    pai = SimpleNamespace(id=pid, company_id=cid, desconto_percentual=D("6"))
    eventos = []

    class Pais:
        ids = [pid]

        def browse(self, ids):
            assert ids == [pid]
            eventos.append("ler")
            return self

        def _travar_regra_mutacao_lab(self, perm):
            assert perm == "write"
            eventos.append("travar")

        def __iter__(self):
            return iter([pai])

    class Env:
        company_id = cid

        def __getitem__(self, nome):
            assert nome == "venda.pedido"
            return Pais()

    def limite(_env, efetivo, *, anterior):
        eventos.append(("limite", efetivo, anterior))
        if efetivo > 10:
            raise ValueError("limite")

    monkeypatch.setattr(lab, "ativo", lambda _: True)
    monkeypatch.setattr(lab, "_direito", lambda _: True)
    monkeypatch.setattr(desconto, "checar_limite_desconto", limite)
    model = SimpleNamespace(env=Env())
    lab.validar_criacao(model, [{"pedido_id": str(pid), "desconto": 4}])
    assert eventos == ["ler", "travar", "ler", ("limite", D("9.76"), D("6"))]
    with pytest.raises(ValueError, match="limite"):
        lab.validar_criacao(model, [{"pedido_id": pid, "desconto": 5}])
    with pytest.raises(PermissionError, match="aumentar"):
        lab.validar_criacao(model, [{"pedido_id": pid, "company_id": uuid4(), "desconto": 4}])
