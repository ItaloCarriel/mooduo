"""DACTE 4.00 e DAMDFE 3.00b, com continuação de documentos sem truncamento.

Estende os cabeçalhos, código de barras, QR, quadros próprios de cada modal e
status da BrazilFiscalReport. Dados vêm do XML, não da venda ou dos cadastros
atuais. Referências: MOC DACTE Anexo II (atualizações NT CT-e 2026.004 v1.02 e
2026.005 SN), MOC DAMDFE Anexo II e NT MDF-e 2026.001 (CIOT). Nenhuma emissão
ou autorização é realizada por este módulo.
"""
from __future__ import annotations

from io import BytesIO

from barcode import Code128
from barcode.writer import SVGWriter
from brazilfiscalreport.dacte import Dacte
from brazilfiscalreport.damdfe import Damdfe
from brazilfiscalreport.generate_qrcode import make_qr_code_image
from brazilfiscalreport.utils import format_number
from fpdf.enums import MethodReturnValue

CTE = "{http://www.portalfiscal.inf.br/cte}"
MDFE = "{http://www.portalfiscal.inf.br/mdfe}"


def _txt(node, ns, tag):
    if node is None:
        return ""
    return (node.findtext(ns + tag) or "").strip()


def _valor(node, ns, tag):
    valor = _txt(node, ns, tag)
    return format_number(valor, 2) if valor else ""


def _nome(tag):
    return tag.rsplit("}", 1)[-1]


def _documentos_cte(inf_doc):
    docs = []
    for doc in list(inf_doc) if inf_doc is not None else []:
        tipo = _nome(doc.tag)
        chave = _txt(doc, CTE, "chave") or _txt(doc, CTE, "chNFe") or _txt(doc, CTE, "chCTe")
        if tipo == "infNFe" and chave:
            docs.append(("NF-e", chave))
        elif chave:
            docs.append((tipo, chave))
        elif tipo in ("infNF", "infOutros"):
            titulo = "NF" if tipo == "infNF" else "Outro documento"
            dados = [f"{t}: {_txt(doc, CTE, t)}" for t in ("mod", "serie", "nDoc", "nRoma", "nPed", "tpDoc", "descOutros", "dEmi")
                     if _txt(doc, CTE, t)]
            if dados:
                docs.append((titulo, " | ".join(dados)))
    return docs


def _documentos_mdfe(inf_doc):
    docs = []
    if inf_doc is None:
        return docs
    for mun in inf_doc.findall(MDFE + "infMunDescarga"):
        municipio = _txt(mun, MDFE, "xMunDescarga")
        for tipo, tag, label in (("infNFe", "chNFe", "NF-e"), ("infCTe", "chCTe", "CT-e"),
                                 ("infMDFeTransp", "chMDFe", "MDF-e")):
            for doc in mun.findall(MDFE + tipo):
                chave = _txt(doc, MDFE, tag)
                if chave:
                    docs.append((label, municipio, chave))
    return docs


def _partir_obs(texto, limite=230):
    if len(texto) <= limite:
        return texto, ""
    corte = texto.rfind(" ", 0, limite + 1)
    corte = corte if corte > 0 else limite
    return texto[:corte], texto[corte:].strip()


