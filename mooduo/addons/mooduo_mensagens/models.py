"""Modelos de mensagens e atividades (equivalentes ao ``mail.*`` do Odoo), com ligação genérica ``modelo + registro_id``.

Todos por empresa: regra de empresa no ORM e RLS FORCE no banco (``migrations/0001_mensagens.sql``). A checagem de que a
pessoa enxerga o **registro pai** fica no serviço (``acesso.py``): a RLS só garante a empresa.
"""

from __future__ import annotations

from mooduo.orm import Filter, Model, fields
from mooduo.orm.domain import Raw

TIPOS_MENSAGEM = [
    ("comentario", "Mensagem"), ("nota", "Nota interna"), ("sistema", "Sistema"), ("alteracao", "Alteração"),
    ("atividade_concluida", "Atividade concluída"), ("email_entrada", "E-mail recebido"), ("email_saida", "E-mail enviado"),
    ("whatsapp_entrada", "WhatsApp recebido"), ("whatsapp_saida", "WhatsApp enviado"), ("chat", "Chat"),
]
DIRECOES = [("interna", "Interna"), ("saida", "Saída"), ("entrada", "Entrada")]
STATUS_ENTREGA = [("enfileirado", "Na fila"), ("enviado", "Enviado"), ("entregue", "Entregue"), ("lido", "Lido"),
                  ("bounce", "Devolvido"), ("reclamacao", "Reclamação"), ("falhou", "Falhou")]
TIPOS_ANEXO = [("foto", "Foto"), ("documento", "Documento"), ("assinatura", "Assinatura")]
UNIDADES_PRAZO = [("dias", "dias"), ("dias_uteis", "dias úteis"), ("semanas", "semanas"), ("meses", "meses")]
A_PARTIR_TIPO = [("conclusao", "da conclusão da atividade anterior"), ("prazo_anterior", "do prazo da atividade anterior")]
ENCADEAMENTO = [("sugerir", "Sugerir a próxima"), ("disparar", "Criar a próxima sozinho")]
CATEGORIAS = [("padrao", "Padrão"), ("anexar_documento", "Anexar documento"), ("ligacao", "Ligação"), ("agenda", "Agenda")]
A_PARTIR_PASSO = [("inicio_plano", "do início do plano"), ("conclusao_anterior", "da conclusão do passo anterior")]
RESPONSAVEL_TIPO = [("ao_iniciar", "Escolhido ao iniciar"), ("fixo", "Usuário fixo"), ("campo", "Campo do registro")]
GATILHOS = [("manual", "Manual"), ("situacao", "Situação"), ("automacao", "Automação")]
CANAIS_NOTIF = [("app", "No sistema"), ("email", "E-mail"), ("whatsapp", "WhatsApp"), ("push", "Push")]
ESTADOS_NOTIF = [("pendente", "Pendente"), ("enviada", "Enviada"), ("lida", "Lida"), ("falhou", "Falhou"),
                 ("cancelada", "Cancelada")]


class _Empresa(Model):
    _company_scoped = True
    company_id = fields.Many2one("core.company", "Empresa", required=True)


class _PadraoOuEmpresa(Model):
    """Cadastro com padrão do sistema (sem empresa, vale para todas) e os da empresa. Criar é sempre na empresa ativa."""

    company_id = fields.Many2one("core.company", "Empresa")

    def _rule_domain(self):
        return Filter.or_(Filter.is_null("company_id"), Filter.in_("company_id", list(self.env.company_ids)))

    def _prepare_row(self, row: dict) -> dict:
        row = dict(row)
        row.setdefault("company_id", self.env.company_id)
        return super()._prepare_row(row)


class Subtipo(_PadraoOuEmpresa):
    _name = "msg.subtipo"
    _description = "Subtipo de mensagem"
    _order = "codigo"

    codigo = fields.Char("Código", required=True)
    nome = fields.Char("Nome", required=True)
    interno = fields.Boolean("Só equipe interna", default=False)
    padrao = fields.Boolean("Seguidor recebe por padrão", default=True)
    modelo = fields.Char("Modelo")
    ativo = fields.Boolean("Ativo", default=True)


