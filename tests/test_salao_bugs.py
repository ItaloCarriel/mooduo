"""SM-43: bugs do salão de beleza e da barbearia (telas de oficina, defeito obrigatório, textos de OS e fuso na agenda)."""

from __future__ import annotations

import datetime as dt

import pytest

from mooduo import db
from mooduo.addons.mooduo_service import servico as SV
from mooduo.addons.mooduo_service.servico import OsErro, termos_do_ramo
from mooduo.orm import Filter
from mooduo.views import resolve
from tests.test_petshop_ramo_telas import _tem_termo_oficina, _textos

RAMOS = ("salao", "barbearia")


def _arch(modelo: str, tipo: str, ramo: str, xml_id: str | None = None):
    with db.init_pool().connection() as conn:
        root, _p, _e = resolve(conn, modelo, tipo, ramo=ramo, xml_id=xml_id)
    return root


def _campos(root) -> set[str]:
    return {f.get("name") for f in root.iter("field")}


def _paginas(root) -> set[str]:
    return {p.get("name") for p in root.iter("page")}


@pytest.mark.parametrize("ramo", RAMOS)
def test_ficha_do_atendimento_sem_veiculo_equipamento_nem_pet(ramo):
    root = _arch("svc.ordem", "form", ramo, "mooduo_service.ordem_form")
    assert not {"veiculo", "equipamento", "ativo", "execucao"} & _paginas(root)
    grupos = {g.get("name"): g.get("invisible") or "" for g in root.iter("group")}
    assert "selo" not in grupos and "nota" not in grupos
    # o grupo de pet e consulta do pet shop também fica fora do salão (invisível por ramo)
    for nome in ("pet_obs", "pet_consulta"):
        assert nome not in grupos or ramo in grupos[nome]
    campos = {f.get("name"): f for f in root.iter("field")}
    assert campos["atende"].get("invisible") == "1" and campos["servico_campo"].get("invisible") == "1"
    rotulos = {f.get("name"): f.get("string") for f in root.iter("field")}
    assert rotulos["funcionario_id"] == "Profissional"
    assert rotulos["tipo_id"] == "Serviço"
    assert rotulos["defeito"] == "Observações do atendimento"


def test_ficha_da_oficina_continua_com_veiculo_e_defeito():
    root = _arch("svc.ordem", "form", "oficina", "mooduo_service.ordem_form")
    assert "veiculo" in _paginas(root)
    rotulos = {f.get("name"): f.get("string") for f in root.iter("field")}
    assert rotulos.get("funcionario_id") != "Profissional"
    assert rotulos.get("defeito") != "Observações do atendimento"


@pytest.mark.parametrize("ramo", RAMOS)
def test_listas_e_buscas_do_salao_sem_placa_serie_nem_equipamento(ramo):
    for tipo in ("list", "search"):
        campos = _campos(_arch("svc.ordem", tipo, ramo))
        assert not {"placa", "equipamento", "numero_serie", "modelo"} & campos, tipo
    assert {"placa", "equipamento"} <= _campos(_arch("svc.ordem", "list", "oficina"))


@pytest.mark.parametrize("ramo", RAMOS)
def test_cadastro_do_servico_sem_ativo_e_agenda_com_cadeira(ramo):
    tipo = _arch("svc.tipo", "form", ramo)
    assert not {"tipo_ativo_id", "exige_ativo"} & _campos(tipo)
    assert {"usa_agenda", "duracao_min", "usa_comissao"} <= _campos(tipo)
    ag = _arch("svc.agendamento", "form", ramo)
    assert "ativo_id" not in _campos(ag)
    cadeira = "Cadeira" if ramo == "barbearia" else "Cadeira ou sala"   # barbearia: só cadeira (mooduo_barbearia)
    assert {f.get("name"): f.get("string") for f in ag.iter("field")}["recurso_id"] == cadeira
    assert "ativo_id" in _campos(_arch("svc.agendamento", "form", "oficina"))


