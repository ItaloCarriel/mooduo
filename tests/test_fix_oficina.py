"""Correções da auditoria (SM-47) na Oficina: ano e quilometragem válidos, rótulo de mecânico e textos do ramo."""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import pytest

from mooduo.orm import Filter
from mooduo.views import all_views, resolve

ROOT = Path(__file__).resolve().parents[1] / "mooduo"


def test_ano_do_veiculo_precisa_ser_plausivel(make_env):
    with make_env("A") as env:
        v = env["svc.veiculo"].create({"nome": "Carro", "placa": "RTY4U56", "ano": 2018})
        assert v.ano == 2018
        for ruim in (18, 1850, dt.date.today().year + 5, -2020):
            with pytest.raises(ValueError, match="Ano inválido"):
                env["svc.veiculo"].create({"nome": "Carro", "placa": "RTY4U57", "ano": ruim})
        with pytest.raises(ValueError, match="Ano inválido"):
            v.write({"ano": 3000})
        v.write({"ano": dt.date.today().year + 1})           # modelo do ano que vem existe


def test_quilometragem_negativa_nao_grava(make_env):
    from mooduo.addons.mooduo_service import servico as SV

    with make_env("A") as env:
        cli = env["core.parceiro"].create({"nome": "Cliente Km", "tipo_pessoa": "fisica", "eh_cliente": True,
                                           "cpf_cnpj": "12345678909"})
        v = env["svc.veiculo"].create({"nome": "Carro", "placa": "KJH7G89"})
        with pytest.raises(SV.OsErro, match="não pode ser negativa"):
            env["svc.ordem"].create({"parceiro_id": cli.id, "defeito": "Ruído", "atende": "veiculo", "veiculo_id": v.id, "quilometragem": -10})
        with pytest.raises(ValueError, match="não pode ser negativa"):
            env["svc.veiculo_km"].create({"veiculo_id": v.id, "quilometragem": -1})
        env["svc.veiculo_km"].create({"veiculo_id": v.id, "quilometragem": 0})   # zero km vale


def test_os_da_oficina_chama_quem_atende_de_mecanico(conn):
    from mooduo.config import settings

    inst = {r[0] for r in conn.execute("SELECT name FROM mooduo_module_state WHERE state = 'installed'")}
    root, _p, _e = resolve(conn, "svc.ordem", "form", views=all_views(conn, installed=inst), ramo="oficina",
                           xml_id="mooduo_service.ordem_form")
    campo = next(f for f in root.iter("field") if f.get("name") == "funcionario_id")
    assert campo.get("string") == "Mecânico"
    root2, _p, _e = resolve(conn, "svc.ordem", "form", views=all_views(conn, installed=inst), ramo="salao",
                            xml_id="mooduo_service.ordem_form")
    campo2 = next(f for f in root2.iter("field") if f.get("name") == "funcionario_id")
    assert campo2.get("string") != "Mecânico"


def test_textos_do_ramo_sem_vazar_outro_ramo():
    painel = (ROOT / "web" / "templates" / "painel_ramo.html").read_text("utf-8")
    assert "aparece aqui, por {{ rotulos.profissional|lower }}." in painel
    assert "banhista" not in (ROOT / "web" / "records.py").read_text("utf-8").split('"svc.recurso"', 1)[1].split('"svc.agendamento"', 1)[0]
