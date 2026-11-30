"""Formulário de contato do site: vira registro de contato e cliente (core.parceiro), sem duplicar, e dispara as respostas.

* Cliente: procura pelo CPF/CNPJ (se informado), depois pelo telefone e pelo e-mail, dentro das empresas que a
  visita enxerga. Achou: completa só o que estiver vazio. Não achou: cria. Nunca troca dado que já existe.
* Resposta ao visitante e aviso à empresa saem pelo mesmo envio do Serviços (WhatsApp ou e-mail), só se o canal
  estiver ligado. Falha de envio não derruba o formulário: fica registrada no contato.
"""

from __future__ import annotations

import re

from mooduo import clock
from mooduo.orm import Filter

from ..mooduo_service import envio as EV
from . import blocos as B

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def so_digitos(valor) -> str:
    return re.sub(r"\D", "", str(valor or ""))


def cpf_valido(cpf: str) -> bool:
    if len(cpf) != 11 or cpf == cpf[0] * 11:
        return False
    for tamanho in (9, 10):
        soma = sum(int(d) * (tamanho + 1 - i) for i, d in enumerate(cpf[:tamanho]))
        dv = (soma * 10) % 11 % 10
        if dv != int(cpf[tamanho]):
            return False
    return True


def cnpj_ok(cnpj: str) -> bool:
    from ...integrations.br_lookup import cnpj_valido

    return cnpj_valido(cnpj)


def numero_whatsapp(fone: str) -> str:
    """Número no formato do WhatsApp: com DDI 55 quando vem só com DDD."""
    return "55" + fone if len(fone) in (10, 11) else fone


def _telefone_valido(fone: str) -> bool:
    return 10 <= len(fone) <= 13


def _achar_parceiro(env, doc: str, fone: str, email: str):
    conn = env.conn
    if doc:
        row = conn.execute("SELECT id FROM core_parceiro WHERE deleted_at IS NULL AND cpf_cnpj = %s "
                           "ORDER BY (company_id = %s) DESC NULLS LAST LIMIT 1", (doc, env.company_id)).fetchone()
        if row:
            return env["core.parceiro"].browse([row[0]])
    if fone:
        # Telefone igual com CPF/CNPJ diferente é outra pessoa (família, empresa): não funde.
        variantes = [fone] + ([fone[2:]] if fone.startswith("55") and len(fone) > 11 else [])
        row = conn.execute("SELECT id FROM core_parceiro WHERE deleted_at IS NULL AND "
                           "regexp_replace(coalesce(telefone, ''), '\\D', '', 'g') = ANY(%s) "
                           "AND (%s::text IS NULL OR cpf_cnpj IS NULL OR cpf_cnpj = %s) "
                           "ORDER BY (company_id = %s) DESC NULLS LAST LIMIT 1",
                           (variantes, doc or None, doc, env.company_id)).fetchone()
        if row:
            return env["core.parceiro"].browse([row[0]])
    if email:
        row = conn.execute("SELECT id FROM core_parceiro WHERE deleted_at IS NULL AND lower(email) = %s "
                           "ORDER BY (company_id = %s) DESC NULLS LAST LIMIT 1", (email, env.company_id)).fetchone()
        if row:
            return env["core.parceiro"].browse([row[0]])
    return None


def _completar(parceiro, nome: str, doc: str, fone: str, email: str) -> None:
    """Só preenche o que está vazio no cadastro que já existe."""
    atual = parceiro._records[0]
    falta = {}
    if not atual.get("cpf_cnpj") and doc:
        falta["cpf_cnpj"] = doc
    if not atual.get("telefone") and fone:
        falta["telefone"] = fone
    if not atual.get("email") and email:
        falta["email"] = email
    if not (atual.get("nome") or "").strip():
        falta["nome"] = nome
    if falta:
        parceiro.write(falta)