class Fio(_Empresa):
    """O fio de um registro (uma O.S., por exemplo). Nasce na primeira mensagem, anexo, seguidor ou atividade."""

    _name = "msg.fio"
    _description = "Fio de mensagens"
    _rec_name = "modelo"

    modelo = fields.Char("Modelo", required=True)
    registro_id = fields.UUID("Registro", required=True)
    criado_em = fields.Datetime("Criado em", readonly=True)
    ultima_mensagem_em = fields.Datetime("Última mensagem")
    qtd = fields.Integer("Mensagens", default=0)


class Mensagem(_Empresa):
    _name = "msg.mensagem"
    _description = "Mensagem"
    _order = "criada_em desc, id desc"
    _rec_name = "corpo"

    fio_id = fields.Many2one("msg.fio", "Fio", required=True)
    tipo = fields.Selection(TIPOS_MENSAGEM, "Tipo", required=True, default="nota")
    subtipo_id = fields.Many2one("msg.subtipo", "Subtipo")
    interno = fields.Boolean("Interna", default=True)
    direcao = fields.Selection(DIRECOES, "Direção", required=True, default="interna")
    canal = fields.Char("Canal")
    autor_usuario_id = fields.Many2one("core.user", "Autor")
    autor_nome = fields.Char("Autor (nome)")
    corpo = fields.Text("Mensagem")
    pai_id = fields.Many2one("msg.mensagem", "Responde a")
    atividade_tipo_id = fields.UUID("Tipo de atividade")
    id_externo = fields.Char("Id no canal")
    status_entrega = fields.Selection(STATUS_ENTREGA, "Entrega")
    destino = fields.Char("Destino")
    criada_em = fields.Datetime("Quando")
    editada_em = fields.Datetime("Editada em")
    apagada_em = fields.Datetime("Apagada em")
    anonimizada_em = fields.Datetime("Anonimizada em")
    origem_modelo = fields.Char("Origem (modelo)", readonly=True)
    origem_id = fields.UUID("Origem (registro)", readonly=True)


class Canal(_Empresa):
    """Canal de equipe do chat interno (o ``discuss.channel`` do Odoo). As mensagens ficam no fio do canal
    (``msg.fio`` com ``modelo = 'msg.canal'``) e os membros são os seguidores desse fio: ver ``canais.py``.

    Regra de registro: canal privado só aparece para quem é membro (vale também para o administrador; só o sistema,
    sem usuário, vê todos). O canal público aparece para todos da empresa."""

    _name = "msg.canal"
    _description = "Canal de equipe"
    _order = "nome"

    nome = fields.Char("Nome")                 # vazio só na mensagem direta (tipo 'direto'): o nome é o da outra pessoa
    tipo = fields.Char("Tipo", default="canal")  # 'canal' ou 'direto' (mensagem direta: 2 membros, sem nome)
    descricao = fields.Text("Descrição")
    privado = fields.Boolean("Privado", default=False)
    criado_por = fields.Many2one("core.user", "Criado por", readonly=True)
    criado_em = fields.Datetime("Criado em", readonly=True)
    ativo = fields.Boolean("Ativo", default=True)

    def _rule_domain(self):
        base = super()._rule_domain()
        if self.env.user_id is None:
            return base
        return Filter.and_(base, Raw(
            "(NOT t.privado OR EXISTS (SELECT 1 FROM msg_fio f JOIN msg_seguidor s ON s.fio_id = f.id"
            " WHERE f.modelo = 'msg.canal' AND f.registro_id = t.id AND f.company_id = t.company_id"
            " AND s.usuario_id = %s))", (self.env.user_id,)))


