"""Área administrativa do WhatsApp oficial. Somente leitura, sempre na empresa ativa."""

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse

from ..addons.mooduo_whatsapp import credenciais as CR
from ..addons.mooduo_whatsapp import envio_wa as WA
from ..addons.mooduo_whatsapp.models import STATUS_META

router = APIRouter()
BASE = "/whatsapp"

_ENTREGA = {
    "sent": ("Enviada", "info"), "delivered": ("Entregue", "ok"), "read": ("Lida", "ok"), "failed": ("Falhou", "err"),
}
_ESTADO = {"pendente": ("Pendente", "wait"), "enviando": ("Enviando", "info"), "enviada": ("Enviada", "info"),
           "falhou": ("Falhou", "err"), "cancelada": ("Cancelada", "muted")}


def _mensagens(env):
    # Não selecionar corpo, cabeçalhos, credenciais nem payload bruto.
    saidas = env.conn.execute(
        """SELECT id, criada_em, right(regexp_replace(coalesce(destino, ''), '[^0-9]', '', 'g'), 4),
                  estado, entrega_estado FROM svc_notificacao
           WHERE company_id = %s AND canal = 'whatsapp' ORDER BY criada_em DESC NULLS LAST, id DESC LIMIT 100""",
        (env.company_id,)).fetchall()
    entradas = env.conn.execute(
        """SELECT id, recebido_em, right(regexp_replace(coalesce(bruto #>> '{item,from}', ''), '[^0-9]', '', 'g'), 4)
           FROM wa_evento_entrada WHERE company_id = %s AND tipo = 'mensagem'
           ORDER BY recebido_em DESC, id DESC LIMIT 100""", (env.company_id,)).fetchall()
    linhas = [{"quando": hora, "extremo": final, "direcao": "Saída", "estado": _ENTREGA.get(entrega)
               or _ESTADO.get(estado, ("Registrada", "muted"))}
              for _id, hora, final, estado, entrega in saidas]
    linhas.extend({"quando": hora, "extremo": final, "direcao": "Recebida", "estado": ("Recebida", "ok")}
                  for _id, hora, final in entradas)
    return sorted(linhas, key=lambda x: (x["quando"] is not None, x["quando"]), reverse=True)[:100]


def _modelos(env):
    modelos = env.conn.execute(
        """SELECT nome_meta, tipo, idioma, status_meta, ativo FROM wa_modelo
           WHERE company_id = %s ORDER BY nome_meta, idioma, id LIMIT 100""", (env.company_id,)).fetchall()
    rotulos = dict(STATUS_META)
    return [{"nome": nome, "uso": tipo, "idioma": idioma, "ativo": ativo,
             "status": rotulos.get(status, "Desconhecido"), "aprovado": status == "APPROVED"}
            for nome, tipo, idioma, status, ativo in modelos]


def _conta(env):
    return {"numero": WA._cfg(env, "wa_phone_number_id"), "conta": WA._cfg(env, "wa_waba_id"),
            "token_configurado": CR.token_definido(env)}


def _pagina(request: Request, aba: str):
    from .app import env_of, load_context, render

    ctx = load_context(request)
    if not ctx["user"]["is_admin"]:
        raise HTTPException(403, "Somente administradores.")
    with env_of(ctx) as env:
        if not env.company_id or not WA.modulo_instalado(env.conn):
            raise HTTPException(404)
        dados = {"mensagens": _mensagens, "modelos": _modelos, "conta": _conta}[aba](env)
    resposta = render(request, "whatsapp_app.html", ctx, aba=aba, dados=dados)
    resposta.headers["Cache-Control"] = "no-store"
    return resposta


@router.get(BASE, response_class=HTMLResponse)
@router.get(BASE + "/mensagens", response_class=HTMLResponse)
def mensagens(request: Request):
    return _pagina(request, "mensagens")


@router.get(BASE + "/modelos", response_class=HTMLResponse)
def modelos(request: Request):
    return _pagina(request, "modelos")


@router.get(BASE + "/contas", response_class=HTMLResponse)
def conta(request: Request):
    return _pagina(request, "conta")
