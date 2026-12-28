"""Fatura e lançamento (account.move) e os pedidos que os geram.

No Odoo a venda faturada, a compra faturada e o lançamento manual são o mesmo
documento, ``account.move``. O tipo muda o papel:

* ``lancamento`` — partidas de débito e crédito (``entry``)
* ``venda`` — fatura de cliente (``out_invoice``)
* ``compra`` — fatura de fornecedor (``in_invoice``)
* ``devolucao_venda`` / ``devolucao_compra`` — estorno (``out_refund`` / ``in_refund``)

As linhas são ``account.move.line``. O pedido de venda e o de compra geram a
fatura e ficam ligados a ela, como ``sale.order`` e ``purchase.order``.
"""

from __future__ import annotations

from mooduo.orm.domain import Filter
from mooduo.orm import Model, computed, fields

TIPOS_DIARIO = [
    ("venda", "Vendas"),
    ("compra", "Compras"),
    ("geral", "Diversos"),
    ("caixa", "Caixa"),
    ("banco", "Banco"),
]

TIPOS_MOVIMENTO = [
    ("lancamento", "Lançamento contábil"),
    ("venda", "Fatura de cliente"),
    ("compra", "Fatura de fornecedor"),
    ("devolucao_venda", "Devolução de cliente"),
    ("devolucao_compra", "Devolução de fornecedor"),
]

ESTADOS_MOVIMENTO = [
    ("rascunho", "Rascunho"),
    ("lancado", "Lançado"),
    ("cancelado", "Cancelado"),
]

ESTADOS_PEDIDO = [
    ("rascunho", "Rascunho"),
    ("confirmado", "Confirmado"),
    ("faturado", "Faturado"),
    ("cancelado", "Cancelado"),
]

TIPOS_LINHA = [
    ("produto", "Item"),
    ("contrapartida", "Contrapartida"),
    ("imposto", "Imposto"),
    ("custo", "Custo"),
    ("lancamento", "Partida"),
    ("comissao", "Comissão"),
    ("secao", "Seção"),
    ("nota", "Nota"),
]


class _Empresa(Model):
    _company_scoped = True
    company_id = fields.Many2one("core.company", "Empresa", required=True)


class _Sincronizado(_Empresa):
    """Registro do financeiro que vai para a nuvem (linhas e parcelas viajam dentro da fatura)."""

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


TIPOS_CONTA_BANCARIA = [
    ("corrente", "Conta corrente"),
    ("poupanca", "Poupança"),
    ("pagamento", "Conta de pagamento"),
    ("caixa", "Caixa"),
]


class Banco(_Sincronizado):
    """Instituição financeira (código COMPE + nome)."""

    _name = "fin.banco"
    _description = "Banco"
    _order = "codigo"
    _rec_name = "nome"

    codigo = fields.Char("Código", required=True, help="Código do banco no Banco Central (COMPE). Ex.: 756 (Sicoob).")
    nome = fields.Char("Nome", required=True)
    ativo = fields.Boolean("Ativo", default=True)

    @computed("codigo", "nome")
    def _compute_display_name(self):
        for r in self:
            r.display_name = f"{r.codigo} — {r.nome}" if r.codigo else r.nome


class ContaBancaria(_Sincronizado):
    """Conta da empresa num banco (ou o caixa). Liga o banco à conta contábil que recebe os lançamentos."""

    _name = "fin.conta_bancaria"
    _description = "Conta bancária"
    _order = "nome"
    _rec_name = "nome"

    nome = fields.Char("Nome da conta", required=True, help="Como você chama a conta. Ex.: Sicoob principal.")
    banco_id = fields.Many2one("fin.banco", "Banco", check_company=True)
    agencia = fields.Char("Agência")
    numero_conta = fields.Char("Número da conta")
    digito = fields.Char("Dígito")
    tipo_conta = fields.Selection(TIPOS_CONTA_BANCARIA, "Tipo da conta", required=True, default="corrente")
    titular = fields.Char("Titular")
    conta_id = fields.Many2one(
        "fin.conta", "Conta contábil", check_company=True,
        help="Conta do plano que recebe os lançamentos do banco. Em branco, o sistema cria uma em 1.1.01.002.")
    ativo = fields.Boolean("Ativo", default=True)

    @computed("nome")
    def _compute_display_name(self):
        for r in self:
            r.display_name = r.nome


class ConexaoBancaria(_Sincronizado):
    """Credenciais e capacidades de uma integração bancária por empresa/conta.

    Segredos não ficam nesta tabela: ``segredo_ref`` aponta para o cofre de
    segredos configurado pelo ambiente. A conexão pode existir antes da
    homologação e mantém o estado para a tela de configuração.
    """

    _name = "fin.conexao_bancaria"
    _description = "Conexão bancária"
    _order = "provedor, nome"
    _rec_name = "nome"

    nome = fields.Char("Nome", required=True)
    conta_bancaria_id = fields.Many2one("fin.conta_bancaria", "Conta bancária", required=True, check_company=True)
    provedor = fields.Char("Provedor", required=True, help="Identificador do adaptador, por exemplo sicoob, bb ou inter.")
    versao_api = fields.Char("Versão da API")
    base_url = fields.Char("URL-base da API", help="Preenchida conforme o portal oficial do provedor; não usar URL presumida.")
    token_url = fields.Char("URL de autenticação")
    documentacao_url = fields.Char("Documentação oficial")
    ambiente = fields.Selection([("sandbox", "Homologação"), ("producao", "Produção")], "Ambiente", required=True,
                                default="sandbox")
    status = fields.Selection([("rascunho", "Rascunho"), ("habilitada", "Habilitada"), ("bloqueada", "Bloqueada")],
                              "Situação", required=True, default="rascunho")
    client_id = fields.Char("Client ID")
    escopos = fields.Char("Escopos")
    chave_pix = fields.Char("Chave Pix", help="Chave Pix da conta; não é um segredo de autenticação.")
    segredo_ref = fields.Char("Referência do segredo", help="Nome lógico do segredo no cofre; nunca o segredo em si.")
    certificado_ref = fields.Char("Referência do certificado", help="Nome lógico do certificado no cofre.")
    webhook_url = fields.Char("URL do webhook")
    ultima_sincronizacao = fields.Datetime("Última sincronização", readonly=True)
    ultima_falha = fields.Text("Última falha", readonly=True)
    ativo = fields.Boolean("Ativo", default=True)

    @computed("nome", "provedor", "ambiente")
    def _compute_display_name(self):
        for r in self:
            r.display_name = f"{r.nome} ({r.provedor}/{r.ambiente})"


