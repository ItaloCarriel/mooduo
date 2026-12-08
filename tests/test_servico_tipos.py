"""Serviços genéricos: tipo de atendimento, ativo com atributos e as regras que o tipo liga."""

from __future__ import annotations

from decimal import Decimal as D

import pytest
from fastapi.testclient import TestClient

from mooduo.addons.mooduo_service import servico as S
from mooduo.orm import Filter
from tests.qa_helpers import empresa_isolada  # noqa: F401  (fixture)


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
        assert textos[0].endswith(" aberta") and not textos[0].startswith("OS OS") and "Situação: Orçamento" in textos and "Situação: Aguardando aprovação" in textos


@pytest.mark.parametrize("ramo, esperado", [("", "{nome} aberta"), ("petshop", "Atendimento {nome} aberto"),
                                            ("salao", "Atendimento {nome} aberto"),
                                            ("barbearia", "Atendimento {nome} aberto")])
def test_evento_de_abertura_respeita_o_termo_do_ramo(make_env, ramo, esperado):
    from mooduo.addons.mooduo_settings.models import set_values

    with make_env("A") as env:
        set_values(env, {"servicos.tipo_padrao": ramo})
        assert S.ramo(env) == ramo
        t, cli = _tipo(env, "petshop"), _cliente(env, "Cliente abertura")
        t.write({"exige_ativo": False})
        os_ = _os_com_item(env, t, cli)
        [abertura] = env["svc.evento"].search(Filter.and_(Filter.eq("ordem_id", os_.id), Filter.eq("tipo", "abertura")))
        assert os_.nome.startswith("OS/") and abertura.descricao == esperado.format(nome=os_.nome)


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
        cid = conn.execute("SELECT company_id FROM core_user WHERE login = 'admin'").fetchone()[0]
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


# ---------------------------------------------------------------- incremento 3: agenda
def _recurso(env, nome="Box 1"):
    return env["svc.recurso"].create({"codigo": nome.lower().replace(" ", ""), "nome": nome})


def _hora(h, m=0):
    import datetime as dt

    return dt.datetime(2030, 3, 4, h, m)


def test_agendamento_barra_choque_de_recurso_e_de_tecnico(make_env):
    with make_env("A") as env:
        box1, box2 = _recurso(env, "Box 1"), _recurso(env, "Box 2")
        cli = _cliente(env, "Cliente agenda")
        tec = env["core.parceiro"].create({"nome": "Técnico Zé", "tipo_pessoa": "fisica", "eh_funcionario": True})
        a = env["svc.agendamento"].create({"cliente_id": cli.id, "recurso_id": box1.id, "tecnico_id": tec.id,
                                           "inicio": _hora(9), "fim": _hora(10)})
        assert env["svc.agendamento"].browse([a.id]).titulo.endswith("Cliente agenda")      # título nasce do cliente
        with pytest.raises(S.OsErro, match="o recurso já está ocupado"):
            env["svc.agendamento"].create({"recurso_id": box1.id, "inicio": _hora(9, 30), "fim": _hora(10, 30)})
        with pytest.raises(S.OsErro, match="o técnico já está ocupado"):
            env["svc.agendamento"].create({"recurso_id": box2.id, "tecnico_id": tec.id, "inicio": _hora(9, 30),
                                           "fim": _hora(10, 30)})
        env["svc.agendamento"].create({"recurso_id": box1.id, "inicio": _hora(10), "fim": _hora(11)})   # encostar não é choque
        env["svc.agendamento"].create({"recurso_id": box2.id, "inicio": _hora(9), "fim": _hora(10)})    # outro recurso
        with pytest.raises(S.OsErro, match="depois do início"):
            env["svc.agendamento"].create({"recurso_id": box2.id, "inicio": _hora(15), "fim": _hora(14)})
        from mooduo.addons.mooduo_service import agenda as AG

        AG.mudar_estado(env, a, "cancelado")                                                   # cancelado libera o horário
        env["svc.agendamento"].create({"recurso_id": box1.id, "inicio": _hora(9), "fim": _hora(10)})


def test_fim_vem_da_duracao_do_tipo_e_gerar_os_liga_tudo(make_env):
    with make_env("A") as env:
        from mooduo.addons.mooduo_service import agenda as AG

        t, cli = _tipo(env, "petshop"), _cliente(env, "Dona do Totó")
        t.write({"duracao_min": 45})
        pet = env["svc.ativo_tipo"].search(Filter.eq("codigo", "pet"), limit=1)
        ativo = env["svc.ativo"].create({"nome": "Totó", "tipo_id": pet.id, "cliente_id": cli.id})
        ag = env["svc.agendamento"].create({"cliente_id": cli.id, "ativo_id": ativo.id, "tipo_id": t.id,
                                            "inicio": _hora(14)})
        ag = env["svc.agendamento"].browse([ag.id])
        assert (ag.fim - ag.inicio).total_seconds() == 45 * 60
        os_ = AG.gerar_os(env, ag)
        ag = env["svc.agendamento"].browse([ag.id])
        assert ag.ordem_id == os_.id and ag.estado == "chegou"
        assert os_.tipo_id == t.id and os_.ativo_id == ativo.id and os_.parceiro_id == cli.id
        with pytest.raises(S.OsErro, match="já tem uma OS"):
            AG.gerar_os(env, ag)
        with pytest.raises(S.OsErro, match="sem cliente|cliente"):
            AG.gerar_os(env, env["svc.agendamento"].browse([env["svc.agendamento"].create(
                {"recurso_id": _recurso(env, "Box 9").id, "inicio": _hora(18), "fim": _hora(19)}).id]))


def test_quadro_da_agenda_e_prefill_do_formulario():

    from mooduo.seed import ADMIN_PASSWORD
    from mooduo.web.app import app

    with TestClient(app) as c:
        assert c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 200
        for url in ("/servicos/agenda", "/servicos/agenda?modo=semana&dia=2030-03-04", "/servicos/agendamentos",
                    "/servicos/recursos", "/servicos/agenda?recurso=nao-e-uuid&dia=lixo"):
            assert c.get(url).status_code == 200, url
        h = c.get("/servicos/agenda?dia=2030-03-04").text
        assert "ag-quadro" in h and "agendamentos/novo?inicio=2030-03-04T07:00" in h
        h = c.get("/servicos/agendamentos/novo?inicio=2030-03-04T09:30").text
        assert 'value="2030-03-04T09:30"' in h                                                   # clique no horário pré-preenche
        assert "Agenda" in c.get("/servicos").text                                               # menu


