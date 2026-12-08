"""Estado vazio padrão (SM-31): nenhuma tela mostra "Nenhum…" como texto solto no canto.

Todas usam o bloco centralizado .o-nocontent (macro _vazio.html ou a lista padrão).
"""

from __future__ import annotations

import pathlib
import re

from mooduo.seed import ADMIN_PASSWORD  # senha descartável dos testes (tests/conftest.py)
from tests.qa_helpers import empresa_isolada, web_qa  # noqa: F401  (fixtures)

T = pathlib.Path(__file__).resolve().parents[1] / "mooduo" / "web" / "templates"
SOLTA = re.compile(r'<(p|td|li)\b[^>]*class="o-(muted|intro)[^"]*"[^>]*>\s*(Nenhum|Nenhuma|Nada |Sem registros|Sem vendas)')


# Aviso informativo, não estado vazio: "Nenhum caixa tem computador vinculado ainda, então…"
FORA = {"_pdv_terminal.html"}


def test_nenhuma_mensagem_de_vazio_solta_nos_templates():
    soltas = [f"{p.name}: {m.group(0)}" for p in sorted(T.glob("*.html")) if p.name not in FORA
              for m in SOLTA.finditer(p.read_text(encoding="utf-8"))]
    assert not soltas, "\n".join(soltas)


def test_lista_vazia_concorda_genero(web_qa):
    h = web_qa.get("/financeiro/contas-bancarias?q=zzz-nao-existe-vazio").text
    assert "Nenhuma conta bancária encontrada" in h and "o-nocontent" in h


def test_avisos_do_dia_vazio_centralizado(make_env):
    from fastapi.testclient import TestClient

    from mooduo.web.app import app

    with TestClient(app) as c:
        c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
        r = c.get("/petshop/avisos?q=zzz-nao-existe-vazio")
        assert r.status_code == 200 and "o-nocontent" in r.text and "Nenhum aviso encontrado" in r.text
