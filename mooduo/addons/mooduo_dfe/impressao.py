"""DANFE (NF-e), DANFE NFC-e e DACTE (CT-e) em PDF a partir do XML.

NF-e e CT-e usam ``brazilfiscalreport`` (layout normativo). A NFC-e não tem esse layout na biblioteca:
o cupom é um extrato 80 mm com QR Code lido de ``infNFeSupl``, seguindo o Manual de Padrões Técnicos
do DANFE NFC-e e QR Code v6.1 (dez/2026, Ato Técnico Conjunto RFB/CGIBS nº 14/2026): destaque
facultativo de IBS/CBS/IS por item e bloco obrigatório "TRIBUTOS MERAMENTE INFORMATIVOS" com os
totais do XML depois do valor a pagar e das formas de pagamento. Os valores são os do XML autorizado
(NT 2025.002-RTC), nunca estimados, e não se somam ao total: já estão no preço ao consumidor.
"""

from __future__ import annotations

import logging
from decimal import Decimal, InvalidOperation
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


def _dec(valor) -> Decimal:
    try:
        return Decimal(str(valor or "0").strip() or "0")
    except InvalidOperation:
        return Decimal("0")


def _brl(valor) -> str:
    v = _dec(valor).quantize(Decimal("0.01"))
    inteiro, dec = f"{abs(v):.2f}".split(".")
    return f"{'-' if v < 0 else ''}{int(inteiro):,}".replace(",", ".") + f",{dec}"


def _pct(valor) -> str:
    return f"{_dec(valor):.2f}".replace(".", ",") + "%"


def _secao(raiz, nome: str):
    achados = raiz.xpath(f".//*[local-name()='{nome}']")
    return achados[0] if achados else None


def _ente(grupo, secao: str, tag_p: str, tag_v: str) -> tuple[str, Decimal]:
    """Alíquota impressa de um ente: a efetiva (``pAliqEfet``) quando há ``gRed``, senão a vigente."""
    el = _secao(grupo, secao) if grupo is not None else None
    if el is None:
        return "", Decimal("0")
    return (_t(el, "pAliqEfet") or _t(el, tag_p)), _dec(_t(el, tag_v))


def _tributos_item(det) -> list[str]:
    """Linhas informativas de IBS/CBS/IS de um item (facultativas no Manual v6.1), só com o que está no XML."""
    linhas = []
    grupo = _secao(det, "IBSCBS")
    if grupo is not None:
        gi = _secao(grupo, "gIBSCBS")
        classe = _t(grupo, "cClassTrib")
        base = _t(gi, "vBC") if gi is not None else ""
        cabeca = "  IBS/CBS" + (f" [{classe}]" if classe else "") + (f" base {_brl(base)}" if base else "")
        partes = []
        for rotulo, secao, tag_p, tag_v in (("IBS UF", "gIBSUF", "pIBSUF", "vIBSUF"),
                                            ("IBS Mun", "gIBSMun", "pIBSMun", "vIBSMun"),
                                            ("CBS", "gCBS", "pCBS", "vCBS")):
            aliq, valor = _ente(gi, secao, tag_p, tag_v)
            if aliq or valor:
                partes.append(f"{rotulo} {_pct(aliq)} {_brl(valor)}")
        linhas.append(cabeca)
        if partes:
            linhas.append("    " + "  ".join(partes))
    seletivo = _secao(det, "IS")
    if seletivo is not None and _dec(_t(seletivo, "vIS")):
        classe = _t(seletivo, "cClassTribIS")
        linhas.append("  IS" + (f" [{classe}]" if classe else "") + f" {_brl(_t(seletivo, 'vIS'))}")
    return linhas


