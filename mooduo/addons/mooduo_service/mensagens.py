"""Mensagens ao cliente: nascem de uma situação marcada para avisar e do pedido de aprovação.

Não há envio automático: cada mensagem fica pronta (texto, destino e link do WhatsApp ou do e-mail) e a pessoa do
balcão envia com um clique e marca como enviada.
"""

from __future__ import annotations

import re
from urllib.parse import quote

from mooduo import clock
from mooduo.orm import Filter

from .servico import OsErro, ramo, termos_do_ramo

PADRAO_SITUACAO = "Olá {cliente}, a sua OS {os} agora está: {situacao}."
PADRAO_APROVACAO = "Olá {cliente}, segue o orçamento da OS {os}. Para ver e aprovar: {link}"

# mensagens prontas das situações dos presets (código da situação -> texto)
MENSAGENS_PRESET = {
    "oficina_pronta": "Olá {cliente}, o seu veículo (OS {os}) está pronto para retirada. {empresa}",
    "assistencia_pronta": "Olá {cliente}, o seu aparelho (OS {os}) está pronto para retirada. {empresa}",
    "petshop_pronto": "Olá {cliente}, o {ativo} já está pronto para buscar! {empresa}",
    "petshop_chegou": "Olá {cliente}, recebemos o {ativo}. Avisaremos quando ficar pronto. {empresa}",
}


class _Seguro(dict):
    def __missing__(self, chave):
        return ""


def preencher(texto: str, dados: dict) -> str:
    """Troca {cliente}, {os}, {situacao}… pelos dados; chave desconhecida some em vez de quebrar."""
    try:
        return (texto or "").format_map(_Seguro(dados))
    except (ValueError, IndexError, KeyError):
        return texto or ""


def _dados(env, ordem, situacao=None) -> dict:
    empresa = env["core.company"].browse([ordem.company_id])
    sit = situacao or (env["svc.situacao"].browse([ordem.situacao_id]) if ordem.situacao_id else None)
    prev = ordem.previsao_entrega
    return {"cliente": (ordem.cliente_nome or "cliente").split()[0].title() if ordem.cliente_nome else "cliente",
            "os": ordem.nome or "", "situacao": sit.nome if sit else "",
            "empresa": (empresa.nome_fantasia or empresa.razao_social) if empresa else "",
            "previsao": f"{prev:%d/%m/%Y}" if prev else "", "ativo": ordem.equipamento or "atendimento",
            "link": "{link}"}                                      # o endereço completo entra na hora de mostrar


def _contato(env, ordem) -> tuple[str, str]:
    """(canal, destino): WhatsApp se o cliente tem telefone, senão e-mail."""
    pessoa = env["core.parceiro"].browse([ordem.parceiro_id]) if ordem.parceiro_id else None
    tel = re.sub(r"\D", "", (getattr(pessoa, "telefone", "") or "")) if pessoa else ""
    email = (getattr(pessoa, "email", "") or "").strip() if pessoa else ""
    if tel:
        return "whatsapp", tel
    if email:
        return "email", email
    return "whatsapp", ""


def _usuario(env):
    try:
        if env.user_id:
            linha = env.conn.execute("SELECT nome FROM core_user WHERE id = %s", (env.user_id,)).fetchone()
            return linha[0] if linha else None
    except Exception:  # noqa: BLE001
        return None
    return None


def criar_notificacao(env, ordem, texto: str, *, assunto: str = "", link: str | None = None, situacao_id=None,
                      canal: str | None = None):
    ordem = env["svc.ordem"].browse([ordem.id])
    if not ordem:
        raise OsErro("OS não encontrada nesta empresa.")
    canal_padrao, destino = _contato(env, ordem)
    canal = canal or canal_padrao
    texto = termos_do_ramo(texto, ramo(env))
    assunto = termos_do_ramo(assunto or f"OS {ordem.nome}", ramo(env))
    if canal == "email" and "@" not in destino:
        pessoa = env["core.parceiro"].browse([ordem.parceiro_id]) if ordem.parceiro_id else None
        destino = (getattr(pessoa, "email", "") or "").strip() if pessoa else ""
    return env["svc.notificacao"].create({
        "ordem_id": ordem.id, "situacao_id": situacao_id, "canal": canal, "destino": destino or None,
        "assunto": assunto, "texto": texto, "link": link, "estado": "pendente",
        "criada_em": clock.now(), "usuario": _usuario(env)})


def avisar_situacao(env, ordem, situacao) -> None:
    """A OS entrou numa situação marcada para avisar o cliente: deixa a mensagem pronta."""
    if not situacao or not situacao.notifica_cliente:
        return
    texto = preencher(situacao.mensagem or PADRAO_SITUACAO, _dados(env, ordem, situacao))
    criar_notificacao(env, ordem, texto, assunto=f"OS {ordem.nome}: {situacao.nome}", situacao_id=situacao.id)


def avisar_aprovacao(env, ordem, aprovacao) -> None:
    link = f"/aprovar/{aprovacao.company_id}/{aprovacao.token}"
    texto = preencher(PADRAO_APROVACAO, _dados(env, ordem))
    criar_notificacao(env, ordem, texto, assunto=f"Orçamento da OS {ordem.nome}", link=link)


def texto_final(notificacao, base: str) -> str:
    """O texto com o endereço completo do link (a base vem da requisição)."""
    link = (base.rstrip("/") + notificacao.link) if notificacao.link else ""
    return (notificacao.texto or "").replace("{link}", link)


def url_de_envio(notificacao, base: str) -> str | None:
    """Link que abre o WhatsApp ou o programa de e-mail já com o texto."""
    texto = texto_final(notificacao, base)
    destino = notificacao.destino or ""
    if notificacao.canal == "whatsapp":
        digitos = re.sub(r"\D", "", destino)
        if not digitos:
            return None
        if len(digitos) in (10, 11):
            digitos = "55" + digitos
        return f"https://wa.me/{digitos}?text={quote(texto)}"
    if "@" not in destino:
        return None
    return f"mailto:{quote(destino)}?subject={quote(notificacao.assunto or '')}&body={quote(texto)}"


def marcar(env, notificacao, estado: str):
    if estado not in ("enviada", "descartada", "pendente"):
        raise OsErro("Estado inválido.")
    vals = {"estado": estado, "enviada_em": clock.now() if estado == "enviada" else None}
    notificacao.write(vals)
    return env["svc.notificacao"].browse([notificacao.id])


def pendentes(env, ordem_id) -> int:
    return env["svc.notificacao"].search_count(
        Filter.and_(Filter.eq("ordem_id", ordem_id), Filter.eq("estado", "pendente")))