class Seguidor(_Empresa):
    _name = "msg.seguidor"
    _description = "Seguidor"
    _rec_name = "id"

    fio_id = fields.Many2one("msg.fio", "Fio", required=True)
    usuario_id = fields.Many2one("core.user", "Usuário")
    parceiro_id = fields.Many2one("core.parceiro", "Contato")
    criado_em = fields.Datetime("Desde", readonly=True)


class Notificacao(_Empresa):
    _name = "msg.notificacao"
    _description = "Notificação de mensagem"
    _order = "criada_em desc, id desc"
    _rec_name = "id"

    mensagem_id = fields.Many2one("msg.mensagem", "Mensagem")
    atividade_id = fields.UUID("Atividade")
    usuario_id = fields.Many2one("core.user", "Para", required=True)
    canal = fields.Selection(CANAIS_NOTIF, "Canal", required=True, default="app")
    estado = fields.Selection(ESTADOS_NOTIF, "Situação", required=True, default="pendente")
    criada_em = fields.Datetime("Criada em", readonly=True)
    lida_em = fields.Datetime("Lida em")
    email_mensagem_id = fields.UUID("E-mail")
    erro = fields.Char("Erro")


class Arquivo(_Empresa):
    """Conteúdo de um anexo, endereçado pelo sha256 (um por conteúdo, por empresa). O conteúdo não é lido pelo ORM:
    use ``armazenamento.ler``."""

    _name = "msg.arquivo"
    _description = "Arquivo"
    _rec_name = "sha256"

    sha256 = fields.Char("SHA-256", required=True)
    tamanho = fields.Integer("Tamanho")
    mime = fields.Char("Formato")
    armazenamento = fields.Char("Armazenamento", default="banco")
    chave = fields.Char("Caminho")
    na_central = fields.Boolean("Na central", default=False)
    criado_em = fields.Datetime("Criado em", readonly=True)


class Anexo(_Empresa):
    _name = "msg.anexo"
    _description = "Anexo"
    _order = "criado_em desc, id desc"

    arquivo_id = fields.Many2one("msg.arquivo", "Arquivo", required=True)
    fio_id = fields.Many2one("msg.fio", "Fio", required=True)
    mensagem_id = fields.Many2one("msg.mensagem", "Mensagem")
    atividade_id = fields.UUID("Atividade")
    nome = fields.Char("Nome")
    tipo = fields.Selection(TIPOS_ANEXO, "Tipo", required=True, default="documento")
    legenda = fields.Char("Legenda")
    mime = fields.Char("Formato")
    tamanho = fields.Integer("Tamanho")
    criado_por = fields.Many2one("core.user", "Enviado por")
    autor_nome = fields.Char("Enviado por (nome)")
    criado_em = fields.Datetime("Enviado em")
    removido_em = fields.Datetime("Removido na origem em")
    recusado_motivo = fields.Char("Recusado")
    origem_modelo = fields.Char("Origem (modelo)", readonly=True)
    origem_id = fields.UUID("Origem (registro)", readonly=True)


class AtividadeTipo(_PadraoOuEmpresa):
    _name = "msg.atividade_tipo"
    _description = "Tipo de atividade"
    _order = "sequencia, nome"

    codigo = fields.Char("Código")
    nome = fields.Char("Nome", required=True)
    icone = fields.Char("Ícone")
    resumo_padrao = fields.Char("Resumo padrão")
    nota_padrao = fields.Text("Nota padrão")
    prazo_qtd = fields.Integer("Prazo", default=0)
    prazo_unidade = fields.Selection(UNIDADES_PRAZO, "Unidade do prazo", required=True, default="dias")
    prazo_a_partir = fields.Selection(A_PARTIR_TIPO, "Prazo a partir", required=True, default="conclusao")
    encadeamento = fields.Selection(ENCADEAMENTO, "Próxima atividade", required=True, default="sugerir")
    proximo_tipo_id = fields.Many2one("msg.atividade_tipo", "Próximo tipo")
    categoria = fields.Selection(CATEGORIAS, "Categoria", required=True, default="padrao")
    modelo = fields.Char("Só para o modelo")
    responsavel_padrao_id = fields.Many2one("core.user", "Responsável padrão")
    sequencia = fields.Integer("Ordem", default=10)
    ativo = fields.Boolean("Ativo", default=True)


