"""Relatórios como visões e o layout de documento da empresa.

Uma visão ``type="report"`` descreve o corpo (como o QWeb do Odoo chama
``web.external_layout``). O cabeçalho, as cores e o rodapé vêm da empresa
ativa — Configurações › Layout de documentos. Filial sem escolha própria
usa o da matriz.

Quem monta o modelo também pode usar ``{{ assinatura }}`` no corpo: é a
assinatura de e-mail (HTML) do usuário que gera o relatório, definida na aba
Assinatura do cadastro do usuário. ``{{ assinatura_texto }}`` traz a mesma
assinatura em texto puro. ``{{ assinatura_rubrica }}`` traz a rubrica do
usuário (imagem desenhada ou importada, embutida como data URI) com linha e
nome abaixo. Sem assinatura definida, as variáveis ficam vazias e um bloco
``<div class="r-assinatura">...</div>`` simplesmente não aparece.
"""

from __future__ import annotations

from mooduo import clock
import base64
import datetime as dt
import html
import re
import xml.etree.ElementTree as ET
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path

from mooduo.addons.mooduo_core.models import LAYOUTS_DOCUMENTO, ancestors, format_cnpj
from mooduo.orm import Filter, fields as F
from mooduo.orm import registry
from mooduo.views import ViewError, ler_folha, ramo_do_env, resolve

COR_PRIMARIA = "#0b6b57"
COR_SECUNDARIA = "#245c9a"
_CSS_RELATORIO = Path(__file__).resolve().parents[2] / "web" / "static" / "relatorio.css"
_HEX = re.compile(r"^#[0-9a-fA-F]{6}$")
_LAYOUTS = dict(LAYOUTS_DOCUMENTO)
LAYOUT_AJUDA = {
    "light": "Logo e endereço à esquerda. A cor principal fica no título e na tabela.",
    "boxed": "Cabeçalho dentro de uma caixa com a cor principal.",
    "bold": "O nome da empresa em destaque na cor principal.",
    "striped": "Faixas diagonais nas duas cores, com os dados por cima.",
    "bubble": "Círculos nas duas cores ao redor do cabeçalho.",
    "wave": "Onda na cor principal acima do cabeçalho e no rodapé.",
    "folder": "O nome da empresa fica numa aba, como uma pasta.",
}
_MONEY_NAMES = {"preco_unitario", "preco_base", "valor", "valor_total"}
_WAVE = (
    '<svg class="r-wave" viewBox="0 0 1440 80" preserveAspectRatio="none" aria-hidden="true">'
    '<path fill="currentColor" d="M0,48 C180,8 360,8 540,40 C720,72 900,80 1080,48 C1260,16 1350,16 1440,40 '
    'L1440,80 L0,80 Z"/></svg>'
)
PREVIA_CORPO = """
<div class="page">
  <h2>Pedido de venda <span class="r-muted">PED/2026/00042</span></h2>
  <p><strong>Cliente</strong> Maria Souza</p>
  <p><strong>Data</strong> 18/11/2026 <span class="r-muted">· Referência PV-42</span></p>
  <table class="r-grid"><thead><tr>
    <th>Descrição</th><th class="num">Qtd.</th><th class="num">Preço</th><th class="num">Subtotal</th>
  </tr></thead><tbody>
    <tr><td>Café torrado 500 g</td><td class="num">2</td><td class="num">R$ 28,90</td><td class="num">R$ 57,80</td></tr>
    <tr><td>Filtro de papel</td><td class="num">1</td><td class="num">R$ 9,50</td><td class="num">R$ 9,50</td></tr>
  </tbody></table>
  <div class="r-totals"><div><span>Subtotal</span><span>R$ 67,30</span></div>
    <div class="r-total-final"><span>Valor final</span><span>R$ 67,30</span></div></div>
  <p class="r-muted">Prévia. Os relatórios impressos usam este cabeçalho e estas cores.</p>
</div>
"""


def _brl(v) -> str:
    try:
        d = Decimal(str(v or 0)).quantize(Decimal("0.01"), ROUND_HALF_UP)
    except InvalidOperation:
        return str(v)
    s = f"{d:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"R$ {s}"


def layouts() -> list[dict]:
    return [{"key": k, "label": label, "help": LAYOUT_AJUDA[k]} for k, label in LAYOUTS_DOCUMENTO]


