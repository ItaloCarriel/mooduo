"""Restaurante: cardápio, modificadores, mesas e comanda.

O preço e os modificadores escolhidos ficam gravados na linha da comanda (snapshot):
mudar o cardápio depois não altera o que já foi pedido.
"""

from __future__ import annotations

from mooduo.orm import Model, fields

TIPOS_COMANDA = [("salao", "Salão"), ("retirada", "Retirada"), ("delivery", "Delivery")]
ESTADOS_COMANDA = [("aberta", "Aberta"), ("fechada", "Fechada"), ("cancelada", "Cancelada")]
ESTADOS_ITEM = [("novo", "Novo"), ("enviado", "Enviado à cozinha"), ("preparando", "Preparando"),
                ("pronto", "Pronto"), ("entregue", "Entregue"), ("cancelado", "Cancelado")]
FORMAS_PAGAMENTO = [("dinheiro", "Dinheiro"), ("cartao_credito", "Cartão de crédito"),
                    ("cartao_debito", "Cartão de débito"), ("pix", "Pix"), ("online", "Pago online (aplicativo)")]
ESTADOS_PAGAMENTO = [("pendente", "Pendente"), ("pago", "Pago"), ("cancelado", "Cancelado")]
ESTACOES = [("cozinha", "Cozinha"), ("bar", "Bar"), ("sobremesa", "Sobremesa"), ("nenhuma", "Sem estação")]
REGRAS_MEIO = [("maior", "Preço do sabor mais caro"), ("media", "Média dos dois sabores")]


class _Empresa(Model):
    _company_scoped = True
    company_id = fields.Many2one("core.company", "Empresa", required=True)


class Categoria(_Empresa):
    _name = "rest.categoria"
    _description = "Categoria do cardápio"
    _order = "sequencia, nome"
    _rec_name = "nome"

    nome = fields.Char("Categoria", required=True)
    sequencia = fields.Integer("Ordem", default=10)
    ativo = fields.Boolean("Ativo", default=True)
    categoria_catalogo_id = fields.Many2one("catalogo.categoria", "Categoria do catálogo",
                                            help="O cardápio usa as categorias do catálogo (nome, ordem e foto).")


class Area(_Empresa):
    """Parte do salão onde ficam as mesas: Salão principal, Varanda, Área externa, Mezanino…"""

    _name = "rest.area"
    _description = "Área do salão"
    _order = "sequencia, nome"
    _rec_name = "nome"

    nome = fields.Char("Área", required=True)
    sequencia = fields.Integer("Ordem", default=10)
    ativo = fields.Boolean("Ativo", default=True)


class GrupoModificador(_Empresa):
    """Ex.: "Ponto da carne" (escolha 1) ou "Adicionais" (até 3)."""

    _name = "rest.grupo_mod"
    _description = "Grupo de modificadores"
    _order = "nome"
    _rec_name = "nome"

    nome = fields.Char("Grupo", required=True)
    minimo = fields.Integer("Mínimo de escolhas", default=0, help="0: o grupo é opcional.")
    maximo = fields.Integer("Máximo de escolhas", default=1, help="0: sem limite.")
    ativo = fields.Boolean("Ativo", default=True)
    modificador_ids = fields.One2many("rest.modificador", "grupo_id", "Opções", editable=True)


class Modificador(_Empresa):
    _name = "rest.modificador"
    _description = "Modificador"
    _order = "sequencia, nome"
    _rec_name = "nome"
    _embedded = True

    grupo_id = fields.Many2one("rest.grupo_mod", "Grupo", required=True)
    sequencia = fields.Integer("Ordem", default=10)
    nome = fields.Char("Opção", required=True)
    preco_extra = fields.Monetary("Preço extra", default=0)
    ativo = fields.Boolean("Ativo", default=True)


