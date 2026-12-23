"""Regras do CRM que não cabem num campo: registrar o lead com o consentimento (site e teste grátis) e anonimizar a
pedido do titular.

O formulário do site (próxima etapa) chama ``registrar_lead`` depois do honeypot e do limite de envios; o lead e o
consentimento entram juntos, antes de qualquer e-mail, para que uma falha de envio não perca o contato.
"""

from __future__ import annotations

from mooduo import clock

from .models import _REGISTRANDO_ACEITE, CrmErro

FINALIDADE_CONTATO = "Falar com a pessoa sobre a Mooduo (contato comercial)"


def registrar_lead(env, dados: dict, *, versao_texto: str, finalidade: str = FINALIDADE_CONTATO,
                   ip: str | None = None, navegador: str | None = None, origem: str = "site"):
    """Grava o lead e o consentimento juntos. Nome, e-mail e WhatsApp são obrigatórios; sem o aceite, nada é gravado.

    ``versao_texto``: a versão vigente do texto aceito (ex.: a da Política de privacidade publicada)."""
    if origem not in ("site", "teste"):
        raise CrmErro("Lead com consentimento vem do site ou do teste grátis.")
    faltam = [rotulo for campo, rotulo in (("nome", "nome"), ("email", "e-mail"), ("telefone", "WhatsApp"))
              if not str(dados.get(campo) or "").strip()]
    if faltam:
        raise CrmErro("Preencha " + ", ".join(faltam) + ".")
    if not (versao_texto or "").strip() or not (finalidade or "").strip():
        raise CrmErro("Sem o aceite registrado (finalidade e versão do texto), o contato não é gravado.")
    campos = ("nome", "email", "telefone", "empresa", "ramo", "mensagem", "plano_interesse")
    with env.conn.transaction():                       # lead sem consentimento nunca fica gravado
        lead = env["crm.lead"].create({**{c: dados.get(c) for c in campos if c in dados}, "origem": origem})
        token = _REGISTRANDO_ACEITE.set(True)
        try:
            env["crm.lead_consentimento"].create({"lead_id": lead.id, "finalidade": finalidade.strip(),
                                                  "versao_texto": versao_texto.strip(), "aceito_em": clock.now(),
                                                  "ip": ip, "navegador": navegador})
        finally:
            _REGISTRANDO_ACEITE.reset(token)
    return lead


def anonimizar(env, lead) -> None:
    """Pedido de exclusão do titular: apaga nome, e-mail, telefone, empresa e mensagem (a empresa pode ser o nome da
    pessoa, como num MEI). A linha, a etapa, a origem, as datas e
    o registro do consentimento ficam (prova do aceite e números do funil); não há como desfazer."""
    env.acesso.exigir("crm.lead", "write")
    linha = env.conn.execute("SELECT anonimizado_em FROM crm_lead WHERE id = %s FOR UPDATE", (lead.id,)).fetchone()
    if linha is None:
        raise CrmErro("Lead não encontrado nesta empresa.")
    if linha[0] is not None:
        raise CrmErro("Este lead já foi anonimizado.")
    env.conn.execute("""UPDATE crm_lead SET nome = NULL, email = NULL, telefone = NULL, empresa = NULL, mensagem = NULL,
                               anonimizado_em = %s
                         WHERE id = %s AND anonimizado_em IS NULL""", (clock.now(), lead.id))