def tinta(cor: str) -> str:
    """Texto legível em cima da cor: branco ou grafite."""
    n = (cor or COR_PRIMARIA).lstrip("#")
    if len(n) != 6:
        return "#ffffff"
    r, g, b = int(n[0:2], 16), int(n[2:4], 16), int(n[4:6], 16)
    return "#1c1c1c" if (r * 299 + g * 587 + b * 114) / 1000 > 160 else "#ffffff"


def _layout_hook(model, vals, rec):
    if "report_layout" in vals and vals["report_layout"] in ("", None):
        vals["report_layout"] = None
    for k, rotulo in (("report_cor_primaria", "Cor principal"), ("report_cor_secundaria", "Cor de apoio")):
        if k not in vals:
            continue
        s = "" if vals[k] is None else str(vals[k]).strip()
        if not s:
            vals[k] = None
        elif not _HEX.match(s):
            raise ValueError(f"{rotulo}: use uma cor no formato #0B6B57.")
        else:
            vals[k] = s.lower()
    for k, rotulo, limite in (("report_slogan", "Frase do cabeçalho", 120), ("report_rodape", "Texto do rodapé", 300)):
        if k in vals and isinstance(vals[k], str):
            texto = vals[k].strip()
            if len(texto) > limite:
                raise ValueError(f"{rotulo}: use no máximo {limite} caracteres.")
            vals[k] = texto
    return vals


def registrar(Company) -> None:
    if _layout_hook not in Company._vals_hooks:
        Company._vals_hooks.append(_layout_hook)


def _row(conn, company_id) -> dict | None:
    row = conn.execute(
        """SELECT id, coalesce(nome_fantasia, razao_social) AS nome, razao_social, cnpj,
                  logradouro, numero, complemento, bairro, municipio, uf, cep, telefone, email, logo,
                  report_layout, report_cor_primaria, report_cor_secundaria, report_slogan, report_rodape
             FROM core_company WHERE id = %s""",
        (company_id,),
    ).fetchone()
    if row is None:
        return None
    cols = ("id", "nome", "razao_social", "cnpj", "logradouro", "numero", "complemento", "bairro",
            "municipio", "uf", "cep", "telefone", "email", "logo", "report_layout", "report_cor_primaria",
            "report_cor_secundaria", "report_slogan", "report_rodape")
    return dict(zip(cols, row))


def layout_efetivo(env, company_id=None) -> dict:
    """Layout que a impressão usa: o da empresa, o da matriz ou o padrão."""
    cid = company_id or env.company_id
    chain_ids = [cid, *[a for a, _n in ancestors(env.conn, cid)]]
    rows = [r for i in chain_ids if (r := _row(env.conn, i))]
    if not rows:
        raise ViewError("Não há empresa ativa para montar o relatório.")
    own, *rest = rows

    def pick(key, default):
        if own.get(key) is not None:
            return own[key], "empresa", None
        for r in rest:
            if r.get(key) is not None:
                return r[key], "herdado", r["nome"]
        return default, "padrao", None

    layout, origem, origem_nome = pick("report_layout", "light")
    if layout not in _LAYOUTS:
        layout = "light"
    cor1, o1, n1 = pick("report_cor_primaria", COR_PRIMARIA)
    cor2, _o2, _n2 = pick("report_cor_secundaria", COR_SECUNDARIA)
    slogan, _os, _ns = pick("report_slogan", "")
    rodape, _or, _nr = pick("report_rodape", "")
    if origem == "padrao" and o1 == "herdado":
        origem, origem_nome = "herdado", n1
    logo = next((r["logo"] for r in rows if r.get("logo")), None)
    return {
        "layout": layout,
        "layout_label": _LAYOUTS.get(layout, layout),
        "cor_primaria": cor1,
        "cor_secundaria": cor2,
        "tinta": tinta(cor1),
        "slogan": slogan or "",
        "rodape": rodape or "",
        "origem": origem,
        "origem_nome": origem_nome,
        "empresa": _empresa(own, logo),
    }


