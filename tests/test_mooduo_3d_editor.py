"""Personalizador 3D, etapa E3: editor, projetos, ajustes salvos pela rota e arquivos do motor.

Plano do Arquiteto §5.3 a §5.5 e §6; decisões D21 (plano bloqueado volta ao padrão) e D22 (quem salva ajustes).
"""

from __future__ import annotations

import contextlib
import json
import pathlib
import re
import shutil
import subprocess
from contextlib import nullcontext

import pytest
from fastapi.testclient import TestClient

from mooduo import db
from mooduo.addons.mooduo_3d import editor as E3
from mooduo.addons.mooduo_core import segmentos as SEG
from mooduo.orm import Environment
from mooduo.seed import ADMIN_PASSWORD  # senha descartável dos testes (tests/conftest.py)

MODULO = "mooduo_3d"
APP = "personalizador_3d"
ADDON = pathlib.Path(__file__).resolve().parents[1] / "mooduo" / "addons" / "mooduo_3d"
PLACA = json.loads((ADDON / "receitas_exemplo" / "placa_nome.json").read_text(encoding="utf-8"))


@pytest.fixture(autouse=True)
def _pool_valido(database):
    db.init_pool().check()
    yield


@contextlib.contextmanager
def _ligado():
    with db.init_pool().connection() as conn:
        with conn.transaction():
            for (cid,) in conn.execute("SELECT id FROM core_company").fetchall():
                conn.execute("""INSERT INTO core_company_module (company_id, module, ativo, origem) VALUES (%s,%s,true,'manual')
                                ON CONFLICT (company_id, module) DO UPDATE SET ativo = true""", (cid, MODULO))
    SEG.limpar_cache()
    try:
        yield
    finally:
        with db.init_pool().connection() as conn:
            with conn.transaction():
                conn.execute("DELETE FROM core_company_module WHERE module = %s", (MODULO,))
        SEG.limpar_cache()


def _cliente() -> TestClient:
    from mooduo.web import app as W

    c = TestClient(W.app)
    c.__enter__()
    assert c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 200
    token = c.cookies.get("mooduo_csrf")
    if token:
        c.headers["X-CSRF-Token"] = token
    return c


def _como(env, user_id):
    node_id, tag = db.node_identity(env.conn)
    e = Environment(env.conn, user_id=user_id, company_id=env.company_id, company_ids=list(env.company_ids),
                    node_id=node_id, node_tag=tag)
    e.apply_db_context()
    return e


def _admin_id(env):
    return env.conn.execute("SELECT id FROM core_user WHERE login = 'admin'").fetchone()[0]


def _publicado(env, codigo="placa-e3", receita=None):
    m = env["m3d.modelo"].create({"codigo": codigo, "nome": f"Placa {codigo}"})
    v = env["m3d.modelo_versao"].create({"modelo_id": m.id, "numero": 1, "receita": receita or PLACA})
    m.write({"estado": "publicado", "versao_publicada_id": v.id})
    return m


@pytest.fixture
def web(make_env, monkeypatch):
    """(cliente logado, env do admin) com o módulo ligado e as rotas usando a transação do teste."""
    from mooduo.web import app as _app  # noqa: F401 — o app primeiro (ele carrega o m3d_web; importar antes dá ciclo)
    from mooduo.web import m3d_web

    with _ligado(), make_env("A") as env0:
        env = _como(env0, _admin_id(env0))
        monkeypatch.setattr(m3d_web, "env_of", lambda ctx: nullcontext(env))
        yield _cliente(), env


def _usuario(env, login="usa.m3d"):
    from mooduo.addons.mooduo_settings.acesso_padrao import garantir

    garantir(env.conn, [(APP, "Personalizador 3D")])
    u = env["core.user"].create({"login": login, "nome": "Usuária 3D", "company_ids": [env.company_id],
                                 "company_id": env.company_id, "is_admin": False, "nova_senha": "senha123"})
    env.conn.execute("DELETE FROM acesso_usuario_grupo WHERE user_id = %s", (u.id,))
    env.conn.execute("""INSERT INTO acesso_usuario_grupo (grupo_id, user_id)
                        SELECT id, %s FROM acesso_grupo WHERE categoria = %s AND nome = 'Usuário'""", (u.id, APP))
    return _como(env, u.id)


