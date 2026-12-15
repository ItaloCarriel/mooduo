"""Chat interno, fase 1 (canais da equipe no módulo Mensagens): criação, privado só para membros (no serviço e na rota,
inclusive para o administrador), mensagem com menção, editar e apagar só pelo autor ("Mensagem apagada" no lugar),
não lidas, arquivar, anexos (imagem, vídeo, áudio, documento), isolamento entre empresas e o app que some com o
"Chat interno" desligado em Módulos por empresa."""

from __future__ import annotations

import uuid

import pytest

from mooduo.addons.mooduo_mensagens import canais as CH
from mooduo.addons.mooduo_mensagens.acesso import MensagensErro
from mooduo.orm import AccessError
from tests.msg_helpers import como, usuario, voltar
from tests.qa_helpers import _admin, empresa_isolada, env_commit  # noqa: F401 — fixtures
from tests.qa_helpers import web_qa as _web_qa  # noqa: F401


def _ligar(env, valor=True):
    """Liga ou desliga o "Chat interno" da empresa ativa em Módulos por empresa (core_company_module)."""
    from mooduo.addons.mooduo_core import segmentos

    segmentos._gravar(env.conn, env.company_id, CH.MODULO, valor, "manual")
    segmentos.limpar_cache()


PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
# WebM de áudio como o MediaRecorder grava: cabeçalho EBML com DocType "webm", trilha de áudio (TrackType 2) e o 1º
# Cluster; os bytes "de vídeo" depois do Cluster são dados do áudio e não podem enganar a detecção
WEBM_AUDIO = (b"\x1a\x45\xdf\xa3\x9f\x42\x86\x81\x01\x42\x82\x84webm" + b"\x16\x54\xae\x6b\xae\x83\x81\x02"
              + b"\x1f\x43\xb6\x75" + b"\x83\x81\x01" * 8)
WEBM_VIDEO = b"\x1a\x45\xdf\xa3\x9f\x42\x82\x84webm" + b"\x16\x54\xae\x6b\xae\x83\x81\x01" + b"\x1f\x43\xb6\x75" + b"\x00" * 16
MP4_VIDEO = b"\x00\x00\x00\x18ftypisom\x00\x00\x02\x00isomiso2" + b"\x00\x00\x00\x08moov" + b"hdlrvide" + b"\x00" * 16
PDF = b"%PDF-1.4\n%teste\n"


# ------------------------------------------------------------------ serviço
def test_criar_canal_e_mensagem_com_mencao(make_env):
    with make_env("A") as env:
        _ligar(env)
        ana = usuario(env, "chat.ana", env.company_id)
        bia = usuario(env, "chat.bia", env.company_id)
        env.conn.execute("UPDATE core_user SET nome = 'Ana Souza' WHERE id = %s", (ana,))
        env.conn.execute("UPDATE core_user SET nome = 'Beatriz Lima' WHERE id = %s", (bia,))
        a = como(env, ana)
        canal = CH.criar_canal(a, "  Vendas   balcão ", descricao="Avisos do balcão", membros=[bia])
        assert canal.nome == "Vendas balcão" and not canal.privado
        assert {m["usuario_id"] for m in CH.membros(a, canal.id)} == {ana, bia}           # quem cria entra
        with pytest.raises(MensagensErro, match="Já existe"):
            CH.criar_canal(a, "vendas BALCÃO")
        with pytest.raises(MensagensErro, match="nome"):
            CH.criar_canal(a, "   ")

        m = CH.postar(a, canal.id, "Oi @beatriz lima, o pedido chegou. @Ninguém")
        conv = CH.mensagens(a, canal.id)
        assert [x["corpo"] for x in conv["mensagens"]] == ["Oi @beatriz lima, o pedido chegou. @Ninguém"]
        assert conv["mensagens"][0]["mencionados"] == ["Beatriz Lima"] and conv["mensagens"][0]["autor"] == "Ana Souza"
        tipo, menc = env.conn.execute("SELECT tipo, mencionados FROM msg_mensagem WHERE id = %s", (m.id,)).fetchone()
        assert tipo == "chat" and menc == [bia]                                           # tabela de mensagens de sempre
        avisos = env.conn.execute("SELECT usuario_id FROM msg_notificacao WHERE mensagem_id = %s", (m.id,)).fetchall()
        assert [r[0] for r in avisos] == [bia]                                            # só quem foi mencionado
        assert CH.mensagens(como(env, bia), canal.id)["mensagens"][0]["eu_mencionado"]

        # ordem cronológica e paginação simples (as mais recentes primeiro)
        for i in range(3):
            CH.postar(a, canal.id, f"msg {i}")
        p0 = CH.mensagens(a, canal.id, por_pagina=2)
        assert [x["corpo"] for x in p0["mensagens"]] == ["msg 1", "msg 2"] and p0["tem_anteriores"]
        p1 = CH.mensagens(a, canal.id, pagina=1, por_pagina=2)
        assert [x["corpo"] for x in p1["mensagens"]][-1] == "msg 0" and p1["tem_anteriores"] is False

        assert [c["nome"] for c in CH.listar(a, "balc")] == ["Vendas balcão"]             # busca pelo nome
        assert CH.listar(a, "financeiro") == []
        voltar(env)


def test_privado_so_membro_ve(make_env):
    with make_env("A") as env:
        _ligar(env)
        dono = usuario(env, "chat.dono", env.company_id)
        membro = usuario(env, "chat.membro", env.company_id)
        fora = usuario(env, "chat.fora", env.company_id)
        d = como(env, dono)
        canal = CH.criar_canal(d, "Diretoria", privado=True, membros=[membro])
        CH.postar(d, canal.id, "Segredo da diretoria")
        publico = CH.criar_canal(d, "Geral")

        assert CH.mensagens(como(env, membro), canal.id)["mensagens"][0]["corpo"] == "Segredo da diretoria"
        f = como(env, fora)
        assert [c["nome"] for c in CH.listar(f)] == ["Geral"]                             # o privado nem aparece
        assert not f["msg.canal"].browse([canal.id])                                      # regra de registro
        for fn in (lambda: CH.mensagens(f, canal.id), lambda: CH.postar(f, canal.id, "oi"),
                   lambda: CH.entrar(f, canal.id), lambda: CH.membros(f, canal.id)):
            with pytest.raises(AccessError):
                fn()
        # menção a quem não é membro do privado não vale (nem avisa)
        env.conn.execute("UPDATE core_user SET nome = 'Fulano Fora' WHERE id = %s", (fora,))
        m = CH.postar(d, canal.id, "@Fulano Fora veja isto")
        assert env.conn.execute("SELECT mencionados FROM msg_mensagem WHERE id = %s", (m.id,)).fetchone()[0] == []

        # canal público: vê sem ser membro, mas precisa entrar para escrever
        assert CH.mensagens(f, publico.id)["mensagens"] == []
        with pytest.raises(MensagensErro, match="Entre no canal"):
            CH.postar(f, publico.id, "oi")
        CH.entrar(f, publico.id)
        CH.postar(f, publico.id, "cheguei")
        # só quem criou (ou o administrador) altera o canal e os membros
        with pytest.raises(AccessError, match="Só quem criou"):
            CH.salvar_canal(f, publico.id, nome="Geral 2")
        with pytest.raises(MensagensErro, match="não pode sair"):                         # o privado não fica sem dono
            CH.sair(d, canal.id)
        CH.salvar_canal(d, canal.id, nome="Diretoria", privado=True, membros=[])            # tira o membro
        with pytest.raises(AccessError):
            CH.mensagens(como(env, membro), canal.id)
        assert {m["usuario_id"] for m in CH.membros(d, canal.id)} == {dono}               # quem criou fica
        voltar(env)


