"""App Entregas (mooduo_entregas, Fase 1): painel, lista com filtros, registro por item, grupos Usuário/Administrador,
menus de Vendas e Compras e a lista de Notas em conferência (a da Entrada, sem regra duplicada).

O carrinho é o de mooduo_fatura (ped.carrinho); os dados daqui são gravados de verdade (o TestClient usa outra conexão)
e apagados no fim."""

from __future__ import annotations

import contextlib
import datetime as dt
import re
import uuid
from decimal import Decimal as D

import pytest
from fastapi.testclient import TestClient

from mooduo.addons.mooduo_core import segmentos as SEG
from mooduo.addons.mooduo_entregas import acesso as AC
from mooduo.addons.mooduo_entregas import painel as PN
from mooduo.orm import Filter
from mooduo.seed import ADMIN_PASSWORD, DEMO_PASSWORD  # senhas descartáveis dos testes (tests/conftest.py)

MODULO = "mooduo_entregas"


def _web():
    import mooduo.web.app as A  # noqa: F401  (carrega o app antes, por causa da importação circular)

    return A


def _nav(html: str) -> str:
    return re.search(r'<nav class="o-menu-sections".*?</nav>', html, re.S).group(0)


def _empresa_de(login: str):
    from mooduo import db

    with db.init_pool().connection() as conn:
        return conn.execute("SELECT company_id FROM core_user WHERE login = %s", (login,)).fetchone()[0]


@contextlib.contextmanager
def _app_na_empresa(ligado: bool):
    """Liga ou desliga o app Entregas em todas as empresas (core_company_module) e desfaz no fim."""
    from mooduo import db

    with db.init_pool().connection() as conn:
        antes = conn.execute("SELECT company_id, ativo, origem FROM core_company_module WHERE module = %s", (MODULO,)).fetchall()
        with conn.transaction():
            for (cid,) in conn.execute("SELECT id FROM core_company").fetchall():
                conn.execute("""INSERT INTO core_company_module (company_id, module, ativo, origem) VALUES (%s,%s,%s,'manual')
                                ON CONFLICT (company_id, module) DO UPDATE SET ativo = EXCLUDED.ativo""", (cid, MODULO, ligado))
    SEG.limpar_cache()
    try:
        yield
    finally:
        with db.init_pool().connection() as conn:
            with conn.transaction():
                conn.execute("DELETE FROM core_company_module WHERE module = %s", (MODULO,))
                for cid, ativo, origem in antes:
                    conn.execute("INSERT INTO core_company_module (company_id, module, ativo, origem) VALUES (%s,%s,%s,%s)",
                                 (cid, MODULO, ativo, origem))
        SEG.limpar_cache()


@pytest.fixture()
def app_ligado():
    with _app_na_empresa(True):
        yield


@pytest.fixture()
def carrinhos():
    """Cria carrinhos na empresa do admin e na da Ana; devolve ``criar(login, nome, ...)`` e apaga tudo no fim."""
    from mooduo import db

    feitos, parceiros = [], []

    def criar(login: str, nome: str, *, tipo="entrega", previsao=None, transportadora=None, qtd="4", feita="0"):
        cid = _empresa_de(login)
        with db.pooled_env(user_id=None, company_id=cid, company_ids=[cid]) as env:
            transp = None
            if transportadora:
                transp = env["core.parceiro"].create({"nome": transportadora})
                parceiros.append(transp.id)
            car = env["ped.carrinho"].create({"nome": nome, "tipo": tipo, "data": dt.date.today(), "frete_modalidade": "0",
                                              "frete_previsao": previsao, "transportadora_id": transp.id if transp else None})
            item = env["ped.carrinho_item"].create({"carrinho_id": car.id, "descricao": f"Item de {nome}",
                                                    "quantidade": D(qtd), "quantidade_feita": D(feita)})
            env["ped.carrinho"].browse([car.id]).write({})          # recalcula a situação (pendente/parcial/concluído)
        feitos.append(car.id)
        return car.id, item.id

    yield criar
    with db.init_pool().connection() as conn:
        with conn.transaction():
            _todas_as_empresas(conn)
            conn.execute("DELETE FROM ped_carrinho_item WHERE carrinho_id = ANY(%s::uuid[])", (feitos,))
            conn.execute("DELETE FROM ped_carrinho WHERE id = ANY(%s::uuid[])", (feitos,))
            conn.execute("DELETE FROM core_parceiro WHERE id = ANY(%s::uuid[])", (parceiros,))