# --------------------------------------------------------------------------- arquivos do motor
def test_arquivos_do_motor_e_da_tela_com_chave_tipo_e_cache(web):
    c, _env = web
    k = E3.chave_arquivos()
    assert re.fullmatch(r"\d+\.\d+\.\d+-[0-9a-f]{12}", k)
    for caminho, tipo in (("worker.js", "text/javascript"), ("interpretador.js", "text/javascript"),
                          ("vendor/manifold.wasm", "application/wasm"), ("vendor/three.module.min.js", "text/javascript"),
                          ("fontes/Inter-Bold.ttf", "font/ttf"), ("fontes/Pacifico-Regular.ttf", "font/ttf"),
                          ("esquema_v1.json", "application/json")):
        r = c.get(f"/3d/motor/{k}/{caminho}")
        assert r.status_code == 200, caminho
        assert r.headers["content-type"].startswith(tipo) and "immutable" in r.headers["cache-control"]
    for nome in ("editor.js", "visor.js", "mooduo_3d.css"):
        assert c.get(f"/3d/static/{k}/{nome}").status_code == 200
    # fora da lista: testes do motor, código Python, chave velha, subir de pasta
    for url in (f"/3d/motor/{k}/testes/ouro.json", f"/3d/motor/{k}/../receitas.py", f"/3d/motor/{k}/fontes/OFL-Inter.txt",
                "/3d/motor/0.0.1-000000000000/worker.js", f"/3d/static/{k}/../editor.py", f"/3d/motor/{k}/%2e%2e/receitas.py"):
        assert c.get(url).status_code == 404, url
    for ruim in ("../editor.py", "vendor/../../editor.py", "testes/rodar.mjs", "/etc/passwd", "a/b/c.js", ".js", "x.py"):
        assert E3.arquivo_motor(k, ruim) is None, ruim


def test_oito_fontes_ofl_com_licenca():
    fontes = E3.fontes_disponiveis()
    assert set(fontes) == set(E3.ROTULOS_FONTE) and len(fontes) == 8
    pasta = ADDON / "motor" / "fontes"
    for familia in ("Inter", "Nunito", "Fredoka", "Montserrat", "Poppins", "Oswald", "BebasNeue", "Pacifico"):
        assert "SIL Open Font License" in (pasta / f"OFL-{familia}.txt").read_text(encoding="utf-8")
    assert (pasta / "ORIGEM.txt").exists()
    assert "MIT" in (ADDON / "motor" / "vendor" / "LICENSE-three.txt").read_text(encoding="utf-8")


# --------------------------------------------------------------------------- editor
def test_editor_monta_campos_da_receita_e_carrega_o_motor(web):
    c, env = web
    m = _publicado(env)
    r = c.get("/3d/modelos")
    assert f'href="/3d/editor/{m.id}"' in r.text
    r = c.get(f"/3d/editor/{m.id}")
    assert r.status_code == 200
    html = r.text
    assert 'id="m3d-dados"' in html and f"/3d/static/{E3.chave_arquivos()}/editor.js" in html and 'type="module"' in html
    assert 'name="nome"' in html and 'maxlength="16"' in html and 'data-par="largura"' in html
    assert 'value="#B42318"' in html and "Inter Negrito" in html      # a placa oferece só a Inter (opcoes da receita)
    assert "Não salvo" in html and "Baixar" in html and "m3d-pro" not in html      # MVP: tudo liberado, sem selo
    boot = json.loads(re.search(r'id="m3d-dados"[^>]*>(.*?)</scr' r'ipt>', html, re.S).group(1))
    assert boot["motor"] == f"/3d/motor/{E3.chave_arquivos()}/" and boot["valores"]["largura"] == 60
    assert boot["tempo_limite_ms"] == E3.TEMPO_LIMITE_MS and boot["limite_auto_ms"] == 1500 and len(boot["fontes"]) == 8
    assert c.get("/3d/editor/00000000-0000-7000-8000-000000000000").status_code == 404
    assert c.get("/3d/editor/nao-e-uuid").status_code == 404
    r = c.get(f"/3d/api/modelos/{m.id}/versao/1")
    assert r.status_code == 200 and r.json()["receita"]["partes"][0]["id"] == "base"
    assert c.get(f"/3d/api/modelos/{m.id}/versao/9").status_code == 404


def test_d21_campo_bloqueado_aparece_desativado_e_volta_ao_padrao(web, monkeypatch):
    from mooduo.addons.mooduo_3d import planos as P3

    c, env = web
    m = _publicado(env, "placa-d21")
    monkeypatch.setattr(P3, "planos_da_empresa", lambda env: set())
    html = c.get(f"/3d/editor/{m.id}").text
    assert "m3d-pro" in html and re.search(r'name="cor_texto" value="#B42318"[^>]*disabled', html)
    r = c.post("/3d/projetos", json={"modelo_id": str(m.id), "nome": "Bloq", "valores": {"cor_texto": "#000000"}})
    assert r.status_code == 200
    assert env["m3d.projeto"].browse([r.json()["id"]]).valores["cor_texto"] == "#C62828"


