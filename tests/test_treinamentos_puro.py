"""Validação do catálogo sem banco ou recursos externos."""

import io
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from PIL import Image

from mooduo.addons.mooduo_treinamentos import acesso as A
from mooduo.addons.mooduo_treinamentos import conteudo as C
from mooduo.modules.manifest import load_manifests
from mooduo.orm import AccessError


def test_catalogo_sob_demanda_privado():
    p = Path(__file__).resolve().parents[1]
    m = load_manifests(p / "mooduo/addons")[A.MODULO]
    assert m.on_demand and m.application and not m.auto_install
    assert m.sync["publish"] == [] and m.multi_company["transactional_models"] == []
    from mooduo.addons.mooduo_core import segmentos

    assert segmentos.OPCIONAIS[A.MODULO]["so_a_mao"]
    assert not segmentos.ligado_sem_configuracao(A.MODULO, {A.MODULO})


@pytest.mark.parametrize(
    "alteracao",
    [
        {"titulo": "  "},
        {"duracao_min": "-1"},
        {"nota_min": 101},
        {"nivel": "inventado"},
        {"idioma": "não é código"},
        {"tags": ",".join(str(n) for n in range(21))},
        {"visibilidade": "admin"},
        {"inscricao": "outra"},
        {"conclusao": "sem regra"},
    ],
)
def test_validacao_de_metadados(alteracao):
    with pytest.raises(C.Erro):
        C.metadados({"titulo": "Curso", **alteracao})


def test_metadados_padrao_e_etiquetas():
    r = C.metadados({"titulo": "  Aula  ", "tags": "PDV, PDV, caixa", "sequencial": "1"})
    assert r["titulo"] == "Aula" and r["tags"] == ["PDV", "caixa"] and r["sequencial"]
    assert r["visibilidade"] == "restrito" and r["inscricao"] == "manual"


def test_artigo_remove_elementos_ativos_e_atributos():
    r = C.artigo(
        '<h2 onclick="x()">Aula</h2><p><b>Olá &amp; bem-vindo</b><img src=x onerror=alert(1)><script>x()</script><iframe src=x></iframe></p>'
    )
    assert "<h2>Aula</h2>" in r and "<b>Olá &amp; bem-vindo</b>" in r
    assert "<script" not in r and "<img" not in r and "<iframe" not in r and "onclick" not in r
    assert C.artigo(r) == r
    with pytest.raises(C.Erro):
        C.artigo("<p> </p>")


@pytest.mark.parametrize(
    "url",
    [
        "javascript:alert(1)",
        "file:///etc/passwd",
        "https://youtube.com@evil.example/watch?v=1",
        "https://youtube.com.evil.test/watch?v=1",
        "http://youtu.be/X",
        "https://youtube.com:999/watch?v=1",
        "https://www.youtube.com/",
        "https://127.0.0.1/a",
        "https://youtu.be/X\\Y",
        "https://youtu.be/X\nY",
    ],
)
def test_url_video_recusa(url):
    with pytest.raises(C.Erro):
        C.video_url(url)


def test_url_video_permitido():
    assert C.video_url("https://www.youtube.com/watch?v=abc") == "https://www.youtube.com/watch?v=abc"
    assert C.video_url("https://vimeo.com/123") == "https://vimeo.com/123"


def test_recodifica_imagem_e_limita_arquivo():
    imagem = io.BytesIO()
    Image.new("RGBA", (12, 10), (20, 100, 50, 128)).save(imagem, "PNG")
    resultado, mime = C.arquivo("imagem", imagem.getvalue())
    assert mime == "image/jpeg" and Image.open(io.BytesIO(resultado)).size == (12, 10)
    for tipo, dados in [
        ("imagem", b'<svg onload="x()"/>'),
        ("pdf", b"%PDF-1.4 incompleto"),
        ("video_arquivo", b"html"),
        ("pdf", b"x" * (C.MAX_ARQUIVO + 1)),
    ]:
        with pytest.raises(C.Erro):
            C.arquivo(tipo, dados)
    pdf = b"%PDF-1.4\n%%EOF"
    assert C.arquivo("pdf", pdf) == (pdf, "application/pdf")
    mp4 = b"\x00\x00\x00\x14ftypisom" + b"\x00" * 10
    assert C.arquivo("video_arquivo", mp4) == (mp4, "video/mp4")


def test_papel_sem_usuario_e_empresa_desligada(monkeypatch):
    env = SimpleNamespace(user_id=None, company_id="A", company_ids=["A"], conn=Mock())
    with pytest.raises(AccessError):
        A.papel(env)
    env.conn.execute.assert_not_called()
    env.user_id = "u"
    env.conn.execute.return_value.fetchone.return_value = None
    with pytest.raises(AccessError):
        A.papel(env)
    env.conn.execute.return_value.fetchone.return_value = (False,)
    acesso = Mock()
    acesso.tem_grupo.return_value = False
    monkeypatch.setattr(A, "Acesso", lambda env: acesso)
    with pytest.raises(AccessError):
        A.papel(env)
    acesso.tem_grupo.side_effect = lambda app, grupo: grupo == "Instrutor"
    assert A.papel(env) == "instrutor"
    env.conn.execute.return_value.fetchone.return_value = (True,)
    assert A.papel(env) == "admin"


def test_templates_compilam_without_db():
    from jinja2 import Environment, FileSystemLoader

    env = Environment(loader=FileSystemLoader(str(Path(__file__).resolve().parents[1] / "mooduo/web/templates")))
    env.filters["dt"] = str
    for nome in (
        "treinamentos_lista.html",
        "treinamentos_curso.html",
        "treinamentos_curso_form.html",
        "treinamentos_conteudo_form.html",
        "_treinamentos_campos.html",
    ):
        env.get_template(nome)
