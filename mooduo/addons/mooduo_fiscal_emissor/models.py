"""mooduo_fiscal_emissor — documentos fiscais emitidos, eventos e tentativas (estado local do nó)."""

from __future__ import annotations

from mooduo.orm import Model, fields

DOCUMENTOS = [("nfe", "NF-e"), ("nfce", "NFC-e"), ("cte", "CT-e"), ("mdfe", "MDF-e"), ("nfse_nacional", "NFS-e Nacional")]
SITUACOES = [("rascunho", "Rascunho"), ("assinada", "Assinada"), ("autorizada", "Autorizada"), ("denegada", "Denegada"),
             ("rejeitada", "Rejeitada"), ("cancelada", "Cancelada"), ("inutilizada", "Inutilizada")]


class Emitido(Model):
    _name = "fiscal.emitido"
    _description = "Documento fiscal emitido"
    _order = "criado_em desc"
    _rec_name = "chave"
    _company_scoped = True

    company_id = fields.Many2one("core.company", "Empresa", required=True)
    documento = fields.Selection(DOCUMENTOS, "Documento", required=True)
    chave = fields.Char("Chave de acesso", required=True)
    modelo = fields.Integer("Modelo")
    ambiente = fields.Integer("Ambiente", required=True)
    serie = fields.Integer("Série")
    numero = fields.Integer("Número")
    situacao = fields.Selection(SITUACOES, "Situação", required=True, default="rascunho")
    cstat = fields.Integer("cStat")
    motivo = fields.Char("Motivo")
    protocolo = fields.Char("Protocolo")
    tp_emis = fields.Integer("Tipo de emissão", default=1)
    pacote_xsd = fields.Char("Pacote XSD")
    xml_assinado = fields.Text("XML assinado")
    xml_autorizado = fields.Text("XML autorizado")
    origem_modelo = fields.Char("Modelo de origem")
    origem_id = fields.Char("Registro de origem")
    criado_em = fields.Datetime("Criado em")
    atualizado_em = fields.Datetime("Atualizado em")


class Evento(Model):
    _name = "fiscal.evento"
    _description = "Evento fiscal"
    _order = "momento desc"
    _rec_name = "chave"
    _company_scoped = True

    company_id = fields.Many2one("core.company", "Empresa", required=True)
    documento = fields.Selection(DOCUMENTOS, "Documento", required=True)
    chave = fields.Char("Chave", required=True)
    tp_evento = fields.Char("Tipo do evento", required=True)
    n_seq = fields.Integer("Sequência", default=1)
    cstat = fields.Integer("cStat")
    motivo = fields.Char("Motivo")
    protocolo = fields.Char("Protocolo")
    xml = fields.Text("XML")
    momento = fields.Datetime("Momento")


class Tentativa(Model):
    _name = "fiscal.tentativa"
    _description = "Tentativa de comunicação fiscal"
    _order = "momento desc"
    _rec_name = "chave"
    _company_scoped = True

    company_id = fields.Many2one("core.company", "Empresa", required=True)
    documento = fields.Selection(DOCUMENTOS, "Documento", required=True)
    chave = fields.Char("Chave", required=True)
    etapa = fields.Char("Etapa", required=True)
    cstat = fields.Integer("cStat")
    motivo = fields.Char("Motivo")
    http = fields.Integer("Chamadas HTTP")
    momento = fields.Datetime("Momento")
