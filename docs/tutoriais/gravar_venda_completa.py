"""Tutorial de venda completa: pedido → confirmação → fatura → lançamento (contabilizações) → carrinho.

Cria dados de demonstração no banco de desenvolvimento, pela própria tela (como o usuário faria).
Grava um vídeo WebM com legendas. Uso (servidor de desenvolvimento em http://127.0.0.1:8180):
    python docs/tutoriais/gravar_venda_completa.py
"""

from __future__ import annotations

import os
import pathlib
import re
import shutil

from playwright.sync_api import Page, sync_playwright

BASE = "http://127.0.0.1:8180"
USUARIO = "admin"
SENHA = os.environ.get("MOODUO_ADMIN_PASSWORD", "")  # a mesma do .env; nunca escreva a senha aqui
CLIENTE = "JUSSARA"
PRODUTO = "COMPPLET MIX PET A-Z 60"
REF = "DEMO TUTORIAL VENDA"
SAIDA = pathlib.Path(__file__).resolve().parent / "tutorial_venda_completa.webm"
TEMP = pathlib.Path(__file__).resolve().parent / "_video_temp"

LEGENDA_CSS = (
    "position:fixed;left:16px;bottom:16px;z-index:99999;max-width:70%;padding:10px 14px;"
    "background:rgba(20,20,20,.82);color:#fff;font:600 15px/1.35 system-ui,Segoe UI,sans-serif;"
    "border-radius:8px;box-shadow:0 4px 14px rgba(0,0,0,.3)"
)


def legenda(page: Page, texto: str, espera: float = 2.6) -> None:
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
    page.wait_for_timeout(1500)
    page.locator("input:not([type=password])").first.fill(USUARIO)
    page.locator("input[type=password]").fill(SENHA)
    page.get_by_role("button", name="Entrar").click()
    page.wait_for_timeout(2500)


def escolher_cliente(page: Page) -> None:
    campo = page.locator("#f-parceiro_id")
    campo.click()
    campo.fill(CLIENTE)
    page.wait_for_timeout(1200)
    page.locator(".o-rel-item", has_text=CLIENTE).first.click()
    page.wait_for_timeout(600)


def adicionar_produto(page: Page) -> None:
    page.get_by_role("button", name="Adicionar linha").click()
    page.wait_for_timeout(800)
    janela = page.locator("dialog.o-busca[open]")
    janela.locator("[data-b-q]").fill(PRODUTO)
    page.wait_for_timeout(1400)
    janela.locator("[data-b-body] input[type=checkbox]").first.check()
    janela.locator("[data-b-ok]").click()
    page.wait_for_timeout(900)


def roteiro(page: Page) -> None:
    legenda(page, "1. Vendas › Novo pedido. Escolha o cliente no campo Cliente.")
    page.goto(f"{BASE}/vendas/novo", wait_until="domcontentloaded")
    page.wait_for_timeout(2000)
    escolher_cliente(page)
    page.locator("#f-ref").fill(REF)
    legenda(page, "2. O cliente e a referência. A conta analítica aparece sozinha depois que o pedido for confirmado.")
    adicionar_produto(page)
    legenda(page, "3. Adicionar linha: busque o produto, marque e clique em Selecionar.")
    page.get_by_role("button", name="Salvar", exact=True).click()
    page.wait_for_timeout(2500)
    legenda(page, "4. Salvar: o pedido fica em rascunho, com número ainda não definido.")
    page.get_by_role("button", name=re.compile("Confirmar e faturar")).click()
    page.wait_for_timeout(1200)
    legenda(page, "5. Confirmar e faturar: o pedido recebe o número, gera a fatura e o carrinho de entrega.")
    page.locator("#confirm-ok").click()
    page.wait_for_timeout(3000)
    legenda(page, "6. Confirmar leva direto à fatura do pedido: ela já nasce em rascunho, com o número PED.")
    page.wait_for_timeout(1500)
    legenda(page, "7. A fatura do pedido: os itens, o subtotal, o desconto e o valor final.")
    page.get_by_role("button", name="Lançar").first.click()
    page.wait_for_timeout(1000)
    legenda(page, "8. Lançar: a fatura vira lançamento contábil, com as contabilizações (débito e crédito).")
    if page.locator("#confirm-ok").is_visible():
        page.locator("#confirm-ok").click()
    page.wait_for_timeout(2500)
    aba = page.get_by_role("tab", name="Contabilizações").first
    aba.click()
    page.wait_for_timeout(1200)
    legenda(page, "9. Contabilizações: as partidas que o lançamento gerou para a contabilidade.")
    page.get_by_role("tab", name="Parcelamento").first.click()
    page.wait_for_timeout(1500)
    legenda(page, "10. Parcelamento: as parcelas a receber, com vencimento e forma de pagamento.")
    # carrinho: entrega e recebimento do pedido, ligado ao pedido de venda
    link_pedido = page.locator("a[href^='/vendas/']").first
    page.goto(f"{BASE}{link_pedido.get_attribute('href')}", wait_until="domcontentloaded")
    page.wait_for_timeout(2000)
    page.locator("a[href$='/carrinho']").first.click()
    page.wait_for_timeout(2000)
    legenda(page, "11. Carrinho: controla a entrega e o recebimento do pedido, sem mexer no valor.")
    legenda(page, "12. Os itens saem do carrinho quando são entregues ou recebidos pelo cliente.")


def main() -> None:
    TEMP.mkdir(exist_ok=True)
    with sync_playwright() as p:
        nav = p.chromium.launch()
        ctx = nav.new_context(viewport={"width": 1920, "height": 1080}, record_video_dir=str(TEMP),
                              record_video_size={"width": 1920, "height": 1080})
        page = ctx.new_page()
        entrar(page)
        try:
            roteiro(page)
        finally:
            video = page.video
            ctx.close()
            shutil.move(video.path(), SAIDA)
            nav.close()
            shutil.rmtree(TEMP, ignore_errors=True)
    print("gerado:", SAIDA)


if __name__ == "__main__":
    main()
