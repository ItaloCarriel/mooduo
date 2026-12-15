"""mooduo_fiscal_br — documentos fiscais emitidos, eventos e tentativas (estado local do nó) e a habilitação
de emissão no cadastro da empresa."""

from __future__ import annotations

from mooduo.orm import Model, fields

DOCUMENTOS = [("nfe", "NF-e"), ("nfce", "NFC-e"), ("cte", "CT-e"), ("mdfe", "MDF-e"), ("nfse_nacional", "NFS-e Nacional"),
              ("nfse_municipal", "NFS-e municipal")]
SITUACOES = [("rascunho", "Rascunho"), ("assinada", "Assinada"), ("autorizada", "Autorizada"), ("denegada", "Denegada"),
             ("rejeitada", "Rejeitada"), ("cancelada", "Cancelada"), ("inutilizada", "Inutilizada"),
             ("contingencia", "Contingência"), ("retorno_desconhecido", "Retorno desconhecido")]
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


ESTADOS_FILA = [("contingencia", "Aguardando transmissão"), ("transmitindo", "Transmitindo"), ("autorizada", "Autorizada"),
                ("rejeitada", "Rejeitada"), ("denegada", "Denegada"), ("duplicada", "Duplicada"),
                ("ocorrencia", "Ocorrência (parada)")]
ESTADOS_CANCELAMENTO = [("pendente", "Pendente"), ("feito", "Feito"), ("conciliacao", "Conciliação do gerente")]


class FilaNfce(Model):
    """NFC-e em contingência (tpEmis 9) esperando a transmissão. O XML assinado fica no documento (``fiscal.emitido``)."""

    _name = "fiscal.fila_nfce"
    _description = "Fila de transmissão da NFC-e em contingência"
    _order = "serie, numero"
    _rec_name = "chave"
    _company_scoped = True

    company_id = fields.Many2one("core.company", "Empresa", required=True)
    emitido_id = fields.Many2one("fiscal.emitido", "Documento", required=True)
    chave = fields.Char("Chave de acesso", required=True)
    serie = fields.Integer("Série")
    numero = fields.Integer("Número")
    dh_emi = fields.Datetime("Emitida em", required=True)
    dh_cont = fields.Datetime("Contingência desde")
    estado = fields.Selection(ESTADOS_FILA, "Situação na fila", required=True, default="contingencia")
    tentativas = fields.Integer("Tentativas", default=0)
    ultimo_cstat = fields.Integer("Último cStat")
    ultimo_erro = fields.Char("Último erro")
    proxima_tentativa_em = fields.Datetime("Próxima tentativa")
    transmitindo_desde = fields.Datetime("Transmitindo desde")
    recibo = fields.Char("Recibo do lote")
    autorizada_em = fields.Datetime("Autorizada em")
    alertado_em = fields.Datetime("Alerta de 12 h em")
    cancelar_justificativa = fields.Char("Justificativa do cancelamento pedido")
    cancelar_pedido_em = fields.Datetime("Cancelamento pedido em")
    cancelar_pedido_por = fields.Many2one("core.user", "Cancelamento pedido por")
    cancelamento_estado = fields.Selection(ESTADOS_CANCELAMENTO, "Cancelamento")
    normal_emitido_id = fields.Many2one("fiscal.emitido", "Tentativa normal sem retorno")
    normal_conferencia = fields.Selection(
        [("pendente", "Conferir as duas chaves"), ("so_contingencia", "Só a contingência autorizada"),
         ("so_normal", "Só a normal autorizada"), ("nenhuma", "Nenhuma autorizada"),
         ("conciliacao", "As duas autorizadas: conciliação do gerente")], "Conferência da normal")
    normal_conferida_em = fields.Datetime("Normal conferida em")
    criado_em = fields.Datetime("Criado em")
    atualizado_em = fields.Datetime("Atualizado em")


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
