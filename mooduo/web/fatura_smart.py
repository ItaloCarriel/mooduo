"""Atalhos fiscais da ficha de fatura, com a mesma leitura protegida da ficha fiscal."""

from __future__ import annotations

from ..orm import AccessError, Filter


def botoes_fiscais_fatura(rec) -> list[dict]:
    """Conta vínculos por origem e vínculo explícito, sem renderizar conteúdo do XML."""
    from .app import installed_modules

    env = rec.env
    if not rec.company_id or "mooduo_fiscal_br" not in installed_modules(env.conn):
        return []
    from ..addons.mooduo_fiscal_br.models import SITUACOES

    origem = Filter.and_(Filter.eq("origem_modelo", "fin.movimento"), Filter.eq("origem_id", str(rec.id)))
    if rec.emitido_id:
        origem = Filter.or_(origem, Filter.eq("id", rec.emitido_id))
    try:
        documentos = env["fiscal.emitido"].search(Filter.and_(
            origem, Filter.eq("company_id", rec.company_id), Filter.in_("documento", ("nfe", "nfce"))))
    except AccessError:
        return []

    tipos = {"nfe": "NF-e", "nfce": "NFC-e"}
    situacoes = dict(SITUACOES)
    grupos = {"nfe": [], "nfce": [], "xml": []}
    for doc in documentos:
        base = f"/fiscal/{doc.id}"
        rotulo = tipos[doc.documento]
        if doc.numero:
            rotulo += f" · {doc.serie}/{doc.numero}" if doc.serie else f" · {doc.numero}"
        pendente = doc.documento == "nfce" and doc.situacao in {"assinada", "retorno_desconhecido", "contingencia"}
        grupos[doc.documento].append({
            "href": base, "label": rotulo, "status": situacoes.get(doc.situacao, doc.situacao),
            "acao": "Consultar cupom" if pendente else "",
        })
        if doc.situacao == "autorizada" and (doc.xml_autorizado or "").strip():
            grupos["xml"].append({"href": base + "/xml", "label": rotulo})
    return [{"key": chave, "label": rotulo, "links": grupos[chave], "download": chave == "xml"}
            for chave, rotulo in (*tipos.items(), ("xml", "Baixar XML")) if grupos[chave]]
