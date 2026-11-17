"""Consultas de CNPJ e CEP para preencher cadastros (só para quem está logado).

``GET /api/br/cnpj/{cnpj}`` e ``GET /api/br/cep/{cep}`` devolvem
``{"ok": true, "dados": {...}}`` com os nomes de campo do Mooduo, ou
``{"ok": false, "tipo": "invalido|nao_encontrado|offline", "mensagem": "..."}``
(422 / 404 / 503). Veja ``mooduo/integrations/README.md``.
"""

from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from ..integrations import br_lookup as B
from .app import load_context

router = APIRouter()


def _resposta(fn, valor: str) -> JSONResponse:
    try:
        return JSONResponse({"ok": True, "dados": fn(valor)})
    except B.ConsultaErro as e:
        return JSONResponse({"ok": False, "tipo": e.tipo, "mensagem": e.mensagem}, status_code=e.status)


@router.get("/api/br/cnpj/{cnpj:path}")
def api_cnpj(request: Request, cnpj: str):
    load_context(request)  # exige login (401 em JSON se não estiver)
    return _resposta(B.consultar_cnpj, cnpj)


@router.get("/api/br/cep/{cep:path}")
def api_cep(request: Request, cep: str):
    load_context(request)
    return _resposta(B.consultar_cep, cep)
