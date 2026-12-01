"""mooduo_email — modelos do serviço de e-mail.

* ``email.servidor``    SMTP de saída da empresa (Gmail/Workspace, Outlook/M365, SES, Brevo, Locaweb, próprio…).
                        Sem servidor ativo, a empresa usa o servidor padrão da instalação (o servidor próprio do Mooduo).
* ``email.modelo``      modelos Jinja por tipo de mensagem (assunto, HTML e texto), editáveis por empresa;
* ``email.mensagem``    a fila: rascunho → na fila → enviado | erro (com novas tentativas e espera crescente);
* ``email.anexo``       arquivos da mensagem (PDF da DANFE, boleto, recibo…);
* ``email.log``         o que aconteceu com cada mensagem (entrou na fila, tentativa, erro, enviada);
* ``email.descadastro`` quem pediu para não receber e-mail de marketing (LGPD).
"""

from __future__ import annotations

from mooduo import clock
from mooduo.orm import Model, fields

SEGURANCA = [("starttls", "STARTTLS (porta 587)"), ("ssl", "SSL/TLS (porta 465)"), ("nenhuma", "Sem criptografia (só rede interna)")]
PROVEDORES = [
    ("mooduo", "Servidor próprio do Mooduo"), ("gmail", "Gmail / Google Workspace"), ("outlook", "Outlook / Microsoft 365"),
    ("ses", "Amazon SES"), ("brevo", "Brevo"), ("locaweb", "Locaweb"), ("outro", "Outro SMTP"),
]
# provedor -> (host, porta, segurança) sugeridos quando o campo vem vazio
PADROES_PROVEDOR = {
    "gmail": ("smtp.gmail.com", 587, "starttls"),
    "outlook": ("smtp.office365.com", 587, "starttls"),
    "ses": ("email-smtp.us-east-1.amazonaws.com", 587, "starttls"),
    "brevo": ("smtp-relay.brevo.com", 587, "starttls"),
    "locaweb": ("email-ssl.com.br", 465, "ssl"),
}
CATEGORIAS = [
    ("agenda", "Agenda (confirmação e lembrete)"), ("cobranca", "Cobrança e boleto"), ("fiscal", "Nota fiscal (NF-e, NFS-e)"),
    ("recibo", "Recibo"), ("orcamento", "Orçamento"), ("marketing", "Marketing"), ("aviso", "Aviso"), ("teste", "Teste"),
]
ESTADOS = [("rascunho", "Rascunho"), ("fila", "Na fila"), ("enviando", "Enviando"), ("enviado", "Enviado"),
           ("erro", "Erro"), ("cancelado", "Cancelado")]


def _hook_senha(model, vals: dict, rec) -> dict:
    """A senha digitada nunca é gravada como veio: vira ``senha_enc`` (cifrada). Em branco = mantém a atual."""
    from . import cripto

    senha = vals.pop("senha", None)
    if vals.pop("senha_remover", False):
        vals["senha_enc"], vals["tem_senha"] = None, False
    elif senha:
        vals["senha_enc"], vals["tem_senha"] = cripto.cifrar(str(senha)), True
    prov = vals.get("provedor")
    if prov in PADROES_PROVEDOR and not vals.get("host") and not (rec and rec._records and rec._records[0].get("host")):
        host, porta, seg = PADROES_PROVEDOR[prov]
        vals.setdefault("host", host)
        vals["porta"] = vals.get("porta") or porta
        vals.setdefault("seguranca", seg)
    for campo in ("host", "usuario", "remetente_email", "responder_para"):
        if isinstance(vals.get(campo), str):
            vals[campo] = vals[campo].strip() or None
    return vals


class Servidor(Model):
    _name = "email.servidor"
    _description = "Servidor de e-mail (SMTP)"
    _order = "nome"
    _rec_name = "nome"
    _company_scoped = True

    company_id = fields.Many2one("core.company", "Empresa", required=True)
    nome = fields.Char("Nome", required=True)
    provedor = fields.Selection(PROVEDORES, "Provedor", default="outro")
    host = fields.Char("Servidor (host)", required=True, help="Ex.: smtp.gmail.com, smtp.office365.com, "
                       "email-smtp.us-east-1.amazonaws.com, smtp-relay.brevo.com")
    porta = fields.Integer("Porta", default=587)
    seguranca = fields.Selection(SEGURANCA, "Segurança", default="starttls")
    verificar_tls = fields.Boolean("Conferir o certificado do servidor", default=True,
                                   help="Desligue só para um servidor interno com certificado próprio.")
    usuario = fields.Char("Usuário", help="Normalmente o e-mail completo. No Amazon SES e no Brevo, a credencial SMTP.")
    senha = fields.Char("Senha", store=False, help="Fica guardada cifrada e nunca aparece na tela. "
                        "Em branco ao salvar: mantém a senha atual. No Gmail use uma senha de app.")
    senha_remover = fields.Boolean("Apagar a senha guardada", store=False)
    senha_enc = fields.Char(readonly=True)
    remetente_email = fields.Char("E-mail do remetente", required=True, help="Ex.: contato@minhaempresa.com.br")
    remetente_nome = fields.Char("Nome do remetente", help="Ex.: Salão da Ana")
    responder_para = fields.Char("Responder para", help="Para onde vão as respostas do cliente (se diferente do remetente).")
    limite_por_minuto = fields.Integer("Limite por minuto", default=30,
                                       help="Quantos e-mails esta empresa envia por minuto (os provedores limitam).")
    ativo = fields.Boolean("Ativo", default=True)
    ultimo_teste_em = fields.Datetime("Último teste", readonly=True)
    ultimo_teste = fields.Char("Resultado do último teste", readonly=True)
    tem_senha = fields.Boolean("Senha guardada", readonly=True)


