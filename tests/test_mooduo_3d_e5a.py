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
