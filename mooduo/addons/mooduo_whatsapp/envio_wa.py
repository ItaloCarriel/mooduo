"""Envio de uma ``svc.notificacao`` de WhatsApp, chamado pelo módulo de Serviços.

Canal escolhido pela empresa em Configurações › WhatsApp (``servicos.wa_provedor``):
* ``meta`` (padrão): Cloud API oficial, com janela de 24 h e modelo aprovado fora dela;
* ``evolution``: Evolution API no número atual da empresa (dispositivo vinculado): texto livre
  sempre, sem modelo nem janela.

Escolha entre texto livre e modelo:
* janela de 24 h aberta (o cliente mandou mensagem há menos de 24 h, registrado pelo webhook em ``wa_janela``) → texto;
* janela fechada ou desconhecida → modelo aprovado mapeado para o tipo de aviso (``wa_modelo``);
* janela fechada e sem modelo aprovado → não chama a Meta; a mensagem fica pendente com o erro
  "Sem modelo aprovado — envie pelo link do WhatsApp".

Tipo de aviso: ``svc_notificacao.wa_tipo`` se preenchido; senão o código da situação da OS; senão ``lembrete`` /
``confirmacao`` (mensagem de agendamento, pelo assunto); senão ``aprovacao`` (tem link de aprovação); senão ``padrao``.
Um modelo com tipo ``*`` vale para qualquer aviso sem modelo próprio.
"""

from __future__ import annotations

import datetime as dt
import logging

from mooduo import clock

from . import cloud_api as CA

log = logging.getLogger("mooduo.whatsapp.envio")
JANELA = dt.timedelta(hours=24)
SEM_MODELO = "Sem modelo aprovado — envie pelo link do WhatsApp."


def modulo_instalado(conn) -> bool:
    row = conn.execute("SELECT 1 FROM mooduo_module_state WHERE name = 'mooduo_whatsapp' AND state = 'installed'"
                       ).fetchone()
    return bool(row)


def _cfg(env, chave: str, padrao=None):
    from ..mooduo_settings.models import get_value

    try:
        v = get_value(env, "servicos." + chave)
    except Exception:  # noqa: BLE001
        return padrao
    return padrao if v in (None, "") else v


def telefone_proprio(env) -> str:
    """Vínculo operacional da empresa ativa; IDs de recebimento nunca são herdados."""
    if not env.company_id:
        return ""
    row = env.conn.execute(
        """SELECT value #>> '{}' FROM settings_value WHERE company_id=%s
           AND key='servicos.wa_phone_number_id' AND deleted_at IS NULL""", (env.company_id,),
    ).fetchone()
    return (row[0] or "").strip() if row else ""


def _token(env) -> str | None:
    """Token de acesso: da tabela própria wa_credencial (cifrado); settings só se a migração 0002 ainda não rodou."""
    from . import credenciais as CR

    if CR.disponivel(env.conn):
        return CR.token(env)
    return _cfg(env, "wa_token")


def provedor(env) -> str:
    """Canal escolhido pela empresa: ``meta`` (padrão) ou ``evolution``."""
    return "evolution" if str(_cfg(env, "wa_provedor", "meta") or "meta").strip().lower() == "evolution" else "meta"


def _chave_evolution(env) -> str | None:
    from . import credenciais as CR

    if CR.disponivel(env.conn):
        return CR.evolution_chave(env)
    return _cfg(env, "wa_chave")


def configurado(env) -> bool:
    """A empresa ligou o WhatsApp automático e preencheu o canal escolhido?"""
    from . import credenciais as CR

    if not _cfg(env, "envio_whatsapp", False):
        return False
    if provedor(env) == "evolution":
        return bool(_cfg(env, "wa_url") and _cfg(env, "wa_instancia") and _chave_evolution(env))
    tem_token = CR.token_definido(env) if CR.disponivel(env.conn) else bool(_cfg(env, "wa_token"))
    return bool(_cfg(env, "wa_phone_number_id") and tem_token)


# ------------------------------------------------------------------ tipo de aviso e modelo
def tipo_do_aviso(env, n) -> str:
    row = env.conn.execute("SELECT wa_tipo FROM svc_notificacao WHERE id = %s", (n.id,)).fetchone()
    if row and row[0]:
        return row[0]
    if n.situacao_id:
        sit = env["svc.situacao"].browse([n.situacao_id])
        if sit and sit.codigo:
            return sit.codigo
    if n.agendamento_id:
        return "lembrete" if (n.assunto or "").lower().startswith("lembrete") else "confirmacao"
    if n.link:
        return "aprovacao"
    return "padrao"


