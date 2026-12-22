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
from datetime import datetime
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


def nome_arquivo(tipo: str, chave: str, formato: str = "completo") -> str:
    if formato and formato != "completo":
        return f"{_NOME.get(tipo, 'documento')}-{formato}-{chave}.pdf"
    return f"{_NOME.get(tipo, 'documento')}-{chave}.pdf"


def rodape(env=None) -> str:
    """Rodapé da DANFE: quando foi impressa (fuso da empresa), site e versão do sistema."""
    agora = clock.local(clock.now(), env)
    return f"Impresso em {agora:%d/%m/%Y às %H:%M} | mooduo.com.br | Mooduo v{__version__}"


# Faixa não fiscal reservada exclusivamente para a identificação da impressão.
# A4 e etiqueta conservam a dimensão original. No DANFSe, a faixa fica dentro
# da moldura original, abaixo das informações complementares (e do canhoto).
_MARGEM_RODAPE = 10


def _com_rodape(relatorio, texto, *, danfse=False):
    """Acrescenta o mesmo rodapé a cada página, inclusive continuações."""
    class ComRodape(relatorio):
        def _draw_complementary_info(self):
            if not danfse:
                return super()._draw_complementary_info()
            # A NT da NFS-e usa margens externas de 2 mm. Reserve a faixa
            # dentro da moldura sem alterar as outras dimensões normativas.
            margem = self.b_margin
            self.b_margin = margem + 5
            try:
                return super()._draw_complementary_info()
            finally:
                self.b_margin = margem

        def footer(self):
            super().footer()
            self.set_y(-7)
            self.set_x(self.l_margin)
            self.set_text_color(75, 75, 75)
            self.set_font("Helvetica", "", 7 if self.w >= 100 else 6.2)
            largura = self.epw - 2
            if self.get_string_width(texto) > largura:
                # Em bobinas/etiquetas estreitas, mantenha o texto inteiro
                # em duas linhas, em vez de cortar ou reduzir a fonte.
                data, site, versao = texto.split(" | ", 2)
                self.set_y(-9 if not danfse else -7)
                self.multi_cell(0, 3, data + "\n" + site + " | " + versao, align="C")
            else:
                self.cell(0, 3.5, texto, align="C")

    return ComRodape


def _t(root, nome: str) -> str:
    if root is None:
        return ""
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
    if raiz is None:
        return None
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