# ---------------------------------------------------------------- ramo definido nas configurações da empresa
def test_ramo_da_empresa_cria_so_o_tipo_dele_e_vira_o_tipo_padrao(make_env):
    from mooduo.addons.mooduo_settings.models import set_values

    with make_env("A") as env:
        set_values(env, {"servicos.tipo_padrao": "petshop"})
        S.garantir_tipos(env)
        assert S.ramo(env) == "petshop"
        assert S.tipo_do_ramo(env).codigo == "petshop"                                         # o tipo do ramo existe
        cli = _cliente(env, "Dona do pet ramo")
        pet = env["svc.ativo_tipo"].search(Filter.eq("codigo", "pet"), limit=1)
        ativo = env["svc.ativo"].create({"nome": "Rex", "tipo_id": pet.id, "cliente_id": cli.id})
        os_ = env["svc.ordem"].browse([env["svc.ordem"].create(
            {"parceiro_id": cli.id, "defeito": "Banho", "ativo_id": ativo.id}).id])           # sem tipo na OS
        assert os_.tipo_id == env["svc.tipo"].search(Filter.eq("codigo", "petshop"), limit=1).id
        assert os_.ramo == "petshop"
        ag = env["svc.agendamento"].create({"cliente_id": cli.id, "inicio": _hora(8)})
        assert env["svc.agendamento"].browse([ag.id]).tipo_id == os_.tipo_id
        set_values(env, {"servicos.tipo_padrao": ""})
        assert S.ramo(env) == ""


def test_menus_somem_conforme_o_ramo():
    base = [("Ordens de serviço", "/servicos"), ("Agenda", "/servicos/agenda"),
            ("Tabelas", [("Veículos", "/servicos/veiculos"), ("Equipamentos", "/servicos/equipamentos"),
                         ("Checklist", "/servicos/checklist"), ("Recursos da agenda", "/servicos/recursos")])]

    def rotulos(ms):
        return [m[0] for m in ms] + [x[0] for m in ms if isinstance(m[1], list) for x in m[1]]

    assert rotulos(S.menus_do_ramo(base, "")) == rotulos(base)                                  # sem ramo: tudo
    pet = rotulos(S.menus_do_ramo(base, "petshop"))
    assert "Veículos" not in pet and "Equipamentos" not in pet and "Agenda" in pet and "Checklist" in pet
    ass = rotulos(S.menus_do_ramo(base, "assistencia"))
    assert "Agenda" not in ass and "Recursos da agenda" not in ass and "Equipamentos" in ass and "Veículos" not in ass
    ofi = rotulos(S.menus_do_ramo(base, "oficina"))
    assert "Veículos" in ofi and "Equipamentos" not in ofi and "Agenda" in ofi


def test_abas_da_os_dependem_do_ramo():
    from mooduo.seed import ADMIN_PASSWORD
    from mooduo.web.app import app

    with TestClient(app) as c:
        assert c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 200
        h = c.get("/servicos/novo").text
        for aba in ("Veículo", "Equipamento", "Selo e Inmetro", "Nota fiscal"):
            assert f">{aba}<" in h or aba in h                                                 # sem ramo: tudo aparece
        assert c.get("/servicos/novo").status_code == 200
        assert "Tipo de atendimento" in c.get("/configuracoes").text                          # configuração da empresa


# ---------------------------------------------------------------- incremento 4: técnicos, horas, anexos e assinatura
def _png() -> bytes:
    import base64

    return base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==")


def _tec(env, nome):
    return env["core.parceiro"].create({"nome": nome, "tipo_pessoa": "fisica", "eh_funcionario": True})


def test_varios_tecnicos_so_quando_o_tipo_permite(make_env):
    with make_env("A") as env:
        t, cli = _tipo(env, "oficina"), _cliente(env, "Cliente técnicos")
        t.write({"exige_ativo": False, "multi_tecnico": True})
        os_ = env["svc.ordem"].browse([_os_com_item(env, t, cli).id])
        a, b = _tec(env, "Ana Mecânica"), _tec(env, "Beto Mecânico")
        env["svc.ordem_tecnico"].create({"ordem_id": os_.id, "tecnico_id": a.id})
        env["svc.ordem_tecnico"].create({"ordem_id": os_.id, "tecnico_id": b.id})
        with pytest.raises(S.OsErro, match="já está na OS"):
            env["svc.ordem_tecnico"].create({"ordem_id": os_.id, "tecnico_id": a.id})
        with pytest.raises(S.OsErro, match="funcionário"):
            env["svc.ordem_tecnico"].create({"ordem_id": os_.id, "tecnico_id": cli.id})
        t.write({"multi_tecnico": False})
        with pytest.raises(S.OsErro, match="um técnico só"):
            env["svc.ordem_tecnico"].create({"ordem_id": os_.id, "tecnico_id": _tec(env, "Carlos").id})


def test_apontamento_inicia_para_e_soma_as_horas_na_os(make_env):
    import datetime as dt

    from mooduo.addons.mooduo_service import execucao as EX

    with make_env("A") as env:
        t, cli = _tipo(env, "oficina"), _cliente(env, "Cliente horas")
        t.write({"exige_ativo": False, "usa_apontamento": True})
        tec = _tec(env, "Dora Técnica")
        os_ = env["svc.ordem"].browse([_os_com_item(env, t, cli).id])
        with pytest.raises(S.OsErro, match="Informe o funcionário"):
            EX.iniciar_apontamento(env, os_)
        os_.write({"funcionario_id": tec.id})
        EX.iniciar_apontamento(env, env["svc.ordem"].browse([os_.id]))
        with pytest.raises(S.OsErro, match="já há um apontamento|Já há um apontamento"):
            EX.iniciar_apontamento(env, os_)
        assert len(EX.em_andamento(env, os_.id)) == 1
        ab = EX.em_andamento(env, os_.id)[0]
        ab.write({"inicio": ab.inicio - dt.timedelta(minutes=90)})                     # como se tivesse começado há 1h30
        EX.parar_apontamento(env, os_)
        os_ = env["svc.ordem"].browse([os_.id])
        assert not EX.em_andamento(env, os_.id) and os_.tempo_gasto == "1h30" and float(os_.horas) == 1.5
        with pytest.raises(S.OsErro, match="Não há apontamento"):
            EX.parar_apontamento(env, os_)
        t.write({"usa_apontamento": False})
        with pytest.raises(S.OsErro, match="não usa apontamento"):
            EX.iniciar_apontamento(env, os_)


