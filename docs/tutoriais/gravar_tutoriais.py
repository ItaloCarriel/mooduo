"""Grava os três tutoriais em vídeo (WebM) do Mooduo, pelo navegador, só com navegação.

Não cria nem altera registros: abre telas existentes, rola e destaca as abas.
Uso (com o servidor de desenvolvimento no ar em http://127.0.0.1:8180):
    python docs/tutoriais/gravar_tutoriais.py
"""

from __future__ import annotations

import os
import pathlib
import shutil

from playwright.sync_api import Page, sync_playwright

BASE = "http://127.0.0.1:8180"
USUARIO = "admin"
SENHA = os.environ.get("MOODUO_ADMIN_PASSWORD", "")  # a mesma do .env; nunca escreva a senha aqui
SAIDA = pathlib.Path(__file__).resolve().parent
PEDIDO = "01a21345-56ee-7034-9a65-9db896e0f83c"     # PED/2026/00013 (pedido de teste)
FATURA = "01a2136f-d3ab-7074-b3a8-15d3452900c9"     # fatura desse pedido
NOTA = "01a20fda-c8de-7323-a3af-aebc7d5f824a"       # nota de entrada usada nos testes

LEGENDA_CSS = (
    "position:fixed;left:16px;bottom:16px;z-index:99999;max-width:70%;padding:10px 14px;"
    "background:rgba(20,20,20,.82);color:#fff;font:600 15px/1.35 system-ui,Segoe UI,sans-serif;"
    "border-radius:8px;box-shadow:0 4px 14px rgba(0,0,0,.3)"
)


def legenda(page: Page, texto: str, espera: float = 2.8) -> None:
    page.evaluate(
        """([t, css]) => {
            let el = document.getElementById('tuto-legenda');
            if (!el) { el = document.createElement('div'); el.id = 'tuto-legenda'; document.body.appendChild(el); }
            el.setAttribute('style', css); el.textContent = t;
        }""",
        [texto, LEGENDA_CSS],
    )
    page.wait_for_timeout(int(espera * 1000))


def entrar(page: Page) -> None:
    page.goto(f"{BASE}/login", wait_until="domcontentloaded")
    page.locator("input[type=text], input:not([type])").first.fill(USUARIO)
    page.locator("input[type=password]").fill(SENHA)
    page.get_by_role("button", name="Entrar").click()
    page.wait_for_timeout(2500)


def aba(page: Page, nome: str) -> None:
    page.get_by_role("tab", name=nome).click()
    page.wait_for_timeout(900)


def gravar(nome: str, roteiro) -> pathlib.Path:
    """Roda um roteiro num contexto próprio e salva o vídeo com o nome dado."""
    pasta = SAIDA / "_video_temp"
    with sync_playwright() as p:
        nav = p.chromium.launch()
        ctx = nav.new_context(viewport={"width": 1920, "height": 1080}, record_video_dir=str(pasta),
                              record_video_size={"width": 1920, "height": 1080})
        page = ctx.new_page()
        entrar(page)
        roteiro(page)
        video = page.video
        ctx.close()
        destino = SAIDA / f"{nome}.webm"
        shutil.move(video.path(), destino)
        nav.close()
    shutil.rmtree(pasta, ignore_errors=True)
    return destino


def roteiro_vendas(page: Page) -> None:
    page.goto(f"{BASE}/vendas", wait_until="domcontentloaded")
    page.wait_for_timeout(2000)
    legenda(page, "1. Vendas: a lista de pedidos de venda. Cada linha é um pedido.")
    page.goto(f"{BASE}/vendas/{PEDIDO}", wait_until="domcontentloaded")
    page.wait_for_timeout(2000)
    legenda(page, "2. O pedido: cliente, etiquetas gerenciais e a conta analítica gerada sozinha.")
    aba(page, "Produtos e serviços")
    legenda(page, "3. Produtos e serviços: os itens do pedido, com subtotal e desconto.")
    page.goto(f"{BASE}/financeiro/movimentos/{FATURA}", wait_until="domcontentloaded")
    page.wait_for_timeout(2000)
    legenda(page, "4. A fatura gerada pelo pedido, com os mesmos totais: subtotal, desconto e valor final.")
    aba(page, "Produtos e serviços")
    page.mouse.wheel(0, 600)
    legenda(page, "5. A conta analítica da fatura é a mesma do pedido, para rastrear o lançamento.")


def roteiro_servico(page: Page) -> None:
    page.goto(f"{BASE}/servicos", wait_until="domcontentloaded")
    page.wait_for_timeout(2000)
    legenda(page, "1. Serviços: a lista de ordens de serviço (OS), com situação e cliente.")
    primeira = page.locator("a[href^='/servicos/']").first
    primeira.click()
    page.wait_for_timeout(2000)
    legenda(page, "2. A OS: cliente, entrada, defeito e as abas de atendimento.")
    legenda(page, "3. Orçamento, checklist, aprovação do cliente e linha do tempo ficam nas abas.")


def roteiro_entrada(page: Page) -> None:
    page.goto(f"{BASE}/entrada", wait_until="domcontentloaded")
    page.wait_for_timeout(2000)
    legenda(page, "1. Entrada de nota fiscal: a lista das notas de compra importadas por XML.")
    page.goto(f"{BASE}/entrada/{NOTA}", wait_until="domcontentloaded")
    page.wait_for_timeout(2000)
    legenda(page, "2. A nota: fornecedor, chave da NF-e e os itens com preço e custo.")
    legenda(page, "3. Ao confirmar, a nota gera os movimentos de estoque, a compra e a fatura de fornecedor.")


def main() -> None:
    for nome, roteiro in (
        ("tutorial_vendas", roteiro_vendas),
        ("tutorial_servico", roteiro_servico),
        ("tutorial_entrada_nfe", roteiro_entrada),
    ):
        destino = gravar(nome, roteiro)
        print("gerado:", destino)


if __name__ == "__main__":
    main()