class ItemCardapio(_Empresa):
    _name = "rest.item"
    _description = "Item do cardápio"
    _order = "categoria_id, nome"
    _rec_name = "nome"

    nome = fields.Char("Item", required=True)
    categoria_id = fields.Many2one("rest.categoria", "Categoria", check_company=True)
    produto_id = fields.Many2one("core.produto", "Produto do catálogo", check_company=True,
                                 help="O prato nasce do produto de venda cadastrado no catálogo: nome, preço, categoria e foto vêm de lá, "
                                      "e a baixa de estoque e o fiscal também.")
    descricao = fields.Text("Descrição")
    codigo_ifood = fields.Char("Código no iFood", help="O código do item (codPDV) no catálogo do iFood. O pedido do iFood usa para achar o prato.")
    codigo_dmuch = fields.Char("Código na Delivery Much", help="O ID ERP do produto na Delivery Much (o franqueado da cidade cadastra). "
                                                               "O pedido da Delivery Much usa para achar o prato.")
    preco = fields.Monetary("Preço", required=True, default=0)
    estacao = fields.Selection(ESTACOES, "Estação de preparo", required=True, default="cozinha")
    disponivel = fields.Boolean("Disponível", default=True, help="Desmarque quando acabar o ingrediente.")
    hora_inicio = fields.Char("Disponível a partir de", help="HH:MM. Vazio: o dia todo.")
    hora_fim = fields.Char("Disponível até", help="HH:MM. Vazio: o dia todo.")
    ativo = fields.Boolean("Ativo", default=True)
    # ficha do prato: o que o cliente vê, o que a cozinha segue
    ingredientes = fields.Text("Ingredientes", help="Aparece para o cliente no cardápio.")
    porcao = fields.Char("Porção", help="Ex.: serve 2 pessoas, 350 g, 500 ml.")
    calorias = fields.Integer("Calorias (kcal)")
    # tabela nutricional por porção; em branco = não informado
    carboidratos = fields.Float("Carboidratos (g)")
    acucares_totais = fields.Float("Açúcares totais (g)")
    proteinas = fields.Float("Proteínas (g)")
    gorduras_totais = fields.Float("Gorduras totais (g)")
    gorduras_saturadas = fields.Float("Gorduras saturadas (g)")
    fibras = fields.Float("Fibras (g)")
    sodio = fields.Integer("Sódio (mg)")
    tempo_preparo = fields.Integer("Tempo de preparo (min)", help="Aparece para o cliente e para a cozinha.")
    preparo_pre = fields.Text("Pré-preparo", help="O que deixar pronto antes do serviço (mise en place). Só a cozinha vê.")
    preparo = fields.Text("Modo de preparo", help="Passo a passo. Só a cozinha vê, na tela da cozinha.")
    preparo_montagem = fields.Text("Montagem do prato", help="Como empratar e finalizar. Só a cozinha vê.")
    contem_gluten = fields.Boolean("Glúten")
    contem_lactose = fields.Boolean("Lactose")
    contem_ovo = fields.Boolean("Ovo")
    contem_amendoim = fields.Boolean("Amendoim")
    contem_castanhas = fields.Boolean("Castanhas")
    contem_soja = fields.Boolean("Soja")
    contem_peixe = fields.Boolean("Peixe")
    contem_frutos_mar = fields.Boolean("Frutos do mar")
    vegetariano = fields.Boolean("Vegetariano")
    vegano = fields.Boolean("Vegano")
    sem_gluten = fields.Boolean("Sem glúten")
    sem_lactose = fields.Boolean("Sem lactose")
    picante = fields.Boolean("Picante")
    alcool = fields.Boolean("Contém álcool", help="Aparece com o aviso de +18.")
    tem_foto = fields.Boolean("Tem foto", readonly=False, help="Marcado sozinho quando a foto principal é enviada.")
    tem_foto_preparo = fields.Boolean("Tem foto da montagem")
    n_fotos = fields.Integer("Fotos no cardápio", default=0)
    grupo_ids = fields.One2many("rest.item_grupo", "item_id", "Grupos de modificadores", editable=True)
    # pizza: cada sabor é um item; o tamanho define o preço; meio a meio junta dois sabores no mesmo tamanho
    pizza = fields.Boolean("É pizza", help="Marque para o prato ser um sabor de pizza (tamanhos e meio a meio).")
    meio_a_meio = fields.Boolean("Aceita meio a meio", help="O cliente pode pedir este sabor dividido com outro.")
    regra_meio = fields.Selection(REGRAS_MEIO, "Preço do meio a meio", default="maior",
                                  help="Como se cobra a pizza meio a meio: pelo sabor mais caro ou pela média dos dois.")
    tamanho_ids = fields.One2many("rest.item_tamanho", "item_id", "Tamanhos", editable=True)


