"""Indicadores de Produtos não ampliam o recorte nem o acesso à lista."""
from __future__ import annotations

from functools import partial
from urllib.parse import parse_qsl, urlencode, urlsplit
from uuid import uuid4

from mooduo.orm import Filter
from mooduo.web.painel_modulos import CONFIGS, Recorte, _alvo, dominio, filtro_lista
from mooduo.web.painel_produtos_dados import dados


def _link(**args):
    return "/produtos?" + urlencode(args)


def _criar(env, prefixo, *, preco, ativo=True, categoria=None):
    return env["core.produto"].create({"nome": prefixo + " " + uuid4().hex,
        "sku": uuid4().hex, "preco_base":preco, "ativo":ativo, "categoria_id":categoria})


def test_painel_produtos_respeita_recorte_situacao_preco_e_empresa(make_env):
    prefixo = "Painel produtos " + uuid4().hex
    recorte = Filter.ilike("nome",prefixo)
    with make_env("B", rollback=False) as b:
        outro = _criar(b,prefixo,preco=70).id
    try:
        with make_env("A") as a:
            categoria = a["catalogo.categoria"].create({"nome":"Categoria " + uuid4().hex})
            _criar(a,prefixo,preco=25,categoria=categoria.id)
            _criar(a,prefixo,preco=0,ativo=False,categoria=categoria.id)
            _criar(a,prefixo,preco=0)
            _criar(a,"Fora da busca",preco=50)
            excluido = _criar(a,prefixo,preco=60)
            excluido.archive()

            painel = dados(a,"core.produto",recorte,_link)
            cards = painel["cards"]
            assert [c["valor"] for c in cards] == [3,2,1,2]
            assert cards[0]["valor"] == a["core.produto"].search_count(recorte)
            assert cards[1]["href"] == "/produtos?estado=ativo"
            assert cards[2]["href"] == "/produtos?estado=inativo"
            assert cards[3]["href"] == "/produtos?metrica=sem_preco"
            categorias = painel["graficos"][1]["itens"]
            assert [(i["rotulo"],i["numero"],i["href"]) for i in categorias] == [
                (categoria.display_name,2,f"/produtos?responsavel={categoria.id}"),
                ("Sem categoria",1,"/produtos?responsavel=sem"),
            ]

            filtrado = dados(a,"core.produto",Filter.and_(recorte,Filter.eq("ativo",False)),_link)
            assert [c["valor"] for c in filtrado["cards"]] == [1,0,1,1]
            assert filtrado["cards"][1]["href"] == "/produtos?estado=ativo"

            vazio = dados(a,"core.produto",Filter.eq("sku","inexistente-" + uuid4().hex),_link)
            assert [c["valor"] for c in vazio["cards"]] == [0,0,0,0]
            assert vazio["graficos"][1]["itens"] == []
    finally:
        with make_env("B",rollback=False) as b:
            b["core.produto"].browse(outro).archive()


def test_indicadores_zerados_abrem_lista_vazia_sem_ampliar_recorte(make_env):
    cfg = CONFIGS["core.produto"]
    with make_env("A") as env:
        categoria = env["catalogo.categoria"].create({"nome": "Vazia " + uuid4().hex})
        recorte = Recorte("todos", None, None, estado="inativo", responsavel=str(categoria.id))
        painel = dados(env, cfg.modelo, dominio(env, cfg, recorte), partial(_alvo, cfg, recorte))
        assert [card["valor"] for card in painel["cards"]] == [0, 0, 0, 0]
        for card in painel["cards"]:
            url = urlsplit(card["href"])
            assert url.path == "/produtos"
            params = dict(parse_qsl(url.query))
            assert params["dp_responsavel"] == str(categoria.id)
            assert env[cfg.modelo].search_count(filtro_lista(env, cfg.modelo, params)) == 0
        assert "dp_vazio=1" in painel["cards"][1]["href"]
        assert "dp_metrica=sem_preco" in painel["cards"][3]["href"]
        assert [i["href"] for i in painel["graficos"][0]["itens"]] == [
            c["href"] for c in painel["cards"][1:3]
        ]
