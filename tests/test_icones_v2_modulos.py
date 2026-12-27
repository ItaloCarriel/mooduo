"""Ícones v2 em /modulos: cada módulo instalado mostra o ícone do seu app, não o genérico "Apps" (revisão do PR #204)."""
import pathlib
import re

TPL = pathlib.Path(__file__).resolve().parents[1] / "mooduo" / "web" / "templates"
# Mensagens fica como está (decisão do Design na revisão do PR #204): sem desenho próprio no pacote.
EXCECOES = {"mooduo_mensagens"}


def _mapa(src: str, nome: str) -> dict:
    bloco = src.split("{% set " + nome + " = {", 1)[1].split("} %}", 1)[0]
    # APP_SVG: chave -> arquivo; APP_LINHA (produção): chave -> (pictograma, cor)
    return dict(re.findall(r"'([a-z0-9_]+)':\s*\(?'([a-z0-9_-]+)'", bloco))


def test_mod_icon_so_usa_chaves_que_existem():
    ui = (TPL / "_ui.html").read_text(encoding="utf-8")
    chaves = set(_mapa(ui, "APP_SVG")) | set(_mapa(ui, "APP_LINHA"))
    mod = _mapa((TPL / "modulos.html").read_text(encoding="utf-8"), "MOD_ICON")
    assert len(mod) == 33            # produção mapeia também os módulos novos (WhatsApp, locação, etc.)
    assert mod["mooduo_ecommerce"] == "vendas"
    assert mod["mooduo_food99"] == "entregas"
    assert mod["mooduo_infinitepay"] == "financeiro"
    assert mod["mooduo_rtc_cbs"] == "fiscal"
    assert {v for v in mod.values() if v not in chaves} == set()


def test_nenhum_modulo_instalado_com_o_icone_generico():
    from fastapi.testclient import TestClient

    from mooduo.seed import ADMIN_PASSWORD
    from mooduo.web import app as W

    apps_svg = (TPL / "icones" / "apps" / "apps.svg").read_text(encoding="utf-8").strip()
    with TestClient(W.app) as c:
        c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
        r = c.get("/modulos?view=kanban")
    assert r.status_code == 200
    cartoes = re.findall(r'<article class="o-kanban-record o-module ?(?:is-soon)?".*?</article>', r.text, re.S)
    assert cartoes
    vistos, genericos = 0, []
    for m in re.finditer(r'<article class="o-kanban-record o-module ?(?P<soon>is-soon)?"(?P<corpo>.*?)</article>', r.text, re.S):
        corpo = m.group("corpo")
        nome = re.search(r'<div class="o-k-sub mono">(\S+)', corpo).group(1)
        if m.group("soon") or "o-tag\">Studio" in corpo or nome in EXCECOES:
            continue
        vistos += 1
        if apps_svg in corpo:
            genericos.append(nome)
    assert vistos >= 20
    assert genericos == []
