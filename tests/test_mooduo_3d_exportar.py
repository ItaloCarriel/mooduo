"""Personalizador 3D, etapa E4a: exportação (STL, OBJ e 3MF), limites D15/D26 e arquivos pré-comprimidos.

* Os exportadores rodam no navegador (worker); o teste de unidade em Node (motor/testes/exportar_unidade.mjs) monta a
  placa de nome em 2 cores e confere a estrutura de cada formato e o limite de tamanho.
* O servidor registra a exportação (m3d_exportacao, D5: só metadados e hash), recusa o que o motor não deixaria sair
  e passa o projeto a "Baixado".
* /3d/motor e /3d/static servem .br/.gz conforme o Accept-Encoding, com Content-Encoding e Vary.
"""

from __future__ import annotations

import gzip
import json
import shutil
import subprocess
import uuid
from contextlib import nullcontext

import pytest

from mooduo.addons.mooduo_3d import editor as E3
from mooduo.addons.mooduo_3d import receitas as R
from tests.test_mooduo_3d_editor import ADDON, _publicado, _usuario, web  # noqa: F401  (fixture web)

SHA = "ab" * 32


def _projeto(c, env, codigo="placa-e4a", valores=None):
    m = _publicado(env, codigo)
    r = c.post("/3d/projetos", json={"modelo_id": str(m.id), "nome": "Placa da Ana", "valores": valores or {"nome": "Ana"}})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def _corpo(**kw):
    base = {"formato": "3mf", "partes": 2, "triangulos": 932, "bytes": 9680, "sha256": SHA,
            "medidas_mm": [60, 20, 4.2], "valores": {"nome": "Ana"}}
    return base | kw


# --------------------------------------------------------------------------- exportadores (Node)
def test_exportadores_pelo_teste_de_unidade(tmp_path):
    node = shutil.which("node")
    if not node:
        pytest.skip("sem Node neste ambiente (o CI tem)")
    r = subprocess.run([node, str(ADDON / "motor" / "testes" / "exportar_unidade.mjs"), "--saida", str(tmp_path)],
                       capture_output=True, text=True, timeout=180, encoding="utf-8")
    assert r.returncode == 0, (r.stdout[-1500:], r.stderr[-800:])
    saida = json.loads(r.stdout.strip().splitlines()[-1])
    assert saida["ok"], saida["falhas"]
    assert {"3mf_zip", "3mf_tipos", "3mf_rels", "3mf_cores", "3mf_manifold", "stl", "stl_zip", "obj", "limite"} <= set(saida["contagem"])
    assert {p.name for p in tmp_path.iterdir()} == {f"placa-de-nome-ana-60mm.{e}" for e in ("3mf", "stl", "zip", "obj")}


# --------------------------------------------------------------------------- D15/A2 e D26 do lado do servidor
def test_limites_efetivos_espelham_o_motor():
    L = R.esquema()["limites"]
    assert (L["partes_exportaveis_max"], L["partes_max"]) == (4, 8)
    assert R.caixa_efetiva({}) == L["caixa_padrao_mm"] == [250, 250, 250]
    assert R.caixa_efetiva({"limites": {"caixa_max_mm": [100, 100, 50]}}) == [100, 100, 50]
    assert R.caixa_efetiva({}, {"caixa_max_mm": [300, 300, 300]}) == [300, 300, 300]
    assert R.caixa_efetiva({}, {"caixa_max_mm": [400, 400, 400]}) == [350, 350, 350]          # teto 350
    assert R.caixa_efetiva({"limites": {"caixa_max_mm": [200, 200, 200]}}, {"caixa_max_mm": [150, 300, 300]}) == [150, 200, 200]
    assert R.triangulos_efetivo({}) == 200000 and R.triangulos_efetivo({"limites": {"triangulos_max": 1000}}) == 1000


def test_limite_da_empresa_lido_da_configuracao(web):
    _c, env = web
    assert E3.limites_empresa(env) is None
    env.conn.execute("INSERT INTO settings_value (id, company_id, key, value, hlc) VALUES (%s, %s, %s, %s::jsonb, %s)",
                     (str(uuid.uuid4()), env.company_id, E3.CHAVE_CAIXA, json.dumps(300), "0000000000000-0000-teste"))
    assert E3.limites_empresa(env) == {"caixa_max_mm": [300.0, 300.0, 300.0]}
    env.conn.execute("UPDATE settings_value SET value = %s::jsonb WHERE key = %s", (json.dumps([300, 280, "x"]), E3.CHAVE_CAIXA))
    assert E3.limites_empresa(env) is None                                                  # inválido: ignora