Servidor._vals_hooks.append(_hook_senha)


class Modelo(Model):
    _name = "email.modelo"
    _description = "Modelo de e-mail"
    _order = "categoria, nome"
    _rec_name = "nome"
    _company_scoped = True

    company_id = fields.Many2one("core.company", "Empresa", required=True)
    codigo = fields.Char("Código", required=True, help="Como os módulos chamam este modelo (ex.: agenda_lembrete).")
    nome = fields.Char("Nome", required=True)
    categoria = fields.Selection(CATEGORIAS, "Tipo", default="aviso")
    assunto = fields.Char("Assunto", required=True, help="Aceita variáveis: {{ cliente }}, {{ empresa.nome }}…")
    corpo_html = fields.Text("Mensagem (HTML)", help="Variáveis entre {{ }}. Ex.: Olá {{ cliente }}!")
    corpo_texto = fields.Text("Mensagem (texto simples)", help="Em branco: o sistema gera a partir do HTML.")
    marketing = fields.Boolean("É marketing (leva o link de descadastro)")
    variaveis = fields.Char("Variáveis disponíveis", readonly=True)
    ativo = fields.Boolean("Ativo", default=True)


class Mensagem(Model):
    _name = "email.mensagem"
    _description = "E-mail"
    _order = "criado_em desc"
    _rec_name = "assunto"
    _company_scoped = True

    company_id = fields.Many2one("core.company", "Empresa", required=True)
    estado = fields.Selection(ESTADOS, "Situação", default="rascunho")
    modelo_codigo = fields.Char("Modelo", readonly=True)
    categoria = fields.Selection(CATEGORIAS, "Tipo", default="aviso")
    marketing = fields.Boolean("Marketing")
    para = fields.Char("Para", required=True, help="Um ou mais e-mails separados por vírgula.")
    cc = fields.Char("Cópia (CC)")
    bcc = fields.Char("Cópia oculta (CCO)")
    responder_para = fields.Char("Responder para")
    assunto = fields.Char("Assunto", required=True)
    corpo_html = fields.Text("Mensagem (HTML)")
    corpo_texto = fields.Text("Mensagem (texto)")
    origem_modelo = fields.Char("Origem", readonly=True)
    origem_id = fields.UUID("Registro de origem", readonly=True)
    tentativas = fields.Integer("Tentativas", readonly=True)
    max_tentativas = fields.Integer("Máximo de tentativas", default=6)
    proxima_tentativa = fields.Datetime("Próxima tentativa", readonly=True)
    ultimo_erro = fields.Char("Último erro", readonly=True)
    servidor_usado = fields.Char("Servidor usado", readonly=True)
    message_id = fields.Char("Message-ID", readonly=True)
    criado_em = fields.Datetime("Criado em", readonly=True, default=lambda _r: clock.now())
    enviado_em = fields.Datetime("Enviado em", readonly=True)
    usuario = fields.Char("Usuário", readonly=True)
    anexo_ids = fields.One2many("email.anexo", "mensagem_id", "Anexos")
    log_ids = fields.One2many("email.log", "mensagem_id", "Histórico")


class Anexo(Model):
    _name = "email.anexo"
    _description = "Anexo de e-mail"
    _order = "nome"
    _rec_name = "nome"
    _company_scoped = True

    company_id = fields.Many2one("core.company", "Empresa", required=True)
    mensagem_id = fields.Many2one("email.mensagem", "E-mail", required=True)
    nome = fields.Char("Arquivo", required=True)
    mimetype = fields.Char("Tipo", default="application/octet-stream")
    tamanho = fields.Integer("Tamanho (bytes)")
    conteudo = fields.Binary("Conteúdo", required=True)


class Log(Model):
    _name = "email.log"
    _description = "Histórico de envio"
    _order = "momento"
    _rec_name = "evento"
    _company_scoped = True

    company_id = fields.Many2one("core.company", "Empresa", required=True)
    mensagem_id = fields.Many2one("email.mensagem", "E-mail", required=True)
    momento = fields.Datetime("Quando", default=lambda _r: clock.now())
    evento = fields.Char("Evento", required=True)
    detalhe = fields.Char("Detalhe")


class Descadastro(Model):
    _name = "email.descadastro"
    _description = "Descadastro de e-mail (LGPD)"
    _order = "criado_em desc"
    _rec_name = "email"
    _company_scoped = True

    company_id = fields.Many2one("core.company", "Empresa", required=True)
    email = fields.Char("E-mail", required=True)
    origem = fields.Selection([("link", "Link no e-mail"), ("manual", "Cadastro manual"), ("cliente", "Pedido do cliente")],
                              "Origem", default="manual")
    motivo = fields.Char("Motivo")
    criado_em = fields.Datetime("Quando", readonly=True, default=lambda _r: clock.now())
    ativo = fields.Boolean("Ativo", default=True)
