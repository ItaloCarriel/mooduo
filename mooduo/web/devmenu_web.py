"""Menu da baratinha para as janelas (modais): visões e filtros do modelo que a janela mostra.

A janela de busca mostra a lista e a busca do modelo; a de uma linha mostra o formulário do modelo da linha;
a de "Novo" abre o cadastro do modelo da tela (achado pelo endereço). Só responde no modo desenvolvedor.
"""

from __future__ import annotations

from urllib.parse import quote

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from .. import db
from .. import views as V
from ..orm import registry
from . import devtools
from .app import load_context

router = APIRouter()

TIPOS = {"form": "formulário", "list": "lista", "kanban": "kanban", "search": "busca"}


def _modelo_do_endereco(path: str) -> str:
    """Modelo cuja tela tem esse endereço (ex.: /financeiro/contas/novo → fin.conta)."""
    from .records import CONFIG

    base = (path or "").split("?")[0].rstrip("/")
    if base.endswith("/novo"):
        base = base[: -len("/novo")]
    for modelo, cfg in CONFIG.items():
        if cfg.get("base") == base and modelo in registry:
            return modelo
    return ""


def _cadeia(view, exts) -> list[tuple[str, str, int | None]]:
    if view is None:
        return []
    return [(view.xml_id, "Visão principal", None)] + [(e.xml_id, "Herdada", e.priority) for e in exts]


@router.get("/dev/menu")
def menu(request: Request, model: str = "", path: str = "", vtype: str = "form", voltar: str = ""):
    ctx = load_context(request)
    if not devtools.ligado(request, ctx):
        return JSONResponse({"itens": []}, status_code=403)
    if not model and path:
        model = _modelo_do_endereco(path)
    if model not in registry:
        return JSONResponse({"itens": [], "model": model})
    vtype = vtype if vtype in TIPOS else "form"
    volta = quote(voltar or "", safe="")
    itens: list[dict] = [{"cab": "Interface do usuário"},
                         {"rotulo": f"Modelo: {model}", "href": f"/configuracoes/tecnico/modelos/{model}"},
                         {"rotulo": "Campos", "href": f"/configuracoes/tecnico/campos?q={model}"}]
    with db.init_pool().connection() as conn:
        try:
            _raiz, view, exts = V.resolve(conn, model, vtype)
        except Exception:  # noqa: BLE001 — modelo sem visão desse tipo
            view, exts = None, []
        for xid, rot, prio in _cadeia(view, exts):
            itens.append({"rotulo": f"Editar {TIPOS[vtype]}: {rot.lower()}", "href": f"/studio/visoes/{xid}?voltar={volta}",
                          "sub": xid + (f" · prioridade {prio}" if prio else "")})
        if view is not None:
            itens.append({"rotulo": "Criar visão herdada",
                          "href": f"/studio/visoes/nova?model={model}&vtype={vtype}&inherit={view.xml_id}&voltar={volta}"})
        itens.append({"rotulo": "Todas as visões do modelo", "href": f"/studio/visoes?q={model}"})
        try:
            _r, sv, se = V.resolve(conn, model, "search")
        except Exception:  # noqa: BLE001
            sv, se = None, []
        busca = _cadeia(sv, se)
    for xid, rot, prio in busca:
        itens.append({"rotulo": f"Editar filtros: {rot.lower()}", "href": f"/studio/visoes/{xid}?voltar={volta}",
                      "sub": xid + (f" · prioridade {prio}" if prio else "")})
    if not busca:
        itens.append({"rotulo": "Criar filtros da busca", "href": f"/studio/visoes/nova?model={model}&vtype=search&voltar={volta}"})
    itens += [{"cab": "Automação"},
              {"rotulo": "Ações do servidor", "href": f"/studio/acoes?q={model}"},
              {"rotulo": "Regras de automação", "href": f"/studio/automacoes?q={model}"}]
    return JSONResponse({"model": model, "itens": itens})
