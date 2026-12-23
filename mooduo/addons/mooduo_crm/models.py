"""CRM mínimo: lead (site, teste grátis, indicação) e o consentimento que ele deu.

O banco garante as travas (``migrations/0001_crm.sql``); aqui ficam as mesmas regras com mensagem clara e a limpeza
dos dados digitados (e-mail em minúsculas, telefone só com dígitos). O lead não se apaga: o pedido de exclusão do
titular é a anonimização (``servico.anonimizar``). O consentimento só entra pelo serviço e não muda depois.
"""

from __future__ import annotations

import contextvars
import re

from mooduo.addons.mooduo_core import segmentos
from mooduo.orm import Model, computed, fields

ESTADOS = [("novo", "Novo"), ("demo", "Demo"), ("proposta", "Proposta"), ("fechado", "Fechado"),
           ("perdido", "Perdido")]
ORIGENS = [("site", "Site"), ("indicacao", "Indicação"), ("teste", "Teste grátis")]

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
CODIGO_PLANO_RE = re.compile(r"^[a-z0-9-]+$")
NOME_MIN, NOME_MAX = 2, 120
MENSAGEM_MAX = 2000
DADOS_PESSOAIS = ("nome", "email", "telefone", "empresa", "mensagem")   # o que a anonimização apaga

# O consentimento só nasce pelo ``servico.registrar_lead`` (junto do lead, com o aceite da própria pessoa): nenhuma
# tela, rota genérica ou conexão MCP cria um à mão.
_REGISTRANDO_ACEITE = contextvars.ContextVar("crm_registrando_aceite", default=False)


class CrmErro(ValueError):
    pass


def _texto(v) -> str:
    return (v or "").strip() if isinstance(v, str) or v is None else str(v).strip()


def _lead_valido(model, vals, rec):
    """Limpa e confere os campos do lead. Anonimizado, ele não volta a ter dados pessoais."""
    vals = dict(vals)
    anonimizado = rec is not None and rec.anonimizado_em is not None
    if anonimizado:
        volta = [c for c in DADOS_PESSOAIS if c in vals and _texto(vals[c])]
        if volta:
            raise CrmErro("Lead anonimizado não volta a ter nome, e-mail, telefone, empresa ou mensagem.")
        for c in DADOS_PESSOAIS:
            vals.pop(c, None)
    if rec is not None and "origem" in vals and vals["origem"] != rec.origem:
        raise CrmErro("A origem do lead não muda depois de registrada.")
    if "nome" in vals:
        nome = " ".join(_texto(vals["nome"]).split())
        if not NOME_MIN <= len(nome) <= NOME_MAX:
            raise CrmErro(f"Nome: de {NOME_MIN} a {NOME_MAX} caracteres.")
        vals["nome"] = nome
    elif rec is None:
        raise CrmErro("Informe o nome do lead.")
    if "email" in vals:
        email = _texto(vals["email"]).lower() or None
        if email and not EMAIL_RE.match(email):
            raise CrmErro("E-mail inválido.")
        vals["email"] = email
    if "telefone" in vals:
        digitos = re.sub(r"\D", "", _texto(vals["telefone"])) or None
        if digitos and len(digitos) in (12, 13) and digitos.startswith("55"):   # +55: código do país
            digitos = digitos[2:]
        if digitos and len(digitos) not in (10, 11):
            raise CrmErro("Telefone (WhatsApp): DDD e número, 10 ou 11 dígitos.")
        vals["telefone"] = digitos
    if "mensagem" in vals:
        msg = _texto(vals["mensagem"]) or None
        if msg and len(msg) > MENSAGEM_MAX:
            raise CrmErro(f"Mensagem: até {MENSAGEM_MAX} caracteres.")
        vals["mensagem"] = msg
    if "empresa" in vals:
        vals["empresa"] = _texto(vals["empresa"]) or None
    if vals.get("ramo") and vals["ramo"] not in segmentos.ATIVIDADE:
        raise CrmErro("Ramo desconhecido: escolha um da lista.")
    if "plano_interesse" in vals:
        plano = _texto(vals["plano_interesse"]).lower() or None
        if plano and not CODIGO_PLANO_RE.match(plano):
            raise CrmErro("Plano de interesse: use o código do plano (ex.: essencial).")
        vals["plano_interesse"] = plano
    return vals


