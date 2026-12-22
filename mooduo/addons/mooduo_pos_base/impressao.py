"""Texto das impressões do PDV para a impressora térmica do caixa (cupom, NFC-e, caixa e relatórios).

Cada tipo de ``terminal.TIPOS_IMPRESSAO`` tem um montador que devolve texto puro, já na largura do papel
configurado no caixa (``pos.caixa_impressora``): 48 colunas na bobina de 80 mm, 32 na de 58 mm e 80 na folha A4.

O texto vai ao programa local de impressão (``agente_impressao/mooduo_impressora.py``), que converte para CP850
e manda RAW ao spooler do Windows. O QR Code da NFC-e segue no próprio texto como comando ESC/POS (``GS ( k``):
os bytes do comando são decodificados em CP850, que cobre os 256 valores, e o programa os reconverte iguais.
Sem impressora configurada, ou com o programa fora do ar, o PDV imprime pelo navegador (``pagina_html``).
"""

from __future__ import annotations

from mooduo import clock
import html
import re
from decimal import Decimal

from mooduo.orm import Filter

LARGURAS = {"80mm": 48, "58mm": 32, "a4": 80}
TIPOS_VENDA = ("nfce", "comprovante", "cancelamento")
TIPOS_SESSAO = ("abertura", "fechamento", "relatorio")
TIPOS_MOVIMENTO = ("sangria", "suprimento")
ESC_CENTRO = "\x1ba\x01"
ESC_ESQUERDA = "\x1ba\x00"


class ImpressaoErro(ValueError):
    pass


# ------------------------------------------------------------------ utilitários
def largura(papel: str | None) -> int:
    return LARGURAS.get(papel or "80mm", 48)


def _r(valor) -> str:
    v = Decimal(str(valor or 0)).quantize(Decimal("0.01"))
    inteiro, dec = f"{abs(v):.2f}".split(".")
    inteiro = f"{int(inteiro):,}".replace(",", ".")
    return f"{'-' if v < 0 else ''}{inteiro},{dec}"


def _qtd(valor) -> str:
    v = Decimal(str(valor or 0))
    s = f"{v:.3f}".rstrip("0").rstrip(".")
    return s.replace(".", ",")


def _data(valor) -> str:
    if not valor:
        return ""
    try:
        return clock.local(valor).strftime("%d/%m/%Y %H:%M")
    except AttributeError:
        return str(valor)


class _Texto:
    def __init__(self, colunas: int):
        self.n = colunas
        self.linhas: list[str] = []

    def linha(self, texto: str = "") -> None:
        texto = str(texto or "")
        while len(texto) > self.n:
            self.linhas.append(texto[: self.n])
            texto = texto[self.n:]
        self.linhas.append(texto)

    def centro(self, texto: str) -> None:
        for parte in _quebrar(str(texto or ""), self.n):
            self.linhas.append(parte.center(self.n).rstrip())

    def par(self, esquerda: str, direita: str) -> None:
        esquerda, direita = str(esquerda or ""), str(direita or "")
        espaco = self.n - len(direita) - 1
        if len(esquerda) > espaco:
            self.linha(esquerda)
            self.linhas.append(direita.rjust(self.n))
        else:
            self.linhas.append(esquerda.ljust(espaco) + " " + direita)

    def traco(self, c: str = "-") -> None:
        self.linhas.append(c * self.n)

    def bruto(self, comando: str) -> None:
        self.linhas.append(comando)

    def texto(self) -> str:
        return "\n".join(self.linhas) + "\n"


def _quebrar(texto: str, n: int) -> list[str]:
    palavras, out, atual = texto.split(), [], ""
    for p in palavras:
        while len(p) > n:
            if atual:
                out.append(atual)
                atual = ""
            out.append(p[:n])
            p = p[n:]
        if not atual:
            atual = p
        elif len(atual) + 1 + len(p) <= n:
            atual += " " + p
        else:
            out.append(atual)
            atual = p
    if atual:
        out.append(atual)
    return out or [""]


def qr_escpos(dados: str, tamanho: int = 5) -> str:
    """Comandos ESC/POS (GS ( k, modelo 2) que imprimem o QR Code, como texto CP850."""
    corpo = dados.encode("ascii", errors="ignore")
    n = len(corpo) + 3
    pl, ph = n % 256, n // 256
    seq = (b"\x1b\x61\x01"
           + b"\x1d\x28\x6b\x04\x00\x31\x41\x32\x00"
           + b"\x1d\x28\x6b\x03\x00\x31\x43" + bytes([max(1, min(16, tamanho))])
           + b"\x1d\x28\x6b\x03\x00\x31\x45\x30"
           + b"\x1d\x28\x6b" + bytes([pl, ph]) + b"\x31\x50\x30" + corpo
           + b"\x1d\x28\x6b\x03\x00\x31\x51\x30"
           + b"\x1b\x61\x00")
    texto = seq.decode("cp850")
    # O programa troca CRLF por LF antes de imprimir: um tamanho com esses dois bytes seguidos mudaria o comando.
    if "\r\n" in texto:
        return qr_escpos(dados + " ", tamanho)
    return texto