# --------------------------------------------------------------------------- projetos
def test_salvar_projeto_normaliza_baixado_volta_a_salvo_lista_e_duplica(web):
    c, env = web
    m = _publicado(env, "placa-proj")
    r = c.post("/3d/projetos", json={"modelo_id": str(m.id), "nome": "  Placa da Ana ",
                                     "valores": {"largura": 80, "nome": "Ana", "invasor": 1}})
    assert r.status_code == 200 and r.json()["ok"]
    pid = r.json()["id"]
    p = env["m3d.projeto"].browse([pid])
    assert p.nome == "Placa da Ana" and p.estado == "salvo" and p.valores["largura"] == 80 and "invasor" not in p.valores
    r = c.post(f"/3d/projetos/{pid}", json={"nome": "Placa", "valores": {"largura": 500}})
    assert r.status_code == 422 and r.json()["erros"][0]["chave"] == "largura"
    assert env["m3d.projeto"].browse([pid]).valores["largura"] == 80
    env.conn.execute("UPDATE m3d_projeto SET estado = 'baixado' WHERE id = %s", (pid,))
    r = c.post(f"/3d/projetos/{pid}", json={"nome": "Placa", "valores": {"largura": 90, "nome": "Bia"}})
    assert r.status_code == 200 and r.json()["estado"] == "salvo"
    lista = c.get("/3d/projetos").text
    assert f'href="/3d/projetos/{pid}"' in lista and "Salvo" in lista and "Placa placa-proj" in lista
    html = c.get(f"/3d/projetos/{pid}").text
    assert '"largura": 90' in html and "Duplicar" in html
    r = c.post(f"/3d/projetos/{pid}/duplicar", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] != f"/3d/projetos/{pid}"
    copia = env["m3d.projeto"].browse([r.headers["location"].rsplit("/", 1)[1]])
    assert copia.nome == "Placa (cópia)" and copia.valores["nome"] == "Bia"
    assert c.post("/3d/projetos", json={"modelo_id": "x"}).status_code == 404


def test_usuario_so_ve_os_proprios_projetos(web):
    _c, env = web
    m = _publicado(env, "placa-dono")
    meu = E3.criar_projeto(env, E3.modelo_editor(env, m.id), {"nome": "Do admin", "valores": {}})
    usr = _usuario(env)
    with pytest.raises(LookupError):
        E3.projeto(usr, meu.id)
    assert E3.lista_projetos(usr) == []
    dela = E3.criar_projeto(usr, E3.modelo_editor(usr, m.id), {"nome": "Dela", "valores": {}})
    assert [p["nome"] for p in E3.lista_projetos(usr)] == ["Dela"]
    assert [p["nome"] for p in E3.lista_projetos(env)] == ["Do admin"]               # Meus projetos: só os dele
    assert {p["nome"] for p in E3.lista_projetos(env, escopo="empresa")} >= {"Dela", "Do admin"}   # Todos da empresa
    assert [p["nome"] for p in E3.lista_projetos(usr, escopo="empresa")] == ["Dela"]   # Usuário: escopo não vale
    assert E3.projeto(env, dela.id).id == dela.id


def test_regra_dos_projetos_fica_no_modelo_e_vale_pela_rota(web, monkeypatch):
    """D27 no próprio m3d.projeto (A11): pelo ORM e pelas rotas, o Usuário não abre, salva nem duplica o de outra pessoa."""
    from mooduo.orm import AccessError
    from mooduo.orm.domain import Filter
    from mooduo.web import m3d_web

    c, env = web
    m = _publicado(env, "placa-d27")
    do_admin = E3.criar_projeto(env, E3.modelo_editor(env, m.id), {"nome": "Do admin", "valores": {}})
    usr = _usuario(env, "usc.m3d")
    assert do_admin.id not in usr["m3d.projeto"].search(Filter.TRUE).ids                 # o ORM já filtra
    with pytest.raises(AccessError):
        usr["m3d.projeto"].create({"modelo_id": m.id, "versao_id": do_admin.versao_id, "nome": "x",
                                   "usuario_id": _admin_id(env)})
    monkeypatch.setattr(m3d_web, "env_of", lambda ctx: nullcontext(usr))
    assert c.get(f"/3d/projetos/{do_admin.id}").status_code == 404
    assert c.post(f"/3d/projetos/{do_admin.id}", json={"nome": "Meu agora", "valores": {}}).status_code == 404
    assert c.post(f"/3d/projetos/{do_admin.id}/duplicar", follow_redirects=False).status_code == 404
    assert "Do admin" not in c.get("/3d/projetos").text
    r = c.post("/3d/projetos", json={"modelo_id": str(m.id), "nome": "Da usc", "valores": {}})
    assert r.status_code == 200
    assert c.get(r.json()["url"]).status_code == 200
    assert env.conn.execute("SELECT nome FROM m3d_projeto WHERE id = %s", (do_admin.id,)).fetchone()[0] == "Do admin"


