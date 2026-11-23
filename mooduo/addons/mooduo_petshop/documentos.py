"""Termos e documentos para o tutor, com assinatura (simples agora; gov.br quando houver credenciais).

* **Termo**: o modelo, com campos que são preenchidos na emissão: {cliente}, {cpf}, {pet}, {empresa}, {data}.
* **Documento**: o termo emitido para um tutor (e um pet). O texto é gravado como foi emitido, com o hash SHA-256 dele:
  depois de assinado, qualquer alteração no texto aparece na conferência.
* **Assinatura simples**: o tutor abre o link (com um código aleatório), confere o texto, digita nome e CPF e marca "li e concordo".
  Gravamos as evidências: data e hora, IP, navegador e o hash do documento. Isso é a assinatura eletrônica simples (Lei 14.063/2020).
* **Assinatura avançada/qualificada (gov.br)**: fica como provedor separado. Sem credenciais configuradas ela não aparece.
"""

from __future__ import annotations

import hashlib
import re
import secrets
from datetime import timedelta

from mooduo import clock
from mooduo.orm import Filter, Model, fields

from ..mooduo_service import models as _servico  # noqa: F401  (o pet e a empresa precisam estar registrados)

VALIDADE_LINK_DIAS = 30
CAMPOS = ("cliente", "cpf", "pet", "empresa", "data")


class _Empresa(Model):
    _company_scoped = True
    company_id = fields.Many2one("core.company", "Empresa", required=True)


class Termo(_Empresa):
    _name = "petshop.termo"
    _description = "Termo ou documento modelo"
    _order = "nome"
    _rec_name = "nome"

    nome = fields.Char("Nome do termo", required=True, help="Ex.: Termo de responsabilidade do banho, autorização de vacina.")
    categoria = fields.Selection([("termo", "Termo"), ("consentimento", "Consentimento"), ("documento", "Documento")],
                                 "Tipo", default="termo")
    texto = fields.Text("Texto", required=True,
                        help="Use {cliente}, {cpf}, {pet}, {empresa} e {data}; eles são preenchidos na emissão.")
    ativo = fields.Boolean("Ativo", default=True)
    padrao = fields.Boolean("Modelo do sistema", default=False,
                            help="Modelo padrão do Mooduo. Pode ser usado e desativado; o texto pode ser ajustado pela empresa.")


class Documento(_Empresa):
    _name = "petshop.documento"
    _description = "Documento emitido ao tutor"
    _order = "criado_em desc, id"
    _rec_name = "nome"

    termo_id = fields.Many2one("petshop.termo", "Termo", check_company=True)
    nome = fields.Char("Documento", required=True)
    parceiro_id = fields.Many2one("core.parceiro", "Tutor", check_company=True)
    ativo_id = fields.Many2one("svc.ativo", "Pet", check_company=True)
    texto = fields.Text("Texto emitido", help="O texto como foi emitido. Não muda depois de emitido; quem usa a tela só lê.")
    hash_texto = fields.Char("Hash do texto (SHA-256)")
    codigo = fields.Char("Código do link")
    estado = fields.Selection([("pendente", "Aguardando assinatura"), ("assinado", "Assinado"),
                               ("cancelado", "Cancelado")], "Situação", default="pendente")
    criado_em = fields.Datetime("Emitido em")
    expira_em = fields.Datetime("Link válido até")
    assinado_em = fields.Datetime("Assinado em")
    assinado_nome = fields.Char("Nome de quem assinou")
    assinado_cpf = fields.Char("CPF de quem assinou")
    assinado_ip = fields.Char("IP")
    assinado_agente = fields.Char("Navegador")
    assinatura_hash = fields.Char("Prova da assinatura (SHA-256)")
    metodo = fields.Char("Tipo de assinatura", default="simples")


def _cpf_digitos(texto: str | None) -> str:
    return re.sub(r"\D", "", texto or "")


def _sha(texto: str) -> str:
    return hashlib.sha256(texto.encode("utf-8")).hexdigest()