class CobrancaPix(_Sincronizado):
    """Cobrança Pix canônica, independente do banco/adaptador."""

    _name = "fin.cobranca_pix"
    _description = "Cobrança Pix"
    _order = "criado_em desc"
    _rec_name = "txid"

    conexao_id = fields.Many2one("fin.conexao_bancaria", "Conexão", required=True, check_company=True)
    parcela_id = fields.Many2one("fin.parcela", "Parcela", check_company=True)
    provedor = fields.Char("Provedor", required=True)
    txid = fields.Char("TXID", required=True)
    e2eid = fields.Char("End to End ID")
    estado = fields.Selection([("pendente", "Pendente"), ("ativa", "Ativa"), ("concluida", "Concluída"),
                               ("expirada", "Expirada"), ("removida", "Removida"), ("erro", "Erro")],
                              "Situação", required=True, default="pendente")
    valor = fields.Monetary("Valor", required=True)
    pix_copia_cola = fields.Text("Pix copia e cola")
    payload = fields.Json("Payload")
    expira_em = fields.Datetime("Expira em")
    confirmado_em = fields.Datetime("Confirmado em")
    idempotency_key = fields.Char("Chave de idempotência", required=True)
    ultimo_erro = fields.Text("Último erro")
    criado_em = fields.Datetime("Criado em", readonly=True)


class EventoWebhookBancario(_Sincronizado):
    """Evento recebido de banco/gateway, guardado antes de qualquer efeito financeiro."""

    _name = "fin.evento_webhook_bancario"
    _description = "Evento de webhook bancário"
    _order = "recebido_em desc"
    _rec_name = "chave_evento"

    conexao_id = fields.Many2one("fin.conexao_bancaria", "Conexão", required=True, check_company=True)
    provedor = fields.Char("Provedor", required=True)
    chave_evento = fields.Char("Chave do evento", required=True)
    tipo = fields.Char("Tipo")
    corpo = fields.Json("Corpo", required=True)
    hash_corpo = fields.Char("Hash do corpo", required=True)
    estado = fields.Selection([("recebido", "Recebido"), ("processado", "Processado"), ("ignorado", "Ignorado"),
                               ("erro", "Erro")], "Situação", required=True, default="recebido")
    tentativas = fields.Integer("Tentativas", default=0)
    erro = fields.Text("Erro")
    recebido_em = fields.Datetime("Recebido em", readonly=True)
    processado_em = fields.Datetime("Processado em", readonly=True)


class Extrato(_Sincronizado):
    """account.bank.statement — o arquivo importado, com saldo e as linhas que vieram nele."""

    _name = "fin.extrato"
    _description = "Extrato bancário"
    _order = "data_fim desc, nome"
    _rec_name = "nome"

    conta_bancaria_id = fields.Many2one("fin.conta_bancaria", "Conta bancária", required=True, check_company=True)
    nome = fields.Char("Nome", required=True)
    formato = fields.Selection([("ofx", "OFX"), ("csv", "CSV")], "Formato", required=True)
    data_inicio = fields.Date("De")
    data_fim = fields.Date("Até")
    saldo_inicial = fields.Monetary("Saldo inicial")
    saldo_final = fields.Monetary("Saldo final")
    arquivo_nome = fields.Char("Arquivo")
    conta_arquivo = fields.Char("Conta no arquivo", help="Número da conta lido do OFX, para conferir com a conta escolhida.")
    estado = fields.Selection([("aberto", "Aberto"), ("conciliado", "Conciliado")], "Situação", required=True, default="aberto")


class LancamentoExtratoBancario(_Sincronizado):
    """Linha normalizada de extrato, com chave externa para reimportação segura."""

    _name = "fin.extrato_bancario"
    _description = "Lançamento de extrato bancário"
    _order = "data, id"
    _rec_name = "descricao"

    extrato_id = fields.Many2one("fin.extrato", "Extrato", check_company=True)
    conexao_id = fields.Many2one("fin.conexao_bancaria", "Conexão", check_company=True)
    conta_bancaria_id = fields.Many2one("fin.conta_bancaria", "Conta bancária", required=True, check_company=True)
    parceiro_id = fields.Many2one("core.parceiro", "Parceiro", check_company=True)
    identificador_externo = fields.Char("Identificador externo", required=True)
    data = fields.Date("Data", required=True)
    valor = fields.Monetary("Valor", required=True)
    tipo = fields.Selection([("credito", "Crédito"), ("debito", "Débito")], "Tipo", required=True)
    descricao = fields.Char("Descrição")
    documento = fields.Char("Documento")
    txid = fields.Char("TXID")
    e2eid = fields.Char("End to End ID")
    saldo = fields.Monetary("Saldo")
    conciliado = fields.Boolean("Conciliado", default=False)
    movimento_id = fields.Many2one("fin.movimento", "Lançamento", check_company=True)
    importado_em = fields.Datetime("Importado em", readonly=True)


class ConciliacaoBancaria(_Sincronizado):
    """Vínculo auditável entre extrato e movimento financeiro."""

    _name = "fin.conciliacao_bancaria"
    _description = "Conciliação bancária"
    _order = "criado_em desc"
    _rec_name = "estado"

    extrato_id = fields.Many2one("fin.extrato_bancario", "Lançamento de extrato", required=True, check_company=True)
    movimento_id = fields.Many2one("fin.movimento", "Movimento", required=True, check_company=True)
    estado = fields.Selection([("sugerida", "Sugerida"), ("confirmada", "Confirmada"), ("rejeitada", "Rejeitada")],
                              "Situação", required=True, default="sugerida")
    regra = fields.Char("Regra aplicada")
    confianca = fields.Numeric("Confiança (%)", digits=(5, 2), default=0)
    diferenca = fields.Monetary("Diferença", default=0)
    observacao = fields.Text("Observação")
    criado_em = fields.Datetime("Criado em", readonly=True)


class Diario(_Sincronizado):
    """account.journal — onde o documento é numerado."""

    _name = "fin.diario"
    _description = "Diário"
    _order = "codigo, nome"
    _rec_name = "nome"

    codigo = fields.Char("Código", required=True)
    nome = fields.Char("Nome", required=True)
    tipo = fields.Selection(TIPOS_DIARIO, "Tipo", required=True, default="geral")
    conta_padrao_id = fields.Many2one("fin.conta", "Conta padrão", check_company=True)
    conta_bancaria_id = fields.Many2one("fin.conta_bancaria", "Conta bancária", check_company=True,
                                        help="Diário de banco: a conta bancária onde o dinheiro entra e sai.")

    @computed("codigo", "nome")
    def _compute_display_name(self):
        for r in self:
            r.display_name = f"{r.codigo} {r.nome}" if r.codigo else r.nome


def _promocao_disponivel(rec):
    from . import promocoes
    return promocoes.instalado(rec.env)


