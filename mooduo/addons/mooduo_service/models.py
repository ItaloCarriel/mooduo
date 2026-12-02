"""Ordem de serviço da oficina.

A consulta é o centro. Dali se abre a OS, monta o orçamento de peças e mão de
obra e fecha o recebimento na fatura de cliente. Vidraçaria e ordem de produção
ficam de fora: são módulos à parte.
"""

from __future__ import annotations

import re
from decimal import ROUND_HALF_UP, Decimal

from mooduo.orm import Filter, Model, computed, fields, post_write_hooks

FASES = [("aberta", "Aberta"), ("fechada", "Fechada"), ("cancelada", "Cancelada")]
TIPOS_OS = [("servico", "Serviço"), ("orcamento", "Orçamento"), ("garantia", "Garantia")]
ATENDE = [("veiculo", "Veículo"), ("equipamento", "Equipamento"), ("ativo", "Ativo do cliente"),
          ("nenhum", "Sem ativo")]
ESTADOS_AGENDA = [("agendado", "Agendado"), ("chegou", "Chegou"), ("concluido", "Concluído"), ("cancelado", "Cancelado"),
                  ("faltou", "Faltou")]
CONFIRMACOES_AGENDA = [("pendente", "Aguardando resposta"), ("confirmado", "Confirmado"),
                       ("cancelado", "Cancelado pelo cliente")]
TIPOS_ANEXO = [("foto", "Foto"), ("documento", "Documento"), ("assinatura", "Assinatura")]
PAPEIS_SERVICO = [("atendente", "Atendente"), ("tecnico", "Técnico"), ("gerente", "Gerente")]
CANAIS_NOTIFICACAO = [("whatsapp", "WhatsApp"), ("email", "E-mail")]
ESTADOS_NOTIFICACAO = [("pendente", "Para enviar"), ("enviada", "Enviada"), ("descartada", "Descartada")]
ESTADOS_APROVACAO = [("pendente", "Pendente"), ("aprovado", "Aprovado"), ("recusado", "Recusado"),
                     ("cancelado", "Cancelado")]
TIPOS_ATRIBUTO = [("texto", "Texto"), ("numero", "Número"), ("data", "Data"), ("selecao", "Lista de opções"),
                  ("sim_nao", "Sim ou não")]
TIPOS_ITEM = [("peca", "Peça"), ("servico", "Serviço")]
DOMINIO_FUNCIONARIO = [["ativo", "=", True], ["eh_funcionario", "=", True]]
_LIBERA = {
    "estado", "situacao_id", "data_situacao", "venda_id", "movimento_id",
    "estoque_baixado", "equipamento_inativado", "orcamento_enviado", "tem_peca", "tem_servico",
}
_COPIA_EQUIPAMENTO = (
    ("nome", "equipamento"), ("modelo", "modelo"), ("serie", "numero_serie"), ("placa", "placa"),
    ("renavam", "renavam"), ("marca", "marca"), ("fabricante", "fabricante"), ("ano", "ano"),
    ("observacao", "dados_adicionais"),
)
_COPIA_VEICULO = (
    ("nome", "equipamento"), ("modelo", "modelo"), ("numero_serie", "numero_serie"), ("placa", "placa"),
    ("renavam", "renavam"), ("marca", "marca"), ("fabricante", "fabricante"), ("ano", "ano"),
    ("revenda", "revenda"), ("selo", "selo"), ("inmetro", "inmetro"), ("observacao", "dados_adicionais"),
)


class _Empresa(Model):
    _company_scoped = True
    company_id = fields.Many2one("core.company", "Empresa", required=True)


class _EmpresaSync(_Empresa):
    """Empresa + colunas de sincronização. Só publica eventos para empresas de ramos registrados em
    ``sincronizacao.ATIVIDADES_QUE_SINCRONIZAM`` (salão e barbearia); para as demais nada é publicado."""

    _sync_columns = True
    _sync_publish = True

    origin_node_id = fields.UUID(readonly=True)
    version = fields.Integer(readonly=True)
    cloud_version = fields.Integer(readonly=True)
    hlc = fields.Char(readonly=True)
    sync_status = fields.Char(readonly=True)
    local_created_at = fields.Datetime("Cadastrado em", readonly=True)
    local_updated_at = fields.Datetime("Última alteração", readonly=True)
    cloud_synced_at = fields.Datetime(readonly=True)

    @classmethod
    def _sync_publica_para(cls, env, company_id) -> bool:
        from .sincronizacao import empresa_sincroniza

        return empresa_sincroniza(env, company_id)


class Situacao(_EmpresaSync):
    """Cadastro da situação da OS, com a cor da consulta e a fase que o filtro usa."""

    _name = "svc.situacao"
    _description = "Situação da OS"
    _order = "sequencia, nome"
    _rec_name = "nome"

    codigo = fields.Char("Código", required=True)
    nome = fields.Char("Situação", required=True)
    fase = fields.Selection(FASES, "Fase", required=True, default="aberta")
    cor = fields.Char("Cor", help="Cor da situação na consulta. Ex.: #245c9a.")
    sequencia = fields.Integer("Ordem", default=10)
    ativo = fields.Boolean("Ativo", default=True)
    tipo_id = fields.Many2one("svc.tipo", "Tipo de atendimento", check_company=True,
                              help="Vazio: vale para todos os tipos. Preenchido: só aparece nas OS desse tipo.")
    aguarda_aprovacao = fields.Boolean("Aguarda aprovação", help="A OS entra aqui quando o orçamento é enviado ao cliente.")
    ao_aprovar = fields.Boolean("Ao aprovar", help="A OS vai para esta situação quando o cliente aprova o orçamento.")
    ao_recusar = fields.Boolean("Ao recusar", help="A OS vai para esta situação quando o cliente recusa o orçamento.")
    destino_ids = fields.One2many("svc.transicao", "origem_id", "Pode ir para", editable=True)
    ao_concluir = fields.Boolean("Ao concluir", help="Entrar aqui conclui a OS: com \"Faturar ao concluir\" no tipo, o "
                                                      "recebimento é lançado sozinho.")
    notifica_cliente = fields.Boolean("Avisar o cliente", help="Ao entrar nesta situação, a mensagem fica pronta para enviar.")
    mensagem = fields.Text("Mensagem ao cliente",
                           help="Use {cliente}, {os}, {situacao}, {ativo}, {previsao} e {empresa}. Vazio: mensagem padrão.")


