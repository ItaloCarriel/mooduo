"""Personalizador 3D (mooduo_3d), etapa E2: receita v1 — esquema, validador Python, avaliador de expressões e o motor JS.

* A mesma bateria de expressões roda no Python (aqui) e no JS (motor/testes/rodar.mjs, chamado pelo Node).
* O corpo de receitas inválidas e um fuzz de receitas quebradas dão a mesma lista de códigos nos dois lados.
* Testes de ouro (hash, volume, caixa, triângulos e malha fechada) das receitas de exemplo, no motor JS.
* Limites recusados nos dois lados (valor fora da faixa, texto longo, triângulos e caixa máxima no motor).
* A versão do modelo só grava receita válida e guarda o hash e as versões do esquema e do motor.
Dados sintéticos; nada sai da máquina.
"""

from __future__ import annotations

import copy
import json
import os
import random
import re
import shutil
import subprocess

import pytest

from mooduo.addons.mooduo_3d import expressoes as X
from mooduo.addons.mooduo_3d import planos as P3
from mooduo.addons.mooduo_3d import receitas as R
from mooduo.orm import DomainError

MOTOR = R.ARQUIVO_ESQUEMA.parent
TESTES = MOTOR / "testes"
EXEMPLOS = MOTOR.parent / "receitas_exemplo"


def _ler(p):
    return json.loads(p.read_text(encoding="utf-8"))


def _exemplos() -> dict[str, dict]:
    out = {p.stem: _ler(p) for p in sorted(EXEMPLOS.glob("*.json"))}
    out["todas_operacoes"] = _ler(TESTES / "receita_todas_operacoes.json")
    return out


def _codigos(receita) -> list[str]:
    return [e["codigo"] for e in R.validar_receita(receita)]


# --------------------------------------------------------------------------- expressões
def test_bateria_de_expressoes_no_python():
    bat = _ler(TESTES / "expressoes_casos.json")
    assert len(bat["casos"]) >= 60
    falhas = []
    for c in bat["casos"]:
        try:
            v = X.avaliar(c["expr"], bat["valores"])
            if "erro" in c or v != c["valor"]:
                falhas.append((c["expr"], c.get("erro", c.get("valor")), v))
        except X.ErroExpressao as ex:
            if ex.codigo != c.get("erro"):
                falhas.append((c["expr"], c.get("erro", c.get("valor")), ex.codigo))
    assert falhas == []


def test_expressoes_sem_eval_nem_exec():
    for arq in ("expressoes.py", "receitas.py"):
        src = (MOTOR.parent / arq).read_text(encoding="utf-8")
        assert not re.search(r"\beval\s*\(|\bexec\s*\(|__import__|(?<!re\.)\bcompile\s*\(", src), arq
    for arq in ("expressoes.js", "receita.js", "interpretador.js", "malha.js"):
        src = (MOTOR / arq).read_text(encoding="utf-8")
        assert not re.search(r"\beval\s*\(|new Function|Function\(", src), arq
    assert X.referencias(X.compilar("max($a, $b * 2) - $a")) == ["a", "b"]


# --------------------------------------------------------------------------- esquema
def test_esquema_fechado_com_as_12_operacoes_e_os_limites_do_plano():
    e = R.esquema()
    assert e["schema"] == 1 and R.motor_versao() == e["motor_versao"]
    assert set(e["operacoes"]) == {"mover", "girar", "escalar", "espelhar", "unir", "subtrair", "intersectar", "furo",
                                   "argola", "relevo_texto", "relevo_imagem", "borda"}
    assert set(e["formas"]) == {"caixa", "cilindro", "esfera", "poligono_regular", "placa_arredondada", "estrela", "coracao",
                                "texto", "contorno_de_imagem", "modelo_base"}
    assert set(e["tipos_parametro"]) == {"numero", "inteiro", "texto", "cor", "escolha", "booleano", "fonte", "imagem", "forma"}
    L = e["limites"]
    assert (L["triangulos_padrao"], L["triangulos_teto"], L["caixa_teto_mm"]) == (200000, 500000, 250)   # §5.7
    assert (L["partes_exportaveis_max"], L["partes_max"]) == (4, 8)   # D15/A2: 4 partes/cores no arquivo (AMS), 8 no total
    assert L["texto_escala_min"] == 0.5 and L["caixa_teto_empresa_mm"] == 350   # D26: empresa sobe até 350


