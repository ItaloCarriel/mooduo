"""mooduo_dfe — documentos fiscais recebidos (NF-e e CT-e) buscados na SEFAZ.

Estado local do nó (nada é publicado na outbox):

* ``dfe.ponteiro``  o NSU de cada empresa **e serviço** (as sequências de NF-e e CT-e são independentes);
* ``dfe.documento`` um registro por documento baixado, com o XML (defesa contra duplicados por NSU e por chave);
* ``dfe.erro``      o que não deu para baixar, interpretar ou manifestar.
"""

from __future__ import annotations

from mooduo.orm import Model, fields

TIPOS_DOCUMENTO = [
    ("nfe", "NF-e"), ("resumo_nfe", "Resumo de NF-e"), ("evento", "Evento de NF-e"),
    ("resumo_evento", "Resumo de evento"), ("cte", "CT-e"), ("resumo_cte", "Resumo de CT-e"),
    ("evento_cte", "Evento de CT-e"), ("resumo_evento_cte", "Resumo de evento de CT-e"),
    ("desconhecido", "Desconhecido"),
]
SERVICOS = [("nfe", "NF-e"), ("cte", "CT-e")]


class Ponteiro(Model):
    _name = "dfe.ponteiro"
    _description = "Ponteiro NSU"
    _order = "servico"
    _rec_name = "servico"
    _company_scoped = True

    company_id = fields.Many2one("core.company", "Empresa", required=True)
    servico = fields.Selection(SERVICOS, "Serviço", required=True)
    ult_nsu = fields.Char("Último NSU", default="000000000000000")
    max_nsu = fields.Char("Maior NSU", default="000000000000000")
    ultima_consulta = fields.Datetime("Última consulta")
    proxima_consulta = fields.Datetime("Próxima consulta")
    ultimo_cstat = fields.Integer("Último cStat")
    ultimo_motivo = fields.Char("Último motivo")


class Documento(Model):
    _name = "dfe.documento"
    _description = "Documento fiscal recebido"
    _order = "data_documento desc"
    _rec_name = "chave"
    _company_scoped = True

    company_id = fields.Many2one("core.company", "Empresa", required=True)
    servico = fields.Selection(SERVICOS, "Serviço", required=True)
    nsu = fields.Char("NSU", required=True)
    schema = fields.Char("Schema")
    tipo = fields.Selection(TIPOS_DOCUMENTO, "Tipo", required=True)
    chave = fields.Char("Chave de acesso")
    cnpj_emitente = fields.Char("CNPJ do emitente")
    nome_emitente = fields.Char("Emitente")
    numero = fields.Char("Número")
    serie = fields.Char("Série")
    valor = fields.Monetary("Valor")
    data_documento = fields.Datetime("Emissão")
    tp_evento = fields.Char("Tipo do evento")
    n_seq_evento = fields.Char("Sequência do evento")
    situacao = fields.Char("Situação")
    xml = fields.Text("XML", required=True)
    sha256 = fields.Char("SHA-256", required=True)
    baixado_em = fields.Datetime("Baixado em")
    manifestado_em = fields.Datetime("Manifestado em")
    manifestacao = fields.Char("Manifestação")


class Erro(Model):
    _name = "dfe.erro"
    _description = "Erro de documentos fiscais"
    _order = "momento desc"
    _rec_name = "mensagem"
    _company_scoped = True

    company_id = fields.Many2one("core.company", "Empresa", required=True)
    momento = fields.Datetime("Momento")
    etapa = fields.Char("Etapa", required=True)
    nsu = fields.Char("NSU")
    chave = fields.Char("Chave")
    mensagem = fields.Char("Mensagem", required=True)
    detalhe = fields.Text("Detalhe")
    conteudo = fields.Text("Conteúdo guardado")
    resolvido = fields.Boolean("Resolvido")