# ------------------------------------------------------------------ dados comuns
def _empresa(env, company_id) -> dict:
    if not company_id:
        return {}
    row = env.conn.execute("SELECT to_jsonb(c) FROM core_company c WHERE id = %s", (company_id,)).fetchone()
    return (row[0] if row else None) or {}


def _cabecalho(t: _Texto, env, company_id) -> None:
    e = _empresa(env, company_id)
    nome = e.get("nome_fantasia") or e.get("razao_social") or ""
    if nome:
        t.centro(nome)
    if e.get("razao_social") and e.get("razao_social") != nome:
        t.centro(e["razao_social"])
    cnpj = re.sub(r"\D", "", e.get("cnpj") or "")
    if len(cnpj) == 14:
        t.centro(f"CNPJ {cnpj[:2]}.{cnpj[2:5]}.{cnpj[5:8]}/{cnpj[8:12]}-{cnpj[12:]}")
    end = ", ".join(x for x in (e.get("logradouro"), e.get("numero"), e.get("bairro")) if x)
    if end:
        t.centro(end)
    cidade = " - ".join(x for x in (e.get("municipio") or e.get("cidade"), e.get("uf")) if x)
    if cidade:
        t.centro(cidade)
    t.traco()


def _nome(env, modelo: str, rid) -> str:
    if not rid:
        return ""
    r = env[modelo].browse([rid])
    return (getattr(r, "nome", None) or getattr(r, "name", None) or getattr(r, "display_name", None) or "") if r else ""


def _venda(env, venda_id):
    v = env["pos.venda"].browse([venda_id]) if venda_id else None
    if not v:
        raise ImpressaoErro("Venda não encontrada nesta loja.")
    return v


def _secao_xml(xml: str, nome: str) -> str:
    m = re.search(rf"<(?:\w+:)?{nome}(?:\s[^>]*)?>(.*?)</(?:\w+:)?{nome}>", xml or "", re.S)
    return m.group(1) if m else ""


def _dets_xml(xml: str) -> list[str]:
    return re.findall(r"<(?:\w+:)?det(?:\s[^>]*)?>(.*?)</(?:\w+:)?det>", xml or "", re.S)


def _tributos_item_xml(det: str, colunas: int = 48) -> list[str]:
    """Destaque facultativo de IBS/CBS/IS do item (Manual DANFE NFC-e v6.1), só com valores do XML.

    Os entes vão empacotados na largura do papel: na bobina de 58 mm a linha quebra entre entes,
    nunca no meio de um valor."""
    linhas = []
    grupo = _secao_xml(det, "IBSCBS")
    if grupo:
        classe = _tag(grupo, "cClassTrib")
        partes = []
        for rotulo, secao, tag_v in (("IBS UF", "gIBSUF", "vIBSUF"), ("IBS Mun", "gIBSMun", "vIBSMun"),
                                     ("CBS", "gCBS", "vCBS")):
            valor = Decimal(_tag(_secao_xml(grupo, secao), tag_v) or "0")
            if valor:
                partes.append(f"{rotulo} {_r(valor)}")
        if partes:
            atual = "    IBS/CBS" + (f" [{classe}]" if classe else "")
            for parte in partes:
                separador = " " if atual.rstrip().endswith("]") or atual.strip() == "IBS/CBS" else "  "
                if len(atual) + len(separador) + len(parte) > colunas and separador == "  ":
                    linhas.append(atual)
                    atual = "      " + parte
                else:
                    atual += separador + parte
            linhas.append(atual)
    v_is = Decimal(_tag(_secao_xml(det, "IS"), "vIS") or "0")
    if v_is:
        linhas.append(f"    IS {_r(v_is)}")
    return linhas