@pytest.fixture()
def grupo_da_ana():
    """Põe a Ana só no grupo pedido de Entregas (ou em nenhum) e devolve os grupos originais no fim."""
    from mooduo import db

    with db.init_pool().connection() as conn:
        uid = conn.execute("SELECT id FROM core_user WHERE login='ana'").fetchone()[0]
        antes = [r[0] for r in conn.execute("SELECT grupo_id FROM acesso_usuario_grupo WHERE user_id=%s", (uid,))]

    def trocar(nome: str | None):
        with db.init_pool().connection() as conn:
            with conn.transaction():
                conn.execute("""DELETE FROM acesso_usuario_grupo WHERE user_id = %s
                                AND grupo_id IN (SELECT id FROM acesso_grupo WHERE categoria = 'entregas')""", (uid,))
                if nome:
                    g = conn.execute("SELECT id FROM acesso_grupo WHERE categoria='entregas' AND nome=%s", (nome,)).fetchone()
                    assert g, nome
                    conn.execute("INSERT INTO acesso_usuario_grupo (grupo_id, user_id) VALUES (%s,%s)", (g[0], uid))

    yield trocar
    with db.init_pool().connection() as conn:
        with conn.transaction():
            conn.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=%s", (uid,))
            for g in antes:
                conn.execute("INSERT INTO acesso_usuario_grupo (grupo_id, user_id) VALUES (%s,%s)", (g, uid))


def _entrar(login: str) -> TestClient:
    c = TestClient(_web().app)
    c.__enter__()
    senha = ADMIN_PASSWORD if login == "admin" else DEMO_PASSWORD
    assert c.post("/login", data={"login": login, "senha": senha}).status_code == 200
    return c


def _estado(cid_car) -> str:
    from mooduo import db

    with db.init_pool().connection() as conn:
        with conn.transaction():
            _todas_as_empresas(conn)
            return conn.execute("SELECT estado FROM ped_carrinho WHERE id = %s", (cid_car,)).fetchone()[0]


def _todas_as_empresas(conn) -> None:
    """Isolamento por empresa (RLS): a conexão crua do teste enxerga as empresas de todos (só nesta transação)."""
    ids = [str(r[0]) for r in conn.execute("SELECT id FROM core_company").fetchall()]
    conn.execute("SELECT set_config('mooduo.allowed_company_ids', %s, true)", ("{" + ",".join(ids) + "}",))


# ----------------------------------------------------------------------------- módulo, app e grupos
def test_modulo_opcional_com_app_e_rotas():
    A = _web()
    assert MODULO in SEG.OPCIONAIS and SEG.validar_mapa() == []
    app = next(a for a in A.APPS if a["key"] == "entregas")
    assert app["module"] == MODULO and app["href"] == "/entregas"
    # menus de produção: listas do próprio app (/entregas?f=...) e um grupo Configuração
    assert [m[0] for m in app["menus"]] == ["Todos", "Envios", "Recebimentos", "Notas em conferência", "Configuração"]
    assert dict(app["menus"])["Configuração"] == [("Métodos de entrega", "/entregas/metodos"),
                                                  ("Simular frete", "/entregas/simular"),
                                                  ("Minha conta", "/entregas/minha-conta")]
    assert "/carrinhos" not in app["prefixes"]            # sem o app, a lista continua de Vendas (guarda e menu)
    assert A.ROTAS_SOB_DEMANDA[MODULO] == ["entregas_web"]
    assert A.current_app("/carrinhos/1")["key"] == "vendas"


def test_grupos_usuario_e_administrador_nascem_pelo_acesso_padrao(conn):
    from mooduo.addons.mooduo_settings import acesso_padrao as AP

    with conn.transaction(force_rollback=True):
        conn.execute("DELETE FROM acesso_grupo WHERE categoria = 'entregas'")
        AP.garantir(conn, [("entregas", "Entregas")])
        grupos = dict(conn.execute("SELECT nome, id FROM acesso_grupo WHERE categoria = 'entregas'").fetchall())
        assert set(grupos) == {"Usuário", "Administrador"}
        # quem já usa o sistema entra no Usuário (ninguém perde acesso); o Administrador inclui o Usuário
        sem = conn.execute("""SELECT count(*) FROM core_user u WHERE u.ativo AND NOT u.is_admin AND NOT EXISTS (
                                SELECT 1 FROM acesso_usuario_grupo ug WHERE ug.user_id = u.id AND ug.grupo_id = %s)""",
                           (grupos["Usuário"],)).fetchone()[0]
        assert sem == 0
        assert conn.execute("SELECT 1 FROM acesso_grupo_implica WHERE grupo_id=%s AND implica_id=%s",
                            (grupos["Administrador"], grupos["Usuário"])).fetchone()