def modelo_para(env, tipo: str) -> dict | None:
    """Modelo ativo da empresa para o tipo (ou o ``*``). Devolve dict ou None."""
    rows = env.conn.execute(
        "SELECT tipo, nome_meta, idioma, parametros, status_meta FROM wa_modelo"
        " WHERE company_id = %s AND ativo AND tipo IN (%s, '*') ORDER BY (tipo = '*')",
        (env.company_id, tipo)).fetchall()
    if not rows:
        return None
    t, nome, idioma, parametros, status = rows[0]
    return {"tipo": t, "nome_meta": nome, "idioma": idioma, "parametros": parametros or ["texto"],
            "status_meta": status}


def janela_aberta(env, numero: str) -> bool:
    row = env.conn.execute("SELECT ultima_entrada_em FROM wa_janela WHERE company_id = %s AND numero = %s",
                           (env.company_id, numero)).fetchone()
    return bool(row and row[0] and clock.now() - row[0] < JANELA)


def _parametros(modelo: dict, texto: str, link: str) -> list[str]:
    valores = {"texto": texto, "link": link}
    saida = []
    for p in modelo.get("parametros") or ["texto"]:
        saida.append(valores.get(str(p), str(p)))
    # A Meta não aceita variável vazia nem com quebra de linha/tabulação no corpo do modelo.
    return [" ".join((v or "-").split()) or "-" for v in saida]


def enviar_notificacao(env, n, texto: str, *, abrir=None) -> dict:
    """Envia a mensagem ``n``. Devolve ``{"id", "simulado", "modo": "texto"|"modelo"}``. Levanta ``WhatsAppErro``."""
    numero = CA.normalizar_numero(n.destino or "")
    if provedor(env) == "evolution":
        from . import evolution_api as EA

        texto_final = texto
        if n.link:
            from ..mooduo_service import envio as EV

            base = EV.base_publica(env)
            if base:
                texto_final = f"{texto}\n{base.rstrip('/')}{n.link}"
        kw = {"abrir": abrir} if abrir is not None else {}
        res = EA.enviar_texto(str(_cfg(env, "wa_url") or ""), str(_chave_evolution(env) or ""),
                              str(_cfg(env, "wa_instancia") or ""), numero, texto_final, **kw)
        env.conn.execute(
            "UPDATE svc_notificacao SET wa_mensagem_id = %s, entrega_estado = NULL, entrega_em = NULL,"
            " entrega_erro = NULL WHERE id = %s", (res["id"], n.id))
        log.info("whatsapp evolution %s enviado: notificacao=%s id=%s",
                 "simulado" if res["simulado"] else "real", n.id, res["id"])
        return {**res, "modo": "evolution"}
    link = ""
    if n.link:
        from ..mooduo_service import envio as EV

        base = EV.base_publica(env)
        link = base.rstrip("/") + n.link if base else ""
    if janela_aberta(env, numero):
        corpo, modo = CA.montar_texto(numero, texto), "texto"
    else:
        tipo = tipo_do_aviso(env, n)
        modelo = modelo_para(env, tipo)
        if not modelo or modelo["status_meta"] != "APPROVED":
            raise CA.WhatsAppErro(SEM_MODELO, conta_tentativa=False)
        corpo = CA.montar_modelo(numero, modelo["nome_meta"], modelo["idioma"], _parametros(modelo, texto, link))
        modo = "modelo"
    if n.link and "{link}" in (n.texto or "") and not link:
        raise CA.WhatsAppErro("Informe o endereço público do sistema em Configurações › Serviços para enviar o link.",
                              conta_tentativa=True)
    kw = {"abrir": abrir} if abrir is not None else {}
    res = CA.chamar(str(_cfg(env, "wa_phone_number_id") or ""), str(_token(env) or ""), corpo,
                    versao=_cfg(env, "wa_api_versao"), **kw)
    env.conn.execute(
        "UPDATE svc_notificacao SET wa_mensagem_id = %s, entrega_estado = NULL, entrega_em = NULL, entrega_erro = NULL"
        " WHERE id = %s", (res["id"], n.id))
    log.info("whatsapp %s enviado: notificacao=%s modo=%s id=%s", "simulado" if res["simulado"] else "real",
             n.id, modo, res["id"])
    return {**res, "modo": modo}
