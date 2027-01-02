"""Contrato estrutural: guarda antes do handler e da leitura bruta no cupom."""
import ast
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1] / "mooduo" / "web"


def _tree(nome):
    return ast.parse((ROOT / nome).read_text(encoding="utf-8"))


def test_cupom_guarda_na_rota_antes_de_qualquer_handler():
    tree = _tree("pdv_web.py")
    cupom = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "cupom")
    assert any("Depends(revisao_fiscal)" in ast.unparse(d) for d in cupom.decorator_list)


def test_emissao_manual_e_leitura_direta_usam_guarda():
    tree = _tree("pdv_nfce_web.py")
    router = next(n for n in tree.body if isinstance(n, ast.Assign)
                  and any(isinstance(t, ast.Name) and t.id == "router" for t in n.targets))
    assert "Depends(revisao_fiscal)" in ast.unparse(router)
    dados = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "dados_fiscais")
    assert ast.unparse(dados.body[1]) == "exigir(env)"
