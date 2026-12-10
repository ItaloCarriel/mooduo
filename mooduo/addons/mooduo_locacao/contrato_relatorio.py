"""Relatório XML de contrato. O editor usa o mesmo formato e renderizador dos demais relatórios."""
from __future__ import annotations

import copy
import re
import xml.etree.ElementTree as ET
from decimal import Decimal
from html.parser import HTMLParser

from mooduo.addons.mooduo_settings import relatorio as R
from mooduo.views import ViewError, ler_folha, parse_arch, to_string, validate_tree

PADRAO = """<report string="Contrato de locação" paper="A4">
  <t t-call="external_layout">
    <div class="page">
      <h2>Contrato de locação <field name="numero_contrato"/></h2>
      <p><strong>Locatário:</strong> <field name="cliente"/></p>
      <p><strong>Período:</strong> <field name="inicio"/> a <field name="fim"/></p>
      <h3>1. Objeto da locação</h3>
      <p>Bens incluídos neste contrato: <field name="bens"/>.</p>
      <h3>2. Valores</h3>
      <p>Valor registrado no contrato: <field name="total_contrato"/>.</p>
      <h3>3. Condições combinadas</h3>
      <p><field name="observacao"/></p>
      <p>________________________________________</p>
      <p>Assinatura do cliente</p>
    </div>
  </t>
</report>"""
PARTES = {"numero_contrato", "cliente", "bens", "total_contrato"}
CAMPOS = PARTES | {"numero", "inicio", "fim", "total", "cliente_id", "observacao", "item_ids"}
LINHA = {"bem_id", "inicio", "fim", "quantidade", "valor_unitario", "periodicidade", "total"}
EXEMPLO = {"numero_contrato": "LOC-000001", "numero": "1", "cliente": "Cliente de exemplo",
           "cliente_id": "Cliente de exemplo", "inicio": "01/01/2027", "fim": "31/01/2027",
           "bens": "Impressora XYZ · Série DEMO-01", "total_contrato": "R$ 150,00", "total": "150,00",
           "observacao": "Condições de retirada e devolução acordadas entre as partes."}
EXEMPLO_ITEM = {"bem_id": EXEMPLO["bens"], "inicio": EXEMPLO["inicio"], "fim": EXEMPLO["fim"],
                "quantidade": "1", "valor_unitario": "150,00", "periodicidade": "Mensal", "total": "150,00"}
LEGADO = {"numero": "numero_contrato", "cliente": "cliente", "bem": "bens", "inicio": "inicio", "fim": "fim"}


def _texto_no(el, texto):
    """Substitui um campo autorizado por texto que ainda será escapado pelo renderizador nativo."""
    el.tag = "span"
    el.attrib.clear()
    el.text = str(texto or "—")
    el[:] = []


def validar(arch):
    raiz = parse_arch(arch)
    base = copy.deepcopy(raiz)
    grupos = list(base.iter("field"))
    if sum(1 for n in grupos if n.get("name") == "item_ids") > 1:
        raise ViewError("Use uma única tabela de bens por relatório.")
    internos = set()
    for el in grupos:
        if el.get("name") == "item_ids":
            internos.update(n for sub in el for n in sub.iter("field"))
    if len(list(base.iter())) > 1000:
        raise ViewError("O relatório tem elementos demais.")
    pilha = [(base, 0)]
    while pilha:
        el, profundidade = pilha.pop()
        if profundidade > 18:
            raise ViewError("O XML tem níveis demais. Simplifique a estrutura.")
        pilha.extend((n, profundidade + 1) for n in el)
    for el in grupos:
        nome = el.get("name")
        if nome not in (LINHA if el in internos else CAMPOS):
            raise ViewError(f"Campo não disponível no contrato: {nome or '(sem nome)'}.")
        if nome == "item_ids" and not list(el):
            raise ViewError("Use item_ids com a estrutura de uma linha dentro do campo.")
        if nome in PARTES:
            if list(el) or set(el.attrib) != {"name"}:
                raise ViewError(f"Use <field name=\"{nome}\"/> sem conteúdo adicional.")
            _texto_no(el, "exemplo")
    erros = validate_tree("loc.contrato", "report", base)
    if erros:
        raise ViewError(erros[0])
    if not any((n.text or "").strip() or n.tag == "field" for n in base.iter()):
        raise ViewError("Escreva o conteúdo do contrato no relatório.")
    return raiz


