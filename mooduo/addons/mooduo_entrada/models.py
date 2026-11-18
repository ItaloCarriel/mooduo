"""mooduo_entrada — entrada de mercadoria por NF-e (estoque mínimo, nota de entrada, parcelas e conferência)."""

from __future__ import annotations

from decimal import Decimal

from mooduo.orm import Model, fields

ESTADOS_NOTA = [("rascunho", "Em conferência dos itens"), ("confirmada", "Confirmada"), ("estornada", "Estornada"),
                ("cancelada", "Cancelada")]
ESTADOS_CONFERENCIA = [("aberta", "Aberta"), ("conferida", "Conferida"), ("devolvida", "Devolvida"),
                       ("estornada", "Estornada"), ("cancelada", "Cancelada")]


class _Empresa(Model):
    _company_scoped = True
    company_id = fields.Many2one("core.company", "Empresa", required=True)


class Ponto(_Empresa):
    _name = "estoque.ponto"
    _description = "Ponto de estoque"
    _order = "nome"
    nome = fields.Char("Nome", required=True)
    padrao = fields.Boolean("Padrão")
    ativo = fields.Boolean("Ativo", default=True)


class Movimento(_Empresa):
    _name = "estoque.movimento"
    _description = "Movimento de estoque"
    _order = "criado_em desc"
    _rec_name = "origem"
    ponto_id = fields.Many2one("estoque.ponto", "Ponto de estoque", required=True)
    produto_id = fields.Many2one("core.produto", "Produto", required=True)
    tipo = fields.Selection([("entrada", "Entrada"), ("saida", "Saída"), ("estorno", "Estorno")], "Tipo", required=True)
    quantidade = fields.Numeric("Quantidade", digits=(16, 4), required=True)
    custo_unitario = fields.Numeric("Custo unitário", digits=(16, 6))
    lote = fields.Char("Lote")
    fabricacao = fields.Date("Fabricação")
    validade = fields.Date("Validade")
    origem = fields.Char("Origem", required=True)
    origem_id = fields.UUID("Documento de origem")
    chave = fields.Char("Chave da NF-e")
    estornado_de = fields.UUID("Estorna o movimento")
    criado_em = fields.Datetime("Criado em")


class Nota(_Empresa):
    _name = "entrada.nota"
    _description = "Nota de entrada"
    _order = "emissao desc"
    _rec_name = "numero"
    documento_id = fields.UUID("Documento recebido")
    chave = fields.Char("Chave de acesso", required=True)
    numero = fields.Char("Número")
    serie = fields.Char("Série")
    emissao = fields.Datetime("Emissão")
    natureza_xml = fields.Char("Natureza (XML)")
    cfop_xml = fields.Char("CFOP do fornecedor")
    emit_cnpj = fields.Char("CNPJ/CPF do emitente")
    emit_nome = fields.Char("Razão social do emitente")
    emit_fantasia = fields.Char("Fantasia do emitente")
    emit_ie = fields.Char("Inscrição estadual do emitente")
    emit_endereco = fields.Char("Endereço do emitente")
    emit_fone = fields.Char("Telefone do emitente")
    fornecedor_id = fields.Many2one("core.parceiro", "Fornecedor")
    totais = fields.Json("Totais")
    duplicatas = fields.Json("Duplicatas")
    pagamentos = fields.Json("Pagamentos")
    transporte = fields.Json("Transporte")
    xml = fields.Text("XML")
    cfop_entrada = fields.Char("CFOP de entrada")
    natureza_entrada = fields.Char("Natureza da entrada")
    tipo_nota = fields.Char("Tipo da NF-e")
    forma_pgto_sped = fields.Char("Forma de pagamento (SPED)")
    data_entrega = fields.Date("Data de entrega")
    responsavel = fields.Char("Responsável")
    tipo_conta = fields.Char("Tipo da conta a pagar")
    grupo_despesa = fields.Char("Grupo de despesa")
    subgrupo_despesa = fields.Char("Subgrupo de despesa")
    ponto_id = fields.Many2one("estoque.ponto", "Ponto de estoque")
    rateio_frete_modo = fields.Selection([("valor", "Em valor"), ("percentual", "Em percentual")], "Rateio do frete",
                                         default="valor")
    rateio_frete = fields.Numeric("Frete a ratear", digits=(14, 4), default=Decimal("0"))
    rateio_outras_modo = fields.Selection([("valor", "Em valor"), ("percentual", "Em percentual")],
                                          "Rateio de outras despesas", default="valor")
    rateio_outras = fields.Numeric("Outras despesas a ratear", digits=(14, 4), default=Decimal("0"))
    atualizar_cadastro = fields.Boolean("Atualizar o cadastro do produto")
    atualizar_ncm = fields.Boolean("Atualizar o NCM")
    atualizar_cest = fields.Boolean("Atualizar o CEST")
    atualizar_precos = fields.Boolean("Atualizar custo e preço")
    fatura_adiada = fields.Boolean("Deixar a fatura para depois")
    compra_id = fields.Many2one("compra.pedido", "Pedido de compra", check_company=True)
    movimento_id = fields.Many2one("fin.movimento", "Fatura", check_company=True)
    estado = fields.Selection(ESTADOS_NOTA, "Situação", default="rascunho")
    criado_em = fields.Datetime("Criado em")
    confirmado_em = fields.Datetime("Confirmado em")