def _tributos_totais(root) -> list[tuple[str, Decimal]]:
    """Totais de IBS/CBS/IS para o bloco informativo: ``IBSCBSTot``/``ISTot`` do XML, ou a soma dos itens."""
    tot = _secao(root, "IBSCBSTot")
    if tot is not None:
        valores = [("IBS UF", _dec(_t(_secao(tot, "gIBSUF"), "vIBSUF")) if _secao(tot, "gIBSUF") is not None else Decimal("0")),
                   ("IBS Municipio", _dec(_t(_secao(tot, "gIBSMun"), "vIBSMun")) if _secao(tot, "gIBSMun") is not None else Decimal("0")),
                   ("CBS", _dec(_t(_secao(tot, "gCBS"), "vCBS")) if _secao(tot, "gCBS") is not None else Decimal("0")),
                   ("IBS monofasico", _dec(_t(tot, "vIBSMono"))),
                   ("CBS monofasica", _dec(_t(tot, "vCBSMono")))]
    else:
        soma = {"IBS UF": Decimal("0"), "IBS Municipio": Decimal("0"), "CBS": Decimal("0")}
        for det in root.xpath(".//*[local-name()='det']"):
            gi = _secao(_secao(det, "IBSCBS"), "gIBSCBS") if _secao(det, "IBSCBS") is not None else None
            for rotulo, secao, tag_p, tag_v in (("IBS UF", "gIBSUF", "pIBSUF", "vIBSUF"),
                                                ("IBS Municipio", "gIBSMun", "pIBSMun", "vIBSMun"),
                                                ("CBS", "gCBS", "pCBS", "vCBS")):
                soma[rotulo] += _ente(gi, secao, tag_p, tag_v)[1]
        valores = list(soma.items())
    ist = _secao(root, "ISTot")
    v_is = _dec(_t(ist, "vIS")) if ist is not None else sum(
        (_dec(_t(_secao(det, "IS"), "vIS")) for det in root.xpath(".//*[local-name()='det']")
         if _secao(det, "IS") is not None), Decimal("0"))
    valores.append(("Imposto Seletivo", v_is))
    return [(rotulo, valor) for rotulo, valor in valores if valor]


_FORMAS_PAGAMENTO = {"01": "Dinheiro", "02": "Cheque", "03": "Cartao de credito", "04": "Cartao de debito",
                     "05": "Credito loja", "10": "Vale alimentacao", "11": "Vale refeicao", "12": "Vale presente",
                     "13": "Vale combustivel", "14": "Duplicata mercantil", "15": "Boleto", "16": "Deposito",
                     "17": "Pix", "18": "Transferencia", "19": "Fidelidade/cashback", "20": "Pix (estatico)",
                     "21": "Credito em loja", "90": "Sem pagamento", "99": "Outros"}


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
        pdf.set_font("Helvetica", "", 6.5)
        for linha in _tributos_item(det):
            pdf.multi_cell(0, 3.2, new_x="LMARGIN", new_y="NEXT", text=_latin(linha))
        pdf.set_font("Helvetica", "", 7)
    pdf.ln(1)
    pdf.set_font("Helvetica", "B", 10)
    pdf.multi_cell(0, 5, new_x="LMARGIN", new_y="NEXT", text=_latin(f"VALOR TOTAL R$ {_brl(_t(root, 'vNF'))}"))
    a_pagar = _t(root, "vNFTot") or _t(root, "vNF")          # vNFTot: total já com IBS/CBS/IS, quando o XML traz
    pdf.multi_cell(0, 5, new_x="LMARGIN", new_y="NEXT", text=_latin(f"VALOR A PAGAR R$ {_brl(a_pagar)}"))
    pdf.set_font("Helvetica", "", 7)
    for pag in root.xpath(".//*[local-name()='detPag']"):
        forma = _FORMAS_PAGAMENTO.get(_t(pag, "tPag"), _t(pag, "xPag") or "Pagamento")
        pdf.multi_cell(0, 3.5, new_x="LMARGIN", new_y="NEXT", text=_latin(f"{forma}  R$ {_brl(_t(pag, 'vPag'))}"))
    if _dec(_t(root, "vTroco")):
        pdf.multi_cell(0, 3.5, new_x="LMARGIN", new_y="NEXT", text=_latin(f"Troco  R$ {_brl(_t(root, 'vTroco'))}"))
    tributos = _tributos_totais(root)
    if tributos:
        pdf.ln(1)
        pdf.set_font("Helvetica", "B", 7.5)
        pdf.multi_cell(0, 3.8, new_x="LMARGIN", new_y="NEXT", text="TRIBUTOS MERAMENTE INFORMATIVOS", align="C")
        pdf.set_font("Helvetica", "", 7)
        for rotulo, valor in tributos:
            pdf.multi_cell(0, 3.5, new_x="LMARGIN", new_y="NEXT", text=_latin(f"{rotulo}  R$ {_brl(valor)}"))
        pdf.set_font("Helvetica", "", 6.5)
        pdf.multi_cell(0, 3.2, new_x="LMARGIN", new_y="NEXT",
                       text="(ja incluidos no preco - nao somar ao total)", align="C")
        pdf.set_font("Helvetica", "", 7)
    pdf.ln(1)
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