def test_anexos_validam_o_conteudo_e_a_assinatura_libera_o_recebimento(make_env):
    from mooduo.addons.mooduo_service import execucao as EX

    with make_env("A") as env:
        t, cli = _tipo(env, "assistencia"), _cliente(env, "Cliente assina")
        t.write({"exige_ativo": False, "exige_aprovacao": False, "exige_assinatura": True, "exige_anexo": True})
        os_ = env["svc.ordem"].browse([_os_com_item(env, t, cli).id])
        with pytest.raises(S.OsErro, match="assinatura do cliente"):
            S.receber(env, os_)
        with pytest.raises(S.OsErro, match="imagem"):
            EX.adicionar_anexo(env, os_, b"isto nao e imagem", tipo="foto")
        with pytest.raises(S.OsErro, match="máximo 5 MB"):
            EX.adicionar_anexo(env, os_, b"\x89PNG\r\n\x1a\n" + b"0" * (6 * 1024 * 1024), tipo="foto")
        EX.registrar_assinatura(env, os_, _png(), "Maria")
        with pytest.raises(S.OsErro, match="ao menos uma foto"):
            S.receber(env, os_)
        EX.adicionar_anexo(env, os_, _png(), nome="frente.png", tipo="foto", legenda="Frente")
        with pytest.raises(S.OsErro, match="nome"):
            EX.registrar_assinatura(env, os_, _png(), "")
        try:
            S.receber(env, os_)                                                         # as exigências do tipo passaram
        except S.OsErro as exc:
            assert "assinatura" not in str(exc) and "foto" not in str(exc)


def test_telas_de_execucao_funcionam():
    import base64

    from mooduo import db
    from mooduo.seed import ADMIN_PASSWORD
    from mooduo.web.app import app

    with db.init_pool().connection() as conn:
        cid = conn.execute("SELECT company_id FROM core_user WHERE login = 'admin'").fetchone()[0]
    with db.pooled_env(user_id=None, company_id=cid, company_ids=[cid]) as env:
        S.garantir_tipos(env)
        cli = env["core.parceiro"].create({"nome": "Cliente anexos web", "tipo_pessoa": "fisica", "eh_cliente": True})
        os_ = env["svc.ordem"].create({"parceiro_id": cli.id, "defeito": "Anexos", "atende": "nenhum"})
        rid = os_.id
    with TestClient(app) as c:
        assert c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 200
        assert c.get(f"/servicos/{rid}/anexos").status_code == 200
        r = c.post(f"/servicos/{rid}/anexos", files={"arquivo": ("foto.png", _png(), "image/png")},
                   data={"tipo": "foto", "legenda": "Teste"})
        assert r.status_code == 200 and "Teste" in r.text and "Arquivo enviado" in r.text
        r = c.post(f"/servicos/{rid}/anexos", files={"arquivo": ("x.exe", b"MZ....", "application/octet-stream")},
                   data={"tipo": "foto"})
        assert "imagem" in r.text
        pag = c.get(f"/servicos/{rid}/anexos").text
        import re

        aid = re.search(r"/servicos/anexos/([0-9a-f-]{36})/arquivo", pag).group(1)
        a = c.get(f"/servicos/anexos/{aid}/arquivo")
        assert a.status_code == 200 and a.headers["content-type"] == "image/png" and a.content == _png()
        dataurl = "data:image/png;base64," + base64.b64encode(_png()).decode()
        r = c.post(f"/servicos/{rid}/assinatura", data={"nome": "Cliente Web", "imagem": dataurl})
        assert "Assinatura registrada" in r.text
        r = c.post(f"/servicos/{rid}/assinatura", data={"nome": "Cliente Web", "imagem": "lixo"})
        assert "não chegou como imagem" in r.text
        assert c.get(f"/servicos/{rid}").status_code == 200
        assert c.get("/servicos/apontamentos").status_code == 200
        assert c.get("/servicos/apontamentos?f=abertos").status_code == 200
        r = c.post(f"/servicos/anexos/{aid}/excluir")
        assert "Anexo removido" in r.text
        assert c.get(f"/servicos/anexos/{aid}/arquivo").status_code == 404


# ---------------------------------------------------------------- incremento 5: papéis e API do técnico
def _usuario(env, login, empresa_id, senha="seg123456", admin=False):
    from mooduo.security import hash_password

    env.conn.execute(
        """INSERT INTO core_user (id, login, nome, password_hash, company_id, is_admin, ativo)
           VALUES (gen_random_uuid(), %s, %s, %s, %s, %s, true)""",
        (login, login.title(), hash_password(senha), empresa_id, admin))
    uid = env.conn.execute("SELECT id FROM core_user WHERE login = %s", (login,)).fetchone()[0]
    env.conn.execute("INSERT INTO core_user_company (user_id, company_id) VALUES (%s, %s)", (uid, empresa_id))
    from mooduo.addons.mooduo_settings import acesso_padrao as AP

    AP.grupos_padrao_para_novo_usuario(env.conn, uid)     # como a tela: entra nos grupos padrão (Usuário de cada app)
    return uid


def _uuid_outro():
    import uuid

    return uuid.uuid4()


