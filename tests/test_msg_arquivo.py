"""M0 — arquivos por hash: confere o sha256, dedupe só dentro da empresa, tipo pelo conteúdo, limite e GC."""

from __future__ import annotations

import hashlib

import pytest

from mooduo.addons.mooduo_mensagens import armazenamento as ARM
from mooduo.addons.mooduo_mensagens import servico as M
from mooduo.addons.mooduo_mensagens.acesso import MensagensErro
from tests.msg_helpers import os_, png


def test_hash_e_dedupe_por_empresa(make_env, companies):
    with make_env("A", allowed="AB") as env:
        dados = png(b"mesmo conteudo")
        a1 = ARM.guardar(env, companies["A"], dados, "a.png")
        a2 = ARM.guardar(env, companies["A"], dados, "b.png")
        b1 = ARM.guardar(env, companies["B"], dados, "a.png")
        assert a1[0] == a2[0] and a1[0] != b1[0]                       # mesma empresa reaproveita; outra não
        assert a1[1] == hashlib.sha256(dados).hexdigest() and a1[2] == "image/png"
        assert ARM.ler(env, a1[0]) == (dados, "image/png")


def test_disco_confere_hash(make_env, companies, tmp_path, monkeypatch):
    monkeypatch.setenv("MOODUO_ANEXOS_ARMAZENAMENTO", "disco")
    monkeypatch.setenv("MOODUO_ANEXOS_DIR", str(tmp_path))
    with make_env("A") as env:
        dados = png(b"no disco")
        aid, h, _m, _t = ARM.guardar(env, companies["A"], dados, "d.png")
        caminho = tmp_path / str(companies["A"]) / h[:2] / h
        assert caminho.read_bytes() == dados
        assert ARM.ler(env, aid)[0] == dados
        caminho.write_bytes(b"trocado")
        assert ARM.ler(env, aid) is None                                # conteúdo trocado no disco não é entregue


def test_tipo_pelo_conteudo_e_limite(make_env, companies):
    with make_env("A") as env:
        with pytest.raises(MensagensErro, match="não aceito"):
            ARM.guardar(env, companies["A"], b"<html><script>alert(1)</script></html>", "foto.png")
        with pytest.raises(MensagensErro, match="não aceito"):
            ARM.guardar(env, companies["A"], b"MZ\x90\x00\x03\x00\x00\x00" + b"\x00" * 40, "relatorio.pdf")
        assert ARM.detectar(b"%PDF-1.7 ...", "x.png") == "application/pdf"
        grande = png(b"0" * (20 * 1024 * 1024))
        with pytest.raises(MensagensErro, match="grande demais"):
            ARM.guardar(env, companies["A"], grande, "g.png")


def test_gc_apaga_so_orfao_antigo(make_env, companies):
    with make_env("A") as env:
        o = os_(env)
        M.anexar(env, "svc.ordem", o.id, [("usado.png", png(b"usado"))])
        orfao = ARM.guardar(env, companies["A"], png(b"orfao"), "o.png")[0]
        novo = ARM.guardar(env, companies["A"], png(b"orfao novo"), "n.png")[0]
        env.conn.execute("UPDATE msg_arquivo SET criado_em = now() - interval '40 days'")
        env.conn.execute("UPDATE msg_arquivo SET criado_em = now() WHERE id = %s", (novo,))
        assert ARM.coletar_orfaos(env, 30) == 1
        assert not env.conn.execute("SELECT 1 FROM msg_arquivo WHERE id = %s", (orfao,)).fetchone()
        assert env.conn.execute("SELECT count(*) FROM msg_arquivo").fetchone()[0] >= 2