def test_limites_partes_e_gancho_limites_empresa_d26():
    r = _exemplos()["placa_nome"]
    cinco = dict(r, partes=[{"id": f"p{i}", "cor": "#FFFFFF", "forma": {"tipo": "caixa", "largura": 5, "profundidade": 5,
                                                                        "altura": 2}} for i in range(5)])
    assert any(e["codigo"] == "limite_excedido" and e["valores"]["campo"] == "partes_exportaveis" for e in R.validar_receita(cinco))
    # A2: auxiliares contam no total (8) e não nas exportáveis (4)
    caixa = {"tipo": "caixa", "largura": 5, "profundidade": 5, "altura": 2}
    exp4 = [{"id": f"p{i}", "cor": "#FFFFFF", "forma": caixa} for i in range(4)]
    aux = [{"id": f"a{i}", "auxiliar": True, "forma": caixa} for i in range(5)]
    codigos = lambda partes: {e["valores"].get("campo") for e in R.validar_receita(dict(r, partes=partes))    # noqa: E731
                              if e["codigo"] == "limite_excedido"}
    assert codigos(exp4 + aux[:4]) == set()                       # 4 exportáveis + 4 auxiliares = 8: passa
    assert codigos(exp4 + aux) == {"partes"}                      # 9 no total
    assert codigos(exp4[:1] + aux[:4]) == set()
    grande = dict(r, limites={"caixa_max_mm": [300, 300, 300]})
    assert [e["codigo"] for e in R.validar_receita(grande)] == ["limite_acima_do_teto"]     # sem empresa: 250
    assert R.validar_receita(grande, {"caixa_max_mm": [350, 350, 350]}) == []                # empresa sobe até 350
    assert R.validar_receita(grande, {"caixa_max_mm": [280, 280, 280]}) == []                # empresa menor não invalida (A1)
    assert R.teto_caixa(R.esquema()["limites"], {"caixa_max_mm": [280, 280, 280]}) == [280, 280, 280]   # baixa na geração
    alto = dict(r, limites={"caixa_max_mm": [349, 349, 360]})
    assert R.validar_receita(alto, {"caixa_max_mm": [400, 400, 400]})[0]["codigo"] == "limite_acima_do_teto"   # teto 350
    assert R.teto_caixa(R.esquema()["limites"]) == [250, 250, 250]
    tri = dict(r, limites={"triangulos_max": 300000})
    assert R.validar_receita(tri) == [] and R.validar_receita(tri, {"triangulos_max": 100000}) == []
    assert R.teto_triangulos(R.esquema()["limites"], {"triangulos_max": 100000}) == 100000


def test_inteiro_gigante_na_expressao_vira_erro_padronizado():
    with pytest.raises(X.ErroExpressao) as e:
        X.avaliar("$a + 1", {"a": 10**400})
    assert e.value.codigo == "parametro_desconhecido"


def test_receitas_de_exemplo_validas():
    ex = _exemplos()
    assert {"placa_nome", "chaveiro_nome", "enfeite_natal", "medalhao_texto", "tag_pet"} <= set(ex)
    for nome, r in ex.items():
        assert R.validar_receita(r) == [], nome
        for p in r["parametros"]:
            assert p["ajuda"].strip()                                   # todo campo tem ajuda