def test_papel_tecnico_exige_funcionario_e_menus_e_filtro_seguem_o_papel(make_env):
    from mooduo.addons.mooduo_service import acesso as AC

    with make_env("A") as env:
        uid = _usuario(env, "tecnico.um", env.company_id)
        with pytest.raises(S.OsErro, match="escolha o funcionário"):
            env["svc.papel"].create({"user_id": uid, "papel": "tecnico"})
        func = _tec(env, "Técnico Um")
        p = env["svc.papel"].create({"user_id": uid, "papel": "tecnico", "tecnico_id": func.id})
        with pytest.raises(S.OsErro, match="já tem acesso"):
            env["svc.papel"].create({"user_id": uid, "papel": "gerente"})
        assert AC.papel_do_usuario(env.conn, uid, env.company_id) == ("tecnico", func.id)
        assert AC.papel_do_usuario(env.conn, uid, env.company_id, is_admin=True)[0] == "gerente"        # admin vale gerente
        assert AC.papel_do_usuario(env.conn, _uuid_outro(), env.company_id)[0] == "atendente"           # sem linha: atendente
        menus = [("Ordens de serviço", "/servicos"), ("Agenda", "/servicos/agenda"),
                 ("Tabelas", [("Acesso aos serviços", "/servicos/acessos"), ("Recursos da agenda", "/servicos/recursos")])]
        assert [m[0] for m in AC.menus_do_papel(menus, "tecnico")] == ["Ordens de serviço", "Agenda"]
        ate = AC.menus_do_papel(menus, "atendente")
        assert [x[0] for x in ate[-1][1]] == ["Recursos da agenda"]
        assert AC.menus_do_papel(menus, "gerente") == menus
        t, cli = _tipo(env, "oficina"), _cliente(env, "Cliente do técnico")
        t.write({"exige_ativo": False})
        minha = env["svc.ordem"].create({"parceiro_id": cli.id, "defeito": "Minha", "tipo_id": t.id, "atende": "nenhum",
                                         "funcionario_id": func.id})
        outra = env["svc.ordem"].create({"parceiro_id": cli.id, "defeito": "Outra", "tipo_id": t.id, "atende": "nenhum"})
        achadas = {o.id for o in env["svc.ordem"].search(AC.ordens_do_tecnico(env, func.id), limit=50)}
        assert minha.id in achadas and outra.id not in achadas
        assert AC.tecnico_pode(env, func.id, minha.id) and not AC.tecnico_pode(env, func.id, outra.id)
        p.write({"ativo": False})
        assert AC.papel_do_usuario(env.conn, uid, env.company_id)[0] == "atendente"                      # acesso inativo


def test_api_do_tecnico_login_escopo_idempotencia_e_logout(empresa_isolada):
    import base64
    import datetime as dt

    from mooduo import db
    from mooduo.web.app import app

    # empresa isolada (apagada no fim): na empresa do admin as OS confirmadas ficavam para os testes seguintes
    # (o pet shop via "Técnico API…" e "Oficina" na lista e nos relatórios)
    cid = empresa_isolada.id
    db.init_pool()
    suf = dt.datetime.now().strftime("%H%M%S%f")
    login = f"api.tec.{suf}"
    with db.pooled_env(user_id=None, company_id=cid, company_ids=[cid]) as env:
        uid = _usuario(env, login, cid)
        func = _tec(env, f"Técnico API {suf}")
        env["svc.papel"].create({"user_id": uid, "papel": "tecnico", "tecnico_id": func.id})
        S.garantir_tipos(env)
        t = env["svc.tipo"].search(Filter.eq("codigo", "oficina"), limit=1)
        t.write({"exige_ativo": False, "usa_apontamento": True, "multi_tecnico": True})
        cli = _cliente(env, f"Cliente API {suf}")
        minha = env["svc.ordem"].create({
            "parceiro_id": cli.id, "defeito": "API", "tipo_id": t.id, "atende": "nenhum", "funcionario_id": func.id,
            "item_ids": [("create", {"descricao": "Peça", "tipo": "peca", "quantidade": D("1"), "preco_unitario": D("99")})]})
        outra = env["svc.ordem"].create({"parceiro_id": cli.id, "defeito": "De outro", "tipo_id": t.id, "atende": "nenhum"})
        env["svc.ordem_check"].create({"ordem_id": minha.id, "descricao": "Freios", "grupo": "Segurança"})
        mid, oid = str(minha.id), str(outra.id)
    with TestClient(app) as c:
        assert c.get("/api/v1/servicos/minhas-os").status_code == 401                                 # sem token
        assert c.post("/api/v1/servicos/login", json={"login": login, "senha": "errada"}).status_code == 401
        r = c.post("/api/v1/servicos/login", json={"login": login, "senha": "seg123456", "dispositivo": "teste"})
        assert r.status_code == 200 and r.json()["papel"] == "tecnico"
        h = {"Authorization": "Bearer " + r.json()["token"]}
        lista = c.get("/api/v1/servicos/minhas-os", headers=h).json()["os"]
        assert [o["id"] for o in lista] == [mid]                                                      # só a OS dele
        assert c.get(f"/api/v1/servicos/os/{oid}", headers=h).status_code == 404                     # a de outro não existe para ele
        det = c.get(f"/api/v1/servicos/os/{mid}", headers=h).json()["os"]
        assert det["itens"][0]["descricao"] == "Peça" and "preco" not in det["itens"][0]               # técnico não vê valores
        item = det["checklist"][0]["id"]
        r = c.post(f"/api/v1/servicos/os/{mid}/checklist/{item}", headers={**h, "Idempotency-Key": "k1"}, json={"feito": True})
        assert r.status_code == 200 and r.json()["os"]["checklist"][0]["feito"] is True
        r2 = c.post(f"/api/v1/servicos/os/{mid}/checklist/{item}", headers={**h, "Idempotency-Key": "k1"}, json={"feito": False})
        assert r2.headers.get("Idempotent-Replay") == "true" and r2.json()["os"]["checklist"][0]["feito"] is True
        r = c.post(f"/api/v1/servicos/os/{mid}/apontamentos/iniciar", headers=h)
        assert r.status_code == 200 and r.json()["os"]["apontamentos"][0]["fim"] is None
        assert c.post(f"/api/v1/servicos/os/{mid}/apontamentos/iniciar", headers=h).status_code == 422
        assert c.post(f"/api/v1/servicos/os/{mid}/apontamentos/parar", headers=h).status_code == 200
        r = c.post(f"/api/v1/servicos/os/{mid}/anexos", headers=h, files={"arquivo": ("f.png", _png(), "image/png")},
                   data={"tipo": "foto", "legenda": "API"})
        assert r.status_code == 200 and r.json()["os"]["anexos"][0]["legenda"] == "API"
        dataurl = "data:image/png;base64," + base64.b64encode(_png()).decode()
        assert c.post(f"/api/v1/servicos/os/{mid}/assinatura", headers=h,
                      json={"nome": "Cliente", "imagem": dataurl}).status_code == 200
        assert c.post(f"/api/v1/servicos/os/{oid}/apontamentos/iniciar", headers=h).status_code == 404
        assert c.post("/api/v1/servicos/logout", headers=h).status_code == 200
        assert c.get("/api/v1/servicos/minhas-os", headers=h).status_code == 401                       # token revogado