def _tributos_totais_xml(xml: str) -> list[tuple[str, Decimal]]:
    """Totais de IBS/CBS/IS do XML (``IBSCBSTot``/``ISTot``, ou soma dos itens) p/ o bloco informativo."""
    tot = _secao_xml(xml, "IBSCBSTot")
    if tot:
        valores = [("IBS UF", Decimal(_tag(_secao_xml(tot, "gIBSUF"), "vIBSUF") or "0")),
                   ("IBS Municipio", Decimal(_tag(_secao_xml(tot, "gIBSMun"), "vIBSMun") or "0")),
                   ("CBS", Decimal(_tag(_secao_xml(tot, "gCBS"), "vCBS") or "0")),
                   ("IBS monofasico", Decimal(_tag(tot, "vIBSMono") or "0")),
                   ("CBS monofasica", Decimal(_tag(tot, "vCBSMono") or "0"))]
    else:
        soma = {"IBS UF": Decimal("0"), "IBS Municipio": Decimal("0"), "CBS": Decimal("0")}
        for det in _dets_xml(xml):
            grupo = _secao_xml(det, "IBSCBS")
            for rotulo, secao, tag_v in (("IBS UF", "gIBSUF", "vIBSUF"), ("IBS Municipio", "gIBSMun", "vIBSMun"),
                                         ("CBS", "gCBS", "vCBS")):
                soma[rotulo] += Decimal(_tag(_secao_xml(grupo, secao), tag_v) or "0")
        valores = list(soma.items())
    ist = _secao_xml(xml, "ISTot")
    v_is = Decimal(_tag(ist, "vIS") or "0") if ist else sum(
        (Decimal(_tag(_secao_xml(det, "IS"), "vIS") or "0") for det in _dets_xml(xml)), Decimal("0"))
    valores.append(("Imposto Seletivo", v_is))
    return [(rotulo, valor) for rotulo, valor in valores if valor]


def _bloco_tributos_informativos(t: _Texto, xml: str) -> None:
    """Bloco obrigatório do Manual v6.1, depois do valor a pagar e das formas de pagamento."""
    tributos = _tributos_totais_xml(xml)
    if not tributos:
        return
    t.centro("TRIBUTOS MERAMENTE INFORMATIVOS")
    for rotulo, valor in tributos:
        t.par(f"{rotulo} R$", _r(valor))
    t.centro("(ja incluidos no preco - nao somar)")
    t.traco()


def _itens_e_pagamentos(t: _Texto, env, venda, xml: str = "") -> None:
    itens = env["pos.venda_item"].search(Filter.eq("venda_id", venda.id), order="sequencia, id", limit=2000)
    t.linha("ITEM DESCRICAO")
    t.par("QTD UN x VL UNIT", "TOTAL")
    t.traco()
    dets = _dets_xml(xml)
    for i, it in enumerate(itens, 1):
        t.linha(f"{i:03d} {it.codigo + ' ' if it.codigo else ''}{it.descricao}")
        t.par(f"    {_qtd(it.quantidade)} {it.uom or 'un'} x {_r(it.preco_unitario)}", _r(it.subtotal))
        if it.desconto:
            t.par("    desconto", "-" + _r(it.desconto))
        if i <= len(dets):
            for linha in _tributos_item_xml(dets[i - 1], t.n):
                t.linha(linha)
    t.traco()
    t.par("QTD. TOTAL DE ITENS", str(len(itens)))
    if venda.desconto:
        t.par("Subtotal R$", _r(venda.total_bruto))
        t.par("Desconto R$", "-" + _r(venda.desconto))
    t.par("VALOR TOTAL R$", _r(venda.total_liquido))
    t.linha()
    t.par("FORMA DE PAGAMENTO", "VALOR PAGO R$")
    troco = Decimal("0")
    for p in env["pos.pagamento"].search(Filter.eq("venda_id", venda.id), limit=20):
        t.par(_nome(env, "pgto.forma", p.forma_id), _r(p.valor_recebido or p.valor))
        troco += Decimal(str(p.troco or 0))
    if troco:
        t.par("Troco R$", _r(troco))
    t.traco()


def _documento_fiscal(env, venda):
    if getattr(venda, "documento_fiscal_id", None):
        doc = env["fiscal.emitido"].browse([venda.documento_fiscal_id])
        if doc:
            return doc
    return None


def _tag(xml: str, nome: str) -> str:
    m = re.search(rf"<(?:\w+:)?{nome}>([^<]*)<", xml or "")
    return m.group(1).strip().replace("&amp;", "&") if m else ""


# ------------------------------------------------------------------ montadores
def texto_comprovante(env, venda_id, colunas: int = 48) -> str:
    venda = _venda(env, venda_id)
    t = _Texto(colunas)
    _cabecalho(t, env, venda.company_id)
    t.centro("COMPROVANTE DE VENDA")
    t.centro("NAO E DOCUMENTO FISCAL")
    t.traco()
    _itens_e_pagamentos(t, env, venda)
    if venda.cliente_nome or venda.cliente_documento:
        t.linha(f"Cliente: {venda.cliente_nome or ''} {venda.cliente_documento or ''}".strip())
    t.linha(f"Venda {venda.numero or ''}  {_data(venda.paga_em)}")
    t.linha(f"Caixa: {_nome(env, 'fin.caixa', venda.caixa_id)}")
    if venda.estado == "cancelada":
        t.centro("*** VENDA CANCELADA ***")
    return t.texto()


CORTE_PARCIAL = "\x1dV\x42\x00"          # GS V 66 0: o mesmo corte que o agente de impressão manda no fim


