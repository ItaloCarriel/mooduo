import uuid
from datetime import date, datetime, time, timedelta

import pytest

from mooduo import clock
from mooduo.addons.mooduo_ponto.apuracao import EscalaEfetiva, Intervalo
from mooduo.addons.mooduo_ponto.apuracao_store import gravar_apuracao, horas_previstas
from mooduo.orm import AccessError, DomainError
# Inicializa app antes da importação da rota instalada sob demanda.
from mooduo.web import app as _app  # noqa: F401
from mooduo.web import ponto_web as web

from .msg_helpers import usuario
from .test_ponto_registros import _ctx, _jornada, _pedido


def test_persistencia_apuracao_e_painel_com_isolamento_make_env(make_env, monkeypatch, companies):
    with make_env("A", allowed="AB") as env:
        empresa_a = env.company_id
        gestor = usuario(env, "apuracao.gestor", empresa_a)
        admin = usuario(env, "apuracao.rh", empresa_a, admin=True)
        pessoa = _jornada(env, "Funcionário de Alfa", "apuracao.func", gestor, "Norte")
        outro = _jornada(env, "Funcionário de Beta", "apuracao.outro", None, "Sul")
        dia = date(2026, 12, 17)
        fuso = clock.fuso(env)

        def h(hora, offset=0):
            return datetime.combine(dia + timedelta(days=offset), time(hora), fuso)

        monkeypatch.setattr(clock, "now", lambda: h(12, 1))
        vinculos = {}
        for uid, tag in ((pessoa, "a"), (outro, "b")):
            vinculos[tag] = env.conn.execute(
                """UPDATE ponto_vinculo SET inicio = %s WHERE company_id = %s
                   AND parceiro_id = (SELECT parceiro_id FROM core_user WHERE id = %s) RETURNING id""",
                (dia, empresa_a, uid),
            ).fetchone()[0]
        recorte = Intervalo(h(0), h(0, 1))
        escala = EscalaEfetiva(dia, (Intervalo(h(8), h(12)), Intervalo(h(13), h(17))))
        args = dict(vinculo_id=vinculos["a"], dia=dia, recorte=recorte, escala=escala)
        _ctx(monkeypatch, env, gestor)
        with pytest.raises(AccessError):
            gravar_apuracao(env, **args)

        _ctx(monkeypatch, env, admin)
        with pytest.raises(DomainError, match="não encontrado"):
            gravar_apuracao(env, **{**args, "vinculo_id": uuid.uuid4()})
        assert gravar_apuracao(env, **args) == gravar_apuracao(env, **args) == 1
        assert gravar_apuracao(env, **{**args, "escala": EscalaEfetiva(dia, ())}) == 2
        assert gravar_apuracao(env, **args) == 3
        assert horas_previstas(env.conn, empresa_a, [vinculos["a"]], dia, dia) == 480
        assert horas_previstas(env.conn, empresa_a, list(vinculos.values()), dia, dia) is None
        assert horas_previstas(env.conn, companies["B"], [vinculos["a"]], dia, dia) is None
        assert env.conn.execute(
            "SELECT revisao, estado FROM ponto_apuracao_dia WHERE company_id = %s ORDER BY revisao", (empresa_a,),
        ).fetchall() == [(1, "sem_marcacoes"), (2, "folga"), (3, "sem_marcacoes")]

        _ctx(monkeypatch, env, gestor)
        painel = web.registros_ponto(_pedido(f"visao=painel&inicio={dia}&fim={dia}")).dados
        assert painel["indicadores"]["horas_previstas"]["valor"] == "8 h"
        assert painel["indicadores"]["faltas"]["valor"] is None
        tela = web.registros_ponto(_pedido(f"visao=painel&inicio={dia}&fim={dia}&filial=Sul")).dados
        assert tela["indicadores"]["horas_previstas"]["valor"] is None