class Transicao(_Empresa):
    """Para onde uma situação pode ir. Sem nenhuma linha, a situação não restringe (como era antes)."""

    _name = "svc.transicao"
    _description = "Transição de situação"
    _embedded = True
    _sync_pai = ('svc.situacao', 'origem_id')                # a linha viaja no evento do pai

    origem_id = fields.Many2one("svc.situacao", "Situação de origem", required=True)
    destino_id = fields.Many2one("svc.situacao", "Pode ir para", required=True, check_company=True,
                                 domain=[["ativo", "=", True]])


class Equipamento(_Empresa):
    """Equipamento do cliente usado quando a configuração puxa o cadastro da OS."""

    _name = "svc.equipamento"
    _description = "Equipamento"
    _order = "nome"
    _rec_name = "nome"

    cliente_id = fields.Many2one("core.parceiro", "Cliente", check_company=True)
    nome = fields.Char("Equipamento", required=True)
    modelo = fields.Char("Modelo")
    serie = fields.Char("Série ou placa")
    placa = fields.Char("Placa")
    renavam = fields.Char("Renavam")
    marca = fields.Char("Marca")
    fabricante = fields.Char("Fabricante")
    ano = fields.Integer("Ano")
    observacao = fields.Text("Observação")
    produto_id = fields.Many2one("core.produto", "Produto no estoque", check_company=True)
    ativo = fields.Boolean("Ativo", default=True)


class VeiculoFabricante(_Empresa):
    """Quem fabrica o veículo (ex.: Volkswagen, Fiat, Toyota)."""

    _name = "svc.veiculo_fabricante"
    _description = "Fabricante de veículo"
    _order = "nome"
    _rec_name = "nome"

    nome = fields.Char("Fabricante", required=True)
    ativo = fields.Boolean("Ativo", default=True)


class VeiculoMarca(_Empresa):
    """Marca do veículo; sabe o fabricante, e o veículo preenche o fabricante sozinho."""

    _name = "svc.veiculo_marca"
    _description = "Marca de veículo"
    _order = "nome"
    _rec_name = "nome"

    nome = fields.Char("Marca", required=True)
    fabricante_id = fields.Many2one("svc.veiculo_fabricante", "Fabricante", check_company=True)
    ativo = fields.Boolean("Ativo", default=True)


class VeiculoModelo(_Empresa):
    """Modelo do veículo; sabe a marca (e o fabricante)."""

    _name = "svc.veiculo_modelo"
    _description = "Modelo de veículo"
    _order = "nome"
    _rec_name = "nome"

    nome = fields.Char("Modelo", required=True)
    marca_id = fields.Many2one("svc.veiculo_marca", "Marca", check_company=True)
    fabricante_id = fields.Many2one("svc.veiculo_fabricante", "Fabricante", check_company=True)
    ativo = fields.Boolean("Ativo", default=True)


def _modelo_hook(model, vals, rec):
    """Escolheu a marca e não o fabricante: o fabricante da marca entra sozinho."""
    cur = dict(rec._records[0]) if rec else {}
    m = {**cur, **vals}
    if m.get("marca_id") and not m.get("fabricante_id"):
        marca = model.env["svc.veiculo_marca"].browse([m["marca_id"]])
        if marca and marca.fabricante_id:
            vals["fabricante_id"] = marca.fabricante_id
    return vals


VeiculoModelo._vals_hooks.append(_modelo_hook)


# Placa antiga (AAA-9999) e Mercosul (AAA9A99). Guardada em maiúsculas e sem hífen.
PLACA_ANTIGA = re.compile(r"^[A-Z]{3}[0-9]{4}$")
PLACA_MERCOSUL = re.compile(r"^[A-Z]{3}[0-9][A-Z][0-9]{2}$")


def normalizar_placa(valor) -> str | None:
    """Placa em maiúsculas, sem hífen nem espaço. Devolve None se vazia; levanta ValueError se não for placa."""
    bruta = "".join(ch for ch in str(valor or "") if ch.isalnum()).upper()
    if not bruta:
        return None
    if not (PLACA_ANTIGA.match(bruta) or PLACA_MERCOSUL.match(bruta)):
        raise ValueError("Placa inválida. Use o formato antigo (ABC-1234) ou o Mercosul (ABC1D23).")
    return bruta


def formatar_placa(placa: str | None) -> str:
    """Mostra a placa antiga com hífen (ABC-1234); a Mercosul fica como está (ABC1D23)."""
    p = placa or ""
    return f"{p[:3]}-{p[3:]}" if PLACA_ANTIGA.match(p) else p


class Veiculo(_Empresa):
    """Veículo da oficina. A quilometragem não fica aqui: cada visita gera uma linha no histórico."""

    _name = "svc.veiculo"
    _description = "Veículo"
    _order = "nome"
    _rec_name = "nome"

    cliente_id = fields.Many2one("core.parceiro", "Cliente", check_company=True)
    nome = fields.Char("Veículo", required=True)
    modelo_id = fields.Many2one("svc.veiculo_modelo", "Modelo", check_company=True)
    marca_id = fields.Many2one("svc.veiculo_marca", "Marca", check_company=True)
    fabricante_id = fields.Many2one("svc.veiculo_fabricante", "Fabricante", check_company=True)
    modelo = fields.Char("Modelo (texto)", help="Nome do modelo, copiado para a OS.")
    marca = fields.Char("Marca (texto)")
    fabricante = fields.Char("Fabricante (texto)")
    numero_serie = fields.Char("Número de série")
    placa = fields.Char("Placa", help="Antiga (ABC-1234) ou Mercosul (ABC1D23).")
    renavam = fields.Char("Renavam")
    ano = fields.Integer("Ano")
    revenda = fields.Char("Revenda")
    selo = fields.Char("Selo")
    inmetro = fields.Char("Inmetro")
    observacao = fields.Text("Dados adicionais")
    ativo = fields.Boolean("Ativo", default=True)
    km_ids = fields.One2many("svc.veiculo_km", "veiculo_id", "Quilometragem", editable=True)

    @computed("nome", "placa")
    def _compute_display_name(self):
        for r in self:
            r.display_name = " · ".join(x for x in (r.nome, formatar_placa(r.placa)) if x) or "Veículo"