def _emissao_do_xml(xml: str, env, venda) -> str:
    """Data/hora de emissão do DANFE: o dhEmi do XML (hora real da venda, inclusive offline), no fuso da empresa."""
    import datetime as dt

    bruto = _tag(xml, "dhEmi")
    if bruto:
        try:
            return clock.local(dt.datetime.fromisoformat(bruto), env).strftime("%d/%m/%Y %H:%M:%S")
        except ValueError:
            pass
    return _data(venda.paga_em)


def texto_nfce(env, venda_id, colunas: int = 48, qr: bool = True) -> str:
    """DANFE NFC-e (Manual de Padrões Técnicos do DANFE NFC-e e QR Code v6.1, dez/2026 — Ato Técnico
    Conjunto RFB/CGIBS nº 14/2026). Sem nota autorizada, sai o comprovante.

    Em contingência (3.1.8): "EMITIDA EM CONTINGÊNCIA / Pendente de autorização" em dois lugares (abaixo do
    cabeçalho e abaixo da identificação da NFC-e), sem protocolo, e duas vias: a do consumidor e a "Via do
    Estabelecimento", que fica na loja até a autorização."""
    venda = _venda(env, venda_id)
    doc = _documento_fiscal(env, venda)
    xml = ""
    if doc:
        xml = doc.xml_autorizado or (doc.xml_assinado if doc.situacao == "contingencia" else "")
    if not doc or doc.situacao not in ("autorizada", "cancelada", "contingencia") or not xml:
        return texto_comprovante(env, venda_id, colunas)
    if doc.situacao == "contingencia":
        consumidor = _via_nfce(env, venda, doc, xml, colunas, qr, via="Via Consumidor")
        estabelecimento = _via_nfce(env, venda, doc, xml, colunas, qr, via="Via Estabelecimento")
        return consumidor + "\n\n\n" + CORTE_PARCIAL + estabelecimento
    return _via_nfce(env, venda, doc, xml, colunas, qr)


def _raiz_nfce_impressao(xml: str):
    from lxml import etree
    from ..mooduo_dfe import impressao as P

    try:
        raiz = etree.fromstring(xml.encode("utf-8"), parser=etree.XMLParser(resolve_entities=False, no_network=True))
    except (ValueError, etree.XMLSyntaxError) as erro:
        raise ImpressaoErro("XML fiscal inválido. Confira o documento antes de imprimir.") from erro
    if P._t(P._secao(raiz, "ide"), "mod") != "65" or P._secao(raiz, "emit") is None or P._secao(raiz, "ICMSTot") is None:
        raise ImpressaoErro("XML da NFC-e incompleto. Confira o documento antes de imprimir.")
    return raiz


def _cabecalho_nfce_xml(t: _Texto, raiz) -> None:
    from ..mooduo_dfe import impressao as P

    emit = P._secao(raiz, "emit")
    nome = P._t(emit, "xFant") or P._t(emit, "xNome")
    t.centro(nome)
    if P._t(emit, "xNome") != nome:
        t.centro(P._t(emit, "xNome"))
    for tag in ("CNPJ", "CPF", "IE"):
        if P._t(emit, tag):
            t.centro(f"{tag} {P._t(emit, tag)}")
    t.centro(", ".join(x for x in (P._t(emit, "xLgr"), P._t(emit, "nro"), P._t(emit, "xCpl"), P._t(emit, "xBairro")) if x))
    t.centro(" - ".join(x for x in (P._t(emit, "xMun"), P._t(emit, "UF"), P._t(emit, "CEP")) if x))
    if P._t(emit, "fone"):
        t.centro(f"Fone {P._t(emit, 'fone')}")
    t.traco()


