"""Personalizador 3D (mooduo_3d), etapa E1: módulo sob demanda (não instala no start, instala pelo botão, desinstala
mantendo os dados, 404 sem o módulo), RLS (empresa A não vê B; o global é visível e não editável), empresa coerente nas
referências, versão publicada imutável, planos (D21) e ajustes salvos (D22). Dados sintéticos; nada sai do banco de teste.
"""

from __future__ import annotations

import contextlib
import re
from pathlib import Path

import psycopg
import pytest
from fastapi.testclient import TestClient

from mooduo import db
from mooduo.addons.mooduo_core import segmentos as SEG
from mooduo.config import settings
from mooduo.modules.installer import a_desinstalar, desinstalar_modulo, install_all, instalados, instalar_modulo
from mooduo.modules.manifest import load_manifests
from mooduo.orm import AccessError, Environment
from mooduo.seed import ADMIN_PASSWORD  # senha descartável dos testes (tests/conftest.py)
from mooduo.uuid7 import uuid7

MODULO = "mooduo_3d"
APP = "personalizador_3d"
TABELAS = ["m3d_categoria", "m3d_modelo", "m3d_modelo_versao", "m3d_parametro", "m3d_preset", "m3d_modelo_oculto",
           "m3d_variante", "m3d_projeto", "m3d_ativo", "m3d_exportacao"]
RECEITA = {"schema": 1, "unidade": "mm", "parametros": [], "partes": [{"id": "base", "cor": "#FFFFFF", "forma": {"tipo": "caixa", "largura": 10, "profundidade": 10, "altura": 2}}], "geracao": "auto", "saidas": ["stl", "obj", "3mf"]}


# --------------------------------------------------------------------------- apoio
@pytest.fixture(autouse=True)
def _pool_valido(database):
    """Quem importa mooduo.web.app na coleta abre o pool antes de o conftest recriar o banco de teste; a conexão parada
    no pool morre com o DROP (AdminShutdown). check() troca as conexões quebradas antes de cada teste."""
    db.init_pool().check()
    yield


@contextlib.contextmanager
def _ligado_nas_empresas(ligado: bool = True):
    with db.init_pool().connection() as conn:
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
        SEG.limpar_cache()


def _reler_modulos():
    from mooduo.web import app as W

    W._ativos_lidos_em[0] = 0.0
    W.atualizar_modulos_ativos()


def _admin() -> TestClient:
    from mooduo.web import app as W

    c = TestClient(W.app)
    c.__enter__()
    assert c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 200
    return c


def _modelo(env, codigo="placa", **kw):
    return env["m3d.modelo"].create({"codigo": codigo, "nome": f"Modelo {codigo}", **kw})


def _versao(env, modelo, numero=1):
    return env["m3d.modelo_versao"].create({"modelo_id": modelo.id, "numero": numero, "receita": RECEITA})


def _com_rls_desligado(conn, tabela):
    """Só para semear o catálogo global no teste (dono da tabela, dentro da transação desfeita no fim)."""
    conn.execute(f"ALTER TABLE {tabela} NO FORCE ROW LEVEL SECURITY")


def _com_rls_ligado(conn, tabela):
    conn.execute(f"ALTER TABLE {tabela} FORCE ROW LEVEL SECURITY")


def _como(env, user_id):
    node_id, tag = db.node_identity(env.conn)
    e = Environment(env.conn, user_id=user_id, company_id=env.company_id, company_ids=list(env.company_ids),
                    node_id=node_id, node_tag=tag)
    e.apply_db_context()
    return e


# --------------------------------------------------------------------------- manifesto e entradas
def test_manifesto_sob_demanda_e_entradas_do_app():
    m = load_manifests(settings.addons_path)[MODULO]
    assert m.application and m.on_demand and not m.auto_install and m.runtime == "both"
    assert {"mooduo_core", "mooduo_settings", "mooduo_catalogo", "mooduo_clientes", "mooduo_mensagens"} <= set(m.depends)
    from mooduo.web import app as W

    assert W.ROTAS_SOB_DEMANDA[MODULO] == ["m3d_web"]
    app = next(a for a in W.APPS if a.get("module") == MODULO)
    assert app["key"] == APP and app["href"] == "/3d" and app["prefixes"] == ("/3d",)
    assert app["menus"] == [("Projetos", "/3d"), ("Catálogo de modelos", "/3d/modelos")]   # Italo, 15/12 13:57
    assert MODULO in SEG.OPCIONAIS and SEG.OPCIONAIS[MODULO]["dados"] == ["m3d_projeto"]
    assert all(MODULO not in mods for _c, _r, mods, _s in SEG.ATIVIDADES)       # nenhum ramo liga sozinho