def _veiculo_hook(model, vals, rec):
    """Modelo → marca → fabricante vêm um do outro; o texto acompanha (a OS copia esses nomes); a placa é conferida."""
    env = model.env
    cur = dict(rec._records[0]) if rec else {}
    if "placa" in vals:
        vals["placa"] = normalizar_placa(vals["placa"])
        if vals["placa"]:
            outro = env["svc.veiculo"].search(Filter.and_(Filter.eq("placa", vals["placa"])), limit=3)
            if any(not rec or o.id != rec.id for o in outro):
                raise ValueError(f"Já existe um veículo com a placa {formatar_placa(vals['placa'])}.")
    m = {**cur, **vals}
    if vals.get("modelo_id") and str(vals["modelo_id"]) != str(cur.get("modelo_id") or ""):
        mod = env["svc.veiculo_modelo"].browse([vals["modelo_id"]])
        if mod:
            if mod.marca_id and "marca_id" not in vals:
                vals["marca_id"] = mod.marca_id
            if mod.fabricante_id and "fabricante_id" not in vals:
                vals["fabricante_id"] = mod.fabricante_id
    m = {**cur, **vals}
    if vals.get("marca_id") and not m.get("fabricante_id"):
        marca = env["svc.veiculo_marca"].browse([vals["marca_id"]])
        if marca and marca.fabricante_id:
            vals["fabricante_id"] = marca.fabricante_id
    m = {**cur, **vals}
    for campo, modelo_, texto in (("modelo_id", "svc.veiculo_modelo", "modelo"), ("marca_id", "svc.veiculo_marca", "marca"),
                                  ("fabricante_id", "svc.veiculo_fabricante", "fabricante")):
        if m.get(campo):
            ref = env[modelo_].browse([m[campo]])
            if ref:
                vals[texto] = ref.nome
        elif campo in vals:                                    # limpou a escolha: limpa o texto junto
            vals[texto] = None
    # o nome é automático: Marca + Modelo + Placa
    m = {**cur, **vals}
    partes = [m.get("marca"), m.get("modelo"), formatar_placa(m.get("placa"))]
    nome = " ".join(str(p).strip() for p in partes if p and str(p).strip())
    if nome:
        vals["nome"] = nome
    elif not m.get("nome"):
        vals["nome"] = "Veículo"
    return vals


Veiculo._vals_hooks.append(_veiculo_hook)


class VeiculoKm(_Empresa):
    """Uma passagem do veículo. Não é obrigatória, e a próxima visita não apaga a anterior."""

    _name = "svc.veiculo_km"
    _description = "Quilometragem do veículo"
    _order = "data desc, id desc"
    _embedded = True

    veiculo_id = fields.Many2one("svc.veiculo", "Veículo", required=True)
    ordem_id = fields.Many2one("svc.ordem", "Ordem de serviço", check_company=True)
    data = fields.Date("Data")
    quilometragem = fields.Integer("Quilometragem", required=True)


class _Padrao(Model):
    """Cadastro padrão: sem empresa vale para todas (tipos de ativo e atributos do sistema); com empresa, só para ela."""

    _company_shareable = True
    company_id = fields.Many2one("core.company", "Empresa", help="Vazio = padrão do sistema, vale para todas as empresas.")
    shared = fields.Boolean("Padrão do sistema", generated=True)


class AtivoTipo(_Padrao):
    """Tipo de ativo atendido (Veículo, Aparelho, Pet…): define o rótulo do identificador e os atributos próprios."""

    _name = "svc.ativo_tipo"
    _description = "Tipo de ativo"
    _order = "nome"
    _rec_name = "nome"

    codigo = fields.Char("Código", required=True)
    nome = fields.Char("Tipo de ativo", required=True)
    identificador_rotulo = fields.Char("Rótulo do identificador", help="Ex.: Placa, IMEI, Microchip.")
    ativo = fields.Boolean("Ativo", default=True)
    atributo_ids = fields.One2many("svc.ativo_atributo", "tipo_id", "Atributos", editable=True)


class AtivoAtributo(_Padrao):
    """Um atributo próprio do tipo de ativo (ex.: Espécie do pet, Cor do veículo)."""

    _name = "svc.ativo_atributo"
    _description = "Atributo do tipo de ativo"
    _order = "sequencia, id"
    _embedded = True

    tipo_id = fields.Many2one("svc.ativo_tipo", "Tipo de ativo", required=True)
    sequencia = fields.Integer("Ordem", default=10)
    chave = fields.Char("Chave", required=True, help="Nome interno, sem espaço. Ex.: especie.")
    rotulo = fields.Char("Rótulo", required=True)
    tipo = fields.Selection(TIPOS_ATRIBUTO, "Tipo de dado", required=True, default="texto")
    obrigatorio = fields.Boolean("Obrigatório")
    opcoes = fields.Char("Opções", help="Para lista de opções: separe por vírgula. Ex.: Cão, Gato, Outro.")


class Ativo(_Empresa):
    """O que o cliente traz para atendimento: veículo, aparelho, pet… Os atributos extras seguem o tipo."""

    _name = "svc.ativo"
    _description = "Ativo do cliente"
    _order = "nome"
    _rec_name = "nome"

    cliente_id = fields.Many2one("core.parceiro", "Cliente", check_company=True)
    tipo_id = fields.Many2one("svc.ativo_tipo", "Tipo de ativo", check_company=True, domain=[["ativo", "=", True]])
    nome = fields.Char("Nome", required=True)
    identificador = fields.Char("Identificador", help="Placa, IMEI, microchip… O rótulo vem do tipo de ativo.")
    marca = fields.Char("Marca")
    modelo = fields.Char("Modelo")
    ano = fields.Integer("Ano")
    observacao = fields.Text("Observação")
    atributos = fields.Json("Atributos")
    ativo = fields.Boolean("Ativo", default=True)

    @staticmethod
    def atributos_defs(env, values):
        from .servico import definicoes_do_tipo

        return definicoes_do_tipo(env, values.get("tipo_id"))