# --------------------------------------------------------------------------- ajustes salvos (D22) pela rota
def test_ajustes_salvos_pela_rota_seguem_a_d22(web, monkeypatch):
    from mooduo.web import m3d_web

    c, env = web
    m = _publicado(env, "placa-d22")
    url = f"/3d/modelos/{m.id}/presets"
    r = c.post(url, json={"nome": "Padrão da loja", "valores": {"largura": 70}, "escopo": "padrao", "bloqueado": True})
    assert r.status_code == 200 and r.json()["ajustes"][0]["padrao_da_casa"]
    r = c.post(url, json={"nome": "Novo padrão", "valores": {"largura": 75}, "escopo": "padrao"})
    casas = [a for a in r.json()["ajustes"] if a["padrao_da_casa"]]
    assert [a["nome"] for a in casas] == ["Novo padrão"]                      # só um Padrão da empresa
    assert '"largura": 75' in c.get(f"/3d/editor/{m.id}").text                   # o editor abre com ele
    usr = _usuario(env, "usb.m3d")
    monkeypatch.setattr(m3d_web, "env_of", lambda ctx: nullcontext(usr))
    r = c.post(url, json={"nome": "x", "valores": {}, "escopo": "padrao"})
    assert r.status_code == 403
    r = c.post(url, json={"nome": "x", "valores": {}, "escopo": "meu", "bloqueado": True})
    assert r.status_code == 403
    r = c.post(url, json={"nome": "Meu", "valores": {"largura": 61}, "escopo": "meu"})
    assert r.status_code == 200
    meu = r.json()["ajuste"]["id"]
    vistos = {a["nome"]: a for a in c.get(url).json()["ajustes"]}
    assert vistos["Meu"]["pode_editar"] and not vistos["Novo padrão"]["pode_editar"]
    assert c.post(f"/3d/presets/{casas[0]['id']}/excluir").status_code == 403
    assert c.post(f"/3d/presets/{meu}/excluir").status_code == 200
    assert "Meu" not in {a["nome"] for a in c.get(url).json()["ajustes"]}
    assert env.conn.execute("SELECT ativo FROM m3d_preset WHERE id = %s", (meu,)).fetchone()[0] is False   # arquivado
    r = c.post(url, json={"nome": "Ruim", "valores": {"largura": 999}, "escopo": "meu"})
    assert r.status_code == 422


# --------------------------------------------------------------------------- JavaScript da tela
def test_editor_js_pelo_teste_de_unidade():
    """Roda o static/editor.js com DOM, worker e fetch de mentira (motor/testes/editor_unidade.mjs, parecer A9):
    estouro de tempo sem laço (B1), regra dos 1,5 s, fontes no iniciar (A8), falha de rede no Salvar (A7) e A14."""
    node = shutil.which("node")
    if not node:
        pytest.skip("sem Node neste ambiente (o CI tem)")
    r = subprocess.run([node, str(ADDON / "motor" / "testes" / "editor_unidade.mjs")], capture_output=True, text=True,
                       timeout=180, encoding="utf-8")
    assert r.returncode == 0, r.stderr[-800:]
    saida = json.loads(r.stdout.strip().splitlines()[-1])
    assert saida["ok"], saida["cenarios"]
    assert set(saida["cenarios"]) == {"estouro", "lenta", "rede", "restaurar"}


def test_js_do_editor_sem_eval_e_com_sintaxe_valida(tmp_path):
    arquivos = [ADDON / "static" / "editor.js", ADDON / "static" / "visor.js", ADDON / "motor" / "worker.js",
                ADDON / "static" / "exportar.js", ADDON / "motor" / "exportar.js"]
    for a in arquivos:
        t = a.read_text(encoding="utf-8")
        assert not re.search(r"\beval\s*\(|new Function\s*\(|innerHTML\s*=\s*[^;]*\bD\.receita", t), a.name
    node = shutil.which("node")
    if not node:
        pytest.skip("sem Node neste ambiente (o CI tem)")
    for a in arquivos:
        alvo = tmp_path / (a.stem + ".mjs")
        alvo.write_text(a.read_text(encoding="utf-8"), encoding="utf-8")
        r = subprocess.run([node, "--check", str(alvo)], capture_output=True, text=True, timeout=60)
        assert r.returncode == 0, (a.name, r.stderr[-500:])
