"""Prévia impressa de NF-e, CT-e e MDF-e, antes da emissão.

O conteúdo sai dos mesmos ``montar_*`` que a emissão usa (só leitura: o número que a emissão reservaria é apenas
consultado). Nada é assinado, gravado nem transmitido à SEFAZ. O papel é o do relatório da empresa: cabeçalho, cores
e rodapé de ``mooduo_settings.relatorio`` (``layout_efetivo``, ``artigo``, ``css_pagina``).
"""

from __future__ import annotations

import html
from decimal import Decimal

from mooduo.addons.mooduo_settings import relatorio as R
from mooduo.views import ler_folha

ZERO = Decimal("0")
TITULOS = {"nfe": "NF-e", "cte": "CT-e", "mdfe": "MDF-e"}
AVISO = ("PRÉVIA, sem valor fiscal. Nada foi assinado, gravado nem enviado à SEFAZ. "
         "O número e os dados podem mudar na emissão.")

_CSS_PREVIA = """
.previa-aviso{border:1px dashed #b42318;color:#b42318;padding:6px 10px;margin:0 0 10px;font-size:9pt;font-weight:600}
.previa-kv{width:100%;border-collapse:collapse;margin:4px 0 10px}
.previa-kv th{width:30%;text-align:left;font-weight:600;padding:2px 6px;vertical-align:top}
.previa-kv td{padding:2px 6px;vertical-align:top}
.previa-sec{font-size:10pt;font-weight:700;margin:12px 0 4px;border-bottom:1px solid #999}
"""


# ----------------------------------------------------------------- formatação
def _e(v) -> str:
    return html.escape("" if v is None else str(v))


def _moeda(v) -> str:
    if v is None or v == "":
        return "—"
    s = f"{Decimal(str(v)):,.2f}"
    return "R$ " + s.replace(",", "§").replace(".", ",").replace("§", ".")


def _qtd(v) -> str:
    if v is None or v == "":
        return "—"
    s = f"{Decimal(str(v)).normalize():f}"
    return s.replace(".", ",")


def _data(v) -> str:
    return v.strftime("%d/%m/%Y %H:%M") if v else "na emissão"


# tPag da NF-e (tabela da SEFAZ), com o nome que aparece na conferência
FORMAS_PAGAMENTO = {"01": "Dinheiro", "02": "Cheque", "03": "Cartão de crédito", "04": "Cartão de débito",
                    "05": "Crédito loja", "10": "Vale alimentação", "11": "Vale refeição", "12": "Vale presente",
                    "13": "Vale combustível", "15": "Boleto", "16": "Depósito", "17": "PIX", "18": "Transferência",
                    "90": "Sem pagamento", "99": "Outros"}


def _kv(pares) -> str:
    linhas = "".join(f"<tr><th>{_e(k)}</th><td>{_e(v) if v not in (None, '') else '—'}</td></tr>"
                     for k, v in pares)
    return f'<table class="previa-kv">{linhas}</table>'


def _sec(titulo: str) -> str:
    return f'<div class="previa-sec">{_e(titulo)}</div>'


def _endereco(end) -> str:
    if end is None:
        return ""
    rua = ", ".join(p for p in (getattr(end, "logradouro", ""), getattr(end, "numero", "")) if p)
    cidade = " / ".join(p for p in (getattr(end, "municipio", ""), getattr(end, "uf", "")) if p)
    return " · ".join(p for p in (rua, getattr(end, "bairro", ""), cidade, getattr(end, "cep", "")) if p)


def _parte(p) -> str:
    if p is None:
        return "—"
    return f"{p.nome} · {p.documento}" + (f" · {_endereco(p.endereco)}" if getattr(p, "endereco", None) else "")