class Tipo(_EmpresaSync):
    """Tipo de atendimento: o perfil do negócio (oficina, assistência técnica, banho e tosa…) e o que ele liga."""

    _name = "svc.tipo"
    _description = "Tipo de atendimento"
    _order = "nome"
    _rec_name = "nome"

    codigo = fields.Char("Código", required=True)
    nome = fields.Char("Tipo de atendimento", required=True)
    ativo = fields.Boolean("Ativo", default=True)
    tipo_ativo_id = fields.Many2one("svc.ativo_tipo", "Tipo de ativo atendido", check_company=True,
                                    help="O que o cliente traz: veículo, aparelho, pet. Vazio: a OS não leva ativo.")
    exige_ativo = fields.Boolean("Exige o ativo na OS", help="A OS só abre com o ativo do cliente escolhido.")
    exige_checklist = fields.Boolean(
        "Checklist obrigatório", help="Para receber, o checklist precisa existir e estar todo marcado.")
    exige_aprovacao = fields.Boolean(
        "Orçamento com aprovação do cliente", help="Para executar, o cliente precisa aprovar o orçamento.")
    validade_orcamento_dias = fields.Integer("Validade do orçamento (dias)")
    baixa_estoque = fields.Boolean("Baixa o estoque das peças", default=True)
    usa_comissao = fields.Boolean("Comissão do técnico", default=True)
    prazo_dias = fields.Integer("Prazo padrão (dias)", help="Vazio: vale o prazo da configuração de Serviços.")
    usa_agenda = fields.Boolean("Usa agenda", help="Este tipo de atendimento é marcado por horário.")
    duracao_min = fields.Integer("Duração padrão (min)", help="Sugere o fim do agendamento a partir do início.")
    preco = fields.Monetary("Preço padrão", default=0,
                            help="Salão e barbearia: a comanda do atendimento já nasce com esta linha de serviço.")
    comissao_percentual = fields.Numeric("Comissão do profissional (%)", digits=(8, 4), default=0,
                                         help="Vazio: vale a comissão do cadastro do profissional.")
    multi_tecnico = fields.Boolean("Vários técnicos por OS", help="Desligado: a OS aceita um técnico só.")
    usa_apontamento = fields.Boolean("Apontamento de horas", help="O técnico inicia e para o tempo na OS.")
    exige_assinatura = fields.Boolean("Assinatura do cliente obrigatória", help="Para receber, a OS precisa ter a assinatura.")
    exige_anexo = fields.Boolean("Foto obrigatória", help="Para receber, a OS precisa ter ao menos uma foto.")
    fatura_automatica = fields.Boolean(
        "Faturar ao concluir", help="Quando a OS entra numa situação marcada \"Ao concluir\", o recebimento é lançado sozinho.")
    emite_nfse_automatica = fields.Boolean(
        "Emitir NFS-e ao receber", help="Depois do recebimento, emite a NFS-e dos serviços (a empresa precisa estar "
                                         "habilitada na aba Fiscal, com certificado válido).")


class Aprovacao(_Empresa):
    """Pedido de aprovação do orçamento: o cliente responde por um link, sem entrar no sistema."""

    _name = "svc.aprovacao"
    _description = "Aprovação do orçamento"
    _order = "criada_em desc, id"
    _embedded = True
    _sync_pai = ('svc.ordem', 'ordem_id')                # a linha viaja no evento do pai

    ordem_id = fields.Many2one("svc.ordem", "OS", required=True)
    token = fields.Char("Código do link", required=True)
    estado = fields.Selection(ESTADOS_APROVACAO, "Situação", required=True, default="pendente")
    criada_em = fields.Datetime("Enviado em")
    validade = fields.Date("Vale até")
    total = fields.Monetary("Total do orçamento")
    respondido_em = fields.Datetime("Respondido em")
    resposta_nome = fields.Char("Quem respondeu")
    resposta_obs = fields.Text("Observação do cliente")
    link = fields.Char("Link", readonly=True, compute=lambda rec: f"/aprovar/{rec.company_id}/{rec.token}",
                       depends=("token",))


class Evento(_Empresa):
    """Linha do tempo da OS: situação que mudou, orçamento enviado, aprovado ou recusado."""

    _name = "svc.evento"
    _description = "Evento da OS"
    _order = "quando, id"
    _embedded = True

    ordem_id = fields.Many2one("svc.ordem", "OS", required=True)
    quando = fields.Datetime("Quando")
    tipo = fields.Char("Tipo", required=True)
    descricao = fields.Char("O que aconteceu", required=True)
    usuario = fields.Char("Quem")


class Recurso(_EmpresaSync):
    """O que o horário ocupa: um box, uma bancada, o banhista…"""

    _name = "svc.recurso"
    _description = "Recurso da agenda"
    _order = "nome"
    _rec_name = "nome"

    codigo = fields.Char("Código", required=True)
    nome = fields.Char("Recurso", required=True)
    observacao = fields.Text("Observação")
    ativo = fields.Boolean("Ativo", default=True)


class Agendamento(_EmpresaSync):
    """Um horário reservado. Sem choque no mesmo recurso nem no mesmo técnico."""

    _name = "svc.agendamento"
    _description = "Agendamento"
    _order = "inicio, id"
    _rec_name = "titulo"

    titulo = fields.Char("Título", help="Vazio: nasce do ativo e do cliente.")
    cliente_id = fields.Many2one("core.parceiro", "Cliente", check_company=True)
    ativo_id = fields.Many2one("svc.ativo", "Ativo do cliente", check_company=True, domain=[["ativo", "=", True]])
    tipo_id = fields.Many2one("svc.tipo", "Tipo de atendimento", check_company=True, domain=[["ativo", "=", True]])
    recurso_id = fields.Many2one("svc.recurso", "Recurso", check_company=True, domain=[["ativo", "=", True]])
    tecnico_id = fields.Many2one("core.parceiro", "Técnico", check_company=True, domain=DOMINIO_FUNCIONARIO)
    inicio = fields.Datetime("Início", required=True)
    fim = fields.Datetime("Fim", help="Vazio: o início mais a duração padrão do tipo.")
    estado = fields.Selection(ESTADOS_AGENDA, "Situação", required=True, default="agendado")
    ordem_id = fields.Many2one("svc.ordem", "OS", check_company=True)
    observacao = fields.Text("Observação")
    preco_previsto = fields.Monetary("Valor previsto", readonly=True, compute=lambda rec: _preco_do_tipo(rec),
                                     depends=("tipo_id",), help="Preço padrão do serviço escolhido.")
    token_confirmacao = fields.Char("Código do link de confirmação")
    confirmacao = fields.Selection(CONFIRMACOES_AGENDA, "Confirmação do cliente",
                                   help="Resposta do cliente ao link enviado por mensagem.")
    confirmacao_em = fields.Datetime("Respondeu em")