def test_editar_e_apagar_so_pelo_autor(make_env):
    with make_env("A") as env:
        _ligar(env)
        autor = usuario(env, "chat.autor", env.company_id)
        outro = usuario(env, "chat.outro", env.company_id)
        env.conn.execute("UPDATE core_user SET nome = 'Outro Colega' WHERE id = %s", (outro,))
        a, o = como(env, autor), como(env, outro)
        canal = CH.criar_canal(a, "Oficina", membros=[outro])
        m = CH.postar(a, canal.id, "Peça chegou")
        with pytest.raises(AccessError, match="Só quem escreveu"):
            CH.editar_mensagem(o, m.id, "alterado por outro")
        with pytest.raises(AccessError, match="Só quem escreveu"):
            CH.apagar_mensagem(o, m.id)
        with pytest.raises(MensagensErro, match="vazia"):
            CH.editar_mensagem(a, m.id, "   ")
        outro_canal = CH.criar_canal(a, "Outro canal")
        with pytest.raises(AccessError, match="não encontrada"):                          # a rota confere o canal
            CH.apagar_mensagem(a, m.id, canal_id=outro_canal.id)

        CH.editar_mensagem(a, m.id, "Peça chegou, @Outro Colega")
        x = CH.mensagens(a, canal.id)["mensagens"][0]
        assert x["corpo"] == "Peça chegou, @Outro Colega" and x["editada_em"] and x["mencionados"] == ["Outro Colega"]
        assert env.conn.execute("SELECT count(*) FROM msg_notificacao WHERE mensagem_id = %s", (m.id,)).fetchone()[0] == 1
        CH.editar_mensagem(a, m.id, "Peça chegou, @Outro Colega!")                       # a mesma menção não avisa de novo
        assert env.conn.execute("SELECT count(*) FROM msg_notificacao WHERE mensagem_id = %s", (m.id,)).fetchone()[0] == 1

        CH.editar_mensagem(a, m.id, "Peça chegou.")                                       # tirou a menção: aviso cancelado
        assert env.conn.execute("SELECT estado FROM msg_notificacao WHERE mensagem_id = %s", (m.id,)).fetchone()[0] == "cancelada"
        CH.editar_mensagem(a, m.id, "Peça chegou, @Outro Colega!")

        CH.apagar_mensagem(a, m.id)
        x = CH.mensagens(o, canal.id)["mensagens"][0]                                    # fica no lugar, para todos
        assert x["apagada"] and x["corpo"] == "" and x["autor"] and x["quando"] and x["mencionados"] == []
        assert x["anexos"] == [] and not x["meu"] and not CH.mensagens(a, canal.id)["mensagens"][0]["meu"]
        apagada, corpo = env.conn.execute("SELECT apagada_em, corpo FROM msg_mensagem WHERE id = %s", (m.id,)).fetchone()
        assert apagada is not None and corpo == "Peça chegou, @Outro Colega!"             # marcada, não apagada do banco
        with pytest.raises(MensagensErro, match="já foi apagada"):
            CH.editar_mensagem(a, m.id, "de novo")
        geral = CH.criar_canal(a, "Geral oficina")                                       # quem criou e saiu não volta
        CH.sair(a, geral.id)
        CH.salvar_canal(a, geral.id, nome="Geral oficina", descricao="nova")
        assert autor not in {x["usuario_id"] for x in CH.membros(a, geral.id)}
        m2 = CH.postar(o, canal.id, "minha")
        CH.sair(o, canal.id)
        with pytest.raises(MensagensErro, match="Entre no canal"):                         # saiu: não mexe mais
            CH.editar_mensagem(o, m2.id, "mudei")
        voltar(env)


def test_mencao_com_pontuacao_e_nomes_iguais():
    a, b, c = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    gente = [{"id": a, "nome": "Ana", "login": "ana"}, {"id": b, "nome": "Ana Souza", "login": "asouza"},
             {"id": c, "nome": "Ana", "login": "ana2"}]
    assert CH.resolver_mencoes("Fala com a @Ana.", gente) == [a, c]                       # mesmo nome: as duas
    assert CH.resolver_mencoes("@ana2, veja", gente) == [c]
    assert CH.resolver_mencoes("@Ana Souza veja", gente) == [b]                           # o nome maior ganha
    assert CH.resolver_mencoes("escreva para ana@empresa.com", gente) == []
    assert CH.resolver_mencoes("o e-mail é contato@ana, confere", gente) == []


def test_isolamento_entre_empresas(make_env, companies):
    with make_env("A", allowed="AB") as env:
        _ligar(env)
        uid_a = usuario(env, "chat.emp.a", env.company_id)
        canal = CH.criar_canal(como(env, uid_a), "Só da A")
        CH.postar(como(env, uid_a), canal.id, "Assunto da A")
        b = como(env, None, [companies["B"]])                                             # só a empresa B
        _ligar(b)
        assert all(c["nome"] != "Só da A" for c in CH.listar(b))
        with pytest.raises(AccessError):
            CH.mensagens(b, canal.id)
        assert b.conn.execute("SELECT count(*) FROM msg_canal WHERE id = %s", (canal.id,)).fetchone()[0] == 0     # RLS
        assert b.conn.execute("SELECT count(*) FROM msg_mensagem WHERE corpo = 'Assunto da A'").fetchone()[0] == 0
        da_b = CH.criar_canal(b, "Só da A")                                               # nome livre na outra empresa
        # quem vê as duas empresas só usa o chat da empresa ativa
        voltar(env)
        assert [c["id"] for c in CH.listar(env)] == [canal.id]
        with pytest.raises(AccessError, match="outra empresa"):
            CH.mensagens(env, da_b.id)
        voltar(env)


def test_desligado_recusa(make_env):
    from mooduo.addons.mooduo_core import segmentos

    assert segmentos.validar_mapa() == []
    assert CH.MODULO in segmentos.OPCIONAIS and CH.MODULO not in segmentos.BASE
    assert all(CH.MODULO not in mods for _c, _r, mods, _s in segmentos.ATIVIDADES)     # nenhum ramo liga sozinho
    with make_env("A") as env:
        _ligar(env)
        canal = CH.criar_canal(env, "Antes de desligar")
        _ligar(env, False)
        assert CH.chat_ligado(env) is False
        with pytest.raises(AccessError, match="não está ligado"):
            CH.criar_canal(env, "Qualquer")
        with pytest.raises(AccessError, match="não está ligado"):
            CH.listar(env)
        with pytest.raises(AccessError, match="não está ligado"):
            CH.mensagens(env, canal.id)
        assert segmentos.tem_dados(env.conn, env.company_id, CH.MODULO)                   # o canal conta como uso
        _ligar(env)
        assert CH.chat_ligado(env) is True and [c["nome"] for c in CH.listar(env)] == ["Antes de desligar"]
        # empresa ainda não configurada vê os opcionais instalados, menos o chat (só o administrador liga)
        env.conn.execute("DELETE FROM core_company_module WHERE company_id = %s", (env.company_id,))
        segmentos.limpar_cache()
        assert segmentos.estado(env.conn, env.company_id) is None and CH.chat_ligado(env) is False
        assert CH.MODULO in segmentos.desligados(env.conn, env.company_id)
        segmentos.limpar_cache()