def validar_modelo(model, vals, rec):
    del model, rec
    if "xml_relatorio" in vals:
        xml = vals.get("xml_relatorio")
        if xml:
            validar(xml)
        else:
            vals["xml_relatorio"] = None
    return vals


def garantir_padrao_xml(env):
    cid = env.company_id
    if not cid:
        return
    cls = env["loc.modelo"]
    codigo = "locacao_xml_padrao"
    dom = R.Filter.and_(R.Filter.eq("company_id", cid), R.Filter.eq("codigo", codigo))
    if cls.search_count(dom):
        return
    env.conn.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (f"loc_modelo_xml:{cid}",))
    if not cls.search_count(dom):
        cls.create({"company_id": cid, "codigo": codigo, "nome": "Contrato padrão (XML)", "xml_relatorio": PADRAO,
                    "observacao": "Modelo inicial editável. Revise as cláusulas antes de usar com o cliente."})


def _p_com_campos(p, texto):
    resto = texto or ""
    p.text = ""
    ult = None
    pos = 0
    for m in re.finditer(r"\{(numero|cliente|bem|inicio|fim)\}", resto):
        trecho = resto[pos:m.start()]
        if ult is None:
            p.text = trecho
        else:
            ult.tail = trecho
        ult = ET.SubElement(p, "field", {"name": LEGADO[m.group(1)]})
        pos = m.end()
    if ult is None:
        p.text = resto
    else:
        ult.tail = resto[pos:]


def xml_de_modelo(env, modelo):
    from . import servico as LS

    if modelo and modelo.xml_relatorio:
        return modelo.xml_relatorio
    antigas = LS.clausulas_do_modelo(env, modelo.id) if modelo else []
    if not antigas:
        return PADRAO
    raiz = parse_arch(PADRAO)
    folha = raiz.find("./t/div")
    antigo_objeto = next((i for i, el in enumerate(folha) if el.tag == "h3"), 0)
    ultimo = list(folha)[-2:]
    for el in list(folha)[antigo_objeto:]:
        folha.remove(el)
    secao_atual = None
    for secao, titulo, texto in antigas:
        if secao != secao_atual:
            ET.SubElement(folha, "h3").text = secao
            secao_atual = secao
        ET.SubElement(folha, "p", {"class": "o-strong"}).text = titulo
        _p_com_campos(ET.SubElement(folha, "p"), texto)
    folha.extend(ultimo)
    return to_string(raiz)


def _expandir_itens(raiz, itens):
    for el in list(raiz.iter("field")):
        if el.get("name") != "item_ids":
            continue
        moldes = list(el)
        el.tag, el.attrib = "t", {}
        el[:] = []
        for dados in itens:
            for molde in moldes:
                copia = copy.deepcopy(molde)
                for f in list(copia.iter("field")):
                    _texto_no(f, dados.get(f.get("name")))
                el.append(copia)


def previa(env, arch):
    raiz = validar(arch)
    _expandir_itens(raiz, [EXEMPLO_ITEM])
    for el in list(raiz.iter("field")):
        _texto_no(el, EXEMPLO.get(el.get("name")))
    return _artigo(env, raiz, None)


def _artigo(env, raiz, contrato):
    cid = contrato.company_id if contrato else env.company_id
    lay = R.layout_efetivo(env, cid)
    folha = ler_folha(raiz)
    corpo = R.render_corpo(env, "loc.contrato", contrato, raiz)
    return {"titulo": raiz.get("string") or "Contrato de locação", "html": R.artigo(lay, corpo, folha),
            "css": R.css_pagina(folha)}


