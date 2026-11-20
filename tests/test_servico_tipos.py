"""Serviços genéricos: tipo de atendimento, ativo com atributos e as regras que o tipo liga."""

from __future__ import annotations

from decimal import Decimal as D

import pytest
from fastapi.testclient import TestClient

from mooduo.addons.mooduo_service import servico as S
from mooduo.orm import Filter


def _cliente(env, nome="Dona do pet"):
    return env["core.parceiro"].create({"nome": nome, "tipo_pessoa": "fisica", "eh_cliente": True})


def _tipo(env, codigo):
    S.garantir_tipos(env)
    return env["svc.tipo"].search(Filter.eq("codigo", codigo), limit=1)


def test_presets_criam_os_tres_negocios_sem_duplicar(make_env):
    with make_env("A") as env:
        S.garantir_tipos(env)
        S.garantir_tipos(env)
        assert {t.codigo for t in env["svc.tipo"].search(Filter.TRUE)} >= {"oficina", "assistencia", "petshop"}
        assert env["svc.tipo"].search_count(Filter.eq("codigo", "petshop")) == 1
        pet = env["svc.ativo_tipo"].search(Filter.eq("codigo", "pet"), limit=1)
        assert pet.identificador_rotulo == "Microchip"
        assert {d["chave"] for d in S.definicoes_do_tipo(env, pet.id)} >= {"especie", "porte", "nascimento"}


def test_atributos_do_ativo_seguem_o_tipo(make_env):
    with make_env("A") as env:
        S.garantir_tipos(env)
        pet = env["svc.ativo_tipo"].search(Filter.eq("codigo", "pet"), limit=1)
        cli = _cliente(env)
        with pytest.raises(S.OsErro, match="Espécie"):                       # obrigatório do tipo (ao informar atributos)
            env["svc.ativo"].create({"nome": "Totó", "tipo_id": pet.id, "cliente_id": cli.id, "atributos": {"raca": "SRD"}})
        with pytest.raises(S.OsErro, match="opções"):
            env["svc.ativo"].create({"nome": "Totó", "tipo_id": pet.id, "atributos": {"especie": "Dragão"}})
        with pytest.raises(S.OsErro, match="data"):
            env["svc.ativo"].create({"nome": "Totó", "tipo_id": pet.id, "atributos": {"especie": "Cão", "nascimento": "ontem"}})
        a = env["svc.ativo"].create({"nome": "Totó", "tipo_id": pet.id, "cliente_id": cli.id,
                                     "atributos": {"especie": "Cão", "porte": "Pequeno", "inventado": "x"}})
        a = env["svc.ativo"].browse([a.id])
        assert a.atributos == {"especie": "Cão", "porte": "Pequeno"}          # chave que o tipo não declara some
        with pytest.raises(S.OsErro, match="Espécie"):                       # ao editar, o obrigatório vale
            a.write({"atributos": {"porte": "Grande"}})
        sem = env["svc.ativo"].create({"nome": "Mia", "tipo_id": pet.id})     # criar pela tela: sem atributos ainda
        assert env["svc.ativo"].browse([sem.id]).atributos == {}


def test_os_do_petshop_usa_o_ativo_o_prazo_e_nao_pede_veiculo(make_env):
    with make_env("A") as env:
        pet_t, cli = _tipo(env, "petshop"), _cliente(env)
        pet = env["svc.ativo_tipo"].search(Filter.eq("codigo", "pet"), limit=1)
        with pytest.raises(S.OsErro, match="pet"):                            # o tipo exige o ativo
            env["svc.ordem"].create({"parceiro_id": cli.id, "defeito": "Banho", "tipo_id": pet_t.id})
        ativo = env["svc.ativo"].create({"nome": "Totó", "tipo_id": pet.id, "cliente_id": cli.id, "identificador": "9810",
                                         "atributos": {"especie": "Cão"}})
        os_ = env["svc.ordem"].create({"parceiro_id": cli.id, "defeito": "Banho e tosa", "tipo_id": pet_t.id,
                                       "ativo_id": ativo.id})
        os_ = env["svc.ordem"].browse([os_.id])
        assert os_.atende == "ativo" and os_.equipamento == "Totó" and os_.numero_serie == "9810"
        assert os_.atributos == {"especie": "Cão"}
        assert os_.previsao_entrega == os_.data_entrada                       # prazo 0 do tipo, não os 5 dias padrão


def test_ordem_sem_tipo_continua_como_antes(make_env):
    with make_env("A") as env:
        cli = _cliente(env, "Cliente da oficina")
        os_ = env["svc.ordem"].create({"parceiro_id": cli.id, "defeito": "Não liga", "atende": "equipamento"})
        os_ = env["svc.ordem"].browse([os_.id])
        assert os_.tipo_id is None and os_.atende == "equipamento" and os_.previsao_entrega > os_.data_entrada


def test_tipo_com_checklist_obrigatorio_barra_o_recebimento(make_env):
    with make_env("A") as env:
        t, cli = _tipo(env, "oficina"), _cliente(env, "Cliente oficina")
        t.write({"exige_checklist": True, "exige_ativo": False})
        os_ = env["svc.ordem"].create({
            "parceiro_id": cli.id, "defeito": "Barulho", "tipo_id": t.id, "atende": "nenhum",
            "item_ids": [("create", {"descricao": "Revisão", "tipo": "servico", "quantidade": D("1"), "preco_unitario": D("50")})]})
        with pytest.raises(S.OsErro, match="checklist"):
            S.receber(env, env["svc.ordem"].browse([os_.id]))


def test_tipo_sem_comissao_recusa_lancar(make_env):
    with make_env("A") as env:
        t, cli = _tipo(env, "assistencia"), _cliente(env, "Cliente celular")
        t.write({"usa_comissao": False, "exige_ativo": False})
        os_ = env["svc.ordem"].create({"parceiro_id": cli.id, "defeito": "Tela", "tipo_id": t.id, "atende": "nenhum"})
        with pytest.raises(S.OsErro, match="comissão"):
            S.lancar_comissao(env, env["svc.ordem"].browse([os_.id]))


def test_telas_de_tipos_e_ativos_abrem_e_salvam_atributos():
    from mooduo.seed import ADMIN_PASSWORD
    from mooduo.web.app import app

    with TestClient(app) as c:
        assert c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 200
        for url in ("/servicos/tipos", "/servicos/tipos-ativo", "/servicos/ativos", "/servicos"):
            assert c.get(url).status_code == 200, url
        assert "Banho e tosa" in c.get("/servicos/tipos").text
        assert "Tipos de atendimento" in c.get("/servicos").text                  # menu Tabelas