def _gerar_nfce(xml: str, env=None, *, situacao="", tipo2=False) -> bytes:
    from fpdf import FPDF

    root = etree.fromstring(xml.encode("utf-8") if isinstance(xml, str) else xml)
    qr = _t(root, "qrCode")
    itens = root.xpath(".//*[local-name()='det']")
    # Bobina: mede o conteúdo para não produzir uma página só com o rodapé.
    # Limite de altura do PDF para documentos longos; os demais paginam normalmente.
    PDF = _com_rodape(FPDF, rodape(env))

    def criar_pdf(altura, *, medir=False):
        p = PDF(orientation="P", unit="mm", format=(80, altura))
        p.set_auto_page_break(auto=not medir, margin=_MARGEM_RODAPE)
        p.set_margins(5, 5, 5)
        p.add_page()
        return p

    medindo = True
    pdf = criar_pdf(1000, medir=True)

    def fonte(estilo="", tamanho=7.5, cinza=False):
        pdf.set_font("Helvetica", estilo, tamanho)
        pdf.set_text_color(90, 90, 90) if cinza else pdf.set_text_color(0, 0, 0)

    def centro(texto, altura=3.8):
        pdf.multi_cell(0, altura, new_x="LMARGIN", new_y="NEXT", text=_latin(texto), align="C")

    def esquerda(texto, altura=3.8):
        pdf.multi_cell(0, altura, new_x="LMARGIN", new_y="NEXT", text=_latin(texto))

    def par(rotulo, valor, altura=4.0):
        """Rótulo à esquerda e valor alinhado à direita, na mesma linha (coluna de valores do cupom)."""
        pdf.cell(46, altura, text=_latin(rotulo))
        pdf.cell(24, altura, new_x="LMARGIN", new_y="NEXT", text=_latin(valor), align="R")

    def traco():
        pdf.ln(1.2)
        pdf.set_dash_pattern(dash=1.2, gap=1.2)
        pdf.line(5, pdf.get_y(), 75, pdf.get_y())
        pdf.set_dash_pattern()
        pdf.ln(1.8)

    def cnpj_formatado(digitos: str) -> str:
        d = "".join(c for c in digitos if c.isdigit())
        return f"{d[:2]}.{d[2:5]}.{d[5:8]}/{d[8:12]}-{d[12:]}" if len(d) == 14 else digitos

    def cep_formatado(digitos: str) -> str:
        d = "".join(c for c in digitos if c.isdigit())
        return f"{d[:5]}-{d[5:]}" if len(d) == 8 else digitos

    def qtd_formatada(valor: str) -> str:
        texto = f"{_dec(valor):.4f}".rstrip("0").rstrip(".")
        return texto.replace(".", ",") or "0"

    pendente = situacao == "contingencia" or (_t(root, "tpEmis") == "9" and not _t(root, "nProt"))
    def desenhar_via(via=""):
        # As informações do emitente e do destinatário são escopadas aos respectivos grupos.
        emit = _secao(root, "emit")
        dest = _secao(root, "dest")
        icms = _secao(root, "ICMSTot")
        total_xml = _secao(root, "total")
        fonte("B", 11)
        centro(_t(emit, "xFant") or _t(emit, "xNome"), 5)
        fonte("", 7.5)
        if _t(emit, "xFant") and _t(emit, "xNome") != _t(emit, "xFant"):
            centro(_t(emit, "xNome"))
        documento = f"CNPJ {cnpj_formatado(_t(emit, 'CNPJ'))}" if _t(emit, "CNPJ") else f"CPF {_t(emit, 'CPF')}"
        centro(f"{documento}   IE {_t(emit, 'IE')}")
        endereco = ", ".join(x for x in (_t(emit, "xLgr"), _t(emit, "nro"), _t(emit, "xCpl"), _t(emit, "xBairro")) if x)
        if endereco:
            centro(endereco)
        cidade = f"{_t(emit, 'xMun')}/{_t(emit, 'UF')}".strip("/")
        centro("   ".join(x for x in (cidade, f"CEP {cep_formatado(_t(emit, 'CEP'))}" if _t(emit, "CEP") else "") if x))
        if _t(emit, "fone"):
            centro(f"Fone {_t(emit, 'fone')}")
        traco()
        if pendente:
            fonte("B", 9)
            centro("EMITIDA EM CONTINGÊNCIA")
            centro("Pendente de autorização")
            traco()
        fonte("B", 9)
        centro("DANFE SIMPLIFICADO - TIPO 2" if tipo2 else "DANFE NFC-e - Documento Auxiliar", 4.4)
        fonte("", 7.5)
        centro("da Nota Fiscal Eletrônica" if tipo2 else "da Nota Fiscal de Consumidor Eletrônica")
        centro(f"Série {_t(root, 'serie')}   n. {_t(root, 'nNF')}")
        if situacao == "cancelada":
            fonte("B", 9)
            centro(("NF-e" if tipo2 else "NFC-e") + " CANCELADA - SEM VALOR FISCAL")
        if _t(root, "tpAmb") == "2":
            fonte("B", 7.5)
            centro("EMITIDA EM HOMOLOGAÇÃO - SEM VALOR FISCAL")
        traco()
        fonte("B", 7)
        par("ITEM   DESCRIÇÃO", "TOTAL", 3.6)
        fonte("", 7, cinza=True)
        esquerda("     QTD UN x VL UNIT", 3.4)
        fonte("", 7.5)
        for numero, det in enumerate(itens, 1):
            codigo = _t(det, "cProd")
            esquerda(f"{numero:03d}  {codigo + '  ' if codigo else ''}{_t(det, 'xProd')}")
            par(f"     {qtd_formatada(_t(det, 'qCom'))} {_t(det, 'uCom')} x {_brl(_t(det, 'vUnCom'))}",
                _brl(_t(det, "vProd")), 3.8)
            fonte("", 6.8, cinza=True)
            for linha in _tributos_item(det):
                esquerda("   " + linha.strip(), 3.3)
            fonte("", 7.5)
        traco()
        par("QTD. TOTAL DE ITENS", str(len(itens)))
        fonte("B", 9)
        bruto = _t(icms, "vProd") or sum((_dec(_t(det, "vProd")) for det in itens), Decimal("0"))
        par("VALOR TOTAL R$", _brl(bruto), 4.6)
        fonte("", 7.5)
        for rotulo, tag in (("Desconto R$", "vDesc"), ("Frete R$", "vFrete"), ("Seguro R$", "vSeg"), ("Outras despesas R$", "vOutro")):
            if _dec(_t(icms, tag)):
                par(rotulo, _brl(_t(icms, tag)))
        a_pagar = _t(total_xml, "vNFTot") or _t(icms, "vNF")
        fonte("B", 11)
        par("VALOR A PAGAR R$", _brl(a_pagar), 5.4)
        traco()
        fonte("B", 7)
        par("FORMA DE PAGAMENTO", "VALOR PAGO R$", 3.6)
        fonte("", 7.5)
        for pag in root.xpath(".//*[local-name()='detPag']"):
            forma = _FORMAS_PAGAMENTO.get(_t(pag, "tPag"), _t(pag, "xPag") or "Pagamento")
            par(forma, _brl(_t(pag, "vPag")))
        if _dec(_t(root, "vTroco")):
            par("Troco R$", _brl(_t(root, "vTroco")))
        tributos = _tributos_totais(root)
        if tributos:
            traco()
            fonte("B", 7.5)
            centro("TRIBUTOS MERAMENTE INFORMATIVOS", 4.2)
            fonte("", 7.5)
            for rotulo, valor in tributos:
                par(f"  {rotulo} R$", _brl(valor), 3.8)
            fonte("I", 6.8, cinza=True)
            centro("(já incluídos no preço - não somar ao total)", 3.4)
            fonte("", 7.5)
        traco()
        fonte("", 7, cinza=True)
        centro("Consulte pela Chave de Acesso", 3.4)
        if _t(root, "urlChave"):
            centro(_t(root, "urlChave"), 3.4)
        ids = root.xpath(".//*[local-name()='infNFe']/@Id")
        chave = _t(root, "chNFe") or ((ids[0][3:] if ids and ids[0].startswith("NFe") else "") if ids else "")
        fonte("", 6.5)
        centro(_chave_formatada(chave), 3.6)
        fonte("", 7.5)
        consumidor = next((f"{tag} {_t(dest, tag)}" for tag in ("CPF", "CNPJ", "idEstrangeiro") if _t(dest, tag)), "")
        centro(f"CONSUMIDOR {consumidor}" if consumidor else "CONSUMIDOR NÃO IDENTIFICADO")
        if _t(dest, "xNome"):
            centro(_t(dest, "xNome"))
        endereco_dest = ", ".join(x for x in (_t(dest, "xLgr"), _t(dest, "nro"), _t(dest, "xCpl"), _t(dest, "xBairro"), _t(dest, "xMun"), _t(dest, "UF")) if x)
        if endereco_dest:
            centro(endereco_dest)
        if _t(root, "dhEmi"):
            centro(f"Emissão {_datahora_xml(_t(root, 'dhEmi'), env)}")
        if via:
            centro(via)
        if pendente:
            fonte("B", 9)
            centro("EMITIDA EM CONTINGÊNCIA")
            centro("Pendente de autorização")
            fonte("", 7.5)
        else:
            if _t(root, "nProt"):
                centro(f"Protocolo {_t(root, 'nProt')}", 3.8)
            if _t(root, "dhRecbto"):
                centro(f"Autorização {_datahora_xml(_t(root, 'dhRecbto'), env)}")
        if qr and medindo:
            pdf.ln(36)
        elif qr:
            try:
                import qrcode
                img = qrcode.make(qr)
                buf = BytesIO()
                img.save(buf, format="PNG")
                buf.seek(0)
                pdf.ln(2)
                pdf.image(buf, x=23, w=34)
            except Exception as erro:  # noqa: BLE001
                if tipo2:
                    raise ErroImpressao("Não foi possível desenhar o QR Code exigido no Tipo 2.") from erro
                log.warning("QR Code da NFC-e nao desenhado: %s", erro)
                centro("QR Code indisponível. Consulte pela chave de acesso.")
        if _t(icms, "vTotTrib"):
            centro(f"Tributos aproximados (Lei 12.741/2012): R$ {_brl(_t(icms, 'vTotTrib'))}")
        for tag in ("infAdFisco", "infCpl"):
            if _t(root, tag):
                esquerda(_t(root, tag))
    vias = ("Via Consumidor", "Via do Estabelecimento") if pendente else ("",)
    desenhar_via(vias[-1])
    altura = min(1000, max(60, float(pdf.get_y()) + _MARGEM_RODAPE + 2))
    medindo = False
    pdf = criar_pdf(altura)
    for n, via in enumerate(vias):
        if n:
            pdf.add_page()
        desenhar_via(via)
    out = pdf.output()
    return bytes(out) if isinstance(out, (bytes, bytearray)) else out.encode("latin-1")