class OrdemTecnico(_Empresa):
    """Um técnico que trabalha na OS (além do funcionário responsável)."""

    _name = "svc.ordem_tecnico"
    _description = "Técnico da OS"
    _embedded = True
    _sync_pai = ('svc.ordem', 'ordem_id')                # a linha viaja no evento do pai

    ordem_id = fields.Many2one("svc.ordem", "OS", required=True)
    tecnico_id = fields.Many2one("core.parceiro", "Técnico", required=True, check_company=True, domain=DOMINIO_FUNCIONARIO)


class Apontamento(_Empresa):
    """Tempo trabalhado na OS: o técnico inicia, o relógio corre, e ele para (ou o atendente lança à mão)."""

    _name = "svc.apontamento"
    _description = "Apontamento de horas"
    _order = "inicio desc, id"
    _embedded = True
    _sync_pai = ('svc.ordem', 'ordem_id')                # a linha viaja no evento do pai

    ordem_id = fields.Many2one("svc.ordem", "OS", required=True)
    tecnico_id = fields.Many2one("core.parceiro", "Técnico", check_company=True, domain=DOMINIO_FUNCIONARIO)
    inicio = fields.Datetime("Início", required=True)
    fim = fields.Datetime("Fim", help="Vazio: em andamento.")
    minutos = fields.Integer("Minutos", readonly=True)
    observacao = fields.Char("Observação")


class Anexo(_Empresa):
    """Foto, documento ou assinatura da OS. O arquivo fica no banco e é conferido pelo conteúdo, não pelo nome."""

    _name = "svc.anexo"
    _description = "Anexo da OS"
    _order = "criado_em, id"
    _embedded = True

    ordem_id = fields.Many2one("svc.ordem", "OS", required=True)
    tipo = fields.Selection(TIPOS_ANEXO, "Tipo", required=True, default="foto")
    nome = fields.Char("Arquivo")
    legenda = fields.Char("Legenda")
    mime = fields.Char("Formato")
    arquivo = fields.Binary("Conteúdo")
    criado_em = fields.Datetime("Enviado em")
    usuario = fields.Char("Quem enviou")


class Papel(_Empresa):
    """Acesso de um usuário aos serviços: atendente, técnico (só as OS dele) ou gerente."""

    _name = "svc.papel"
    _description = "Acesso aos serviços"
    _order = "id"
    _rec_name = "id"

    user_id = fields.Many2one("core.user", "Usuário", required=True)
    papel = fields.Selection(PAPEIS_SERVICO, "Papel", required=True, default="atendente",
                             help="Técnico vê e age só nas OS dele. Gerente também cuida dos acessos.")
    tecnico_id = fields.Many2one("core.parceiro", "Funcionário (técnico)", check_company=True, domain=DOMINIO_FUNCIONARIO,
                                 help="Obrigatório para o técnico: as OS dele são as deste funcionário.")
    ativo = fields.Boolean("Ativo", default=True)


class Notificacao(_Empresa):
    """Mensagem ao cliente pronta para enviar (WhatsApp ou e-mail). Não há envio automático."""

    _name = "svc.notificacao"
    _description = "Mensagem ao cliente"
    _order = "criada_em desc, id"
    _embedded = True

    ordem_id = fields.Many2one("svc.ordem", "OS")
    agendamento_id = fields.Many2one("svc.agendamento", "Agendamento",
                                     help="Mensagem do horário (lembrete e confirmação): sem OS ainda.")
    situacao_id = fields.Many2one("svc.situacao", "Situação")
    canal = fields.Selection(CANAIS_NOTIFICACAO, "Canal", required=True, default="whatsapp")
    destino = fields.Char("Telefone ou e-mail")
    assunto = fields.Char("Assunto")
    texto = fields.Text("Mensagem", required=True)
    link = fields.Char("Link")
    estado = fields.Selection(ESTADOS_NOTIFICACAO, "Situação da mensagem", required=True, default="pendente")
    criada_em = fields.Datetime("Criada em")
    enviada_em = fields.Datetime("Enviada em")
    usuario = fields.Char("Quem")
    tentativas = fields.Integer("Tentativas de envio", default=0)
    erro = fields.Char("Último erro de envio")


class Checklist(_Empresa):
    """Item de checklist: descrição e grupo. Inativo não entra em OS nova."""

    _name = "svc.checklist"
    _description = "Checklist"
    _order = "grupo, descricao"
    _rec_name = "descricao"

    descricao = fields.Char("Descrição", required=True)
    grupo = fields.Char("Grupo")
    ativo = fields.Boolean("Ativo", default=True)