def _empresa(row: dict, logo) -> dict:
    rua = " ".join(p for p in (row.get("logradouro"), row.get("numero")) if p)
    rua = ", ".join(p for p in (rua, row.get("complemento")) if p)
    cidade = " / ".join(p for p in (row.get("municipio"), row.get("uf")) if p)
    cep = row.get("cep") or ""
    if len(cep) == 8:
        cep = f"{cep[:5]}-{cep[5:]}"
    linhas = [p for p in (rua, row.get("bairro"), " ".join(p for p in (cidade, cep) if p)) if p]
    if row.get("razao_social") and row["razao_social"] != row["nome"]:
        linhas.insert(0, row["razao_social"])
    meta = [p for p in (f"CNPJ {format_cnpj(row.get('cnpj'))}" if row.get("cnpj") else "",
                        row.get("telefone") or "", row.get("email") or "") if p]
    return {"nome": row["nome"] or "Empresa", "linhas": linhas, "meta": " · ".join(meta), "logo": _data_uri(logo)}


def _data_uri(blob) -> str | None:
    if not blob:
        return None
    b = bytes(blob)
    if len(b) > 2_000_000:
        return None
    if b.startswith(b"\x89PNG"):
        mime = "image/png"
    elif b.startswith(b"\xff\xd8\xff"):
        mime = "image/jpeg"
    elif b.startswith(b"GIF8"):
        mime = "image/gif"
    elif b.startswith(b"RIFF") and b[8:12] == b"WEBP":
        mime = "image/webp"
    elif b.lstrip().startswith((b"<svg", b"<?xml")):
        mime = "image/svg+xml"
    else:
        return None
    return f"data:{mime};base64,{base64.b64encode(b).decode()}"


def _monograma(nome: str) -> str:
    partes = [p for p in re.split(r"\s+", nome or "") if p[:1].isalnum()]
    if not partes:
        return "M"
    if len(partes) == 1:
        return partes[0][:2].upper()
    return (partes[0][0] + partes[1][0]).upper()


def _estilo_folha(lay: dict, folha: dict | None) -> str:
    folha = folha or ler_folha(None)
    m = folha["margins"]
    return (
        f'--r-primary:{html.escape(lay["cor_primaria"])};'
        f'--r-secondary:{html.escape(lay["cor_secundaria"])};'
        f'--r-on-primary:{html.escape(lay["tinta"])};'
        f'--r-page-w:{folha["width"]};--r-page-h:{folha["height"]};'
        f'--r-m-top:{m["top"]};--r-m-right:{m["right"]};--r-m-bottom:{m["bottom"]};--r-m-left:{m["left"]}'
    )


def css_pagina(folha: dict) -> str:
    m = folha["margins"]
    return (f"@page {{ size: {folha['width']}mm {folha['height']}mm; "
            f"margin: {m['top']}mm {m['right']}mm {m['bottom']}mm {m['left']}mm; }}")


def artigo(lay: dict, corpo: str, folha: dict | None = None) -> str:
    """Documento no padrão do relatório HTML do Odoo: empresa à esquerda, título e tabela."""
    emp = lay["empresa"]
    if emp["logo"]:
        marca = f'<img src="{emp["logo"]}" alt="">'
    else:
        marca = f'<span class="r-mono">{html.escape(_monograma(emp["nome"]))}</span>'
    endereco = "<br>".join(html.escape(x) for x in emp["linhas"])
    slogan = html.escape(lay["slogan"])
    rodape = html.escape(lay["rodape"])
    return (
        f'<article class="r-sheet r-layout-{html.escape(lay["layout"])}" '
        f'style="{_estilo_folha(lay, folha)}">'
        f'<header class="r-head"><div class="r-mark">{marca}</div><div class="r-id">'
        f'<div class="r-name" data-company-name>{html.escape(emp["nome"])}</div>'
        f'<div class="r-slogan" data-slogan>{slogan}</div>'
        f'<div class="r-addr">{endereco}</div>'
        f'<div class="r-meta">{html.escape(emp["meta"])}</div></div></header>'
        f'<div class="r-body">{corpo}</div>'
        f'<footer class="r-foot"><div class="r-foot-text" data-footer>{rodape}</div></footer></article>'
    )


