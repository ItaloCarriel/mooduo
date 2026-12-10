"""Tiles A Pagar e A Receber e as telas de contas (``/contas/pagar`` e ``/contas/receber``), nativas, sem módulo opcional.

Os tiles levam às telas do app de contas, que mostram só os títulos em aberto (a regra é a de ``titulos_em_aberto``, a
mesma do Financeiro). Aparecem para quem tem acesso ao Financeiro (grupo do Financeiro) e para ninguém mais; quem não
tem acesso recebe 403 nas telas. Dependem só do ``mooduo_financeiro``, que é módulo base: não há módulo para instalar."""

from __future__ import annotations

import contextlib
import importlib.util
import re
from datetime import timedelta
from decimal import Decimal as D

import pytest
from fastapi.testclient import TestClient

from mooduo import clock
from mooduo.addons.mooduo_core import segmentos as SEG
from mooduo.addons.mooduo_fatura import contas_abertas as CA
from mooduo.addons.mooduo_fatura import servico as F
from mooduo.orm import Filter
from mooduo.seed import ADMIN_PASSWORD, DEMO_PASSWORD  # senhas descartáveis dos testes (tests/conftest.py)

TILES = {"a_pagar": "/contas/pagar", "a_receber": "/contas/receber"}
TELAS = {"pagar": "/contas/pagar", "receber": "/contas/receber"}


def _web():
    import mooduo.web.app as A  # noqa: F401  (carrega o app antes, por causa da importação circular)

    return A


def _chaves_da_home(html: str) -> list[str]:
    grade = html.split('class="o-apps"', 1)[1]
    return re.findall(r'data-app="([a-z_]+)"', grade)


def _href_do_tile(html: str, chave: str) -> str | None:
    m = re.search(r'<a class="o-app[^"]*" href="([^"]+)" data-app="%s"' % chave, html)
    return m.group(1) if m else None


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
    from tests.test_entrada import _produto

    forn = env["core.parceiro"].create({"nome": f"Fornecedor {codigo}", "tipo_pessoa": "fisica", "eh_fornecedor": True})
    prod = _produto(env, codigo)
    ped = env["compra.pedido"].create({"parceiro_id": forn.id, "item_ids": [("create", {
        "produto_id": prod.id, "descricao": "Item", "quantidade": D(qtd), "preco_unitario": D(preco)})]})
    fat = F.lancar(env, F.confirmar_compra(env, ped))
    return _parcela(env, fat.id)


def _parcela(env, movimento_id):
    return list(env["fin.parcela"].search(Filter.eq("movimento_id", movimento_id), limit=10))[0]


def _ids(lista: dict) -> set[str]:
    return {linha["parcela_id"] for linha in lista["linhas"]}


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
    assert web.get(TILES["a_pagar"]).status_code == 200              # a tela existe
    assert web.get(TILES["a_receber"]).status_code == 200


def test_tiles_nao_dependem_de_modulo_opcional(web):
    assert web.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 200
    # empresa sem registro do mooduo_contas (o módulo não existe mais) e banco com o registro órfão de produção
    for mexer in (lambda s: s - {"mooduo_contas"}, lambda s: s | {"mooduo_contas"}):
        with _instalados(mexer):
            html = web.get("/").text
            for chave, href in TILES.items():
                assert _href_do_tile(html, chave) == href, chave    # tile pronto, não "Em breve"


def test_sem_o_financeiro_instalado_o_tile_nao_leva_a_tela(web):
    assert web.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 200
    with _instalados(lambda s: s - {"mooduo_financeiro"}):
        html = web.get("/").text
        for chave in TILES:
            assert _href_do_tile(html, chave) != TILES[chave], chave   # sem o módulo, vira "Em breve" como o Financeiro


def test_usuario_sem_acesso_ao_financeiro_nao_ve_os_tiles_nem_as_telas(financeiro_da_ana):
    with TestClient(_web().app) as ana:
        assert ana.post("/login", data={"login": "ana", "senha": DEMO_PASSWORD}).status_code == 200
        financeiro_da_ana(True)
        com = ana.get("/").text
        assert _href_do_tile(com, "a_pagar") == TILES["a_pagar"] and _href_do_tile(com, "a_receber") == TILES["a_receber"]
        assert ana.get(TELAS["pagar"]).status_code == 200 and ana.get(TELAS["receber"]).status_code == 200
        financeiro_da_ana(False)
        sem = ana.get("/").text
        assert 'data-app="financeiro"' not in sem
        assert 'data-app="a_pagar"' not in sem and 'data-app="a_receber"' not in sem
        for url in TELAS.values():
            assert ana.get(url).status_code == 403, url                  # sem o Financeiro, a tela não abre


# --------------------------------------------------------------------------- telas (web)
def test_telas_de_contas_carregam_com_o_em_aberto_e_aceitam_os_filtros(web):
    assert web.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 200
    for papel, url in TELAS.items():
        html = web.get(url).text
        assert ("Contas a pagar" if papel == "pagar" else "Contas a receber") in html
        if "Nenhuma conta em aberto" not in html:                  # com títulos, o link leva ao Financeiro
            assert "Abrir no Financeiro" in html and f"/financeiro/lancamentos?f=contas_{papel}" in html
        for filtro in ("?venc=vencidas", "?venc=hoje", "?venc=7dias", "?venc=xyz", "?sit=sem_baixa", "?sit=com_baixa",
                       "?parceiro=nao-existe", "?q=cliente%20da%20venda", "?q=acentua%C3%A7%C3%A3o", "?offset=abc",
                       "?offset=50"):
            assert web.get(url + filtro).status_code == 200, url + filtro