def test_sem_o_app_ligado_nada_e_restringido(make_env):
    with _app_na_empresa(False), make_env("A") as env:
        assert not AC.ligado_no_env(env)
        AC.conferir(env, "cancelar")                     # sem o app, cancelar segue a regra de Vendas e Compras


def test_resumo_do_painel(make_env):
    with make_env("A") as env:
        antes = PN.resumo(env)
        ontem, amanha = dt.date.today() - dt.timedelta(days=1), dt.date.today() + dt.timedelta(days=1)
        for nome, tipo, prev, feita in (("E1", "entrega", ontem, "0"), ("E2", "entrega", amanha, "1"),
                                        ("E3", "entrega", ontem, "4"), ("R1", "recebimento", None, "0")):
            car = env["ped.carrinho"].create({"nome": nome, "tipo": tipo, "frete_previsao": prev})
            env["ped.carrinho_item"].create({"carrinho_id": car.id, "quantidade": D("4"), "quantidade_feita": D(feita)})
            env["ped.carrinho"].browse([car.id]).write({})
        depois = PN.resumo(env)
    assert depois["a_entregar"] - antes["a_entregar"] == 2            # E3 já está concluído
    assert depois["a_receber"] - antes["a_receber"] == 1
    assert depois["atrasados"] - antes["atrasados"] == 1              # só E1: previsão vencida e em aberto


# ----------------------------------------------------------------------------- lista, painel e menus
def test_lista_filtra_em_aberto_atrasados_e_transportadora(app_ligado, carrinhos):
    ontem, amanha = dt.date.today() - dt.timedelta(days=1), dt.date.today() + dt.timedelta(days=1)
    sufixo = uuid.uuid4().hex[:6].upper()
    atrasado, futuro, feito = f"ATR-{sufixo}", f"FUT-{sufixo}", f"OK-{sufixo}"
    carrinhos("admin", atrasado, previsao=ontem, transportadora=f"Transp Rápida {sufixo}")
    carrinhos("admin", futuro, previsao=amanha)
    carrinhos("admin", feito, previsao=ontem, feita="4")
    c = _entrar("admin")
    try:
        t = c.get("/carrinhos?f=atrasados").text
        assert atrasado in t and futuro not in t and feito not in t
        t = c.get("/carrinhos?f=pendente").text
        assert atrasado in t and futuro in t and feito not in t
        t = c.get("/carrinhos?g=transportadora_id").text
        assert f"Transp Rápida {sufixo}" in t
        painel = c.get("/entregas?view=painel&pd=1")          # /entregas abre a lista; o painel é a visão "painel"
        assert painel.status_code == 200
        assert "Em atraso" in painel.text and "Em aberto com previsão já vencida" in painel.text
    finally:
        c.__exit__(None, None, None)


def test_com_o_app_vendas_e_compras_perdem_entregas_e_a_lista_abre_no_app(app_ligado):
    c = _entrar("admin")
    try:
        nav = _nav(c.get("/vendas").text)
        assert "/carrinhos" not in nav and "Pedidos de venda" in nav
        nav = _nav(c.get("/compras").text)
        assert "/carrinhos" not in nav and "Pedidos de compra" in nav
        r = c.get("/carrinhos?f=entrega")
        assert re.search(r'class="o-menu-brand"[^>]*>Entregas<', r.text)
        nav = _nav(r.text)
        for href in ('href="/entregas"', 'href="/entregas?f=entrega"', 'href="/entregas?f=recebimento"'):
            assert href in nav, href
    finally:
        c.__exit__(None, None, None)


def test_sem_o_app_na_empresa_vendas_mantem_entregas_e_o_painel_some():
    with _app_na_empresa(False):
        c = _entrar("admin")
        try:
            assert 'href="/carrinhos?f=entrega&amp;app=vendas"' in _nav(c.get("/vendas").text)
            r = c.get("/carrinhos?f=entrega")
            assert r.status_code == 200 and re.search(r'class="o-menu-brand"[^>]*>Vendas<', r.text)
            assert c.get("/entregas", follow_redirects=False).status_code == 404
            assert 'data-app="entregas"' not in c.get("/").text
        finally:
            c.__exit__(None, None, None)


