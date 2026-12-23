"""Fluxos isolados da captura e da consulta do Ponto."""
from __future__ import annotations

import json
import uuid
from contextlib import nullcontext
from datetime import date, datetime, timedelta, timezone

import pytest
from fastapi import HTTPException
from starlette.requests import Request

from mooduo import clock
from mooduo.addons.mooduo_ponto import servico as P
from mooduo.web import ponto_web as web

from .msg_helpers import funcionario, usuario
from .test_ponto_marcacao import JPEG, _data_url


def _pedido(query=""):
    return Request({"type": "http", "method": "GET", "path": "/", "query_string": query.encode(), "headers": []})


def _dados(**kwargs):
    return {"latitude": -8.76, "longitude": -63.9, "precisao": 8,
            "foto": _data_url(JPEG, "image/jpeg"), **kwargs}


def _jornada(env, nome, login, gestor=None, filial=None):
    pessoa = funcionario(env, nome)
    uid = usuario(env, login, env.company_id, parceiro_id=pessoa.id)
    j = env.conn.execute(
        "INSERT INTO ponto_jornada (id, company_id, nome) VALUES (gen_random_uuid(), %s, %s) RETURNING id",
        (env.company_id, nome + " jornada"),
    ).fetchone()[0]
    env.conn.execute(
        """INSERT INTO ponto_vinculo (id, company_id, parceiro_id, jornada_id, gestor_id, filial, inicio)
           VALUES (gen_random_uuid(), %s, %s, %s, %s, %s, %s)""",
        (env.company_id, pessoa.id, j, gestor, filial, clock.hoje(env)),
    )
    return uid


def _ctx(monkeypatch, env, uid):
    env.user_id = uid
    monkeypatch.setattr(web, "load_context", lambda _: {
        "user": {"id": uid}, "company_id": env.company_id, "active_company": "Ponto Teste",
    })
    monkeypatch.setattr(web, "env_of", lambda _: nullcontext(env))

    def render(_request, template, _ctx, **kw):
        from fastapi.responses import Response
        resposta = Response()
        resposta.dados = {"template": template, **kw}
        return resposta

    monkeypatch.setattr(web, "render", render)


def test_captura_recupera_operacao_sem_dobrar_nsr_com_legado(make_env, monkeypatch):
    with make_env("A") as env:
        uid = _jornada(env, "Registro misto", "ponto.misto")
        _ctx(monkeypatch, env, uid)
        legado = P.registrar(env, foto_data_url=_data_url(JPEG, "image/jpeg"), latitude=-8, longitude=-63)
        assert legado["tipo"] is None
        token = uuid.uuid4()
        req = _pedido()
        dados = _dados(tipo="entrada", operacao_id=str(token))
        confirmado = json.loads(web.marcar(req, dados).body)
        assert confirmado["tipo"] == "entrada"
        assert confirmado["nsr"] == legado["nsr"] + 1
        assert confirmado["momento_exibicao"]
        assert json.loads(web.confirmar(req, token).body) == confirmado
        assert json.loads(web.marcar(req, {**dados, "tipo": "saida"}).body) == confirmado
        proximo = json.loads(web.marcar(req, _dados(tipo="saida", operacao_id=str(uuid.uuid4()))).body)
        assert proximo["nsr"] == confirmado["nsr"] + 1
        assert P.verificar_cadeia(env) == []


def test_lista_escopo_filtro_painel_e_foto_make_env(make_env, monkeypatch):
    with make_env("A") as env:
        gestor = usuario(env, "ponto.gestor", env.company_id)
        pessoa = _jornada(env, "Equipe Norte", "ponto.norte", gestor, "Norte")
        fora = _jornada(env, "Equipe Sul", "ponto.sul", None, "Sul")
        token_norte, token_sul = uuid.uuid4(), uuid.uuid4()
        for uid, token in ((pessoa, token_norte), (fora, token_sul)):
            _ctx(monkeypatch, env, uid)
            assert web.marcar(_pedido(), _dados(tipo="entrada", operacao_id=str(token))).status_code == 200

        _ctx(monkeypatch, env, gestor)
        dados = web.registros_ponto(_pedido("visao=lista&filial=Norte")).dados
        assert [r["funcionario"] for r in dados["registros"]] == ["Equipe Norte"]
        assert dados["registros"][0]["tipo"] == "entrada"
        assert "private" in web.registros_ponto(_pedido()).headers["cache-control"]
        assert not web.registros_ponto(_pedido("visao=kanban&filial=Sul")).dados["registros"]
        painel = web.registros_ponto(_pedido("visao=painel")).dados
        assert painel["indicadores"]["total"]["valor"] == 1
        assert painel["indicadores"]["ativos"]["valor"] == 1
        assert painel["indicadores"]["banco_horas"]["valor"] is None
        assert painel["graficos"]["marcacoes"][0]["valor"] == 1
        assert web.registro_ponto(_pedido(), 1).dados["registro"]["foto_url"] is None
        with pytest.raises(HTTPException) as outra:
            web.registro_ponto(_pedido(), 2)
        assert outra.value.status_code == 404
        assert web.foto(_pedido(), 1).status_code == 404
        assert web.confirmar(_pedido(), token_norte).status_code == 404
        with pytest.raises(HTTPException) as mistura:
            web.relatorio_origem(_pedido("nsr=1&nsr=2"))
        assert mistura.value.status_code == 404

        _ctx(monkeypatch, env, pessoa)
        assert web.foto(_pedido(), 1).body == JPEG
        assert web.confirmar(_pedido(), token_sul).status_code == 404
        pdf = web.relatorio_origem(_pedido("nsr=1&nsr=1"))
        assert pdf.body.startswith(b"%PDF")
        assert pdf.headers["content-disposition"].startswith("inline")


def test_validacao_de_filtros_e_limites():
    hoje = date(2026, 12, 17)
    with pytest.raises(HTTPException, match="datas válidas"):
        web._parametros(_pedido("inicio=nao"), hoje)
    with pytest.raises(HTTPException, match="posterior"):
        web._parametros(_pedido("inicio=2026-12-16&fim=2026-12-15"), hoje)
    visao, filtros, pagina = web._parametros(_pedido("visao=painel&ordem=drop&pagina=-2"), hoje)
    assert (visao, filtros["inicio"], filtros["fim"], filtros["ordem"], pagina) == (
        "painel", "2026-12-17", "2026-12-17", "momento", 1)



def test_duracao_apenas_pares_confirmados():
    entrada = datetime(2026, 12, 17, 23, tzinfo=timezone.utc)
    saida = entrada + timedelta(hours=7, minutes=34)
    assert web._tempo_em_pares([(1, entrada, "entrada"), (1, saida, "saida")]) == 454
    assert web._tempo_em_pares([(1, entrada, "entrada")]) is None
    assert web._tempo_em_pares([(1, entrada, None), (1, saida, "saida")]) is None
    assert web._tempo_em_pares([(1, entrada, "entrada"), (1, saida, "entrada")]) is None