def test_telas_respeitam_o_papel_do_tecnico(empresa_isolada):
    import datetime as dt

    from mooduo import db
    from mooduo.seed import ADMIN_PASSWORD
    from mooduo.web.app import app

    cid = empresa_isolada.id                                   # empresa isolada: nada fica para os outros testes
    db.init_pool()
    suf = dt.datetime.now().strftime("%H%M%S%f")
    login = f"web.tec.{suf}"
    with db.pooled_env(user_id=None, company_id=cid, company_ids=[cid]) as env:
        uid = _usuario(env, login, cid)
        func = _tec(env, f"Técnico Web {suf}")
        env["svc.papel"].create({"user_id": uid, "papel": "tecnico", "tecnico_id": func.id})
        S.garantir_tipos(env)
        t = env["svc.tipo"].search(Filter.eq("codigo", "oficina"), limit=1)
        t.write({"exige_ativo": False})
        cli = _cliente(env, f"Cliente Web {suf}")
        minha = env["svc.ordem"].create({"parceiro_id": cli.id, "defeito": "M", "tipo_id": t.id, "atende": "nenhum",
                                         "funcionario_id": func.id})
        outra = env["svc.ordem"].create({"parceiro_id": cli.id, "defeito": "O", "tipo_id": t.id, "atende": "nenhum"})
        mid, oid = minha.id, outra.id
    with TestClient(app) as c:
        assert c.post("/login", data={"login": login, "senha": "seg123456"}).status_code == 200
        assert c.get(f"/servicos/{mid}").status_code == 200
        assert "Esta OS não é sua" in c.get(f"/servicos/{oid}").text                                  # outra OS: bloqueada
        assert "O técnico acessa só as ordens de serviço dele" in c.get("/servicos/tipos").text
        assert "Esta ação é do atendente ou do gerente" in c.post(f"/servicos/{mid}/cancelar").text
        menu = c.get("/servicos").text
        assert "Acesso aos serviços" not in menu and "Tipos de ativo" not in menu
    with TestClient(app) as c:                                                                         # o gerente (admin) vê tudo
        assert c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 200
        assert c.get("/servicos/acessos").status_code == 200 and "Acesso aos serviços" in c.get("/servicos").text


# ---------------------------------------------------------------- incremento 6: mensagens ao cliente e relatórios
def test_mensagem_nasce_da_situacao_que_avisa_e_do_pedido_de_aprovacao(make_env):
    from mooduo.addons.mooduo_service import mensagens as MS

    with make_env("A") as env:
        t = _tipo(env, "oficina")
        t.write({"exige_ativo": False})
        cli = env["core.parceiro"].create({"nome": "Maria da Silva", "tipo_pessoa": "fisica", "eh_cliente": True,
                                           "telefone": "(69) 99999-1234"})
        os_ = env["svc.ordem"].browse([_os_com_item(env, t, cli).id])
        assert env["svc.notificacao"].search_count(Filter.eq("ordem_id", os_.id)) == 0               # Orçamento não avisa
        ap = S.pedir_aprovacao(env, os_)
        n = env["svc.notificacao"].search(Filter.eq("ordem_id", os_.id), limit=1)
        assert n.canal == "whatsapp" and n.destino == "69999991234" and n.estado == "pendente"
        assert n.link == f"/aprovar/{ap.company_id}/{ap.token}" and "{link}" in n.texto and "Maria" in n.texto
        assert MS.texto_final(n, "https://erp.exemplo.com/").endswith(f"https://erp.exemplo.com/aprovar/{ap.company_id}/{ap.token}")
        url = MS.url_de_envio(n, "https://erp.exemplo.com/")
        assert url.startswith("https://wa.me/5569999991234?text=") and "aprovar" in url                # DDI 55 entra sozinho
        # a situação "Pronta" da oficina avisa o cliente com a mensagem pronta do preset
        S.responder_aprovacao(env, ap.token, True, "Maria")
        exe = env["svc.situacao"].search(Filter.eq("codigo", "oficina_execucao"), limit=1)
        pronta = env["svc.situacao"].search(Filter.eq("codigo", "oficina_pronta"), limit=1)
        os_ = S.mudar_situacao(env, os_, exe.id)
        os_ = S.mudar_situacao(env, os_, pronta.id)
        textos = [x.texto for x in env["svc.notificacao"].search(Filter.eq("ordem_id", os_.id), limit=10)]
        assert any("pronto para retirada" in x and "OS/" in x for x in textos)
        pend = MS.pendentes(env, os_.id)
        assert pend == 2
        MS.marcar(env, n, "enviada")
        assert MS.pendentes(env, os_.id) == 1 and env["svc.notificacao"].browse([n.id]).enviada_em is not None


def test_mensagem_sem_telefone_cai_no_email_e_texto_livre_nao_quebra(make_env):
    from mooduo.addons.mooduo_service import mensagens as MS

    with make_env("A") as env:
        t = _tipo(env, "assistencia")
        t.write({"exige_ativo": False})
        cli = env["core.parceiro"].create({"nome": "Joao Souza", "tipo_pessoa": "fisica", "eh_cliente": True,
                                           "email": "joao@exemplo.com"})
        os_ = env["svc.ordem"].browse([_os_com_item(env, t, cli).id])
        n = MS.criar_notificacao(env, os_, "Olá {cliente}, {inexistente} tudo certo. {os}", assunto="Aviso")
        assert n.canal == "email" and n.destino == "joao@exemplo.com"
        assert MS.url_de_envio(n, "http://x/").startswith("mailto:joao%40exemplo.com?subject=Aviso")
        assert MS.preencher("Oi {cliente} {nada} {", {"cliente": "Ana"}) == "Oi {cliente} {nada} {"      # modelo quebrado: devolve como veio
        assert MS.preencher("Oi {cliente} {nada}", {"cliente": "Ana"}) == "Oi Ana "
        sem = env["core.parceiro"].create({"nome": "Sem contato", "tipo_pessoa": "fisica", "eh_cliente": True})
        os2 = env["svc.ordem"].browse([_os_com_item(env, t, sem).id])
        n2 = MS.criar_notificacao(env, os2, "teste")
        assert not n2.destino and MS.url_de_envio(n2, "http://x/") is None                               # sem destino, sem link


