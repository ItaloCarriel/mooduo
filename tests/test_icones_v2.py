"""Ícones v2 (pacote do Italo, 07/12/2026): mapa chave → arquivo, arquivos limpos, sem degradê nem sombra."""
import pathlib
import re

import yaml

WEB = pathlib.Path(__file__).resolve().parents[1] / "mooduo" / "web"


def _A():
    from mooduo.web import app as A   # import tardio: o conftest registra os modelos antes
    return A
TPL = WEB / "templates"
ICONES = TPL / "icones"


def _ui_src():
    return (TPL / "_ui.html").read_text(encoding="utf-8")


def _app_svg():
    bloco = _ui_src().split("{% set APP_SVG = {", 1)[1].split("} %}", 1)[0]
    return dict(re.findall(r"'([a-z_]+)':\s*'([a-z_]+)'", bloco))


def _ui_module():
    return _A().templates.env.get_template("_ui.html").module   # mesmo ambiente (filtros, autoescape) do app


def test_mapa_tem_arquivo_e_cobre_todos_os_apps():
    mapa = _app_svg()
    assert len(mapa) == 23
    for chave, arq in mapa.items():
        assert (ICONES / "apps" / f"{arq}.svg").is_file(), chave
    linha = dict(re.findall(r"'([a-z_]+)':\s*\('([a-z_-]+)',", _ui_src().split("{% set APP_LINHA = {", 1)[1].split("} %}", 1)[0]))
    for a in _A().APPS:
        if not a.get("custom"):        # sem desenho no pacote (Entregas): pictograma de linha no bloco do Sistema
            assert a["key"] in mapa or a["key"] in linha, a["key"]
    # reservados para A Pagar / A Receber: arquivo guardado, sem app nem chave no mapa
    for r in ("contas_pagar", "contas_receber"):
        assert (ICONES / "apps" / f"{r}.svg").is_file()
        assert r not in mapa


def test_arquivos_limpos_sem_metadata():
    arquivos = list(ICONES.rglob("*"))
    svgs = [f for f in arquivos if f.is_file()]
    assert len(svgs) == 96 and all(f.suffix == ".svg" for f in svgs)
    proibidos = ("c2pa", "anthropic", "claude", "<metadata", "<script", "{", "lineargradient", "id=")
    for f in svgs:
        txt = f.read_text(encoding="utf-8").lower()
        for p in proibidos:
            assert p not in txt, (f.name, p)


def test_app_icon_inline_e_fallback():
    ui = _ui_module()
    pdv = str(ui.app_icon("pdv", 72))
    assert pdv.startswith('<svg class="o-app-icon') and 'width="72" height="72"' in pdv
    assert (ICONES / "apps" / "pdv.svg").read_text(encoding="utf-8").strip() in pdv
    assert "&lt;" not in pdv and "linearGradient" not in pdv
    outro = str(ui.app_icon("inexistente"))
    assert (ICONES / "apps" / "apps.svg").read_text(encoding="utf-8").strip() in outro


def test_studio_sem_brilho():
    ui = _ui_module()
    s = str(ui.custom_icon("box", "#123456"))
    assert 'opacity=".12"' not in s and 'fill="#123456"' in s and 'stroke="#fff"' in s  # fundo na cor escolhida, desenho branco


def test_css_sem_sombra_e_em_breve_45():
    css = (WEB / "static" / "mooduo.css").read_text(encoding="utf-8")
    linha = next(l for l in css.splitlines() if l.startswith(".o-app .o-app-icon {"))
    assert "drop-shadow" not in linha
    assert "body.o-home::before" not in css
    assert ".o-app.is-soon .o-app-icon { opacity: .45; }" in css
    for l in css.splitlines():
        if ".o-app-icon" in l and "is-soon" in l:
            assert "grayscale" not in l, l
    apple = (WEB / "static" / "apple.css").read_text(encoding="utf-8")
    assert ':root:not([data-theme="light"]) .o-app .o-app-icon' not in apple
    assert ".o-app:focus-visible { outline: 2px solid var(--mooduo-focus); outline-offset: 2px; }" in apple  # foco sem sombra


def test_oficina_sem_custom():
    of = next(a for a in _A().APPS if a["key"] == "oficina")
    assert not of.get("custom") and "icon" not in of and "color" not in of


def test_locacao_tem_icone_proprio_existente_em_icons():
    loc = next(a for a in _A().APPS if a["key"] == "locacao")
    assert loc.get("custom") is True and loc["color"] == "#B45309"
    assert loc["icon"] == "file-text"
    assert loc["icon"] in _ui_module().ICONS
    s = str(_ui_module().custom_icon(loc["icon"], loc["color"], 72))
    assert 'fill="#B45309"' in s and 'stroke="#fff"' in s  # fundo colorido, desenho branco


def test_frete_usa_icone_de_frete():
    root = WEB.parent
    cfg = yaml.safe_load((root / "addons" / "mooduo_frete" / "settings.yaml").read_text(encoding="utf-8"))
    assert cfg["sections"][0]["icon"] == "frete"


def test_email_usa_envelope_de_linha():
    ui = _ui_module()
    s = str(ui.app_icon("email", 28))
    assert 'fill="#3F4A5A"' in s and 'stroke="#fff"' in s and "<rect width=\"20\" height=\"16\" x=\"2\" y=\"4\"" in s   # 'mail' do ICONS no bloco do Sistema
    assert s != str(ui.app_icon("configuracoes", 28))
    root = WEB.parent
    cfg = yaml.safe_load((root / "addons" / "mooduo_email" / "settings.yaml").read_text(encoding="utf-8"))
    assert cfg["sections"][0]["icon"] == "email"


def test_sem_id_repetido_na_home_e_em_configuracoes():
    from collections import Counter

    from fastapi.testclient import TestClient

    from mooduo.seed import ADMIN_PASSWORD

    with TestClient(_A().app) as c:
        c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
        for url in ("/", "/configuracoes"):
            r = c.get(url)
            assert r.status_code == 200, url
            assert "o-app-icon" in r.text, url
            repetidos = {i: n for i, n in Counter(re.findall(r'\bid="([^"]+)"', r.text)).items() if n > 1}
            assert not repetidos, (url, repetidos)
            assert "linearGradient" not in r.text, url


def test_entregas_usa_caixa_de_linha():
    ui = _ui_module()
    s = str(ui.app_icon("entregas", 28))
    assert 'fill="#D6336C"' in s and 'stroke="#fff"' in s and '<path d="M21 8 12 3 3 8v8l9 5 9-5z"/>' in s  # 'box' no bloco da Operação
