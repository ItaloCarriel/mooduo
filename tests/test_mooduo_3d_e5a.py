"""Personalizador 3D, etapa E5a (PR B): construtor de modelos e os itens da revisão do #364 (A18 a A21).

A21 (parecer E3, D22): ajuste da empresa sempre com cadeado, garantido no servidor, e a migração 0002 que acerta os
ajustes da empresa já gravados sem cadeado.
"""

from __future__ import annotations

import inspect
from contextlib import nullcontext

import pytest

from mooduo.addons.mooduo_3d import editor as E3
from mooduo.orm import AccessError
from tests.test_mooduo_3d_e4b import _png, _proj
from tests.test_mooduo_3d_editor import ADDON, _publicado, _usuario, web  # noqa: F401  (fixture web)

MIGRACAO_CADEADO = ADDON / "migrations" / "0002_ajuste_empresa_com_cadeado.sql"


def _cadeado(env, ajuste_id):
    return env.conn.execute("SELECT bloqueado FROM m3d_preset WHERE id = %s", (str(ajuste_id),)).fetchone()[0]


# --------------------------------------------------------------------------- A21: regra no servidor
def test_ajuste_da_empresa_sempre_com_cadeado_mesmo_que_o_corpo_diga_que_nao(web):
    c, env = web
    m = _publicado(env, "placa-a21")
    url = f"/3d/modelos/{m.id}/presets"
    r = c.post(url, json={"nome": "Da empresa", "valores": {}, "escopo": "empresa", "bloqueado": False})
    assert r.status_code == 200, r.text
    assert _cadeado(env, r.json()["ajuste"]["id"]) is True
    r = c.post(url, json={"nome": "Padrão", "valores": {}, "escopo": "padrao"})          # sem "bloqueado" no corpo
    assert r.status_code == 200 and _cadeado(env, r.json()["ajuste"]["id"]) is True
    empresa = r.json()["ajuste"]["id"]
    r = c.post(url, json={"id": empresa, "nome": "Padrão 2", "valores": {}, "escopo": "padrao", "bloqueado": False})
    assert r.status_code == 200 and _cadeado(env, empresa) is True                        # alterar também força
    r = c.post(url, json={"nome": "Meu solto", "valores": {}, "escopo": "meu", "bloqueado": False})
    assert r.status_code == 200 and _cadeado(env, r.json()["ajuste"]["id"]) is False      # "meu" fica como veio
    r = c.post(url, json={"nome": "Meu preso", "valores": {}, "escopo": "meu", "bloqueado": True})
    assert r.status_code == 200 and _cadeado(env, r.json()["ajuste"]["id"]) is True


@pytest.mark.parametrize("escopo", ["empresa", "padrao"])
def test_ajuste_da_empresa_recusado_para_quem_nao_e_administrador(web, monkeypatch, escopo):
    from mooduo.web import m3d_web

    c, env = web
    m = _publicado(env, f"placa-a21-{escopo}")
    usr = _usuario(env, f"usa.a21{escopo}")
    monkeypatch.setattr(m3d_web, "env_of", lambda ctx: nullcontext(usr))
    antes = usr.conn.execute("SELECT count(*) FROM m3d_preset").fetchone()[0]
    for corpo in ({"bloqueado": True}, {"bloqueado": False}, {}):
        r = c.post(f"/3d/modelos/{m.id}/presets", json={"nome": "x", "valores": {}, "escopo": escopo, **corpo})
        assert r.status_code == 403, r.text
    with pytest.raises(AccessError):
        E3.salvar_ajuste(usr, E3.modelo_editor(usr, m.id), {"nome": "x", "valores": {}, "escopo": escopo})
    assert usr.conn.execute("SELECT count(*) FROM m3d_preset").fetchone()[0] == antes
    r = c.post(f"/3d/modelos/{m.id}/presets", json={"nome": "Meu", "valores": {}, "escopo": "meu"})
    assert r.status_code == 200                                                            # o "meu" segue livre