def _itens_pagamentos_nfce_xml(t: _Texto, raiz) -> None:
    from ..mooduo_dfe import impressao as P
    from lxml import etree

    icms = P._secao(raiz, "ICMSTot")
    itens = raiz.xpath(".//*[local-name()='det']")
    t.linha("ITEM DESCRICAO")
    t.par("QTD UN x VL UNIT", "TOTAL")
    t.traco()
    for n, det in enumerate(itens, 1):
        codigo = P._t(det, "cProd")
        t.linha(f"{n:03d} {codigo + ' ' if codigo else ''}{P._t(det, 'xProd')}")
        qtd = f"{P._dec(P._t(det, 'qCom')):.4f}".rstrip("0").rstrip(".").replace(".", ",")
        t.par(f"    {qtd} {P._t(det, 'uCom')} x {_r(P._t(det, 'vUnCom'))}", _r(P._t(det, "vProd")))
        if P._dec(P._t(det, "vDesc")):
            t.par("    desconto", "-" + _r(P._t(det, "vDesc")))
        for linha in _tributos_item_xml(etree.tostring(det, encoding="unicode"), t.n):
            t.linha(linha)
    t.traco()
    t.par("QTD. TOTAL DE ITENS", str(len(itens)))
    bruto = P._t(icms, "vProd") or sum((P._dec(P._t(det, "vProd")) for det in itens), Decimal("0"))
    t.par("VALOR TOTAL R$", _r(bruto))
    for rotulo, tag in (("Desconto R$", "vDesc"), ("Frete R$", "vFrete"), ("Seguro R$", "vSeg"), ("Outras despesas R$", "vOutro")):
        if P._dec(P._t(icms, tag)):
            t.par(rotulo, _r(P._t(icms, tag)))
    t.par("VALOR A PAGAR R$", _r(P._t(P._secao(raiz, "total"), "vNFTot") or P._t(icms, "vNF")))
    t.linha()
    t.par("FORMA DE PAGAMENTO", "VALOR PAGO R$")
    for pag in raiz.xpath(".//*[local-name()='detPag']"):
        forma = P._FORMAS_PAGAMENTO.get(P._t(pag, "tPag"), P._t(pag, "xPag") or "Pagamento")
        t.par(forma, _r(P._t(pag, "vPag")))
    if P._dec(P._t(raiz, "vTroco")):
        t.par("Troco R$", _r(P._t(raiz, "vTroco")))
    t.traco()


def _via_nfce(env, venda, doc, xml: str, colunas: int, qr: bool, via: str = "") -> str:
    from ..mooduo_dfe import impressao as P

    contingencia = doc.situacao == "contingencia"
    raiz = _raiz_nfce_impressao(xml)
    t = _Texto(colunas)
    _cabecalho_nfce_xml(t, raiz)
    t.centro("DANFE NFC-e - Documento Auxiliar")
    t.centro("da Nota Fiscal de Consumidor Eletronica")
    if contingencia:
        t.centro("EMITIDA EM CONTINGENCIA")
        t.centro("Pendente de autorizacao")
    t.traco()
    _itens_pagamentos_nfce_xml(t, raiz)
    _bloco_tributos_informativos(t, xml)
    url = P._t(raiz, "urlChave")
    t.centro("Consulte pela Chave de Acesso em")
    if url:
        t.centro(url)
    ids = raiz.xpath(".//*[local-name()='infNFe']/@Id")
    chave = P._t(raiz, "chNFe") or (ids[0][3:] if ids and ids[0].startswith("NFe") else "")
    t.centro(" ".join(chave[i:i + 4] for i in range(0, len(chave), 4)))
    t.traco()
    dest = P._secao(raiz, "dest")
    doc_cli = next((f"{tag} {P._t(dest, tag)}" for tag in ("CPF", "CNPJ", "idEstrangeiro") if P._t(dest, tag)), "")
    t.centro(f"CONSUMIDOR {doc_cli}" if doc_cli else "CONSUMIDOR NAO IDENTIFICADO")
    if P._t(dest, "xNome"):
        t.centro(P._t(dest, "xNome"))
    endereco = ", ".join(x for x in (P._t(dest, "xLgr"), P._t(dest, "nro"), P._t(dest, "xCpl"), P._t(dest, "xBairro"), P._t(dest, "xMun"), P._t(dest, "UF")) if x)
    if endereco:
        t.centro(endereco)
    t.centro(f"NFC-e n. {P._t(raiz, 'nNF')} Serie {P._t(raiz, 'serie')} {P._datahora_xml(P._t(raiz, 'dhEmi'), env)}")
    if via:
        t.centro(via)
    if contingencia:
        t.centro("EMITIDA EM CONTINGENCIA")
        t.centro("Pendente de autorizacao")
    else:
        t.centro(f"Protocolo de autorizacao: {P._t(raiz, 'nProt') or doc.protocolo or ''}")
        if P._t(raiz, "dhRecbto"):
            t.centro(f"Autorizacao: {P._datahora_xml(P._t(raiz, 'dhRecbto'), env)}")
    if doc.ambiente == 2:
        t.centro("EMITIDA EM AMBIENTE DE HOMOLOGACAO - SEM VALOR FISCAL")
    if doc.situacao == "cancelada":
        t.centro("*** NFC-e CANCELADA ***")
    codigo = P._t(raiz, "qrCode")
    if qr and codigo:
        t.linha()
        t.bruto(qr_escpos(codigo, 4 if colunas <= 32 else 5))
    trib = P._t(P._secao(raiz, "ICMSTot"), "vTotTrib")
    if trib:
        t.centro(f"Tributos totais incidentes (Lei 12.741/2012): R$ {_r(trib)}")
    t.traco()
    data, site, versao = P.rodape(env).split(" | ", 2)
    t.centro(data)
    t.centro(f"{site} | {versao}")
    return t.texto()