def test_relatorio_de_servicos_soma_por_tipo_tecnico_aprovacao_e_agenda(make_env):
    import datetime as dt

    from mooduo.addons.mooduo_service import relatorios as RL

    with make_env("A") as env:
        t, cli = _tipo(env, "oficina"), _cliente(env, "Cliente relatório")
        t.write({"exige_ativo": False})
        tec = _tec(env, "Téc Relatório Único")
        hoje = S._hoje(env)
        antes = RL.resumo(env, hoje, hoje, t.id)                                  # o banco de testes é compartilhado: compara a diferença
        a = env["svc.ordem"].browse([_os_com_item(env, t, cli, "100").id])
        a.write({"funcionario_id": tec.id})
        S.pedir_aprovacao(env, a)
        b = env["svc.ordem"].browse([_os_com_item(env, t, cli, "40").id])
        ap = S.pedir_aprovacao(env, b)
        S.responder_aprovacao(env, ap.token, False, "", "caro")
        r = RL.resumo(env, hoje, hoje, t.id)
        assert r["total_os"] - antes["total_os"] == 2
        assert r["aprovacoes"]["pendente"] - antes["aprovacoes"]["pendente"] == 1
        assert r["aprovacoes"]["recusado"] - antes["aprovacoes"]["recusado"] == 1
        assert [x for x in r["tecnicos"] if x["nome"].startswith("Téc Relatório Único")][0]["os"] == 1
        mapa = dict(r["por_tipo"]), dict(antes["por_tipo"])
        assert mapa[0]["Oficina"]["os"] - mapa[1].get("Oficina", {"os": 0})["os"] == 2
        assert sum(n for _s, n in r["por_situacao"]) - sum(n for _s, n in antes["por_situacao"]) == 2
        longe = hoje - dt.timedelta(days=60)
        assert RL.resumo(env, longe, longe + dt.timedelta(days=1), t.id)["total_os"] == 0               # fora do período
        box = _recurso(env, "Box R")
        env["svc.agendamento"].create({"recurso_id": box.id, "inicio": dt.datetime.combine(hoje, dt.time(9)),
                                       "fim": dt.datetime.combine(hoje, dt.time(10)), "estado": "faltou"})
        env["svc.agendamento"].create({"recurso_id": box.id, "inicio": dt.datetime.combine(hoje, dt.time(10)),
                                       "fim": dt.datetime.combine(hoje, dt.time(11)), "estado": "concluido"})
        ag = RL.resumo(env, hoje, hoje)["agenda"]
        assert ag["faltou"] >= 1 and ag["concluido"] >= 1 and ag["taxa_falta"] is not None


def test_telas_de_mensagens_e_relatorios():
    from mooduo import db
    from mooduo.seed import ADMIN_PASSWORD
    from mooduo.web.app import app

    with db.init_pool().connection() as conn:
        cid = conn.execute("SELECT company_id FROM core_user WHERE login = 'admin'").fetchone()[0]
    with db.pooled_env(user_id=None, company_id=cid, company_ids=[cid]) as env:
        S.garantir_tipos(env)
        cli = env["core.parceiro"].create({"nome": "Cliente mensagens web", "tipo_pessoa": "fisica", "eh_cliente": True,
                                           "telefone": "69988887777"})
        os_ = env["svc.ordem"].create({"parceiro_id": cli.id, "defeito": "Mensagens", "atende": "nenhum"})
        rid = os_.id
    with TestClient(app) as c:
        assert c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 200
        r = c.get(f"/servicos/{rid}/mensagens")
        assert r.status_code == 200 and "Nenhuma mensagem ainda" in r.text
        r = c.post(f"/servicos/{rid}/mensagens", data={"canal": "whatsapp", "texto": "Olá {cliente}, tudo bem?"})
        assert "Mensagem pronta para enviar" in r.text and "https://wa.me/5569988887777?text=" in r.text
        assert "Escreva a mensagem" in c.post(f"/servicos/{rid}/mensagens", data={"canal": "whatsapp", "texto": " "}).text
        import re

        nid = re.search(r"/servicos/mensagens/([0-9a-f-]{36})/estado/enviada", r.text).group(1)
        assert "Enviada" in c.post(f"/servicos/mensagens/{nid}/estado/enviada").text
        assert "Mensagens" in c.get(f"/servicos/{rid}").text
        rel = c.get("/servicos/relatorios")
        assert rel.status_code == 200 and "OS abertas por situação" in rel.text
        assert c.get("/servicos/relatorios?de=lixo&ate=2030-01-01&tipo=nao-uuid").status_code == 200
        assert "Relatórios" in c.get("/servicos").text


# ---------------------------------------------------------------- fatura automática, NFS-e, envio automático e tokens
def _cliente_cpf(env, nome):
    return env["core.parceiro"].create({"nome": nome, "tipo_pessoa": "fisica", "eh_cliente": True, "cpf_cnpj": "12345678909"})


def _eventos(env, ordem_id):
    return [e.descricao for e in env["svc.evento"].search(Filter.eq("ordem_id", ordem_id), order="quando, id", limit=100)]


def _ate_pronto(env, os_, codigo_tipo="petshop"):
    """Leva a OS pelo fluxo até a última situação."""
    for curto in ("chegou", "atendimento", "pronto"):
        sit = env["svc.situacao"].search(Filter.eq("codigo", f"{codigo_tipo}_{curto}"), limit=1)
        os_ = S.mudar_situacao(env, env["svc.ordem"].browse([os_.id]), sit.id)
    return env["svc.ordem"].browse([os_.id])