def pagina(lay: dict, corpo: str, titulo: str, folha: dict | None = None) -> str:
    folha = folha or ler_folha(None)
    return f"""<!doctype html>
<html lang="pt-BR"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(titulo)}</title>
<link rel="stylesheet" href="/static/relatorio.css">
<style>{css_pagina(folha)}</style>
</head><body>
<div class="nao-imprime"><button type="button" onclick="window.print()">Imprimir</button>
<a href="javascript:history.back()">Voltar</a></div>
{artigo(lay, corpo, folha)}
</body></html>"""


def _corpo_elementos(root):
    for el in list(root):
        if el.tag == "t" and (el.get("t-call") or "") in ("external_layout", "web.external_layout", "mooduo.external_layout"):
            yield from list(el)
        else:
            yield el


_VAR_ASSINATURA = re.compile(r"\{\{\s*(assinatura(?:_texto|_rubrica)?|codigo_barras_chave)\s*\}\}")


def assinatura_usuario(env) -> str:
    """Assinatura (HTML) do usuário que gera o relatório; vazia se ele não definiu."""
    try:
        if env.user_id:
            linha = env.conn.execute(
                "SELECT assinatura FROM core_user WHERE id = %s", (env.user_id,)).fetchone()
            return (linha[0] or "").strip() if linha else ""
    except Exception:  # noqa: BLE001 — relatório não pode quebrar por falta da assinatura
        return ""
    return ""


def assinatura_usuario_texto(env) -> str:
    """A assinatura do usuário em texto puro, para onde HTML não cabe."""
    texto = re.sub(r"(?is)<(script|style).*?</\1>", "", assinatura_usuario(env))
    texto = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</h\d>|</li>|</tr>", "\n", texto)
    texto = re.sub(r'(?i)<a [^>]*href="([^"]+)"[^>]*>(.*?)</a>', r"\2 (\1)", texto)
    texto = re.sub(r"<[^>]+>", "", texto)
    texto = html.unescape(texto)
    return re.sub(r"\n{3,}", "\n\n",
                  "\n".join(linha.strip() for linha in texto.splitlines())).strip()


def rubrica_usuario(env) -> str:
    """Rubrica (imagem) do usuário que gera o relatório, como bloco HTML pronto:
    a imagem embutida, linha e nome abaixo. Vazia se ele não cadastrou rubrica."""
    try:
        if not env.user_id:
            return ""
        linha = env.conn.execute(
            "SELECT nome, assinatura_imagem FROM core_user WHERE id = %s", (env.user_id,)).fetchone()
    except Exception:  # noqa: BLE001 — relatório não pode quebrar por falta da rubrica
        return ""
    if not linha or not linha[1]:
        return ""
    dados = bytes(linha[1])
    tipo = ("image/png" if dados[:8] == b"\x89PNG\r\n\x1a\n" else
            "image/jpeg" if dados[:3] == b"\xff\xd8\xff" else
            "image/webp" if dados[:4] == b"RIFF" and dados[8:12] == b"WEBP" else None)
    if not tipo:
        return ""
    uri = f"data:{tipo};base64," + base64.b64encode(dados).decode()
    nome = html.escape((linha[0] or "").strip())
    return (f'<span class="r-rubrica-bloco"><img class="r-rubrica" src="{uri}" alt="Assinatura">'
            f'<span class="r-rubrica-nome">{nome}</span></span>')


def codigo_barras_chave(rec) -> str:
    """Código de barras (Code 128) da chave de acesso do registro, como imagem embutida.

    É o que permite montar DANFE simplificado/etiqueta como view de relatório: a view
    desenha o leiaute e ``{{ codigo_barras_chave }}`` entra com o código da chave."""
    chave = "".join(c for c in str(getattr(rec, "chave", "") or "") if c.isdigit())
    if len(chave) != 44:
        return ""
    try:
        import barcode
        from barcode.writer import ImageWriter

        from io import BytesIO

        buf = BytesIO()
        barcode.get("code128", chave, writer=ImageWriter()).write(
            buf, options={"write_text": False, "module_height": 12.0, "quiet_zone": 2.0})
        uri = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()
        return f'<img class="r-codigo-barras" src="{uri}" alt="Código de barras da chave de acesso">'
    except Exception:  # noqa: BLE001 — relatório não pode quebrar por falta da biblioteca
        return ""