class PedidoVenda(_Empresa):
    """sale.order — a confirmação não fatura sozinha; Faturar gera a fatura de cliente."""

    _name = "venda.pedido"
    _description = "Pedido de venda"
    _order = "data desc, nome"
    _rec_name = "nome"

    nome = fields.Char("Número")
    parceiro_id = fields.Many2one("core.parceiro", "Cliente", check_company=True)
    data = fields.Date("Data")
    ref = fields.Char("Referência")
    estado = fields.Selection(ESTADOS_PEDIDO, "Situação", required=True, default="rascunho")
    item_ids = fields.One2many("venda.item", "pedido_id", "Itens", editable=True)
    movimento_ids = fields.One2many("fin.movimento", "venda_id", "Faturas")
    vendedor_id = fields.Many2one(
        "core.parceiro", "Vendedor", check_company=True,
        domain=[["ativo", "=", True], ["eh_funcionario", "=", True], ["eh_vendedor", "=", True]])
    forma_pagamento_id = fields.Many2one("pgto.forma", "Forma de pagamento", check_company=True)
    condicao_id = fields.Many2one("pgto.condicao", "Condição de pagamento", check_company=True)
    desconto_percentual = fields.Numeric("Desconto do pedido (%)", digits=(8, 4), default=0)
    # Frete escolhido na simulação por CEP (pedido do portal ou tela Entregas › Simular frete): o valor
    # compõe o total da compra e vira linha própria na fatura. Vazio = frete a combinar.
    frete_valor = fields.Numeric("Valor do frete", digits=(16, 2))
    frete_transportadora = fields.Char("Transportadora do frete")
    frete_servico = fields.Char("Serviço de entrega")
    frete_prazo = fields.Char("Prazo de entrega")
    frete_cep_destino = fields.Char("CEP de destino do frete")
    frete_referencia = fields.Char("Referência da cotação de frete")
    # Cupom do fechamento da compra (portal): snapshot do desconto concedido.
    # Compõe o total e entra na fatura como desconto efetivo das linhas.
    cupom_codigo = fields.Char("Cupom aplicado")
    cupom_promocao = fields.Char("Cupom de promoção")
    promocao_disponivel = fields.Boolean("Promoções disponíveis", compute=lambda rec: _promocao_disponivel(rec))
    cupom_desconto_valor = fields.Numeric("Desconto do cupom", digits=(16, 2))
    entrega_janela = fields.Char("Janela de entrega escolhida")
    observacao = fields.Text("Notas")
    analitica_id = fields.Many2one("fin.analitica", "Conta analítica", check_company=True,
                                   help="Criada sozinha na confirmação; os itens e a fatura herdam.")
    etiqueta_ids = fields.Many2many(
        "etiqueta.gerencial", "venda_pedido_etiqueta", "Etiquetas gerenciais",
        column1="pedido_id", column2="etiqueta_id", help="Classificação gerencial para relatórios.")
    faturas_qtd = fields.Integer("Faturas", readonly=True, compute=lambda rec: _qtd_faturas(rec, "venda_id"),
                                 depends=("movimento_ids",))
    carrinhos_qtd = fields.Integer("Carrinho", readonly=True, compute=lambda rec: _qtd_carrinhos(rec, "venda_id"))
    comissao_percentual = fields.Numeric("Comissão do vendedor (%)", digits=(8, 4), default=0)
    comissao_valor = fields.Monetary("Comissão", readonly=True, compute=lambda rec: _comissao(rec),
                                     depends=("item_ids", "desconto_percentual", "comissao_percentual"))
    subtotal = fields.Monetary("Subtotal", readonly=True, compute=lambda rec: totais_do_pedido(rec, "venda.item")["subtotal"],
                               depends=("item_ids", "desconto_percentual"))
    desconto_valor = fields.Monetary("Desconto total", readonly=True,
                                     compute=lambda rec: totais_do_pedido(rec, "venda.item")["desconto_valor"],
                                     depends=("item_ids", "desconto_percentual", "cupom_desconto_valor"))
    total = fields.Monetary("Valor final", readonly=True, compute=lambda rec: totais_do_pedido(rec, "venda.item")["total"],
                            depends=("item_ids", "desconto_percentual", "frete_valor", "cupom_desconto_valor"))

    @computed("nome", "ref")
    def _compute_display_name(self):
        for r in self:
            r.display_name = r.nome or (f"Rascunho {r.ref}" if r.ref else "Rascunho")


def totais_do_pedido(rec, modelo: str) -> dict:
    """Subtotal (quantidade × preço), desconto (itens + desconto do pedido) e valor final."""
    from decimal import ROUND_HALF_UP, Decimal

    cent = Decimal("0.01")
    bruto = desc_itens = Decimal("0")
    for it in rec.env[modelo].search(Filter.eq("pedido_id", rec.id)):
        b = Decimal(str(it.quantidade or 0)) * Decimal(str(it.preco_unitario or 0))
        bruto += b
        desc_itens += b * Decimal(str(it.desconto or 0)) / Decimal("100")
    base = bruto - desc_itens
    desc_ped = base * Decimal(str(rec.desconto_percentual or 0)) / Decimal("100")
    frete = Decimal(str(getattr(rec, "frete_valor", None) or 0))   # só venda tem frete; compra não
    # Cupom do fechamento: desconto em reais sobre as mercadorias, nunca abaixo de zero.
    cupom = min(max(Decimal(str(getattr(rec, "cupom_desconto_valor", None) or 0)), Decimal("0")),
                max(base - desc_ped, Decimal("0")))
    q = lambda v: v.quantize(cent, ROUND_HALF_UP)  # noqa: E731
    mercadorias = q(base - desc_ped - cupom)
    return {"subtotal": q(bruto), "desconto_valor": q(desc_itens + desc_ped + cupom), "frete": q(frete),
            "cupom": q(cupom), "total_mercadorias": mercadorias, "total": q(mercadorias + frete)}


def _soma_itens(rec, campo: str):
    """Soma de um campo das linhas de produto/serviço da fatura (o subtotal e o desconto dos itens)."""
    from decimal import Decimal

    linhas = rec.env["fin.movimento_linha"].search(Filter.and_(Filter.eq("movimento_id", rec.id), Filter.eq("tipo_linha", "produto")))
    return sum((Decimal(str(getattr(ln, campo) or 0)) for ln in linhas), Decimal("0"))


def _soma_partidas(rec, campo: str):
    """Soma dos débitos ou dos créditos das partidas do documento."""
    from decimal import Decimal

    return sum((Decimal(str(getattr(ln, campo) or 0)) for ln in rec.env["fin.movimento_linha"].search(Filter.eq("movimento_id", rec.id))),
               Decimal("0"))


def _qtd_faturas(rec, campo: str) -> int:
    """Faturas do pedido que ainda valem (as canceladas não contam)."""
    return rec.env["fin.movimento"].search_count(Filter.and_(Filter.eq(campo, rec.id), Filter.not_in("estado", ["cancelado"])))


def _comissao(rec):
    from decimal import ROUND_HALF_UP, Decimal

    total = totais_do_pedido(rec, "venda.item")["total_mercadorias"]   # comissão não incide sobre o frete
    return (total * Decimal(str(rec.comissao_percentual or 0)) / Decimal("100")).quantize(Decimal("0.01"), ROUND_HALF_UP)


def _item_subtotal(vals: dict, cur: dict):
    from decimal import ROUND_HALF_UP, Decimal

    m = {**cur, **vals}
    q, p, d = (Decimal(str(m.get(k) or 0)) for k in ("quantidade", "preco_unitario", "desconto"))
    return (q * p * (Decimal("1") - d / Decimal("100"))).quantize(Decimal("0.01"), ROUND_HALF_UP)