class _Continuacao:
    """Tabela com quebra explícita de páginas, cabeçalho e marca fiscal nativos."""

    def _linha_ajustada(self, largura, altura, texto, *, align="L"):
        """Preserva o texto completo nos campos do cabeçalho de altura fixa."""
        tamanho = self.font_size_pt
        medida = self.get_string_width(texto)
        if medida > largura - 2:
            self.set_font_size(tamanho * (largura - 2) / medida)
        self.cell(largura, altura, texto, align=align)
        self.set_font_size(tamanho)

    def _quadro_grid(self, titulo, linhas, *, nova_pagina=False, tamanho=8):
        if nova_pagina or self.get_y() + 14 > self.h - self.b_margin:
            self._pagina_continuacao()
        self._titulo_continuacao(titulo)
        for linha in linhas:
            x, y = self.l_margin, self.get_y()
            larguras = [self.epw * f for f, _, _ in linha]
            self.set_font(self.default_font, "", tamanho)
            alturas = [len(self.multi_cell(w - 2, 3.5, valor or "", dry_run=True,
                                          output=MethodReturnValue.LINES)) * 3.5 + 4
                       for w, (_, _, valor) in zip(larguras, linha)]
            altura = max(8, *alturas)
            if y + altura > self.h - self.b_margin:
                self._pagina_continuacao()
                self._titulo_continuacao(titulo + " - CONTINUAÇÃO")
                y = self.get_y()
            for w, (_, rotulo, valor) in zip(larguras, linha):
                self.rect(x, y, w, altura)
                self.set_xy(x + .5, y + .4)
                self.set_font(self.default_font, "", 6)
                self.cell(w - 1, 3, rotulo)
                self.set_xy(x + .5, y + 3.7)
                self.set_font(self.default_font, "", tamanho)
                self.multi_cell(w - 1, 3.5, valor or "")
                x += w
            self.set_xy(self.l_margin, y + altura)
        self.ln(1)

    def _pagina_continuacao(self):
        self.add_page(orientation=self.orientation if hasattr(self, "orientation") else "P")
        if isinstance(self, Dacte):
            self._draw_receipt()
        self._draw_header()
        self._draw_void_watermark()
        if isinstance(self, Damdfe):
            self._draw_contingency_watermark()
        self.set_xy(self.l_margin, self.get_y() + 3)

    def _titulo_continuacao(self, titulo):
        self.set_x(self.l_margin)
        self.set_font(self.default_font, "B", 8)
        self.cell(self.epw, 6, titulo, border=1, align="C", new_x="LMARGIN", new_y="NEXT")

    def _linha_texto(self, texto, titulo):
        self.set_font(self.default_font, "", 8)
        # Medição e quebra de linhas usam a mesma largura da impressão.
        linhas = self.multi_cell(self.epw - 2, 4.3, texto, dry_run=True, output=MethodReturnValue.LINES)
        for linha in linhas:
            if self.get_y() + 5.3 > self.h - self.b_margin:
                self._pagina_continuacao()
                self._titulo_continuacao(titulo)
                self.set_font(self.default_font, "", 8)
            self.set_x(self.l_margin)
            self.cell(self.epw, 5.3, linha, border="LRB", new_x="LMARGIN", new_y="NEXT")

    def _imprimir_continuacao(self, titulo, textos, *, nova_pagina=True):
        textos = [t for t in textos if t]
        if not textos:
            return
        if nova_pagina or self.get_y() + 12 > self.h - self.b_margin:
            self._pagina_continuacao()
        self._titulo_continuacao(titulo)
        for texto in textos:
            self._linha_texto(texto, titulo)
        self.ln(2)