def _datahora_xml(valor: str, env=None) -> str:
    try:
        instante = datetime.fromisoformat(valor)
        # O offset do XML já representa o local de emissão quando fornecido.
        if instante.utcoffset() is not None and instante.utcoffset().total_seconds() == 0:
            instante = clock.local(instante, env)
        return instante.strftime("%d/%m/%Y %H:%M:%S")
    except ValueError:
        return valor


def _danfe_com_total_comercial(xml, config, relatorio):
    """Escolhe o novo leiaute aprovado somente na vigência da NT 2026.010."""
    from brazilfiscalreport.danfe import DanfeLayout
    from brazilfiscalreport.danfe.config import Margins
    from brazilfiscalreport.danfe.danfe import resolve_layout

    if resolve_layout(xml, config.layout) != DanfeLayout.NT_2026_010:
        return relatorio(xml=xml, config=config)

    from .danfe_rtc import DanfeMooduoRTC

    raiz = etree.fromstring(xml.encode("utf-8"))
    if _t(_secao(raiz, "ide"), "tpImp") != "2":
        config.margins = Margins(top=9, right=10, bottom=10, left=10)
    return DanfeMooduoRTC(xml=xml, config=config)


def gerar(tipo: str, xml: str | bytes, env=None, *, situacao="") -> bytes:
    """XML → bytes de um PDF. Levanta ``ErroImpressao`` com um motivo legível."""
    if tipo not in EMITIDOS_IMPRIMIVEIS:
        raise ErroImpressao("só a NF-e, a NFC-e, o CT-e, o MDF-e e a NFS-e completos têm layout de impressão; "
                            "um resumo não tem itens nem totais para imprimir")
    if tipo == "nfce":
        texto = xml if isinstance(xml, str) else xml.decode("utf-8-sig", "replace")
        try:
            pdf = _gerar_nfce(texto, env, situacao=situacao) if situacao else _gerar_nfce(texto, env)
        except Exception as erro:  # noqa: BLE001
            raise ErroImpressao(f"não consegui montar o DANFE NFC-e: {erro}") from erro
        if not pdf:
            raise ErroImpressao("a biblioteca devolveu um PDF vazio")
        return bytes(pdf)
    try:
        if tipo == "nfe":
            from brazilfiscalreport.danfe import Danfe as Relatorio
        elif tipo == "mdfe":
            from brazilfiscalreport.damdfe import Damdfe
            from .impressao_transporte import DamdfeMooduo as Relatorio
        elif tipo == "nfse_nacional":
            from brazilfiscalreport.danfse import Danfse as Relatorio
        else:
            from brazilfiscalreport.dacte import Dacte
            from .impressao_transporte import DacteMooduo as Relatorio
    except ImportError as erro:
        raise ErroImpressao("falta a biblioteca de impressão (brazilfiscalreport) neste servidor") from erro
    texto = xml if isinstance(xml, str) else xml.decode("utf-8-sig", "replace")
    try:
        # A revisão visual foi validada no modal rodoviário; preserve o
        # renderizador anterior nos demais modais e em paisagem.
        if tipo in ("cte", "mdfe"):
            raiz_transporte = etree.fromstring(texto.encode("utf-8"))
            ide = _secao(raiz_transporte, "ide")
            modal = _t(ide, "modal")
            if tipo == "cte" and (modal != "01" or _t(ide, "tpImp") == "2"):
                Relatorio = Dacte
            elif tipo == "mdfe" and modal != "1":
                Relatorio = Damdfe
        if tipo == "nfe":
            raiz = etree.fromstring(texto.encode("utf-8"))
            if _t(_secao(raiz, "ide"), "tpImp") == "6":
                return gerar_formato(texto, "varejo", env, situacao=situacao)
            # o carimbo de rodapé da biblioteca reserva espaço abaixo do conteúdo: não sobrepõe o leiaute
            from brazilfiscalreport.danfe import DanfeConfig, FooterStamp

            config = DanfeConfig(footer_stamp=FooterStamp(text=rodape(env)), watermark_cancelled=situacao == "cancelada")
            pdf = _danfe_com_total_comercial(texto, config, Relatorio).output()
        elif tipo == "cte":
            from brazilfiscalreport.dacte import DacteConfig
            config = DacteConfig(watermark_cancelled=situacao == "cancelada")
            config.margins.bottom = _MARGEM_RODAPE
            pdf = _com_rodape(Relatorio, rodape(env))(xml=texto, config=config).output()
        elif tipo == "nfse_nacional":
            from brazilfiscalreport.danfse import DanfseConfig
            config = DanfseConfig(watermark_cancelled=situacao == "cancelada")
            pdf = _com_rodape(Relatorio, rodape(env), danfse=True)(xml=texto, config=config).output()
        elif tipo == "mdfe":
            from brazilfiscalreport.damdfe import DamdfeConfig
            if situacao == "cancelada":
                raise ErroImpressao("MDF-e cancelado: consulte o XML e o evento de cancelamento.")
            config = DamdfeConfig()
            config.margins.bottom = _MARGEM_RODAPE
            pdf = _com_rodape(Relatorio, rodape(env))(xml=texto, config=config).output()
    except Exception as erro:  # noqa: BLE001 — a biblioteca falha com mensagens internas em variações de XML que não cobre
        raise ErroImpressao(f"não consegui montar o {_NOME[tipo]}: {erro}") from erro
    if not pdf:
        raise ErroImpressao("a biblioteca devolveu um PDF vazio")
    return bytes(pdf)