class ItemVenda(_Empresa):
    _name = "venda.item"
    _description = "Item do pedido de venda"
    _order = "sequencia, id"
    _rec_name = "descricao"
    _embedded = True

    pedido_id = fields.Many2one("venda.pedido", "Pedido", required=True)
    sequencia = fields.Integer("Ordem", default=10)
    produto_id = fields.Many2one("core.produto", "Produto", check_company=True)
    descricao = fields.Char("Descrição")
    quantidade = fields.Numeric("Quantidade", digits=(16, 4), default=0)
    preco_unitario = fields.Numeric("Preço", digits=(18, 6), default=0)
    desconto = fields.Numeric("Desconto %", digits=(8, 4), default=0)
    conta_id = fields.Many2one("fin.conta", "Conta de receita", check_company=True)
    analitica_id = fields.Many2one("fin.analitica", "Conta analítica", check_company=True)
    subtotal = fields.Monetary("Subtotal")


def _item_venda_hook(model, vals, rec):
    """Escolheu o produto: a descrição e o preço vêm do cadastro, e a quantidade começa em 1."""
    if vals.get("produto_id") and not rec:
        p = model.env["core.produto"].browse([vals["produto_id"]])
        if p:
            if not vals.get("descricao"):
                vals["descricao"] = p.nome
            if not vals.get("preco_unitario") and getattr(p, "preco_base", None) is not None:
                vals["preco_unitario"] = p.preco_base
            if not vals.get("quantidade"):
                vals["quantidade"] = 1
    vals["subtotal"] = _item_subtotal(vals, dict(rec._records[0]) if rec else {})
    return vals


ItemVenda._vals_hooks.append(_item_venda_hook)


class PedidoCompra(_Empresa):
    """purchase.order — confirmar gera a fatura de fornecedor ligada ao pedido."""

    _name = "compra.pedido"
    _description = "Pedido de compra"
    _order = "data desc, nome"
    _rec_name = "nome"

    nome = fields.Char("Número")
    parceiro_id = fields.Many2one("core.parceiro", "Fornecedor", check_company=True)
    comprador_id = fields.Many2one(
        "core.parceiro", "Comprador", check_company=True,
        domain=[["ativo", "=", True], ["eh_funcionario", "=", True], ["eh_comprador", "=", True]])
    comissao_percentual = fields.Numeric("Comissão do comprador (%)", digits=(8, 4), default=0)
    data = fields.Date("Data")
    ref = fields.Char("Referência")
    forma_pagamento_id = fields.Many2one("pgto.forma", "Forma de pagamento", check_company=True)
    condicao_id = fields.Many2one("pgto.condicao", "Condição de pagamento", check_company=True)
    origem = fields.Char("Origem")
    chave = fields.Char("Chave da NF-e")
    nota_entrada_id = fields.UUID("Nota de entrada")
    estado = fields.Selection(ESTADOS_PEDIDO, "Situação", required=True, default="rascunho")
    item_ids = fields.One2many("compra.item", "pedido_id", "Itens", editable=True)
    movimento_ids = fields.One2many("fin.movimento", "compra_id", "Faturas")
    observacao = fields.Text("Notas")
    etiqueta_ids = fields.Many2many(
        "etiqueta.gerencial", "compra_pedido_etiqueta", "Etiquetas gerenciais",
        column1="pedido_id", column2="etiqueta_id", help="Classificação gerencial para relatórios.")
    faturas_qtd = fields.Integer("Faturas", readonly=True, compute=lambda rec: _qtd_faturas(rec, "compra_id"),
                                 depends=("movimento_ids",))
    carrinhos_qtd = fields.Integer("Carrinho", readonly=True, compute=lambda rec: _qtd_carrinhos(rec, "compra_id"))
    desconto_percentual = fields.Numeric("Desconto do pedido (%)", digits=(8, 4), default=0)
    subtotal = fields.Monetary("Subtotal", readonly=True, compute=lambda rec: totais_do_pedido(rec, "compra.item")["subtotal"],
                               depends=("item_ids", "desconto_percentual"))
    desconto_valor = fields.Monetary("Desconto total", readonly=True,
                                     compute=lambda rec: totais_do_pedido(rec, "compra.item")["desconto_valor"],
                                     depends=("item_ids", "desconto_percentual"))
    total = fields.Monetary("Valor final", readonly=True, compute=lambda rec: totais_do_pedido(rec, "compra.item")["total"],
                            depends=("item_ids", "desconto_percentual"))

    @computed("nome", "ref")
    def _compute_display_name(self):
        for r in self:
            r.display_name = r.nome or (f"Rascunho {r.ref}" if r.ref else "Rascunho")


class ItemCompra(_Empresa):
    _name = "compra.item"
    _description = "Item do pedido de compra"
    _order = "sequencia, id"
    _rec_name = "descricao"
    _embedded = True

    pedido_id = fields.Many2one("compra.pedido", "Pedido", required=True)
    sequencia = fields.Integer("Ordem", default=10)
    produto_id = fields.Many2one("core.produto", "Produto", check_company=True)
    descricao = fields.Char("Descrição")
    quantidade = fields.Numeric("Quantidade", digits=(16, 4), default=0)
    preco_unitario = fields.Numeric("Preço", digits=(18, 6), default=0)
    desconto = fields.Numeric("Desconto %", digits=(8, 4), default=0)
    conta_id = fields.Many2one("fin.conta", "Conta de estoque", check_company=True)
    subtotal = fields.Monetary("Subtotal")
    entrada_item_id = fields.UUID("Item da nota de entrada")


