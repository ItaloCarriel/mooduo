"""M1 — chatter na O.S.: nota interna não aparece para o contato externo; anexo grande recusado; tipo pelo conteúdo."""

from __future__ import annotations

import pytest

from mooduo.addons.mooduo_mensagens import servico as M
from mooduo.addons.mooduo_mensagens.acesso import MensagensErro
from tests.msg_helpers import os_, png


def test_nota_interna_nao_aparece_para_externo(make_env):
    with make_env("A") as env:
        o = os_(env)
        M.nota(env, "svc.ordem", o.id, "Cliente parece insatisfeito")
        M.postar(env, "svc.ordem", o.id, "Seu aparelho está pronto")
        M.registrar_sistema(env, "svc.ordem", o.id, "Plano iniciado")
        externo = M.mensagens(env, "svc.ordem", o.id, externo=True)
        assert [m["corpo"] for m in externo] == ["Seu aparelho está pronto"]
        interno = [m["corpo"] for m in M.mensagens(env, "svc.ordem", o.id)]
        assert "Cliente parece insatisfeito" in interno and "Plano iniciado" in interno
        assert [m["corpo"] for m in M.mensagens(env, "svc.ordem", o.id, filtro="notas")] == ["Cliente parece insatisfeito"]


def test_anexo_grande_recusado_e_tipo_pelo_conteudo(make_env):
    with make_env("A") as env:
        o = os_(env)
        with pytest.raises(MensagensErro, match="grande demais"):
            M.nota(env, "svc.ordem", o.id, "foto", anexos=[("grande.png", png(b"x" * (21 * 1024 * 1024)))])
        m = M.nota(env, "svc.ordem", o.id, "laudo", anexos=[("laudo.png", b"%PDF-1.4 laudo")])   # nome mente, conteúdo é PDF
        an = M.mensagens(env, "svc.ordem", o.id)[0]["anexos"]
        assert m and an[0]["mime"] == "application/pdf"
        baixado = M.anexo_para_baixar(env, an[0]["id"])
        assert baixado[0] == b"%PDF-1.4 laudo" and baixado[1] == "application/pdf"


def test_anexo_de_20mb_aceito(make_env):
    with make_env("A") as env:
        o = os_(env)
        dados = b"%PDF-1.4" + b"0" * (20 * 1024 * 1024 - 16)
        M.anexar(env, "svc.ordem", o.id, [("manual.pdf", dados)])
        assert M.mensagens(env, "svc.ordem", o.id)[0]["anexos"][0]["tamanho"] == len(dados)


def test_seguidores_recebem_notificacao(make_env):
    from tests.msg_helpers import como, usuario, voltar

    with make_env("A") as env:
        o = os_(env)
        u1 = usuario(env, "seg.um", env.company_id)
        u2 = usuario(env, "seg.dois", env.company_id)
        M.seguir(env, "svc.ordem", o.id, [u1, u2])
        e1 = como(env, u1)
        M.nota(e1, "svc.ordem", o.id, "Aviso aos seguidores")
        voltar(env)
        notifs = {r[0] for r in env.conn.execute("SELECT usuario_id FROM msg_notificacao WHERE canal = 'app'").fetchall()}
        assert u2 in notifs and u1 not in notifs                       # o autor não é notificado
        assert M.deixar_de_seguir(como(env, u2), "svc.ordem", o.id) == 1
        voltar(env)
        assert len(M.mensagens(env, "svc.ordem", o.id, filtro="notas")) == 1
        assert M.contagem(env, o)["mensagens"] == len(M.mensagens(env, "svc.ordem", o.id))