@pytest.mark.parametrize("ramo", RAMOS)
def test_textos_do_salao_nao_falam_em_oficina(ramo):
    for modelo, tipo in (("svc.ordem", "list"), ("svc.ordem", "search"), ("svc.agendamento", "form"),
                         ("svc.agendamento", "list"), ("svc.tipo", "list"), ("svc.papel", "form")):
        ruins = [t for t in _textos(_arch(modelo, tipo, ramo)) if _tem_termo_oficina(t)]
        assert ruins == [], (modelo, tipo, ruins)


def test_salao_cria_atendimento_sem_defeito_nem_veiculo(make_env):
    with make_env("A") as env:
        from mooduo.addons.mooduo_salao import servicos as SA
        from mooduo.addons.mooduo_settings.models import set_values

        set_values(env, {"servicos.tipo_padrao": "salao"})
        SA.garantir_servicos(env)
        cli = env["core.parceiro"].create({"nome": "Cliente do salão", "tipo_pessoa": "fisica", "eh_cliente": True})
        tipo = env["svc.tipo"].search(Filter.eq("codigo", "salao_escova"), limit=1)
        os_ = env["svc.ordem"].browse([env["svc.ordem"].create({"parceiro_id": cli.id, "tipo_id": tipo.id}).id])
        assert os_.defeito == tipo.nome and os_.atende == "nenhum"
        # sem serviço escolhido também abre (não cai no "veículo" da oficina)
        solto = env["svc.ordem"].browse([env["svc.ordem"].create({"parceiro_id": cli.id}).id])
        assert solto.defeito == "Atendimento" and solto.atende == "nenhum"
        # observação digitada vale
        com_obs = env["svc.ordem"].browse([env["svc.ordem"].create(
            {"parceiro_id": cli.id, "tipo_id": tipo.id, "defeito": "Alérgica a amônia"}).id])
        assert com_obs.defeito == "Alérgica a amônia"
        # o formulário antigo mandava atende=veiculo: no salão vira "nenhum" em vez de "Na oficina, informe o veículo"
        for atende in ("veiculo", "equipamento", ""):
            nova = env["svc.ordem"].browse([env["svc.ordem"].create(
                {"parceiro_id": cli.id, "tipo_id": tipo.id, "atende": atende}).id])
            assert nova.atende == "nenhum", atende
        set_values(env, {"servicos.tipo_padrao": ""})


def test_oficina_continua_exigindo_o_defeito(make_env):
    with make_env("A") as env:
        cli = env["core.parceiro"].create({"nome": "Cliente da oficina", "tipo_pessoa": "fisica", "eh_cliente": True})
        with pytest.raises(OsErro, match="defeito"):
            env["svc.ordem"].create({"parceiro_id": cli.id})


def test_textos_de_atendimento_no_salao_e_na_barbearia():
    for ramo in RAMOS:
        assert termos_do_ramo("OS aberta a partir do agendamento.", ramo).startswith("Atendimento aberto")
    assert SV.RAMOS_ATENDIMENTO == RAMOS


def test_rotulos_de_registro_do_salao_no_masculino():
    import mooduo.web.app  # noqa: F401  (monta as rotas e registra o RAMO_CFG)
    from mooduo.web.records import RAMO_CFG

    for ramo in RAMOS:
        cfg = RAMO_CFG[ramo]["svc.ordem"]
        assert cfg["one"] == "atendimento" and cfg["female"] is False
        assert RAMO_CFG[ramo]["svc.tipo"]["title"] == "Serviços"
    assert RAMO_CFG["petshop"]["svc.ordem"]["female"] is False


def test_data_da_agenda_aparece_como_foi_digitada_e_o_resto_no_fuso_da_empresa(monkeypatch):
    from mooduo.web import app as W
    from mooduo.web.renderer import fmt_datetime

    marcado = dt.datetime(2030, 3, 4, 10, 0)
    assert fmt_datetime("svc.agendamento", "inicio", marcado) == "04/03/2030 10:00"      # 10:00 digitado, 10:00 na tela
    assert fmt_datetime("svc.agendamento", "fim", marcado) == "04/03/2030 10:00"
    chamadas = []
    monkeypatch.setattr(W, "fmt_dt", lambda v: chamadas.append(v) or "convertido")
    assert fmt_datetime("svc.ordem", "data_entrada", marcado) == "convertido"             # instante real: converte
    assert chamadas == [marcado]