class DacteMooduo(_Continuacao, Dacte):
    def _draw_header(self):
        if self.orientation != "P":
            return super()._draw_header()
        # Cabeçalho A4: conserva identificação, emitente, modal, tipo, tomador,
        # natureza, chave e protocolo. A área de barras precisa ter >= 115 mm
        # e altura de barras >= 8 mm conforme MOC CT-e, seção 6.2.1.
        x, y = self.l_margin, self.get_y() + 4
        # A biblioteca também inicializa atributos usados nos quadros abaixo.
        anterior = (self.get_x(), self.get_y())
        with self._disable_writing():
            super()._draw_header()
        self.set_xy(*anterior)
        esquerda = 65
        direita = self.epw - esquerda
        xr = x + esquerda
        h = 62

        def campo(cx, cy, w, hh, rotulo, valor, *, tamanho=7, bold=False):
            self.rect(cx, cy, w, hh)
            self.set_xy(cx + .6, cy + .4)
            self.set_font(self.default_font, "", 6)
            self.cell(w - 1.2, 3, rotulo)
            self.set_font(self.default_font, "B" if bold else "", tamanho)
            self.set_xy(cx + .6, cy + 3.5)
            if hh <= 8:
                self._linha_ajustada(w - 1.2, hh - 3.5, valor)
            else:
                self.multi_cell(w - 1.2, 3, valor)

        self.rect(x, y, esquerda, 29)
        self.set_xy(x + 1, y + 1)
        self.set_font(self.default_font, "B", 9)
        self._linha_ajustada(esquerda - 2, 4, self.emit_name, align="C")
        self.ln(4)
        # Cabeçalho reservado: se nome for muito extenso, usa fonte menor
        # para não deslocar os demais campos.
        endereco = self.emit.find(CTE + "enderEmit") if self.emit is not None else None
        linhas = [
            f"CNPJ: {self.emit_cnpj}  IE: {_txt(self.emit, CTE, 'IE')}",
            f"{_txt(endereco, CTE, 'xLgr')}, {_txt(endereco, CTE, 'nro')}",
            f"{_txt(endereco, CTE, 'xBairro')} - {_txt(endereco, CTE, 'xMun')}/{_txt(endereco, CTE, 'UF')}",
            f"CEP: {self.cep}  Fone: {self.fone}",
        ]
        self.set_font(self.default_font, "", 7)
        for linha in linhas:
            self.set_x(x + 1)
            self._linha_ajustada(esquerda - 2, 3.5, linha, align="C")
            self.ln(3.5)
        campo(x, y + 29, esquerda, 8, "TIPO DO CT-e", self.tp_cte, bold=True)
        campo(x, y + 37, esquerda, 8, "TIPO DO SERVIÇO", self.tp_serv, bold=True)
        campo(x, y + 45, esquerda, 8, "TOMADOR DO SERVIÇO", self.toma, bold=True)
        campo(x, y + 53, esquerda, 9, "CFOP - NATUREZA DA PRESTAÇÃO", f"{self.cfop} - {self.nat_op}", tamanho=6.5, bold=True)

        qr_largura = 35
        identificacao = direita - qr_largura
        self.rect(xr, y, identificacao, 34)
        self.set_xy(xr + 1, y + 1)
        self.set_font(self.default_font, "B", 15)
        self.cell(identificacao - 2, 5, "DACTE", align="C", new_x="LEFT", new_y="NEXT")
        self.set_font(self.default_font, "", 7)
        self.set_x(xr + 1)
        self.multi_cell(identificacao - 2, 3.5, "DOCUMENTO AUXILIAR DO CONHECIMENTO DE TRANSPORTE ELETRÔNICO", align="C")
        w = identificacao / 3
        for i, (lab, val) in enumerate((("MODELO", self.mod), ("SÉRIE", self.serie_cte), ("NÚMERO", self.nr_dacte))):
            campo(xr + i * w, y + 14, w, 8, lab, val, bold=True)
        campo(xr, y + 22, identificacao * .50, 12, "DATA E HORA DA EMISSÃO", f"{self.dt} {self.hr}", tamanho=7)
        campo(xr + identificacao * .50, y + 22, identificacao * .32, 12, "MODAL", self.modal, tamanho=6.5, bold=True)
        campo(xr + identificacao * .82, y + 22, identificacao * .18, 12, "FOLHA", f"{self.page_no()}/{{nb}}", bold=True)
        self.rect(xr + identificacao, y, qr_largura, 34)
        qr = _txt(self.inf_cte_supl, CTE, "qrCodCTe")
        if qr:
            self.image(make_qr_code_image(qr, box_size=10, border=4), x=xr + identificacao + 1.5, y=y + 1, w=32, h=32)
        else:
            self.set_xy(xr + identificacao, y + 14)
            self.set_font(self.default_font, "", 7)
            self.multi_cell(qr_largura, 3, "QR Code não informado", align="C")

        self.rect(xr, y + 34, direita, 11)
        barcode = BytesIO()
        Code128(self.key_cte, writer=SVGWriter()).write(barcode, options={
            "write_text": False, "module_height": 8, "quiet_zone": 3, "module_width": .22,
        })
        barcode.seek(0)
        largura_barras = max(115, min(125, direita - 2))
        self.image(barcode, x=xr + (direita - largura_barras) / 2, y=y + 34.5, w=largura_barras, h=10)
        chave = " ".join(self.key_cte[i:i+4] for i in range(0, len(self.key_cte), 4))
        campo(xr, y + 45, direita, 8, "CHAVE DE ACESSO", chave, tamanho=8, bold=True)
        # Etiqueta de consulta no cabeçalho, e protocolo somente se presente.
        self.rect(xr, y + 53, direita, 9)
        self.set_xy(xr + .5, y + 53.3)
        self.set_font(self.default_font, "", 6)
        self.cell(direita - 1, 3, "Consulta de autenticidade em www.cte.fazenda.gov.br")
        self.set_xy(xr + .5, y + 56.8)
        self.set_font(self.default_font, "B", 7)
        prot = self._get_usage_protocol()
        if self.protocol:
            prot = "PROTOCOLO DE AUTORIZAÇÃO: " + prot
        elif _txt(self.ide, CTE, "tpEmis") != "2":
            prot = "PROTOCOLO DE AUTORIZAÇÃO NÃO INFORMADO"
        self.cell(direita - 1, 4, prot, align="C")
        self.set_xy(x, y + h)

    def _get_usage_protocol(self):
        if _txt(self.ide, CTE, "tpEmis") == "2" and not _txt(self.inf_prot, CTE, "nProt"):
            # Imprimir o estado do XML existente, sem gerar contingência nova.
            return "EMISSÃO EM CONTINGÊNCIA OFFLINE - AUTORIZAÇÃO PENDENTE"
        return super()._get_usage_protocol()

    def _informacoes_rtc(self):
        linhas = []
        for grupo, tag, rotulo in (
            (self.v_prest, "vTPrestLiq", "Valor líquido da prestação (sem tributos)"),
            (self.imp, "vTotDFe", "Valor total do documento fiscal"),
        ):
            v = _valor(grupo, CTE, tag)
            if v:
                linhas.append(f"{rotulo}: R$ {v}")
        grupo = self.imp_ibscbs.find(CTE + "gIBSCBS") if self.imp_ibscbs is not None else None
        if grupo is not None:
            cbs = grupo.find(CTE + "gCBS")
            for no, tag, rotulo in ((grupo, "vIBS", "IBS"), (cbs, "vCBS", "CBS")):
                valor = _valor(no, CTE, tag)
                if valor:
                    linhas.append(f"{rotulo}: R$ {valor}")
        # A NT 2026.005 SN separa os valores de IBS e CBS do Simples.
        sn = self.imp_ibscbs.find(".//" + CTE + "gTribSN") if self.imp_ibscbs is not None else None
        if sn is not None:
            for tag, rotulo in (("vIBSSN", "IBS Simples Nacional"), ("vCBSSN", "CBS Simples Nacional")):
                v = _valor(sn, CTE, tag)
                if not v:
                    v = next((_valor(c, CTE, tag) for c in sn if _valor(c, CTE, tag)), "")
                if v:
                    linhas.append(f"{rotulo}: R$ {v}")
        return linhas

    def _draw_documents_obs(self):
        # O gerador original imprime a primeira página e somente UMA
        # continuação, independentemente do volume. Com 300 chaves, parte
        # ficava fora da página. Deixar no primeiro quadro apenas NF-e que
        # cabem e construir as folhas restantes com o mesmo cabeçalho.
        documents = _documentos_cte(self.inf_doc)
        primeiras = [ch for tipo, ch in documents if tipo == "NF-e"][:24]
        self._documentos_restantes = []
        sobram = list(primeiras)
        for tipo, chave in documents:
            if tipo == "NF-e" and chave in sobram:
                sobram.remove(chave)
            else:
                self._documentos_restantes.append((tipo, chave))
        self.inf_doc_list = primeiras
        texto = " ".join(self.obs_dacte_list + self._informacoes_rtc())
        primeira_obs, self._obs_restante = _partir_obs(texto)
        if self._documentos_restantes or self._obs_restante:
            primeira_obs = (primeira_obs + " Continuação nas folhas seguintes.").strip()
        self.obs_dacte_list = [primeira_obs]
        return super()._draw_documents_obs()

    def _add_new_page(self, config):
        # Cada nova folha tem a identificação do CT-e, QR e o carimbo de
        # homologação/cancelamento. Não usar a única folha extra do upstream.
        documentos = self._documentos_restantes
        if documentos:
            linhas = []
            for i in range(0, len(documentos), 2):
                campos = []
                for tipo, chave in documentos[i:i+2]:
                    numero = chave[22:25] + "/" + chave[25:34] if len(chave) == 44 and tipo == "NF-e" else ""
                    campos.extend([(.06, "TIPO DOC", tipo), (.28, "CNPJ/CHAVE", chave), (.16, "SÉRIE/NRO. DOCUMENTO", numero)])
                if len(campos) == 3:
                    campos.extend([(.06, "", ""), (.28, "", ""), (.16, "", "")])
                linhas.append(campos)
            self._quadro_grid("DOCUMENTOS ORIGINÁRIOS - CONTINUAÇÃO", linhas, nova_pagina=True, tamanho=6)
        self._imprimir_continuacao("OBSERVAÇÕES - CONTINUAÇÃO", [self._obs_restante])