def test_faturar_ao_concluir_so_com_a_flag_e_falha_vira_evento(make_env):
    with make_env("A") as env:
        t, cli = _tipo(env, "petshop"), _cliente_cpf(env, "Cliente fatura auto")
        t.write({"exige_ativo": False, "fatura_automatica": False})
        sem = _ate_pronto(env, _os_com_item(env, t, cli, "60"))
        assert sem.estado == "aberta" and not sem.movimento_id                          # flag desligada: nada acontece
        t.write({"fatura_automatica": True})
        com = _ate_pronto(env, _os_com_item(env, t, cli, "80"))
        assert com.estado == "fechada" and com.movimento_id
        assert any(e.startswith("Recebimento lançado") for e in _eventos(env, com.id))
        zero = _ate_pronto(env, _os_com_item(env, t, cli, "0"))                          # sem valor: o recebimento recusa
        assert zero.estado == "aberta" and not zero.movimento_id
        assert any(e.startswith("Faturamento automático não feito") for e in _eventos(env, zero.id))


def test_nfse_automatica_chama_o_emissor_e_erro_nao_derruba_o_recebimento(make_env, monkeypatch):
    from mooduo.addons.mooduo_fiscal_br import faturamento

    chamadas = []

    class _Res:
        situacao = "autorizada"

    def falso(env, movimento_id, *, documento, permitir_producao):
        chamadas.append((movimento_id, documento, permitir_producao))
        return _Res()

    monkeypatch.setattr(faturamento, "emitir_fatura", falso)
    with make_env("A") as env:
        t, cli = _tipo(env, "assistencia"), _cliente_cpf(env, "Cliente nfse auto")
        t.write({"exige_ativo": False, "exige_aprovacao": False, "exige_assinatura": False, "exige_anexo": False,
                 "emite_nfse_automatica": True})
        os_ = env["svc.ordem"].browse([_os_com_item(env, t, cli, "120").id])          # item de serviço
        mov = S.receber(env, os_)
        assert chamadas == [(mov.id, "nfse_nacional", False)]                           # homologação: sem permitir produção
        assert "NFS-e autorizada" in _eventos(env, os_.id)
        t.write({"emite_nfse_automatica": False})
        os2 = env["svc.ordem"].browse([_os_com_item(env, t, cli, "10").id])
        S.receber(env, os2)
        assert len(chamadas) == 1                                                       # flag desligada: não emite
        t.write({"emite_nfse_automatica": True})

        def quebra(env, movimento_id, *, documento, permitir_producao):
            raise RuntimeError("certificado vencido")

        monkeypatch.setattr(faturamento, "emitir_fatura", quebra)
        os3 = env["svc.ordem"].browse([_os_com_item(env, t, cli, "30").id])
        S.receber(env, os3)
        assert env["svc.ordem"].browse([os3.id]).estado == "fechada"                    # a OS está recebida mesmo assim
        assert any("NFS-e automática não emitida: certificado vencido" in e for e in _eventos(env, os3.id))


