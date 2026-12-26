"""Acessos de cada usuário: uma escolha por aplicativo (Nenhum, Usuário ou Administrador) e os papéis extras, como no Odoo."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from .records import CONFIG

router = APIRouter()
NIVEIS = ("Usuário", "Administrador")


def _web():
    from .app import env_of, friendly_error, load_context, render, toast

    return env_of, friendly_error, load_context, render, toast


def botoes_usuario(rec) -> list[dict]:
    if not rec or not rec.id:
        return []
    return [{"url": f"/configuracoes/usuarios/{rec.id}/acessos", "label": "Acessos por aplicativo", "method": "get", "primary": True}]


CONFIG["core.user"]["flow_buttons"] = botoes_usuario


def _apps(conn) -> list[dict]:
    """Aplicativos com grupos: o nível (Usuário/Administrador) e os papéis extras de cada um."""
    from .app import apps_for, installed_modules

    # apps_for também retorna cartões não instalados (ready=False).
    # Não retirar do usuário o grupo de um módulo que deixou de estar disponível:
    # as ligações fora desta lista serão preservadas no POST.
    nomes = {a["key"]: a["name"] for a in apps_for(installed_modules(conn), conn) if a.get("ready")}
    por: dict[str, dict] = {}
    for gid, nome, cat, nivel in conn.execute(
            "SELECT id, nome, categoria, nivel FROM acesso_grupo WHERE ativo ORDER BY categoria, nivel, nome").fetchall():
        if cat not in nomes:
            continue
        d = por.setdefault(cat, {"chave": cat, "nome": nomes[cat], "niveis": [], "papeis": []})
        (d["niveis"] if nome in NIVEIS else d["papeis"]).append({"id": gid, "nome": nome})
    return sorted(por.values(), key=lambda d: d["nome"].lower())


@router.get("/configuracoes/usuarios/{uid}/acessos", response_class=HTMLResponse)
def acessos_pagina(request: Request, uid: uuid.UUID):
    env_of, _fe, load_context, render, toast = _web()
    ctx = load_context(request)
    if not ctx["user"]["is_admin"]:
        toast(request, "error", "Só administradores mudam os acessos.")
        return RedirectResponse("/configuracoes/usuarios", status_code=303)
    with env_of(ctx) as env:
        usuario = env["core.user"].browse([uid])
        if not usuario:
            return RedirectResponse("/configuracoes/usuarios", status_code=303)
        meus = {r[0] for r in env.conn.execute("SELECT grupo_id FROM acesso_usuario_grupo WHERE user_id = %s", (uid,))}
        apps = _apps(env.conn)
        for a in apps:
            marcado = [n["id"] for n in a["niveis"] if n["id"] in meus]
            a["nivel_atual"] = marcado[-1] if marcado else None          # o maior nível marcado
        info = {"id": usuario.id, "nome": usuario.nome, "login": usuario.login, "is_admin": bool(usuario.is_admin)}
    return render(request, "conta_acessos.html", ctx, usuario=info, blocos=apps, meus=meus)


@router.post("/configuracoes/usuarios/{uid}/acessos")
async def acessos_salvar(request: Request, uid: uuid.UUID):
    env_of, friendly_error, load_context, _render, toast = _web()
    ctx = load_context(request)
    if not ctx["user"]["is_admin"]:
        toast(request, "error", "Só administradores mudam os acessos.")
        return RedirectResponse("/configuracoes/usuarios", status_code=303)
    form = await request.form()
    try:
        with env_of(ctx) as env:
            usuario = env["core.user"].browse([uid])
            if not usuario:
                raise ValueError("Usuário não encontrado.")
            apps = _apps(env.conn)
            # Um formulário antigo pode não conter um aplicativo instalado depois
            # da abertura da tela. Só alterar as categorias efetivamente enviadas.
            # Cada categoria exibida sempre envia o rádio "Nenhum" se vazio.
            enviados = [a for a in apps if "nivel-" + a["chave"] in form]
            nos_apps = {n["id"] for a in enviados for n in a["niveis"] + a["papeis"]}
            escolhidos = set()
            for a in enviados:
                nivel = str(form.get("nivel-" + a["chave"]) or "")
                if nivel:
                    ids = [n["id"] for n in a["niveis"]]
                    alvo = uuid.UUID(nivel)
                    if alvo not in ids:
                        raise ValueError("Nível desconhecido.")
                    escolhidos.add(alvo)                                 # o Administrador inclui o Usuário pela herança
                for v in form.getlist("papel-" + a["chave"]):
                    pid = uuid.UUID(v)
                    if pid in [n["id"] for n in a["papeis"]]:
                        escolhidos.add(pid)
            fora = {r[0] for r in env.conn.execute("SELECT grupo_id FROM acesso_usuario_grupo WHERE user_id = %s", (uid,))} - nos_apps
            usuario.write({"grupo_ids": list(escolhidos | fora)})        # grupos de outros lugares (criados à mão) ficam como estão
        toast(request, "success", "Acessos salvos.")
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", str(exc) if isinstance(exc, ValueError) else friendly_error(exc))
    return RedirectResponse(f"/configuracoes/usuarios/{uid}/acessos", status_code=303)