def test_admin_nao_ve_canal_privado_de_que_nao_e_membro(make_env):
    with make_env("A") as env:
        _ligar(env)
        dono = usuario(env, "chat.dono.adm", env.company_id)
        adm = usuario(env, "chat.adm", env.company_id, admin=True)
        d, ad = como(env, dono), como(env, adm)
        assert ad.acesso.e_super()                                                        # é mesmo administrador
        privado = CH.criar_canal(d, "Conversa reservada", privado=True)
        m = CH.postar(d, privado.id, "Só eu leio", anexos=[("nota.pdf", PDF)])
        aid = env.conn.execute("SELECT id FROM msg_anexo WHERE mensagem_id = %s", (m.id,)).fetchone()[0]
        ad = como(env, adm)
        assert all(c["id"] != privado.id for c in CH.listar(ad))
        assert CH.arquivados(ad) == []
        assert not ad["msg.canal"].browse([privado.id])
        for fn in (lambda: CH.mensagens(ad, privado.id), lambda: CH.membros(ad, privado.id),
                   lambda: CH.entrar(ad, privado.id), lambda: CH.postar(ad, privado.id, "oi"),
                   lambda: CH.salvar_canal(ad, privado.id, nome="Tomado"), lambda: CH.arquivar(ad, privado.id),
                   lambda: CH.anexo_do_canal(ad, privado.id, aid), lambda: CH.desarquivar(ad, privado.id)):
            with pytest.raises(AccessError):
                fn()
        from mooduo.addons.mooduo_mensagens import servico as SV

        assert SV.anexo_para_baixar(ad, aid) is None                                      # nem pela rota do chatter
        voltar(env)


def test_canal_publico_nao_vaza_para_outra_empresa(make_env, companies):
    with make_env("A", allowed="AB") as env:
        _ligar(env)
        ua = usuario(env, "chat.vaza.a", env.company_id)
        ub = usuario(env, "chat.vaza.b", companies["B"])                                  # só tem acesso à B
        a = como(env, ua)
        publico = CH.criar_canal(a, "Mural da A")
        m = CH.postar(a, publico.id, "Recado da A", anexos=[("foto.png", PNG)])
        aid = env.conn.execute("SELECT id FROM msg_anexo WHERE mensagem_id = %s", (m.id,)).fetchone()[0]
        assert ub not in {u["id"] for u in CH.usuarios_da_empresa(a)}                     # nem como membro ou menção
        with pytest.raises(MensagensErro, match="não tem acesso"):
            CH.salvar_canal(a, publico.id, nome="Mural da A", membros=[ub])
        b = como(env, ub, [companies["B"]])
        _ligar(b)
        assert all(c["id"] != publico.id for c in CH.listar(b))
        for fn in (lambda: CH.mensagens(b, publico.id), lambda: CH.entrar(b, publico.id),
                   lambda: CH.anexo_do_canal(b, publico.id, aid)):
            with pytest.raises(AccessError):
                fn()
        assert b.conn.execute("SELECT count(*) FROM msg_mensagem WHERE corpo = 'Recado da A'").fetchone()[0] == 0
        assert b.conn.execute("SELECT count(*) FROM msg_anexo WHERE id = %s", (aid,)).fetchone()[0] == 0
        voltar(env)


def test_nao_lidas_por_canal(make_env):
    with make_env("A") as env:
        _ligar(env)
        ana = usuario(env, "chat.lida.ana", env.company_id)
        bia = usuario(env, "chat.lida.bia", env.company_id)
        canal = CH.criar_canal(como(env, ana), "Recados", membros=[bia])
        outro = CH.criar_canal(como(env, ana), "Sem membro bia")
        # quem entrou agora não herda o histórico como não lido; para o teste, entrou há uma hora
        env.conn.execute("UPDATE msg_seguidor SET criado_em = criado_em - interval '1 hour'")

        def nao_lidas(uid):
            return {c["nome"]: c["nao_lidas"] for c in CH.listar(como(env, uid))}

        m1 = CH.postar(como(env, ana), canal.id, "um")
        CH.postar(como(env, ana), canal.id, "dois")
        CH.postar(como(env, ana), outro.id, "fora")
        assert nao_lidas(bia) == {"Recados": 2, "Sem membro bia": 0}                     # não membro: sem contador
        assert nao_lidas(ana)["Recados"] == 0                                             # as próprias não contam
        CH.apagar_mensagem(como(env, ana), m1.id)
        assert nao_lidas(bia)["Recados"] == 1                                             # apagada não conta
        b = como(env, bia)
        CH.marcar_lido(b, b["msg.canal"].browse([canal.id]))
        assert nao_lidas(bia)["Recados"] == 0
        m3 = CH.postar(como(env, ana), canal.id, "três")
        env.conn.execute("UPDATE msg_mensagem SET criada_em = criada_em + interval '1 second' WHERE id = %s", (m3.id,))
        assert nao_lidas(bia)["Recados"] == 1
        voltar(env)


def test_arquivar_canal(make_env):
    with make_env("A") as env:
        _ligar(env)
        dono = usuario(env, "chat.arq.dono", env.company_id)
        membro = usuario(env, "chat.arq.membro", env.company_id)
        canal = CH.criar_canal(como(env, dono), "Projeto X", membros=[membro])
        CH.postar(como(env, dono), canal.id, "histórico")
        with pytest.raises(AccessError, match="Só quem criou"):
            CH.arquivar(como(env, membro), canal.id)
        CH.arquivar(como(env, dono), canal.id)
        for uid in (dono, membro):
            assert all(c["id"] != canal.id for c in CH.listar(como(env, uid)))
        for fn in (lambda: CH.mensagens(como(env, membro), canal.id), lambda: CH.postar(como(env, dono), canal.id, "x")):
            with pytest.raises(AccessError, match="arquivado"):
                fn()
        assert [c["id"] for c in CH.arquivados(como(env, dono))] == [canal.id]
        assert CH.arquivados(como(env, membro)) == []
        with pytest.raises(AccessError, match="Só quem criou"):
            CH.desarquivar(como(env, membro), canal.id)
        novo = CH.criar_canal(como(env, dono), "projeto x")                               # o nome ficou livre
        with pytest.raises(MensagensErro, match="Já existe"):
            CH.desarquivar(como(env, dono), canal.id)
        CH.salvar_canal(como(env, dono), novo.id, nome="Projeto Y")
        CH.desarquivar(como(env, dono), canal.id)
        assert [x["corpo"] for x in CH.mensagens(como(env, membro), canal.id)["mensagens"]] == ["histórico"]
        voltar(env)


