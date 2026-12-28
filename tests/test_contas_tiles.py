"""Tiles A Pagar e A Receber e as telas de contas (``/contas/pagar`` e ``/contas/receber``), nativas, sem módulo opcional.

As telas mostram as linhas do diário (Itens de diário) do Financeiro: a mesma lista, o mesmo kanban, os mesmos filtros e
a mesma busca, com o filtro "Contas a pagar" (ou "Contas a receber") já aplicado. Os tiles aparecem para quem tem acesso
ao Financeiro (grupo do Financeiro) e para ninguém mais; quem não tem acesso recebe 403 nas telas. Dependem só do
``mooduo_financeiro``, que é módulo base: não há módulo para instalar."""

from __future__ import annotations

import contextlib
import importlib.util
import re
from decimal import Decimal as D

import pytest
from fastapi.testclient import TestClient

from mooduo import views as V
from mooduo.addons.mooduo_core import segmentos as SEG
from mooduo.seed import ADMIN_PASSWORD, DEMO_PASSWORD  # senhas descartáveis dos testes (tests/conftest.py)


def _ativo(rotulo, html):
    """Botão da visão marcado: com o painel no seletor (três modos, PRs #302/#323) o ativo usa aria-current="page";
    sem o painel, aria-pressed="true" (produção)."""
    return any(f'aria-label="Ver como {rotulo}" {a}' in html for a in ('aria-pressed="true"', 'aria-current="page"'))


TILES = {"a_pagar": "/contas/pagar", "a_receber": "/contas/receber"}
TELAS = {"pagar": "/contas/pagar", "receber": "/contas/receber"}
FILTRO = {"pagar": "contas_pagar", "receber": "contas_receber"}
TITULO = {"pagar": "Contas a pagar", "receber": "Contas a receber"}
RE_LINHA_LISTA = re.compile(r'<tr data-href="/financeiro/lancamentos/([0-9a-f-]{36})"')
RE_LINHA_KANBAN = re.compile(r'<a class="o-kanban-record[^"]*" href="/financeiro/lancamentos/([0-9a-f-]{36})"')


def _web():
    import mooduo.web.app as A  # noqa: F401  (carrega o app antes, por causa da importação circular)

    return A


def _chaves_da_home(html: str) -> list[str]:
    grade = html.split('class="o-apps"', 1)[1]
    return re.findall(r'data-app="([a-z_]+)"', grade)


def _href_do_tile(html: str, chave: str) -> str | None:
    m = re.search(r'<a class="o-app[^"]*" href="([^"]+)" data-app="%s"' % chave, html)
    return m.group(1) if m else None


def _ids_lista(html: str) -> list[str]:
    return RE_LINHA_LISTA.findall(html)


def _ids_kanban(html: str) -> list[str]:
    return RE_LINHA_KANBAN.findall(html)


@pytest.fixture(scope="module")
def web():
    from mooduo.web.app import app

    with TestClient(app) as cli:
        yield cli


@pytest.fixture()
def financeiro_da_ana():
    """Põe a Ana num grupo de Financeiro (o primeiro que existir) e tira dos demais; devolve os grupos no fim."""
    from mooduo import db

    with db.init_pool().connection() as conn:
        uid = conn.execute("SELECT id FROM core_user WHERE login='ana'").fetchone()[0]
        antes = [r[0] for r in conn.execute("""SELECT grupo_id FROM acesso_usuario_grupo WHERE user_id = %s
                                              AND grupo_id IN (SELECT id FROM acesso_grupo WHERE categoria = 'financeiro')""", (uid,))]
        grupo = conn.execute("SELECT id FROM acesso_grupo WHERE categoria = 'financeiro' AND ativo ORDER BY nome LIMIT 1").fetchone()
    if grupo is None:
        pytest.skip("sem grupo de acesso do Financeiro no banco de teste")

    def trocar(com_grupo: bool):
        with db.init_pool().connection() as conn:
            with conn.transaction():
                conn.execute("""DELETE FROM acesso_usuario_grupo WHERE user_id = %s
                                AND grupo_id IN (SELECT id FROM acesso_grupo WHERE categoria = 'financeiro')""", (uid,))
                if com_grupo:
                    conn.execute("INSERT INTO acesso_usuario_grupo (user_id, grupo_id) VALUES (%s, %s)", (uid, grupo[0]))

    trocar(True)
    yield trocar
    with db.init_pool().connection() as conn:
        with conn.transaction():
            conn.execute("""DELETE FROM acesso_usuario_grupo WHERE user_id = %s
                            AND grupo_id IN (SELECT id FROM acesso_grupo WHERE categoria = 'financeiro')""", (uid,))
            for gid in antes:
                conn.execute("INSERT INTO acesso_usuario_grupo (user_id, grupo_id) VALUES (%s, %s)", (uid, gid))