def test_filtro_padrao_e_o_em_aberto_do_lado_pedido(make_env):
    """A tela carrega só o em aberto do lado da tela: a pagar não traz a receber e vice-versa; título pago sai."""
    with make_env("A") as env:
        hoje = clock.hoje(env)
        receber = _receber(env, "CTA-R1")
        pagar = _pagar(env, "CTA-P1")
        a_receber = CA.consultar(env, "receber", hoje=hoje)
        a_pagar = CA.consultar(env, "pagar", hoje=hoje)
        assert str(receber.id) in _ids(a_receber) and str(pagar.id) not in _ids(a_receber)
        assert str(pagar.id) in _ids(a_pagar) and str(receber.id) not in _ids(a_pagar)
        assert all(linha["saldo"] > 0 for linha in a_receber["linhas"] + a_pagar["linhas"])

        mov = env["fin.movimento"].browse([receber.movimento_id])
        contra = next(ln for ln in F._linhas(env, mov) if ln.tipo_linha == "contrapartida")
        F.pagar_ou_receber(env, contra.id, F.diarios_de_pagamento(env)[0].id)      # recebe tudo
        depois = CA.consultar(env, "receber", hoje=hoje)
        assert str(receber.id) not in _ids(depois)                                  # quitado sai da lista


def test_filtros_de_vencimento_situacao_parceiro_busca_e_paginacao(make_env):
    with make_env("A") as env:
        hoje = clock.hoje(env)
        vencida = _receber(env, "CTA-V1", "100")
        hoje_ = _receber(env, "CTA-V2", "110")
        proximos = _receber(env, "CTA-V3", "120")
        a_vencer = _receber(env, "CTA-V4", "130")
        for parcela, dias in ((vencida, -3), (hoje_, 0), (proximos, 3), (a_vencer, 30)):
            env.conn.execute("UPDATE fin_parcela SET vencimento = %s WHERE id = %s", (hoje + timedelta(days=dias), parcela.id))
        env.conn.execute("UPDATE fin_parcela SET pago = %s WHERE id = %s", (D("10"), proximos.id))   # baixa parcial

        def lista(**kw):                                                      # lista inteira, salvo o que a chamada pede
            return CA.consultar(env, "receber", hoje=hoje, **{"limite": 100000, **kw})

        # o banco de teste pode ter outros títulos: as contas são sempre sobre os quatro criados aqui
        nossos = {str(x.id) for x in (vencida, hoje_, proximos, a_vencer)}
        todas = lista()
        ordem = [linha["parcela_id"] for linha in todas["linhas"] if linha["parcela_id"] in nossos]
        assert ordem == [str(x.id) for x in (vencida, hoje_, proximos, a_vencer)]    # por vencimento, o mais atrasado antes
        assert todas["total"] == len(todas["linhas"]) >= 4 and todas["em_aberto"] == todas["total"]
        assert _ids(lista(venc="vencidas")) & nossos == {str(vencida.id)}
        assert _ids(lista(venc="hoje")) & nossos == {str(hoje_.id)}
        assert _ids(lista(venc="7dias")) & nossos == {str(proximos.id)}
        assert _ids(lista(sit="com_baixa")) & nossos == {str(proximos.id)}
        assert _ids(lista(sit="sem_baixa")) & nossos == {str(vencida.id), str(hoje_.id), str(a_vencer.id)}
        assert _ids(lista(parceiro=str(vencida.parceiro_id))) == {str(vencida.id)}
        assert _ids(lista(venc="vencidas", sit="com_baixa")) & nossos == set()     # os filtros se combinam
        assert nossos <= _ids(lista(q="cliente da venda"))                        # busca sem caixa nem acento
        assert lista(q="nao-existe-xyz")["total"] == 0
        pagina = lista(offset=2, limite=2)
        assert pagina["total"] == todas["total"] and len(pagina["linhas"]) == 2
        assert [linha["parcela_id"] for linha in pagina["linhas"]] == [linha["parcela_id"] for linha in todas["linhas"][2:4]]
        assert todas["saldo"] == sum((linha["saldo"] for linha in todas["linhas"]), D("0"))   # total do em aberto inteiro


def test_faixas_de_vencimento_sao_disjuntas_e_cobrem_o_calendario():
    hoje = clock.hoje()
    assert CA.estado_do_vencimento(hoje - timedelta(days=1), hoje) == "vencida"
    assert CA.estado_do_vencimento(hoje, hoje) == "hoje"
    assert CA.estado_do_vencimento(hoje + timedelta(days=1), hoje) == "proximos"
    assert CA.estado_do_vencimento(hoje + timedelta(days=CA.JANELA_DIAS), hoje) == "proximos"
    assert CA.estado_do_vencimento(hoje + timedelta(days=CA.JANELA_DIAS + 1), hoje) == "a_vencer"