def test_deteccao_de_audio_e_video():
    from mooduo.addons.mooduo_mensagens import armazenamento as ARM

    assert ARM.detectar(WEBM_AUDIO) == "audio/webm"
    assert ARM.detectar(WEBM_VIDEO) == "video/webm"
    assert ARM.detectar(b"OggS\x00\x02" + b"\x00" * 20 + b"OpusHead") == "audio/ogg"
    assert ARM.detectar(b"ID3\x04\x00" + b"\x00" * 20) == "audio/mpeg"
    assert ARM.detectar(b"RIFF\x24\x00\x00\x00WAVEfmt ") == "audio/wav"
    assert ARM.detectar(MP4_VIDEO) == "video/mp4"
    assert ARM.detectar(MP4_VIDEO[:24], "gravacao.m4a") == "audio/mp4"                   # voz do celular (índice no fim)
    assert ARM.detectar(b"\x00\x00\x00\x18ftypM4A \x00\x00\x00\x00" + b"hdlrsoun") == "audio/mp4"
    assert ARM.detectar(b"\x1a\x45\xdf\xa3\x9f\x42\x82\x88matroska" + b"\x00" * 8) is None          # .mkv não
    heic = b"\x00\x00\x00\x18ftypheic\x00\x00\x00\x00mif1heic" + b"\x00" * 8
    assert ARM.detectar(heic) is None                                                     # foto HEIC não vira vídeo
    assert ARM.detectar(b"ID3;Cliente;Valor\n1;Ana;10\n", "lista.csv") == "text/csv"      # CSV que começa com ID3
    assert ARM.detectar(b"MZ\x90\x00\x03\x00\x00\x00") is None                          # executável não


def test_anexos_no_canal(make_env):
    from mooduo.addons.mooduo_mensagens import armazenamento as ARM

    with make_env("A") as env:
        _ligar(env)
        ana = usuario(env, "chat.anx.ana", env.company_id)
        fora = usuario(env, "chat.anx.fora", env.company_id)
        a = como(env, ana)
        canal = CH.criar_canal(a, "Fotos da obra", privado=True)
        m = CH.postar(a, canal.id, "", anexos=[("obra.png", PNG), ("recado.webm", WEBM_AUDIO), ("visita.mp4", MP4_VIDEO),
                                              ("orcamento.pdf", PDF)])
        x = CH.mensagens(a, canal.id)["mensagens"][0]
        assert x["corpo"] == "" and {n["nome"]: n["tipo"] for n in x["anexos"]} == {
            "obra.png": "imagem", "recado.webm": "audio", "visita.mp4": "video", "orcamento.pdf": "arquivo"}
        tipos = dict(env.conn.execute("SELECT nome, tipo FROM msg_anexo WHERE mensagem_id = %s", (m.id,)).fetchall())
        assert tipos["obra.png"] == "foto" and tipos["recado.webm"] == "documento"        # tabela de anexos de sempre
        audio = next(n for n in x["anexos"] if n["tipo"] == "audio")
        dados, mime, nome = CH.anexo_do_canal(a, canal.id, audio["id"])
        assert dados == WEBM_AUDIO and mime == "audio/webm" and nome == "recado.webm"
        with pytest.raises(AccessError):                                                  # privado: não membro não baixa
            CH.anexo_do_canal(como(env, fora), canal.id, audio["id"])
        outro = CH.criar_canal(a, "Outro")
        assert CH.anexo_do_canal(a, outro.id, audio["id"]) is None                       # o anexo é deste canal
        CH.editar_mensagem(a, m.id, "")                                                   # só anexo: pode ficar sem texto

        a = como(env, ana)
        with pytest.raises(MensagensErro, match="Escreva a mensagem ou anexe"):
            CH.postar(a, canal.id, "  ")
        with pytest.raises(MensagensErro, match="Tipo de arquivo não aceito"):
            CH.postar(a, canal.id, "programa", anexos=[("virus.exe", b"MZ\x90\x00\x03\x00\x00\x00")])
        with pytest.raises(MensagensErro, match="no máximo"):
            CH.postar(a, canal.id, "muitos", anexos=[(f"f{i}.pdf", PDF) for i in range(CH.MAX_ANEXOS + 1)])
        from mooduo.addons.mooduo_settings.models import set_company_values

        set_company_values(env, env.company_id, {"mensagens.limite_anexo_mb": 1})
        a = como(env, ana)
        with pytest.raises(MensagensErro, match="grande demais"):
            CH.postar(a, canal.id, "grande", anexos=[("grande.webm", WEBM_AUDIO + b"\x00" * (1024 * 1024))])
        with pytest.raises(MensagensErro, match="Tipo de arquivo não aceito"):           # o chatter da OS segue sem mídia
            ARM.guardar(a, env.company_id, WEBM_AUDIO, "recado.webm")

        CH.apagar_mensagem(a, m.id)                                                       # apagada: anexo sai junto
        assert CH.mensagens(a, canal.id)["mensagens"][0]["anexos"] == []
        assert CH.anexo_do_canal(a, canal.id, audio["id"]) is None
        from mooduo.addons.mooduo_mensagens import servico as SV

        assert SV.anexo_para_baixar(a, audio["id"]) is None
        voltar(env)


# ------------------------------------------------------------------ telas (HTTP)
@pytest.fixture()
def web_qa(_web_qa):
    from mooduo.addons.mooduo_settings import acesso_padrao as AP

    adm = _admin()
    try:
        AP.grupos_padrao_para_novo_usuario(adm, _web_qa.empresa.user_id)
    finally:
        adm.close()
    return _web_qa


def _ligar_http(cid, valor=True):
    with env_commit(cid) as env:
        _ligar(env, valor)


def _logar(login):
    from fastapi.testclient import TestClient

    from mooduo.web.app import app

    c = TestClient(app)
    c.__enter__()
    r = c.post("/login", data={"login": login, "senha": "seg123456"}, follow_redirects=False)
    assert r.status_code == 303, "login falhou"
    return c


def _limpar_usuarios(ids):
    adm = _admin()
    try:
        adm.execute("DELETE FROM acesso_usuario_grupo WHERE user_id = ANY(%s)", (list(ids),))
    finally:
        adm.close()


def test_app_some_com_chat_desligado(web_qa):
    from mooduo.addons.mooduo_core import segmentos

    cid = web_qa.empresa.id
    with env_commit(cid) as env:                                                         # empresa ainda não configurada:
        assert segmentos.estado(env.conn, cid) is None                                    # vê os opcionais instalados,
        adm = usuario(env, f"admmod{uuid.uuid4().hex[:6]}", cid, admin=True)              # mas não o chat (so_a_mao)
        login_adm = env.conn.execute("SELECT login FROM core_user WHERE id = %s", (adm,)).fetchone()[0]
    try:
        assert 'href="/chat"' not in web_qa.get("/").text
        assert web_qa.get("/chat").status_code == 404
        assert web_qa.get("/chat/novo").status_code == 404
        c = _logar(login_adm)                                         # o administrador liga em Módulos por empresa
        try:
            tela = c.get(f"/configuracoes/modulos-empresa?empresa={cid}")
            assert tela.status_code == 200 and "Chat interno" in tela.text
            r = c.post("/configuracoes/modulos-empresa", data={"empresa": str(cid), "acao": "salvar",
                                                                "ligado": [CH.MODULO]}, follow_redirects=False)
            assert r.status_code == 303
        finally:
            c.__exit__(None, None, None)
    finally:
        _limpar_usuarios([adm])
    segmentos.limpar_cache()
    assert 'href="/chat"' in web_qa.get("/").text
    r = web_qa.get("/chat")
    assert r.status_code == 200 and "Novo canal" in r.text
    _ligar_http(cid, False)
    assert web_qa.get("/chat").status_code == 404 and 'href="/chat"' not in web_qa.get("/").text