def registrar_contato(env, site, *, nome, contato, mensagem, documento="", aceite=False, origem=""):
    """Valida, acha ou cria o cliente e grava o contato. Devolve (contato, parceiro)."""
    nome = B.limpar_texto(nome, "Nome", 120, obrigatorio=True)
    mensagem = B.limpar_texto(mensagem, "Mensagem", 2000, multilinha=True, obrigatorio=True)
    contato = str(contato or "").strip()
    email, fone = "", ""
    if "@" in contato:
        if not EMAIL_RE.match(contato) or len(contato) > 120:
            raise ValueError("Informe um e-mail válido.")
        email = contato.lower()
    else:
        fone = so_digitos(contato)
        if not _telefone_valido(fone):
            raise ValueError("Informe um telefone com DDD ou um e-mail.")
    doc = so_digitos(documento)
    if doc and not (cpf_valido(doc) or cnpj_ok(doc)):
        raise ValueError("CPF ou CNPJ inválido.")
    if not aceite:
        raise ValueError("Para enviar, confirme que concorda com o uso dos seus dados para este contato.")
    agora = clock.now()
    parceiro = _achar_parceiro(env, doc, fone, email)
    if parceiro is None:
        parceiro = env["core.parceiro"].create({"nome": nome, "cpf_cnpj": doc or None, "email": email or None,
                                                "telefone": fone or None,
                                                "consentimento_lgpd": {"aceite": True, "em": agora.isoformat(),
                                                                       "origem": "site"}})
    else:
        _completar(parceiro, nome, doc, fone, email)
    reg = env["site.contato"].create({"site_id": site.id, "parceiro_id": parceiro.id, "nome": nome,
                                      "contato": email or fone, "documento": doc or None, "mensagem": mensagem,
                                      "origem": (origem or "")[:120], "aceite_em": agora, "criado_em": agora})
    return reg, parceiro


def _primeiro_nome(nome: str) -> str:
    return (nome or "").split(" ")[0] or "cliente"


def _canal_do_visitante(contato: str) -> tuple[str, str]:
    if "@" in contato:
        return "email", contato
    return "whatsapp", numero_whatsapp(so_digitos(contato))


def confirmar_visitante(env, site, reg, empresa: str) -> None:
    """Resposta automática ao visitante, pelo canal que ele deixou. Grava o resultado no contato."""
    canal, destino = _canal_do_visitante(reg.contato)
    ligados = EV.canais_ligados(env)
    if canal not in ligados:
        reg.write({"resposta_canal": canal, "resposta_estado": "sem_canal",
                   "resposta_erro": "Canal de envio desligado em Configurações › Serviços."})
        return
    texto = (f"Olá, {_primeiro_nome(reg.nome)}! Recebemos sua mensagem pelo site da {empresa}. "
             "Em breve entramos em contato.")
    try:
        if canal == "email":
            EV.enviar_email(EV._config_email(env), destino, f"{empresa}: recebemos sua mensagem", texto)
        else:
            EV.enviar_whatsapp(EV._cfg(env, "wa_url"), EV._cfg(env, "wa_instancia"), EV._cfg(env, "wa_chave"),
                               destino, texto)
    except Exception as exc:  # noqa: BLE001 — a falha fica no contato; o formulário já foi gravado
        reg.write({"resposta_canal": canal, "resposta_estado": "falhou", "resposta_erro": str(exc)[:300]})
        return
    reg.write({"resposta_canal": canal, "resposta_estado": "enviada", "resposta_erro": None})


def avisar_empresa(env, reg, empresa_email: str) -> None:
    """Aviso à empresa pelo e-mail do cadastro (se o canal de e-mail estiver ligado). O aviso no sistema é a lista de contatos."""
    if not empresa_email or "email" not in EV.canais_ligados(env):
        return
    texto = (f"Nova mensagem pelo site.\n\nNome: {reg.nome}\nContato: {reg.contato}\n"
             f"Mensagem:\n{reg.mensagem}\n")
    try:
        EV.enviar_email(EV._config_email(env), empresa_email, "Nova mensagem pelo site", texto)
    except Exception:  # noqa: BLE001 — o aviso por e-mail não pode impedir a gravação do contato
        import logging

        logging.getLogger("mooduo.site").warning("aviso de contato não enviado", exc_info=True)