# ----------------------------------------------------------------- corpo de cada documento
def corpo_nfe(nf) -> str:
    emit = nf.emitente
    linhas = "".join(
        f"<tr><td>{_e(i.codigo)}</td><td>{_e(i.descricao)}</td><td>{_e(i.ncm)}</td><td>{_e(i.cfop)}</td>"
        f"<td>{_e(i.unidade)}</td><td class=\"num\">{_qtd(i.quantidade)}</td>"
        f"<td class=\"num\">{_moeda(i.valor_unitario)}</td><td class=\"num\">{_moeda(i.desconto)}</td>"
        f"<td class=\"num\">{_moeda(i.valor_produto - i.desconto)}</td></tr>"
        for i in nf.itens)
    produtos = sum((i.valor_produto for i in nf.itens), ZERO)
    desconto = sum((i.desconto for i in nf.itens), ZERO)
    total = produtos - desconto
    dest = nf.destinatario
    pagamentos = _kv([(FORMAS_PAGAMENTO.get(p.forma, p.forma), _moeda(p.valor)) for p in nf.pagamentos])
    return (
        f'<h2>NF-e modelo {nf.modelo} <span class="r-muted">série {_e(nf.serie)} · número previsto {_e(nf.numero)}'
        f'</span></h2>'
        + _kv([("Emitente", f"{emit.razao_social} · CNPJ {emit.cnpj}"),
               ("Emissão prevista", _data(nf.emissao)), ("Natureza da operação", nf.natureza),
               ("CFOP", ", ".join(sorted({i.cfop for i in nf.itens}))),
               ("Destinatário", f"{dest.nome} · {dest.documento}" if dest else "Consumidor final sem identificação"),
               ("Endereço do destinatário", _endereco(dest.endereco) if dest else "")])
        + _sec("Itens")
        + '<table class="r-grid"><thead><tr><th>Código</th><th>Descrição</th><th>NCM</th><th>CFOP</th>'
          '<th>Un.</th><th class="num">Qtd.</th><th class="num">Vlr. unit.</th><th class="num">Desc.</th>'
          f'<th class="num">Total</th></tr></thead><tbody>{linhas}</tbody></table>'
        + '<div class="r-totals">'
          f'<div><span>Valor dos produtos</span><span>{_moeda(produtos)}</span></div>'
          f'<div><span>Descontos</span><span>{_moeda(desconto)}</span></div>'
          f'<div class="r-total-final"><span>Valor total da nota</span><span>{_moeda(total)}</span></div></div>'
        + _sec("Pagamento") + (pagamentos if nf.pagamentos else "<p>—</p>")
        + (_sec("Informações complementares") + f"<p>{_e(nf.informacao_complementar)}</p>"
           if nf.informacao_complementar else "")
    )


def corpo_cte(ct) -> str:
    emit = ct.emitente
    mi, mf = ct.mun_ini, ct.mun_fim
    componentes = "".join(f"<tr><td>{_e(n)}</td><td class=\"num\">{_moeda(v)}</td></tr>" for n, v in ct.componentes)
    sem_componentes = '<tr><td>Frete</td><td class="num">—</td></tr>'
    chaves = "<br>".join(_e(c) for c in ct.chaves_nfe) or "—"
    icms = ct.icms or {}
    return (
        f'<h2>CT-e <span class="r-muted">série {_e(ct.serie)} · número previsto {_e(ct.numero)}</span></h2>'
        + _kv([("Emitente", f"{emit.nome} · CNPJ {emit.cnpj}"),
               ("Emissão prevista", _data(ct.emissao)), ("Natureza da prestação", ct.natureza),
               ("CFOP", ct.cfop), ("Tomador", {0: "Remetente", 1: "Exportação", 2: "Recebedor", 3: "Destinatário",
                                               4: "Outro"}.get(ct.tomador, ct.tomador)),
               ("Início da prestação", f"{mi[1]} / {mi[2]}"), ("Fim da prestação", f"{mf[1]} / {mf[2]}"),
               ("RNTRC", ct.rntrc)])
        + _sec("Partes")
        + _kv([("Remetente", _parte(ct.remetente)), ("Destinatário", _parte(ct.destinatario)),
               ("Expedidor", _parte(ct.expedidor)), ("Recebedor", _parte(ct.recebedor))])
        + _sec("Carga")
        + _kv([("Produto predominante", ct.produto), ("Peso", f"{_qtd(ct.carga_peso)} ({ct.unidade})"),
               ("Valor da carga", _moeda(ct.carga_valor)), ("NF-e transportadas", chaves)])
        + _sec("Prestação")
        + '<table class="r-grid"><thead><tr><th>Componente</th><th class="num">Valor</th></tr></thead>'
          f'<tbody>{componentes or sem_componentes}</tbody></table>'
        + '<div class="r-totals">'
          f'<div><span>ICMS</span><span>{_e(icms.get("cst", "—"))} · base {_moeda(icms.get("base"))}</span></div>'
          f'<div class="r-total-final"><span>Valor total da prestação</span>'
          f'<span>{_moeda(ct.valor_prestacao)}</span></div></div>'
        + (_sec("Observação") + f"<p>{_e(ct.observacao)}</p>" if ct.observacao else "")
    )


