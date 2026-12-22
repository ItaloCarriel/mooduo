"""DANFE modelo 55 (RTC): adaptação visual Mooduo aprovada em 22/12/2026.

Conserva da BrazilFiscalReport 1.5.0 o código de barras, QR do XML, carimbos,
paginação, orientação, destinatário/remetente, cobrança e dados de transporte.
Personaliza os quadros/colunas do modelo retrato da NT 2026.010 v1.10. Não
altera, assina nem transmite o XML. Valores fiscais ausentes ficam em branco.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal, InvalidOperation

from brazilfiscalreport.danfe.danfe_block import DanfeBlock
from brazilfiscalreport.danfe.danfe_conf import DEFAULT_FIELD_HEIGHT, PRODUCT_CELL_PADDING
from brazilfiscalreport.danfe.danfe_nt_2026_010 import (
    DanfeNt2026010, extract_text, format_optional_number,
)
from brazilfiscalreport.danfe.models import BaseFieldInfo, LabeledValue
from brazilfiscalreport.utils import format_number

NS = "{http://www.portalfiscal.inf.br/nfe}"


def _filho(el, tag):
    return el.find(f"{NS}{tag}") if el is not None else None


def _texto(el, tag):
    filho = _filho(el, tag) if tag else None
    return (filho.text or "").strip() if filho is not None else ""


def _numero(el, tag, casas=2):
    texto = _texto(el, tag)
    if not texto:
        return ""
    return format_number(texto, casas)


def _formatado_percentual(el, tag):
    texto = _texto(el, tag)
    if not texto:
        return ""
    # Não truncar as quatro casas das alíquotas efetivas previstas no XSD.
    casas = max(2, min(4, len(texto.partition(".")[2])))
    return format_number(texto, casas) + "%"


def _adrem(el, tag, unidade=""):
    texto = _texto(el, tag)
    if not texto:
        return ""
    casas = max(2, min(4, len(texto.partition(".")[2])))
    return format_number(texto, casas) + (f"/{unidade}" if unidade else "/unid.")


def _nao_zero(texto):
    try:
        return bool(Decimal(texto or "0"))
    except InvalidOperation:
        return False


def _monofasia(mono, unidade):
    """Bases e alíquotas ad rem/ad valorem, sem somar de novo o tributo.

    O PL_010i detalha IBS e CBS por modalidade. Os subgrupos legados também
    são reconhecidos quando efetivamente presentes, sem completar campos.
    """
    bases, taxas, valores = [], [[], []], [[], []]

    def incluir(lado, rotulo, grupo, base, aliq, valor, *, adrem=False):
        b = _numero(grupo, base, 4 if adrem else 2)
        if b:
            bases.append(LabeledValue(rotulo, b + (f" {unidade}" if adrem and unidade else "")))
        taxa = _adrem(grupo, aliq, unidade) if adrem else _formatado_percentual(grupo, aliq)
        vlr = _numero(grupo, valor)
        if taxa or vlr:
            taxas[lado].append(LabeledValue(rotulo, taxa))
            valores[lado].append(LabeledValue(rotulo, vlr))

    for tributo, lado in (("IBS", 0), ("CBS", 1)):
        for tipo, eh_adrem in (("AdRem", True), ("AdValorem", False)):
            modalidade = _filho(mono, f"g{tributo}Mono{tipo}")
            if modalidade is None:
                continue
            for grupo_nome, sufixo, label in (("gMonoPadrao", "", "Mono"), ("gMonoReten", "Reten", "Reten")):
                grupo = _filho(modalidade, grupo_nome)
                if grupo is None:
                    continue
                if eh_adrem:
                    incluir(lado, f"{tributo} {label}", grupo, f"qBCMono{sufixo}",
                            f"adRem{tributo}{sufixo}", f"v{tributo}Mono{sufixo}", adrem=True)
                elif not sufixo and tributo == "IBS":
                    incluir(lado, "IBS UF mono", grupo, "vBCMono", "pAliqMonoUF", "vIBSMonoUF")
                    # A mesma base monetária já está na primeira linha.
                    incluir(lado, "IBS M mono", grupo, "", "pAliqMonoMun", "vIBSMonoMun")
                else:
                    aliq = "pAliqMonoReten" if sufixo else "pAliqMonoCBS"
                    incluir(lado, f"{tributo} {label}", grupo, f"vBCMono{sufixo}",
                            aliq, f"v{tributo}Mono{sufixo}")
            retido = _filho(modalidade, "gMonoRet")
            if retido is not None:
                incluir(lado, f"{tributo} ret. ant.", retido, "", "", f"v{tributo}MonoRet")
        # Leiautes antigos de monofasia: gMonoPadrao/gMonoReten diretamente.
        if all(_filho(mono, f"g{tributo}Mono{t}") is None for t in ("AdRem", "AdValorem")):
            for name, suf, label in (("gMonoPadrao", "", "Mono"), ("gMonoReten", "Reten", "Reten"),
                                     ("gMonoRet", "Ret", "Ret. ant.")):
                grupo = _filho(mono, name)
                if grupo is not None:
                    incluir(lado, f"{tributo} {label}", grupo, f"qBCMono{suf}",
                            f"adRem{tributo}{suf}", f"v{tributo}Mono{suf}", adrem=True)
    return bases, taxas, valores


class DanfeMooduoRTC(DanfeNt2026010):
    """A4 com a geometria do retrato aprovado e todos os blocos fiscais nativos."""

    def _product_table_layout(self):
        # Descrição ~27%; colunas tributárias amplas mesmo se o XML não tiver
        # todos os tributos. Para valores/descrições excepcionais, amplia as
        # colunas necessárias ou usa o algoritmo adaptativo da biblioteca.
        fracoes = (.075, .08, .086, .086, .13, .135, .135)
        desejadas = [self.edw * f for f in fracoes]
        if self.orientation != "P":
            return super()._product_table_layout()
        for pares in (True, False):
            minimas = self._product_col_widths(pair_taxes=pares)
            larguras = [max(d, m) for d, m in zip(desejadas, minimas)]
            if self.edw - sum(larguras) >= self.edw * .18:
                return larguras, pares
        return super()._product_table_layout()

    def _draw_products(self, height_product_table, products, additional_data=""):
        # No retrato aprovado as bordas terminam na última linha real; a área
        # entre os itens e os dados adicionais permanece branca. Preservar o
        # algoritmo nativo quando precisa imprimir informação continuada.
        if self.orientation != "P" or additional_data:
            return super()._draw_products(height_product_table, products, additional_data)
        DanfeBlock(description="DADOS DOS PRODUTOS / SERVIÇOS", pdf=self).render()
        x, y = self.get_x(), self.get_y()
        col_widths = self._all_product_col_widths(self.product_col_widths)
        with self._product_cell_margin():
            alturas = [self._draw_product_header(col_widths)]
            alturas.extend(self._draw_product_row(produto, col_widths) for produto in products)
        # Retém o espaço calculado pela biblioteca para o rodapé sem desenhar
        # um quadro vazio. A rotina de paginação usa as alturas retornadas.
        self.set_xy(x, y + height_product_table)
        return alturas, None, None

    def _description_lines(self, product, width):
        # Código/nome, informação adicional e classificação em suas linhas.
        linhas = self._text_lines(f"{product.code}:" if product.code else "", width, "L", "B")
        linhas = self._flow_text(linhas, product.description, width)
        linhas += self._text_lines(product.additional_info, width, "L", "I")
        return linhas + self._text_lines(product.fiscal_ids, width, "L")

    def _product_row_cells(self, product, col_widths, pair_taxes):
        celulas = super()._product_row_cells(product, col_widths, pair_taxes)
        celulas[4] = self._text_lines(product.total_price, col_widths[4] - 2 * PRODUCT_CELL_PADDING, "R", "B")
        return celulas

    def _get_product_taxes(self, det):
        bases, (esq_taxa, dir_taxa), (esq_valor, dir_valor) = super()._get_product_taxes(det)
        imposto = _filho(det, "imposto")
        ibscbs = _filho(imposto, "IBSCBS")
        mono = _filho(ibscbs, "gIBSCBSMono")
        seletivo = _filho(imposto, "IS")
        if mono is not None:
            # O grupo monofásico tem campos próprios, não se copia a alíquota geral.
            prod = _filho(det, "prod")
            b, t, v = _monofasia(mono, _texto(prod, "uTrib"))
            bases.extend(b)
            esq_taxa.extend(t[0]); dir_taxa.extend(t[1])
            esq_valor.extend(v[0]); dir_valor.extend(v[1])
        if seletivo is not None:
            # IS percentual e específico podem coexistir; vIS é o valor total
            # do grupo, impresso apenas uma vez.
            dir_taxa[:] = [t for t in dir_taxa if t.label != "IS"]
            dir_valor[:] = [v for v in dir_valor if v.label != "IS"]
            p = _formatado_percentual(seletivo, "pIS")
            unidade = _texto(seletivo, "uTrib")
            tag_especifica = "adRemIS" if _texto(seletivo, "adRemIS") else "pISEspec"
            adrem = _adrem(seletivo, tag_especifica, unidade)
            q = _numero(seletivo, "qTrib", 4)
            if q:
                bases.append(LabeledValue("IS qtd.", q + (f" {unidade}" if unidade else "")))
            v = _numero(seletivo, "vIS")
            if p:
                dir_taxa.append(LabeledValue("IS", p))
                dir_valor.append(LabeledValue("IS", v))
            if adrem:
                dir_taxa.append(LabeledValue("IS esp.", adrem))
                dir_valor.append(LabeledValue("IS esp.", "" if p else v))
            if v and not p and not adrem:
                dir_taxa.append(LabeledValue("IS", ""))
                dir_valor.append(LabeledValue("IS", v))
        return bases, (esq_taxa, dir_taxa), (esq_valor, dir_valor)

    def _draw_billing(self):
        # As duplicatas ficam identificadas em campos individuais, como no
        # retrato aprovado. Não confundir pagamentos com títulos de cobrança;
        # se não houver cobr, mostra as formas que constam no grupo pag.
        if self.orientation != "P":
            return super()._draw_billing()
        duplicatas = self.cobr.findall(f"{NS}dup") if self.cobr is not None else []
        if self.cobr is not None and not 1 <= len(duplicatas) <= 6:
            return super()._draw_billing()
        linhas = []
        if duplicatas:
            fat = _filho(self.cobr, "fat")
            if fat is not None:
                linhas.append([
                    BaseFieldInfo(0, "FATURA", _texto(fat, "nFat")),
                    BaseFieldInfo(0, "VALOR ORIGINAL", _numero(fat, "vOrig"), "number"),
                    BaseFieldInfo(0, "VALOR DO DESCONTO", _numero(fat, "vDesc"), "number"),
                    BaseFieldInfo(0, "VALOR LÍQUIDO", _numero(fat, "vLiq"), "number"),
                ])
            for dup in duplicatas:
                venc = _texto(dup, "dVenc")
                if venc:
                    try:
                        venc = date.fromisoformat(venc).strftime("%d/%m/%Y")
                    except ValueError:
                        pass
                linhas.append([
                    BaseFieldInfo(0, "FATURA / DUPLICATA", _texto(dup, "nDup")),
                    BaseFieldInfo(0, "VENCIMENTO", venc),
                    BaseFieldInfo(0, "VALOR", _numero(dup, "vDup"), "number"),
                ])
        else:
            from .impressao import _FORMAS_PAGAMENTO

            pag = _filho(self.inf_nfe, "pag")
            pagamentos = pag.findall(f"{NS}detPag") if pag is not None else []
            if not 1 <= len(pagamentos) <= 6:
                return super()._draw_billing()
            for pg in pagamentos:
                codigo = _texto(pg, "tPag")
                forma = _FORMAS_PAGAMENTO.get(codigo, codigo)
                if codigo == "99":
                    forma = _texto(pg, "xPag") or forma
                linhas.append([
                    BaseFieldInfo(0, "FORMA DE PAGAMENTO", forma),
                    BaseFieldInfo(0, "VALOR", _numero(pg, "vPag"), "number"),
                ])
            troco = _numero(pag, "vTroco")
            if troco:
                linhas.append([BaseFieldInfo(0, "TROCO", troco, "number")])
        bloco = DanfeBlock(description="FATURA / DUPLICATAS", rows_heights=(DEFAULT_FIELD_HEIGHT,) * len(linhas), pdf=self)
        bloco.add_fields(linhas)
        bloco.render()

    def _get_note_totals_lines(self):
        linhas = super()._get_note_totals_lines()
        total_final = _texto(self.totais, "vNFTot")
        final = format_number(total_final, 2) if total_final else format_optional_number(self.icms_tot, "vNF")
        extras = [(l, v) for l, v in linhas[-1] if l != "VALOR TOTAL DA NOTA"]
        return [*linhas[:-1], *([extras] if extras else []), [("VALOR TOTAL DA NOTA", final)]]

    def _get_ibs_cbs_is_lines(self):
        linhas = super()._get_ibs_cbs_is_lines()
        # Linha reservada da referência; se o grupo não existe, não imprimir zero.
        if self.orientation == "P" and len(linhas) == 1:
            linhas.append([
                ("VALOR DO IBS MONOFÁSICO", ""), ("VALOR DA CBS MONOFÁSICA", ""),
                ("IBS MONOFÁSICO POR RETENÇÃO", ""), ("CBS MONOFÁSICA POR RETENÇÃO", ""),
            ])
        return linhas

    def _draw_totals_block(self, description, lines):
        if description != "TOTAL DOS PRODUTOS E TOTAL DA NOTA":
            return super()._draw_totals_block(description, lines)
        super()._draw_totals_block(description, lines[:-1])
        x, y, w = self.get_x(), self.get_y(), self.edw
        label, valor = lines[-1][0]
        h = DEFAULT_FIELD_HEIGHT + 1.5
        self.rect(x, y, w, h)
        self.set_xy(x + .6, y + .3)
        self.set_font(self.default_font, "", self.get_font_size("FONT_SIZE_DESC"))
        self.cell(w - 1.2, 2.8, label)
        self.set_xy(x + .6, y + 3)
        self.set_font(self.default_font, "B", 10)
        self.cell(w - 1.2, h - 3, valor, align="R")
        self.set_xy(x, y + h)

    def _get_receipt_text(self):
        texto = super()._get_receipt_text()
        comercial = _texto(self.totais, "vNFTot")
        if comercial:
            fiscal = format_number(extract_text(self.totais, "vNF"), 2)
            texto = texto.replace(f"VALOR TOTAL: {fiscal} DESTINATARIO:",
                                  f"VALOR TOTAL: {format_number(comercial, 2)} DESTINATARIO:", 1)
        return texto

    def _get_additional_data_content(self):
        obs = super()._get_additional_data_content()
        final = _texto(self.totais, "vNFTot")
        fiscal = _texto(self.icms_tot, "vNF")
        # A NT v1.10 distingue valores comerciais e fiscais. Sem snapshot
        # comercial imutável, não recalcular preços do XML nem presumir
        # rateio de IBS/CBS/IS por produto, frete e descontos.
        if final and fiscal and Decimal(final) != Decimal(fiscal):
            obs += " Valores unitários e intermediários conforme XML fiscal; preço comercial por item não informado. Total conforme vNFTot."
        elif not final and (self.ibscbs_tot is not None or self.is_tot is not None):
            if any(_nao_zero(extract_text(self.ibscbs_tot, t)) for t in ("vIBSUF", "vIBSMun", "vCBS", "vIBSMono", "vCBSMono")) or _nao_zero(extract_text(self.is_tot, "vIS")):
                obs += " Valores conforme XML fiscal; composição comercial final não informada."
        return obs.strip()

    def _draw_issqn_calculation(self):
        if self.issqn_tot is None and self.orientation == "P":
            # Quadro vazio conforme referência visual aprovada, sem presumir tributo.
            return self._draw_totals_block("CÁLCULO DO ISSQN", [[
                ("INSCRIÇÃO MUNICIPAL", _texto(self.emit, "IM")),
                ("VALOR TOTAL DOS SERVIÇOS", ""), ("BASE DE CÁLCULO DO ISSQN", ""), ("VALOR DO ISSQN", ""),
            ]])
        return super()._draw_issqn_calculation()