class Ordem(_EmpresaSync):
    """svc.ordem — a OS. O recebimento gera o pedido e a fatura de cliente."""

    _name = "svc.ordem"
    _description = "Ordem de serviço"
    _order = "data_entrada desc, nome"
    _rec_name = "nome"

    nome = fields.Char("Número")
    parceiro_id = fields.Many2one("core.parceiro", "Cliente", check_company=True)
    cliente_nome = fields.Char("Cliente")
    endereco = fields.Char("Endereço")
    funcionario_id = fields.Many2one(
        "core.parceiro", "Funcionário", check_company=True, domain=DOMINIO_FUNCIONARIO,
        help="Ativo e com a marca de funcionário.")
    tipo = fields.Selection(TIPOS_OS, "Tipo", required=True, default="servico")
    atende = fields.Selection(
        ATENDE, "OS de", required=True, default="veiculo",
        help="Na oficina a OS é do veículo. Equipamento fica para aparelho.")
    veiculo_id = fields.Many2one(
        "svc.veiculo", "Veículo cadastrado", check_company=True, domain=[["ativo", "=", True]])
    tipo_id = fields.Many2one("svc.tipo", "Tipo de atendimento", check_company=True, domain=[["ativo", "=", True]])
    ativo_id = fields.Many2one("svc.ativo", "Ativo do cliente", check_company=True, domain=[["ativo", "=", True]])
    etiqueta_ids = fields.Many2many(
        "etiqueta.gerencial", "svc_ordem_etiqueta", "Etiquetas gerenciais",
        column1="ordem_id", column2="etiqueta_id", help="Classificação gerencial para relatórios.")
    atributos = fields.Json("Atributos do ativo")
    ramo = fields.Char("Ramo", readonly=True, compute=lambda rec: _ramo_da_empresa(rec.env), depends=("tipo_id",),
                       help="Ramo definido nas configurações da empresa; as telas escondem o que ele não usa.")
    estado = fields.Selection(FASES, "Fase", required=True, default="aberta")
    situacao_id = fields.Many2one(
        "svc.situacao", "Situação", check_company=True,
        domain=[["ativo", "=", True], ["fase", "=", "aberta"]])
    data_situacao = fields.Date("Data da situação")
    data_entrada = fields.Date("Entrada", help="Data em que a OS é criada. Não muda depois.")
    previsao_entrega = fields.Date("Previsão de entrega", help="Sugestão de cinco dias depois da entrada. Dá para ajustar nesta OS.")
    local_servico = fields.Char("Local do serviço")
    numero_industria = fields.Char("OS da indústria")
    servico_campo = fields.Boolean("Serviço em campo")
    nf_numero = fields.Char(
        "Nota fiscal", help="Nota da mercadoria que veio de outra loja para conserto.")
    nf_emissao = fields.Date("Emissão da nota", help="Emissão da nota dessa mercadoria.")
    defeito = fields.Text("Defeito reclamado")
    equipamento_id = fields.Many2one(
        "svc.equipamento", "Equipamento cadastrado", check_company=True, domain=[["ativo", "=", True]])
    equipamento = fields.Char("Equipamento")
    marca = fields.Char("Marca")
    fabricante = fields.Char("Fabricante")
    revenda = fields.Char("Revenda")
    numero_serie = fields.Char("Número de série")
    dados_adicionais = fields.Text("Dados adicionais")
    ano = fields.Integer("Ano")
    modelo = fields.Char("Modelo")
    placa = fields.Char("Placa")
    renavam = fields.Char("Renavam")
    selo = fields.Char("Selo")
    inmetro = fields.Char("Inmetro")
    quilometragem = fields.Integer("Quilometragem")
    horas = fields.Numeric("Horas", digits=(16, 4))
    tempo_gasto = fields.Char("Tempo gasto")
    laudo = fields.Text("Laudo técnico")
    item_ids = fields.One2many("svc.item", "ordem_id", "Itens", editable=True)
    check_ids = fields.One2many("svc.ordem_check", "ordem_id", "Checklist", editable=True)
    aprovacao_ids = fields.One2many("svc.aprovacao", "ordem_id", "Aprovações", editable=True)
    evento_ids = fields.One2many("svc.evento", "ordem_id", "Linha do tempo", editable=True)
    tecnico_ids = fields.One2many("svc.ordem_tecnico", "ordem_id", "Técnicos", editable=True)
    apontamento_ids = fields.One2many("svc.apontamento", "ordem_id", "Apontamentos", editable=True)
    anexo_ids = fields.One2many("svc.anexo", "ordem_id", "Anexos", editable=True)
    notificacao_ids = fields.One2many("svc.notificacao", "ordem_id", "Mensagens", editable=True)
    desconto_peca = fields.Numeric("Desconto de peças (%)", digits=(8, 4), default=0)
    desconto_servico = fields.Numeric("Desconto de serviços (%)", digits=(8, 4), default=0)
    observacao_pecas = fields.Text("Observação das peças e serviços")
    observacao = fields.Text("Observação geral")
    forma_pagamento_id = fields.Many2one("pgto.forma", "Espécie", check_company=True)
    condicao_id = fields.Many2one("pgto.condicao", "Parcelamento", check_company=True)
    valor_entrada = fields.Monetary("Entrada", default=0)
    recado_caixa = fields.Text("Recado para o caixa")
    venda_id = fields.Many2one("venda.pedido", "Pedido", check_company=True)
    movimento_id = fields.Many2one("fin.movimento", "Fatura", check_company=True)
    tem_peca = fields.Boolean("Tem peça")
    tem_servico = fields.Boolean("Tem serviço")
    orcamento_enviado = fields.Boolean("Orçamento enviado")
    estoque_baixado = fields.Boolean("Estoque baixado")
    equipamento_inativado = fields.Boolean("Equipamento inativado")
    subtotal_peca = fields.Monetary("Subtotal de peças", readonly=True, compute=lambda rec: _totais(rec)["subtotal_peca"],
                                    depends=("item_ids", "desconto_peca"))
    total_peca = fields.Monetary("Total de peças", readonly=True, compute=lambda rec: _totais(rec)["total_peca"],
                                 depends=("item_ids", "desconto_peca"))
    subtotal_servico = fields.Monetary("Subtotal de serviços", readonly=True,
                                       compute=lambda rec: _totais(rec)["subtotal_servico"],
                                       depends=("item_ids", "desconto_servico"))
    total_servico = fields.Monetary("Total de serviços", readonly=True, compute=lambda rec: _totais(rec)["total_servico"],
                                    depends=("item_ids", "desconto_servico"))
    total = fields.Monetary("Total geral", readonly=True, compute=lambda rec: _totais(rec)["total"],
                            depends=("item_ids", "desconto_peca", "desconto_servico"))
    credito_limite = fields.Monetary("Limite de crédito", readonly=True, compute=lambda rec: _credito(rec, "limite_credito"),
                                     depends=("parceiro_id",))
    credito_restante = fields.Monetary("Crédito restante", readonly=True,
                                       compute=lambda rec: _credito(rec, "credito_restante"), depends=("parceiro_id",))
    situacao_credito = fields.Char("Situação do crédito", readonly=True, compute=lambda rec: _situacao_credito(rec),
                                   depends=("parceiro_id",))

    @staticmethod
    def atributos_defs(env, values):
        from .servico import definicoes_do_tipo

        ativo = env["svc.ativo"].browse([values["ativo_id"]]) if values.get("ativo_id") else None
        return definicoes_do_tipo(env, ativo.tipo_id if ativo else None)

    @computed("nome")
    def _compute_display_name(self):
        for r in self:
            r.display_name = r.nome or "OS sem número"