# --------------------------------------------------------------------------- A21: migração 0002
def test_migracao_0002_poe_cadeado_so_nos_ajustes_da_empresa(web):
    _c, env = web
    m = _publicado(env, "placa-mig")
    P = env["m3d.preset"]
    linhas = {
        "empresa_solto": P.create({"modelo_id": m.id, "nome": "a", "bloqueado": False}),
        "padrao_solto": P.create({"modelo_id": m.id, "nome": "b", "bloqueado": False, "padrao_da_casa": True}),
        "empresa_preso": P.create({"modelo_id": m.id, "nome": "c", "bloqueado": True}),
        "meu_solto": P.create({"modelo_id": m.id, "nome": "d", "bloqueado": False, "usuario_id": env.user_id}),
        "meu_preso": P.create({"modelo_id": m.id, "nome": "e", "bloqueado": True, "usuario_id": env.user_id}),
    }
    arquivado = P.create({"modelo_id": m.id, "nome": "f", "bloqueado": False})
    arquivado.archive()
    antes = {k: env.conn.execute("SELECT nome, valores, padrao_da_casa, usuario_id, ativo FROM m3d_preset WHERE id = %s",
                                 (str(v.id),)).fetchone() for k, v in linhas.items()}
    texto = MIGRACAO_CADEADO.read_text(encoding="utf-8")
    env.conn.execute(texto)
    assert {k: _cadeado(env, v.id) for k, v in linhas.items()} == {
        "empresa_solto": True, "padrao_solto": True, "empresa_preso": True, "meu_solto": False, "meu_preso": True}
    assert _cadeado(env, arquivado.id) is True
    depois = {k: env.conn.execute("SELECT nome, valores, padrao_da_casa, usuario_id, ativo FROM m3d_preset WHERE id = %s",
                                  (str(v.id),)).fetchone() for k, v in linhas.items()}
    assert depois == antes                                                                 # não muda mais nada
    env.conn.execute(texto)                                                                # rodar de novo não faz nada
    assert _cadeado(env, linhas["meu_solto"].id) is False
    sql = "\n".join(x for x in texto.lower().splitlines() if not x.strip().startswith("--"))
    assert sql.count(";") == 1 and sql.strip().startswith("update m3d_preset set bloqueado = true")


def test_migracao_0002_tem_reverso_que_so_esquece_o_registro():
    volta = (ADDON / "migrations_reverso" / "0002_reverso.sql").read_text(encoding="utf-8").lower()
    sql = "\n".join(x for x in volta.splitlines() if not x.strip().startswith("--")).strip()
    assert sql == ("delete from mooduo_migration where module = 'mooduo_3d' "
                   "and filename = '0002_ajuste_empresa_com_cadeado.sql';")


# --------------------------------------------------------------------------- A18, A19 e A20
def test_a18_miniatura_trocada_apaga_o_arquivo_do_disco_so_depois_do_commit(web, monkeypatch):
    c, env = web
    chamadas = []
    monkeypatch.setattr(E3, "apagar_do_disco_depois_do_commit", lambda e, a, k: chamadas.append((a, k)) or True)
    p = _proj(env, _publicado(env, "placa-a18"), "A18")
    assert c.post(f"/3d/projetos/{p.id}/miniatura", content=_png()).status_code == 200
    assert chamadas == []                                                                  # nada trocado ainda
    r = c.post(f"/3d/projetos/{p.id}/miniatura", content=_png(cor=(200, 30, 30)))
    assert r.status_code == 200 and "_apagar" not in r.json()
    assert len(chamadas) == 1 and chamadas[0][0] in ("banco", "disco")


def test_a18_apagar_do_disco_confere_modo_e_chave(web, monkeypatch, tmp_path):
    from mooduo.addons.mooduo_mensagens import armazenamento

    _c, env = web
    monkeypatch.setattr(armazenamento, "pasta", lambda: tmp_path)
    arq = tmp_path / "x" / "ab" / "abc"
    arq.parent.mkdir(parents=True)
    arq.write_bytes(b"1")
    assert E3.apagar_do_disco_depois_do_commit(env, "banco", "x/ab/abc") is False and arq.exists()
    assert E3.apagar_do_disco_depois_do_commit(env, "disco", "") is False and arq.exists()
    monkeypatch.setattr(armazenamento, "modo", lambda: "disco")
    monkeypatch.setenv("MOODUO_ANEXOS_DIR", str(tmp_path))
    aid, *_ = armazenamento.guardar(env, env.company_id, b"conteudo-a18", "a.bin")
    chave = env.conn.execute("SELECT chave FROM msg_arquivo WHERE id = %s", (str(aid),)).fetchone()[0]
    assert chave and E3.apagar_do_disco_depois_do_commit(env, "disco", chave) is False    # a linha reapareceu
    assert (tmp_path / chave).exists()
    assert E3.apagar_do_disco_depois_do_commit(env, "disco", "x/ab/abc") is True and not arq.exists()


