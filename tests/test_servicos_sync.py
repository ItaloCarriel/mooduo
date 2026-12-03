"""Sincronização do Serviços: só as empresas de salão e barbearia publicam eventos; oficina e pet shop seguem sem publicar."""

import hashlib

import pytest

from mooduo.addons.mooduo_barbearia import models as _models_barbearia  # noqa: F401  (registra o ramo)
from mooduo.addons.mooduo_salao import models as _models_salao  # noqa: F401  (registra o ramo)
from mooduo.addons.mooduo_salao import servicos as SA
from mooduo.addons.mooduo_service import sincronizacao as SYNC
from mooduo.orm import Filter, registry

TIPOS = ("svc.tipo", "svc.situacao", "svc.recurso", "svc.agendamento", "svc.ordem")


def _ramo(env, atividade):
    """Põe a empresa ativa num ramo (na transação do teste, que é desfeita no fim)."""
    env.conn.execute("UPDATE core_company SET atividade = %s WHERE id = %s", (atividade, env.company_id))
    SYNC.limpar_cache()


def _eventos(env, modelo):
    return env.conn.execute(
        "SELECT event_type, aggregate_version FROM sync_outbox WHERE aggregate_type = %s ORDER BY seq", (modelo,)).fetchall()


def _cliente(env):
    return env["core.parceiro"].create({"nome": "Cliente Sync"})


def test_manifesto_e_modelos_publicados():
    from mooduo.config import settings
    from mooduo.modules.manifest import load_manifests

    man = load_manifests(settings.addons_path)["mooduo_service"]
    esperados = {f"{m}.{a}@v1" for m in TIPOS for a in ("criado", "alterado")}
    assert set(man.sync["publish"]) == esperados
    assert man.sync["conflict_policy"]["svc.agendamento"] == "local_wins"
    for m in TIPOS:                                      # só as raízes publicam; o filtro por ramo está ligado
        assert registry.get(m)._sync_publish and registry.get(m)._sync_columns
    for filho, pai in (("svc.item", "svc.ordem"), ("svc.ordem_check", "svc.ordem"), ("svc.ordem_tecnico", "svc.ordem"),
                       ("svc.apontamento", "svc.ordem"), ("svc.aprovacao", "svc.ordem"), ("svc.transicao", "svc.situacao")):
        assert registry.get(filho)._sync_pai[0] == pai and not getattr(registry.get(filho), "_sync_publish", False)
    assert {"servicos.salao", "servicos.barbearia"} <= SYNC.ATIVIDADES_QUE_SINCRONIZAM


@pytest.mark.parametrize("atividade", ["servicos.salao", "servicos.barbearia"])
def test_empresa_de_salao_e_barbearia_publica_criacao_e_alteracao(make_env, atividade):
    with make_env("B") as env:
        _ramo(env, atividade)
        cadeira = env["svc.recurso"].create({"codigo": "C1", "nome": "Cadeira 1"})
        cadeira.write({"nome": "Cadeira principal"})
        ev = _eventos(env, "svc.recurso")
        assert [e[0] for e in ev] == ["svc.recurso.criado", "svc.recurso.alterado"]
        assert ev[1][1] == ev[0][1] + 1                  # a versão sobe a cada alteração (a nuvem aplica a mais nova)
        nome = env.conn.execute("SELECT payload->>'nome' FROM sync_outbox WHERE aggregate_type='svc.recurso' "
                                "ORDER BY seq DESC LIMIT 1").fetchone()[0]
        assert nome == "Cadeira principal"


@pytest.mark.parametrize("atividade", ["varejo", "varejo.petshop", "varejo.oficina", "servicos", "servicos.clinica"])
def test_oficina_pet_shop_e_demais_ramos_nao_publicam(make_env, atividade):
    with make_env("A") as env:
        _ramo(env, atividade)
        cadeira = env["svc.recurso"].create({"codigo": "C1", "nome": "Box 1"})
        cadeira.write({"nome": "Box principal"})
        for m in TIPOS:
            assert _eventos(env, m) == []


