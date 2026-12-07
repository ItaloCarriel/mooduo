"""M0 — acesso pelo registro pai: técnico só nas O.S. dele; sem acesso ao registro = recusado (403 na web)."""

from __future__ import annotations

import pytest

from mooduo.addons.mooduo_mensagens import acesso as AC
from mooduo.addons.mooduo_mensagens import servico as M
from mooduo.orm import AccessError
from tests.msg_helpers import como, os_, tecnico, usuario, voltar


def test_tecnico_nao_le_fio_de_os_de_outro(make_env):
    with make_env("A") as env:
        uid, func = tecnico(env, "tec.acesso")
        minha = os_(env, "Minha", funcionario_id=func.id)
        outra = os_(env, "Outra")
        M.nota(env, "svc.ordem", outra.id, "Nota na OS dos outros")
        t = como(env, uid)
        with pytest.raises(AccessError, match="não é sua"):
            M.mensagens(t, "svc.ordem", outra.id)
        with pytest.raises(AccessError):
            M.nota(t, "svc.ordem", outra.id, "tentativa")
        M.nota(t, "svc.ordem", minha.id, "Peça trocada")          # nota na própria OS: pode (D13 recomendado)
        assert [m["corpo"] for m in M.mensagens(t, "svc.ordem", minha.id, filtro="notas")] == ["Peça trocada"]
        with pytest.raises(AccessError):                           # mensagem ao cliente exige alterar a OS
            M.postar(t, "svc.ordem", minha.id, "Olá")
        voltar(env)


def test_nota_por_leitor_desligada_exige_alterar(make_env):
    from mooduo.addons.mooduo_settings.models import set_values

    with make_env("A") as env:
        uid, func = tecnico(env, "tec.d13")
        minha = os_(env, "Minha", funcionario_id=func.id)
        set_values(env, {"mensagens.nota_por_leitor": False})
        t = como(env, uid)
        with pytest.raises(AccessError):
            M.nota(t, "svc.ordem", minha.id, "sem permissão agora")
        voltar(env)


def test_modelo_sem_chatter_e_registro_inexistente(make_env):
    import uuid

    with make_env("A") as env:
        with pytest.raises(AccessError, match="não tem mensagens"):
            M.nota(env, "core.produto", uuid.uuid4(), "x")
        with pytest.raises(AccessError, match="não encontrado"):
            M.nota(env, "svc.ordem", uuid.uuid4(), "x")


def test_atendente_posta_mensagem_simulada_e_segue(make_env):
    from mooduo.addons.mooduo_mensagens.adaptadores import adaptador

    with make_env("A") as env:
        o = os_(env)
        uid = usuario(env, "atend.msg", env.company_id)
        a = como(env, uid)
        antes = len(adaptador().enviados)
        m = M.postar(a, "svc.ordem", o.id, "Seu orçamento está pronto")
        assert m.direcao == "saida" and m.canal == "simulado" and m.status_entrega == "enviado"
        assert m.destino == "cliente@exemplo.com" and not m.interno
        assert len(adaptador().enviados) == antes + 1
        assert [s["usuario_id"] for s in M.seguidores(a, "svc.ordem", o.id)] == [uid]      # autor segue
        voltar(env)


def test_desinstalado_nada_funciona_e_dados_ficam(make_env):
    with make_env("A") as env:
        o = os_(env)
        M.nota(env, "svc.ordem", o.id, "Antes de desinstalar")
        env.conn.execute("UPDATE mooduo_module_state SET state = 'uninstalled' WHERE name = 'mooduo_mensagens'")
        env.__dict__.pop("_msg_cache", None)
        assert not AC.instalado(env)
        with pytest.raises(AccessError, match="não está instalado"):
            M.nota(env, "svc.ordem", o.id, "x")
        o.write({"defeito": "Gravar a OS continua normal"})       # ganchos não fazem nada
        env.conn.execute("UPDATE mooduo_module_state SET state = 'installed' WHERE name = 'mooduo_mensagens'")
        env.__dict__.pop("_msg_cache", None)
        assert [m["corpo"] for m in M.mensagens(env, "svc.ordem", o.id, filtro="notas")] == ["Antes de desinstalar"]


def test_modulo_vem_por_padrao_e_nao_desinstala(conn):
    """D1 (rev 1.6 do plano): mooduo_mensagens é base do sistema — pedir a desinstalação dá erro e nada muda."""
    from mooduo.config import settings
    from mooduo.modules import installer

    assert conn.execute("SELECT state FROM mooduo_module_state WHERE name = 'mooduo_mensagens'").fetchone()[0] == "installed"
    with pytest.raises(ValueError, match="faz parte da base do sistema"):
        installer.desinstalar_modulo(conn, settings.addons_path, "mooduo_mensagens")
    assert conn.execute("SELECT state FROM mooduo_module_state WHERE name = 'mooduo_mensagens'").fetchone()[0] == "installed"