@contextlib.contextmanager
def _instalados(alterar):
    """Troca o conjunto de módulos instalados que a home enxerga (sem tocar no banco)."""
    A = _web()
    real = A.installed_modules
    A.installed_modules = lambda conn: alterar(real(conn))
    try:
        yield
    finally:
        A.installed_modules = real


# --------------------------------------------------------------------------- dados de teste (transação desfeita)
def _receber(env, codigo, preco="150"):
    """Fatura de venda lançada: uma parcela a receber do cliente (criado na hora)."""
    from tests.test_fatura import _fatura_a_receber

    fat, _contra = _fatura_a_receber(env, codigo, preco)
    return _parcela(env, fat.id)


def _pagar(env, codigo, qtd="2", preco="5"):
    """Compra confirmada e lançada: uma parcela a pagar ao fornecedor."""
    from mooduo.addons.mooduo_fatura import servico as F
    from tests.test_entrada import _produto

    forn = env["core.parceiro"].create({"nome": f"Fornecedor {codigo}", "tipo_pessoa": "fisica", "eh_fornecedor": True})
    prod = _produto(env, codigo)
    ped = env["compra.pedido"].create({"parceiro_id": forn.id, "item_ids": [("create", {
        "produto_id": prod.id, "descricao": "Item", "quantidade": D(qtd), "preco_unitario": D(preco)})]})
    fat = F.lancar(env, F.confirmar_compra(env, ped))
    return _parcela(env, fat.id)


def _parcela(env, movimento_id):
    from mooduo.orm import Filter

    return list(env["fin.parcela"].search(Filter.eq("movimento_id", movimento_id), limit=10))[0]


def _contrapartida(env, parcela):
    """A linha do diário (contrapartida) ligada ao título: é ela que a lista de contas mostra."""
    from mooduo.addons.mooduo_fatura import servico as F

    mov = env["fin.movimento"].browse([parcela.movimento_id])
    return next(ln for ln in F._linhas(env, mov) if ln.tipo_linha == "contrapartida")


def _linhas_da_lista(env, filtro: str) -> set[str]:
    """Ids que a lista de itens de diário devolve para o filtro, pela mesma função que as telas de contas usam
    (``records._dominio_da_lista``, chamada por ``list_page``)."""
    from starlette.requests import Request

    from mooduo.web import records as R

    pedido = Request({"type": "http", "method": "GET", "path": "/contas/pagar", "headers": [],
                      "query_string": f"f={filtro}".encode()})
    cfg = R.cfg_do_ramo(env, R.config_for("fin.movimento_linha"), "fin.movimento_linha")
    dom, _spec = R._dominio_da_lista(pedido, env, {"companies": []}, "fin.movimento_linha", cfg,
                                     R.registry.get("fin.movimento_linha"), "", [filtro], None)
    return {str(x.id) for x in env["fin.movimento_linha"].search(dom, limit=5000)}


# --------------------------------------------------------------------------- tiles e acesso
def test_tiles_sao_nativos_e_dependem_so_do_financeiro():
    A = _web()
    assert "mooduo_contas" not in SEG.OPCIONAIS and SEG.validar_mapa() == []
    assert importlib.util.find_spec("mooduo.addons.mooduo_contas") is None      # o módulo foi removido
    assert "mooduo_financeiro" in SEG.BASE                                       # base: instalado em toda empresa
    for chave, href in TILES.items():
        app = next(a for a in A.APPS if a["key"] == chave)
        assert app["module"] == "mooduo_financeiro" and app["href"] == href
        assert app["acesso_de"] == "financeiro"
        assert app["prefixes"] == (href,)                    # o item ativo é a própria tela, não a do Financeiro
        assert "exige" not in app and "so_a_mao" not in app
    chaves = [a["key"] for a in A.APPS]
    assert chaves.index("a_pagar") == chaves.index("financeiro") + 1
    assert chaves.index("a_receber") == chaves.index("a_pagar") + 1