# ------------------------------------------------------------------ formatos do DANFE (NF-e modelo 55)
# Ajuste SINIEF 07/05, cláusula nona: simplificado (venda fora do estabelecimento, § 5º-A),
# simplificado tipo 2/varejo (NF-e no lugar de NFC-e, § 5º-D) e simplificado-etiqueta (§ 15,
# NT 2020.004). São leiautes normativos com código de barras da chave: nativos, a partir do XML.
# O "informe" não é normativo: é um resumo da nota, e também existe como view de relatório
# editável no Studio (mooduo_dfe.informe_nota_report, sobre dfe.documento).
FORMATOS_DANFE = {
    "simplificado": "DANFE Simplificado",
    "varejo": "DANFE Simplificado - Tipo 2 (varejo)",
    "etiqueta": "DANFE Simplificado - Etiqueta",
    "informe": "Informe de Nota Fiscal",
}


def _codigo_barras_png(chave: str) -> BytesIO | None:
    digitos = "".join(c for c in chave if c.isdigit())
    if len(digitos) != 44:
        return None
    try:
        import barcode
        from barcode.writer import ImageWriter

        buf = BytesIO()
        barcode.get("code128", digitos, writer=ImageWriter()).write(
            buf, options={"write_text": False, "module_height": 12.0, "quiet_zone": 2.0})
        buf.seek(0)
        return buf
    except Exception as erro:  # noqa: BLE001
        log.warning("codigo de barras da chave nao desenhado: %s", erro)
        return None