def test_pillow_declarado_e_disponivel():
    import PIL  # noqa: F401 — o 3D não aceita o caminho sem Pillow

    req = (Path(__file__).resolve().parents[1] / "requirements.txt").read_text(encoding="utf-8")
    assert re.search(r"(?im)^pillow\b", req)


def test_icone_do_app_na_grade():
    from mooduo.web import app as W

    html = W.templates.env.from_string('{% import "_ui.html" as ui %}{{ ui.app_icon("personalizador_3d", 64) }}').render()
    assert "M12 2.6 20.6 7.3" in html and "#0E8F62" in html


# --------------------------------------------------------------------------- instalar, desinstalar, 404
def test_install_all_nao_instala_desinstala_mantendo_dados_e_404(monkeypatch, companies):
    cid = companies["A"]
    codigo = "e1-" + uuid7().hex[:10]
    with db.init_pool().connection() as conn:
        assert MODULO in instalados(conn)                       # nos testes os sob demanda já vêm instalados
        with conn.transaction():
            conn.execute("SELECT set_config('mooduo.allowed_company_ids', %s, true)", ("{" + str(cid) + "}",))
            conn.execute("INSERT INTO m3d_modelo (id, company_id, codigo, nome) VALUES (%s,%s,%s,'Modelo E1')",
                         (uuid7(), cid, codigo))
        assert a_desinstalar(conn, settings.addons_path, MODULO) == [MODULO]
        try:
            with _ligado_nas_empresas(True):
                desinstalar_modulo(conn, settings.addons_path, MODULO)
                _reler_modulos()
                assert _admin().get("/3d").status_code == 404     # sem o módulo, o app não existe
                monkeypatch.delenv("MOODUO_INSTALL_ALL", raising=False)
                assert MODULO not in install_all(conn, settings.addons_path)        # o start não instala
                assert MODULO not in instalados(conn)
                assert instalar_modulo(conn, settings.addons_path, MODULO) == [MODULO]   # o botão Instalar
                _reler_modulos()
                r = _admin().get("/3d")
                assert r.status_code == 200 and "Personalizador 3D" in r.text
                with conn.transaction():
                    conn.execute("SELECT set_config('mooduo.allowed_company_ids', %s, true)", ("{" + str(cid) + "}",))
                    assert conn.execute("SELECT count(*) FROM m3d_modelo WHERE codigo = %s", (codigo,)).fetchone()[0] == 1
            with _ligado_nas_empresas(False):
                assert _admin().get("/3d").status_code == 404     # desligado na empresa
        finally:
            if MODULO not in instalados(conn):
                instalar_modulo(conn, settings.addons_path, MODULO)
            _reler_modulos()
            with conn.transaction():
                conn.execute("SELECT set_config('mooduo.allowed_company_ids', %s, true)", ("{" + str(cid) + "}",))
                conn.execute("UPDATE m3d_modelo SET ativo = false WHERE codigo = %s", (codigo,))


def test_catalogo_mostra_publicados_e_estado_vazio(make_env, monkeypatch):
    from contextlib import nullcontext

    from mooduo.web import m3d_web

    with _ligado_nas_empresas(True), make_env("A") as env:
        monkeypatch.setattr(m3d_web, "env_of", lambda ctx: nullcontext(env))
        c = _admin()
        r = c.get("/3d/modelos")
        assert r.status_code == 200 and "Nenhum modelo no catálogo ainda" in r.text and "o-nocontent" in r.text
        m = _modelo(env, "publicado-e1")
        v = _versao(env, m)
        m.write({"estado": "publicado", "versao_publicada_id": v.id})
        r = c.get("/3d/modelos?view=list")
        assert r.status_code == 200 and "Modelo publicado-e1" in r.text and 'data-label="Nome"' in r.text


