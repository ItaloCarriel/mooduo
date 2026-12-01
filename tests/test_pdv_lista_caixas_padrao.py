"""PDV › Caixas desta loja no padrão de lista: busca, filtros, agrupar por, etiqueta na situação e linha que abre o
cadastro do caixa (com a opção Emitir NFC-e ao finalizar a venda)."""

from __future__ import annotations



def _busca(*a):
    from mooduo.web import app as _app  # noqa: F401  (carrega os roteadores antes; evita import circular)
    from mooduo.web import pdv_web as W

    return W._busca_caixas(*a)


def _c(codigo, nome, aberta, pc=""):
    return {"id": codigo, "codigo": codigo, "nome": nome, "aberta": aberta, "computador": pc, "fundo": "0"}


CAIXAS = [_c("CX01", "Caixa 01", True, "PDV-1"), _c("CX02", "Caixa 02", False), _c("CX03", "Balcão", False, "PDV-3")]


def test_filtros_situacao_e_computador():
    assert [c["codigo"] for c in _busca(CAIXAS, "", ["abertos"], "")["caixas"]] == ["CX01"]
    assert [c["codigo"] for c in _busca(CAIXAS, "", ["fechados", "com_computador"], "")["caixas"]] == ["CX03"]
    assert len(_busca(CAIXAS, "", ["abertos", "fechados"], "")["caixas"]) == 3   # mesmo grupo = OU


def test_busca_texto_e_facetas_com_remover():
    r = _busca(CAIXAS, "balc", ["fechados"], "situacao")
    assert [c["codigo"] for c in r["caixas"]] == ["CX03"]
    kinds = [x["kind"] for x in r["facets"]]
    assert kinds == ["search", "filter", "group"]
    assert all(x["remove"].startswith("/pdv/?lista=1") for x in r["facets"])


def test_agrupar_por_situacao_e_valores_invalidos_ignorados():
    r = _busca(CAIXAS, "", ["xyz"], "situacao")
    assert r["f"] == [] and dict(r["groups"]).keys() == {"Aberto", "Fechado"}
    assert _busca(CAIXAS, "", [], "nada")["groups"] is None


def test_template_sem_editar_solto_e_com_padrao():
    import pathlib

    t = (pathlib.Path(__file__).resolve().parents[1] / "mooduo/web/templates/pdv.html").read_text(encoding="utf-8")
    assert "<details" not in t and "Editar caixa" not in t
    for trecho in ("ui.searchview(", "_vazio.html", 'data-href="/pdv/caixas/', "o-badge-ok", "o-badge-muted",
                   ">Vender</a>", "data-abrir-caixa", "_pdv_terminal.html", "o-group-header"):
        assert trecho in t, trecho


from tests.test_pdv_tela_web import web_admin  # noqa: E402,F401


def test_lista_web_com_busca_filtro_e_grupo(web_admin):  # noqa: F811
    r = web_admin.post("/pdv/caixa", data={"codigo": "LP01", "nome": "Caixa lista", "fundo": "0"}, follow_redirects=False)
    assert r.status_code == 303
    for url in ("/pdv/?lista=1", "/pdv/?lista=1&f=abertos&g=situacao", "/pdv/?lista=1&q=lista&g=computador",
                "/pdv/?lista=1&q=zzz-nada"):
        t = web_admin.get(url).text
        assert "o-searchview" in t and "Caixas desta loja" in t, url
    t = web_admin.get("/pdv/?lista=1&f=abertos&g=situacao").text
    assert "o-group-header" in t and "o-badge-ok" in t and ">Vender</a>" in t
    assert "Nenhum caixa encontrado" in web_admin.get("/pdv/?lista=1&q=zzz-nada").text
