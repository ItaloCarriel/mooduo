"""Personalizador 3D, acabamentos do editor (parecer E2/E3 do Design, revisão do #362 R1–R7 e Arquiteto A11–A17).

Textos finais, cadeado no lugar certo do ajuste salvo, acentos em todas as fontes, limpeza do cache de compressão,
contagem e filtro das abas no banco e miniatura que só sai quando nada mais usa o arquivo.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess

import pytest

from mooduo.addons.mooduo_3d import editor as E3
from mooduo.orm import AccessError
from mooduo.orm.domain import Filter
from tests.test_mooduo_3d_e4b import _png, _proj
from tests.test_mooduo_3d_editor import ADDON, _publicado, _usuario, web  # noqa: F401  (fixture web)

JS = (ADDON / "static" / "editor.js").read_text(encoding="utf-8")
TPL = ADDON.parents[1] / "web" / "templates"


# --------------------------------------------------------------------------- textos e tela (Design)
def test_todo_codigo_de_erro_do_motor_tem_texto_final_no_editor():
    # Tabela 1b do parecer E2/E3: os códigos que chegam a quem personaliza (os de receita inválida são do autor do modelo).
    tela = ["texto_nao_cabe", "letra_sem_desenho", "triangulos_demais", "caixa_grande_demais", "imagem_obrigatoria",
            "imagem_ausente", "valor_fora_do_limite", "medida_fora_do_limite", "texto_longo_demais", "valor_obrigatorio",
            "valor_invalido", "fonte_indisponivel", "malha_vazia", "medida_incoerente", "falha_geometria"]
    faltam = [k for k in tela if f'"{k}"' not in JS and f"{k}:" not in JS]
    assert not faltam, faltam
    assert "Modelo pesado: a prévia agora é pelo botão Gerar" in JS
    assert "Prévia desatualizada" in (TPL / "m3d_editor.html").read_text(encoding="utf-8")
    assert "linhaDoCodigo" in JS and "data-foco" in JS                    # código só na linha técnica; campo vira link


def test_editor_cabecalho_sem_sem_categoria_e_de_quem_e_o_projeto(web, monkeypatch):
    from contextlib import nullcontext

    from mooduo.web import m3d_web

    c, env = web
    m = _publicado(env, "placa-dono")
    meu = _proj(env, m, "Meu")
    usr = _usuario(env, "usa.dono")
    dela = _proj(usr, m, "Chaveiro dela", "rascunho")
    html = c.get(f"/3d/projetos/{meu.id}").text
    assert "Sem categoria" not in html and " · de " not in html            # R7; R3 só no projeto de outra pessoa
    assert " · de Usuária 3D" in c.get(f"/3d/projetos/{dela.id}").text    # R3
    monkeypatch.setattr(m3d_web, "env_of", lambda ctx: nullcontext(usr))
    assert " · de " not in c.get(f"/3d/projetos/{dela.id}").text          # a dona vê o próprio sem "de"


def test_novo_ajuste_com_para_quem_vale_e_erro_dentro_do_form(web, monkeypatch):
    from contextlib import nullcontext

    from mooduo.web import m3d_web

    c, env = web
    m = _publicado(env, "placa-ajuste")
    html = c.get(f"/3d/editor/{m.id}").text
    assert ">Novo ajuste</button>" in html and "Para quem vale" in html
    assert html.count('name="__preset_escopo"') == 3 and 'id="m3d-preset-err"' in html
    assert "f-preset-cadeado" not in html and "f-preset-escopo" not in html   # o cadeado vem do "para quem"
    assert 'id="m3d-autotag" hidden' in html and "250 ms" not in html        # sem title de 250 ms
    assert "Bebas Neue só tem letras maiúsculas" in html
    E3.salvar_ajuste(env, E3.modelo_editor(env, m.id), {"nome": "Casa", "valores": {}, "escopo": "padrao", "bloqueado": True})
    assert "este troca “Casa”" in c.get(f"/3d/editor/{m.id}").text
    usr = _usuario(env, "usa.ajuste")
    monkeypatch.setattr(m3d_web, "env_of", lambda ctx: nullcontext(usr))
    html = c.get(f"/3d/editor/{m.id}").text
    assert "Para quem vale" not in html and 'id="m3d-preset-err"' in html
    assert 'bloqueado: escopo !== "meu"' in JS
    assert '.m3d-f-err:not(#m3d-preset-err)' in JS                            # limpar erros de campo não apaga o do ajuste                                # só empresa e padrão levam cadeado


def test_vazios_com_icone_e_migalhas(web):
    c, env = web
    html = c.get("/3d").text
    assert "m3d-empty-ico" in html and "Nenhum projeto ainda" in html and "o-btn-lg" in html   # R1
    m = _publicado(env, "placa-vazio")
    p = _proj(env, m, "Uma")
    aba = c.get("/3d/projetos?aba=baixados").text
    assert "Nenhum projeto baixado" in aba and "m3d-empty-ico" in aba
    exp = c.get(f"/3d/projetos/{p.id}/exportar").text
    trilha = exp[exp.index("o-breadcrumb"):][:400]
    assert '<a href="/3d/projetos">Projetos</a>' in trilha and "Catálogo de modelos" not in trilha   # R5
    assert "feito para o Bambu Studio" in exp and "conferid" not in exp                          # A11
    cat = c.get("/3d/modelos").text                                                              # R4
    assert "Projetos</a>" not in cat[cat.index("o-breadcrumb"):][:300]


# --------------------------------------------------------------------------- acentos (parecer E2/E3)
def test_acentos_em_todas_as_fontes():
    node = shutil.which("node")
    if not node:
        pytest.skip("sem Node neste ambiente (o CI tem)")
    r = subprocess.run([node, str(ADDON / "motor" / "testes" / "acentos_fontes.mjs")], capture_output=True, text=True,
                       timeout=120)
    assert r.returncode == 0, r.stderr
    saida = json.loads(r.stdout.strip().splitlines()[-1])
    assert saida["ok"], saida
    assert len(saida["fontes"]) == 8


# --------------------------------------------------------------------------- compressão (A12, A13, A14)
def test_testes_sem_pre_compressao_em_segundo_plano():
    assert os.environ.get("MOODUO_3D_SEM_PRE_COMPRESSAO")                   # A14 (conftest)


def test_pre_comprimir_apaga_so_chaves_antigas(tmp_path, monkeypatch):
    monkeypatch.setenv("MOODUO_3D_COMPRIMIDOS", str(tmp_path))
    atual = E3.chave_arquivos()
    velha = re.sub(r"[0-9a-f]{12}$", "0" * 12, atual)
    assert velha != atual and E3.RE_CHAVE.match(atual)
    (tmp_path / velha / "motor").mkdir(parents=True)
    (tmp_path / velha / "motor" / "worker.js.br").write_bytes(b"x")
    (tmp_path / "outra-coisa").mkdir()
    (tmp_path / "leia.txt").write_text("fica")
    feitos = E3.pre_comprimir_tudo()
    assert feitos["chaves_apagadas"] == 1
    assert not (tmp_path / velha).exists() and (tmp_path / atual).is_dir()
    assert (tmp_path / "outra-coisa").is_dir() and (tmp_path / "leia.txt").read_text() == "fica"


def test_disco_sem_escrita_serve_sem_compressao(tmp_path, monkeypatch):
    monkeypatch.setenv("MOODUO_3D_COMPRIMIDOS", str(tmp_path / "nao"))

    def falha(*_a, **_k):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(E3, "_gravar_atomico", falha)
    alvo = next(p for p in E3._arquivos_servidos() if p.name == "editor.js")
    assert E3.versao_comprimida(alvo, "br, gzip") == (alvo, None)          # A13: sem 500


def test_arquivo_do_motor_com_cache_quebrado_responde_200(web, tmp_path, monkeypatch):
    c, _env = web
    monkeypatch.setenv("MOODUO_3D_COMPRIMIDOS", str(tmp_path / "ro"))

    def falha(*_a, **_k):
        raise PermissionError(13, "Permission denied")
    monkeypatch.setattr(E3, "_gravar_atomico", falha)
    r = c.get(f"/3d/static/{E3.chave_arquivos()}/editor.js", headers={"Accept-Encoding": "br"})
    assert r.status_code == 200 and "content-encoding" not in {k.lower() for k in r.headers}


# --------------------------------------------------------------------------- banco (A15, A16, A17)
def test_exportacao_d27_por_subconsulta(web):
    _c, env = web
    m = _publicado(env, "placa-a15")
    p = _proj(env, m, "Do admin")
    usr = _usuario(env, "usa.a15")
    assert "m3d_projeto p WHERE p.usuario_id" in repr(usr["m3d.exportacao"]._rule_domain())   # A15: subconsulta
    linha = {"projeto_id": str(p.id), "versao_id": str(p.versao_id), "formato": "stl"}
    env["m3d.exportacao"].create(linha)
    assert usr["m3d.exportacao"].search_count(Filter.TRUE) == 0                     # não vê a exportação do projeto alheio
    with pytest.raises(AccessError):
        usr["m3d.exportacao"].create_batch([linha])
    with pytest.raises(AccessError):
        usr["m3d.exportacao"].create_batch([{**linha, "projeto_id": "nao-e-uuid"}])
    dela = _proj(usr, m, "Dela")
    usr["m3d.exportacao"].create_batch([{**linha, "projeto_id": str(dela.id)}])
    assert usr["m3d.exportacao"].search_count(Filter.TRUE) == 1


def test_aba_arquivados_filtra_no_banco_alem_do_teto(web, monkeypatch):
    _c, env = web
    vivo = _publicado(env, "placa-viva")
    arq = _publicado(env, "placa-sai")
    _proj(env, arq, "Do arquivado")
    for k in range(3):
        _proj(env, vivo, f"Viva {k}")
    arq.write({"estado": "arquivado"})
    monkeypatch.setattr(E3, "ITENS_MAX", 1)                                # A16: o teto não esconde o arquivado
    p = E3.painel_projetos(env, aba="arquivados")
    assert p["aba"] == "arquivados" and [i["nome"] for i in p["itens"]] == ["Do arquivado"]
    s = E3.painel_projetos(env, aba="salvos")
    assert len(s["itens"]) == 1 and s["itens"][0]["nome"].startswith("Viva")
    assert s["contagem"]["salvos"] == 3 and s["contagem"]["arquivados"] == 1


def test_miniatura_trocada_fica_se_um_ativo_ou_exportacao_usa_o_arquivo(web):
    c, env = web
    m = _publicado(env, "placa-a17")
    p = _proj(env, m, "Com ativo")
    assert c.post(f"/3d/projetos/{p.id}/miniatura", content=_png()).status_code == 200
    antes = E3.projeto(env, p.id).miniatura_arquivo_id
    env.conn.execute("""INSERT INTO m3d_ativo (id, company_id, arquivo_id, tipo, nome)
                        VALUES (gen_random_uuid(), %s, %s, 'imagem', 'mesmo conteúdo')""", (env.company_id, str(antes)))
    assert c.post(f"/3d/projetos/{p.id}/miniatura", content=_png(cor=(10, 10, 200))).status_code == 200
    assert env.conn.execute("SELECT count(*) FROM msg_arquivo WHERE id = %s", (str(antes),)).fetchone()[0] == 1
    segunda = E3.projeto(env, p.id).miniatura_arquivo_id
    env["m3d.exportacao"].create({"projeto_id": str(p.id), "versao_id": str(p.versao_id), "formato": "stl",
                                  "arquivo_id": str(segunda)})
    assert c.post(f"/3d/projetos/{p.id}/miniatura", content=_png(cor=(200, 200, 10))).status_code == 200
    assert env.conn.execute("SELECT count(*) FROM msg_arquivo WHERE id = %s", (str(segunda),)).fetchone()[0] == 1
