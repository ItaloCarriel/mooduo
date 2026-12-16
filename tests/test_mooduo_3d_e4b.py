"""Personalizador 3D, etapa E4b: Projetos em abas de situação (Kanban | Lista), Catálogo de modelos, miniatura do projeto,
regras do modelo arquivado, "Todos da empresa" só para o Administrador (D27) e os exemplos como rascunho.

Design rev 1.4 (15/12) e respostas do Arquiteto à §11 da E4b. Sem faixas explicativas na tela.
"""

from __future__ import annotations

import io
from contextlib import nullcontext

import pytest

from mooduo.addons.mooduo_3d import editor as E3
from mooduo.addons.mooduo_3d import exemplos as X3
from mooduo.orm import DomainError
from mooduo.orm.domain import Filter
from tests.test_mooduo_3d_editor import _publicado, _usuario, web  # noqa: F401  (fixture web)


def _png(lado=96, cor=(11, 107, 87)) -> bytes:
    from PIL import Image

    b = io.BytesIO()
    Image.new("RGB", (lado, lado), cor).save(b, "PNG")
    return b.getvalue()


def _proj(env, m, nome, estado=None):
    p = E3.criar_projeto(env, E3.modelo_editor(env, m.id), {"nome": nome, "valores": {}})
    if estado:
        env.conn.execute("UPDATE m3d_projeto SET estado = %s WHERE id = %s", (estado, str(p.id)))
    return p


# --------------------------------------------------------------------------- abas, visões e escopo
def test_abas_de_situacao_e_padrao_rascunhos_ou_todos(web):
    c, env = web
    m = _publicado(env, "placa-abas")
    _proj(env, m, "Salva 1")
    _proj(env, m, "Baixada 1", "baixado")
    p = E3.painel_projetos(env)
    assert p["aba"] == "todos"                                           # sem rascunho, abre em Todos
    assert [a["chave"] for a in p["abas"]] == ["rascunhos", "salvos", "baixados", "todos"]   # Arquivados some vazia
    assert p["contagem"] == {"rascunhos": 0, "salvos": 1, "baixados": 1, "arquivados": 0, "todos": 2}
    _proj(env, m, "Rascunho 1", "rascunho")
    p = E3.painel_projetos(env)
    assert p["aba"] == "rascunhos" and [i["nome"] for i in p["itens"]] == ["Rascunho 1"]
    assert p["itens"][0]["continuar"] is True                            # Continuar só no rascunho próprio
    assert E3.painel_projetos(env, aba="arquivados")["aba"] == "rascunhos"   # Arquivados vazia cai no padrão
    r = c.get("/3d")
    assert r.status_code == 200 and 'class="o-facet-label">Rascunhos' in r.text and "Rascunho 1" in r.text and "m3d-tabs" not in r.text
    assert "o-alert" not in r.text                                       # sem faixa explicativa
    sufixo = "_" + str(env.user_id).replace("-", "")                     # M8: cookie por usuário
    assert r.cookies.get("m3d_projetos_aba" + sufixo) == "rascunhos" and r.cookies.get("m3d_projetos_visao" + sufixo) == "kanban"
    assert r.cookies.get("m3d_projetos_aba") is None
    todos = c.get("/3d/projetos?aba=todos&view=kanban").text
    assert "o-kanban-grouped" not in todos and "Salva 1" in todos and "Baixada 1" in todos and "Rascunho 1" in todos
    lista = c.get("/3d/projetos?aba=todos&view=list").text
    assert "o-list-group" not in lista and "m3d-ptable" in lista and "Salva 1" in lista
    grupo = c.get("/3d/projetos?aba=todos&g=situacao&view=kanban").text
    assert "o-kanban-grouped" in grupo and 'aria-label="Rascunho"' in grupo and 'aria-label="Baixado"' in grupo
    grupo_lista = c.get("/3d/projetos?aba=todos&g=situacao&view=list").text
    assert "o-list-group" in grupo_lista and "o-group-header" in grupo_lista
    salvos = c.get("/3d/projetos?aba=salvos&view=list").text
    assert "o-list-group" not in salvos and "Salva 1" in salvos and "Baixada 1" not in salvos
    assert "m3d-ptable" in c.get("/3d/projetos?aba=salvos").text       # lembra a última visão (a Lista, pedida acima)
    c.get("/3d/projetos?aba=salvos&view=kanban")
    c.cookies.set("m3d_projetos_visao_outra", "list", path="/3d")
    assert "m3d-ptable" not in c.get("/3d/projetos?aba=salvos").text   # a escolha de outra pessoa não vale