def _legado_assinado(env, contrato):
    # Usa somente as cláusulas copiadas na assinatura antiga, nunca o modelo atual.
    raiz = parse_arch(PADRAO)
    folha = raiz.find("./t/div")
    for el in list(folha)[3:-2]:
        folha.remove(el)
    secao_atual = None
    for cla in env["loc.contrato_clausula"].search(R.Filter.eq("contrato_id", contrato.id), order="ordem, id"):
        if cla.secao_nome != secao_atual:
            folha.insert(len(folha) - 2, ET.Element("h3"))
            folha[-3].text = cla.secao_nome
            secao_atual = cla.secao_nome
        p = ET.Element("p")
        p.text = f"{cla.titulo}. {cla.texto}"
        folha.insert(len(folha) - 2, p)
    return raiz


def congelar(doc):
    return {**doc, "css_base": R._CSS_RELATORIO.read_text(encoding="utf-8")}


def documento(env, contrato):
    """Um documento completo para impressão, prévia e emissão para assinatura do cliente."""
    from . import servico as LS

    pronto = contrato.relatorio_congelado
    if pronto:
        return pronto
    modelo = env["loc.modelo"].browse([contrato.modelo_id]) if contrato.modelo_id else None
    if contrato.assinado_em and contrato.estado != "rascunho":
        raiz = _legado_assinado(env, contrato)
    else:
        raiz = validar(xml_de_modelo(env, modelo))
    cliente = env["core.parceiro"].browse([contrato.cliente_id])
    if not cliente:
        raise LS.LocacaoErro("Cliente não encontrado ou sem acesso.")
    itens = LS._itens(env, contrato)
    if len(itens) > 500:
        raise LS.LocacaoErro("O relatório aceita até 500 bens por contrato.")
    from .models import PERIODICIDADES, preco_do_bem

    nomes, linhas = [], []
    total = Decimal("0.00")
    for it in itens:
        bem = LS._bem(env, it.bem_id)
        nome = LS.bem_txt(env, bem)
        nomes.append(nome)
        qtd, valor, periodicidade = it.quantidade or Decimal("1"), it.valor_unitario, it.periodicidade
        # Mostra o valor que a assinatura fixará, se ainda depende da tabela vigente.
        if valor is None and contrato.estado == "rascunho":
            achado = preco_do_bem(env, it.bem_id, periodicidade)
            if achado:
                valor, periodicidade = achado[0], periodicidade or achado[1]
        subtotal = (qtd * valor).quantize(Decimal("0.01")) if valor is not None else None
        total += subtotal or Decimal("0")
        linhas.append({"bem_id": nome, "inicio": LS.data_txt(it.inicio), "fim": LS.data_txt(it.fim),
                       "quantidade": R._numero(qtd), "valor_unitario": R._brl(valor) if valor is not None else "—",
                       "periodicidade": dict(PERIODICIDADES).get(periodicidade, ""),
                       "total": R._brl(subtotal) if subtotal is not None else "—"})
    _expandir_itens(raiz, linhas)
    dados = {"numero_contrato": contrato.display_name, "cliente": cliente.nome, "bens": "; ".join(nomes),
             "total_contrato": R._brl(total), "total": R._numero(total)}
    for el in raiz.iter("field"):
        nome = el.get("name")
        if nome in dados:
            _texto_no(el, dados[nome])
    return _artigo(env, raiz, contrato)


class _Texto(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.partes = []

    def handle_data(self, texto):
        self.partes.append(texto)

    def handle_starttag(self, tag, attrs):
        if tag in {"p", "h1", "h2", "h3", "br", "td", "th", "li", "div", "header", "footer"}:
            self.partes.append("\n")


def texto_do_documento(doc):
    parser = _Texto()
    parser.feed(doc["html"])
    return "\n".join(l for s in "".join(parser.partes).splitlines() if (l := " ".join(s.split())))