def contexto_relatorio(env, rec=None) -> dict:
    """Variáveis de contexto disponíveis para quem monta um modelo de relatório."""
    return {"assinatura": assinatura_usuario(env),
            "assinatura_texto": assinatura_usuario_texto(env),
            "assinatura_rubrica": rubrica_usuario(env),
            "codigo_barras_chave": codigo_barras_chave(rec) if rec is not None else ""}


def render_corpo(env, model: str, rec, root) -> str:
    cls = registry.get(model)
    contexto = contexto_relatorio(env, rec)
    return "".join(_el(el, rec, env, cls, contexto) for el in _corpo_elementos(root))


def conteudo_do_relatorio(env, model: str, rec, *, xml_id: str | None = None) -> dict:
    from mooduo.orm.custo_entrada_lab import exigir_web

    exigir_web(env, model)
    if model == "compra.pedido":
        from mooduo.orm import AccessError
        from mooduo.orm.operacoes import modo_lab

        if modo_lab(env.conn):
            raise AccessError("Modelo de impressão de compras indisponível até a revisão dos campos relacionados.")
    root, _prim, _exts = resolve(env.conn, model, "report", xml_id=xml_id, ramo=ramo_do_env(env))
    if root.tag != "report":
        raise ViewError("A visão de relatório precisa começar com <report>.")
    lay = layout_efetivo(env, getattr(rec, "company_id", None) or env.company_id)
    folha = ler_folha(root)
    titulo = root.get("string") or (registry.get(model)._description if model in registry else "Relatório")
    return {"titulo": titulo, "html": artigo(lay, render_corpo(env, model, rec, root), folha),
            "css": css_pagina(folha)}


def html_do_relatorio(env, model: str, rec, *, xml_id: str | None = None) -> str:
    doc = conteudo_do_relatorio(env, model, rec, xml_id=xml_id)
    return (f'<!doctype html><html lang="pt-BR"><head><meta charset="utf-8">'
            f'<title>{html.escape(doc["titulo"])}</title>'
            f'<link rel="stylesheet" href="/static/relatorio.css"><style>{doc["css"]}</style></head>'
            f'<body class="r-standalone">{doc["html"]}</body></html>')


def nome_arquivo_pdf(rec) -> str:
    """Nome do arquivo: número do documento, traço e o id. Ex.: ``PED/2026/00002 - <id>.pdf``."""
    nome = (rec.display_name or "documento").replace("\r", " ").replace("\n", " ").replace('"', "").strip()
    return f"{nome} - {rec.id}.pdf"


def pdf_do_relatorio(env, model: str, rec, *, xml_id: str | None = None) -> tuple[bytes, str]:
    """O mesmo HTML do relatório, em PDF, para o botão Imprimir baixar o arquivo."""
    doc = conteudo_do_relatorio(env, model, rec, xml_id=xml_id)
    nome = nome_arquivo_pdf(rec)
    return pdf_de_conteudo(doc, nome), nome


def pdf_de_conteudo(doc: dict, nome: str) -> bytes:
    """Imprime o conteúdo de um relatório já renderizado, inclusive snapshots."""
    from weasyprint import HTML

    css = ((doc.get("css_base") or _CSS_RELATORIO.read_text(encoding="utf-8"))
           + "\n" + doc["css"]
           + "\nbody{margin:0}.r-sheet{padding:0}")
    pagina = (f'<!doctype html><html lang="pt-BR"><head><meta charset="utf-8">'
              f'<title>{html.escape(nome)}</title><style>{css}</style></head>'
              f'<body class="r-standalone">{doc["html"]}</body></html>')
    return HTML(string=pagina).write_pdf()


def _el(el, rec, env, cls, contexto: dict | None = None) -> str:
    contexto = contexto or {}
    if el.tag is ET.Comment:
        return ""
    if el.tag == "p" and _paragrafo_vazio(el, rec, cls, contexto):
        return ""
    if el.tag == "field":
        return _campo(el, rec, env, cls, contexto)
    if el.tag == "t":
        return _miolo(el, rec, env, cls, contexto)
    if el.tag in ("br", "hr"):
        return f"<{el.tag}>"
    miolo = _miolo(el, rec, env, cls, contexto)
    if "r-assinatura" in (el.get("class") or "").split() and not miolo.strip():
        return ""  # sem assinatura definida, o bloco não aparece no documento
    return f"<{el.tag}{_attrs(el)}>{miolo}</{el.tag}>"