class ItemTamanho(_Empresa):
    """Tamanho de pizza com preço próprio. Sem tamanho cadastrado, vale o preço base do item."""

    _name = "rest.item_tamanho"
    _description = "Tamanho do item"
    _order = "sequencia, id"
    _embedded = True

    item_id = fields.Many2one("rest.item", "Item", required=True)
    sequencia = fields.Integer("Ordem", default=10)
    nome = fields.Char("Tamanho", required=True, help="Ex.: Individual, Média, Grande.")
    preco = fields.Monetary("Preço", required=True, default=0)


class Promocao(_Empresa):
    """Promoção que passa na tela de descanso do cardápio do cliente. Sem imagem, aparece só o texto."""

    _name = "rest.promocao"
    _description = "Promoção da tela de descanso"
    _order = "sequencia, titulo"
    _rec_name = "titulo"

    titulo = fields.Char("Título", required=True, help="Ex.: Rodízio de pizza de terça-feira.")
    texto = fields.Text("Texto", help="Aparece sobre a imagem, na tela de descanso.")
    imagem = fields.Binary("Imagem", help="Foto ou banner. Use uma imagem na horizontal, de pelo menos 1280 px.")
    sequencia = fields.Integer("Ordem", default=10)
    ativo = fields.Boolean("Ativa", default=True)
    valido_ate = fields.Date("Válida até", help="Vazio: sem data para acabar.")


class ItemMidia(_Empresa):
    """As fotos do prato ficam à parte para a consulta do cardápio não carregar imagem nenhuma."""

    _name = "rest.item_midia"
    _description = "Fotos do item do cardápio"
    _rec_name = "id"

    item_id = fields.Many2one("rest.item", "Item", required=True)
    imagem = fields.Binary("Foto principal")
    imagem2 = fields.Binary("Foto 2")
    imagem3 = fields.Binary("Foto 3")
    preparo = fields.Binary("Foto da montagem (cozinha)")
    miniatura = fields.Binary("Miniatura da foto principal")
    atualizado_em = fields.Datetime("Atualizado em")


class ItemGrupo(_Empresa):
    _name = "rest.item_grupo"
    _description = "Grupo de modificadores do item"
    _order = "sequencia, id"
    _embedded = True

    item_id = fields.Many2one("rest.item", "Item", required=True)
    grupo_id = fields.Many2one("rest.grupo_mod", "Grupo", required=True, check_company=True)
    sequencia = fields.Integer("Ordem", default=10)


class Mesa(_Empresa):
    _name = "rest.mesa"
    _description = "Mesa"
    _order = "nome"
    _rec_name = "nome"

    nome = fields.Char("Mesa", required=True)
    area_id = fields.Many2one("rest.area", "Área do salão", check_company=True,
                              help="Onde a mesa fica: Salão, Varanda, Área externa… O mapa mostra cada área separada.")
    lugares = fields.Integer("Lugares", default=4)
    coluna = fields.Integer("Coluna no mapa", default=0, help="0: o sistema posiciona pela ordem do nome.")
    linha = fields.Integer("Linha no mapa", default=0, help="0: o sistema posiciona pela ordem do nome.")
    token = fields.Char("Código do QR", help="Vai no QR da mesa. Gerar outro invalida o QR impresso.")
    chamado_em = fields.Datetime("Chamado em", help="O cliente chamou o garçom ou pediu a conta pelo QR.")
    chamado_motivo = fields.Char("Motivo do chamado")
    ativo = fields.Boolean("Ativo", default=True)


