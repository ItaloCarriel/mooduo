"""Gera os tutoriais em MP4 de alta qualidade (1920x1080).

Uso:
    python docs/tutoriais/gerar_hd.py navegacao   # vendas, serviço e entrada (só navegação, sem dados novos)
    python docs/tutoriais/gerar_hd.py venda       # venda completa com NF-e em revisão (cria uma venda de demonstração)
"""

from __future__ import annotations

import pathlib
import sys

from playwright.sync_api import sync_playwright

from captura_hd import Captura
from gravar_tutoriais import roteiro_entrada, roteiro_servico, roteiro_vendas, entrar
from gravar_venda_fiscal import roteiro as roteiro_venda

AQUI = pathlib.Path(__file__).resolve().parent
NAVEGACAO = [
    ("tutorial_vendas", roteiro_vendas),
    ("tutorial_servico", roteiro_servico),
    ("tutorial_entrada_nfe", roteiro_entrada),
]


def gerar(nome: str, roteiro) -> pathlib.Path:
    with sync_playwright() as p:
        nav = p.chromium.launch()
        ctx = nav.new_context(viewport={"width": 1920, "height": 1080})
        page = ctx.new_page()
        entrar(page)
        cap = Captura(page)
        cap.iniciar()
        try:
            roteiro(page)
        finally:
            destino = cap.parar_e_salvar(AQUI / f"{nome}.webm")
            ctx.close()
            nav.close()
    return destino


if __name__ == "__main__":
    modo = sys.argv[1] if len(sys.argv) > 1 else "navegacao"
    if modo == "navegacao":
        for nome, roteiro in NAVEGACAO:
            print("gerado:", gerar(nome, roteiro))
    elif modo == "venda":
        print("gerado:", gerar("tutorial_venda_completa", roteiro_venda))
    else:
        raise SystemExit("use: navegacao | venda")
