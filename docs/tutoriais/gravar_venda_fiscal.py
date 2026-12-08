"""Tutorial de venda completa com etiquetas, pagamento e NF-e (preparação), em 1920x1080.

Reaproveita os passos de gravar_venda_completa.py. A NF-e para aqui: abre a tela fiscal para revisar,
mas NÃO emite (a emissão transmite à SEFAZ e não faz parte do vídeo).
Uso (servidor de desenvolvimento em http://127.0.0.1:8180):
    python docs/tutoriais/gravar_venda_fiscal.py
"""

from __future__ import annotations

import pathlib
import re
import shutil

from playwright.sync_api import Page, sync_playwright

from gravar_venda_completa import (
    BASE, CLIENTE, PRODUTO, REF, adicionar_produto, entrar, escolher_cliente, legenda,
)

SAIDA = pathlib.Path(__file__).resolve().parent / "tutorial_venda_completa.webm"
TEMP = pathlib.Path(__file__).resolve().parent / "_video_temp"
ETIQUETA = "Urgente"


def escolher_primeiro(page: Page, campo: str) -> None:
    """Abre um campo de busca (combobox) e escolhe a primeira opção da lista."""
    caixa = page.locator(f"#{campo}")
    caixa.click()
    page.wait_for_timeout(900)
    page.locator(".o-rel-item").first.click()
    page.wait_for_timeout(600)


def roteiro(page: Page) -> None:
    legenda(page, "1. Vendas › Novo pedido. Escolha o cliente.")
    page.goto(f"{BASE}/vendas/novo", wait_until="domcontentloaded")
    page.wait_for_timeout(2000)
    escolher_cliente(page)
    page.locator("#f-ref").fill(REF)
    legenda(page, "2. Cliente e referência do pedido.")

    escolher_primeiro(page, "f-forma_pagamento_id")
    legenda(page, "3. Forma de pagamento: como o cliente vai pagar (Pix, boleto, cartão…).")
    escolher_primeiro(page, "f-condicao_id")
    legenda(page, "4. Condição de pagamento: à vista, em dias ou parcelado. Ela define as parcelas.")

    caixa = page.locator("#f-etiqueta_ids")
    caixa.click()
    caixa.fill(ETIQUETA)
    page.wait_for_timeout(1000)
    page.locator(".o-rel-item", has_text=ETIQUETA).first.click()
    page.wait_for_timeout(600)
    legenda(page, "5. Etiquetas gerenciais: classificam a venda para os relatórios (projeto, obra, equipe).")

    adicionar_produto(page)
    legenda(page, "6. Adicionar linha: busque o produto, marque e clique em Selecionar.")
    page.get_by_role("button", name="Salvar", exact=True).click()
    page.wait_for_timeout(2500)
    legenda(page, "7. Salvar: o pedido fica em rascunho.")

    page.get_by_role("button", name=re.compile("Confirmar e faturar")).click()
    page.wait_for_timeout(1200)
    page.locator("#confirm-ok").click()
    page.wait_for_timeout(3000)
    legenda(page, "8. Confirmar e faturar: o pedido recebe o número, gera a fatura e o carrinho de entrega.")

    legenda(page, "9. A fatura: itens, subtotal, desconto, valor final e a conta analítica do pedido.")
    if page.locator("button", has_text="Lançar").first.is_visible():
        page.get_by_role("button", name="Lançar").first.click()
        page.wait_for_timeout(1000)
        if page.locator("#confirm-ok").is_visible():
            page.locator("#confirm-ok").click()
        page.wait_for_timeout(2500)
    legenda(page, "10. Lançar: a fatura vira lançamento contábil.")

    page.get_by_role("tab", name="Contabilizações").first.click()
    page.wait_for_timeout(1500)
    legenda(page, "11. Contabilizações: débito e crédito que a contabilidade recebe.")
    page.get_by_role("tab", name="Parcelamento").first.click()
    page.wait_for_timeout(1500)
    legenda(page, "12. Parcelamento: as parcelas a receber, com vencimento e forma de pagamento.")

    fatura_url = page.url
    legenda(page, "13. Nota fiscal: pela ação Abrir NF-e, a fatura abre a tela fiscal com os dados da nota.")
    page.locator("a:has-text('Abrir NF-e'), button:has-text('Abrir NF-e')").first.click()
    page.wait_for_timeout(2500)
    legenda(page, "14. Confira a nota: natureza, destinatário, itens, CFOP e pagamento. Ambiente de homologação, sem valor fiscal.")
    page.get_by_role("button", name="Emitir", exact=True).click()
    page.wait_for_timeout(1500)
    legenda(page, "15. Emitir: a janela pede a confirmação. A nota vai para a SEFAZ de homologação.", espera=3)
    page.locator("dialog[open] button", has_text="Emitir").last.click()
    legenda(page, "16. A nota é assinada e enviada à SEFAZ. Aguardando a resposta…", espera=3)
    page.wait_for_timeout(40000)
    corpo = page.locator("main").inner_text()
    if re.search(r"autorizad", corpo, re.I):
        legenda(page, "17. Autorizada pela SEFAZ de homologação: protocolo, chave de acesso e DANFE. Sem valor fiscal.", espera=3)
    else:
        legenda(page, "17. Resposta da SEFAZ: se houver recusa, o motivo aparece na tela para corrigir e emitir de novo.", espera=3)
    page.goto(fatura_url, wait_until="domcontentloaded")
    page.wait_for_timeout(1500)

    link_pedido = page.locator("a[href^='/vendas/']").first
    page.goto(f"{BASE}{link_pedido.get_attribute('href')}", wait_until="domcontentloaded")
    page.wait_for_timeout(2000)
    page.locator("a[href$='/carrinho']").first.click()
    page.wait_for_timeout(2000)
    legenda(page, "15. Carrinho: controla a entrega e o recebimento do pedido, sem mexer no valor.")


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