# --------------------------------------------------------------------------- rotas da exportação
def test_tela_de_exportacao_e_botao_baixar_no_editor(web):
    c, env = web
    pid = _projeto(c, env)
    html = c.get(f"/3d/projetos/{pid}").text
    assert 'id="m3d-baixar"' in html and "próxima etapa" not in html
    r = c.get(f"/3d/projetos/{pid}/exportar")
    assert r.status_code == 200
    t = r.text
    assert "Baixar para imprimir" in t and "/exportar.js" in t and 'value="3mf" checked' in t and 'value="zip"' in t
    boot = json.loads(t.split('id="m3d-dados">', 1)[1].split("</" + "script>", 1)[0])
    assert boot["urls"]["registrar"] == f"/3d/projetos/{pid}/exportacoes" and boot["caixa_mm"] == [250, 250, 250]
    assert boot["valores"]["nome"] == "Ana" and boot["limites_empresa"] is None
    assert c.get(f"/3d/projetos/{uuid.uuid4()}/exportar").status_code == 404
    k = E3.chave_arquivos()
    assert c.get(f"/3d/static/{k}/exportar.js").status_code == 200 and c.get(f"/3d/motor/{k}/exportar.js").status_code == 200


def test_registrar_exportacao_grava_metadados_e_passa_a_baixado(web):
    c, env = web
    pid = _projeto(c, env)
    r = c.post(f"/3d/projetos/{pid}/exportacoes", json=_corpo())
    assert r.status_code == 200 and r.json()["estado"] == "baixado" and r.json()["estado_rotulo"] == "Baixado", r.text
    row = env.conn.execute("""SELECT formato, partes, triangulos, bytes, sha256, valores_hash, motor_versao, gerado_por
                                FROM m3d_exportacao WHERE projeto_id = %s""", (pid,)).fetchone()
    assert row[:5] == ("3mf", 2, 932, 9680, SHA) and row[6] == R.motor_versao() and row[7] is not None
    p = env["m3d.projeto"].browse([pid])
    assert row[5] == E3.hash_valores(p.valores) and p.estado == "baixado"
    for fmt in ("stl", "zip", "obj"):
        assert c.post(f"/3d/projetos/{pid}/exportacoes", json=_corpo(formato=fmt)).status_code == 200
    assert [e["formato"] for e in E3.exportacoes(env, pid)][:1] and len(E3.exportacoes(env, pid)) == 4
    assert "Baixado" in c.get("/3d/projetos").text and "Já baixado 4 vezes" in c.get(f"/3d/projetos/{pid}/exportar").text
    # editar volta a Salvo (Design, rev. 1.1)
    assert c.post(f"/3d/projetos/{pid}", json={"nome": "Placa", "valores": {"nome": "Bia"}}).json()["estado"] == "salvo"


@pytest.mark.parametrize(("campo", "valor"), [("formato", "gltf"), ("partes", 3), ("partes", 0), ("triangulos", 200001),
                                              ("triangulos", "932"), ("bytes", 60 * 1024 * 1024), ("sha256", "xyz"),
                                              ("medidas_mm", [60, 20]), ("medidas_mm", [251, 20, 4])])
def test_registrar_recusa_o_que_o_motor_nao_deixaria_sair(web, campo, valor):
    c, env = web
    pid = _projeto(c, env, "placa-e4a-" + campo)
    r = c.post(f"/3d/projetos/{pid}/exportacoes", json=_corpo(**{campo: valor}))
    assert r.status_code == 422, (campo, valor, r.text)
    assert r.json()["erros"][0]["chave"] == campo
    assert env.conn.execute("SELECT count(*) FROM m3d_exportacao WHERE projeto_id = %s", (pid,)).fetchone()[0] == 0
    assert env["m3d.projeto"].browse([pid]).estado == "salvo"