class Item(_Empresa):
    _name = "svc.item"
    _description = "Item da OS"
    _order = "sequencia, id"
    _rec_name = "descricao"
    _embedded = True
    _sync_pai = ('svc.ordem', 'ordem_id')                # a linha viaja no evento do pai

    ordem_id = fields.Many2one("svc.ordem", "OS", required=True)
    sequencia = fields.Integer("Ordem", default=10)
    tipo = fields.Selection(TIPOS_ITEM, "Tipo", required=True, default="peca")
    produto_id = fields.Many2one("core.produto", "Produto", check_company=True)
    codigo = fields.Char(
        "Código", help="Código do sistema, de barras, da empresa, do fornecedor ou o original.")
    descricao = fields.Char("Descrição")
    quantidade = fields.Numeric("Quantidade", digits=(16, 4), default=0)
    preco_unitario = fields.Numeric("Valor unitário", digits=(18, 6), default=0)
    desconto = fields.Numeric("Desconto %", digits=(8, 4), default=0)
    subtotal = fields.Monetary("Total")
    localizacao = fields.Char("Localização")
    comissao_percentual = fields.Numeric("Comissão %", digits=(8, 4), default=0)
    comissao_valor = fields.Monetary("Comissão", default=0)
    conta_id = fields.Many2one("fin.conta", "Conta de receita", check_company=True)

    def unlink(self) -> None:
        pais = []
        for r in self:
            ordem = self.env["svc.ordem"].browse([r.ordem_id]) if r.ordem_id else None
            if ordem and ordem.estado != "aberta":
                raise ValueError("A OS fechada ou cancelada não aceita alteração de item. Reabra primeiro.")
            pais.append(r.ordem_id)
        super().unlink()
        for pid in pais:
            if pid:
                marcar_movimento(self.env, pid)


class OrdemCheck(_Empresa):
    _name = "svc.ordem_check"
    _description = "Checklist da OS"
    _order = "grupo, descricao"
    _rec_name = "descricao"
    _embedded = True
    _sync_pai = ('svc.ordem', 'ordem_id')                # a linha viaja no evento do pai

    ordem_id = fields.Many2one("svc.ordem", "OS", required=True)
    checklist_id = fields.Many2one("svc.checklist", "Item do checklist", check_company=True)
    descricao = fields.Char("Descrição", required=True)
    grupo = fields.Char("Grupo")
    feito = fields.Boolean("Feito")


def _dinheiro(v) -> Decimal:
    return Decimal(str(v or 0)).quantize(Decimal("0.01"), ROUND_HALF_UP)


def _totais(rec) -> dict:
    peca = servico = Decimal("0")
    if rec.id:
        for it in rec.env["svc.item"].search(Filter.eq("ordem_id", rec.id)):
            bruto = Decimal(str(it.subtotal or 0))
            if it.tipo == "servico":
                servico += bruto
            else:
                peca += bruto
    dp = Decimal(str(rec.desconto_peca or 0)) / Decimal("100")
    ds = Decimal(str(rec.desconto_servico or 0)) / Decimal("100")
    total_peca = _dinheiro(peca * (Decimal("1") - dp))
    total_servico = _dinheiro(servico * (Decimal("1") - ds))
    return {
        "subtotal_peca": _dinheiro(peca), "total_peca": total_peca,
        "subtotal_servico": _dinheiro(servico), "total_servico": total_servico,
        "total": _dinheiro(total_peca + total_servico),
    }


def _credito_do_cliente(rec) -> dict | None:
    """Limite, crédito restante e situação do cliente da OS, lidos uma vez só por cliente.

    Os três campos de crédito são calculados para cada OS da lista; sem guardar, cada OS abria o cadastro do cliente
    três vezes (e o cadastro calcula as duplicatas em aberto), o que deixava a lista de atendimentos com segundos de
    espera. A memória vive no ``env`` da requisição: um ``env`` novo (outra tela) lê de novo.
    """
    if not rec.parceiro_id:
        return None
    memoria = getattr(rec.env, "_svc_credito_cliente", None)
    if memoria is None:
        memoria = {}
        rec.env._svc_credito_cliente = memoria
    chave = rec.parceiro_id
    if chave not in memoria:
        pessoa = rec.env["core.parceiro"].browse([rec.parceiro_id])
        memoria[chave] = ({"limite_credito": getattr(pessoa, "limite_credito", None),
                           "credito_restante": getattr(pessoa, "credito_restante", None),
                           "situacao_credito": getattr(pessoa, "situacao_credito", None)} if pessoa else None)
    return memoria[chave]


def _credito(rec, campo: str):
    dados = _credito_do_cliente(rec)
    if not dados:
        return Decimal("0.00")
    return _dinheiro(dados.get(campo))


def _situacao_credito(rec) -> str:
    dados = _credito_do_cliente(rec)
    return (dados.get("situacao_credito") or "") if dados else ""


def marcar_movimento(env, ordem_id) -> None:
    """A consulta filtra só peças ou só serviços por estas marcas."""
    peca = servico = False
    for it in env["svc.item"].search(Filter.eq("ordem_id", ordem_id)):
        peca = peca or it.tipo != "servico"
        servico = servico or it.tipo == "servico"
    ordem = env["svc.ordem"].browse([ordem_id])
    if not ordem:
        return
    if bool(ordem.tem_peca) == peca and bool(ordem.tem_servico) == servico:
        return
    ordem.write({"tem_peca": peca, "tem_servico": servico})


def _ramo_da_empresa(env) -> str:
    from .servico import ramo

    return ramo(env)


def _km_hook(model, vals, rec):
    if not vals.get("data") and not (rec and rec.data):
        import datetime as dt

        vals["data"] = dt.date.today()
    return vals


def _ordem_hook(model, vals, rec):
    from .servico import preparar_ordem

    return preparar_ordem(model, vals, rec)


def _item_hook(model, vals, rec):
    from .servico import preparar_item

    return preparar_item(model, vals, rec)


def _ativo_hook(model, vals, rec):
    from .servico import preparar_ativo

    return preparar_ativo(model, vals, rec)


def _agenda_hook(model, vals, rec):
    from .agenda import preparar_agendamento

    return preparar_agendamento(model, vals, rec)


def _tecnico_hook(model, vals, rec):
    from .execucao import preparar_tecnico

    return preparar_tecnico(model, vals, rec)


def _apontamento_hook(model, vals, rec):
    from .execucao import preparar_apontamento

    return preparar_apontamento(model, vals, rec)


def _papel_hook(model, vals, rec):
    from .acesso import preparar_papel

    return preparar_papel(model, vals, rec)


Ordem._vals_hooks.append(_ordem_hook)
Papel._vals_hooks.append(_papel_hook)
OrdemTecnico._vals_hooks.append(_tecnico_hook)
Apontamento._vals_hooks.append(_apontamento_hook)
Agendamento._vals_hooks.append(_agenda_hook)
Ativo._vals_hooks.append(_ativo_hook)
Item._vals_hooks.append(_item_hook)