def _gerar_danfe_compacto(xml: str, formato: str, env=None, *, situacao="") -> bytes:
    """DANFE simplificado, varejo (tipo 2) e informe: extrato 80 mm (informe em A4) a partir do XML."""
    from fpdf import FPDF

    root = etree.fromstring(xml.encode("utf-8") if isinstance(xml, str) else xml)
    informe = formato == "informe"
    modelo = _t(_secao(root, "ide"), "mod")
    if modelo != "55" and not (informe and modelo == "65"):
        raise ErroImpressao("Este formato exige NF-e modelo 55.")
    varejo = formato == "varejo"
    if varejo:
        if (_t(root, "mod") != "55" or _t(root, "tpImp") != "6" or _t(root, "indFinal") != "1"
                or _t(root, "indPres") not in ("1", "4", "5") or _secao(root, "NFref") is not None):
            raise ErroImpressao("Tipo 2 exige NF-e emitida para esse formato e operação elegível (tpImp=6).")
        if not _t(root, "qrCode") or not _t(root, "urlChave"):
            raise ErroImpressao("Tipo 2 exige QR Code e URL de consulta no XML. Não é possível substituir pelo código de barras.")
        return _gerar_nfce(xml, env, situacao=situacao, tipo2=True)
    PDF = _com_rodape(FPDF, rodape(env))
    pdf = PDF(orientation="P", unit="mm", format="A4" if informe else (80, 220))
    pdf.set_auto_page_break(auto=True, margin=_MARGEM_RODAPE)
    pdf.set_margins(12 if informe else 5, 10 if informe else 5, 12 if informe else 5)
    pdf.add_page()
    direita = 198 if informe else 75
    rotulo_w = 130 if informe else 46
    valor_w = (direita - (12 if informe else 5)) - rotulo_w

    def fonte(estilo="", tamanho=8, cinza=False):
        pdf.set_font("Helvetica", estilo, tamanho if informe else max(6.5, tamanho - 0.5))
        pdf.set_text_color(90, 90, 90) if cinza else pdf.set_text_color(0, 0, 0)

    def centro(texto, altura=4.0):
        pdf.multi_cell(0, altura, new_x="LMARGIN", new_y="NEXT", text=_latin(texto), align="C")

    def esquerda(texto, altura=4.0):
        pdf.multi_cell(0, altura, new_x="LMARGIN", new_y="NEXT", text=_latin(texto))

    def par(rotulo, valor, altura=4.2):
        pdf.cell(rotulo_w, altura, text=_latin(rotulo))
        pdf.cell(valor_w, altura, new_x="LMARGIN", new_y="NEXT", text=_latin(valor), align="R")

    def traco():
        pdf.ln(1.2)
        pdf.set_dash_pattern(dash=1.2, gap=1.2)
        pdf.line(12 if informe else 5, pdf.get_y(), direita, pdf.get_y())
        pdf.set_dash_pattern()
        pdf.ln(1.8)

    emit = _secao(root, "emit")
    dest = _secao(root, "dest")
    fonte("B", 12)
    centro(_t(emit, "xFant") or _t(emit, "xNome"), 5.5)
    fonte("", 8)
    centro(f"CNPJ {_t(emit, 'CNPJ')}   IE {_t(emit, 'IE')}   {_t(emit, 'UF')}")
    traco()
    fonte("B", 10)
    centro(FORMATOS_DANFE[formato].upper().replace(" (VAREJO)", ""), 5)
    if situacao == "cancelada":
        centro("DOCUMENTO CANCELADO - SEM VALOR FISCAL")
    fonte("", 8)
    tipo_op = "SAÍDA" if _t(root, "tpNF") == "1" else "ENTRADA"
    emissao = _t(root, "dhEmi")[:10]
    emissao = f"{emissao[8:10]}/{emissao[5:7]}/{emissao[:4]}" if len(emissao) == 10 else emissao
    centro(f"{tipo_op}   Série {_t(root, 'serie')}   n. {_t(root, 'nNF')}   Emissão {emissao}")
    if situacao == "contingencia" or (_t(root, "tpEmis") not in ("", "1") and not _t(root, "nProt")):
        fonte("B", 8)
        centro("EMITIDA EM CONTINGÊNCIA - PENDENTE DE AUTORIZAÇÃO")
        fonte("", 8)
    if _t(root, "tpAmb") == "2":
        fonte("B", 8)
        centro("EMITIDA EM HOMOLOGAÇÃO - SEM VALOR FISCAL")
    traco()
    if dest is not None:
        fonte("B", 8)
        esquerda("DESTINATÁRIO", 4)
        fonte("", 8)
        esquerda(_t(dest, "xNome"))
        doc_dest = _t(dest, "CNPJ") or _t(dest, "CPF")
        esquerda("   ".join(x for x in (f"CNPJ/CPF {doc_dest}" if doc_dest else "",
                                         f"IE {_t(dest, 'IE')}" if _t(dest, "IE") else "",
                                         _t(dest, "UF")) if x))
        traco()
    if formato != "etiqueta":
        fonte("B", 7.5)
        par("ITEM   DESCRIÇÃO", "TOTAL", 3.8)
        fonte("", 8)
        for numero, det in enumerate(root.xpath(".//*[local-name()='det']"), 1):
            esquerda(f"{numero:03d}  {_t(det, 'cProd')}  {_t(det, 'xProd')}")
            qtd = f"{_dec(_t(det, 'qCom')):.4f}".rstrip("0").rstrip(".").replace(".", ",")
            par(f"     {qtd} {_t(det, 'uCom')} x {_brl(_t(det, 'vUnCom'))}", _brl(_t(det, "vProd")))
            fonte("", 7.5, cinza=True)
            for linha in _tributos_item(det):
                esquerda("   " + linha.strip(), 3.5)
            fonte("", 8)
        traco()
    fonte("B", 10)
    par("VALOR TOTAL DA NOTA R$", _brl(_t(_secao(root, "total"), "vNFTot") or _t(_secao(root, "ICMSTot"), "vNF")), 5.2)
    tributos = _tributos_totais(root)
    if tributos:
        traco()
        fonte("B", 8)
        centro("TRIBUTOS MERAMENTE INFORMATIVOS", 4.4)
        fonte("", 8)
        for rotulo, valor in tributos:
            par(f"  {rotulo} R$", _brl(valor), 4.0)
        fonte("I", 7.5, cinza=True)
        centro("(já incluídos no preço - não somar ao total)", 3.6)
    traco()
    ids = root.xpath(".//*[local-name()='infNFe']/@Id")
    chave = _t(root, "chNFe") or ((ids[0][3:] if ids and ids[0].startswith("NFe") else "") if ids else "")
    fonte("", 7.5, cinza=True)
    centro("CHAVE DE ACESSO", 3.6)
    fonte("", 8 if informe else 6.5)
    centro(_chave_formatada(chave), 4.0)
    barras = _codigo_barras_png(chave)
    if barras is not None:
        largura_barras = 120 if informe else 62
        pdf.image(barras, x=(210 - largura_barras) / 2 if informe else (80 - largura_barras) / 2, w=largura_barras)
        pdf.ln(2)
    fonte("", 8)
    if _t(root, "nProt") and situacao != "contingencia":
        centro(f"Protocolo de autorização {_t(root, 'nProt')}")
    qr = _t(root, "qrCode")          # NFC-e: o QR de consulta (infNFeSupl) também vai nos formatos compactos
    if qr:
        try:
            import qrcode
            img = qrcode.make(qr)
            buf = BytesIO()
            img.save(buf, format="PNG")
            buf.seek(0)
            pdf.ln(2)
            pdf.image(buf, x=(210 - 34) / 2 if informe else (80 - 34) / 2, w=34)
            pdf.ln(2)
        except Exception as erro:  # noqa: BLE001
            log.warning("QR Code nao desenhado no formato %s: %s", formato, erro)
    traco()
    if informe:
        fonte("B", 8)
        centro("Resumo informativo. Não substitui o DANFE ou o XML.")
    out = pdf.output()
    return bytes(out) if isinstance(out, (bytes, bytearray)) else out.encode("latin-1")


