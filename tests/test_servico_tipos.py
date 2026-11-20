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
        t.write({"exige_checklist": True, "exige_ativo": False, "exige_aprovacao": False})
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


# ---------------------------------------------------------------- incremento 2: situações, transições e aprovação
def _os_com_item(env, tipo, cliente, valor="50"):
    return env["svc.ordem"].create({
        "parceiro_id": cliente.id, "defeito": "Teste", "tipo_id": tipo.id, "atende": "nenhum",
        "item_ids": [("create", {"descricao": "Serviço", "tipo": "servico", "quantidade": D("1"),
                                 "preco_unitario": D(valor)})]})


def test_os_do_tipo_comeca_na_primeira_situacao_e_so_segue_as_transicoes(make_env):
    with make_env("A") as env:
        t, cli = _tipo(env, "oficina"), _cliente(env, "Cliente fluxo")
        t.write({"exige_ativo": False})
        os_ = env["svc.ordem"].browse([_os_com_item(env, t, cli).id])
        assert env["svc.situacao"].browse([os_.situacao_id]).nome == "Orçamento"
        with pytest.raises(S.OsErro, match="só pode ir para"):                 # Orçamento -> Em execução não existe
            S.mudar_situacao(env, os_, env["svc.situacao"].search(Filter.eq("codigo", "oficina_execucao"), limit=1).id)
        ag = env["svc.situacao"].search(Filter.eq("codigo", "oficina_aguardando"), limit=1)
        os_ = S.mudar_situacao(env, os_, ag.id)
        assert env["svc.situacao"].browse([os_.situacao_id]).nome == "Aguardando aprovação"
        textos = [e.descricao for e in env["svc.evento"].search(Filter.eq("ordem_id", os_.id), order="quando, id")]
        assert textos[0].startswith("OS ") and "Situação: Orçamento" in textos and "Situação: Aguardando aprovação" in textos


def test_aprovacao_do_cliente_libera_o_recebimento(make_env):
    with make_env("A") as env:
        t, cli = _tipo(env, "oficina"), _cliente(env, "Cliente aprova")
        t.write({"exige_ativo": False})
        os_ = env["svc.ordem"].browse([_os_com_item(env, t, cli).id])
        with pytest.raises(S.OsErro, match="aprovado pelo cliente"):
            S.receber(env, os_)
        ap = S.pedir_aprovacao(env, os_)
        os_ = env["svc.ordem"].browse([os_.id])
        assert ap.estado == "pendente" and ap.link.endswith(ap.token) and ap.validade
        assert env["svc.situacao"].browse([os_.situacao_id]).nome == "Aguardando aprovação"
        with pytest.raises(S.OsErro, match="nome"):
            S.responder_aprovacao(env, ap.token, True, "")
        S.responder_aprovacao(env, ap.token, True, "Maria", "ok")
        os_ = env["svc.ordem"].browse([os_.id])
        assert S.aprovada(env, os_) and env["svc.situacao"].browse([os_.situacao_id]).nome == "Aprovada"
        with pytest.raises(S.OsErro, match="já foi aprovado"):
            S.responder_aprovacao(env, ap.token, False)
        os_.write({"item_ids": [("create", {"descricao": "Extra", "tipo": "servico", "quantidade": D("1"),
                                            "preco_unitario": D("10")})]})
        assert not S.aprovada(env, env["svc.ordem"].browse([os_.id]))          # valor mudou: aprovar de novo


def test_aprovacao_recusa_expira_e_link_antigo_deixa_de_valer(make_env):
    with make_env("A") as env:
        t, cli = _tipo(env, "assistencia"), _cliente(env, "Cliente recusa")
        t.write({"exige_ativo": False})
        os_ = env["svc.ordem"].browse([_os_com_item(env, t, cli).id])
        velho = S.pedir_aprovacao(env, os_)
        novo = S.pedir_aprovacao(env, os_)
        with pytest.raises(S.OsErro, match="substituído"):
            S.responder_aprovacao(env, velho.token, True, "João")
        S.responder_aprovacao(env, novo.token, False, "", "caro")
        os_ = env["svc.ordem"].browse([os_.id])
        assert env["svc.situacao"].browse([os_.situacao_id]).nome == "Recusada" and not S.aprovada(env, os_)
        ex = S.pedir_aprovacao(env, os_)
        import datetime as dt

        ex.write({"validade": dt.date.today() - dt.timedelta(days=1)})
        with pytest.raises(S.OsErro, match="prazo"):
            S.responder_aprovacao(env, ex.token, True, "Ana")
        with pytest.raises(S.OsErro, match="não existe"):
            S.responder_aprovacao(env, "token-que-nao-existe", True, "Ana")


def test_pagina_publica_de_aprovacao_funciona_sem_login():
    from mooduo import db
    from mooduo.web.app import app

    with db.init_pool().connection() as conn:
        cid = conn.execute("SELECT id FROM core_company LIMIT 1").fetchone()[0]
    with db.pooled_env(user_id=None, company_id=cid, company_ids=[cid]) as env:
        S.garantir_tipos(env)
        t = env["svc.tipo"].search(Filter.eq("codigo", "oficina"), limit=1)
        t.write({"exige_ativo": False})
        cli = env["core.parceiro"].create({"nome": "Cliente do link", "tipo_pessoa": "fisica", "eh_cliente": True})
        os_ = env["svc.ordem"].create({
            "parceiro_id": cli.id, "defeito": "Link", "tipo_id": t.id, "atende": "nenhum",
            "item_ids": [("create", {"descricao": "Troca de óleo", "tipo": "servico", "quantidade": D("1"),
                                     "preco_unitario": D("80")})]})
        ap = S.pedir_aprovacao(env, env["svc.ordem"].browse([os_.id]))
        token = ap.token
    with TestClient(app) as c:                                                  # sem login
        r = c.get(f"/aprovar/{cid}/{token}")
        assert r.status_code == 200 and "Troca de óleo" in r.text and "Aprovar orçamento" in r.text
        assert c.get(f"/aprovar/{cid}/nao-existe").status_code == 404
        r = c.post(f"/aprovar/{cid}/{token}", data={"acao": "aprovar", "nome": "Cliente do link"})
        assert r.status_code == 200 and "Orçamento aprovado" in r.text
        r = c.post(f"/aprovar/{cid}/{token}", data={"acao": "recusar"})
        assert "já foi aprovado" in r.text                                       # não responde duas vezes