def _preco_do_tipo(rec):
    from decimal import Decimal

    if not getattr(rec, "tipo_id", None):
        return Decimal("0")
    tipo = rec.env["svc.tipo"].browse([rec.tipo_id])
    return (tipo.preco if tipo else None) or Decimal("0")


def _apos_criar_atendimento(records, action) -> None:
    """Salão e barbearia: a comanda nova nasce com a linha do serviço (preço e comissão padrão do cadastro)."""
    if action != "criado" or not records or records._name != "svc.ordem":
        return
    from .servico import item_padrao_do_servico

    for o in records:
        item_padrao_do_servico(records.env, o)


if _apos_criar_atendimento not in post_write_hooks:
    post_write_hooks.append(_apos_criar_atendimento)


def _tipo_comissao_hook(model, vals, rec):
    """Comissão padrão do serviço: no salão e na barbearia só o gerente ou o administrador altera."""
    from .acesso import conferir_comissao

    if "comissao_percentual" in vals:
        conferir_comissao(model.env, vals, rec, ("comissao_percentual",))
    return vals


Tipo._vals_hooks.append(_tipo_comissao_hook)


def _parceiro_comissao_hook(model, vals, rec):
    """Comissão do funcionário (cadastro): no salão e na barbearia só o gerente ou o administrador altera."""
    from .acesso import CAMPOS_COMISSAO_PARCEIRO, conferir_comissao

    if any(c in vals for c in CAMPOS_COMISSAO_PARCEIRO):
        conferir_comissao(model.env, vals, rec, CAMPOS_COMISSAO_PARCEIRO)
    return vals


def _ligar_hook_parceiro() -> None:
    from mooduo.orm import registry

    try:
        Parceiro = registry.get("core.parceiro")
    except KeyError:                       # Serviços sem o cadastro de pessoas: nada a travar
        return
    if _parceiro_comissao_hook not in Parceiro._vals_hooks:
        Parceiro._vals_hooks.append(_parceiro_comissao_hook)


_ligar_hook_parceiro()


def _atendimentos_do_cliente(rec) -> int:
    """Quantos atendimentos (comandas ou OS) a pessoa já teve; o botão da ficha da cliente."""
    if not rec.id or "svc.ordem" not in rec.env:
        return 0
    return rec.env["svc.ordem"].search_count(Filter.eq("parceiro_id", rec.id))


def _campos_ficha_do_parceiro() -> None:
    """Ficha da cliente do salão e da barbearia, no cadastro de pessoas: anamnese, alergias e preferências."""
    from mooduo.orm import registry

    try:
        Parceiro = registry.get("core.parceiro")
    except KeyError:
        return
    novos = {
        "salao_anamnese": fields.Text("Anamnese", help="Histórico de saúde e do cabelo/pele: o que a cliente já contou."),
        "salao_alergias": fields.Text("Alergias e cuidados", help="Alergias, sensibilidades e o que evitar."),
        "salao_preferencias": fields.Text("Preferências", help="Como gosta de ser atendida, produtos e profissional."),
        "atendimentos_qtd": fields.Integer("Atendimentos", readonly=True,
                                           compute=lambda rec: _atendimentos_do_cliente(rec)),
    }
    for nome, fld in novos.items():
        if nome not in Parceiro._fields:
            Parceiro._add_field(nome, fld)


_campos_ficha_do_parceiro()
VeiculoKm._vals_hooks.append(_km_hook)

_marcando = False


def _apos_gravar(records, action) -> None:
    global _marcando
    if _marcando or not records:
        return
    if records._name == "svc.item":
        ids = {r.ordem_id for r in records if r.ordem_id}
    elif records._name == "svc.ordem" and (action == "criado" or "item_ids" in getattr(records, "_touched", ())):
        ids = set(records.ids)
    else:
        ids = set()
    km_ids = []
    if records._name == "svc.ordem" and (
            action == "criado" or {"quilometragem", "veiculo_id", "data_entrada"} & set(getattr(records, "_touched", ()))):
        km_ids = list(records.ids)
    if not ids and not km_ids:
        return
    _marcando = True
    try:
        from .servico import registrar_km

        for pid in ids:
            if pid:
                marcar_movimento(records.env, pid)
        for pid in km_ids:
            if pid:
                registrar_km(records.env, pid)
    finally:
        _marcando = False


if _apos_gravar not in post_write_hooks:
    post_write_hooks.append(_apos_gravar)


def _apos_eventos(records, action) -> None:
    """Linha do tempo: a abertura e cada troca de situação da OS."""
    if not records or records._name != "svc.ordem":
        return
    from .servico import registrar_evento

    mudou = "situacao_id" in getattr(records, "_touched", ())
    if action != "criado" and not mudou:
        return
    for r in records:
        if action == "criado":
            registrar_evento(records.env, r.id, "abertura", f"OS {r.nome or ''} aberta".replace("  ", " "))
        if mudou or (action == "criado" and r.situacao_id):
            sit = records.env["svc.situacao"].browse([r.situacao_id]) if r.situacao_id else None
            if sit:
                registrar_evento(records.env, r.id, "situacao", f"Situação: {sit.nome}")
                if action != "criado" or sit.notifica_cliente:
                    from .mensagens import avisar_situacao

                    avisar_situacao(records.env, r, sit)
                from .servico import concluir_automatico

                concluir_automatico(records.env, records.env["svc.ordem"].browse([r.id]), sit)


def _apos_apontamento(records, action) -> None:
    """Depois de apontar: atualiza Horas e Tempo gasto da OS."""
    if not records or records._name != "svc.apontamento":
        return
    from .execucao import atualizar_horas

    for ordem_id in {r.ordem_id for r in records if r.ordem_id}:
        atualizar_horas(records.env, ordem_id)


if _apos_apontamento not in post_write_hooks:
    post_write_hooks.append(_apos_apontamento)

if _apos_eventos not in post_write_hooks:
    post_write_hooks.append(_apos_eventos)


# Funcionário da OS e técnico do apontamento nascem com o usuário logado (pessoa ligada, ativa e funcionária).
# O agendamento fica de fora: o técnico ali é quem executa, e a regra de choque de horário não pode pegar a recepção.
from mooduo.addons.mooduo_core.usuario_padrao import usar_usuario_logado  # noqa: E402

usar_usuario_logado(Ordem, "funcionario_id", "funcionario")
usar_usuario_logado(Apontamento, "tecnico_id", "funcionario")
