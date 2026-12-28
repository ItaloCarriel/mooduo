"""Site faz parte da base dos ERPs de clientes, sem publicação automática."""
import importlib.util
from pathlib import Path
from types import SimpleNamespace

import yaml

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("segmentos_site_lab", ROOT / "mooduo/addons/mooduo_core/segmentos.py")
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


def test_site_nativo_sem_alterar_demais_modulos():
    assert "mooduo_website" in S.BASE and "mooduo_website" not in S.OPCIONAIS
    assert "mooduo_ecommerce" not in S.BASE
    assert "mooduo_website" not in S.desligados(Conn([]), "empresa-nova")
    legado = Conn([("mooduo_website", False), ("mooduo_pos_retail", False), ("mooduo_frete", True)])
    assert "mooduo_website" not in S.desligados(legado, "empresa-legada")
    assert "mooduo_pos_retail" in S.desligados(legado, "empresa-legada")
    assert "mooduo_frete" not in S.desligados(legado, "empresa-legada")


def test_manifesto_padrao_sem_publicar_automaticamente():
    manifesto = ROOT / "mooduo/addons/mooduo_website/mooduo_module.yaml"
    dados = yaml.safe_load(manifesto.read_text())
    assert dados["on_demand"] is False and dados["auto_install"] is False
    # O perfil segregado de administração central usa o institucional e mantém a restrição intencional.
    assert "mooduo_website" in S.PERFIS["mooduo_interno"]["proibidos"]
