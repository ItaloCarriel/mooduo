"""Fiscal: documentos emitidos, eventos, tentativas de comunicação e a situação da habilitação de cada empresa.

Somente leitura: emitir/cancelar é feito pelos fluxos de venda (e pela API do emissor), que passam pelas travas
de ``mooduo_fiscal_br.servico`` (empresa habilitada + certificado válido). Aqui se vê tudo o que aconteceu.
"""

from __future__ import annotations

from fastapi import APIRouter, Query, Request
from fastapi.responses import HTMLResponse

from ..addons.mooduo_fiscal_br.models import DOCUMENTOS, HABILITACOES, SITUACOES
from ..orm import Filter
from .app import env_of, load_context, render

router = APIRouter()

ABAS = {
    "documentos": "Documentos emitidos",
    "eventos": "Eventos",
    "tentativas": "Tentativas e rejeições",
    "habilitacao": "Habilitação das empresas",
}
PAGINA = 100
ROTULO_DOC = dict(DOCUMENTOS)
ROTULO_SIT = dict(SITUACOES)


@router.get("/fiscal", response_class=HTMLResponse)
def fiscal(request: Request, aba: str = "documentos", situacao: str = "", doc: str = "", q: str = "",
           offset: int = 0, f: list[str] = Query(default=[])):
    ctx = load_context(request)
    aba = aba if aba in ABAS else "documentos"
    q = q.strip()
    linhas, total, habil = [], 0, []
    with env_of(ctx) as env:
        if aba == "habilitacao":
            ids = [c["id"] for c in ctx["companies"]]
            colunas = ", ".join(c for _d, c, _r in HABILITACOES)
            rows = env.conn.execute(
                f"SELECT id, razao_social, cnpj, cert_titular, cert_validade, {colunas} FROM core_company "
                "WHERE id = ANY(%s) ORDER BY razao_social", (ids,)).fetchall()
            for r in rows:
                habil.append({"nome": r[1], "cnpj": r[2], "cert": r[3], "validade": r[4],
                              "docs": {d: bool(r[5 + i]) for i, (d, _c, _r) in enumerate(HABILITACOES)}})
        else:
            modelo = {"documentos": "fiscal.emitido", "eventos": "fiscal.evento", "tentativas": "fiscal.tentativa"}[aba]
            nos = []
            if doc in ROTULO_DOC:
                nos.append(Filter.eq("documento", doc))
            if aba == "documentos" and situacao in ROTULO_SIT:
                nos.append(Filter.eq("situacao", situacao))
            if q:
                nos.append(Filter.ilike("chave", q))
            dom = Filter.and_(*nos) if nos else Filter.TRUE
            linhas = [dict(r._records[0]) if hasattr(r, "_records") else r for r in env[modelo].search(dom, limit=PAGINA, offset=offset)]
            total = env[modelo].search_count(dom)
    return render(request, "fiscal.html", ctx, aba=aba, abas=ABAS, linhas=linhas, total=total, habil=habil,
                  habilitacoes=HABILITACOES, situacoes=SITUACOES, documentos=DOCUMENTOS, rotulo_doc=ROTULO_DOC,
                  rotulo_sit=ROTULO_SIT, situacao=situacao, doc=doc, q=q, offset=offset, pagina=PAGINA)