class Movimento(_Sincronizado):
    """account.move — fatura ou lançamento, conforme o tipo."""

    _name = "fin.movimento"
    _description = "Fatura ou lançamento"
    _order = "data desc, nome"
    _rec_name = "nome"

    nome = fields.Char("Número")
    tipo = fields.Selection(TIPOS_MOVIMENTO, "Tipo", required=True, default="lancamento")
    estado = fields.Selection(ESTADOS_MOVIMENTO, "Situação", required=True, default="rascunho")
    diario_id = fields.Many2one("fin.diario", "Diário", check_company=True)
    parceiro_id = fields.Many2one("core.parceiro", "Parceiro", check_company=True)
    vendedor_id = fields.Many2one("core.parceiro", "Vendedor", check_company=True)
    comprador_id = fields.Many2one("core.parceiro", "Comprador", check_company=True)
    comissao_percentual = fields.Numeric("Comissão (%)", digits=(8, 4), default=0)
    comissao_valor = fields.Monetary("Comissão provisionada", default=0)
    data = fields.Date("Data contábil")
    data_vencimento = fields.Date("Vencimento")
    ref = fields.Char("Referência")
    origem = fields.Char("Origem")
    narracao = fields.Text("Notas")
    valor_total = fields.Monetary("Total", default=0)
    venda_id = fields.Many2one("venda.pedido", "Pedido de venda", check_company=True)
    compra_id = fields.Many2one("compra.pedido", "Pedido de compra", check_company=True)
    forma_pagamento_id = fields.Many2one("pgto.forma", "Forma de pagamento", check_company=True)
    condicao_id = fields.Many2one("pgto.condicao", "Condição de pagamento", check_company=True)
    parcela_ids = fields.One2many("fin.parcela", "movimento_id", "Parcelas", editable=True)
    estorno_de = fields.Many2one("fin.movimento", "Estorno de", check_company=True)
    devolucao_de_id = fields.Many2one("fin.movimento", "Devolução da fatura", check_company=True)
    devolucao_motivo = fields.Text("Motivo da devolução")
    finalidade_nfe = fields.Integer("Finalidade da nota fiscal", default=1,
                                    help="1 normal, 4 devolução (a nota de devolução referencia a NF-e original).")
    chave_referenciada = fields.Char("Chave da NF-e referenciada")

    origem_modelo = fields.Char("Modelo da NF de origem")
    origem_serie = fields.Char("Série da NF de origem")
    origem_numero = fields.Char("Número da NF de origem")
    origem_emissao = fields.Date("Emissão da NF de origem")
    origem_cnpj = fields.Char("CNPJ do emitente da NF de origem")
    origem_uf = fields.Char("UF do emitente da NF de origem")
    entrada_nota_id = fields.Many2one("entrada.nota", "NF-e de entrada", check_company=True,
                                      help="Compra: a NF-e importada que gerou esta fatura. Pode ser ligada à mão se faltar.")
    emitido_id = fields.Many2one("fiscal.emitido", "NF-e / NFC-e emitida",
                                 help="Venda: a NF-e ou NFC-e emitida desta fatura. Pode ser ligada à mão se faltar.")
    informacao_complementar = fields.Text("Informações complementares (infCpl)")
    frete_modalidade = fields.Selection([('0', 'Por conta do remetente (CIF)'), ('1', 'Por conta do destinatário (FOB)'), ('2', 'Por conta de terceiros'), ('3', 'Transporte próprio do remetente'), ('4', 'Transporte próprio do destinatário'), ('9', 'Sem frete')], "Modalidade do frete", default="9",
                                        help="modFrete da NF-e de devolução. 0 ou 3: transporte obrigatório.")
    transportadora_id = fields.Many2one("core.parceiro", "Transportadora", check_company=True,
                                        domain=[["eh_transporte", "=", True]])
    frete_veiculo_id = fields.Many2one("frete.veiculo", "Veículo")
    frete_placa = fields.Char("Placa")
    frete_uf = fields.Char("UF da placa")
    frete_rntc = fields.Char("RNTC (opcional)")
    vol_quantidade = fields.Integer("Quantidade de volumes")
    vol_especie = fields.Char("Espécie dos volumes")
    vol_marca = fields.Char("Marca dos volumes")
    vol_numeracao = fields.Char("Numeração dos volumes")
    peso_liquido = fields.Numeric("Peso líquido (kg)", digits=(16, 3))
    peso_bruto = fields.Numeric("Peso bruto (kg)", digits=(16, 3))
    estornado = fields.Boolean("Estornado", default=False)
    analitica_id = fields.Many2one("fin.analitica", "Conta analítica", check_company=True,
                                   help="Rastreia os lançamentos do pedido até a conta analítica.")
    etiqueta_ids = fields.Many2many(
        "etiqueta.gerencial", "fin_movimento_etiqueta", "Etiquetas gerenciais",
        column1="movimento_id", column2="etiqueta_id", help="Classificação gerencial para relatórios.")
    subtotal_itens = fields.Monetary("Subtotal", readonly=True, compute=lambda rec: _soma_itens(rec, "subtotal"),
                                     depends=("item_ids",))
    valor_desconto_itens = fields.Monetary("Desconto total", readonly=True,
                                           compute=lambda rec: _soma_itens(rec, "valor_desconto"), depends=("item_ids",))
    desconto_percentual = fields.Numeric("Desconto do pedido (%)", digits=(8, 4), default=0,
                                         help="Desconto do pedido de venda que gerou esta fatura.")
    linha_ids = fields.One2many("fin.movimento_linha", "movimento_id", "Linhas", editable=True)
    item_ids = fields.One2many("fin.movimento_linha", "movimento_id", "Produtos e serviços", editable=True)
    total_debito = fields.Monetary("Total de débitos", readonly=True, compute=lambda rec: _soma_partidas(rec, "debito"),
                                   depends=("linha_ids",))
    total_credito = fields.Monetary("Total de créditos", readonly=True, compute=lambda rec: _soma_partidas(rec, "credito"),
                                    depends=("linha_ids",))
    diferenca = fields.Monetary("Diferença", readonly=True,
                                compute=lambda rec: _soma_partidas(rec, "debito") - _soma_partidas(rec, "credito"),
                                depends=("linha_ids",))

    @computed("nome", "ref", "tipo")
    def _compute_display_name(self):
        for r in self:
            r.display_name = r.nome or r.ref or "Rascunho"


SITUACOES_PARCELA = [("aberta", "Aberto"), ("paga", "Pago"), ("cancelada", "Cancelado")]


class Parcela(_Empresa):
    """Duplicata a receber ou a pagar da fatura: número, vencimento, valor e forma."""

    _name = "fin.parcela"
    _description = "Parcela da fatura"
    _order = "numero, vencimento"
    _rec_name = "numero"
    _embedded = True

    movimento_id = fields.Many2one("fin.movimento", "Fatura", required=True)
    numero = fields.Integer("Parcela", default=1)
    vencimento = fields.Date("Vencimento", required=True)
    valor = fields.Monetary("Valor", required=True)
    forma_id = fields.Many2one("pgto.forma", "Forma", check_company=True)
    situacao = fields.Selection(SITUACOES_PARCELA, "Situação", default="aberta", required=True)
    parceiro_id = fields.Many2one("core.parceiro", "Parceiro", check_company=True, readonly=True)
    conta_id = fields.Many2one("fin.conta", "Conta", check_company=True, readonly=True,
                               help="Conta do parceiro: a receber (venda) ou a pagar (compra).")
    pago = fields.Monetary("Pago", default=0, help="Quanto desta parcela já foi pago ou recebido (baixa parcial).")
    saldo = fields.Monetary("Saldo", default=0, readonly=True, help="O que ainda falta receber ou pagar nesta parcela.")
    boleto_codigo = fields.Char("Código de barras do boleto", help="Linha digitável ou código de barras do boleto desta parcela.")
    multa_pct = fields.Numeric("Multa por atraso (%)", digits=(5, 2),
                               help="Vazio: vale a multa das Configurações › Financeiro.")
    juros_mes_pct = fields.Numeric("Juros de mora ao mês (%)", digits=(5, 2),
                                   help="Vazio: valem os juros das Configurações › Financeiro.")