def test_tiles_aparecem_com_o_financeiro_e_levam_as_telas_de_contas(web):
    assert web.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 200
    html = web.get("/").text
    for chave, href in TILES.items():
        assert _href_do_tile(html, chave) == href, chave
    assert '<span class="o-caption">A Pagar</span>' in html and '<span class="o-caption">A Receber</span>' in html
    chaves = _chaves_da_home(html)
    i = chaves.index("financeiro")
    assert chaves[i + 1:i + 3] == ["a_pagar", "a_receber"]          # logo depois do Financeiro
    assert web.get(TILES["a_pagar"], follow_redirects=True).status_code == 200   # a tela existe
    assert web.get(TILES["a_receber"], follow_redirects=True).status_code == 200


def test_tiles_nao_dependem_de_modulo_opcional(web):
    assert web.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 200
    # empresa sem registro do mooduo_contas (o módulo não existe mais) e banco com o registro órfão de produção
    for mexer in (lambda s: s - {"mooduo_contas"}, lambda s: s | {"mooduo_contas"}):
        with _instalados(mexer):
            html = web.get("/").text
            for chave, href in TILES.items():
                assert _href_do_tile(html, chave) == href, chave    # tile pronto, não "Em breve"


def test_sem_o_financeiro_instalado_o_tile_nao_aparece(web):
    assert web.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 200
    with _instalados(lambda s: s - {"mooduo_financeiro"}):
        html = web.get("/").text
        for chave in TILES:
            assert _href_do_tile(html, chave) is None, chave
        assert '<span class="o-soon">' not in html.split('class="o-apps"', 1)[1]


def test_usuario_sem_acesso_ao_financeiro_nao_ve_os_tiles_nem_as_telas(financeiro_da_ana):
    with TestClient(_web().app) as ana:
        assert ana.post("/login", data={"login": "ana", "senha": DEMO_PASSWORD}).status_code == 200
        financeiro_da_ana(True)
        com = ana.get("/").text
        assert _href_do_tile(com, "a_pagar") == TILES["a_pagar"] and _href_do_tile(com, "a_receber") == TILES["a_receber"]
        for papel, url in TELAS.items():
            assert ana.get(f"{url}?f={FILTRO[papel]}&pd=1").status_code == 200
            assert ana.get(f"{url}?f={FILTRO[papel]}&pd=1&view=kanban").status_code == 200    # lista e kanban
        financeiro_da_ana(False)
        sem = ana.get("/").text
        assert 'data-app="financeiro"' not in sem
        assert 'data-app="a_pagar"' not in sem and 'data-app="a_receber"' not in sem
        for papel, url in TELAS.items():
            for alvo in (url, f"{url}?f={FILTRO[papel]}&pd=1", f"{url}?f={FILTRO[papel]}&pd=1&view=kanban"):
                assert ana.get(alvo).status_code == 403, alvo         # sem o Financeiro, nem o redirecionamento abre


# --------------------------------------------------------------------------- telas (web)
def test_abrir_a_tela_sem_filtro_leva_ao_filtro_padrao(web):
    assert web.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 200
    for papel, url in TELAS.items():
        r = web.get(url, follow_redirects=False)
        assert r.status_code == 303, url
        assert r.headers["location"] == f"{url}?f={FILTRO[papel]}&pd=1", r.headers["location"]


def test_lista_e_kanban_carregam_com_o_filtro_padrao_e_a_propria_rota(web):
    assert web.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 200
    for papel, url in TELAS.items():
        lista = web.get(f"{url}?f={FILTRO[papel]}&pd=1&view=list")
        assert lista.status_code == 200
        assert TITULO[papel] in lista.text
        assert f'action="{url}"' in lista.text                   # a busca volta para a própria tela, não para o Financeiro
        assert _ativo("lista", lista.text)
        kanban = web.get(f"{url}?f={FILTRO[papel]}&pd=1&view=kanban")
        assert kanban.status_code == 200
        assert _ativo("kanban", kanban.text)   # a troca marca o kanban
        assert f'action="{url}"' in kanban.text
        assert "<tr data-href=" not in kanban.text                # kanban: cartões, não tabela


