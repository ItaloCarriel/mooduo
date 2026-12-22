"""DANFE (NF-e), DANFE NFC-e e DACTE (CT-e) em PDF a partir do XML.

NF-e e CT-e usam ``brazilfiscalreport`` (layout normativo). A NFC-e não tem esse layout na biblioteca:
o cupom é um extrato 80 mm com QR Code lido de ``infNFeSupl``.
"""

from __future__ import annotations

import logging
from io import BytesIO

from lxml import etree

from ... import __version__
from ... import clock

log = logging.getLogger("mooduo.dfe")

IMPRIMIVEIS = ("nfe", "nfce", "cte")
# o que o Mooduo emite: cada documento tem o seu auxiliar (DANFE, DANFE NFC-e, DACTE, DAMDFE, DANFSe)
EMITIDOS_IMPRIMIVEIS = ("nfe", "nfce", "cte", "mdfe", "nfse_nacional")
_NOME = {"nfe": "DANFE", "nfce": "DANFE-NFCe", "cte": "DACTE", "mdfe": "DAMDFE", "nfse_nacional": "DANFSe"}


def rotulo(tipo: str) -> str:
    """Nome do documento auxiliar, como aparece no botão (DANFE NFC-e, DACTE, DAMDFE, DANFSe...)."""
    return {"nfce": "DANFE NFC-e"}.get(tipo) or _NOME.get(tipo, "documento")


class ErroImpressao(Exception):
    """Não foi possível gerar o PDF."""


def nome_arquivo(tipo: str, chave: str) -> str:
    return f"{_NOME.get(tipo, 'documento')}-{chave}.pdf"


def rodape(env=None) -> str:
    """Rodapé da DANFE: quando foi impressa (fuso da empresa), site e versão do sistema."""
    agora = clock.local(clock.now(), env)
    return f"Impresso em {agora:%d/%m/%Y às %H:%M} | mooduo.com.br | Mooduo v{__version__}"


def _t(root, nome: str) -> str:
    return (root.xpath(f"string(.//*[local-name()='{nome}'])") or "").strip()


def _latin(s: str) -> str:
    return (s or "").encode("latin-1", "replace").decode("latin-1")


def _chave_formatada(chave: str) -> str:
    d = "".join(c for c in chave if c.isalnum())
    return " ".join(d[i:i + 4] for i in range(0, len(d), 4))