# --------------------------------------------------------------------------- RLS e catálogo global
def test_rls_empresa_a_nao_ve_b_e_global_visivel_nao_editavel(make_env, companies):
    a, b = companies["A"], companies["B"]
    with make_env("A") as env:
        meu = _modelo(env, "da-a")
        conn = env.conn
        # semeia um modelo global (company_id NULL), como o Curador fará na E5
        gid = uuid7()
        _com_rls_desligado(conn, "m3d_modelo")
        conn.execute("INSERT INTO m3d_modelo (id, company_id, codigo, nome) VALUES (%s, NULL, 'global-e1', 'Global E1')", (gid,))
        _com_rls_ligado(conn, "m3d_modelo")
        visiveis = {r[0] for r in conn.execute("SELECT id FROM m3d_modelo")}
        assert {meu.id, gid} <= visiveis
        # o global não muda pelo ORM nem pelo banco
        with pytest.raises(AccessError, match="só leitura"):
            env["m3d.modelo"].browse([gid]).write({"nome": "trocado"})
        with pytest.raises(AccessError, match="só leitura"):
            env["m3d.modelo"].create({"codigo": "novo-global", "nome": "x", "shared": True})
        assert conn.execute("UPDATE m3d_modelo SET nome = 'x' WHERE id = %s", (gid,)).rowcount == 0
        assert conn.execute("DELETE FROM m3d_modelo WHERE id = %s", (gid,)).rowcount == 0
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            with conn.transaction():
                conn.execute("INSERT INTO m3d_modelo (id, company_id, codigo, nome) VALUES (%s, NULL, 'g2', 'G2')", (uuid7(),))
        # a empresa B vê o global e não vê o da A
        conn.execute("SELECT set_config('mooduo.allowed_company_ids', %s, true)", ("{" + str(b) + "}",))
        visiveis_b = {r[0] for r in conn.execute("SELECT id FROM m3d_modelo")}
        assert gid in visiveis_b and meu.id not in visiveis_b
        # B não pendura ajuste salvo nem projeto no modelo da A (trigger de empresa)
        with pytest.raises(psycopg.errors.CheckViolation):
            with conn.transaction():
                conn.execute("INSERT INTO m3d_preset (id, company_id, modelo_id, nome) VALUES (%s,%s,%s,'x')",
                             (uuid7(), b, meu.id))
        # mas personaliza o global
        conn.execute("INSERT INTO m3d_preset (id, company_id, modelo_id, nome) VALUES (%s,%s,%s,'meu ajuste')",
                     (uuid7(), b, gid))
        conn.execute("INSERT INTO m3d_modelo_oculto (id, company_id, modelo_id) VALUES (%s,%s,%s)", (uuid7(), b, gid))
        conn.execute("SELECT set_config('mooduo.allowed_company_ids', %s, true)", ("{" + str(a) + "}",))
        assert conn.execute("SELECT count(*) FROM m3d_preset WHERE modelo_id = %s", (gid,)).fetchone()[0] == 0
        # só modelo global pode ser ocultado
        with pytest.raises(psycopg.errors.CheckViolation):
            with conn.transaction():
                conn.execute("INSERT INTO m3d_modelo_oculto (id, company_id, modelo_id) VALUES (%s,%s,%s)", (uuid7(), a, meu.id))


def test_todas_as_tabelas_com_rls_forcado(conn):
    rows = dict(conn.execute("SELECT relname, relrowsecurity AND relforcerowsecurity FROM pg_class WHERE relname = ANY(%s)",
                             (TABELAS,)).fetchall())
    assert rows == {t: True for t in TABELAS}


