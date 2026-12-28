"""Invariantes do chat base, com dados legados sintéticos e sem rede."""
import ast
import importlib.util
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("segmentos_lab", ROOT / "mooduo/addons/mooduo_core/segmentos.py")
S = importlib.util.module_from_spec(spec)
spec.loader.exec_module(S)


class Conn:
    def __init__(self, rows):
        self.rows = rows

    def execute(self, sql, params):
        if "FROM core_company_module" in sql:
            return SimpleNamespace(fetchall=lambda: self.rows)
        if "FROM core_company WHERE" in sql:
            return SimpleNamespace(fetchone=lambda: ("varejo", "varejo"))
        raise AssertionError(sql)


def test_chat_e_base_sem_alterar_os_demais_opcionais():
    assert "mooduo_mensagens" in S.BASE and "mooduo_mensagens" not in S.OPCIONAIS
    assert "mooduo_mcp" in S.OPCIONAIS
    assert S.OPCIONAIS["mooduo_mcp"]["so_a_mao"]
    assert "mooduo_mensagens" not in S.desligados(Conn([]), "empresa-sem-config")
    old = Conn([("mooduo_mensagens", False), ("mooduo_pos_retail", False), ("mooduo_frete", True)])
    assert "mooduo_mensagens" not in S.desligados(old, "empresa-legada")
    assert "mooduo_pos_retail" in S.desligados(old, "empresa-legada")
    assert "mooduo_frete" not in S.desligados(old, "empresa-legada")


def test_disponibilidade_do_chat_exige_empresa_e_instalacao():
    source = ROOT / "mooduo/addons/mooduo_mensagens/canais.py"
    tree = ast.parse(source.read_text(encoding="utf-8"))
    node = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "chat_ligado")
    context = {"AC": SimpleNamespace(instalado=lambda env: env.instalado)}
    exec(compile(ast.Module(body=[node], type_ignores=[]), str(source), "exec"), context)
    chat = context["chat_ligado"]
    assert chat(SimpleNamespace(company_id="A", instalado=True))
    assert not chat(SimpleNamespace(company_id="A", instalado=False))
    assert not chat(SimpleNamespace(company_id=None, instalado=True))