def test_registrar_respeita_o_limite_da_empresa_d26(web, monkeypatch):
    c, env = web
    pid = _projeto(c, env)
    monkeypatch.setattr(E3, "limites_empresa", lambda env: {"caixa_max_mm": [40, 40, 40]})
    r = c.post(f"/3d/projetos/{pid}/exportacoes", json=_corpo())
    assert r.status_code == 422 and r.json()["erros"][0]["codigo"] == "caixa_grande_demais"
    assert r.json()["erros"][0]["valores"]["max_mm"] == [40, 40, 40]
    assert c.post(f"/3d/projetos/{pid}/exportacoes", json=_corpo(medidas_mm=[36, 20, 4.2])).status_code == 200
    boot = c.get(f"/3d/projetos/{pid}/exportar").text
    assert '"caixa_mm": [40, 40, 40]' in boot and '"limites_empresa": {"caixa_max_mm": [40, 40, 40]}' in boot


def test_d27_no_modelo_da_exportacao(web):
    """A3 do #361: m3d.exportacao segue a regra do projeto no ORM (MCP e rotas futuras), não só pela rota."""
    from mooduo.orm import AccessError
    from mooduo.orm.domain import Filter

    c, env = web
    pid = _projeto(c, env)
    assert c.post(f"/3d/projetos/{pid}/exportacoes", json=_corpo()).json()["ok"]
    assert env["m3d.exportacao"].search_count(Filter.eq("projeto_id", pid)) == 1           # Administrador vê
    usr = _usuario(env, "use.m3d.exp")
    assert usr["m3d.exportacao"].search_count(Filter.eq("projeto_id", pid)) == 0           # outro usuário não vê
    proj = env["m3d.projeto"].browse([pid])
    with pytest.raises(AccessError):
        usr["m3d.exportacao"].create({"projeto_id": pid, "versao_id": str(proj.versao_id), "formato": "stl",
                                      "triangulos": 1, "partes": 1, "bytes": 134, "sha256": SHA})


def test_registrar_segue_a_regra_dos_projetos_e_o_encomendado(web, monkeypatch):
    from mooduo.web import m3d_web

    c, env = web
    pid = _projeto(c, env)
    usr = _usuario(env, "use.m3d")
    monkeypatch.setattr(m3d_web, "env_of", lambda ctx: nullcontext(usr))
    assert c.post(f"/3d/projetos/{pid}/exportacoes", json=_corpo()).status_code == 404     # D27: projeto de outra pessoa
    assert c.get(f"/3d/projetos/{pid}/exportar").status_code == 404
    monkeypatch.setattr(m3d_web, "env_of", lambda ctx: nullcontext(env))
    env.conn.execute("UPDATE m3d_projeto SET estado = 'encomendado' WHERE id = %s", (pid,))
    assert c.post(f"/3d/projetos/{pid}/exportacoes", json=_corpo()).status_code == 400


# --------------------------------------------------------------------------- pré-compressão
def test_codificacoes_aceitas():
    assert E3.codificacoes_aceitas("gzip, deflate, br, zstd") == ["br", "gzip"]
    assert E3.codificacoes_aceitas("gzip;q=1.0, br;q=0") == ["gzip"]
    assert E3.codificacoes_aceitas("identity") == [] and E3.codificacoes_aceitas("") == []
    assert E3.codificacoes_aceitas("*") == ["br", "gzip"] and E3.codificacoes_aceitas("*;q=0, gzip") == ["gzip"]
    assert E3.codificacoes_aceitas("BR;q=0.5") == ["br"] and E3.codificacoes_aceitas("br;q=x") == []