def test_a19_so_a_violacao_de_fk_e_engolida():
    fonte = inspect.getsource(E3._apagar_miniatura_orfa)
    assert "except Exception" not in fonte and "ForeignKeyViolation" in fonte


def test_a20_situacao_arquivada_por_subconsulta_no_banco():
    assert not hasattr(E3, "_versoes_arquivadas")
    for fn in (E3.lista_projetos, E3.contagem_projetos):
        assert "_versoes_arquivadas" not in inspect.getsource(fn)
    assert "SELECT v.id FROM m3d_modelo_versao" in E3._SQL_VERSAO_ARQUIVADA



# =========================================================================== E5a: construtor de modelos
from mooduo.addons.mooduo_3d import construtor as K3  # noqa: E402
from mooduo.orm import DomainError  # noqa: E402
from tests.test_mooduo_3d_editor import APP, _como  # noqa: E402

MIGRACAO_CONSTRUTOR = ADDON / "migrations" / "0003_construtor.sql"
REVERSO_CONSTRUTOR = ADDON / "migrations_reverso" / "0003_reverso.sql"


def _novo(env, nome="Placa da porta", forma="placa_nome", codigo=""):
    return K3.criar(env, {"nome": nome, "forma": forma, "codigo": codigo})


def _curador(env, login):
    """Usuário só no grupo Curador Mooduo (não é Administrador do 3D)."""
    from mooduo.addons.mooduo_settings.acesso_padrao import garantir

    garantir(env.conn, [(APP, "Personalizador 3D")])
    u = env["core.user"].create({"login": login, "nome": "Curador 3D", "company_ids": [env.company_id],
                                 "company_id": env.company_id, "is_admin": False, "nova_senha": "senha123"})
    env.conn.execute("DELETE FROM acesso_usuario_grupo WHERE user_id = %s", (u.id,))
    env.conn.execute("""INSERT INTO acesso_usuario_grupo (grupo_id, user_id)
                        SELECT id, %s FROM acesso_grupo WHERE categoria = %s AND nome = 'Curador Mooduo'""",
                     (u.id, APP))
    return _como(env, u.id)


def _versoes(env, mid):
    return env.conn.execute("SELECT numero, publicado_em IS NOT NULL, rascunho IS NOT NULL FROM m3d_modelo_versao"
                            " WHERE modelo_id = %s ORDER BY numero", (mid,)).fetchall()


def _estado(env, mid):
    return env.conn.execute("SELECT estado FROM m3d_modelo WHERE id = %s", (mid,)).fetchone()[0]


def test_migracao_0003_aplica_reverte_e_aplica_de_novo(web):
    _c, env = web
    conn = env.conn

    def colunas():
        return {r[0] for r in conn.execute("SELECT column_name FROM information_schema.columns"
                                           " WHERE table_name = 'm3d_modelo_versao'").fetchall()}
    assert "rascunho" in colunas() and not {"rascunho_alterado_em", "rascunho_por"} & colunas()
    conn.execute(REVERSO_CONSTRUTOR.read_text(encoding="utf-8"))
    assert "rascunho" not in colunas()
    assert conn.execute("SELECT to_regclass('m3d_modelo_versao_uma_em_preparo')").fetchone()[0] is None
    conn.execute(MIGRACAO_CONSTRUTOR.read_text(encoding="utf-8"))
    assert "rascunho" in colunas() and not {"rascunho_alterado_em", "rascunho_por"} & colunas()


def test_migracao_0003_so_adiciona_rascunho_e_o_indice():
    """Q1: a migração não cria outra coluna, não grava modelo e não publica os exemplos."""
    texto = MIGRACAO_CONSTRUTOR.read_text(encoding="utf-8")
    sql = "\n".join(x for x in texto.lower().splitlines() if x.strip() and not x.strip().startswith("--"))
    assert sql.count("add column") == 1 and "add column rascunho jsonb" in sql
    assert "rascunho_alterado_em" not in sql and "rascunho_por" not in sql
    assert "create unique index m3d_modelo_versao_uma_em_preparo" in sql
    assert "insert into" not in sql and "update " not in sql
    assert "m3d_modelo_versao_rascunho_chk" in sql                                          # rascunho só na versão em preparo