def test_primeiro_uso_sem_abas_com_ver_modelos(web):
    c, _env = web
    html = c.get("/3d").text
    assert "Nenhum projeto ainda" in html and 'href="/3d/modelos"' in html and "m3d-tabs" not in html


def test_todos_da_empresa_so_para_o_administrador_d27(web, monkeypatch):
    from mooduo.web import m3d_web

    c, env = web
    m = _publicado(env, "placa-escopo")
    _proj(env, m, "Do admin")
    usr = _usuario(env, "usa.e4b")
    _proj(usr, m, "Dela")
    assert [p["nome"] for p in E3.painel_projetos(env)["itens"]] == ["Do admin"]
    emp = E3.painel_projetos(env, escopo="empresa")
    assert {p["nome"] for p in emp["itens"]} == {"Do admin", "Dela"}
    dela = next(p for p in emp["itens"] if p["nome"] == "Dela")
    assert dela["por"] == "Usuária 3D" and dela["continuar"] is False    # de outra pessoa: sempre Abrir
    html = c.get("/3d/projetos?escopo=empresa&view=list&aba=todos").text
    assert "Todos da empresa" in html and 'class="c-por"' in html and "Dela" in html
    monkeypatch.setattr(m3d_web, "env_of", lambda ctx: nullcontext(usr))
    html = c.get("/3d/projetos?escopo=empresa&aba=todos").text
    assert "Dela" in html and "Do admin" not in html and "Todos da empresa" not in html


# --------------------------------------------------------------------------- modelo arquivado
def test_modelo_arquivado_editavel_sem_projeto_novo(web):
    c, env = web
    m = _publicado(env, "placa-arq")
    rasc = _proj(env, m, "Rascunho arq", "rascunho")
    salvo = _proj(env, m, "Salvo arq")
    m.write({"estado": "arquivado"})
    p = E3.painel_projetos(env, aba="arquivados")
    assert p["aba"] == "arquivados" and {i["nome"] for i in p["itens"]} == {"Rascunho arq", "Salvo arq"}
    assert next(i for i in p["itens"] if i["nome"] == "Rascunho arq")["continuar"] is True
    assert c.get(f"/3d/projetos/{rasc.id}").status_code == 200           # continua editável
    r = c.post(f"/3d/projetos/{salvo.id}", json={"nome": "Salvo arq", "valores": {"nome": "Bia"}})
    assert r.status_code == 200 and r.json()["ok"]
    assert c.get(f"/3d/projetos/{salvo.id}/exportar").status_code == 200   # e exportável
    assert c.post("/3d/projetos", json={"modelo_id": str(m.id), "valores": {}}).status_code == 404   # nada novo
    with pytest.raises(DomainError):
        E3.duplicar_projeto(env, salvo.id)
    assert f'/3d/editor/{m.id}"' not in c.get("/3d/modelos").text          # fora do catálogo
    ed = c.get(f"/3d/projetos/{rasc.id}").text                            # B1 do Arquiteto: etiqueta, não faixa
    assert "o-alert" not in ed and '<span class="o-badge o-badge-muted">Modelo arquivado</span>' in ed
    assert 'id="m3d-offline"' in ed and 'href="/3d/modelos"' in ed      # Sem internet vira selo; Trocar vai ao catálogo


def test_contagem_das_abas_no_banco_sem_o_teto_da_lista(web, monkeypatch):
    _c, env = web
    m = _publicado(env, "placa-conta")
    for k in range(3):
        _proj(env, m, f"R{k}", "rascunho")
    _proj(env, m, "S1")
    monkeypatch.setattr(E3, "ITENS_MAX", 1)                              # A4: a contagem não depende dos itens lidos
    p = E3.painel_projetos(env, aba="todos")
    assert p["contagem"]["rascunhos"] == 3 and p["contagem"]["salvos"] == 1 and p["contagem"]["todos"] == 4
    assert len(p["itens"]) == 1 and p["total"] == 4