def test_rota_do_canal_privado_so_para_membros(web_qa):
    cid = web_qa.empresa.id
    _ligar_http(cid)
    with env_commit(cid) as env:
        fora = usuario(env, f"fora{uuid.uuid4().hex[:6]}", cid)
        login_fora = env.conn.execute("SELECT login FROM core_user WHERE id = %s", (fora,)).fetchone()[0]
    try:
        r = web_qa.post("/chat/novo", data={"nome": "Gerência", "descricao": "Só a gerência", "privado": "1"},
                        follow_redirects=False)
        url = r.headers.get("location", "")
        assert r.status_code == 303 and uuid.UUID(url.removeprefix("/chat/"))             # foi para o canal criado
        r = web_qa.post(f"{url}/mensagens", data={"corpo": "Meta do mês: segredo"}, follow_redirects=False)
        assert r.status_code == 303
        pagina = web_qa.get(url)
        assert pagina.status_code == 200 and "Meta do mês: segredo" in pagina.text and "Privado" in pagina.text

        c = _logar(login_fora)
        try:
            r = c.get(url)
            assert r.status_code == 404 and "segredo" not in r.text                      # não-membro: rota não existe
            assert "Gerência" not in c.get("/chat").text
            r = c.post(f"{url}/mensagens", data={"corpo": "invasão"}, follow_redirects=False)
            assert r.status_code == 404                                                   # não-membro: como se não existisse
            assert c.post(f"{url}/entrar", follow_redirects=False).status_code == 303
            assert c.get(f"{url}/editar").status_code == 404
            with env_commit(cid) as env:
                assert env.conn.execute("SELECT count(*) FROM msg_mensagem WHERE corpo = 'invasão'").fetchone()[0] == 0
            assert c.get(url).status_code == 404                                          # "entrar" não abriu o privado
        finally:
            c.__exit__(None, None, None)
        assert "Gerência" in web_qa.get("/chat?q=ger").text and "Gerência" not in web_qa.get("/chat?q=xyz").text
    finally:
        _limpar_usuarios([fora])


def test_rotas_de_anexo_admin_e_arquivo(web_qa):
    """Anexo pela tela (multipart), download com Range, administrador fora do privado = 404, arquivar e reabrir."""
    cid = web_qa.empresa.id
    _ligar_http(cid)
    with env_commit(cid) as env:
        adm = usuario(env, f"adm{uuid.uuid4().hex[:6]}", cid, admin=True)
        login_adm = env.conn.execute("SELECT login FROM core_user WHERE id = %s", (adm,)).fetchone()[0]
    try:
        r = web_qa.post("/chat/novo", data={"nome": f"Privado {uuid.uuid4().hex[:6]}", "privado": "1"},
                        follow_redirects=False)
        url = r.headers["location"]
        r = web_qa.post(f"{url}/mensagens", data={"corpo": "segue o áudio"},
                        files=[("arquivo", ("recado.webm", WEBM_AUDIO, "audio/webm")), ("arquivo", ("obra.png", PNG, "image/png")),
                               ("arquivo", ("Orçamento – março 📎.pdf", PDF, "application/pdf"))],
                        follow_redirects=False)
        assert r.status_code == 303
        pagina = web_qa.get(url).text
        assert "<audio" in pagina and "<img" in pagina and "segue o áudio" in pagina
        canal_id = url.removeprefix("/chat/")
        with env_commit(cid) as env:
            aid = env.conn.execute(
                """SELECT a.id FROM msg_anexo a JOIN msg_fio f ON f.id = a.fio_id
                    WHERE f.registro_id = %s AND a.nome = 'recado.webm'""", (canal_id,)).fetchone()[0]
        r = web_qa.get(f"{url}/anexos/{aid}")
        assert r.status_code == 200 and r.content == WEBM_AUDIO and r.headers["content-type"].startswith("audio/webm")
        assert r.headers["x-content-type-options"] == "nosniff" and "sandbox" in r.headers["content-security-policy"]
        assert r.headers["content-disposition"].startswith("inline")
        r = web_qa.get(f"{url}/anexos/{aid}", headers={"Range": "bytes=0-3"})
        assert r.status_code == 206 and r.content == WEBM_AUDIO[:4]
        assert r.headers["content-range"] == f"bytes 0-3/{len(WEBM_AUDIO)}"
        assert web_qa.get(f"{url}/anexos/{aid}", headers={"Range": "bytes=999999-"}).status_code == 416
        assert web_qa.get(f"{url}/anexos/{uuid.uuid4()}").status_code == 404
        with env_commit(cid) as env:                                     # nome com acento, travessão e emoji: não quebra
            pdf = env.conn.execute("SELECT id FROM msg_anexo WHERE nome LIKE 'Or%%.pdf' AND fio_id IN "
                                   "(SELECT id FROM msg_fio WHERE registro_id = %s)", (canal_id,)).fetchone()[0]
        r = web_qa.get(f"{url}/anexos/{pdf}?baixar=1")
        assert r.status_code == 200 and r.content == PDF and r.headers["content-disposition"].startswith("attachment")
        assert "filename*=UTF-8''Or%C3%A7amento" in r.headers["content-disposition"]

        c = _logar(login_adm)                                                             # administrador, não membro
        try:
            assert c.get(url).status_code == 404
            assert c.get(f"{url}/anexos/{aid}").status_code == 404
            assert c.get(f"/servicos/conversa/anexos/{aid}").status_code == 404
            assert c.post(f"{url}/arquivar", follow_redirects=False).status_code == 303
        finally:
            c.__exit__(None, None, None)
        assert web_qa.get(url).status_code == 200                                         # o admin não arquivou

        r = web_qa.post(f"{url}/arquivar", follow_redirects=False)
        assert r.status_code == 303 and web_qa.get(url).status_code == 404
        assert canal_id in web_qa.get("/chat?arquivados=1").text
        assert web_qa.post(f"{url}/desarquivar", follow_redirects=False).status_code == 303
        assert web_qa.get(url).status_code == 200
    finally:
        _limpar_usuarios([adm])


# ------------------------------------------------------------------ ações do chat (mensagem direta, reações, fixar,
# responder, favoritar, silenciar, buscar, convidar, renomear, presença)
def _dupla(env):
    ana = usuario(env, "acoes.ana", env.company_id)
    bia = usuario(env, "acoes.bia", env.company_id)
    env.conn.execute("UPDATE core_user SET nome = 'Ana Acoes' WHERE id = %s", (ana,))
    env.conn.execute("UPDATE core_user SET nome = 'Bia Acoes' WHERE id = %s", (bia,))
    return ana, bia