def corpo_mdfe(m) -> str:
    emit = m.emitente
    tr = m.tracao
    carreg = ", ".join(f"{loc.municipio}/{m.uf_ini}" for loc in m.carregamentos) or "—"
    descargas = "".join(
        f"<tr><td>{_e(d.local.municipio)}</td><td>{'<br>'.join(_e(x.chave) for x in d.docs) or '—'}</td></tr>"
        for d in m.descargas)
    condutores = "; ".join(f"{c.nome} · CPF {c.cpf}" for c in m.condutores) or "—"
    return (
        f'<h2>MDF-e <span class="r-muted">série {_e(getattr(m, "serie", 1))} · número previsto {_e(m.numero)}'
        f'</span></h2>'
        + _kv([("Emitente", f"{emit.nome} · CNPJ/CPF {emit.documento}"),
               ("Emissão prevista", _data(m.emissao)), ("Percurso", f"{m.uf_ini} → {m.uf_fim}"),
               ("Municípios de carregamento", carreg)])
        + _sec("Veículo e condutor")
        + _kv([("Placa de tração", tr.placa), ("RENAVAM", tr.renavam), ("Tara (kg)", tr.tara),
               ("Capacidade (kg)", tr.cap_kg or None), ("UF", tr.uf), ("Condutores", condutores)])
        + _sec("Descarregamento e documentos")
        + '<table class="r-grid"><thead><tr><th>Município de descarga</th><th>Chaves de acesso</th></tr></thead>'
          f'<tbody>{descargas or "<tr><td>—</td><td>—</td></tr>"}</tbody></table>'
        + '<div class="r-totals">'
          f'<div><span>Peso da carga (kg)</span><span>{_qtd(m.peso_carga)}</span></div>'
          f'<div class="r-total-final"><span>Valor da carga</span><span>{_moeda(m.valor_carga)}</span></div></div>'
    )


_CORPOS = {"nfe": corpo_nfe, "cte": corpo_cte, "mdfe": corpo_mdfe}


# ----------------------------------------------------------------- página e PDF
def html_previa(env, documento: str, nota) -> str:
    """Página standalone da prévia, no layout da empresa ativa (com CSS inline para o PDF)."""
    lay = R.layout_efetivo(env, env.company_id)
    folha = ler_folha(None)
    aviso = f'<div class="previa-aviso">{_e(AVISO)}</div>'
    corpo = aviso + _CORPOS[documento](nota)
    titulo = f"Prévia {TITULOS[documento]}"
    css = (R._CSS_RELATORIO.read_text(encoding="utf-8") + "\n" + R.css_pagina(folha) + "\n" + _CSS_PREVIA
           + "\nbody{margin:0}.r-sheet{padding:0}")
    return (
        '<!doctype html><html lang="pt-BR"><head><meta charset="utf-8">'
        f"<title>{_e(titulo)}</title><style>{css}</style></head>"
        f'<body class="r-standalone">{R.artigo(lay, corpo, folha)}</body></html>')


def pdf_previa(env, documento: str, nota) -> bytes:
    from weasyprint import HTML

    return HTML(string=html_previa(env, documento, nota)).write_pdf()


def nome_pdf(documento: str, numero) -> str:
    return f"previa-{documento}-{numero}.pdf"


def responder(request, documento: str, rid, montar, volta: str):
    """Rota da prévia: PDF para abrir/imprimir. Dado faltando vira aviso na tela de origem (nada é gravado)."""
    from fastapi.responses import RedirectResponse, Response

    from mooduo.addons.mooduo_fiscal_br.emissor.nucleo.erros import ErroFiscal

    from .app import env_of, friendly_error, load_context, toast

    ctx = load_context(request)
    try:
        with env_of(ctx) as env:
            nota = montar(env, rid)
            pdf = pdf_previa(env, documento, nota)
    except (ErroFiscal, NotImplementedError, ValueError) as exc:
        toast(request, "error", f"Prévia não gerada: {getattr(exc, 'motivo', None) or exc}")
        return RedirectResponse(volta, status_code=303)
    except Exception as exc:  # noqa: BLE001 — a prévia nunca derruba a tela
        toast(request, "error", f"Prévia não gerada: {friendly_error(exc)}")
        return RedirectResponse(volta, status_code=303)
    return Response(pdf, media_type="application/pdf", headers={
        "Content-Disposition": f'inline; filename="{nome_pdf(documento, nota.numero)}"'})


# ----------------------------------------------------------------- montagem (só leitura)
def nota_da_fatura(env, movimento_id):
    """NF-e (ou a devolução) da fatura, com a série e o número que a emissão usaria."""
    from mooduo.addons.mooduo_fiscal_br import faturamento as FT

    serie = FT.serie_padrao(env, "nfe")
    numero, serie = FT.numero_da_origem(env, ("fin.movimento", str(movimento_id)), "nfe", serie)
    return FT.montar_nota_da_fatura(env, movimento_id, serie=serie, modelo=55, emissao=None, numero=numero)


def nota_da_ficha(env, conhecimento_id):
    from mooduo.addons.mooduo_frete import servico as FR

    return FR.montar_cte(env, conhecimento_id)


def nota_da_viagem(env, viagem_id):
    from mooduo.addons.mooduo_frete import servico as FR

    return FR.montar_mdfe(env, viagem_id)