class ParcelaBaixa(_Sincronizado):
    """Quanto de uma parcela um pagamento aplicou. O estorno devolve exatamente este valor."""

    _name = "fin.parcela_baixa"
    _description = "Baixa de parcela"
    _order = "id"
    _rec_name = "valor"

    parcela_id = fields.Many2one("fin.parcela", "Parcela", required=True)
    pagamento_id = fields.Many2one("fin.movimento", "Pagamento", required=True, check_company=True)
    linha_id = fields.Many2one("fin.movimento_linha", "Linha a pagar ou a receber", check_company=True)
    valor = fields.Monetary("Valor aplicado", required=True)
    estornada = fields.Boolean("Estornada", default=False)


class ParcelaBoleto(_Sincronizado):
    """PDF do boleto da parcela. Fica em tabela própria para a parcela não carregar o arquivo a cada leitura
    e para o arquivo só ir para a nuvem quando mudar."""

    _name = "fin.parcela_boleto"
    _description = "PDF do boleto da parcela"

    parcela_id = fields.Many2one("fin.parcela", "Parcela", required=True, check_company=True)
    nome = fields.Char("Arquivo")
    pdf = fields.Binary("PDF do boleto")

    def _sync_payload(self) -> dict:
        """O arquivo viaja em base64 (os demais binários do sistema ficam de fora do evento)."""
        import base64

        out = super()._sync_payload()
        pdf = self._records[0].get("pdf")
        out["pdf_base64"] = base64.b64encode(bytes(pdf)).decode() if pdf else None
        return out