def _paragrafo_vazio(el, rec, cls, contexto: dict | None = None) -> bool:
    """Um parágrafo some quando todos os campos dele estão vazios (ex.: vendedor em branco)."""
    campos = [c for c in el.iter("field") if c is not el]
    if not campos:
        texto = "".join(el.itertext())
        variaveis = _VAR_ASSINATURA.findall(texto)
        return bool(variaveis) and not any((contexto or {}).get(v) for v in variaveis)
    for campo in campos:
        fld = cls._fields.get(campo.get("name") or "")
        if fld is None or isinstance(fld, F.One2many):
            return False
        if getattr(rec, campo.get("name") or "", None) not in (None, "", []):
            return False
    return True


def _texto(texto: str | None, contexto: dict) -> str:
    """Texto do modelo escapado, com ``{{ assinatura }}`` (HTML) e
    ``{{ assinatura_texto }}`` (texto puro) do usuário que gera o relatório."""
    partes, pos = [], 0
    for m in _VAR_ASSINATURA.finditer(texto or ""):
        partes.append(html.escape((texto or "")[pos:m.start()]))
        if m.group(1) in ("assinatura", "assinatura_rubrica", "codigo_barras_chave"):
            partes.append(contexto.get(m.group(1)) or "")
        else:
            partes.append(html.escape(contexto.get("assinatura_texto") or "").replace("\n", "<br>"))
        pos = m.end()
    partes.append(html.escape((texto or "")[pos:]))
    return "".join(partes)


def _miolo(el, rec, env, cls, contexto: dict | None = None) -> str:
    contexto = contexto or {}
    partes = [_texto(el.text, contexto)]
    for filho in el:
        partes.append(_el(filho, rec, env, cls, contexto))
        partes.append(_texto(filho.tail, contexto))
    return "".join(partes)


def _attrs(el) -> str:
    partes = []
    for k in ("class", "colspan", "rowspan"):
        v = el.get(k)
        if v and not re.search(r"[<>\"']", v):
            partes.append(f' {k}="{html.escape(v, quote=True)}"')
    return "".join(partes)


def _campo(el, rec, env, cls, contexto: dict | None = None) -> str:
    nome = el.get("name") or ""
    fld = cls._fields.get(nome)
    if fld is None:
        return ""
    if isinstance(fld, F.One2many) and list(el):
        linhas = env[fld.comodel].search(Filter.eq(fld.inverse, rec.id))
        line_cls = registry.get(fld.comodel)
        return "".join(_miolo(el, linha, env, line_cls, contexto) for linha in linhas)
    valor = getattr(rec, nome, None)
    return html.escape(_formatar(fld, valor, env))


def _formatar(fld, valor, env) -> str:
    if isinstance(fld, F.Boolean):
        if valor is None:
            return "—"
        return "Sim" if valor else "Não"
    if valor in (None, "", []):
        return "—"
    if isinstance(fld, F.Many2one):
        outro = env[fld.comodel].browse([valor])
        return outro.display_name if outro else "—"
    if isinstance(fld, F.Many2many):
        nomes = []
        for i in valor:
            outro = env[fld.comodel].browse([i])
            if outro:
                nomes.append(outro.display_name)
        return ", ".join(nomes) or "—"
    if isinstance(fld, F.Selection):
        return dict(fld.selection).get(valor, str(valor))
    if isinstance(fld, F.Monetary) or fld.name in _MONEY_NAMES:
        return _brl(valor)
    if isinstance(fld, (F.Numeric, F.Float, F.Integer)):
        return _numero(valor)
    if isinstance(fld, F.Date) and isinstance(valor, dt.date):
        return valor.strftime("%d/%m/%Y")
    if isinstance(fld, F.Datetime) and isinstance(valor, dt.datetime):
        return clock.local(valor).strftime("%d/%m/%Y %H:%M")
    if isinstance(fld, F.Binary):
        return "—"
    return str(valor)


def _numero(valor) -> str:
    try:
        txt = format(Decimal(str(valor)), "f")
    except (InvalidOperation, ValueError):
        return str(valor)
    if "." in txt:
        txt = txt.rstrip("0").rstrip(".")
    return txt.replace(".", ",") or "0"