def _consentimento_novo(model, vals, rec):
    """Consentimento só entra (na empresa do lead) e não muda depois."""
    if rec is not None:
        raise CrmErro("Consentimento registrado não muda.")
    if not _REGISTRANDO_ACEITE.get():
        raise CrmErro("Consentimento só é registrado com o aceite da pessoa (formulário do site ou teste grátis).")
    vals = dict(vals)
    lead = model.env["crm.lead"].browse([vals.get("lead_id")]) if vals.get("lead_id") else None
    if not lead:
        raise CrmErro("O consentimento é de um lead.")
    vals["company_id"] = lead.company_id
    for campo in ("finalidade", "versao_texto"):
        if not _texto(vals.get(campo)):
            raise CrmErro("Consentimento: informe a finalidade e a versão do texto aceito.")
    for campo, limite in (("ip", 64), ("navegador", 512)):     # vêm do navegador: corta o que passar do razoável
        if vals.get(campo):
            vals[campo] = _texto(vals[campo])[:limite]
    return vals


class _Empresa(Model):
    _company_scoped = True
    company_id = fields.Many2one("core.company", "Empresa", required=True)


class Lead(_Empresa):
    _name = "crm.lead"
    _description = "Lead"
    _order = "criado_em desc"
    _rec_name = "nome"
    _vals_hooks = [_lead_valido]

    nome = fields.Char("Nome")
    email = fields.Char("E-mail")
    telefone = fields.Char("WhatsApp", help="DDD e número (10 ou 11 dígitos).")
    empresa = fields.Char("Empresa")
    ramo = fields.Selection(segmentos.OPCOES, "Ramo")
    mensagem = fields.Text("Mensagem")
    origem = fields.Selection(ORIGENS, "Origem", default="indicacao", required=True)
    plano_interesse = fields.Char("Plano de interesse", help="Código do plano (ex.: essencial).")
    estado = fields.Selection(ESTADOS, "Etapa", default="novo", required=True)
    responsavel_id = fields.Many2one("core.user", "Responsável")
    parceiro_id = fields.Many2one("core.parceiro", "Cliente", help="Quando o lead vira cliente.")
    ativo = fields.Boolean("Ativo", default=True)
    criado_em = fields.Datetime("Criado em", readonly=True)
    anonimizado_em = fields.Datetime("Anonimizado em", readonly=True)
    consentimento_ids = fields.One2many("crm.lead_consentimento", "lead_id", "Consentimentos")

    @computed("nome", "anonimizado_em")
    def _compute_display_name(self):
        for r in self:
            r.display_name = "Lead anonimizado" if r.anonimizado_em else (r.nome or "Lead")

    def unlink(self):
        """Lead não se apaga: o pedido de exclusão do titular é Anonimizar (o banco também recusa)."""
        raise CrmErro("Lead não é apagado: use Anonimizar (pedido do titular) ou Arquivar.")


class Consentimento(_Empresa):
    _name = "crm.lead_consentimento"
    _description = "Consentimento do lead"
    _order = "aceito_em desc"
    _rec_name = "finalidade"
    _embedded = True
    _vals_hooks = [_consentimento_novo]

    lead_id = fields.Many2one("crm.lead", "Lead", required=True)
    finalidade = fields.Char("Finalidade", required=True)
    versao_texto = fields.Char("Versão do texto", required=True)
    aceito_em = fields.Datetime("Aceito em")
    ip = fields.Char("IP")
    navegador = fields.Char("Navegador")

    def unlink(self):
        raise CrmErro("Consentimento registrado não se apaga.")


# As telas entram junto com o modelo. Se o ``crm_web`` já está carregando este arquivo, ele se liga no fim.
import sys  # noqa: E402

if "mooduo.web.crm_web" not in sys.modules:
    from mooduo.web import crm_web as _crm_web  # noqa: E402,F401