class Comanda(_Empresa):
    _name = "rest.comanda"
    _description = "Comanda"
    _order = "aberta_em desc, nome"
    _rec_name = "nome"

    nome = fields.Char("Número")
    tipo = fields.Selection(TIPOS_COMANDA, "Tipo", required=True, default="salao")
    mesa_id = fields.Many2one("rest.mesa", "Mesa", check_company=True)
    cliente_nome = fields.Char("Cliente")
    estado = fields.Selection(ESTADOS_COMANDA, "Situação", required=True, default="aberta")
    client_request_id = fields.Char("Chave do terminal", help="Evita duplicar a comanda quando o terminal reenvia.")
    aberta_em = fields.Datetime("Aberta em")
    fechada_em = fields.Datetime("Fechada em")
    motivo_cancelamento = fields.Text("Motivo do cancelamento")
    observacao = fields.Text("Observação")
    total = fields.Monetary("Total", default=0)       # calculado pelo serviço; somente leitura na tela
    taxa_servico_pct = fields.Numeric("Taxa de serviço (%)", digits=(5, 2),
                                      help="Vazio: a comanda de salão usa a taxa da empresa. 0: o cliente recusou.")
    item_ids = fields.One2many("rest.comanda_item", "comanda_id", "Itens", editable=True)
    pagamento_ids = fields.One2many("rest.pagamento", "comanda_id", "Pagamentos", editable=True)
    consumidor_cpf = fields.Char("CPF/CNPJ na nota", help="Opcional. Vazio: consumidor não identificado.")
    venda_id = fields.Many2one("venda.pedido", "Pedido", check_company=True)
    movimento_id = fields.Many2one("fin.movimento", "Fatura", check_company=True)
    fiscal_obs = fields.Text("Situação fiscal", help="Último erro do faturamento ou da NFC-e. Vazio quando está tudo certo.")


class Pagamento(_Empresa):
    """Um pagamento da conta (a divisão cria vários). O Pix nasce pendente e vira pago pela confirmação do gateway."""

    _name = "rest.pagamento"
    _description = "Pagamento da comanda"
    _order = "criado_em, id"
    _rec_name = "pessoa"
    _embedded = True

    comanda_id = fields.Many2one("rest.comanda", "Comanda", required=True)
    forma = fields.Selection(FORMAS_PAGAMENTO, "Forma", required=True)
    valor = fields.Monetary("Valor", required=True, default=0)
    pessoa = fields.Char("Quem paga")
    estado = fields.Selection(ESTADOS_PAGAMENTO, "Situação", required=True, default="pendente")
    client_request_id = fields.Char("Chave do terminal")
    pix_id = fields.Char("Código no gateway")
    pix_copia_cola = fields.Text("Pix copia e cola")
    criado_em = fields.Datetime("Criado em")
    pago_em = fields.Datetime("Pago em")


class ComandaItem(_Empresa):
    _name = "rest.comanda_item"
    _description = "Item da comanda"
    _order = "sequencia, id"
    _rec_name = "descricao"
    _embedded = True

    comanda_id = fields.Many2one("rest.comanda", "Comanda", required=True)
    sequencia = fields.Integer("Ordem", default=10)
    item_id = fields.Many2one("rest.item", "Item do cardápio", check_company=True)
    descricao = fields.Char("Descrição", required=True)
    estacao = fields.Selection(ESTACOES, "Estação", required=True, default="cozinha")
    quantidade = fields.Numeric("Quantidade", digits=(16, 3), default=1)
    preco_unitario = fields.Monetary("Preço unitário", default=0)
    modificadores = fields.Json("Modificadores escolhidos")
    observacao = fields.Char("Observação")
    origem = fields.Selection([("equipe", "Equipe"), ("cliente", "Cliente pelo QR"), ("ifood", "iFood")], "Origem", required=True,
                              default="equipe")
    estado = fields.Selection(ESTADOS_ITEM, "Estado", required=True, default="novo")
    motivo_cancelamento = fields.Char("Motivo do cancelamento")
    enviado_em = fields.Datetime("Enviado em")
    subtotal = fields.Monetary("Total", default=0)