def test_uma_versao_em_preparo_por_modelo_e_rascunho_so_nela(web):
    import psycopg

    _c, env = web
    novo = _novo(env)
    with pytest.raises(psycopg.errors.UniqueViolation), env.conn.transaction():
        env.conn.execute("""INSERT INTO m3d_modelo_versao (id, company_id, modelo_id, numero, receita)
                            SELECT gen_random_uuid(), company_id, modelo_id, 2, receita FROM m3d_modelo_versao
                             WHERE modelo_id = %s""", (novo["id"],))
    K3.publicar(env, novo["id"], 0)
    with pytest.raises(psycopg.errors.CheckViolation), env.conn.transaction():
        env.conn.execute("UPDATE m3d_modelo_versao SET rascunho = '{}'::jsonb WHERE modelo_id = %s", (novo["id"],))


def test_novo_modelo_da_forma_base_fica_em_rascunho_com_a_versao_1_em_preparo(web):
    c, env = web
    r = c.post("/3d/admin/modelos/novo", data={"nome": "Placa da recepção", "forma": "medalhao_texto", "codigo": ""},
               follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/3d/admin/modelos/")
    mid = r.headers["location"].rsplit("/", 1)[1]
    assert _estado(env, mid) == "rascunho" and _versoes(env, mid) == [(1, False, True)]
    assert env.conn.execute("SELECT codigo FROM m3d_modelo WHERE id = %s", (mid,)).fetchone()[0] == "placa-da-recepcao"
    tela = c.get(f"/3d/admin/modelos/{mid}")
    assert tela.status_code == 200 and "Publicar versão 1" in tela.text and "construtor.js" in tela.text
    assert "o-alert" not in tela.text                                                        # sem faixas
    r = c.post("/3d/admin/modelos/novo", data={"nome": "", "forma": "placa_nome"})
    assert r.status_code == 422 and "Dê um nome ao modelo." in r.text
    r = c.post("/3d/admin/modelos/novo", data={"nome": "Outra", "forma": "placa_nome", "codigo": "placa-da-recepcao"})
    assert r.status_code == 422 and "Já existe um modelo com este código." in r.text


def test_rascunho_invalido_salva_mas_nao_publica(web):
    c, env = web
    mid = _novo(env)["id"]
    url = f"/3d/admin/modelos/{mid}"
    ruim = {"schema": 1, "unidade": "mm", "parametros": [], "partes": [{"id": "x", "forma": {"tipo": "caixa"}}]}
    r = c.post(url + "/rascunho", json={"rascunho": ruim, "base": 0, "nome": "Renomeada"})
    assert r.status_code == 200 and r.json()["ok"]
    assert env.conn.execute("SELECT nome FROM m3d_modelo WHERE id = %s", (mid,)).fetchone()[0] == "Renomeada"
    v = c.post(url + "/validar").json()
    assert v["ok"] is False and v["erros"] and v["casos"] == []
    r = c.post(url + "/publicar", json={"base": 0})
    assert r.status_code == 422 and r.json()["erros"]
    assert _estado(env, mid) == "rascunho" and _versoes(env, mid) == [(1, False, True)]
    assert c.post(url + "/rascunho", json={"rascunho": [1, 2]}).status_code == 400
    grande = {"schema": 1, "x": "a" * (K3.RASCUNHO_BYTES_MAX + 10)}
    assert c.post(url + "/rascunho", json={"rascunho": grande}).status_code in (400, 413)


def test_publicar_cria_a_versao_imutavel_com_parametros_e_o_editor_abre(web):
    c, env = web
    mid = _novo(env)["id"]
    url = f"/3d/admin/modelos/{mid}"
    v = c.post(url + "/validar").json()
    assert v["ok"] and v["casos"] and len(v["casos"]) <= K3.EXTREMOS_MAX
    nomes = [x["nome"] for x in v["casos"]]
    assert nomes[0] == "Padrões" and "Todos no mínimo" in nomes and "Todos no máximo" in nomes and "Texto mais longo" in nomes
    r = c.post(url + "/publicar", json={"base": 0})
    assert r.status_code == 200 and r.json()["numero"] == 1, r.text
    assert _estado(env, mid) == "publicado" and _versoes(env, mid) == [(1, True, False)]
    receita = env.conn.execute("SELECT receita FROM m3d_modelo_versao WHERE modelo_id = %s", (mid,)).fetchone()[0]
    chaves = [r[0] for r in env.conn.execute("SELECT p.chave FROM m3d_parametro p JOIN m3d_modelo_versao v ON v.id = p.versao_id"
                                             " WHERE v.modelo_id = %s ORDER BY p.ordem", (mid,)).fetchall()]
    assert chaves == [p["chave"] for p in receita["parametros"]]
    assert c.get(f"/3d/editor/{mid}").status_code == 200                                   # o cliente já usa
    assert c.post(url + "/publicar", json={"base": 1}).status_code == 400                  # nada em preparo
    import psycopg

    with pytest.raises(psycopg.errors.CheckViolation), env.conn.transaction():
        env.conn.execute("UPDATE m3d_modelo_versao SET receita = '{}'::jsonb WHERE modelo_id = %s", (mid,))


def test_editar_modelo_publicado_nao_muda_a_situacao_nem_os_projetos_a5(web):
    c, env = web
    mid = _novo(env)["id"]
    K3.publicar(env, mid, 0)
    p = _proj(env, env["m3d.modelo"].browse([mid]), "Projeto da v1")
    antes = E3.contagem_projetos(env)
    rec = K3.abrir(env, mid)["rascunho"]
    rec["parametros"][0]["rotulo"] = "Nome na placa"
    r = c.post(f"/3d/admin/modelos/{mid}/rascunho", json={"rascunho": rec, "base": 1})
    assert r.status_code == 200
    assert _estado(env, mid) == "publicado" and _versoes(env, mid) == [(1, True, False), (2, False, True)]
    assert E3.contagem_projetos(env) == antes                                               # ninguém troca de aba
    assert "Em edição · v2" in c.get(f"/3d/admin/modelos/{mid}").text
    r = c.post(f"/3d/admin/modelos/{mid}/publicar", json={"base": 1})
    assert r.status_code == 200 and r.json()["numero"] == 2
    assert E3.projeto(env, p.id).versao_id != env.conn.execute("SELECT versao_publicada_id FROM m3d_modelo WHERE id = %s",
                                                               (mid,)).fetchone()[0]      # o projeto segue na v1
    assert _estado(env, mid) == "publicado"


def test_base_antiga_recusa_salvar_e_publicar(web):
    c, env = web
    mid = _novo(env)["id"]
    K3.publicar(env, mid, 0)
    rec = K3.abrir(env, mid)["rascunho"]
    r = c.post(f"/3d/admin/modelos/{mid}/rascunho", json={"rascunho": rec, "base": 0})       # abriu antes da v1
    assert r.status_code == 400 and "versão mais nova" in r.json()["mensagem"]
    assert c.post(f"/3d/admin/modelos/{mid}/rascunho", json={"rascunho": rec, "base": 1}).status_code == 200
    assert c.post(f"/3d/admin/modelos/{mid}/publicar", json={"base": 0}).status_code == 400
    with pytest.raises(DomainError):
        K3.publicar(env, mid, 5)


def test_variantes_revalidadas_ao_publicar_q6(web):
    c, env = web
    mid = _novo(env)["id"]
    url = f"/3d/admin/modelos/{mid}"
    rec = K3.abrir(env, mid)["rascunho"]
    num = next(p for p in rec["parametros"] if p["tipo"] == "numero")
    r = c.post(url + "/variantes", json={"nome": "Grande", "valores": {num["chave"]: num["max"]}, "padrao": True})
    assert r.status_code == 200 and r.json()["variante"]["padrao"], r.text
    vid = r.json()["variante"]["id"]
    assert c.post(url + "/variantes", json={"nome": "Ruim", "valores": {num["chave"]: num["max"] + 999}}).status_code == 422
    K3.publicar(env, mid, 0)
    novo_max = num["max"] - 1
    for p in rec["parametros"]:
        if p["chave"] == num["chave"]:
            p["max"], p["padrao"] = novo_max, min(p["padrao"], novo_max)
    c.post(url + "/rascunho", json={"rascunho": rec, "base": 1})
    v = c.post(url + "/validar").json()
    assert not v["ok"] and v["erros"][0]["codigo"] == "variante_invalida" and "Grande" in v["erros"][0]["mensagem"]
    r = c.post(url + "/publicar", json={"base": 1})
    assert r.status_code == 422 and r.json()["erros"][0]["codigo"] == "variante_invalida"
    assert c.post(url + f"/variantes/{vid}/desativar").status_code == 200
    assert c.post(url + "/publicar", json={"base": 1}).status_code == 200


def test_descartar_e_arquivar(web):
    c, env = web
    mid = _novo(env)["id"]
    K3.publicar(env, mid, 0)
    rec = K3.abrir(env, mid)["rascunho"]
    c.post(f"/3d/admin/modelos/{mid}/rascunho", json={"rascunho": rec, "base": 1})
    assert c.post(f"/3d/admin/modelos/{mid}/descartar").status_code == 200
    assert _versoes(env, mid) == [(1, True, False)]
    r = c.post(f"/3d/admin/modelos/{mid}/arquivar", data={"arquivado": "1"}, follow_redirects=False)
    assert r.status_code == 303 and _estado(env, mid) == "arquivado"
    c.post(f"/3d/admin/modelos/{mid}/rascunho", json={"rascunho": rec, "base": 1})
    assert c.post(f"/3d/admin/modelos/{mid}/publicar", json={"base": 1}).status_code == 400   # arquivado não publica
    c.post(f"/3d/admin/modelos/{mid}/arquivar", data={"arquivado": "0"})
    assert _estado(env, mid) == "publicado"
    novo = _novo(env, "Nunca publicado")["id"]
    c.post(f"/3d/admin/modelos/{novo}/descartar")
    assert _versoes(env, novo) == [(1, False, False)]                                     # volta para a receita


def test_so_o_administrador_entra_no_construtor_q2(web, monkeypatch):
    from mooduo.web import m3d_web

    c, env = web
    mid = _novo(env)["id"]
    import uuid

    from tests.test_mooduo_3d import _com_rls_desligado, _com_rls_ligado

    gid = str(uuid.uuid4())
    _com_rls_desligado(env.conn, "m3d_modelo")                                              # semeia um global (Curador)
    env.conn.execute("INSERT INTO m3d_modelo (id, company_id, codigo, nome) VALUES (%s, NULL, 'global-e5a', 'Global')", (gid,))
    _com_rls_ligado(env.conn, "m3d_modelo")
    assert c.get(f"/3d/admin/modelos/{gid}").status_code == 403
    with pytest.raises(AccessError, match="só se grava na central"):                      # A28
        K3.abrir(env, gid)
    assert c.post(f"/3d/admin/modelos/{gid}/publicar", json={}).status_code == 403
    assert gid not in c.get("/3d/admin/modelos").text
    usr = _usuario(env, "usa.e5a")
    monkeypatch.setattr(m3d_web, "env_of", lambda ctx: nullcontext(usr))
    assert c.get("/3d/admin/modelos").status_code == 403
    assert c.get("/3d/admin/modelos/novo").status_code == 403
    assert c.get(f"/3d/admin/modelos/{mid}").status_code == 403
    assert c.post(f"/3d/admin/modelos/{mid}/rascunho", json={"rascunho": {}}).status_code == 403
    assert c.post(f"/3d/admin/modelos/{mid}/publicar", json={}).status_code == 403
    assert "/3d/admin/modelos" not in c.get("/3d/modelos").text                           # sem o link
    cur = _curador(env, "cur.e5a")
    monkeypatch.setattr(m3d_web, "env_of", lambda ctx: nullcontext(cur))
    assert c.get("/3d/admin/modelos").status_code == 403                                  # Curador não publica da empresa
    assert c.post(f"/3d/admin/modelos/{mid}/publicar", json={}).status_code == 403
    assert "/3d/admin/modelos" not in c.get("/3d/modelos").text
    with pytest.raises(AccessError):
        K3.exigir_administrador(cur)


def test_lista_da_administracao_e_link_no_catalogo(web):
    c, env = web
    _novo(env, "Chaveiro da loja", "chaveiro_nome")
    pub = _novo(env, "Tag publicada", "tag_pet")["id"]
    K3.publicar(env, pub, 0)
    t = c.get("/3d/admin/modelos").text
    assert "Chaveiro da loja" in t and "Tag publicada" in t and "Novo modelo" in t
    t = c.get("/3d/admin/modelos?aba=publicado").text
    assert "Tag publicada" in t and "Chaveiro da loja" not in t
    assert 'href="/3d/admin/modelos"' in c.get("/3d/modelos").text                         # Administração no catálogo


def test_pacote_exporta_e_importa_como_rascunho_q5(web):
    import json

    c, env = web
    mid = _novo(env, "Medalhão do pacote", "medalhao_texto", "medalhao-pacote")["id"]
    K3.publicar(env, mid, 0)
    r = c.get(f"/3d/admin/pacote/exportar?ids={mid}")
    assert r.status_code == 200 and "attachment" in r.headers["content-disposition"]
    pacote = r.json()
    assert pacote["formato"] == "mooduo-3d-pacote" and pacote["modelos"][0]["codigo"] == "medalhao-pacote"
    corpo = json.dumps(pacote).encode()
    r = c.post("/3d/admin/pacote/importar", files={"arquivo": ("p.json", corpo, "application/json")}, follow_redirects=False)
    assert r.status_code == 303 and "erro=" in r.headers["location"]                     # código repetido
    r = c.post("/3d/admin/pacote/importar", files={"arquivo": ("p.json", corpo, "application/json")},
               data={"como_copia": "1"}, follow_redirects=False)
    assert r.status_code == 303 and "aviso=" in r.headers["location"]
    copia = env.conn.execute("SELECT id, estado, versao_publicada_id FROM m3d_modelo WHERE codigo = 'medalhao-pacote-copia'").fetchone()
    assert copia and copia[1] == "rascunho" and copia[2] is None                           # nada publicado
    ruim = {"formato": "mooduo-3d-pacote", "versao": 1, "modelos": [{"codigo": "ruim-1", "nome": "Ruim", "receita": {"schema": 1}}]}
    r = c.post("/3d/admin/pacote/importar", files={"arquivo": ("p.json", json.dumps(ruim).encode(), "application/json")},
               follow_redirects=False)
    assert "erro=" in r.headers["location"]
    assert not env.conn.execute("SELECT 1 FROM m3d_modelo WHERE codigo = 'ruim-1'").fetchone()
    with pytest.raises(DomainError):
        K3.ler_pacote(b"nao e json")
    with pytest.raises(DomainError):
        K3.ler_pacote(json.dumps({"formato": "outro", "versao": 1, "modelos": [{}]}).encode())



def test_pacote_com_codigo_repetido_nao_cria_copia_sem_pedir(web):
    import json

    c, env = web
    mid = _novo(env, "Modelo de referência", "medalhao_texto", "referencia-duplicata")["id"]
    K3.publicar(env, mid, 0)
    pacote = c.get(f"/3d/admin/pacote/exportar?ids={mid}").json()
    original = pacote["modelos"][0]
    pacote["modelos"] = [
        {**original, "codigo": "pacote-duplicata"},
        {**original, "codigo": "  PACOTE-DUPLICATA  "},
    ]
    arquivo = {"arquivo": ("p.json", json.dumps(pacote).encode(), "application/json")}
    r = c.post("/3d/admin/pacote/importar", files=arquivo, follow_redirects=False)
    assert r.status_code == 303 and "erro=" in r.headers["location"]
    assert "pacote-duplicata" in r.headers["location"]
    consulta = "SELECT codigo, estado FROM m3d_modelo WHERE codigo LIKE 'pacote-duplicata%' ORDER BY codigo"
    assert env.conn.execute(consulta).fetchall() == []

    r = c.post("/3d/admin/pacote/importar", files=arquivo, data={"como_copia": "1"}, follow_redirects=False)
    assert r.status_code == 303 and "aviso=" in r.headers["location"]
    assert env.conn.execute(consulta).fetchall() == [
        ("pacote-duplicata", "rascunho"),
        ("pacote-duplicata-copia", "rascunho"),
    ]


def test_a26_importar_recusa_pelo_content_length_antes_de_ler_o_corpo(web, monkeypatch):
    """A26: Content-Length acima do teto devolve 413 sem chamar o leitor do multipart."""
    from starlette.requests import Request

    from mooduo.web import m3d_web

    c, env = web
    chamadas = []
    original = Request.form

    async def vigia(self, *args, **kwargs):
        chamadas.append(1)
        return await original(self, *args, **kwargs)

    monkeypatch.setattr(Request, "form", vigia)
    r = c.post("/3d/admin/pacote/importar", content=b"x" * (m3d_web.PACOTE_CORPO_MAX + 1),
               headers={"content-type": "multipart/form-data; boundary=----x"})
    assert r.status_code == 413 and chamadas == []
    assert env.conn.execute("SELECT count(*) FROM m3d_modelo WHERE codigo LIKE 'a26-%'").fetchone()[0] == 0


def test_miniatura_do_modelo_no_catalogo(web, monkeypatch):
    c, env = web
    chamadas = []
    monkeypatch.setattr(E3, "apagar_do_disco_depois_do_commit", lambda e, a, k: chamadas.append((a, k)) or True)
    mid = _novo(env)["id"]
    K3.publicar(env, mid, 0)
    assert c.get(f"/3d/modelos/{mid}/miniatura").status_code == 404
    r = c.post(f"/3d/admin/modelos/{mid}/miniatura", content=_png(), headers={"Content-Type": "image/png"})
    assert r.status_code == 200 and "_apagar" not in r.json() and chamadas == []
    r = c.post(f"/3d/admin/modelos/{mid}/miniatura", content=_png(cor=(200, 30, 30)), headers={"Content-Type": "image/png"})
    assert r.status_code == 200, r.text
    assert len(chamadas) == 1 and chamadas[0][0] in ("banco", "disco")                     # A18, depois do commit
    img = c.get(f"/3d/modelos/{mid}/miniatura")
    assert img.status_code == 200 and img.content[8:12] == b"WEBP"
    assert f"/3d/modelos/{mid}/miniatura" in c.get("/3d/modelos").text


def test_construtor_js_regras_do_cliente():
    js = (ADDON / "static" / "construtor.js").read_text(encoding="utf-8")
    assert "setTimeout(salvar, 2500)" in js and "pagehide" in js                           # salvar ao parar de editar
    assert "/validar" in js and "/publicar" in js and "visor.miniatura()" in js
    assert "o-alert" not in js


# --------------------------------------------------------------------------- revisão de design do #364
def test_design_364_css_editor_e_miniatura():
    css = (ADDON / "static" / "mooduo_3d.css").read_text(encoding="utf-8")
    assert "\n.m3d-row .m3d-undo { justify-self: start; }" in css.replace("\r\n", "\n")          # fora da media query
    assert ".m3d-cp-nocenter .o-breadcrumb li:not(.active) { display: none; }" in css
    ed = (ADDON / "static" / "editor.js").read_text(encoding="utf-8")
    assert 'baixado: "o-badge-info"' in ed and 'rascunho: "o-badge-wait"' in ed and 'modelo_arquivado: "o-badge-muted"' in ed
    vis = (ADDON / "static" / "visor.js").read_text(encoding="utf-8")
    assert "grade.visible = false" in vis and "setFromObject(grupo)" in vis and "/ 0.84" in vis and "orb.raio * 1.2" in vis


def test_design_364_cor_da_situacao_no_editor(web):
    c, env = web
    m = _publicado(env, "placa-cor")
    p = _proj(env, m, "Cor", "baixado")
    t = c.get(f"/3d/projetos/{p.id}").text
    assert 'class="o-badge o-badge-info m3d-savestate"' in t



def test_extremos_dos_exemplos_geram_no_motor_pelo_node(tmp_path):
    """Os 5 exemplos passam na conferência dos extremos do construtor (o mesmo motor do navegador, em Node). Texto que
    não cabe com o texto mais longo é aviso (o editor já mostra ao cliente), não falha."""
    import json
    import shutil
    import subprocess

    from mooduo.addons.mooduo_3d import exemplos as X3

    node = shutil.which("node")
    if not node:
        pytest.skip("sem Node neste ambiente (o CI tem)")
    lote = [{"modelo": c, "receita": r, "casos": K3.casos_extremos(r)} for c, (_n, r) in X3.receitas_exemplo().items()]
    assert all(1 < len(x["casos"]) <= K3.EXTREMOS_MAX for x in lote)
    arq = tmp_path / "casos.json"
    arq.write_text(json.dumps(lote), encoding="utf-8")
    r = subprocess.run([node, str(ADDON / "motor" / "testes" / "construtor_extremos.mjs"), str(arq)], capture_output=True,
                       text=True, timeout=300, encoding="utf-8")
    assert r.returncode == 0, r.stderr[-800:]
    saida = json.loads(r.stdout.strip().splitlines()[-1])
    assert saida["ok"], saida["falhas"]
    assert saida["gerados"] == sum(len(x["casos"]) for x in lote)
    assert {a["codigo"] for a in saida["avisos"]} <= {"texto_nao_cabe", "letra_sem_desenho"}