def test_usuario_sem_acesso_ao_app_nao_ve_o_menu(app_ligado, grupo_da_ana):
    grupo_da_ana(None)
    c = _entrar("ana")
    try:
        assert 'data-app="entregas"' not in c.get("/").text
        assert c.get("/entregas", follow_redirects=False).status_code == 404     # nem pelo endereço
        assert "/carrinhos?f=entrega" not in _nav(c.get("/vendas").text)
    finally:
        c.__exit__(None, None, None)
    grupo_da_ana("Usuário")
    c = _entrar("ana")
    try:
        assert 'data-app="entregas"' in c.get("/").text
    finally:
        c.__exit__(None, None, None)


def test_notas_em_conferencia_usa_a_lista_da_entrada(app_ligado):
    A = _web()
    c = _entrar("admin")
    try:
        nav = _nav(c.get("/entregas").text)
        assert 'href="/entrada/conferencias/lista?f=est_aberta&amp;app=entregas"' in nav
        r = c.get("/entrada/conferencias/lista?f=est_aberta&app=entregas")
        assert r.status_code == 200 and re.search(r'class="o-menu-brand"[^>]*>Entregas<', r.text)
        assert 'href="/dfe?aba=nfe"' in r.text                 # atalho para as Notas recebidas (Dar entrada)
    finally:
        c.__exit__(None, None, None)
    # sem regra duplicada: o app não tem rota própria de conferência
    assert not [r.path for r in A.app.routes if getattr(r, "path", "").startswith("/entregas") and "confer" in r.path]


# ----------------------------------------------------------------------------- registrar, cancelar e reabrir
def test_usuario_registra_por_item_e_nao_cancela(app_ligado, carrinhos, grupo_da_ana):
    grupo_da_ana("Usuário")
    car, item = carrinhos("ana", f"USR-{uuid.uuid4().hex[:6]}")
    c = _entrar("ana")
    try:
        ficha = c.get(f"/carrinhos/{car}").text
        assert f'href="/entregas/carrinhos/{car}/registrar"' in ficha and "data-entregas-modal" in ficha
        assert f'action="/carrinhos/{car}/cancelar"' not in ficha
        modal = c.get(f"/entregas/carrinhos/{car}/registrar?modal=1")
        assert modal.status_code == 200 and f'name="q_{item}"' in modal.text
        r = c.post(f"/entregas/carrinhos/{car}/registrar?modal=1", data={f"q_{item}": "1,5"})
        assert r.status_code == 200 and r.json() == {"ok": True}
        assert _estado(car) == "parcial"
        r = c.post(f"/entregas/carrinhos/{car}/registrar?modal=1", data={f"q_{item}": "10"})
        assert r.status_code == 422 and "passa do que o pedido tem" in r.text
        r = c.post(f"/entregas/carrinhos/{car}/registrar?modal=1", data={f"q_{item}": "-5"})
        assert r.status_code == 422 and "maior que zero" in r.text
        r = c.post(f"/entregas/carrinhos/{car}/registrar?modal=1", data={f"q_{uuid.uuid4()}": "1"})
        assert r.status_code == 422 and "não é deste carrinho" in r.text
        c.post(f"/carrinhos/{car}/cancelar")
        assert _estado(car) == "parcial"                       # o Usuário não cancela
        c.post(f"/carrinhos/{car}/concluir")
        assert _estado(car) == "concluido"                     # o Usuário conclui
    finally:
        c.__exit__(None, None, None)


def test_administrador_cancela_e_reabre(app_ligado, carrinhos, grupo_da_ana):
    grupo_da_ana("Administrador")
    car, _item = carrinhos("ana", f"ADM-{uuid.uuid4().hex[:6]}")
    c = _entrar("ana")
    try:
        assert f'action="/carrinhos/{car}/cancelar"' in c.get(f"/carrinhos/{car}").text
        c.post(f"/carrinhos/{car}/cancelar")
        assert _estado(car) == "cancelado"
        assert f'action="/carrinhos/{car}/reabrir"' in c.get(f"/carrinhos/{car}").text
        c.post(f"/carrinhos/{car}/reabrir")
        assert _estado(car) == "pendente"
    finally:
        c.__exit__(None, None, None)


def test_usuario_nao_reabre_o_cancelado(app_ligado, carrinhos, grupo_da_ana):
    grupo_da_ana("Usuário")
    car, _item = carrinhos("ana", f"REA-{uuid.uuid4().hex[:6]}")
    from mooduo import db

    with db.init_pool().connection() as conn:
        with conn.transaction():
            _todas_as_empresas(conn)
            conn.execute("UPDATE ped_carrinho SET estado = 'cancelado' WHERE id = %s", (car,))
    c = _entrar("ana")
    try:
        assert f'action="/carrinhos/{car}/reabrir"' not in c.get(f"/carrinhos/{car}").text
        c.post(f"/carrinhos/{car}/reabrir")
        assert _estado(car) == "cancelado"
    finally:
        c.__exit__(None, None, None)


