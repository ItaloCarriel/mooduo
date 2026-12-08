"""mooduo_whatsapp — modelos: modelos aprovados na Meta, janela de 24 h e eventos recebidos pelo webhook."""

from __future__ import annotations

from mooduo.orm import Model, fields

STATUS_META = [("PENDENTE", "Aguardando aprovação"), ("APPROVED", "Aprovado"), ("REJECTED", "Recusado"),
               ("PAUSED", "Pausado"), ("DISABLED", "Desativado")]
TIPOS_EVENTO = [("status", "Estado de entrega"), ("mensagem", "Mensagem do cliente"), ("modelo", "Estado de modelo"),
                ("outro", "Outro")]


class Modelo(Model):
    """Modelo de mensagem aprovado na Meta, ligado a um tipo de aviso do Mooduo.

    Fora da janela de 24 h, a Meta só aceita modelo. O corpo do modelo aprovado deve ter as variáveis na ordem de
    ``parametros`` (padrão: uma só, ``texto``, que recebe o texto já montado da mensagem do Mooduo).
    """

    _name = "wa.modelo"
    _description = "Modelo de WhatsApp aprovado na Meta"
    _order = "tipo"
    _rec_name = "nome_meta"
    _company_scoped = True

    company_id = fields.Many2one("core.company", "Empresa", required=True)
    tipo = fields.Char("Tipo de aviso do Mooduo", required=True,
                       help="Código da situação da OS (ex.: oficina_pronta), aprovacao, lembrete, confirmacao, "
                            "padrao ou * para todos.")
    nome_meta = fields.Char("Nome do modelo na Meta", required=True)
    idioma = fields.Char("Idioma", required=True, default="pt_BR")
    parametros = fields.Json("Variáveis do corpo, em ordem")
    status_meta = fields.Selection(STATUS_META, "Situação na Meta", required=True, default="PENDENTE")
    ativo = fields.Boolean("Ativo", default=True)
    atualizado_em = fields.Datetime("Atualizado em")


class Janela(Model):
    """Última mensagem recebida de cada número de cliente: enquanto tiver menos de 24 h, dá para mandar texto livre."""

    _name = "wa.janela"
    _description = "Janela de atendimento de 24 h do WhatsApp"
    _company_scoped = True

    company_id = fields.Many2one("core.company", "Empresa", required=True)
    numero = fields.Char("Número do cliente", required=True)
    ultima_entrada_em = fields.Datetime("Última mensagem do cliente", required=True)


class EventoEntrada(Model):
    """Evento recebido pelo webhook da Meta, com o corpo bruto. Sempre com empresa; número desconhecido ou repetido vai para a quarentena (wa_evento_quarentena)."""

    _name = "wa.evento_entrada"
    _description = "Evento recebido do WhatsApp"
    _order = "recebido_em desc"
    _company_scoped = True

    company_id = fields.Many2one("core.company", "Empresa", required=True)
    phone_number_id = fields.Char("ID do número na Meta")
    tipo = fields.Selection(TIPOS_EVENTO, "Tipo", required=True, default="outro")
    chave = fields.Char("Chave de idempotência")
    bruto = fields.Json("Conteúdo bruto", required=True)
    recebido_em = fields.Datetime("Recebido em")
    processado_em = fields.Datetime("Processado em")
    resultado = fields.Char("Resultado")


from .credenciais import instalar_ganchos  # noqa: E402

instalar_ganchos()
