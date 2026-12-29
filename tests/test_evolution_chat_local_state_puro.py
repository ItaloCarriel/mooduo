"""Input and authorization contract; no network or database."""
from types import SimpleNamespace
from uuid import uuid4

import pytest

from mooduo.addons.mooduo_whatsapp import evolution_chat_local_state as state
from mooduo.addons.mooduo_whatsapp.evolution_chat import ChatErro


@pytest.mark.parametrize("value", [None, 1, {}, "uuid", [None], [17], [True], ["bad"], [uuid4()] * 101])
def test_ids_invalidos(value):
    with pytest.raises(ChatErro):
        state._ids(value)


def test_ids_limite_deduplicacao():
    rid = uuid4()
    assert state._ids([rid, str(rid)]) == [rid]
    assert state._ids([]) == []
    assert len(state._ids([uuid4() for _ in range(100)])) == 100


@pytest.mark.parametrize("value", [None, 0, 1, "true", [], {}])
def test_favoritar_rejeita_coercao(value):
    with pytest.raises(ChatErro):
        state.favoritar(None, uuid4(), value)


@pytest.mark.parametrize("operation", ["summary", "favorite", "seen"])
def test_sem_admin_nao_consulta_conta_ou_estado(monkeypatch, operation):
    def deny(_env):
        raise ChatErro("Acesso ao Chat indisponível.")

    def forbidden(*_args, **_kwargs):
        pytest.fail("Access beyond authorization")

    monkeypatch.setattr(state.chat, "_admin", deny)
    monkeypatch.setattr(state.chat, "_config", forbidden)
    monkeypatch.setattr(state.chat, "_conta", forbidden)
    env, rid = SimpleNamespace(conn=SimpleNamespace(execute=forbidden)), uuid4()
    with pytest.raises(ChatErro):
        if operation == "summary":
            state.resumir(env, [rid])
        elif operation == "favorite":
            state.favoritar(env, rid, True)
        else:
            state.marcar_visiveis(env, rid, [rid])