# --------------------------------------------------------------------------- receita, versão e exportação
def test_versao_publicada_imutavel_e_parametro_validado(make_env):
    with make_env("A") as env:
        conn = env.conn
        m = _modelo(env, "imutavel")
        v = _versao(env, m)
        pid = uuid7()
        conn.execute("""INSERT INTO m3d_parametro (id, company_id, versao_id, chave, rotulo, tipo, unidade, minimo, maximo,
                        padrao, ajuda, plano_exigido) VALUES (%s,%s,%s,'largura','Largura','numero','mm',30,120,'60',
                        'Medida do lado mais longo.','pro')""", (pid, env.company_id, v.id))
        for sql_ruim in (
            "INSERT INTO m3d_parametro (id, company_id, versao_id, chave, rotulo, tipo, ajuda) "
            "VALUES (%s,%s,%s,'altura','Altura','numero','Sem mínimo nem máximo')",                 # número sem limites
            "INSERT INTO m3d_parametro (id, company_id, versao_id, chave, rotulo, tipo, ajuda, plano_exigido) "
            "VALUES (%s,%s,%s,'cor','Cor','cor','Cor da base','Pro ')",                               # D21: código técnico
        ):
            with pytest.raises(psycopg.errors.CheckViolation):
                with conn.transaction():
                    conn.execute(sql_ruim, (uuid7(), env.company_id, v.id))
        conn.execute("UPDATE m3d_modelo_versao SET publicado_em = now(), hash_receita = %s WHERE id = %s", ("a" * 64, v.id))
        for sql_ruim in ("UPDATE m3d_modelo_versao SET receita = '{\"schema\": 2}' WHERE id = %s",
                         "DELETE FROM m3d_modelo_versao WHERE id = %s"):
            with pytest.raises(psycopg.errors.CheckViolation):
                with conn.transaction():
                    conn.execute(sql_ruim, (v.id,))
        with pytest.raises(psycopg.errors.CheckViolation):
            with conn.transaction():
                conn.execute("UPDATE m3d_parametro SET rotulo = 'Outro' WHERE id = %s", (pid,))
        conn.execute("UPDATE m3d_modelo_versao SET notas = 'nota livre' WHERE id = %s", (v.id,))      # nota pode
        # exportação: registro de auditoria, não muda
        prj = env["m3d.projeto"].create({"modelo_id": m.id, "versao_id": v.id, "nome": "Projeto E1",
                                         "dono_tipo": "parceiro", "parceiro_id": env["core.parceiro"].create(
                                             {"nome": "Cliente 3D", "tipo_pessoa": "fisica"}).id})
        exp = env["m3d.exportacao"].create({"projeto_id": prj.id, "versao_id": v.id, "formato": "3mf", "triangulos": 1200})
        with pytest.raises(psycopg.errors.CheckViolation):
            with conn.transaction():
                conn.execute("UPDATE m3d_exportacao SET formato = 'stl' WHERE id = %s", (exp.id,))
        with pytest.raises(psycopg.errors.CheckViolation):
            with conn.transaction():
                conn.execute("INSERT INTO m3d_exportacao (id, company_id, projeto_id, versao_id, formato, triangulos) "
                             "VALUES (%s,%s,%s,%s,'stl',600000)", (uuid7(), env.company_id, prj.id, v.id))   # teto 500 mil


# --------------------------------------------------------------------------- D21 e D22
def test_planos_d21_codigo_estavel_selo_pro_e_mvp_liberado(make_env):
    from mooduo.addons.mooduo_3d import planos as P

    with make_env("A") as env:
        assert P.selo(env.conn, "pro") == "Pro" and P.selo(env.conn, None) is None
        assert P.campo_liberado(env, "pro") and P.campo_liberado(env, None)                # MVP: tudo liberado
        assert P.valor_efetivo(env, {"plano_exigido": "pro", "padrao": 60}, 80) == 80
        env_bloq = env
        orig = P.planos_da_empresa
        try:
            P.planos_da_empresa = lambda e: set()                                          # empresa sem o plano
            assert not P.campo_liberado(env_bloq, "pro")
            assert P.valor_efetivo(env_bloq, {"plano_exigido": "pro", "padrao": 60}, 80) == 60   # volta ao padrão
        finally:
            P.planos_da_empresa = orig