def test_mensagem_direta_so_para_os_dois(make_env):
    with make_env("A") as env:
        _ligar(env)
        ana, bia = _dupla(env)
        carla = usuario(env, "acoes.carla", env.company_id)
        adm = usuario(env, "acoes.adm", env.company_id, admin=True)
        a = como(env, ana)
        dm = CH.abrir_direto(a, bia)
        assert CH.abrir_direto(como(env, bia), ana) == dm                       # a mesma conversa nos dois sentidos
        CH.postar(a, dm, "Oi Bia, sobre a O.S. 12")
        assert CH.mensagens(como(env, bia), dm)["mensagens"][0]["corpo"] == "Oi Bia, sobre a O.S. 12"
        assert [d["outro_id"] for d in CH.diretos(como(env, bia))] == [ana]
        assert CH.diretos(como(env, carla)) == [] and CH.diretos(como(env, adm)) == []
        assert [c["nome"] for c in CH.listar(como(env, carla))] == []           # DM não aparece como canal
        for quem in (carla, adm):
            with pytest.raises(AccessError):                                     # não-membro e administrador: não existe
                CH.mensagens(como(env, quem), dm)
            with pytest.raises(AccessError):
                CH.postar(como(env, quem), dm, "invasão")
        with pytest.raises(AccessError, match="não se altera"):
            CH.salvar_canal(a, dm, nome="Nome novo")
        with pytest.raises(MensagensErro, match="não tem nome"):
            CH.renomear(a, dm, "Outro")
        with pytest.raises(MensagensErro, match="só entre as duas"):
            CH.convidar(a, dm, [carla])
        with pytest.raises(MensagensErro):
            CH.sair(a, dm)
        with pytest.raises(MensagensErro, match="outra pessoa"):
            CH.abrir_direto(a, ana)
        voltar(env)


def test_reacao_por_usuario_e_contagem(make_env):
    with make_env("A") as env:
        _ligar(env)
        ana, bia = _dupla(env)
        a, b = como(env, ana), como(env, bia)
        canal = CH.criar_canal(a, "Reacoes", membros=[bia])
        m = CH.postar(a, canal.id, "Pronto")
        assert CH.reagir(b, canal.id, m.id, "👍") is True
        assert CH.reagir(a, canal.id, m.id, "👍") is True
        reacoes = CH.mensagens(a, canal.id)["mensagens"][0]["reacoes"]
        assert reacoes == [{"emoji": "👍", "qtd": 2, "eu": True}]
        assert CH.mensagens(b, canal.id)["mensagens"][0]["reacoes"] == [{"emoji": "👍", "qtd": 2, "eu": True}]
        assert CH.reagir(b, canal.id, m.id, "👍") is False                        # tirar a própria reação
        assert CH.mensagens(b, canal.id)["mensagens"][0]["reacoes"] == [{"emoji": "👍", "qtd": 1, "eu": False}]
        with pytest.raises(MensagensErro, match="não está disponível"):
            CH.reagir(a, canal.id, m.id, "💩")
        fora = usuario(env, "acoes.fora", env.company_id)
        with pytest.raises(MensagensErro, match="Entre no canal"):
            CH.reagir(como(env, fora), canal.id, m.id, "👍")
        voltar(env)


def test_fixar_e_listar_fixadas(make_env):
    with make_env("A") as env:
        _ligar(env)
        ana, bia = _dupla(env)
        a = como(env, ana)
        canal = CH.criar_canal(a, "Fixadas", membros=[bia])
        m1 = CH.postar(a, canal.id, "Combinado do balcão")
        m2 = CH.postar(a, canal.id, "Reunião sexta")
        CH.fixar(como(env, bia), canal.id, m1.id, True)                           # o membro (não só quem postou) fixa
        fixadas = CH.fixadas(a, canal.id)
        assert [x["corpo"] for x in fixadas] == ["Combinado do balcão"] and fixadas[0]["fixada"]
        assert CH.mensagens(a, canal.id)["mensagens"][1]["fixada"] is False      # a não fixada segue igual
        CH.fixar(a, canal.id, m1.id, False)
        assert CH.fixadas(a, canal.id) == []
        outro = CH.criar_canal(a, "Outro fixar")
        with pytest.raises(AccessError):                                          # mensagem de outro canal não serve
            CH.fixar(a, outro.id, m2.id, True)
        voltar(env)


def test_responder_mostra_citacao(make_env):
    with make_env("A") as env:
        _ligar(env)
        ana, bia = _dupla(env)
        a = como(env, ana)
        canal = CH.criar_canal(a, "Respostas", membros=[bia])
        pergunta = CH.postar(a, canal.id, "Quem fecha o caixa hoje?")
        CH.postar(como(env, bia), canal.id, "Eu fecho", responde_a=pergunta.id)
        resposta = CH.mensagens(a, canal.id)["mensagens"][1]
        assert resposta["responde_a"] == {"id": pergunta.id, "autor": "Ana Acoes", "corpo": "Quem fecha o caixa hoje?",
                                          "apagada": False}
        outro = CH.criar_canal(a, "Respostas outro")
        with pytest.raises(MensagensErro, match="não está mais"):                 # responder a algo de outro canal
            CH.postar(a, outro.id, "x", responde_a=pergunta.id)
        CH.apagar_mensagem(a, pergunta.id)                                        # a citação não mostra o texto apagado
        assert CH.mensagens(a, canal.id)["mensagens"][1]["responde_a"]["apagada"] is True
        assert CH.mensagens(a, canal.id)["mensagens"][1]["responde_a"]["corpo"] == ""
        voltar(env)


def test_favoritar_por_usuario(make_env):
    with make_env("A") as env:
        _ligar(env)
        ana, bia = _dupla(env)
        a, b = como(env, ana), como(env, bia)
        canal = CH.criar_canal(a, "Favoritas", membros=[bia])
        m = CH.postar(a, canal.id, "Guardar isto")
        CH.favoritar(b, canal.id, m.id, True)
        lista = CH.favoritas(b)
        assert [x["corpo"] for x in lista] == ["Guardar isto"] and lista[0]["canal_nome"] == "Favoritas"
        assert CH.favoritas(a) == []                                              # cada um vê as suas
        assert CH.mensagens(b, canal.id)["mensagens"][0]["favorita"] is True
        CH.favoritar(b, canal.id, m.id, False)
        assert CH.favoritas(b) == []
        voltar(env)


def test_silenciar_zera_nao_lidas_e_avisos(make_env):
    with make_env("A") as env:
        _ligar(env)
        ana, bia = _dupla(env)
        a, b = como(env, ana), como(env, bia)
        canal = CH.criar_canal(a, "Silencio", membros=[bia])
        CH.silenciar(b, canal.id, True)
        m = CH.postar(a, canal.id, "@Bia Acoes olha isto")
        assert CH.listar(b)[0]["nao_lidas"] == 0 and CH.listar(b)[0]["silenciado"] is True
        avisos = env.conn.execute("SELECT count(*) FROM msg_notificacao WHERE mensagem_id = %s AND usuario_id = %s",
                                  (m.id, bia)).fetchone()[0]
        assert avisos == 0                                                        # menção não avisa quem silenciou
        assert CH.mensagens(b, canal.id)["mensagens"][0]["eu_mencionado"]         # mas a marca aparece na conversa
        CH.silenciar(b, canal.id, False)
        assert CH.listar(b)[0]["nao_lidas"] == 1 and CH.listar(b)[0]["silenciado"] is False
        voltar(env)