def texto_cancelamento(env, venda_id, colunas: int = 48) -> str:
    venda = _venda(env, venda_id)
    t = _Texto(colunas)
    _cabecalho(t, env, venda.company_id)
    t.centro("COMPROVANTE DE CANCELAMENTO")
    t.traco()
    t.par("Venda", venda.numero or "")
    t.par("Valor R$", _r(venda.total_liquido))
    t.par("Paga em", _data(venda.paga_em))
    t.par("Cancelada em", _data(getattr(venda, "cancelada_em", None)))
    doc = _documento_fiscal(env, venda)
    if doc:
        t.par("NFC-e", f"{doc.numero or ''}/{doc.serie or ''} {doc.situacao}")
    t.linha("Justificativa:")
    for parte in _quebrar(venda.justificativa or "", colunas):
        t.linha(parte)
    t.traco()
    t.linha(f"Caixa: {_nome(env, 'fin.caixa', venda.caixa_id)}")
    t.linha()
    t.linha("Assinatura: " + "_" * max(4, colunas - 12))
    return t.texto()


def texto_movimento(env, movimento_id, colunas: int = 48) -> str:
    mov = env["fin.movimento_caixa"].browse([movimento_id]) if movimento_id else None
    if not mov or mov.tipo not in TIPOS_MOVIMENTO:
        raise ImpressaoErro("Sangria ou suprimento não encontrado nesta loja.")
    sessao = env["fin.sessao_caixa"].browse([mov.sessao_id])
    t = _Texto(colunas)
    _cabecalho(t, env, mov.company_id)
    t.centro(mov.tipo.upper())
    t.traco()
    t.par("Caixa", _nome(env, "fin.caixa", sessao.caixa_id) if sessao else "")
    t.par("Data", _data(mov.criado_em))
    t.par("Operador", _nome(env, "core.user", mov.usuario_id))
    if mov.forma_id:
        t.par("Forma", _nome(env, "pgto.forma", mov.forma_id))
    t.par("VALOR R$", _r(abs(Decimal(str(mov.valor or 0)))))
    if mov.motivo:
        t.linha("Motivo:")
        for parte in _quebrar(mov.motivo, colunas):
            t.linha(parte)
    t.linha()
    t.linha("Operador: " + "_" * max(4, colunas - 10))
    t.linha()
    t.linha("Conferente: " + "_" * max(4, colunas - 12))
    return t.texto()


def _sessao(env, sessao_id):
    s = env["fin.sessao_caixa"].browse([sessao_id]) if sessao_id else None
    if not s:
        raise ImpressaoErro("Sessão de caixa não encontrada nesta loja.")
    return s


def texto_abertura(env, sessao_id, colunas: int = 48) -> str:
    s = _sessao(env, sessao_id)
    t = _Texto(colunas)
    _cabecalho(t, env, s.company_id)
    t.centro("ABERTURA DE CAIXA")
    t.traco()
    t.par("Caixa", _nome(env, "fin.caixa", s.caixa_id))
    t.par("Aberto em", _data(s.aberta_em))
    t.par("Operador", _nome(env, "core.user", s.aberta_por))
    t.par("FUNDO DE TROCO R$", _r(s.fundo_troco))
    t.linha()
    t.linha("Operador: " + "_" * max(4, colunas - 10))
    return t.texto()


def resumo_sessao(env, sessao_id) -> dict:
    """Números do turno: vendas, canceladas, por forma, sangrias e suprimentos."""
    s = _sessao(env, sessao_id)
    vendas = env["pos.venda"].search(Filter.and_(Filter.eq("sessao_id", s.id),
                                                 Filter.in_("estado", ["paga", "cancelada"])), limit=100000)
    pagas = [v for v in vendas if v.estado == "paga"]
    canceladas = [v for v in vendas if v.estado == "cancelada"]
    por_forma: dict[str, Decimal] = {}
    if pagas:
        for p in env["pos.pagamento"].search(Filter.in_("venda_id", [v.id for v in pagas]), limit=100000):
            nome = _nome(env, "pgto.forma", p.forma_id) or "?"
            por_forma[nome] = por_forma.get(nome, Decimal("0")) + Decimal(str(p.valor or 0))
    movs = env["fin.movimento_caixa"].search(Filter.eq("sessao_id", s.id), limit=100000)
    soma = lambda tipo: sum((abs(Decimal(str(m.valor or 0))) for m in movs if m.tipo == tipo), Decimal("0"))  # noqa: E731
    # recebimento de título e pagamento de comanda entram pelo movimento do caixa (não são venda do PDV)
    comandas = Decimal("0")
    for m in movs:
        de_comanda = m.tipo == "venda" and (m.origem_modelo or "") == "rest.pagamento"
        if m.tipo == "recebimento" or de_comanda:
            nome = _nome(env, "pgto.forma", m.forma_id) or "?"
            por_forma[nome] = por_forma.get(nome, Decimal("0")) + Decimal(str(m.valor or 0))
        if de_comanda:
            comandas += Decimal(str(m.valor or 0))
    taxa = sum((Decimal(str(getattr(m, "taxa_servico", 0) or 0)) for m in movs if m.tipo == "venda"), Decimal("0"))
    estornados = {m.origem_id for m in movs if m.tipo == "estorno" and (m.origem_modelo or "") == "fin.movimento_caixa"}
    encargos = sum((Decimal(str(getattr(m, "juros", 0) or 0)) + Decimal(str(getattr(m, "multa", 0) or 0))
                    for m in movs if m.tipo == "recebimento" and m.id not in estornados), Decimal("0"))
    return {
        "vendas": len(pagas), "total": sum((Decimal(str(v.total_liquido or 0)) for v in pagas), Decimal("0")),
        "descontos": sum((Decimal(str(v.desconto or 0)) for v in pagas), Decimal("0")),
        "canceladas": len(canceladas),
        "total_canceladas": sum((Decimal(str(v.total_liquido or 0)) for v in canceladas), Decimal("0")),
        "por_forma": dict(sorted(por_forma.items())), "sangrias": soma("sangria"), "suprimentos": soma("suprimento"),
        "recebimentos": soma("recebimento"), "comandas": comandas, "taxa_servico": taxa, "encargos": encargos,
        "fundo": Decimal(str(s.fundo_troco or 0)),
    }