class _RespostaOk:
    status = 201

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_envio_automatico_whatsapp_e_email_com_tentativas_e_erro(make_env, monkeypatch):
    import io
    import json
    import urllib.error

    from mooduo.addons.mooduo_service import envio as EV
    from mooduo.addons.mooduo_service import mensagens as MS
    from mooduo.addons.mooduo_settings.models import set_values

    monkeypatch.setenv("MOODUO_WA_CENTRAL", "1")
    monkeypatch.setenv("MOODUO_WHATSAPP_ENVIO_REAL", "1")

    class _RespostaMeta:
        status = 200

        def __init__(self):
            self._corpo = json.dumps({"messages": [{"id": "wamid.TESTE1"}]}).encode()

        def read(self):
            return self._corpo

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    with make_env("A") as env:
        t = _tipo(env, "oficina")
        t.write({"exige_ativo": False})
        cli = env["core.parceiro"].create({"nome": "Rita Lima", "tipo_pessoa": "fisica", "eh_cliente": True,
                                           "telefone": "(69) 98888-7777", "email": "rita@exemplo.com"})
        os_ = env["svc.ordem"].browse([_os_com_item(env, t, cli).id])
        n_wa = MS.criar_notificacao(env, os_, MS.preencher("Olá {cliente}, {link}", MS._dados(env, os_)), assunto="Aviso",
                                   link="/aprovar/x/y", canal="whatsapp")
        n_em = MS.criar_notificacao(env, os_, "Sua OS está pronta.", assunto="OS pronta", canal="email")
        assert EV.enviar_pendentes(env)["enviadas"] == 0                                 # tudo desligado: nada sai
        set_values(env, {"servicos.envio_whatsapp": True, "servicos.wa_phone_number_id": "123456",
                         "servicos.wa_token": "TOKEN-DE-TESTE", "servicos.wa_api_versao": "v27.0"})
        assert EV.canais_ligados(env) == {"whatsapp"}
        # janela de 24 h fechada e sem modelo aprovado: não chama a Meta e não gasta tentativa
        EV.enviar_pendentes(env, limite=1000, abrir=lambda req, timeout: _RespostaMeta())
        parada = env["svc.notificacao"].browse([n_wa.id])
        assert parada.estado == "pendente" and parada.tentativas == 0 and "Sem modelo aprovado" in parada.erro
        env["wa.modelo"].create({"tipo": "*", "nome_meta": "aviso_os", "idioma": "pt_BR", "status_meta": "APPROVED"})
        EV.enviar_pendentes(env, limite=1000, abrir=lambda req, timeout: _RespostaMeta())
        assert "endereço público" in env["svc.notificacao"].browse([n_wa.id]).erro        # tem link e falta o endereço público
        set_values(env, {"servicos.url_publica": "https://erp.exemplo.com"})
        vistos = []

        def abrir(req, timeout):
            vistos.append(req)
            return _RespostaMeta()

        EV.enviar_pendentes(env, limite=1000, abrir=abrir)
        meus = [r for r in vistos if "Olá Rita, https://erp.exemplo.com/aprovar/x/y" in json.dumps(json.loads(r.data), ensure_ascii=False)]
        assert len(meus) == 1
        req = meus[0]
        corpo = json.loads(req.data)
        assert req.full_url == "https://graph.facebook.com/v27.0/123456/messages"
        assert req.get_header("Authorization") == "Bearer TOKEN-DE-TESTE"
        assert corpo["type"] == "template" and corpo["template"]["name"] == "aviso_os"
        assert corpo["to"] == "5569988887777"
        feita = env["svc.notificacao"].browse([n_wa.id])
        assert feita.estado == "enviada" and feita.enviada_em is not None and feita.erro is None
        assert env.conn.execute("SELECT wa_mensagem_id FROM svc_notificacao WHERE id = %s", (n_wa.id,)).fetchone()[0] \
            == "wamid.TESTE1"
        assert env["svc.notificacao"].browse([n_em.id]).estado == "pendente"             # e-mail segue desligado

        def cai(req, timeout):
            raise urllib.error.URLError("sem rede")

        n2 = MS.criar_notificacao(env, os_, "Outra", canal="whatsapp")
        for _ in range(5):
            EV.enviar_pendentes(env, limite=1000, abrir=cai)
        n2 = env["svc.notificacao"].browse([n2.id])
        assert n2.estado == "pendente" and n2.tentativas == EV.MAX_TENTATIVAS and "Sem conexão" in n2.erro   # para nas 3 tentativas

        def recusa(req, timeout):
            raise urllib.error.HTTPError(req.full_url, 401, "Unauthorized", {}, io.BytesIO(
                json.dumps({"error": {"code": 190, "message": "Invalid OAuth access token"}}).encode()))

        n3 = MS.criar_notificacao(env, os_, "Terceira", canal="whatsapp")
        EV.enviar_pendentes(env, limite=1000, abrir=recusa)
        n3 = env["svc.notificacao"].browse([n3.id])
        assert n3.tentativas == EV.MAX_TENTATIVAS and "token" in n3.erro.lower()          # 4xx definitivo: não repete

        enviados = []

        class SMTPFalso:
            def __init__(self, host, porta, timeout=None, context=None):
                self.host, self.porta = host, porta

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def starttls(self, context=None):
                enviados.append("starttls")

            def login(self, u, s):
                enviados.append(("login", u, s))

            def send_message(self, msg):
                enviados.append((msg["To"], msg["Subject"], msg.get_content().strip()))

        set_values(env, {"servicos.envio_email": True, "servicos.smtp_host": "smtp.exemplo.com", "servicos.smtp_porta": 587,
                         "servicos.smtp_usuario": "os@exemplo.com", "servicos.smtp_senha": "s3nha",
                         "servicos.smtp_remetente": "Oficina <os@exemplo.com>"})
        assert EV.canais_ligados(env) == {"whatsapp", "email"}
        EV.enviar_pendentes(env, limite=1000, abrir=abrir, smtp_cls=SMTPFalso)
        assert env["svc.notificacao"].browse([n_em.id]).estado == "enviada"
        assert "starttls" in enviados and ("login", "os@exemplo.com", "s3nha") in enviados
        assert ("rita@exemplo.com", "OS pronta", "Sua OS está pronta.") in enviados
        with pytest.raises(EV.EnvioErro, match="não tem e-mail"):
            EV.enviar_email({"host": "h", "porta": 25, "remetente": "a@b.c"}, "sem-arroba", "x", "y", smtp_cls=SMTPFalso)
        from mooduo.addons.mooduo_whatsapp.cloud_api import WhatsAppErro, normalizar_numero

        with pytest.raises(WhatsAppErro, match="não tem telefone"):
            normalizar_numero("")


def test_tela_de_tokens_gera_mostra_uma_vez_e_revoga():
    import datetime as dt
    import re

    from mooduo import db
    from mooduo.seed import ADMIN_PASSWORD
    from mooduo.web.app import app

    with db.init_pool().connection() as conn:
        cid = conn.execute("SELECT company_id FROM core_user WHERE login = 'admin'").fetchone()[0]
    suf = dt.datetime.now().strftime("%H%M%S%f")
    with db.pooled_env(user_id=None, company_id=cid, company_ids=[cid]) as env:
        uid = _usuario(env, f"tok.{suf}", cid)
        papel = env["svc.papel"].create({"user_id": uid, "papel": "atendente"})
        pid = papel.id
    with TestClient(app) as c:
        assert c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 200
        assert "Tokens do aplicativo" in c.get(f"/servicos/acessos/{pid}").text            # botão na tela do acesso
        assert "Nenhum token ainda" in c.get(f"/servicos/acessos/{pid}/tokens").text
        r = c.post(f"/servicos/acessos/{pid}/tokens", data={"dispositivo": "Celular do Zé"})
        token = re.search(r"mdu_[A-Za-z0-9_\-]+", r.text).group(0)
        assert "não aparece de novo" in r.text and "Celular do Zé" in r.text
        assert token not in c.get(f"/servicos/acessos/{pid}/tokens").text                    # só aparece uma vez
        with TestClient(app) as api:
            assert api.get("/api/v1/servicos/minhas-os", headers={"Authorization": f"Bearer {token}"}).status_code == 200
        tid = re.search(r"/tokens/([0-9a-f-]{36})/revogar", c.get(f"/servicos/acessos/{pid}/tokens").text).group(1)
        assert "Token revogado" in c.post(f"/servicos/acessos/{pid}/tokens/{tid}/revogar").text
        with TestClient(app) as api:
            assert api.get("/api/v1/servicos/minhas-os", headers={"Authorization": f"Bearer {token}"}).status_code == 401
        assert "Revogado" in c.get(f"/servicos/acessos/{pid}/tokens").text
        assert "Acesso não encontrado" in c.get(f"/servicos/acessos/{uuid_zero()}/tokens", follow_redirects=True).text
    with db.pooled_env(user_id=None, company_id=cid, company_ids=[cid]) as env:             # quem não é gerente não gera token
        outro = _usuario(env, f"atend.{suf}", cid)
        env["svc.papel"].create({"user_id": outro, "papel": "atendente"})
    with TestClient(app) as c2:
        assert c2.post("/login", data={"login": f"atend.{suf}", "senha": "seg123456"}).status_code == 200
        assert "Só o gerente gera e revoga tokens" in c2.post(f"/servicos/acessos/{pid}/tokens", data={}).text


def uuid_zero():
    import uuid

    return uuid.UUID(int=0)