def test_carrinho_nao_move_estoque(make_env):
    """Registrar no carrinho só muda o controle: nenhum movimento de estoque nasce dele (a fatura continua baixando)."""
    from mooduo.addons.mooduo_fatura import servico as F

    with make_env("A") as env:
        if "estoque.movimento" not in env:
            pytest.skip("sem o módulo de estoque")
        antes = env["estoque.movimento"].search_count(Filter.TRUE)
        car = env["ped.carrinho"].create({"nome": "EST-1", "tipo": "entrega"})
        it = env["ped.carrinho_item"].create({"carrinho_id": car.id, "quantidade": D("2")})
        F.registrar_no_carrinho(env, car, {it.id: D("2")})
        assert env["ped.carrinho"].browse([car.id]).estado == "concluido"
        assert env["estoque.movimento"].search_count(Filter.TRUE) == antes


def test_quantidade_em_pt_br():
    from mooduo.web.entregas_web import _numero

    from mooduo.addons.mooduo_fatura.servico import FaturaErro

    assert _numero("1,5") == D("1.5") and _numero("1.5") == D("1.5") and _numero("1000") == D("1000")
    assert _numero("1.000,25") == D("1000.25") and _numero(" ") is None
    assert _numero(",5") == D("0.5") and _numero("-1.000,5") == D("-1000.5")
    for ruim in ("1.2,5", "1.2.3,4", "1,2,3", "1.00,5", "1.500", "nan", "Infinity", "1e3", "abc"):
        with pytest.raises(FaturaErro):
            _numero(ruim)


def _como(login: str):
    from mooduo import db

    with db.init_pool().connection() as conn:
        uid, cid = conn.execute("SELECT id, company_id FROM core_user WHERE login = %s", (login,)).fetchone()
    return db.pooled_env(user_id=uid, company_id=cid, company_ids=[cid])


def test_formulario_do_carrinho_tambem_exige_o_app(app_ligado, carrinhos, grupo_da_ana):
    """O entregue/recebido editado direto no formulário passa pela mesma regra: sem o app não registra; o Usuário
    registra mas não desfaz (diminuir é do Administrador)."""
    from mooduo.addons.mooduo_entregas import models as _m  # noqa: F401  (regra de gravação do módulo)
    from mooduo.addons.mooduo_fatura.servico import FaturaErro

    car, item = carrinhos("ana", f"FRM-{uuid.uuid4().hex[:6]}", feita="2")
    grupo_da_ana(None)
    with pytest.raises(FaturaErro, match="não tem acesso ao app Entregas"), _como("ana") as env:
        env["ped.carrinho_item"].browse([item]).write({"quantidade_feita": D("3")})
    grupo_da_ana("Usuário")
    with _como("ana") as env:
        env["ped.carrinho_item"].browse([item]).write({"quantidade_feita": D("4")})
        env["ped.carrinho"].browse([car]).write({})          # o salvar do formulário grava o carrinho junto
    assert _estado(car) == "concluido"
    with pytest.raises(FaturaErro, match="Só o Administrador"), _como("ana") as env:
        env["ped.carrinho_item"].browse([item]).write({"quantidade_feita": D("0")})
    assert _estado(car) == "concluido"
    grupo_da_ana("Administrador")
    with _como("ana") as env:
        env["ped.carrinho_item"].browse([item]).write({"quantidade_feita": D("1")})
        env["ped.carrinho"].browse([car]).write({})          # o salvar do formulário grava o carrinho junto
    assert _estado(car) == "parcial"


def test_registro_recusa_carrinho_concluido(app_ligado, carrinhos, grupo_da_ana):
    grupo_da_ana("Usuário")
    car, item = carrinhos("ana", f"CON-{uuid.uuid4().hex[:6]}", feita="4")
    c = _entrar("ana")
    try:
        r = c.get(f"/entregas/carrinhos/{car}/registrar?modal=1", follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"] == f"/carrinhos/{car}"
        r = c.post(f"/entregas/carrinhos/{car}/registrar?modal=1", data={f"q_{item}": "-2"})
        assert r.status_code == 422 and _estado(car) == "concluido"     # não reabre pela janela
    finally:
        c.__exit__(None, None, None)
