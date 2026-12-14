"""Padronização L2b: busca, filtros e paginação na lista de NFS-e do Portal e nas compras do cliente da loja."""
from __future__ import annotations

from pathlib import Path

from mooduo.addons.mooduo_fiscal_br import nfse_distribuicao as ND
from mooduo.orm import Filter

from .test_fiscal_faturamento import _fatura_com_servico
from .test_nfse_distribuicao import _item, _preparar, _xml



def _web():
    """As rotas só importam depois do app (records e app se importam um ao outro)."""
    from mooduo.web import app as _app  # noqa: F401
    from mooduo.web import loja_web, nfse_portal_web
    return loja_web, nfse_portal_web


T = Path(__file__).resolve().parents[1] / "mooduo" / "web" / "templates"


def test_templates_com_searchview_e_pager():
    for nome in ("nfse_portal.html", "loja_cliente_compras.html"):
        txt = (T / nome).read_text(encoding="utf-8")
        assert "ui.searchview(" in txt and "ui.pager(offset, limit, total)" in txt, nome


def test_lista_do_portal_busca_filtra_e_pagina(make_env, monkeypatch):
    _lw, NP = _web()
    with make_env("A") as env:
        _ped, fat = _fatura_com_servico(env)
        cnpj = "".join(ch for ch in env.company.cnpj if ch.isalnum())
        ligada, solta = "G" * 50, "H" * 50
        _preparar(env, monkeypatch, [_item(1, ligada, "NFSE", _xml(ligada, cnpj, valor="80.00")),
                                     _item(2, solta, "NFSE", _xml(solta, cnpj, numero=9))])
        ND.importar(env)
        nota = env["fiscal.emitido"].search(Filter.eq("chave", ligada), limit=1)
        ND.vincular(env, nota.id, fat.id)

        linhas, offset, total = NP._linhas(env)
        assert {ligada, solta} <= {x["chave"] for x in linhas} and offset == 0 and total >= 2
        sem_fatura = {x["chave"] for x in NP._linhas(env, f=["sem_fatura"])[0]}
        assert solta in sem_fatura and ligada not in sem_fatura
        assert [x["chave"] for x in NP._linhas(env, q="H" * 12)[0]] == [solta]
        assert solta in {x["chave"] for x in NP._linhas(env, q="9")[0]}
        assert not [x for x in NP._linhas(env, f=["cancelada"])[0] if x["chave"] in (ligada, solta)]
        assert NP._linhas(env, f=["xyz"])[2] == total                       # filtro desconhecido é ignorado
        pagina, offset, total = NP._linhas(env, offset=5000, limite=1)        # offset além do fim volta à última página
        assert len(pagina) == 1 and offset == total - 1


def test_busca_das_compras_do_cliente():
    LW, _np = _web()
    venda = {"numero": "FAT/AB12", "itens": [{"sku": "CAM-AZUL-M", "modelo": "Camisa", "cor": "Azul", "tamanho": "M"}]}
    assert LW._venda_casa(venda, ["azul", "m"])
    assert LW._venda_casa(venda, ["fat/ab12"])
    assert not LW._venda_casa(venda, ["preto"])
    assert LW._venda_casa({"numero": "X", "itens": []}, [])
