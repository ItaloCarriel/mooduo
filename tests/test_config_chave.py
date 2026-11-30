"""MOODUO_SECRET_KEY: sem valor padrão em produção, chave gerada e guardada fora dela (auditoria, achado A6)."""

from __future__ import annotations

import pytest

from mooduo import config


@pytest.fixture()
def ambiente(monkeypatch, tmp_path):
    monkeypatch.delenv("MOODUO_SECRET_KEY", raising=False)
    monkeypatch.delenv("MOODUO_AMBIENTE", raising=False)
    monkeypatch.setenv("MOODUO_DATA_DIR", str(tmp_path))
    return monkeypatch, tmp_path


def test_chave_definida_e_usada_como_esta(ambiente):
    mp, _ = ambiente
    mp.setenv("MOODUO_SECRET_KEY", "uma-chave-propria-bem-longa")
    mp.setenv("MOODUO_AMBIENTE", "producao")
    assert config.resolver_chave_secreta() == "uma-chave-propria-bem-longa"


@pytest.mark.parametrize("valor", ["", "troque-esta-chave-em-producao", "dev-inseguro-troque"])
def test_producao_nao_sobe_sem_chave_propria(ambiente, valor):
    mp, _ = ambiente
    mp.setenv("MOODUO_SECRET_KEY", valor)
    mp.setenv("MOODUO_AMBIENTE", "producao")
    with pytest.raises(RuntimeError, match="MOODUO_SECRET_KEY"):
        config.resolver_chave_secreta()


def test_fora_de_producao_o_valor_de_exemplo_continua_valendo(ambiente):
    """Trocar a chave desloga todos e invalida a senha do certificado guardada: não muda sozinha."""
    mp, pasta = ambiente
    mp.setenv("MOODUO_SECRET_KEY", "troque-esta-chave-em-producao")
    assert config.resolver_chave_secreta() == "troque-esta-chave-em-producao"
    assert not (pasta / "secret_key").exists()


def test_sem_chave_gera_uma_vez_e_reaproveita(ambiente):
    _, pasta = ambiente
    primeira = config.resolver_chave_secreta()
    assert len(primeira) >= 48
    assert (pasta / "secret_key").read_text(encoding="utf-8").strip() == primeira
    assert config.resolver_chave_secreta() == primeira
