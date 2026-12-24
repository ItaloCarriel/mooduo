"""Prova fiscal interna sem acesso a banco real, emissão ou gateway."""
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

import pytest

from mooduo.addons.mooduo_catalogo.promocoes import Brinde
from mooduo.addons.mooduo_entrada import promocoes_brindes as P
from mooduo.orm import AccessError


def _mock_destino(monkeypatch):
    cid, parceiro = uuid4(), uuid4()
    env = SimpleNamespace(company_id=cid, company_ids=[cid])
    doc = {"parceiro": str(parceiro), "consumidor_final": True}
    row = {"id": parceiro, "nome": "Cliente sintético", "cpf_cnpj": "52998224725",
           "inscricao_estadual": "", "estado": "RO", "municipio_ibge": "1100205",
           "logradouro": "Rua Teste", "numero": "1", "bairro": "Teste",
           "cidade": "Porto Velho", "cep": "76800000"}
    def rows(e, sql, args):
        assert e is env and args == (parceiro, cid)
        assert "company_id" in sql and "FOR SHARE NOWAIT" in sql and "eh_cliente" in sql
        return [dict(row)]
    monkeypatch.setattr(P.U, "_rows", rows)
    return env, doc, row


def test_destino_exato_nao_duplica_documento_e_endereco(monkeypatch):
    env, doc, row = _mock_destino(monkeypatch)
    d = P._destino_fiscal(env, doc)
    assert set(d) == {"parceiro", "uf", "municipio", "ind_ie", "ind_final", "identidade"}
    assert d["ind_ie"] == 9 and d["ind_final"] is True and len(d["identidade"]) == 64
    assert row["cpf_cnpj"] not in repr(d) and row["logradouro"] not in repr(d)
    row["numero"] = "2"
    assert P._destino_fiscal(env, doc)["identidade"] != d["identidade"]
    with pytest.raises(ValueError, match="perfil fiscal"):
        P._destino_fiscal(env, {**doc, "consumidor_final": "sim"})
    with pytest.raises(ValueError, match="pessoa física"):
        P._destino_fiscal(env, {**doc, "consumidor_final": False})
    row["cpf_cnpj"] = "00000000000"
    with pytest.raises(ValueError, match="CPF/CNPJ"):
        P._destino_fiscal(env, doc)


def test_destinatario_indisponivel_e_endereco_incompleto(monkeypatch):
    env, doc, row = _mock_destino(monkeypatch)
    row["municipio_ibge"] = ""
    with pytest.raises(ValueError, match="Endereço fiscal completo"):
        P._destino_fiscal(env, doc)
    monkeypatch.setattr(P.U, "_rows", lambda *args: [])
    with pytest.raises(AccessError):
        P._destino_fiscal(env, doc)


def test_prova_fiscal_seleciona_aprovacao_por_produto_e_cenario(monkeypatch):
    env, doc, _ = _mock_destino(monkeypatch)
    ponto, produto, regra, campanha = uuid4(), uuid4(), uuid4(), uuid4()
    env.conn = SimpleNamespace(execute=lambda *args: SimpleNamespace(fetchone=lambda: (1,)))
    monkeypatch.setattr(P.F, "_travar", lambda e: None)
    monkeypatch.setattr(P.clock, "hoje", lambda e: date(2026, 12, 23))
    calls = []
    def vigente(e, **kw):
        calls.append(kw)
        return {"aprovacao": "id-da-fixture"}
    monkeypatch.setattr(P.F, "aprovada_vigente", vigente)
    b = Brinde(str(campanha), str(regra), "1", str(produto), Decimal(1), Decimal(2))
    plano = P._plano((b,))
    fiscal = P._fiscal_do_plano(env, plano, ponto, doc)
    assert calls == [{"produto": str(produto), "ponto": ponto, "uf_destino": "RO",
                      "municipio_destino": "1100205", "ind_ie": 9, "ind_final": True,
                      "dia": date(2026, 12, 23)}]
    assert P._prova_linha(fiscal, str(produto))["aprovacao"] == {"aprovacao": "id-da-fixture"}