def test_buscar_so_no_canal(make_env):
    with make_env("A") as env:
        _ligar(env)
        ana, bia = _dupla(env)
        a = como(env, ana)
        um = CH.criar_canal(a, "Busca um", membros=[bia])
        dois = CH.criar_canal(a, "Busca dois", membros=[bia])
        CH.postar(a, um.id, "Pedido 100% pronto")
        apagavel = CH.postar(a, um.id, "Pedido sem nada")
        CH.postar(a, dois.id, "Pedido em outro canal")
        achados = CH.buscar(como(env, bia), um.id, "pedido")
        assert [x["corpo"] for x in achados] == ["Pedido sem nada", "Pedido 100% pronto"]
        assert [x["corpo"] for x in CH.buscar(a, um.id, "100%")] == ["Pedido 100% pronto"]   # % não é curinga
        assert CH.buscar(a, um.id, "outro canal") == []
        CH.apagar_mensagem(a, apagavel.id)
        assert [x["corpo"] for x in CH.buscar(a, um.id, "pedido")] == ["Pedido 100% pronto"]
        voltar(env)


def test_convidar_renomear_e_presenca(make_env):
    with make_env("A") as env:
        _ligar(env)
        ana, bia = _dupla(env)
        carla = usuario(env, "acoes.carla2", env.company_id)
        a, b = como(env, ana), como(env, bia)
        canal = CH.criar_canal(a, "Convites")
        assert CH.convidar(a, canal.id, [carla]) == 1
        assert CH.convidar(a, canal.id, [carla]) == 0                            # já estava
        CH.renomear(como(env, carla), canal.id, "Convites da equipe")            # membro que não criou também renomeia
        assert CH.listar(a)[0]["nome"] == "Convites da equipe"
        with pytest.raises(MensagensErro, match="Entre no canal"):
            CH.convidar(b, canal.id, [bia])                                      # bia não é membro: não convida
        CH.marcar_presenca(a)
        assert ana in CH.online(b, [ana, bia]) and bia not in CH.online(b, [bia])
        voltar(env)