def _bloco_resumo(t: _Texto, r: dict) -> None:
    t.par("Fundo de troco R$", _r(r["fundo"]))
    t.par(f"Vendas ({r['vendas']}) R$", _r(r["total"]))
    if r["descontos"]:
        t.par("Descontos concedidos R$", _r(r["descontos"]))
    t.par(f"Canceladas ({r['canceladas']}) R$", _r(r["total_canceladas"]))
    if r.get("comandas"):
        t.par("Comandas R$", _r(r["comandas"]))
    if r.get("taxa_servico"):
        t.par("  Taxa de servico R$", _r(r["taxa_servico"]))
    if r.get("recebimentos"):
        t.par("Recebimentos de titulos R$", _r(r["recebimentos"]))
    if r.get("encargos"):
        t.par("  Juros e multa R$", _r(r["encargos"]))
    t.par("Suprimentos R$", _r(r["suprimentos"]))
    t.par("Sangrias R$", _r(r["sangrias"]))
    t.traco()
    t.linha("RECEBIDO POR FORMA")
    for nome, valor in r["por_forma"].items():
        t.par(nome, _r(valor))
    t.traco()


def texto_relatorio(env, sessao_id, colunas: int = 48) -> str:
    """Relatório gerencial do turno (leitura X): pode sair com o caixa aberto, não fecha nada."""
    s = _sessao(env, sessao_id)
    t = _Texto(colunas)
    _cabecalho(t, env, s.company_id)
    t.centro("RELATORIO GERENCIAL DO TURNO")
    t.centro("NAO E DOCUMENTO FISCAL")
    t.traco()
    t.par("Caixa", _nome(env, "fin.caixa", s.caixa_id))
    t.par("Aberto em", _data(s.aberta_em))
    if s.fechada_em:
        t.par("Fechado em", _data(s.fechada_em))
    t.traco()
    _bloco_resumo(t, resumo_sessao(env, s.id))
    return t.texto()


def texto_fechamento(env, sessao_id, colunas: int = 48) -> str:
    s = _sessao(env, sessao_id)
    t = _Texto(colunas)
    _cabecalho(t, env, s.company_id)
    t.centro("FECHAMENTO DE CAIXA")
    t.traco()
    t.par("Caixa", _nome(env, "fin.caixa", s.caixa_id))
    t.par("Aberto em", _data(s.aberta_em))
    t.par("Fechado em", _data(s.fechada_em))
    t.par("Fechado por", _nome(env, "core.user", s.fechada_por))
    t.traco()
    _bloco_resumo(t, resumo_sessao(env, s.id))
    t.linha("CONFERENCIA")
    t.par("Forma  sistema / contado", "dif.")
    total = Decimal("0")
    for f in env["fin.sessao_forma"].search(Filter.eq("sessao_id", s.id), limit=100):
        dif = Decimal(str(f.diferenca if f.diferenca is not None else (f.valor_contado or 0) - (f.valor_sistema or 0)))
        total += dif
        t.linha(_nome(env, "pgto.forma", f.forma_id))
        t.par(f"  {_r(f.valor_sistema)} / {_r(f.valor_contado)}", _r(dif))
    t.par("DIFERENCA TOTAL R$", _r(total))
    t.linha()
    t.linha("Operador: " + "_" * max(4, colunas - 10))
    t.linha()
    t.linha("Conferente: " + "_" * max(4, colunas - 12))
    return t.texto()


