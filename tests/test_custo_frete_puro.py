"""Testes estruturais sem chamadas à SEFAZ, ANTT ou operadoras."""
import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "mooduo" / "web"


def _rotas(nome):
    tree = ast.parse((ROOT / nome).read_text())
    rotas = {}
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for d in node.decorator_list:
                if (isinstance(d, ast.Call) and isinstance(d.func, ast.Attribute)
                        and isinstance(d.func.value, ast.Name) and d.func.value.id == "router"):
                    rotas[node.name] = any(
                        kw.arg == "dependencies" and "Depends(revisao_frete)" in ast.unparse(kw.value)
                        for kw in d.keywords
                    )
    return rotas


def test_frete_restringe_todas_rotas_proprias_revisadas():
    rotas = _rotas("frete_web.py")
    assert len(rotas) == 14 and all(rotas.values())


def test_logistica_preserva_roteirizacao_e_token_rastreador():
    assert _rotas("frete_logistica_web.py") == {
        "calcular_pedagio": True, "comprar_vale_pedagio": True, "api_cotar": True,
        "rastreio_api": False, "posicoes_api": False, "api_roteirizar": False,
    }