class Linha(_Empresa):
    """account.move.line — item da fatura ou partida de débito e crédito."""

    _name = "fin.movimento_linha"
    _description = "Linha da fatura"
    _order = "sequencia, id"
    _rec_name = "nome"
    _embedded = True

    movimento_id = fields.Many2one("fin.movimento", "Documento", required=True)
    etiqueta_ids = fields.Many2many(
        "etiqueta.gerencial", "fin_movimento_linha_etiqueta", "Etiquetas gerenciais",
        column1="linha_id", column2="etiqueta_id", help="Classificação gerencial deste lançamento contábil.")
    sequencia = fields.Integer("Ordem", default=10)
    tipo_linha = fields.Selection(TIPOS_LINHA, "Tipo da linha", default="produto")
    conta_id = fields.Many2one("fin.conta", "Conta", check_company=True)
    analitica_id = fields.Many2one("fin.analitica", "Conta analítica", check_company=True)
    parceiro_id = fields.Many2one("core.parceiro", "Parceiro", check_company=True)
    nome = fields.Char("Descrição")
    produto_id = fields.Many2one("core.produto", "Produto", check_company=True)
    quantidade = fields.Numeric("Quantidade", digits=(16, 4), default=0)
    preco_unitario = fields.Numeric("Preço", digits=(18, 6), default=0)
    desconto = fields.Numeric("Desconto %", digits=(8, 4), default=0)
    debito = fields.Monetary("Débito", default=0)
    credito = fields.Monetary("Crédito", default=0)
    vencimento = fields.Date("Vencimento")
    data = fields.Date("Data")
    ncm = fields.Char("NCM")
    cest = fields.Char("CEST")
    grupo_tributacao_id = fields.UUID("Grupo de tributação")
    cfop = fields.Char("CFOP")
    cst_icms = fields.Char("CST ICMS")
    icms_base = fields.Numeric("Base do ICMS", digits=(16, 2), default=0)
    icms_aliquota = fields.Numeric("Alíquota do ICMS (%)", digits=(7, 4), default=0)
    icms_valor = fields.Numeric("ICMS", digits=(16, 2), default=0)
    icms_st_valor = fields.Numeric("ICMS ST", digits=(16, 2), default=0)
    ipi_valor = fields.Numeric("IPI", digits=(16, 2), default=0)
    pis_valor = fields.Numeric("PIS", digits=(16, 2), default=0)
    cofins_valor = fields.Numeric("COFINS", digits=(16, 2), default=0)
    icms_credito = fields.Numeric("Crédito de ICMS aproveitado", digits=(16, 2), default=0)
    pis_credito = fields.Numeric("Crédito de PIS", digits=(16, 2), default=0)
    cofins_credito = fields.Numeric("Crédito de COFINS", digits=(16, 2), default=0)
    icms_apurado = fields.Numeric("ICMS apurado", digits=(16, 2), default=0)
    custo_adicional = fields.Numeric("Custo adicional (ST/DIFAL)", digits=(16, 2), default=0)
    apuracao = fields.Char("Apuração")
    codigo = fields.Char("Código", readonly=True, help="Código de barras do produto (ou o código do sistema, se não tiver).")
    subtotal = fields.Monetary("Subtotal", default=0, readonly=True, help="Quantidade × valor de venda.")
    valor_desconto = fields.Monetary("Valor do desconto", default=0, readonly=True)
    total = fields.Monetary("Total", default=0, readonly=True, help="Subtotal menos o desconto.")
    saldo = fields.Monetary("Saldo", default=0, readonly=True, help="Débito menos crédito.")
    pagamento_id = fields.Many2one("fin.movimento", "Pagamento", check_company=True,
                                   help="Lançamento de pagamento ou recebimento que baixou esta linha.")
    comissao_fatura_id = fields.Many2one("fin.movimento", "Fatura da comissão", check_company=True,
                                         help="Fatura que baixou esta provisão de comissão.")
    parcela_id = fields.Many2one("fin.parcela", "Parcela", check_company=True,
                                 help="Parcela que esta linha a pagar/a receber representa; a baixa parcial desconta do saldo dela.")
    venda_item_id = fields.Many2one("venda.item", "Item da venda")
    compra_item_id = fields.Many2one("compra.item", "Item da compra")
    linha_origem_id = fields.Many2one("fin.movimento_linha", "Item da fatura devolvido")
    entrada_item_id = fields.Many2one("entrada.item", "Item da NF-e de origem")
    icms_st_base = fields.Numeric("Base do ICMS ST", digits=(16, 2), default=0)
    icms_st_aliquota = fields.Numeric("Alíquota do ICMS ST (%)", digits=(7, 4), default=0)
    icms_reducao_base = fields.Numeric("Redução da base do ICMS (%)", digits=(7, 4), default=0)
    ipi_base = fields.Numeric("Base do IPI", digits=(16, 2), default=0)
    ipi_aliquota = fields.Numeric("Alíquota do IPI (%)", digits=(7, 4), default=0)
    pis_base = fields.Numeric("Base do PIS", digits=(16, 2), default=0)
    pis_aliquota = fields.Numeric("Alíquota do PIS (%)", digits=(7, 4), default=0)
    cofins_base = fields.Numeric("Base do COFINS", digits=(16, 2), default=0)
    cofins_aliquota = fields.Numeric("Alíquota do COFINS (%)", digits=(7, 4), default=0)
    cst_pis = fields.Char("CST PIS")
    cst_cofins = fields.Char("CST COFINS")
    cst_ipi = fields.Char("CST IPI")
    origem_chave = fields.Char("Chave da NF-e de origem")
    origem_serie = fields.Char("Série da NF-e de origem")
    origem_numero = fields.Char("Número da NF-e de origem")
    origem_emissao = fields.Date("Emissão da NF-e de origem")
    origem_modelo = fields.Char("Modelo da NF-e de origem")

    origem_cnpj = fields.Char("CNPJ do emitente da NF de origem")
    origem_uf = fields.Char("UF do emitente da NF de origem")
    origem_cfop = fields.Char("CFOP da NF de origem")
    origem_cst = fields.Char("CST/CSOSN da NF de origem")
    origem_qtd = fields.Numeric("Quantidade na NF de origem", digits=(16, 4))
    origem_icms_base = fields.Numeric("BC ICMS de origem", digits=(16, 2), default=0)
    origem_icms_aliquota = fields.Numeric("Alíquota ICMS de origem (%)", digits=(7, 4), default=0)
    origem_icms_valor = fields.Numeric("ICMS de origem", digits=(16, 2), default=0)
    origem_icms_st_base = fields.Numeric("BC ICMS-ST de origem", digits=(16, 2), default=0)
    origem_icms_st_aliquota = fields.Numeric("Alíquota ICMS-ST de origem (%)", digits=(7, 4), default=0)
    origem_mva = fields.Numeric("MVA de origem (%)", digits=(7, 4), default=0)
    origem_icms_st_valor = fields.Numeric("ICMS-ST de origem", digits=(16, 2), default=0)
    origem_ipi_base = fields.Numeric("BC IPI de origem", digits=(16, 2), default=0)
    origem_ipi_aliquota = fields.Numeric("Alíquota IPI de origem (%)", digits=(7, 4), default=0)
    origem_ipi_valor = fields.Numeric("IPI de origem", digits=(16, 2), default=0)
    origem_pis_cst = fields.Char("CST PIS de origem")
    origem_pis_base = fields.Numeric("BC PIS de origem", digits=(16, 2), default=0)
    origem_pis_aliquota = fields.Numeric("Alíquota PIS de origem (%)", digits=(7, 4), default=0)
    origem_pis_valor = fields.Numeric("PIS de origem", digits=(16, 2), default=0)
    origem_cofins_cst = fields.Char("CST COFINS de origem")
    origem_cofins_base = fields.Numeric("BC COFINS de origem", digits=(16, 2), default=0)
    origem_cofins_aliquota = fields.Numeric("Alíquota COFINS de origem (%)", digits=(7, 4), default=0)
    origem_cofins_valor = fields.Numeric("COFINS de origem", digits=(16, 2), default=0)
    origem_manual = fields.Boolean("Origem informada manualmente", default=False)
    origem_mod_bc = fields.Char("modBC de origem")
    origem_icms_reducao = fields.Numeric("Redução da BC ICMS de origem (%)", digits=(7, 4), default=0)
    origem_cst_st = fields.Char("CST/CSOSN ST de origem")
    origem_mod_bc_st = fields.Char("modBCST de origem")
    origem_pred_bc_st = fields.Numeric("Redução da BC ST de origem (%)", digits=(7, 4), default=0)
    origem_ipi_cst = fields.Char("CST IPI de origem")
    origem_ipi_cenq = fields.Char("cEnq IPI de origem")
    origem_ibs_cbs_cst = fields.Char("CST IBS/CBS de origem")
    origem_ibs_cbs_classe = fields.Char("Classe tributária IBS/CBS de origem")
    origem_ibs_base = fields.Numeric("BC IBS/CBS de origem", digits=(16, 2), default=0)
    origem_ibs_uf_aliquota = fields.Numeric("Alíquota IBS UF de origem (%)", digits=(7, 4), default=0)
    origem_ibs_mun_aliquota = fields.Numeric("Alíquota IBS municipal de origem (%)", digits=(7, 4), default=0)
    origem_cbs_aliquota = fields.Numeric("Alíquota CBS de origem (%)", digits=(7, 4), default=0)
    origem_ibs_uf_reducao = fields.Numeric("Redução IBS UF de origem (%)", digits=(7, 4), default=0)
    origem_ibs_mun_reducao = fields.Numeric("Redução IBS municipal de origem (%)", digits=(7, 4), default=0)
    origem_cbs_reducao = fields.Numeric("Redução CBS de origem (%)", digits=(7, 4), default=0)
    origem_cbs_diferimento = fields.Numeric("Diferimento CBS de origem (%)", digits=(7, 4), default=0)
    icms_mod_bc = fields.Char("modBC")
    icms_mod_bc_st = fields.Char("modBCST")
    icms_mva = fields.Numeric("MVA / pMVAST (%)", digits=(7, 4), default=0)
    icms_st_reducao = fields.Numeric("Redução da BC ST (%)", digits=(7, 4), default=0)
    ipi_cst = fields.Char("CST IPI")
    ipi_cenq = fields.Char("cEnq IPI")
    ibs_cbs_cst = fields.Char("CST IBS/CBS")
    ibs_cbs_classe = fields.Char("Classe tributária IBS/CBS")
    ibs_base = fields.Numeric("BC IBS/CBS", digits=(16, 2), default=0)
    ibs_uf_aliquota = fields.Numeric("Alíquota IBS UF (%)", digits=(7, 4), default=0)
    ibs_uf_valor = fields.Numeric("IBS UF", digits=(16, 2), default=0)
    ibs_uf_reducao = fields.Numeric("Redução IBS UF (%)", digits=(7, 4), default=0)
    ibs_mun_aliquota = fields.Numeric("Alíquota IBS municipal (%)", digits=(7, 4), default=0)
    ibs_mun_valor = fields.Numeric("IBS municipal", digits=(16, 2), default=0)
    ibs_mun_reducao = fields.Numeric("Redução IBS municipal (%)", digits=(7, 4), default=0)
    cbs_aliquota = fields.Numeric("Alíquota CBS (%)", digits=(7, 4), default=0)
    cbs_valor = fields.Numeric("CBS", digits=(16, 2), default=0)
    cbs_reducao = fields.Numeric("Redução CBS (%)", digits=(7, 4), default=0)
    cbs_diferimento = fields.Numeric("Diferimento CBS (%)", digits=(7, 4), default=0)
    cbs_diferimento_valor = fields.Numeric("Valor diferido CBS", digits=(16, 2), default=0)


TIPOS_CARRINHO = [("entrega", "Entrega"), ("recebimento", "Recebimento")]
ESTADOS_CARRINHO = [("pendente", "Pendente"), ("parcial", "Parcial"), ("concluido", "Concluído"), ("cancelado", "Cancelado")]
# Quem paga e quem leva (mesmos códigos da modalidade de frete da NF-e)
MODALIDADES_FRETE = [("9", "Sem frete"), ("0", "Por conta do remetente (CIF)"), ("1", "Por conta do destinatário (FOB)"),
                     ("2", "Por conta de terceiros"), ("3", "Transporte próprio do remetente"),
                     ("4", "Transporte próprio do destinatário")]