class Item(_Empresa):
    _name = "entrada.item"
    _description = "Item da nota de entrada"
    _order = "n"
    _rec_name = "descricao"
    nota_id = fields.Many2one("entrada.nota", "Nota", required=True)
    n = fields.Integer("Item", required=True)
    codigo_fornecedor = fields.Char("Código no fornecedor")
    gtin = fields.Char("Código de barras")
    descricao = fields.Char("Descrição")
    ncm = fields.Char("NCM")
    cest = fields.Char("CEST")
    cfop_xml = fields.Char("CFOP do fornecedor")
    cfop_entrada = fields.Char("CFOP de entrada")
    origem = fields.Char("Origem")
    unidade = fields.Char("Unidade")
    qtd_comprada = fields.Numeric("Quantidade comprada", digits=(16, 4), default=Decimal("0"))
    valor_unitario = fields.Numeric("Valor de compra", digits=(18, 6), default=Decimal("0"))
    valor_total = fields.Numeric("Valor total", digits=(14, 2), default=Decimal("0"))
    desconto = fields.Numeric("Desconto", digits=(14, 2), default=Decimal("0"))
    produto_id = fields.Many2one("core.produto", "Produto")
    conversao = fields.Selection([("nenhuma", "Sem conversão"), ("multiplicar", "Embalagem com vários")], "Conversão",
                                 default="nenhuma")
    qtd_embalagem = fields.Numeric("Quantidade da embalagem", digits=(16, 4), default=Decimal("1"))
    qtd_estoque = fields.Numeric("Quantidade que entra no estoque", digits=(16, 4), default=Decimal("0"))
    preco_recalculado = fields.Boolean("Preço recalculado")
    custo_unitario = fields.Numeric("Custo unitário", digits=(18, 6))
    varejo_atual = fields.Numeric("Varejo atual", digits=(14, 2))
    varejo_sugerido = fields.Numeric("Varejo sugerido", digits=(14, 2))
    atacado_atual = fields.Numeric("Atacado atual", digits=(14, 2))
    atacado_sugerido = fields.Numeric("Atacado sugerido", digits=(14, 2))
    frete_rateado = fields.Numeric("Frete rateado", digits=(14, 2), default=Decimal("0"))
    outras_rateado = fields.Numeric("Outras despesas rateadas", digits=(14, 2), default=Decimal("0"))
    impostos = fields.Json("Impostos")
    adicionais = fields.Json("Dados adicionais")


class Parcela(_Empresa):
    _name = "entrada.parcela"
    _description = "Conta a pagar (parcela)"
    _order = "vencimento"
    _rec_name = "numero"
    nota_id = fields.Many2one("entrada.nota", "Nota")
    chave = fields.Char("Chave da NF-e", required=True)
    numero = fields.Char("Parcela", required=True)
    vencimento = fields.Date("Vencimento")
    valor = fields.Numeric("Valor", digits=(14, 2), required=True)
    fornecedor_id = fields.Many2one("core.parceiro", "Fornecedor")
    grupo_despesa = fields.Char("Grupo de despesa")
    subgrupo_despesa = fields.Char("Subgrupo de despesa")
    tipo_conta = fields.Char("Tipo da conta")
    situacao = fields.Selection([("aberta", "Aberta"), ("paga", "Paga"), ("cancelada", "Cancelada")], "Situação",
                                default="aberta")
    criado_em = fields.Datetime("Criado em")


class Conferencia(_Empresa):
    _name = "entrada.conferencia"
    _description = "Conferência da nota"
    _order = "criado_em desc"
    _rec_name = "numero"
    nota_id = fields.Many2one("entrada.nota", "Nota", required=True)
    chave = fields.Char("Chave", required=True)
    numero = fields.Char("Número")
    fornecedor_nome = fields.Char("Fornecedor")
    estado = fields.Selection(ESTADOS_CONFERENCIA, "Situação", default="aberta")
    responsavel = fields.Char("Responsável")
    criado_em = fields.Datetime("Criada em")
    conferida_em = fields.Datetime("Conferida em")


class ConferenciaItem(_Empresa):
    _name = "entrada.conferencia_item"
    _description = "Item da conferência"
    _order = "codigo"
    _rec_name = "descricao"
    conferencia_id = fields.Many2one("entrada.conferencia", "Conferência", required=True)
    item_id = fields.Many2one("entrada.item", "Item da nota", required=True)
    codigo = fields.Char("Código")
    descricao = fields.Char("Descrição")
    unidade = fields.Char("Unidade")
    qtd_nota = fields.Numeric("Quantidade da NF-e", digits=(16, 4), required=True)
    qtd_contada = fields.Numeric("Quantidade contada", digits=(16, 4))
