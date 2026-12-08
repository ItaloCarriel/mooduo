"""Kanban de contato (Clientes): cartões mais largos, rodapé na base e nome em até 2 linhas, sem mexer nos outros kanbans."""

import re
from pathlib import Path

CSS = (Path(__file__).resolve().parents[1] / "mooduo" / "web" / "static" / "mooduo.css").read_text(encoding="utf-8")


def _regra(seletor: str) -> str:
    m = re.search(r"(?m)^\s*" + re.escape(seletor) + r"\s*\{([^}]*)\}", CSS)
    assert m, f"regra não encontrada: {seletor}"
    return m.group(1)


def test_kanban_geral_mantem_260px():
    assert "minmax(260px, 1fr)" in _regra(".o-kanban")


def test_kanban_de_contato_usa_360px():
    assert "minmax(360px, 1fr)" in _regra(".o-kanban:has(.o-kanban-contact)")


def test_cartao_de_contato_estica_e_avatar_fica_no_topo():
    assert "align-items: stretch" in _regra(".o-kanban-record.o-kanban-contact")
    assert "align-self: flex-start" in _regra(".o-kanban-record.o-kanban-contact > .o-avatar")
    assert "margin-top: auto" in _regra(".o-k-foot")
    assert "align-items: flex-start" in _regra(".o-kanban-contact, .o-module")   # .o-module sem mudança


def test_nome_em_ate_duas_linhas_e_etiqueta_encolhe():
    titulo = _regra(".o-kanban-contact .o-k-title")
    assert "-webkit-line-clamp: 2" in titulo and "overflow: hidden" in titulo
    assert "text-overflow: ellipsis" in _regra(".o-kanban-contact .o-k-foot .o-tag")


def test_celular_uma_coluna_tambem_no_contato():
    blocos = re.findall(r"@media \(max-width: 700px\) \{(.*?)\n\}", CSS, flags=re.S)
    assert any(re.search(r"\.o-kanban \{ grid-template-columns: 1fr; \}", b) for b in blocos)
    assert any(re.search(r"\.o-kanban:has\(\.o-kanban-contact\) \{ grid-template-columns: minmax\(0, 1fr\); \}", b) for b in blocos)