def test_motor_e_tela_saem_pre_comprimidos_com_vary(web, tmp_path, monkeypatch):
    import brotli

    monkeypatch.setenv("MOODUO_3D_COMPRIMIDOS", str(tmp_path))
    c, _env = web
    k = E3.chave_arquivos()
    for url, arq in ((f"/3d/motor/{k}/vendor/manifold.wasm", ADDON / "motor" / "vendor" / "manifold.wasm"),
                     (f"/3d/motor/{k}/vendor/three.module.min.js", ADDON / "motor" / "vendor" / "three.module.min.js"),
                     (f"/3d/motor/{k}/fontes/Inter-Bold.ttf", ADDON / "motor" / "fontes" / "Inter-Bold.ttf"),
                     (f"/3d/static/{k}/editor.js", ADDON / "static" / "editor.js"),
                     (f"/3d/static/{k}/mooduo_3d.css", ADDON / "static" / "mooduo_3d.css")):
        original = arq.read_bytes()
        br = c.get(url, headers={"Accept-Encoding": "gzip, br"})
        assert br.status_code == 200 and br.headers["content-encoding"] == "br" and "Accept-Encoding" in br.headers["vary"], url
        assert br.content == original and "immutable" in br.headers["cache-control"]        # o cliente descomprime
        assert int(br.headers["content-length"]) < len(original)
        gz = c.get(url, headers={"Accept-Encoding": "gzip"})
        assert gz.headers["content-encoding"] == "gzip" and gz.content == original and "Accept-Encoding" in gz.headers["vary"]
        nada = c.get(url, headers={"Accept-Encoding": "identity"})
        assert "content-encoding" not in nada.headers and nada.content == original and "Accept-Encoding" in nada.headers["vary"]
    # gerados na primeira requisição e guardados em disco por chave
    br_wasm = tmp_path / k / "motor" / "vendor" / "manifold.wasm.br"
    gz_wasm = tmp_path / k / "motor" / "vendor" / "manifold.wasm.gz"
    assert brotli.decompress(br_wasm.read_bytes()) == (ADDON / "motor" / "vendor" / "manifold.wasm").read_bytes()
    assert gzip.decompress(gz_wasm.read_bytes()) == (ADDON / "motor" / "vendor" / "manifold.wasm").read_bytes()
    antes = br_wasm.stat().st_mtime_ns
    c.get(f"/3d/motor/{k}/vendor/manifold.wasm", headers={"Accept-Encoding": "br"})
    assert br_wasm.stat().st_mtime_ns == antes                                              # não comprime de novo


def test_corrida_na_primeira_compressao_b1(tmp_path, monkeypatch):
    """B1 do #361: 8 threads pedindo o mesmo .wasm com a pasta vazia, todas recebem o arquivo e nenhum .tmp sobra."""
    from concurrent.futures import ThreadPoolExecutor

    monkeypatch.setenv("MOODUO_3D_COMPRIMIDOS", str(tmp_path))
    alvo = ADDON / "motor" / "vendor" / "opentype.min.mjs"
    with ThreadPoolExecutor(8) as ex:
        res = list(ex.map(lambda _: E3.versao_comprimida(alvo, "gzip"), range(8)))
    assert all(cod == "gzip" and p.is_file() for p, cod in res)
    assert gzip.decompress(res[0][0].read_bytes()) == alvo.read_bytes()
    assert not list(tmp_path.rglob("*.tmp"))


def test_pasta_dos_comprimidos_fica_no_servico(tmp_path, monkeypatch):
    """A2 do #361: sem a variável, a pasta fica nos dados do nó, nunca no /tmp compartilhado."""
    import tempfile

    monkeypatch.delenv("MOODUO_3D_COMPRIMIDOS", raising=False)
    monkeypatch.setenv("MOODUO_DATA_DIR", str(tmp_path))
    p = E3.pasta_comprimidos()
    assert p == tmp_path / "mooduo_3d" / "comprimidos" and p.is_dir()
    assert not str(p).startswith(tempfile.gettempdir().rstrip("/") + "/mooduo_3d")


def test_brotli_declarado_e_texto_sem_prometer_orca():
    req = (ADDON.parents[2] / "requirements.txt").read_text(encoding="utf-8")
    assert any(linha.startswith("brotli") for linha in req.splitlines())
    tela = (ADDON.parents[1] / "web" / "templates" / "m3d_exportar.html").read_text(encoding="utf-8")
    assert "OrcaSlicer" not in tela and "Bambu Studio" in tela


def test_tela_de_exportacao_pelo_teste_de_unidade():
    """A7/A10 do #361: estouro na geração inicial sem regenerar sozinho e nova tentativa do registro."""
    node = shutil.which("node")
    if not node:
        pytest.skip("sem Node neste ambiente (o CI tem)")
    r = subprocess.run([node, str(ADDON / "motor" / "testes" / "exportar_tela_unidade.mjs")], capture_output=True,
                       text=True, timeout=180, encoding="utf-8")
    assert r.returncode == 0, r.stderr[-800:]
    saida = json.loads(r.stdout.strip().splitlines()[-1])
    assert saida["ok"], saida["cenarios"]
    assert set(saida["cenarios"]) == {"estouro_inicial", "estouro_exportacao", "registro"}


def test_pre_comprimir_tudo_no_build(tmp_path, monkeypatch):
    monkeypatch.setenv("MOODUO_3D_COMPRIMIDOS", str(tmp_path))
    feitos = E3.pre_comprimir_tudo()
    assert feitos["br"] >= 10 and feitos["gzip"] >= 10
    assert (tmp_path / E3.chave_arquivos() / "motor" / "worker.js.br").is_file()
