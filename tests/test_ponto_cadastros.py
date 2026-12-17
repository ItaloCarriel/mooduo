"""Cadastros do ponto (jornada e vínculo): regras de negócio e permissão de administrador."""

from __future__ import annotations

import contextlib

import pytest

import mooduo.addons.mooduo_ponto.models  # noqa: F401  (registra ponto.jornada e ponto.vinculo)
from mooduo.orm import AccessError, DomainError, Filter
from tests.msg_helpers import funcionario, usuario


@contextlib.contextmanager
def _como(env, uid):
    """Troca o usuário do próprio ambiente (a transação do teste é a mesma) e devolve o anterior ao sair."""
    anterior = env.user_id
    env.user_id = uid
    try:
        yield env
    finally:
        env.user_id = anterior


def _admin(env):
    uid = usuario(env, "rh.ponto", env.company_id, admin=True)
    env.user_id = uid
    return env


def _jornada(env, nome="Comercial 44h", **extra):
    return env["ponto.jornada"].create({"nome": nome, **extra})


def test_cadastra_jornada_e_vinculo_como_administrador(make_env):
    with make_env("A") as env:
        _admin(env)
        jornada = _jornada(env, minutos_dia=528, tolerancia_atraso_min=10)
        pessoa = funcionario(env, "Ana Ponto")
        vinculo = env["ponto.vinculo"].create({"parceiro_id": pessoa.id, "jornada_id": jornada.id})
        assert vinculo.ativo is True
        assert vinculo.inicio is not None
        assert env["ponto.vinculo"].search_count(Filter.eq("parceiro_id", pessoa.id)) == 1


def test_carga_diaria_fora_da_faixa_e_recusada(make_env):
    with make_env("A") as env:
        _admin(env)
        with pytest.raises(DomainError, match="entre 1 e 1440"):
            _jornada(env, minutos_dia=0)
        with pytest.raises(DomainError, match="entre 1 e 1440"):
            _jornada(env, nome="Longa demais", minutos_dia=1441)


def test_tolerancia_negativa_e_recusada(make_env):
    with make_env("A") as env:
        _admin(env)
        with pytest.raises(DomainError, match="não podem ser negativas"):
            _jornada(env, tolerancia_extra_min=-5)


def test_so_um_vinculo_ativo_por_funcionario(make_env):
    with make_env("A") as env:
        _admin(env)
        jornada = _jornada(env)
        pessoa = funcionario(env, "Bruno Ponto")
        primeiro = env["ponto.vinculo"].create({"parceiro_id": pessoa.id, "jornada_id": jornada.id})
        with pytest.raises(DomainError, match="já tem um vínculo ativo"):
            env["ponto.vinculo"].create({"parceiro_id": pessoa.id, "jornada_id": jornada.id})
        primeiro.write({"ativo": False})
        novo = env["ponto.vinculo"].create({"parceiro_id": pessoa.id, "jornada_id": jornada.id})
        assert novo.ativo is True


def test_mesmo_funcionario_duas_vezes_no_mesmo_lote_e_recusado(make_env):
    with make_env("A") as env:
        _admin(env)
        jornada = _jornada(env)
        pessoa = funcionario(env, "Felipe Ponto")
        linha = {"parceiro_id": pessoa.id, "jornada_id": jornada.id}
        with pytest.raises(DomainError, match="mais de uma vez"):
            env["ponto.vinculo"].create_batch([dict(linha), dict(linha)])


def test_edicao_com_valor_invalido_e_recusada_e_nao_grava(make_env):
    with make_env("A") as env:
        _admin(env)
        jornada = _jornada(env, nome="Editável")
        pessoa = funcionario(env, "Gisele Ponto")
        vinculo = env["ponto.vinculo"].create({"parceiro_id": pessoa.id, "jornada_id": jornada.id,
                                               "inicio": "2026-03-01"})
        with pytest.raises(DomainError, match="entre 1 e 1440"):
            env["ponto.jornada"].browse([jornada.id]).write({"minutos_dia": 0})
        assert env["ponto.jornada"].browse([jornada.id]).minutos_dia == 480
        with pytest.raises(DomainError, match="fim não pode ser anterior"):
            env["ponto.vinculo"].browse([vinculo.id]).write({"fim": "2026-02-01"})


def test_fim_anterior_ao_inicio_e_recusado(make_env):
    with make_env("A") as env:
        _admin(env)
        jornada = _jornada(env)
        pessoa = funcionario(env, "Carla Ponto")
        with pytest.raises(DomainError, match="fim não pode ser anterior"):
            env["ponto.vinculo"].create({"parceiro_id": pessoa.id, "jornada_id": jornada.id,
                                         "inicio": "2026-03-10", "fim": "2026-03-01"})


def test_jornada_em_uso_por_vinculo_ativo_nao_arquiva(make_env):
    with make_env("A") as env:
        _admin(env)
        jornada = _jornada(env)
        pessoa = funcionario(env, "Diego Ponto")
        env["ponto.vinculo"].create({"parceiro_id": pessoa.id, "jornada_id": jornada.id})
        with pytest.raises(DomainError, match="vínculo ativo nesta jornada"):
            env["ponto.jornada"].browse([jornada.id]).archive()


def test_vinculo_nao_usa_jornada_arquivada(make_env):
    with make_env("A") as env:
        _admin(env)
        jornada = _jornada(env, nome="Antiga")
        env["ponto.jornada"].browse([jornada.id]).archive()
        pessoa = funcionario(env, "Elisa Ponto")
        with pytest.raises(DomainError, match="arquivada"):
            env["ponto.vinculo"].create({"parceiro_id": pessoa.id, "jornada_id": jornada.id})


def test_quem_nao_e_administrador_nao_cadastra_nem_altera(make_env):
    with make_env("A") as env:
        admin = _admin(env)
        jornada = _jornada(env)
        comum = usuario(env, "comum.ponto", env.company_id, admin=False)
        with _como(env, comum) as como_comum:
            with pytest.raises(AccessError, match="cadastrar"):
                como_comum["ponto.jornada"].create({"nome": "Invasora"})
            with pytest.raises(AccessError, match="alterar"):
                como_comum["ponto.jornada"].browse([jornada.id]).write({"minutos_dia": 60})
        assert admin["ponto.jornada"].browse([jornada.id]).minutos_dia == 480


def test_telas_de_cadastro_entram_no_menu_do_ponto():
    from mooduo.web.app import APPS  # noqa: I001  (o app primeiro: evita o import circular com records)
    from mooduo.web import ponto_cadastros_web  # noqa: F401  (registra a configuração das telas)
    from mooduo.web.records import CONFIG

    for modelo in ("ponto.jornada", "ponto.vinculo"):
        assert CONFIG[modelo]["app"] == "ponto"
        assert CONFIG[modelo]["admin_only"] is True
    ponto = next(a for a in APPS if a["key"] == "ponto")
    from mooduo.web.guarda_modulos import modulo_do_caminho

    for path in ("/ponto/cadastros/jornadas", "/ponto/cadastros/vinculos"):
        assert modulo_do_caminho(path, [ponto]) == "mooduo_ponto"
    assert ponto["menus"][-1][1] == [
        ("Jornadas", "/ponto/cadastros/jornadas"), ("Vínculos", "/ponto/cadastros/vinculos"),
    ]