def test_ids_da_tela_batem_com_a_consulta_do_financeiro(web):
    """A tela de contas e o Financeiro com o mesmo filtro mostram as mesmas linhas, na lista e no kanban."""
    assert web.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 200
    ids_por_papel = {}
    for papel, url in TELAS.items():
        filtro = f"f={FILTRO[papel]}&pd=1"
        lista = web.get(f"{url}?{filtro}&view=list")
        fin_lista = web.get(f"/financeiro/lancamentos?{filtro}&view=list")
        assert fin_lista.status_code == 200
        ids = _ids_lista(lista.text)
        assert ids == _ids_lista(fin_lista.text), papel          # mesma consulta, mesma ordem e mesma página
        kanban = _ids_kanban(web.get(f"{url}?{filtro}&view=kanban").text)
        assert set(kanban) == set(ids), papel                    # kanban agrupado: as mesmas linhas, outra ordem
        ids_por_papel[papel] = set(ids)
    assert ids_por_papel["pagar"].isdisjoint(ids_por_papel["receber"])   # uma linha é a pagar ou a receber, nunca as duas


def test_filtro_contas_separa_a_pagar_da_receber_e_segue_a_regra_do_financeiro(make_env):
    """Os filtros "Contas a pagar" e "Contas a receber" da lista de itens de diário (a lista que as telas usam) trazem só
    a contrapartida do título em aberto do lado pedido; o que é quitado sai. Títulos criados na transação."""
    from mooduo.addons.mooduo_fatura import servico as F

    with make_env("A") as env:
        receber = _receber(env, "CTA-R1")
        pagar = _pagar(env, "CTA-P1")
        c_receber = str(_contrapartida(env, receber).id)
        c_pagar = str(_contrapartida(env, pagar).id)

        a_pagar = _linhas_da_lista(env, "contas_pagar")
        a_receber = _linhas_da_lista(env, "contas_receber")
        assert c_pagar in a_pagar and c_receber not in a_pagar
        assert c_receber in a_receber and c_pagar not in a_receber
        assert a_pagar == set(F.linhas_em_aberto(env, "pagar"))       # mesma regra do Financeiro, linha a linha
        assert a_receber == set(F.linhas_em_aberto(env, "receber"))

        contra = _contrapartida(env, receber)
        F.pagar_ou_receber(env, contra.id, F.diarios_de_pagamento(env)[0].id)   # recebe tudo
        assert c_receber not in _linhas_da_lista(env, "contas_receber")        # quitado sai da lista


def test_busca_paginacao_e_troca_para_kanban(web):
    assert web.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 200
    from mooduo.web.app import PAGE_SIZE

    for papel, url in TELAS.items():
        base = f"{url}?f={FILTRO[papel]}&pd=1"
        pagina1 = _ids_lista(web.get(f"{base}&view=list").text)
        # busca sem resultado esvazia a lista e a tela continua no filtro
        vazia = web.get(f"{base}&view=list&q=nao-existe-xyz-000")
        assert vazia.status_code == 200 and _ids_lista(vazia.text) == [], papel
        assert f"f={FILTRO[papel]}" in vazia.text                # a busca mantém o filtro de contas
        # busca com acento e caixa diferentes não quebra
        assert web.get(f"{base}&view=list&q=Acentua%C3%A7%C3%A3o").status_code == 200
        # paginação: a segunda página não repete a primeira
        pagina2 = web.get(f"{base}&view=list&offset={PAGE_SIZE}")
        assert pagina2.status_code == 200
        assert set(_ids_lista(pagina2.text)).isdisjoint(pagina1), papel
        assert web.get(f"{base}&view=list&offset=abc").status_code == 200
        # troca para kanban mantém o filtro, a busca e a página
        troca = web.get(f"{base}&view=kanban&q=nao-existe-xyz-000")
        assert troca.status_code == 200 and _ids_kanban(troca.text) == []
        assert f"f={FILTRO[papel]}" in troca.text


def test_kanban_e_lista_usam_os_mesmos_campos(conn):
    """O kanban de itens de diário mostra os mesmos campos da lista (Documento, Conta, Parceiro, Descrição, Vencimento, Débito,
    Crédito e Saldo)."""
    lista, _p, _e = V.resolve(conn, "fin.movimento_linha", "list")
    kanban, _p2, _e2 = V.resolve(conn, "fin.movimento_linha", "kanban")
    campos_lista = {f.get("name") for f in lista.iter("field")}
    campos_kanban = {f.get("name") for f in kanban.iter("field")}
    assert campos_kanban == campos_lista == {"movimento_id", "conta_id", "parceiro_id", "nome", "vencimento",
                                             "debito", "credito", "saldo"}


def test_financeiro_itens_de_diario_tem_o_kanban_da_tela_de_contas(web):
    assert web.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 200
    assert web.get("/financeiro/lancamentos?view=kanban").status_code == 200
    assert web.get("/financeiro/lancamentos?view=list").status_code == 200