def preencher(texto: str, dados: dict) -> str:
    """Substitui {campo} pelos dados da emissão; campo desconhecido fica como está (não inventa valor)."""
    class _D(dict):
        def __missing__(self, k):
            return "{" + k + "}"

    return texto.format_map(_D({k: v for k, v in dados.items() if v is not None}))


def emitir(env, termo, parceiro=None, pet=None) -> object:
    """Cria o documento para o tutor: texto preenchido, hash, código do link e validade."""
    if not termo or not termo.ativo:
        raise ValueError("Escolha um termo ativo.")
    agora = clock.now()
    empresa = env["core.company"].browse([env.company_id]) if env.company_id else None
    dados = {
        "cliente": (parceiro.nome if parceiro else "") or "",
        "cpf": _cpf_digitos(getattr(parceiro, "cpf_cnpj", "") if parceiro else ""),
        "pet": (pet.nome if pet else "") or "",
        "empresa": (empresa.nome_fantasia or empresa.razao_social) if empresa else "",
        "data": agora.strftime("%d/%m/%Y"),
    }
    texto = preencher(termo.texto, dados)
    return env["petshop.documento"].create({
        "termo_id": termo.id, "nome": termo.nome, "parceiro_id": parceiro.id if parceiro else None,
        "ativo_id": pet.id if pet else None, "texto": texto, "hash_texto": _sha(texto),
        "codigo": secrets.token_urlsafe(18), "estado": "pendente", "criado_em": agora,
        "expira_em": agora + timedelta(days=VALIDADE_LINK_DIAS),
    })


def assinar_simples(env, documento, *, nome: str, cpf: str, ip: str = "", agente: str = "", aceito: bool = False):
    """Assinatura eletrônica simples: o tutor confirma o texto, o nome e o CPF. Grava a prova."""
    doc = env["petshop.documento"].browse([documento.id])
    if not doc:
        raise ValueError("Documento não encontrado.")
    if doc.estado != "pendente":
        raise ValueError("Este documento já foi assinado." if doc.estado == "assinado" else "Este documento não está mais disponível.")
    if doc.expira_em and doc.expira_em < clock.now():
        raise ValueError("O link deste documento expirou. Peça um novo ao atendimento.")
    if not aceito:
        raise ValueError("Marque que leu e concorda com o texto.")
    nome = (nome or "").strip()
    if len(nome) < 5:
        raise ValueError("Digite o nome completo.")
    cpf_d = _cpf_digitos(cpf)
    if len(cpf_d) != 11:
        raise ValueError("CPF precisa ter 11 números.")
    agora = clock.now()
    prova = _sha("|".join([doc.hash_texto or "", nome, cpf_d, agora.isoformat(), ip or "", agente or ""]))
    doc.write({"estado": "assinado", "assinado_em": agora, "assinado_nome": nome, "assinado_cpf": cpf_d,
               "assinado_ip": (ip or "")[:64], "assinado_agente": (agente or "")[:200], "assinatura_hash": prova,
               "metodo": "simples"})
    return env["petshop.documento"].browse([doc.id])


def conferir(doc) -> bool:
    """O texto guardado ainda é o que foi assinado? (detecta alteração depois da emissão)."""
    return bool(doc.texto) and _sha(doc.texto) == (doc.hash_texto or "")


# ----- assinatura gov.br: provedor separado; sem credenciais, não há assinatura por ele
class GovBrNaoConfigurado(RuntimeError):
    pass


def assinatura_govbr_disponivel(env) -> bool:
    """Liga só quando as credenciais do gov.br estão configuradas (Configurações › Pet shop). Hoje: não."""
    return False


def assinar_govbr(env, documento, **_kw):
    if not assinatura_govbr_disponivel(env):
        raise GovBrNaoConfigurado("A assinatura gov.br ainda não está configurada nesta empresa.")
    raise GovBrNaoConfigurado("Integração gov.br ainda não implementada.")