class Plano(_Empresa):
    _name = "msg.plano"
    _description = "Plano de atividades"
    _order = "nome"

    nome = fields.Char("Nome", required=True)
    modelo = fields.Char("Modelo", required=True, default="svc.ordem")
    gatilho_campo = fields.Char("Gatilho (campo)")
    gatilho_valor = fields.UUID("Gatilho (valor)")
    ativo = fields.Boolean("Ativo", default=True)


class PlanoPasso(_Empresa):
    _name = "msg.plano_passo"
    _description = "Passo do plano de atividades"
    _order = "sequencia, id"
    _rec_name = "resumo"

    plano_id = fields.Many2one("msg.plano", "Plano", required=True)
    sequencia = fields.Integer("Ordem", default=10)
    tipo_id = fields.Many2one("msg.atividade_tipo", "Tipo de atividade", required=True)
    resumo = fields.Char("Resumo")
    nota = fields.Text("Nota")
    prazo_qtd = fields.Integer("Prazo", default=0)
    prazo_unidade = fields.Selection(UNIDADES_PRAZO, "Unidade do prazo", required=True, default="dias")
    prazo_a_partir = fields.Selection(A_PARTIR_PASSO, "Prazo a partir", required=True, default="inicio_plano")
    responsavel_tipo = fields.Selection(RESPONSAVEL_TIPO, "Responsável", required=True, default="ao_iniciar")
    responsavel_id = fields.Many2one("core.user", "Usuário responsável")
    responsavel_campo = fields.Char("Campo do responsável")
    ativo = fields.Boolean("Ativo", default=True)


class PlanoExecucao(_Empresa):
    _name = "msg.plano_execucao"
    _description = "Plano iniciado"
    _order = "iniciado_em desc, id desc"
    _rec_name = "id"

    plano_id = fields.Many2one("msg.plano", "Plano", required=True)
    fio_id = fields.Many2one("msg.fio", "Fio", required=True)
    iniciado_por = fields.Many2one("core.user", "Iniciado por")
    iniciado_em = fields.Datetime("Iniciado em")
    gatilho = fields.Selection(GATILHOS, "Gatilho", required=True, default="manual")
    responsavel_ao_iniciar = fields.Many2one("core.user", "Responsável escolhido")


class Atividade(_Empresa):
    _name = "msg.atividade"
    _description = "Atividade"
    _order = "prazo, id"
    _rec_name = "resumo"

    fio_id = fields.Many2one("msg.fio", "Fio")
    tipo_id = fields.Many2one("msg.atividade_tipo", "Tipo", required=True)
    resumo = fields.Char("Resumo")
    nota = fields.Text("Nota")
    prazo = fields.Date("Prazo", required=True)
    responsavel_id = fields.Many2one("core.user", "Responsável", required=True)
    criado_por = fields.Many2one("core.user", "Criada por")
    criado_em = fields.Datetime("Criada em")
    automatica = fields.Boolean("Automática", default=False)
    plano_execucao_id = fields.UUID("Plano")
    plano_passo_id = fields.UUID("Passo do plano")
    anterior_id = fields.Many2one("msg.atividade", "Atividade anterior")
    ativo = fields.Boolean("Aberta", default=True)
    concluida_em = fields.Datetime("Concluída em")
    concluida_por = fields.Many2one("core.user", "Concluída por")
    retorno = fields.Text("Retorno")
    cancelada_em = fields.Datetime("Cancelada em")
    mensagem_id = fields.Many2one("msg.mensagem", "Mensagem da conclusão")


from . import ganchos  # noqa: E402,F401  — métodos de mixin nos modelos com _mensagens (env_open_hooks)

# O campo ``portal`` do core.user (usuário do portal, chat externo) é ligado em ganchos.py: este arquivo pode
# carregar antes do núcleo registrar o core.user.