def test_corpo_de_receitas_invalidas_no_python():
    corpo = _ler(TESTES / "receitas_invalidas.json")
    assert R.validar_receita(corpo["base"]) == []
    assert len(corpo["casos"]) >= 50
    faltou = [(c["nome"], c["espera"], cods) for c in corpo["casos"] if c["espera"] not in (cods := _codigos(c["receita"]))]
    assert faltou == []


def test_formato_comum_de_erro_e_excecao_de_dominio():
    erros = R.validar_receita({"schema": 1, "partes": [{"id": "a", "cor": "#FFFFFF", "forma": {"tipo": "caixa"}}]})
    assert erros and all(set(e) == {"chave", "parte", "operacao", "codigo", "mensagem", "valores"} for e in erros)
    assert {e["valores"]["campo"] for e in erros} == {"partes[0].forma.largura", "partes[0].forma.profundidade",
                                                      "partes[0].forma.altura"}
    assert all(e["parte"] == "a" for e in erros)
    with pytest.raises(DomainError) as exc:
        R.exigir_receita_valida({"schema": 1})
    assert exc.value.erros[0]["codigo"] == "campo_obrigatorio"


def test_hash_da_receita_estavel():
    r = _exemplos()["placa_nome"]
    invertida = json.loads(json.dumps(r, sort_keys=True))
    assert R.hash_receita(r) == R.hash_receita(invertida)
    assert re.fullmatch(r"[0-9a-f]{64}", R.hash_receita(r))
    outra = copy.deepcopy(r)
    outra["partes"][0]["forma"]["altura"] = 21
    assert R.hash_receita(outra) != R.hash_receita(r)


# --------------------------------------------------------------------------- valores do cliente (limites e D21)
def test_valores_do_cliente_limites_e_plano_bloqueado():
    r = _exemplos()["placa_nome"]
    v, erros = R.normalizar_valores(r, {})
    assert erros == [] and v == {"nome": "Ana", "fonte": "Inter-Bold", "largura": 60, "cor_base": "#FFFFFF", "cor_texto": "#C62828"}
    v, erros = R.normalizar_valores(r, {"largura": 200, "nome": "x" * 17, "cor_base": "#00ff00", "invasor": "1"})
    assert [(e["chave"], e["codigo"]) for e in erros] == [("nome", "texto_longo_demais"), ("largura", "valor_fora_do_limite")]
    assert v["largura"] == 60 and v["nome"] == "Ana" and v["cor_base"] == "#00FF00" and "invasor" not in v
    v, erros = R.normalizar_valores(r, {"largura": "60", "nome": ""})
    assert {e["codigo"] for e in erros} == {"valor_invalido", "valor_obrigatorio"}
    # D21: campo com plano bloqueado sai com o padrão; no MVP tudo liberado
    v, _ = R.normalizar_valores(r, {"cor_texto": "#000000"}, liberado=lambda codigo: False)
    assert v["cor_texto"] == "#C62828"
    v, _ = R.normalizar_valores(r, {"cor_texto": "#000000"}, liberado=lambda codigo: P3.campo_liberado(None, codigo))
    assert v["cor_texto"] == "#000000"
    t = _exemplos()["todas_operacoes"]
    t["parametros"][2]["obrigatorio"] = True
    v, erros = R.normalizar_valores(t, {})
    assert [e["codigo"] for e in erros] == ["imagem_obrigatoria"] and v["logo"] is None


# --------------------------------------------------------------------------- fuzz no Python
_LIXO = [None, True, False, -1, 0, 0.5, 7, 1e9, -250, 251, "", " ", "$x", "$largura", "$nome", "abc", "#GGGGGG", "1/0",
         "((1)", "min(1)", "x" * 70, [], [1], {}, {"tipo": "esfera", "diametro": 5}, "mover", "caixa", "pro"]


def _caminhos(o, pre=()):
    out = [pre]
    if isinstance(o, list):
        for i, v in enumerate(o):
            out += _caminhos(v, pre + (i,))
    elif isinstance(o, dict):
        for k, v in o.items():
            out += _caminhos(v, pre + (k,))
    return out


