"""Imagens sintéticas: nunca usa fotos de funcionários."""
from io import BytesIO
from uuid import uuid4

import pytest
from PIL import Image, PngImagePlugin

from mooduo.addons.mooduo_ponto import foto_referencia as F
from mooduo.orm import AccessError, DomainError

from .msg_helpers import funcionario, usuario


def _sintetica(cor="blue", formato="PNG", tamanho=(32, 20), **opcoes):
    buff = BytesIO()
    Image.new("RGB", tamanho, cor).save(buff, format=formato, **opcoes)
    return buff.getvalue()


def test_normaliza_e_remove_metadados():
    meta = PngImagePlugin.PngInfo()
    meta.add_text("comentario", "metadado sintético")
    recodificada = F.normalizar(_sintetica(tamanho=(1200, 600), pnginfo=meta), "image/png")
    with Image.open(BytesIO(recodificada)) as imagem:
        assert imagem.format == "JPEG"
        assert imagem.size == (1024, 512)
        assert "comentario" not in imagem.info
        assert not imagem.getexif()
        assert "icc_profile" not in imagem.info


def test_respeita_orientacao_exif_antes_de_remover_metadados():
    exif = Image.Exif()
    exif[274] = 6
    saida = F.normalizar(_sintetica(formato="JPEG", exif=exif), "image/jpeg")
    with Image.open(BytesIO(saida)) as imagem:
        assert imagem.size == (20, 32)
        assert not imagem.getexif()


@pytest.mark.parametrize(("dados", "mime"), [
    (b"nao e imagem", "image/jpeg"),
    (_sintetica(), "image/jpeg"),
    (_sintetica(), "image/gif"),
    (b"", "image/png"),
    (b"x" * (F.LIMITE_UPLOAD + 1), "image/png"),
])
def test_recusa_imagem_invalida(dados, mime):
    with pytest.raises(DomainError):
        F.normalizar(dados, mime)


def test_recusa_imagem_animada():
    buff = BytesIO()
    imagens = [Image.new("RGB", (32, 20), cor) for cor in ("white", "blue")]
    imagens[0].save(buff, format="PNG", save_all=True, append_images=imagens[1:], duration=100)
    with pytest.raises(DomainError, match="estática"):
        F.normalizar(buff.getvalue(), "image/png")


def test_recusa_excesso_de_pixels(monkeypatch):
    monkeypatch.setattr(F, "LIMITE_PIXELS", 500)
    with pytest.raises(DomainError, match="megapixels"):
        F.normalizar(_sintetica(), "image/png")


def _vinculo(env):
    p = funcionario(env, "Pessoa sintética")
    j = env["ponto.jornada"].create({"nome": "Jornada sintética"})
    return env["ponto.vinculo"].create({"parceiro_id": p.id, "jornada_id": j.id})


def test_persistencia_cifrada_escopo_e_eventos(make_env):
    with make_env("A", allowed="AB") as env:
        empresa = env.company_id
        outra_empresa = next(c for c in env.company_ids if c != empresa)
        v = _vinculo(env)
        adm = usuario(env, "referencia.admin.a", empresa, admin=True)
        outra_adm = usuario(env, "referencia.admin.b", outra_empresa, admin=True)
        operador = usuario(env, "referencia.operador", empresa)
        with pytest.raises(AccessError):
            F.tem(env, v.id)  # contexto de sistema não carrega autorização para fotos
        env.user_id = operador
        with pytest.raises(AccessError):
            F.guardar(env, v.id, _sintetica(), "image/png")
        env.user_id = outra_adm
        with pytest.raises(AccessError):
            F.tem(env, v.id)
        with pytest.raises(DomainError, match="empresa ativa"):
            F.tem(env.with_company(outra_empresa), v.id)
        env.user_id = adm
        assert F.tem(env, v.id) is False
        assert F.ler(env, v.id) is None
        assert not F.remover(env, v.id)
        with pytest.raises(DomainError, match="empresa ativa"):
            F.tem(env, uuid4())
        F.guardar(env, v.id, _sintetica(), "image/png")
        assert F.tem(env, v.id)
        novo_funcionario = funcionario(env, "Pessoa sintética diferente")
        with pytest.raises(DomainError, match="Remova a foto de referência"):
            v.write({"parceiro_id": novo_funcionario.id})
        assert F.tem(env, v.id)
        primeira = F.ler(env, v.id)
        cifrada, = env.conn.execute("SELECT foto_cifrada FROM ponto_foto_referencia WHERE vinculo_id=%s", (v.id,)).fetchone()
        assert primeira.startswith(b"\xff\xd8")
        assert bytes(cifrada) != primeira
        F.guardar(env, v.id, _sintetica("red"), "image/png")
        assert F.ler(env, v.id) != primeira
        v.archive()
        with pytest.raises(DomainError, match="Ative"):
            F.guardar(env, v.id, _sintetica(), "image/png")
        assert F.remover(env, v.id)
        assert not F.tem(env, v.id)
        assert F.ler(env, v.id) is None
        eventos = env.conn.execute(
            """SELECT acao, ator_id FROM ponto_foto_referencia_evento
               WHERE company_id=%s AND vinculo_id=%s ORDER BY id""", (empresa, v.id),
        ).fetchall()
        assert eventos == [(acao, adm) for acao in ("cadastrou", "visualizou", "substituiu", "visualizou", "removeu")]
        assert env.conn.execute("SELECT count(*) FROM ponto_marcacao WHERE company_id=%s", (empresa,)).fetchone()[0] == 0