# --------------------------------------------------------------------------- miniatura
def test_miniatura_guardada_ao_salvar_e_recodificada(web, monkeypatch):
    from mooduo.web import m3d_web

    c, env = web
    m = _publicado(env, "placa-mini")
    p = _proj(env, m, "Com miniatura")
    assert c.get(f"/3d/projetos/{p.id}/miniatura").status_code == 404
    assert 'aria-label="Ícone do modelo' in c.get("/3d/projetos?aba=todos").text   # sem miniatura: ícone
    r = c.post(f"/3d/projetos/{p.id}/miniatura", content=_png(), headers={"Content-Type": "image/png"})
    assert r.status_code == 200 and r.json()["ok"], r.text
    img = c.get(f"/3d/projetos/{p.id}/miniatura")
    assert img.status_code == 200 and img.headers["content-type"] == "image/webp" and img.content[8:12] == b"WEBP"
    assert f'/3d/projetos/{p.id}/miniatura"' in c.get("/3d/projetos?aba=todos").text
    assert c.post(f"/3d/projetos/{p.id}/miniatura", content=b"GIF89a" + b"0" * 50).status_code == 400
    assert c.post(f"/3d/projetos/{p.id}/miniatura", content=_png(600)).status_code == 400          # lado > 512
    assert c.post(f"/3d/projetos/{p.id}/miniatura", content=b"\x89PNG\r\n\x1a\n" + b"x" * 60000).status_code == 400
    assert c.post(f"/3d/projetos/{p.id}/miniatura", content=b"\x89PNG\r\n\x1a\n" + b"x" * 70000).status_code == 413   # A3
    antes = E3.projeto(env, p.id).miniatura_arquivo_id                  # A7: a miniatura trocada não fica órfã
    assert c.post(f"/3d/projetos/{p.id}/miniatura", content=_png(cor=(200, 30, 30))).status_code == 200
    assert E3.projeto(env, p.id).miniatura_arquivo_id != antes
    assert env.conn.execute("SELECT count(*) FROM msg_arquivo WHERE id = %s", (str(antes),)).fetchone()[0] == 0
    usr = _usuario(env, "usa.mini")
    monkeypatch.setattr(m3d_web, "env_of", lambda ctx: nullcontext(usr))
    assert c.get(f"/3d/projetos/{p.id}/miniatura").status_code == 404     # D27
    assert c.post(f"/3d/projetos/{p.id}/miniatura", content=_png()).status_code == 404


def test_editor_envia_a_miniatura_ao_salvar():
    from tests.test_mooduo_3d_editor import ADDON

    js = (ADDON / "static" / "editor.js").read_text(encoding="utf-8")
    assert "enviarMiniatura(projeto.id)" in js and "/miniatura" in js
    assert "miniatura" in (ADDON / "static" / "visor.js").read_text(encoding="utf-8")


# --------------------------------------------------------------------------- catálogo de modelos
def test_catalogo_de_modelos_kanban_e_lista(web):
    c, env = web
    m = _publicado(env, "placa-cat")
    k = c.get("/3d/modelos").text
    assert "m3d-card" in k and f'href="/3d/editor/{m.id}"' in k and "Personalizar" in k and "o-alert" not in k
    lista = c.get("/3d/modelos?view=list")
    assert "m3d-mtable" in lista.text and any(k.startswith("m3d_modelos_visao_") and v == "list" for k, v in lista.cookies.items())
    assert "Nada encontrado" in c.get("/3d/modelos?origem=mooduo").text   # o modelo do teste é da empresa


# --------------------------------------------------------------------------- exemplos como rascunho
def test_exemplos_entram_como_rascunho_e_nada_publica(web):
    _c, env = web
    criados = X3.semear_exemplos(env)
    assert len(criados) == 5 and X3.semear_exemplos(env) == []           # idempotente
    mods = env["m3d.modelo"].search(Filter.in_("codigo", criados))
    assert {x.estado for x in mods} == {"rascunho"} and not any(x.versao_publicada_id for x in mods)
    assert all(x.company_id for x in mods)                                # nenhum modelo global


def test_nenhuma_migracao_publica_modelo():
    from tests.test_mooduo_3d_editor import ADDON

    for sql in (ADDON / "migrations").glob("*.sql"):
        texto = sql.read_text(encoding="utf-8").lower()
        assert "insert into m3d_modelo " not in texto and "insert into m3d_modelo(" not in texto
        assert "update m3d_modelo set" not in texto and "versao_publicada_id =" not in texto