def test_ajustes_salvos_d22_admin_padrao_e_cadeado_usuario_so_os_seus(make_env):
    from mooduo.addons.mooduo_settings.acesso_padrao import garantir

    with make_env("A") as env:
        garantir(env.conn, [(APP, "Personalizador 3D")])
        usuario = env["core.user"].create({"login": "ana.m3d", "nome": "Ana 3D", "company_ids": [env.company_id],
                                           "company_id": env.company_id, "is_admin": False, "nova_senha": "senha123"})
        gestor = env["core.user"].create({"login": "gil.m3d", "nome": "Gil 3D", "company_ids": [env.company_id],
                                          "company_id": env.company_id, "is_admin": False, "nova_senha": "senha123"})
        env.conn.execute("DELETE FROM acesso_usuario_grupo WHERE user_id = ANY(%s)", ([usuario.id, gestor.id],))
        for uid, grupo in ((usuario.id, "Usuário"), (gestor.id, "Administrador")):
            env.conn.execute("""INSERT INTO acesso_usuario_grupo (grupo_id, user_id)
                                SELECT id, %s FROM acesso_grupo WHERE categoria = %s AND nome = %s""", (uid, APP, grupo))
        m = _modelo(env, "presets")
        e_usr, e_adm = _como(env, usuario.id), _como(env, gestor.id)
        # Usuário: salva, altera e exclui (arquiva) os próprios
        meu = e_usr["m3d.preset"].create({"modelo_id": m.id, "usuario_id": usuario.id, "nome": "Meu", "valores": {"nome": "Ana"}})
        meu.write({"nome": "Meu ajuste"})
        meu.archive()
        # Usuário: não salva o Padrão da empresa, não põe cadeado, não grava para outro
        for row, msg in (({"usuario_id": None, "padrao_da_casa": True}, "Padrão da empresa"),
                         ({"usuario_id": usuario.id, "bloqueado": True}, "cadeado"),
                         ({"usuario_id": gestor.id}, "você mesmo")):
            with pytest.raises(AccessError, match=msg):
                e_usr["m3d.preset"].create({"modelo_id": m.id, "nome": "x", **row})
        # Administrador: salva o Padrão da empresa e põe cadeado
        casa = e_adm["m3d.preset"].create({"modelo_id": m.id, "nome": "Padrão da loja", "padrao_da_casa": True,
                                           "bloqueado": True, "valores": {"cor_base": "#FFFFFF"}})
        do_usr = e_adm["m3d.preset"].create({"modelo_id": m.id, "usuario_id": usuario.id, "nome": "Travado", "bloqueado": True})
        with pytest.raises(AccessError, match="Padrão da empresa|próprios"):
            e_usr["m3d.preset"].browse([casa.id]).write({"nome": "mudei"})
        with pytest.raises(AccessError, match="cadeado"):
            e_usr["m3d.preset"].browse([do_usr.id]).write({"nome": "mudei"})
        e_adm["m3d.preset"].browse([do_usr.id]).write({"bloqueado": False})
        e_usr["m3d.preset"].browse([do_usr.id]).write({"nome": "Destravado"})
        from mooduo.addons.mooduo_3d import acesso as A3

        assert A3.e_administrador(e_adm.acesso) and not A3.e_administrador(e_usr.acesso)


# --------------------------------------------------------------------------- A1: aplicar, reverter e aplicar de novo
def test_migracao_aplica_reverte_e_aplica_de_novo(make_env):
    """Tudo numa transação desfeita no fim (DDL é transacional no PostgreSQL): o banco de teste volta como estava."""
    raiz = Path(__file__).resolve().parents[1] / "mooduo" / "addons" / "mooduo_3d"
    ida = (raiz / "migrations" / "0001_3d.sql").read_text(encoding="utf-8")
    volta = (raiz / "migrations_reverso" / "0001_reverso.sql").read_text(encoding="utf-8")
    with make_env("A") as env:
        conn = env.conn

        def curador():
            return conn.execute("SELECT id, ativo FROM acesso_grupo WHERE categoria = %s AND nome = 'Curador Mooduo'",
                                (APP,)).fetchone()

        def tabelas():
            return {t for t in TABELAS if conn.execute("SELECT to_regclass(%s)", (t,)).fetchone()[0]}

        pessoa = env["core.user"].create({"login": "cur.m3d", "nome": "Curadora 3D", "company_ids": [env.company_id],
                                          "company_id": env.company_id, "is_admin": False, "nova_senha": "senha123"})
        gid = curador()[0]
        conn.execute("INSERT INTO acesso_usuario_grupo (grupo_id, user_id) VALUES (%s,%s)", (gid, pessoa.id))
        _modelo(env, "reverso")
        # reverter com gente no grupo Curador: as tabelas saem; o grupo fica arquivado, com a pessoa ligada
        conn.execute(volta)
        assert tabelas() == set()
        assert curador() == (gid, False)
        assert conn.execute("SELECT count(*) FROM acesso_usuario_grupo WHERE grupo_id = %s", (gid,)).fetchone()[0] == 1
        assert conn.execute("SELECT count(*) FROM mooduo_migration WHERE module = %s AND filename = '0001_3d.sql'",
                            (MODULO,)).fetchone()[0] == 0
        # aplicar de novo: tabelas e RLS de volta, o mesmo grupo reativado
        conn.execute(ida)
        assert tabelas() == set(TABELAS)
        assert curador() == (gid, True)
        forcadas = conn.execute("SELECT count(*) FROM pg_class WHERE relname = ANY(%s) AND relrowsecurity AND relforcerowsecurity",
                                (TABELAS,)).fetchone()[0]
        assert forcadas == len(TABELAS)
        # sem ninguém no grupo, o reverso apaga o grupo; aplicar cria outro
        conn.execute("DELETE FROM acesso_usuario_grupo WHERE grupo_id = %s", (gid,))
        conn.execute(volta)
        assert curador() is None and tabelas() == set()
        conn.execute(ida)
        assert curador()[1] is True and tabelas() == set(TABELAS)