class Carrinho(_Empresa):
    """Carrinho do pedido confirmado: controla o que os setores já entregaram (venda) ou receberam (compra).

    Não gera lançamento contábil; é só controle."""

    _name = "ped.carrinho"
    _description = "Carrinho"
    _order = "data desc, nome desc"
    _rec_name = "nome"

    nome = fields.Char("Número")
    tipo = fields.Selection(TIPOS_CARRINHO, "Tipo", required=True, default="entrega")
    estado = fields.Selection(ESTADOS_CARRINHO, "Situação", required=True, default="pendente")
    parceiro_id = fields.Many2one("core.parceiro", "Cliente ou fornecedor", check_company=True)
    venda_id = fields.Many2one("venda.pedido", "Pedido de venda", check_company=True)
    compra_id = fields.Many2one("compra.pedido", "Pedido de compra", check_company=True)
    data = fields.Date("Data")
    observacao = fields.Text("Notas")
    frete_modalidade = fields.Selection(MODALIDADES_FRETE, "Frete", required=True, default="9",
                                        help="Quem paga e quem leva a mercadoria.")
    transportadora_id = fields.Many2one("core.parceiro", "Transportadora", check_company=True)
    frete_valor = fields.Numeric("Valor do frete", digits=(16, 2))
    frete_previsao = fields.Date("Previsão de chegada")
    frete_rastreio = fields.Char("Rastreio / conhecimento")
    item_ids = fields.One2many("ped.carrinho_item", "carrinho_id", "Itens", editable=True)

    def write(self, vals):
        if vals.get("estado") in ("pendente", "parcial", "concluido"):
            from .servico import FaturaErro

            for rec in self:
                self.env.conn.execute("SELECT id FROM ped_carrinho WHERE id=%s FOR UPDATE", (rec.id,)).fetchone()
                venda = rec.venda_id
                if venda and self.env["venda.pedido"].browse(venda).estado == "cancelado":
                    raise FaturaErro("Não é possível reabrir a entrega de pedido cancelado.")
        res = super().write(vals)
        from .servico import atualizar_estado_carrinho

        for r in self:
            atualizar_estado_carrinho(self.env, r)
        return res


class CarrinhoItem(_Empresa):
    _name = "ped.carrinho_item"
    _description = "Item do carrinho"
    _order = "sequencia, id"
    _rec_name = "descricao"
    _embedded = True

    carrinho_id = fields.Many2one("ped.carrinho", "Carrinho", required=True)
    sequencia = fields.Integer("Ordem", default=10)
    produto_id = fields.Many2one("core.produto", "Produto", check_company=True)
    descricao = fields.Char("Descrição")
    quantidade = fields.Numeric("Quantidade", digits=(16, 4), default=0)
    quantidade_feita = fields.Numeric("Entregue/recebido", digits=(16, 4), default=0)
    pendente = fields.Numeric("Falta", digits=(16, 4), default=0, readonly=True)


def _qtd_carrinhos(rec, campo: str) -> int:
    return rec.env["ped.carrinho"].search_count(Filter.eq(campo, rec.id))


from . import servico as _servico  # noqa: E402,F401  (regras de gravação)

def _conta_bancaria_hook(model, vals, rec):
    """Nome automático (banco + agência + conta). A conta contábil nasce pela regra de automação (regras_conta_bancaria)."""
    env = model.env
    # o nome é automático: Nome do banco | AG: agência | CC:conta-dígito
    atual = dict(rec._records[0]) if rec else {}
    m = {**atual, **vals}
    banco = env["fin.banco"].browse([m["banco_id"]]) if m.get("banco_id") else None
    conta_txt = "".join(str(m.get("numero_conta") or "").split())
    if conta_txt and m.get("digito"):
        conta_txt += "-" + str(m["digito"]).strip()
    agencia = str(m.get("agencia") or "").strip()
    partes = [banco.nome if banco else None, f"AG: {agencia}" if agencia else None, f"CC:{conta_txt}" if conta_txt else None]
    auto = " | ".join(p for p in partes if p)                           # ex.: C6 Bank | AG: 0001 | CC:12642376-8
    if auto:
        vals["nome"] = auto
    elif not m.get("nome"):
        vals["nome"] = "Conta bancária"
    nome = vals.get("nome") or m.get("nome") or "Conta bancária"
    if rec is not None and m.get("conta_id") and nome != atual.get("nome"):
        conta = env["fin.conta"].browse([m["conta_id"]])
        if conta and conta.nome != nome:
            conta.write({"nome": nome})                                  # a conta contábil acompanha o nome da conta bancária
    return vals


def _diario_hook(model, vals, rec):
    """Diário com conta bancária usa a conta contábil dela como conta padrão."""
    cb = vals.get("conta_bancaria_id") if "conta_bancaria_id" in vals else (rec.conta_bancaria_id if rec else None)
    if cb and ("conta_bancaria_id" in vals or "conta_padrao_id" not in vals):
        conta = model.env["fin.conta_bancaria"].browse([cb])
        if conta and conta.conta_id:
            vals["conta_padrao_id"] = conta.conta_id
    return vals


ContaBancaria._vals_hooks.append(_conta_bancaria_hook)
Diario._vals_hooks.append(_diario_hook)



def _item_compra_hook(model, vals, rec):
    """Escolheu o produto: a descrição e o custo vêm do cadastro, e a quantidade começa em 1."""
    if vals.get("produto_id") and not rec:
        p = model.env["core.produto"].browse([vals["produto_id"]])
        if p:
            if not vals.get("descricao"):
                vals["descricao"] = p.nome
            if not vals.get("preco_unitario") and getattr(p, "valor_compra", None) is not None:
                vals["preco_unitario"] = p.valor_compra
            if not vals.get("quantidade"):
                vals["quantidade"] = 1
    vals["subtotal"] = _item_subtotal(vals, dict(rec._records[0]) if rec else {})
    return vals


ItemCompra._vals_hooks.append(_item_compra_hook)


class Analitica(_Empresa):
    """Conta analítica: nasce sozinha no pedido de venda e marca cada lançamento da fatura (rastreio contábil)."""

    _name = "fin.analitica"
    _description = "Conta analítica"
    _order = "nome"
    _rec_name = "nome"

    nome = fields.Char("Conta analítica", required=True)
    venda_id = fields.Many2one("venda.pedido", "Pedido de venda", check_company=True)
    ativo = fields.Boolean("Ativo", default=True)


# Vendedor e comprador nascem com o usuário logado (quando ele tem a pessoa ligada com a marca certa).
# A fatura gerada da venda/compra já informa o vendedor da origem, então herda em vez de usar o logado.
from mooduo.addons.mooduo_core.usuario_padrao import usar_usuario_logado  # noqa: E402

usar_usuario_logado(PedidoVenda, "vendedor_id", "vendedor")
usar_usuario_logado(PedidoCompra, "comprador_id", "comprador")
usar_usuario_logado(Movimento, "vendedor_id", "vendedor", quando=lambda vals: vals.get("tipo") == "venda")
usar_usuario_logado(Movimento, "comprador_id", "comprador", quando=lambda vals: vals.get("tipo") == "compra")