def formatos_disponiveis(tipo: str, xml: str, situacao: str) -> list[tuple[str, str]]:
    """A seleção de impressão não transforma uma NFC-e em NF-e nem muda tpImp."""
    if situacao not in ("autorizada", "cancelada"):
        return []
    if tipo == "nfce":
        return [("informe", FORMATOS_DANFE["informe"])]
    if tipo != "nfe":
        return []
    formatos = ["simplificado", "etiqueta", "informe"]
    try:
        raiz = etree.fromstring((xml or "").encode("utf-8"))
        if (_t(raiz, "mod") == "55" and _t(raiz, "tpImp") == "6" and _t(raiz, "indFinal") == "1"
                and _t(raiz, "indPres") in ("1", "4", "5") and _secao(raiz, "NFref") is None
                and _t(raiz, "qrCode") and _t(raiz, "urlChave")):
            formatos.insert(1, "varejo")
    except (ValueError, etree.XMLSyntaxError):
        pass
    return [(formato, FORMATOS_DANFE[formato]) for formato in formatos]


def gerar_formato(xml: str | bytes, formato: str, env=None, *, situacao="") -> bytes:
    """PDF de um formato do DANFE: simplificado, varejo, etiqueta ou informe (XML da NF-e autorizada)."""
    if formato not in FORMATOS_DANFE:
        raise ErroImpressao(f"formato desconhecido: {formato}. Use {', '.join(FORMATOS_DANFE)}.")
    texto = xml if isinstance(xml, str) else xml.decode("utf-8-sig", "replace")
    try:
        if formato == "etiqueta":
            from brazilfiscalreport.danfe import DanfeEtiqueta, DanfeEtiquetaConfig

            raiz = etree.fromstring(texto.encode("utf-8"))
            if _t(_secao(raiz, "ide"), "mod") != "55":
                raise ErroImpressao("Este formato exige NF-e modelo 55.")
            comercial = _t(_secao(raiz, "total"), "vNFTot")

            class EtiquetaComTotalComercial(DanfeEtiqueta):
                def _draw_total(self):
                    if comercial:
                        self._draw_row([("VALOR TOTAL DA NOTA FISCAL", f"R$ {_brl(comercial)}", 1, "B")])
                    else:
                        super()._draw_total()

            config = DanfeEtiquetaConfig(watermark_cancelled=situacao == "cancelada")
            config.margins.bottom = _MARGEM_RODAPE
            pdf = _com_rodape(EtiquetaComTotalComercial, rodape(env))(xml=texto, config=config).output()
        else:
            pdf = _gerar_danfe_compacto(texto, formato, env, situacao=situacao)
    except ErroImpressao:
        raise
    except Exception as erro:  # noqa: BLE001
        raise ErroImpressao(f"não consegui montar o {FORMATOS_DANFE[formato]}: {erro}") from erro
    if not pdf:
        raise ErroImpressao("a biblioteca devolveu um PDF vazio")
    return bytes(pdf)