MONTADORES = {
    "nfce": texto_nfce, "comprovante": texto_comprovante, "cancelamento": texto_cancelamento,
    "sangria": texto_movimento, "suprimento": texto_movimento, "abertura": texto_abertura,
    "fechamento": texto_fechamento, "relatorio": texto_relatorio,
}


def caixa_do_documento(env, tipo: str, registro_id):
    if tipo in TIPOS_VENDA:
        return _venda(env, registro_id).caixa_id
    if tipo in TIPOS_MOVIMENTO:
        mov = env["fin.movimento_caixa"].browse([registro_id])
        if not mov:
            raise ImpressaoErro("Movimento não encontrado nesta loja.")
        return env["fin.sessao_caixa"].browse([mov.sessao_id]).caixa_id
    if tipo in TIPOS_SESSAO:
        return _sessao(env, registro_id).caixa_id
    raise ImpressaoErro(f"Tipo de impressão desconhecido: {tipo}.")


def montar(env, tipo: str, registro_id) -> dict:
    """Texto + como imprimir: ``{tipo, texto, impressora, papel, copias, automatico, configurada}``.

    ``configurada`` é falso quando o caixa não tem impressora com nome para o tipo: o PDV usa o navegador.
    """
    from mooduo.addons.mooduo_pos_base import terminal as T

    if tipo not in MONTADORES:
        raise ImpressaoErro(f"Tipo de impressão desconhecido: {tipo}.")
    caixa_id = caixa_do_documento(env, tipo, registro_id)
    conf = T.impressora_para(env, caixa_id, tipo) or {}
    # NFC-e e comprovante usam a mesma bobina: sem linha própria, um herda a configuração do outro.
    if not conf and tipo in ("nfce", "comprovante"):
        conf = T.impressora_para(env, caixa_id, "comprovante" if tipo == "nfce" else "nfce") or {}
    papel = conf.get("papel") or "80mm"
    texto = MONTADORES[tipo](env, registro_id, largura(papel))
    return {"tipo": tipo, "texto": texto, "impressora": conf.get("impressora") or "", "papel": papel,
            "copias": max(1, int(conf.get("copias") or 1)), "automatico": bool(conf.get("automatico", True)),
            "configurada": bool(conf.get("impressora"))}


def pagina_html(env, tipo: str, registro_id) -> str:
    """Mesma impressão para o navegador (sem impressora configurada ou sem o programa local)."""
    dados = montar(env, tipo, registro_id)
    texto = dados["texto"]
    imagem = ""
    m = re.search(r"\x1d\(k.{2}1P0(.*?)\x1d\(k\x03\x001Q0", texto, flags=re.S)
    if m:
        try:
            import base64
            from io import BytesIO

            import qrcode

            buf = BytesIO()
            qrcode.make(m.group(1), box_size=4, border=1).save(buf, format="PNG")
            imagem = '<img alt="QR Code" src="data:image/png;base64,' + base64.b64encode(buf.getvalue()).decode() + '">'
        except Exception:  # noqa: BLE001 — sem a biblioteca, sai sem o QR
            imagem = ""
    marca = "@@QRCODE@@"
    limpo = re.sub(r"\x1d\(k.*?\x1d\(k\x03\x001Q0", marca, texto, flags=re.S)
    limpo = re.sub(r"\x1ba[\x00-\x02]", "", limpo)
    quebra = "@@QUEBRA@@"
    limpo = limpo.replace(CORTE_PARCIAL, quebra)       # N1: o corte entre as vias vira quebra de página
    limpo = re.sub(r"[\x00-\x09\x0b-\x1f]", "", limpo)
    partes = re.split("(" + marca + "|" + quebra + ")", limpo)
    pedacos = []
    for p in partes:
        if p == marca:
            pedacos.append("</pre><div class=\"qr\">" + imagem + "</div><pre>" if imagem else "")
        elif p == quebra:
            pedacos.append('</pre><div class="quebra"></div><pre>')
        else:
            pedacos.append(html.escape(p))
    corpo = "".join(pedacos)
    largura_mm = {"80mm": "72mm", "58mm": "48mm", "a4": "190mm"}.get(dados["papel"], "72mm")
    return ("<!doctype html><html lang=\"pt-BR\"><head><meta charset=\"utf-8\"><title>" + ("DANFE NFC-e" if tipo == "nfce" else "Impressão") + "</title><style>"
            f"@page{{margin:2mm}}body{{margin:0;width:{largura_mm}}}"
            "pre{font:12px/1.25 'Courier New',monospace;margin:0;white-space:pre-wrap}"
            ".qr{text-align:center;margin:4px 0}"
            ".quebra{break-after:page;page-break-after:always;height:0}</style></head><body><pre>" + corpo + "</pre>"
            "<script>window.addEventListener('load',function(){window.print();});</script></body></html>")