def test_rotas_mensagem_direta_e_reacao(web_qa):
    cid = web_qa.empresa.id
    _ligar_http(cid)
    with env_commit(cid) as env:
        outro = usuario(env, f"dm{uuid.uuid4().hex[:6]}", cid)
        login_outro = env.conn.execute("SELECT login FROM core_user WHERE id = %s", (outro,)).fetchone()[0]
        adm = usuario(env, f"dmadm{uuid.uuid4().hex[:6]}", cid, admin=True)
        login_adm = env.conn.execute("SELECT login FROM core_user WHERE id = %s", (adm,)).fetchone()[0]
    try:
        r = web_qa.post("/chat/direto", data={"usuario": str(outro)}, follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"].startswith("/chat/")
        url = r.headers["location"]
        r = web_qa.post(f"{url}/mensagens", data={"corpo": "Oi, tudo bem? segredo-dm"}, follow_redirects=False)
        assert r.status_code == 303
        with env_commit(cid) as env:
            mensagem = env.conn.execute("SELECT id FROM msg_mensagem WHERE corpo = 'Oi, tudo bem? segredo-dm'").fetchone()[0]
        r = web_qa.post(f"{url}/mensagens/{mensagem}/reagir", data={"emoji": "👍"}, follow_redirects=False)
        assert r.status_code == 303 and "👍 1" in web_qa.get(url).text
        c = _logar(login_outro)
        try:
            assert c.get(url).status_code == 200 and "segredo-dm" in c.get(url).text
        finally:
            c.__exit__(None, None, None)
        c = _logar(login_adm)
        try:
            assert c.get(url).status_code == 404                                 # administrador não lê a direta alheia
            assert "segredo-dm" not in c.get("/chat").text
            assert c.post(f"{url}/mensagens/{mensagem}/reagir", data={"emoji": "👍"},
                          follow_redirects=False).status_code == 404
        finally:
            c.__exit__(None, None, None)
    finally:
        _limpar_usuarios([outro, adm])


def test_rotas_da_janela_flutuante(web_qa):
    """Menu de mensagens do topo: "Nova mensagem" acha a pessoa, abre a direta em JSON, a janela lê e escreve; quem
    não é membro de direta alheia recebe 404, como na tela do Chat."""
    cid = web_qa.empresa.id
    _ligar_http(cid)
    with env_commit(cid) as env:
        nome = f"janela{uuid.uuid4().hex[:6]}"
        outro = usuario(env, nome, cid)
        adm = usuario(env, f"janadm{uuid.uuid4().hex[:6]}", cid, admin=True)
        login_adm = env.conn.execute("SELECT login FROM core_user WHERE id = %s", (adm,)).fetchone()[0]
    try:
        r = web_qa.get("/chat/pessoas", params={"q": nome})
        assert r.status_code == 200 and r.headers["cache-control"] == "private, no-store"
        assert [p["id"] for p in r.json()["pessoas"]] == [str(outro)]
        r = web_qa.post("/chat/direto/janela", data={"usuario": str(outro)})
        assert r.status_code == 200
        canal = r.json()["id"]
        assert web_qa.post("/chat/direto/janela", data={"usuario": str(outro)}).json()["id"] == canal   # a mesma
        assert web_qa.post(f"/chat/{canal}/janela/mensagens", data={"corpo": "oi pela janela"}).status_code == 200
        assert web_qa.post(f"/chat/{canal}/janela/mensagens", data={"corpo": "  "}).status_code == 400
        r = web_qa.post(f"/chat/{canal}/janela/mensagens", data={"corpo": ""},
                        files=[("arquivo", ("foto.png", PNG, "image/png")), ("arquivo", ("voz.webm", WEBM_AUDIO, "audio/webm"))])
        assert r.status_code == 200                                              # foto e áudio gravado, sem texto
        d = web_qa.get(f"/chat/{canal}/janela").json()
        assert d["direto"] and d["membro"] and d["nome"] and d["emojis"] and d["max_anexos"]
        assert [(m["corpo"], m["meu"]) for m in d["mensagens"]] == [("oi pela janela", True), ("", True)]
        anexos = d["mensagens"][1]["anexos"]
        assert [(a["nome"], a["tipo"]) for a in anexos] == [("foto.png", "imagem"), ("voz.webm", "audio")]
        assert web_qa.get(anexos[0]["url"]).status_code == 200
        c = _logar(login_adm)
        try:
            assert c.get(f"/chat/{canal}/janela").status_code == 404           # administrador não lê a direta alheia
            assert c.post(f"/chat/{canal}/janela/mensagens", data={"corpo": "x"}).status_code == 404
        finally:
            c.__exit__(None, None, None)
    finally:
        _limpar_usuarios([outro, adm])


def test_previa_da_ultima_mensagem_e_leituras(make_env):
    """Lista de conversas (padrão mensageiro): prévia/autor/hora da última mensagem e até onde cada um leu (✓✓)."""
    with make_env("A") as env:
        _ligar(env)
        ana, bia = _dupla(env)
        a, b = como(env, ana), como(env, bia)
        canal = CH.criar_canal(a, "Balcão", membros=[bia])
        CH.postar(a, canal.id, "primeira")
        msg = CH.postar(b, canal.id, "última do balcão")
        linha = CH.listar(a)[0]
        assert linha["ultima_texto"] == "última do balcão" and linha["ultima_autor"] == "Bia Acoes"
        assert linha["ultima_autor_id"] == bia and linha["ultima"] is not None and not linha["ultima_apagada"]
        CH.apagar_mensagem(b, msg.id, canal_id=canal.id)
        linha = CH.listar(a)[0]
        assert linha["ultima_apagada"] and linha["ultima_texto"] == ""        # apagada não vaza na prévia
        dm = CH.abrir_direto(a, bia)
        CH.postar(a, dm, "oi bia")
        direta = CH.diretos(b)[0]
        assert direta["ultima_texto"] == "oi bia" and direta["ultima_autor_id"] == ana and direta["ultima"]
        assert CH.leituras(a, dm) == {}                                       # ninguém abriu ainda
        CH.marcar_lido(b, b["msg.canal"].browse(dm))
        assert CH.leituras(a, dm)[bia] is not None
        voltar(env)


def test_tela_do_canal_em_baloes(web_qa):
    """A tela do canal é um mensageiro: lista com prévia, balões (minha à direita), visto e campo de digitar."""
    cid = web_qa.empresa.id
    _ligar_http(cid)
    nome = f"Equipe {uuid.uuid4().hex[:6]}"
    r = web_qa.post("/chat/novo", data={"nome": nome, "descricao": "Canal da equipe"}, follow_redirects=False)
    url = r.headers["location"]
    assert web_qa.post(f"{url}/mensagens", data={"corpo": "bom dia equipe"},
                       follow_redirects=False).status_code == 303
    pagina = web_qa.get(url)
    assert pagina.status_code == 200
    for trecho in ("ch-conversa", "ch-balao", "ch-meu", "ch-composer-linha", "ch-enviar", "bom dia equipe",
                   "Você: bom dia equipe", 'title="Enviada"', "ch-voltar"):
        assert trecho in pagina.text, trecho
    lista = web_qa.get("/chat")
    assert "Você: bom dia equipe" in lista.text                               # prévia na lista de conversas


def _portal(env, login, nome):
    uid = usuario(env, login, env.company_id)
    env.conn.execute("UPDATE core_user SET nome = %s, portal = true WHERE id = %s", (nome, uid))
    return uid


def test_portal_fala_com_equipe_com_isolamento(make_env):
    """Cliente do portal: abre direta com qualquer interno e conversa nos dois sentidos; não vê canais (nem
    públicos), não cria canal, não fala com outro cliente e não lê a conversa de outro cliente."""
    with make_env("A") as env:
        _ligar(env)
        ana = usuario(env, "portal.ana", env.company_id)
        env.conn.execute("UPDATE core_user SET nome = 'Ana Equipe' WHERE id = %s", (ana,))
        cli1 = _portal(env, "portal.cli1", "Cliente Um")
        cli2 = _portal(env, "portal.cli2", "Cliente Dois")
        a, c1, c2 = como(env, ana), como(env, cli1), como(env, cli2)
        geral = CH.criar_canal(a, "Geral")
        CH.postar(a, geral.id, "aviso interno")

        dm = CH.abrir_direto(c1, ana)                                          # cliente chama a equipe
        CH.postar(c1, dm, "oi, preciso de ajuda")
        assert [m["corpo"] for m in CH.mensagens(a, dm)["mensagens"]] == ["oi, preciso de ajuda"]
        CH.postar(a, dm, "oi! como posso ajudar?")                             # equipe responde
        assert [m["corpo"] for m in CH.mensagens(c1, dm)["mensagens"]] == [
            "oi, preciso de ajuda", "oi! como posso ajudar?"]
        assert [d["nome"] for d in CH.diretos(c1)] == ["Ana Equipe"]
        assert CH.abrir_direto(a, cli1) == dm                                  # interno reabre a mesma conversa

        assert CH.listar(c1) == [] and CH.arquivados(c1) == []                 # canal público não aparece
        for fn in (lambda: CH.mensagens(c1, geral.id), lambda: CH.postar(c1, geral.id, "oi"),
                   lambda: CH.entrar(c1, geral.id), lambda: CH.criar_canal(c1, "Meu canal")):
            with pytest.raises(AccessError):
                fn()
        with pytest.raises(MensagensErro, match="equipe"):
            CH.abrir_direto(c1, cli2)                                          # cliente não fala com cliente
        with pytest.raises(MensagensErro):                                     # nem entra em canal convidado
            CH.convidar(a, geral.id, [cli1])
        assert CH.diretos(c2) == []                                            # outro cliente: nada da conversa
        with pytest.raises(AccessError):
            CH.mensagens(c2, dm)
        assert not c1.acesso.pode("core.parceiro", "read")                     # cerca do ORM: só o chat
        assert c1.acesso.pode("msg.canal", "read")
        assert not c1.acesso.app_visivel("vendas") and c1.acesso.app_visivel("chat")
        voltar(env)


def test_portal_na_tela_so_chat(web_qa):
    """Na tela: cliente entra, vê a equipe para conversar, conversa; qualquer outro endereço volta para /chat."""
    cid = web_qa.empresa.id
    _ligar_http(cid)
    sufixo = uuid.uuid4().hex[:6]
    login_cli, login_eq = f"portalweb.cli{sufixo}", f"portalweb.eq{sufixo}"
    with env_commit(cid) as env:
        eq = usuario(env, login_eq, cid)
        env.conn.execute("UPDATE core_user SET nome = 'Equipe Portal' WHERE id = %s", (eq,))
        cli = _portal(env, login_cli, "Cliente Portal")
    try:
        c = _logar(login_cli)
        try:
            tela = c.get("/chat")
            assert tela.status_code == 200
            for trecho in ("Falar com a equipe", "Equipe Portal", "Suas conversas"):
                assert trecho in tela.text, trecho
            for fora in ("Novo canal", "Meus canais", "Canais públicos"):
                assert fora not in tela.text, fora
            r = c.post("/chat/direto", data={"usuario": str(eq)}, follow_redirects=False)
            assert r.status_code == 303
            url = r.headers["location"]
            assert c.post(f"{url}/mensagens", data={"corpo": "olá equipe"},
                          follow_redirects=False).status_code == 303
            assert "olá equipe" in c.get(url).text
            for caminho in ("/", "/vendas", "/configuracoes", "/chat/novo"):
                r = c.get(caminho, follow_redirects=False)
                assert r.status_code in (303, 404), (caminho, r.status_code)
                if r.status_code == 303:
                    assert r.headers["location"].endswith("/chat"), caminho
        finally:
            c.__exit__(None, None, None)
        c = _logar(login_eq)                                                   # a equipe vê e responde
        try:
            assert "Cliente Portal" in c.get("/chat").text
            assert "olá equipe" in c.get(url).text
        finally:
            c.__exit__(None, None, None)
    finally:
        _limpar_usuarios([cli, eq])