def test_fuzz_de_receitas_invalidas_no_python_nao_quebra():
    rnd = random.Random(20261215)
    ex = list(_exemplos().values())
    for _ in range(600):
        r = copy.deepcopy(rnd.choice(ex))
        for _ in range(rnd.randint(1, 4)):
            cs = [c for c in _caminhos(r) if c]
            if not cs:
                break
            c = rnd.choice(cs)
            pai = r
            for k in c[:-1]:
                pai = pai[k]
            if rnd.random() < 0.3:
                del pai[c[-1]]
            else:
                pai[c[-1]] = copy.deepcopy(rnd.choice(_LIXO))
        erros = R.validar_receita(r)
        assert isinstance(erros, list)
        for e in erros:
            assert set(e) == {"chave", "parte", "operacao", "codigo", "mensagem", "valores"} and e["mensagem"]


# --------------------------------------------------------------------------- versão do modelo (banco)
def test_versao_so_grava_receita_valida_e_guarda_hash(make_env):
    r = _exemplos()["placa_nome"]
    with make_env("A") as env:
        m = env["m3d.modelo"].create({"codigo": "e2-placa", "nome": "Placa E2"})
        v = env["m3d.modelo_versao"].create({"modelo_id": m.id, "numero": 1, "receita": r})
        assert v.hash_receita == R.hash_receita(r) and v.motor_versao == R.motor_versao() and v.schema_versao == 1
        ruim = copy.deepcopy(r)
        ruim["partes"][0]["operacoes"].append({"op": "executar"})
        with pytest.raises(R.ReceitaInvalida) as exc:
            env["m3d.modelo_versao"].create({"modelo_id": m.id, "numero": 2, "receita": ruim})
        assert "operacao_desconhecida" in [e["codigo"] for e in exc.value.erros]
        with pytest.raises(DomainError):
            v.write({"receita": {"schema": 2}})
        nova = copy.deepcopy(r)
        nova["parametros"][2]["padrao"] = 70
        v.write({"receita": nova})
        assert v.hash_receita == R.hash_receita(nova)
        v.write({"notas": "sem mexer na receita"})
        assert v.hash_receita == R.hash_receita(nova)


# --------------------------------------------------------------------------- motor JS (Node)
def _node():
    node = shutil.which("node")
    if not node:
        if os.environ.get("CI"):
            pytest.fail("Node não encontrado no CI: o motor JS do Personalizador 3D precisa rodar aqui.")
        pytest.skip("Node não instalado nesta máquina (no CI ele existe e este teste roda).")
    return node


def test_motor_js_bateria_ouro_limites_e_paridade_com_o_python(tmp_path):
    node = _node()
    saida = tmp_path / "fuzz.json"
    proc = subprocess.run([node, str(TESTES / "rodar.mjs"), "--saida-fuzz", str(saida)], capture_output=True, text=True,
                          timeout=300, encoding="utf-8")
    assert proc.returncode == 0, (proc.stdout[-3000:], proc.stderr[-3000:])
    res = json.loads(proc.stdout.strip().splitlines()[-1])
    assert res["ok"] and res["falhas"] == []
    cont = res["contagem"]
    assert cont["expressoes"] >= 60 and cont["ouro"] >= 12 and cont["limites"] >= 12 and cont["fuzz"] >= 400
    dados = json.loads(saida.read_text(encoding="utf-8"))
    corpo = {c["nome"]: c["receita"] for c in _ler(TESTES / "receitas_invalidas.json")["casos"]}
    difere = [(n, cods, _codigos(corpo[n])) for n, cods in dados["invalidas"].items() if _codigos(corpo[n]) != cods]
    assert difere == []
    difere = [(c["receita"], c["codigos"], _codigos(c["receita"])) for c in dados["casos"] if _codigos(c["receita"]) != c["codigos"]]
    assert difere[:3] == []
