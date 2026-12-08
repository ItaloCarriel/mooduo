"""mooduo_fiscal_br — documentos fiscais emitidos, eventos e tentativas (estado local do nó) e a habilitação
de emissão no cadastro da empresa."""

from __future__ import annotations

from mooduo.orm import Model, fields

DOCUMENTOS = [("nfe", "NF-e"), ("nfce", "NFC-e"), ("cte", "CT-e"), ("mdfe", "MDF-e"), ("nfse_nacional", "NFS-e Nacional")]
SITUACOES = [("rascunho", "Rascunho"), ("assinada", "Assinada"), ("autorizada", "Autorizada"), ("denegada", "Denegada"),
             ("rejeitada", "Rejeitada"), ("cancelada", "Cancelada"), ("inutilizada", "Inutilizada"),
             ("contingencia", "Contingência")]
ORIGENS_CANCELAMENTO = [("retorno", "Retorno do autorizador"), ("estimada", "Estimada pelo registro do evento"),
                        ("local", "Baixa local sem evento")]


class Emitido(Model):
    _name = "fiscal.emitido"
    _description = "Documento fiscal emitido"
    _order = "criado_em desc"
    _rec_name = "chave"
    _company_scoped = True

    company_id = fields.Many2one("core.company", "Empresa", required=True)
    documento = fields.Selection(DOCUMENTOS, "Documento", required=True)
    chave = fields.Char("Chave de acesso / Id da DPS", required=True)
    chave_acesso = fields.Char("Chave de acesso da NFS-e")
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
    data_documento = fields.Date("Data do documento",
                                 help="Competência da escrituração. Sai da data de emissão do XML, não da data em que o registro foi gravado.")
    origem_modelo = fields.Char("Modelo de origem")
    origem_id = fields.Char("Registro de origem")
    data_cancelamento = fields.Datetime(
        "Cancelada em", help="Instante oficial do cancelamento (dhRegEvento/dhProc do autorizador). A data contábil é "
        "esse instante no fuso da empresa. Uma vez gravado, não muda.")
    data_cancelamento_origem = fields.Selection(ORIGENS_CANCELAMENTO, "Origem da data do cancelamento")
    criado_em = fields.Datetime("Criado em")
    atualizado_em = fields.Datetime("Atualizado em")

    # Fatos derivados do que já está gravado (spec do Fiscal §5): não há coluna de "extemporâneo".
    @property
    def fora_do_prazo(self) -> bool:
        """O autorizador homologou o cancelamento fora do prazo (cStat 155 no evento; 151 se vier da consulta)."""
        from .cancelamento import fora_do_prazo

        return fora_do_prazo(self.env, self)

    @property
    def competencia_posterior(self) -> bool:
        """O cancelamento caiu num mês (no fuso da empresa) depois do mês da emissão."""
        from .cancelamento import competencia_posterior

        return competencia_posterior(self.env, self)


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


# --------------------------------------------------------------------------- habilitação no cadastro da empresa
# Colunas criadas pela migração 0002 em core_company; a tela da empresa ganha a aba "Fiscal".
from mooduo.addons.mooduo_core.models import Company  # noqa: E402

HABILITACOES = [("nfe", "fiscal_emite_nfe", "NF-e (modelo 55)"), ("nfce", "fiscal_emite_nfce", "NFC-e (modelo 65)"),
                ("cte", "fiscal_emite_cte", "CT-e (modelo 57)"), ("mdfe", "fiscal_emite_mdfe", "MDF-e"),
                ("nfse_nacional", "fiscal_emite_nfse", "NFS-e Nacional")]

if "fiscal_emite_nfe" not in Company._fields:
    for _doc, _campo, _rotulo in HABILITACOES:
        Company._add_field(_campo, fields.Boolean(f"Emite {_rotulo}", default=False,
                           help="Sem isto marcado o Mooduo recusa emitir este documento para a empresa."))