def test_evento_da_agenda_e_aceito_pela_nuvem(make_env):
    """O envelope tem o que a nuvem confere: empresa do payload = empresa do evento e SHA-256 do payload."""
    from mooduo.addons.mooduo_sync.models import canonical_json

    with make_env("B") as env:
        _ramo(env, "servicos.salao")
        SA.garantir_servicos(env)
        tipo = env["svc.tipo"].search(Filter.eq("codigo", "salao_escova"), limit=1)
        prof = env["core.parceiro"].create({"nome": "Ana"})
        env["svc.agendamento"].create({"tipo_id": tipo.id, "tecnico_id": prof.id,
                                       "inicio": "2030-03-04 10:00:00", "fim": "2030-03-04 10:45:00"})
        grupo = env["core.company"].browse([env.company_id]).group_id
        evs = env["sync.outbox"].search(Filter.eq("aggregate_type", "svc.agendamento"), order="seq")
        assert len(evs) == 1
        for e in evs:
            env_ = e.envelope(grupo, env.node_id)
            assert env_["company_id"] == str(env.company_id) == env_["payload"]["company_id"]
            assert hashlib.sha256(canonical_json(env_["payload"]).encode()).hexdigest() == env_["payload_sha256"]
            assert env_["aggregate"]["type"] == "svc.agendamento" and env_["event_type"] == "svc.agendamento.criado"
        # os tipos criados pelo ramo também foram publicados (um "criado" por tipo e por situação)
        assert [e[0] for e in _eventos(env, "svc.tipo")].count("svc.tipo.criado") == len(SA.SERVICOS)
        assert [e[0] for e in _eventos(env, "svc.situacao")].count("svc.situacao.criado") == len(SA.SERVICOS) * 4
        # a transição vai dentro do evento da situação: o último evento de uma situação com saída traz as transições
        n = env.conn.execute(
            "SELECT max(jsonb_array_length(payload->'destino_ids')) FROM sync_outbox WHERE aggregate_type='svc.situacao'"
        ).fetchone()[0]
        assert n == 1


def test_linha_da_os_republica_a_os_so_para_salao(make_env):
    """Item, checklist e demais linhas viajam no evento da OS: mudou a linha, a OS publica de novo (versão + 1)."""
    with make_env("B") as env:
        _ramo(env, "servicos.salao")
        SA.garantir_servicos(env)
        tipo = env["svc.tipo"].search(Filter.eq("codigo", "salao_corte_feminino"), limit=1)
        cli = _cliente(env)
        os_ = env["svc.ordem"].create({"parceiro_id": cli.id, "defeito": "Corte", "tipo_id": tipo.id, "atende": "nenhum"})
        antes = _eventos(env, "svc.ordem")
        env["svc.item"].create({"ordem_id": os_.id, "descricao": "Corte", "tipo": "servico", "quantidade": 1,
                                "preco_unitario": 80})
        depois = _eventos(env, "svc.ordem")
        assert len(depois) > len(antes) and depois[-1][0] == "svc.ordem.alterado"
        assert depois[-1][1] > antes[-1][1]                # a nuvem aplica a versão mais nova
        n = env.conn.execute("SELECT jsonb_array_length(payload->'item_ids') FROM sync_outbox "
                             "WHERE aggregate_type='svc.ordem' ORDER BY seq DESC LIMIT 1").fetchone()[0]
        assert n == 1                                      # o último evento já leva a linha nova


def test_linha_da_os_nao_publica_fora_do_salao(make_env):
    with make_env("A") as env:
        _ramo(env, "varejo.oficina")
        tipo = env["svc.tipo"].create({"codigo": "teste_sync", "nome": "Teste", "exige_ativo": False})
        cli = _cliente(env)
        os_ = env["svc.ordem"].create({"parceiro_id": cli.id, "defeito": "X", "tipo_id": tipo.id, "atende": "nenhum"})
        env["svc.item"].create({"ordem_id": os_.id, "descricao": "Peça", "tipo": "peca", "quantidade": 1,
                                "preco_unitario": 10})
        for m in TIPOS:
            assert _eventos(env, m) == []
        assert env.conn.execute("SELECT count(*) FROM sync_outbox WHERE aggregate_type LIKE 'svc.%%'").fetchone()[0] == 0


def test_publicar_existentes_manda_o_que_ja_havia_uma_vez(make_env):
    with make_env("B") as env:
        _ramo(env, "varejo")                               # ainda não sincroniza: nada é publicado
        env["svc.recurso"].create({"codigo": "C9", "nome": "Cadeira antiga"})
        assert _eventos(env, "svc.recurso") == []
        _ramo(env, "servicos.barbearia")                   # o ramo passa a sincronizar
        enviados = SYNC.publicar_existentes(env)
        assert enviados["svc.recurso"] == 1
        assert [e[0] for e in _eventos(env, "svc.recurso")] == ["svc.recurso.criado"]
        assert SYNC.publicar_existentes(env)["svc.recurso"] == 0      # não repete o que já foi


def test_empresa_sem_ramo_registrado_nao_publica_e_cache_respeita_a_troca(make_env):
    with make_env("B") as env:
        _ramo(env, "servicos.salao")
        assert SYNC.empresa_sincroniza(env, env.company_id) is True
        _ramo(env, "varejo")                               # limpa o cache
        assert SYNC.empresa_sincroniza(env, env.company_id) is False
        assert SYNC.empresa_sincroniza(env, None) is False