def _gerar_nfce(xml: str, env=None) -> bytes:
    from fpdf import FPDF

    root = etree.fromstring(xml.encode("utf-8") if isinstance(xml, str) else xml)
    qr = _t(root, "qrCode")
    itens = root.xpath(".//*[local-name()='det']")
    pdf = FPDF(orientation="P", unit="mm", format=(80, 200))
    pdf.set_auto_page_break(auto=True, margin=8)
    pdf.set_margins(4, 4, 4)
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 9)
    pdf.multi_cell(0, 4, new_x="LMARGIN", new_y="NEXT", text=_latin(_t(root, "xFant") or _t(root, "xNome")))
    pdf.set_font("Helvetica", "", 7)
    pdf.multi_cell(0, 3.5, new_x="LMARGIN", new_y="NEXT", text=_latin(f"CNPJ {_t(root, 'CNPJ')}  IE {_t(root, 'IE')}"))
    pdf.multi_cell(0, 3.5, new_x="LMARGIN", new_y="NEXT", text=_latin(f"{_t(root, 'xLgr')}, {_t(root, 'nro')} - {_t(root, 'xBairro')}"))
    pdf.multi_cell(0, 3.5, new_x="LMARGIN", new_y="NEXT", text=_latin(f"{_t(root, 'xMun')}/{_t(root, 'UF')}  CEP {_t(root, 'CEP')}"))
    pdf.ln(1)
    pdf.set_font("Helvetica", "B", 8)
    pdf.multi_cell(0, 4, new_x="LMARGIN", new_y="NEXT", text="DANFE NFC-e - Documento auxiliar", align="C")
    pdf.set_font("Helvetica", "", 7)
    pdf.multi_cell(0, 3.5, new_x="LMARGIN", new_y="NEXT", text=_latin(f"Serie {_t(root, 'serie')}  n. {_t(root, 'nNF')}"), align="C")
    if _t(root, "tpAmb") == "2":
        pdf.set_font("Helvetica", "B", 7)
        pdf.multi_cell(0, 3.5, new_x="LMARGIN", new_y="NEXT", text="EMITIDA EM HOMOLOGACAO - SEM VALOR FISCAL", align="C")
        pdf.set_font("Helvetica", "", 7)
    pdf.ln(1)
    for det in itens:
        qtd, un, vu = _t(det, "qCom"), _t(det, "uCom"), _t(det, "vUnCom")
        pdf.multi_cell(0, 3.5, new_x="LMARGIN", new_y="NEXT", text=_latin(f"{_t(det, 'cProd')}  {_t(det, 'xProd')}"))
        pdf.multi_cell(0, 3.5, new_x="LMARGIN", new_y="NEXT", text=_latin(f"{qtd} {un} x {vu} = {_t(det, 'vProd')}"))
    pdf.ln(1)
    pdf.set_font("Helvetica", "B", 10)
    pdf.multi_cell(0, 5, new_x="LMARGIN", new_y="NEXT", text=_latin(f"TOTAL R$ {_t(root, 'vNF')}"))
    pdf.set_font("Helvetica", "", 7)
    pdf.multi_cell(0, 3.5, new_x="LMARGIN", new_y="NEXT", text=_latin(f"Protocolo {_t(root, 'nProt')}"))
    ids = root.xpath(".//*[local-name()='infNFe']/@Id")
    chave = _t(root, "chNFe") or ((ids[0][3:] if ids and ids[0].startswith("NFe") else "") if ids else "")
    pdf.multi_cell(0, 3.5, new_x="LMARGIN", new_y="NEXT", text=_latin(_chave_formatada(chave)))
    if qr:
        try:
            import qrcode
            img = qrcode.make(qr)
            buf = BytesIO()
            img.save(buf, format="PNG")
            buf.seek(0)
            pdf.image(buf, x=22, w=36)
        except Exception as erro:  # noqa: BLE001
            log.warning("QR Code da NFC-e nao desenhado: %s", erro)
    pdf.ln(2)
    pdf.set_font("Helvetica", "", 6.5)
    pdf.multi_cell(0, 3.5, new_x="LMARGIN", new_y="NEXT", text=_latin(rodape(env)), align="C")
    out = pdf.output()
    return bytes(out) if isinstance(out, (bytes, bytearray)) else out.encode("latin-1")


def gerar(tipo: str, xml: str | bytes, env=None) -> bytes:
    """XML → bytes de um PDF. Levanta ``ErroImpressao`` com um motivo legível."""
    if tipo not in EMITIDOS_IMPRIMIVEIS:
        raise ErroImpressao("só a NF-e, a NFC-e, o CT-e, o MDF-e e a NFS-e completos têm layout de impressão; "
                            "um resumo não tem itens nem totais para imprimir")
    if tipo == "nfce":
        texto = xml if isinstance(xml, str) else xml.decode("utf-8-sig", "replace")
        try:
            pdf = _gerar_nfce(texto, env)
        except Exception as erro:  # noqa: BLE001
            raise ErroImpressao(f"não consegui montar o DANFE NFC-e: {erro}") from erro
        if not pdf:
            raise ErroImpressao("a biblioteca devolveu um PDF vazio")
        return bytes(pdf)
    try:
        if tipo == "nfe":
            from brazilfiscalreport.danfe import Danfe as Relatorio
        elif tipo == "mdfe":
            from brazilfiscalreport.damdfe import Damdfe as Relatorio
        elif tipo == "nfse_nacional":
            from brazilfiscalreport.danfse import Danfse as Relatorio
        else:
            from brazilfiscalreport.dacte import Dacte as Relatorio
    except ImportError as erro:
        raise ErroImpressao("falta a biblioteca de impressão (brazilfiscalreport) neste servidor") from erro
    texto = xml if isinstance(xml, str) else xml.decode("utf-8-sig", "replace")
    try:
        if tipo == "nfe":
            # o carimbo de rodapé da biblioteca reserva espaço abaixo do conteúdo: não sobrepõe o leiaute
            from brazilfiscalreport.danfe import DanfeConfig, FooterStamp

            config = DanfeConfig(footer_stamp=FooterStamp(text=rodape(env)))
            pdf = Relatorio(xml=texto, config=config).output()
        else:
            pdf = Relatorio(xml=texto).output()
    except Exception as erro:  # noqa: BLE001 — a biblioteca falha com mensagens internas em variações de XML que não cobre
        raise ErroImpressao(f"não consegui montar o {_NOME[tipo]}: {erro}") from erro
    if not pdf:
        raise ErroImpressao("a biblioteca devolveu um PDF vazio")
    return bytes(pdf)
