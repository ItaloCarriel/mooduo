"""Consulta na venda e cadastro rápido de quem paga à vista.

O cadastro completo continua nas telas de pessoa física e pessoa jurídica.
"""

from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from ..addons.mooduo_clientes.models import consulta_venda
from ..addons.mooduo_clientes.tabelas import UFS
from .app import env_of, friendly_error, load_context, only_digits, render, toast

router = APIRouter()


@router.get("/clientes/consulta", response_class=HTMLResponse)
def consulta(request: Request, q: str = ""):
    ctx = load_context(request)
    with env_of(ctx) as env:
        rows = consulta_venda(env, q)
    return render(request, "consulta_cliente.html", ctx, q=q.strip(), rows=rows)


@router.get("/clientes/a-vista", response_class=HTMLResponse)
def avista_form(request: Request):
    ctx = load_context(request)
    return render(request, "cliente_avista.html", ctx, error=None, submitted={}, ufs=UFS)


@router.post("/clientes/a-vista")
async def avista_criar(request: Request):
    ctx = load_context(request)
    form = await request.form()
    submitted = {k: (form.get(k) or "") for k in ("nome", "rg", "orgao_expedidor", "uf_documento", "cpf")}
    vals = {
        "nome": submitted["nome"].strip(),
        "rg": submitted["rg"].strip() or None,
        "orgao_expedidor": submitted["orgao_expedidor"].strip() or None,
        "uf_documento": submitted["uf_documento"].strip() or None,
        "cpf": only_digits(submitted["cpf"]),
        "tipo_pessoa": "fisica",
        "pagamento_avista": True,
        "eh_cliente": True,
    }
    try:
        with env_of(ctx) as env:
            rec = env["core.parceiro"].create(vals)
            rid, label = rec.id, rec.display_name
    except Exception as exc:  # noqa: BLE001
        return render(request, "cliente_avista.html", ctx, error=friendly_error(exc), submitted=submitted, ufs=UFS)
    toast(request, "success", f"Cliente {label} salvo para pagamento à vista.")
    return RedirectResponse(f"/clientes/{rid}", status_code=303)