def _comanda_hook(model, vals, rec):
    from .servico import preparar_comanda

    return preparar_comanda(model, vals, rec)


def _mesa_hook(model, vals, rec):
    import secrets

    if not rec and not vals.get("token"):
        vals["token"] = secrets.token_urlsafe(16)
    return vals


Comanda._vals_hooks.append(_comanda_hook)
Mesa._vals_hooks.append(_mesa_hook)


ESTADOS_IFOOD = [("PLACED", "Novo"), ("CONFIRMED", "Confirmado"), ("READY_TO_PICKUP", "Pronto"), ("DISPATCHED", "Despachado"),
                 ("CONCLUDED", "Concluído"), ("CANCELLED", "Cancelado")]


class IfoodPedido(_Empresa):
    """O pedido do iFood e a comanda que ele gerou. O código do iFood é único por empresa (nada entra duas vezes)."""

    _name = "rest.ifood_pedido"
    _description = "Pedido do iFood"
    _order = "recebido_em desc"
    _rec_name = "display_id"

    canal = fields.Selection([("ifood", "iFood"), ("dmuch", "Delivery Much"), ("food99", "99Food")], "Canal", required=True, default="ifood")
    ifood_id = fields.Char("Código do pedido", required=True, help="Do iFood: o código do pedido. Da Delivery Much: dm: e o código interno.")
    display_id = fields.Char("Número", help="O número curto que a loja e o cliente veem.")
    comanda_id = fields.Many2one("rest.comanda", "Comanda", check_company=True)
    estado = fields.Selection(ESTADOS_IFOOD, "Situação no iFood", required=True, default="PLACED")
    tipo = fields.Selection([("DELIVERY", "Entrega"), ("TAKEOUT", "Retirada")], "Tipo", required=True, default="DELIVERY")
    entregue_por = fields.Char("Entrega feita por")
    cliente_nome = fields.Char("Cliente")
    telefone = fields.Char("Telefone")
    endereco = fields.Text("Endereço de entrega")
    observacao = fields.Text("Observação")
    total_itens = fields.Monetary("Itens", default=0)
    taxa_entrega = fields.Monetary("Taxa de entrega", default=0)
    beneficios = fields.Monetary("Cupons", default=0)
    total_ifood = fields.Monetary("Total do iFood", default=0)
    pago_online = fields.Monetary("Pago pelo aplicativo", default=0)
    a_cobrar = fields.Monetary("A cobrar na entrega", default=0)
    sem_codigo = fields.Integer("Itens sem código no cardápio", default=0)
    recebido_em = fields.Datetime("Recebido em")
    confirmar_ate = fields.Datetime("Confirmar até", help="O iFood cancela o pedido que não for confirmado em 8 minutos.")
    erro = fields.Text("Último erro")


class IfoodEvento(_Empresa):
    """Evento já tratado: o mesmo evento reenviado pelo iFood não faz nada de novo."""

    _name = "rest.ifood_evento"
    _description = "Evento do iFood tratado"
    _order = "recebido_em desc"
    _rec_name = "codigo"

    evento_id = fields.Char("Código do evento", required=True)
    codigo = fields.Char("Tipo")
    pedido_ifood = fields.Char("Pedido")
    recebido_em = fields.Datetime("Recebido em")


class TerminalOp(_Empresa):
    """Operação que o terminal (celular ou tablet) enviou. A chave é única: reenviar a mesma operação não repete nada."""

    _name = "rest.terminal_op"
    _description = "Operação do terminal"
    _order = "criado_em desc"
    _rec_name = "chave"

    chave = fields.Char("Chave", required=True)
    tipo = fields.Char("Tipo")
    ok = fields.Boolean("Aceita", default=True)
    erro = fields.Text("Motivo da recusa")
    criado_em = fields.Datetime("Recebida em")


from . import catalogo as _catalogo  # noqa: E402

_catalogo.instalar()   # o cardápio acompanha o catálogo