class DamdfeMooduo(_Continuacao, Damdfe):
    def _rodoviario(self):
        return _txt(self.ide, MDFE, "modal") == "1"

    def _draw_header(self):
        if not self._rodoviario():
            return super()._draw_header()
        x, y = self.l_margin, self.get_y()
        esquerda = 65
        direita = self.epw - esquerda
        xr = x + esquerda
        self.rect(x, y, esquerda, 34)
        self.set_xy(x + 1, y + 1)
        self.set_font(self.default_font, "B", 9)
        self._linha_ajustada(esquerda - 2, 4, _txt(self.emit, MDFE, "xNome"), align="C")
        self.ln(4)
        ender = self.emit.find(MDFE + "enderEmit") if self.emit is not None else None
        linhas = [
            f"CNPJ/CPF: {_txt(self.emit, MDFE, 'CNPJ') or _txt(self.emit, MDFE, 'CPF')}",
            f"IE: {_txt(self.emit, MDFE, 'IE')}",
            f"{_txt(ender, MDFE, 'xLgr')}, {_txt(ender, MDFE, 'nro')}",
            f"{_txt(ender, MDFE, 'xBairro')} - {_txt(ender, MDFE, 'xMun')}/{_txt(ender, MDFE, 'UF')}",
            f"CEP: {_txt(ender, MDFE, 'CEP')}  Fone: {_txt(ender, MDFE, 'fone')}",
        ]
        self.set_font(self.default_font, "", 7)
        for linha in linhas:
            self.set_x(x + 1)
            self._linha_ajustada(esquerda - 2, 3.5, linha, align="C")
            self.ln(3.5)
        qr_w = 35
        ident = direita - qr_w
        self.rect(xr, y, ident, 34)
        self.set_xy(xr + 1, y + 1)
        self.set_font(self.default_font, "B", 15)
        self.cell(ident - 2, 5, "DAMDFE", align="C", new_x="LEFT", new_y="NEXT")
        self.set_font(self.default_font, "", 7)
        self.set_x(xr + 1)
        self.multi_cell(ident - 2, 3.5, "DOCUMENTO AUXILIAR DO MANIFESTO ELETRÔNICO DE DOCUMENTOS FISCAIS", align="C")
        dados = [("MODELO", _txt(self.ide, MDFE, "mod")), ("SÉRIE", _txt(self.ide, MDFE, "serie")),
                 ("NÚMERO", _txt(self.ide, MDFE, "nMDF")), ("FOLHA", f"{self.page_no()}/{{nb}}")]
        for i, (l, v) in enumerate(dados):
            w = ident / 4
            self.rect(xr + i*w, y + 14, w, 9)
            self.set_xy(xr + i*w + .5, y + 14.5)
            self.set_font(self.default_font, "", 6)
            self.cell(w - 1, 3, l)
            self.set_xy(xr + i*w + .5, y + 18)
            self.set_font(self.default_font, "B", 8)
            self.cell(w - 1, 4, v)
        self.rect(xr, y + 23, ident, 11)
        self.set_xy(xr + 1, y + 24)
        self.set_font(self.default_font, "", 6)
        self.cell(ident - 2, 3, "DATA E HORA DA EMISSÃO")
        self.set_xy(xr + 1, y + 27.5)
        self.set_font(self.default_font, "B", 8)
        self.cell(ident - 2, 5, _txt(self.ide, MDFE, "dhEmi").replace("T", " "))
        self.rect(xr + ident, y, qr_w, 34)
        qr = _txt(self.inf_mdfe_supl, MDFE, "qrCodMDFe")
        if qr:
            self.image(make_qr_code_image(qr, box_size=10, border=4), x=xr + ident + 1.5, y=y + 1, w=32, h=32)
        else:
            self.set_xy(xr + ident, y + 14)
            self.set_font(self.default_font, "", 7)
            self.multi_cell(qr_w, 3, "QR Code não informado", align="C")
        self.rect(xr, y + 34, direita, 11)
        barra = BytesIO()
        Code128(self.key_mdfe, writer=SVGWriter()).write(barra, options={
            "write_text": False, "module_height": 8, "quiet_zone": 3, "module_width": .22,
        })
        barra.seek(0)
        self.image(barra, x=xr + (direita - 120) / 2, y=y + 34.5, w=120, h=10)
        self.rect(xr, y + 45, direita, 8)
        self.set_xy(xr + .5, y + 45.5)
        self.set_font(self.default_font, "", 6)
        self.cell(direita - 1, 3, "CHAVE DE ACESSO")
        self.set_xy(xr + .5, y + 49)
        self.set_font(self.default_font, "B", 8)
        self.cell(direita - 1, 4, " ".join(self.key_mdfe[i:i+4] for i in range(0, len(self.key_mdfe), 4)))
        self.rect(xr, y + 53, direita, 9)
        self.set_xy(xr + .5, y + 53.3)
        self.set_font(self.default_font, "", 6)
        self.cell(direita - 1, 3, "Consulta de autenticidade em dfe-portal.svrs.rs.gov.br/MDFE")
        self.set_xy(xr + .5, y + 56.8)
        self.set_font(self.default_font, "B", 7)
        if self.tp_emis == "2":
            protocolo = "EMISSÃO EM CONTINGÊNCIA" + (f" | Prot.: {self.protocol}" if self.protocol else " - AUTORIZAÇÃO PENDENTE")
        else:
            protocolo = f"PROTOCOLO DE AUTORIZAÇÃO: {self.protocol} {self.dh_recebto} {self.hr_recebto}" if self.protocol else "PROTOCOLO NÃO INFORMADO"
        self.cell(direita - 1, 4, protocolo, align="C")
        for i, (l, v) in enumerate((
            ("UF CARREGAMENTO / DESCARREGAMENTO", f"{_txt(self.ide, MDFE, 'UFIni')} / {_txt(self.ide, MDFE, 'UFFim')}"),
            ("FORMA DE EMISSÃO", "NORMAL" if self.tp_emis == "1" else "CONTINGÊNCIA" if self.tp_emis == "2" else self.tp_emis),
            ("PREVISÃO DE INÍCIO DA VIAGEM", _txt(self.ide, MDFE, "dhIniViagem")),
        )):
            yy=y+34+i*(28/3)
            self.rect(x, yy, esquerda, 28/3)
            self.set_xy(x+.5, yy+.4)
            self.set_font(self.default_font, "", 6)
            self.cell(esquerda-1, 3, l)
            self.set_xy(x+.5, yy+4)
            self.set_font(self.default_font, "B", 8)
            self.cell(esquerda-1, 4, v.replace("T", " "))
        self.set_xy(x, y + 63)

    def _draw_body_info(self):
        if not self._rodoviario():
            return super()._draw_body_info()
        tp_emit = _txt(self.ide, MDFE, "tpEmit")
        emit = {"1": "Prestador de serviço de transporte", "2": "Transportador de carga própria",
                "3": "Prestador que emitirá CT-e globalizado"}.get(tp_emit, tp_emit)
        self._quadro_grid("MODAL RODOVIÁRIO DE CARGA", [[
            (.46, "TIPO DO EMITENTE", emit),
            (.24, "AMBIENTE", {"1": "Produção", "2": "Homologação"}.get(_txt(self.ide, MDFE, "tpAmb"), "")),
            (.30, "CARGA POSTERIOR", {"1": "Sim", "0": "Não"}.get(_txt(self.ide, MDFE, "indCarregaPosterior"), "")),
        ]])
        unidade = {"01": "KG", "02": "TON"}.get(_txt(self.tot, MDFE, "cUnid"), _txt(self.tot, MDFE, "cUnid"))
        self._quadro_grid("INFORMAÇÕES PARA ANTT", [[
            (.17, "QTD. CT-e", _txt(self.tot, MDFE, "qCTe")), (.17, "QTD. NF-e", _txt(self.tot, MDFE, "qNFe")),
            (.18, "QTD. MDF-e", _txt(self.tot, MDFE, "qMDFe")),
            (.24, "PESO TOTAL", " ".join(filter(None, (_txt(self.tot, MDFE, "qCarga"), unidade)))),
            (.24, "VALOR TOTAL DA CARGA", _valor(self.tot, MDFE, "vCarga")),
        ]])
        rodo = self.inf_modal.find(MDFE + "rodo")
        antt = rodo.find(MDFE + "infANTT") if rodo is not None else None
        veiculos, condutores = [], []
        if rodo is not None:
            for tag, tipo in (("veicTracao", "Tração"), ("veicReboque", "Reboque")):
                for v in rodo.findall(MDFE + tag):
                    prop = v.find(MDFE + "prop")
                    rntrc = _txt(antt, MDFE, "RNTRC") if tipo == "Tração" else _txt(prop, MDFE, "RNTRC")
                    veiculos.append([(.18, "TIPO", tipo), (.20, "PLACA", _txt(v, MDFE, "placa")), (.10, "UF", _txt(v, MDFE, "UF")),
                                     (.26, "RNTRC", rntrc), (.26, "RENAVAM", _txt(v, MDFE, "RENAVAM"))])
                    for c in v.findall(MDFE + "condutor"):
                        condutores.append([(.30, "CPF", _txt(c, MDFE, "CPF")), (.70, "NOME DO CONDUTOR", _txt(c, MDFE, "xNome"))])
        if veiculos:
            self._quadro_grid("VEÍCULOS", veiculos)
        if condutores:
            self._quadro_grid("CONDUTORES", condutores)

    def _draw_void_watermark(self):
        if _txt(self.ide, MDFE, "tpAmb") != "2":
            return super()._draw_void_watermark()
        # Texto integral obrigatório em homologação. Um único carimbo claro,
        # centralizado, sem segunda faixa horizontal sobre os valores.
        texto = "EMITIDO EM AMBIENTE DE HOMOLOGAÇÃO - SEM VALOR FISCAL"
        self.set_font(self.default_font, "B", 18)
        largura = self.get_string_width(texto)
        if largura > self.epw:
            self.set_font(self.default_font, "B", 18 * self.epw / largura)
        self.set_text_color(220, 150, 150)
        with self.rotation(45, self.w / 2, self.h / 2):
            self.text((self.w - self.get_string_width(texto)) / 2, self.h / 2, texto)
        self.set_text_color(0, 0, 0)

    def draw_rodoviario_info(self, x_margin, y_margin, y_middle, page_width):
        rodo = self.inf_modal.find(MDFE + "rodo") if self.inf_modal is not None else None
        if rodo is not None:
            tracao = rodo.find(MDFE + "veicTracao")
            antt = rodo.find(MDFE + "infANTT")
            # Não confundir a UF ou RNTRC do proprietário/reboque com os da
            # unidade tratora. Ler os campos diretamente de cada grupo.
            self.placa = _txt(tracao, MDFE, "placa")
            self.modal_uf = _txt(tracao, MDFE, "UF")
            self.renavam = _txt(tracao, MDFE, "RENAVAM")
            self.rntrc = _txt(antt, MDFE, "RNTRC")
        return super().draw_rodoviario_info(x_margin, y_margin, y_middle, page_width)

    def _build_condutores_str(self):
        todos = super()._build_condutores_str()
        self._condutores_extra = todos[4:]
        return todos[:4]

    def _draw_voucher_information(self):
        self._docs_completos = _documentos_mdfe(self.inf_doc)
        # O leiaute nativo não pagina as chaves (100 chaves deixavam 14 fora)
        # e usa if/elif para NF-e/CT-e. Preservar espaço para os quadros
        # de seguro/CIOT e continuar todas as chaves restantes.
        primeiro_tipo = next((tipo for tipo, _, _ in self._docs_completos if tipo in ("NF-e", "CT-e")), "")
        self._docs_primeira = (self._docs_completos[:10] if self._rodoviario()
                               else [d for d in self._docs_completos if d[0] == primeiro_tipo][:2])
        self._docs_resto = list(self._docs_completos)
        for doc in self._docs_primeira:
            self._docs_resto.remove(doc)
        if not self._rodoviario():
            return super()._draw_voucher_information()
        rodo = self.inf_modal.find(MDFE + "rodo")
        vales = []
        for disp in rodo.findall(".//" + MDFE + "disp"):
            vales.append([(.24, "CNPJ DA FORNECEDORA", _txt(disp, MDFE, "CNPJForn")),
                          (.26, "CPF/CNPJ DO RESPONSÁVEL", _txt(disp, MDFE, "CNPJPg") or _txt(disp, MDFE, "CPFPg")),
                          (.25, "Nº DO COMPROVANTE", _txt(disp, MDFE, "nCompra")),
                          (.25, "VALOR DO VALE-PEDÁGIO", _valor(disp, MDFE, "vValePed"))])
        if vales:
            self._quadro_grid("INFORMAÇÕES DE VALE-PEDÁGIO", vales)
        percurso = " / ".join(_txt(c, MDFE, "UFPer") for c in self.ide.findall(MDFE + "infPercurso") if _txt(c, MDFE, "UFPer"))
        if percurso:
            self._quadro_grid("PERCURSO", [[(1, "UF(S) DE PASSAGEM", percurso)]])
        if self._docs_primeira:
            self._quadro_grid("INFORMAÇÕES DA COMPOSIÇÃO DA CARGA", [
                [(.24, "MUNICÍPIO", mun), (.10, "TIPO", tipo), (.66, "CHAVE DO DOCUMENTO FISCAL", chave)]
                for tipo, mun, chave in self._docs_primeira])
        return None

    def _build_chnfe_str(self):
        return [{"chave": chave, "municipio": mun} for tipo, mun, chave in self._docs_primeira if tipo == "NF-e"]

    def _build_chCTe_str(self):
        return [{"chave": chave, "municipio": mun} for tipo, mun, chave in self._docs_primeira if tipo == "CT-e"]

    def _draw_insurance_information(self):
        # Quadros após documentos, sem altura fixa: seguros, CIOT e notas
        # longas conservam toda informação. A continuação repete identificação.
        self.set_xy(self.l_margin, self.get_y() + 2)
        rodo = self.inf_modal.find(MDFE + "rodo") if self.inf_modal is not None else None
        reboques = []
        if rodo is not None and not self._rodoviario():
            for reboque in rodo.findall(MDFE + "veicReboque"):
                prop = reboque.find(MDFE + "prop")
                campos = [(l, _txt(reboque, MDFE, tag)) for l, tag in (("PLACA", "placa"), ("UF", "UF"), ("RENAVAM", "RENAVAM"))]
                campos.append(("RNTRC PROPRIETÁRIO", _txt(prop, MDFE, "RNTRC")))
                reboques.append(" | ".join(f"{l}: {v}" for l, v in campos if v))
        self._imprimir_continuacao("VEÍCULOS - REBOQUES", reboques, nova_pagina=False)
        self._imprimir_continuacao("CONDUTORES - CONTINUAÇÃO",
                                   [f"CPF: {d['cpf']} | {d['nome']}" for d in getattr(self, "_condutores_extra", [])],
                                   nova_pagina=False)
        self._build_seg_str()
        self._build_ciot_str()
        seguros = []
        for seg in self.inf_seg_str:
            seguros.append(" | ".join(f"{l}: {seg[k]}" for l, k in (("SEGURADORA", "nome"), ("CNPJ", "cnpj"),
                           ("APÓLICE", "apolice")) if seg.get(k)))
            seguros.extend(f"AVERBAÇÃO: {av}" for av in seg.get("averbacoes", []) if av)
        ciots = [f"RESPONSÁVEL {c['responsavel_tipo']}: {c['responsavel_doc']} | Nº CIOT: {c['ciot']}"
                 for c in self.inf_ciot_str]
        self._imprimir_continuacao("INFORMAÇÕES SOBRE OS SEGUROS", seguros, nova_pagina=False)
        self._imprimir_continuacao("INFORMAÇÕES DO CIOT", ciots, nova_pagina=False)
        obs = _txt(self.inf_adic, MDFE, "infCpl")
        if self._docs_resto:
            obs = (obs + " Documentos vinculados: continuação nas folhas seguintes.").strip()
        self._imprimir_continuacao("INFORMAÇÕES COMPLEMENTARES DE INTERESSE DO CONTRIBUINTE", [obs], nova_pagina=False)
        self._imprimir_continuacao("INFORMAÇÕES ADICIONAIS DE INTERESSE DO FISCO",
                                   [_txt(self.inf_adic, MDFE, "infAdFisco")], nova_pagina=False)
        if self._docs_resto and self._rodoviario():
            self._quadro_grid("DOCUMENTOS FISCAIS VINCULADOS - CONTINUAÇÃO", [
                [(.24, "MUNICÍPIO", mun), (.10, "TIPO", tipo), (.66, "CHAVE DO DOCUMENTO FISCAL", chave)]
                for tipo, mun, chave in self._docs_resto], nova_pagina=True)
        else:
            self._imprimir_continuacao("DOCUMENTOS FISCAIS VINCULADOS - CONTINUAÇÃO",
                                       [f"{tipo} | {mun} | {chave}" for tipo, mun, chave in self._docs_resto])
