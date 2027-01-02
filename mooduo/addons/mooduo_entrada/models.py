"""mooduo_entrada — entrada de mercadoria por NF-e (estoque mínimo, nota de entrada, parcelas e conferência)."""

from __future__ import annotations

from decimal import Decimal
from uuid import UUID

from mooduo.orm import AccessError, Filter, Model, computed, fields

TIPOS_NOTA = [("normal", "Normal"), ("uso_consumo", "Uso e Consumo"), ("imobilizado", "Imobilizado")]
# tipo do produto (SPED, registro 0200) que cada tipo de NF-e dá aos produtos cadastrados pela entrada
TIPO_PRODUTO_POR_NOTA = {"normal": "00", "uso_consumo": "07", "imobilizado": "08"}

ESTADOS_NOTA = [("rascunho", "Em conferência dos itens"), ("confirmada", "Confirmada"), ("estornada", "Estornada"),
                ("cancelada", "Cancelada")]
MOTIVOS_AJUSTE = [("erro_contagem", "Erro de contagem"), ("perda_quebra", "Perda ou quebra"),
                  ("vencimento", "Vencimento ou deterioração"), ("roubo_furto", "Roubo ou furto"),
                  ("consumo_interno", "Consumo interno"), ("sobra", "Sobra")]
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
    usuario_id = fields.Many2one("core.user", "Lançado por")
    parceiro_id = fields.Many2one("core.parceiro", "Para quem / de quem")
    motivo = fields.Char("Motivo")
    motivo_ajuste = fields.Selection(MOTIVOS_AJUSTE, "Motivo do ajuste")
    observacao = fields.Text("Observação")
    vencimento = fields.Date("Vencimento do título (compra manual)")
    criado_em = fields.Datetime("Criado em")

    def create_batch(self, rows):
        from mooduo.orm.operacoes import modo_lab

        if rows and modo_lab(self.env.conn):
            raise AccessError("O livro de estoque só recebe lançamentos pelos serviços de origem.")
        return self._create_batch_validando_saida(rows)

    def write(self, vals):
        from mooduo.orm.operacoes import modo_lab

        if vals and self.ids and modo_lab(self.env.conn):
            raise AccessError("Movimentos registrados não podem ser alterados diretamente; utilize o fluxo de estorno.")
        return super().write(vals)

    def _registrar_lote(self, rows):
        """Somente serviços Python nativos; não exposto ao Studio ou à API genérica.

        Mantém ACL, RLS, preparação, hooks e transação do ORM. Não substitui
        a autorização própria de cada operação de origem.
        """
        from mooduo.orm.operacoes import modo_lab

        if rows and modo_lab(self.env.conn):
            cid = self.env.company_id
            if cid is None or any(r.get("company_id", cid) != cid for r in rows):
                raise AccessError("O lançamento deve pertencer à empresa ativa.")
        return self._create_batch_validando_saida(rows)

    def _registrar_movimento(self, row):
        return self._registrar_lote([row])

    def _create_batch_validando_saida(self, rows):
        """Validação geral compartilhada por saídas manuais, PDV, serviços e faturamento."""
        from mooduo.addons.mooduo_settings.models import get_value

        if not rows or isinstance(rows, dict):
            return super().create_batch(rows)
        self.env.acesso.exigir(self._name, "create")
        saidas = [r for r in rows if r.get("tipo") == "saida" and r.get("produto_id") and r.get("ponto_id")]
        if saidas and not getattr(self.env, "_estoque_venda_offline_confirmada", False):
            ids = sorted({str(r["produto_id"]) for r in saidas})
            self.env.conn.execute("SELECT id FROM core_produto WHERE id=ANY(%s::uuid[]) ORDER BY id FOR UPDATE", (ids,))
            saldos = {}
            for r in saidas:
                company = UUID(str(r.get("company_id") or self.env.company_id))
                if company not in self.env.company_ids:
                    raise ValueError("Empresa do movimento não permitida.")
                contexto = self.env.with_company(company)
                if not get_value(contexto, "estoque.validar_saida"):
                    continue
                chave = (company, UUID(str(r["ponto_id"])), UUID(str(r["produto_id"])))
                if chave not in saldos:
                    linha = self.env.conn.execute("""SELECT coalesce(sum(quantidade),0) FROM estoque_movimento
                        WHERE company_id=%s AND ponto_id=%s AND produto_id=%s""", chave).fetchone()
                    saldos[chave] = Decimal(linha[0])
                saldos[chave] += Decimal(str(r.get("quantidade", 0)))
                if saldos[chave] < 0:
                    raise ValueError("Saldo insuficiente no ponto de estoque para concluir esta saída.")
        return super().create_batch(rows)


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
    tipo_nota = fields.Selection(TIPOS_NOTA, "Tipo da NF-e", default="normal",
                                 help="Normal: mercadoria para revenda. Uso e Consumo e Imobilizado definem o tipo do produto cadastrado pela entrada.")
    forma_pgto_sped = fields.Char("Forma de pagamento (SPED)")
    data_entrega = fields.Date("Data de entrega")
    responsavel = fields.Char("Responsável")
    responsavel_id = fields.Many2one("core.parceiro", "Responsável (comprador)", check_company=True,
                                     domain=[["ativo", "=", True], ["eh_funcionario", "=", True], ["eh_comprador", "=", True]])
    tipo_conta = fields.Char("Tipo da conta a pagar")
    grupo_despesa = fields.Char("Grupo de despesa")
    subgrupo_despesa = fields.Char("Subgrupo de despesa")
    ponto_id = fields.Many2one("estoque.ponto", "Ponto de estoque")
    rateio_frete_modo = fields.Selection([("valor", "Em valor"), ("percentual", "Em percentual")], "Rateio do frete",
                                         default="valor")
    rateio_frete = fields.Numeric("Frete a ratear", digits=(14, 4), default=Decimal("0"))
    frete_conferido = fields.Boolean("Frete conferido", default=False,
                                     help="NF-e com CT-e: marcado quando o frete foi indicado ou confirmado como sem frete.")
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
    margem_varejo = fields.Numeric("Margem de varejo (%)", digits=(9, 2))
    atacado_atual = fields.Numeric("Atacado atual", digits=(14, 2))
    atacado_sugerido = fields.Numeric("Atacado sugerido", digits=(14, 2))
    margem_atacado = fields.Numeric("Margem de atacado (%)", digits=(9, 2))
    frete_rateado = fields.Numeric("Frete rateado", digits=(14, 2), default=Decimal("0"))
    outras_rateado = fields.Numeric("Outras despesas rateadas", digits=(14, 2), default=Decimal("0"))
    grupo_tributacao_id = fields.Many2one("fiscal.grupo_tributacao", "Grupo de tributação")
    icms_credito = fields.Numeric("Crédito de ICMS aproveitado", digits=(14, 2), default=Decimal("0"))
    pis_credito = fields.Numeric("Crédito de PIS", digits=(14, 2), default=Decimal("0"))
    cofins_credito = fields.Numeric("Crédito de COFINS", digits=(14, 2), default=Decimal("0"))
    icms_apurado = fields.Numeric("ICMS apurado na entrada", digits=(14, 2), default=Decimal("0"))
    custo_adicional = fields.Numeric("Custo adicional (ST/DIFAL)", digits=(14, 2), default=Decimal("0"))
    apuracao = fields.Char("Apuração")
    calculo = fields.Json("Cálculo do ICMS")
    impostos = fields.Json("Impostos")
    adicionais = fields.Json("Dados adicionais")


GRUPOS_CFOP = [
    ("1", "1 · Entrada interna"),
    ("2", "2 · Entrada de outro estado"),
    ("3", "3 · Entrada do exterior"),
    ("5", "5 · Saída interna"),
    ("6", "6 · Saída para outro estado"),
    ("7", "7 · Saída para o exterior"),
]
AMBITOS_CFOP = [
    ("Entradas · interna", "Entrada no estado"),
    ("Entradas · interestadual", "Entrada de outro estado"),
    ("Entradas · exterior", "Entrada do exterior"),
    ("Saídas · interna", "Saída no estado"),
    ("Saídas · interestadual", "Saída para outro estado"),
    ("Saídas · exterior", "Saída para o exterior"),
]
SAIDA_CFOP = {"5", "6", "7"}
ENTRADA_CFOP = {"1", "2", "3"}


class Cfop(Model):
    """Tabela vigente de CFOP. O código fica com 4 números, como na NF-e."""

    _name = "entrada.cfop"
    _description = "CFOP"
    _company_shareable = True
    _order = "codigo"
    _rec_name = "codigo"

    company_id = fields.Many2one("core.company", "Empresa")
    shared = fields.Boolean("Compartilhado", generated=True)
    ativo = fields.Boolean("Ativo", default=True)
    codigo = fields.Char("Código", required=True, help="4 números, como na NF-e. Ex.: 1102.")
    descricao = fields.Char("Descrição", required=True)
    grupo = fields.Selection(GRUPOS_CFOP, "Grupo", required=True)
    ambito = fields.Selection(AMBITOS_CFOP, "Âmbito", required=True)

    @computed("codigo", "descricao")
    def _compute_display_name(self):
        for r in self:
            c = r.codigo or ""
            bonito = f"{c[0]}.{c[1:]}" if len(c) == 4 else c
            texto = (r.descricao or "").strip()
            if len(texto) > 90:
                texto = texto[:87] + "..."
            r.display_name = f"{bonito} — {texto}" if texto else bonito


def _cfop_hook(model, vals, rec):
    if "codigo" in vals:
        d = "".join(c for c in str(vals.get("codigo") or "") if c.isdigit())
        if len(d) != 4:
            raise ValueError("O CFOP precisa ter 4 números.")
        vals["codigo"] = d
    if "descricao" in vals:
        vals["descricao"] = " ".join(str(vals.get("descricao") or "").split())
        if not vals["descricao"]:
            raise ValueError("Informe a descrição do CFOP.")
    return vals


Cfop._vals_hooks.append(_cfop_hook)


class CfopRegra(Model):
    """De-para único de CFOP: do fornecedor para a entrada e para a devolução de venda e de compra."""

    _name = "entrada.cfop_regra"
    _description = "Padronização de CFOP"
    _company_shareable = True
    _order = "cfop_saida"
    _rec_name = "cfop_saida"

    company_id = fields.Many2one("core.company", "Empresa")
    shared = fields.Boolean("Compartilhado", generated=True)
    ativo = fields.Boolean("Ativo", default=True)
    cfop_saida_id = fields.Many2one(
        "entrada.cfop", "CFOP do fornecedor", required=True,
        domain=[["grupo", "in", ["5", "6", "7"]]],
        help="CFOP de saída que vem no XML. Ex.: 5102.")
    cfop_entrada_id = fields.Many2one(
        "entrada.cfop", "CFOP de entrada", required=True,
        domain=[["grupo", "in", ["1", "2", "3"]]],
        help="CFOP com que a empresa lança a entrada. Ex.: 1102.")
    cfop_saida = fields.Char("CFOP do fornecedor", required=True, help="4 números, preenchidos a partir do CFOP escolhido.")
    cfop_entrada = fields.Char("CFOP de entrada", required=True, help="4 números, preenchidos a partir do CFOP escolhido.")
    cfop_devolucao_venda_id = fields.Many2one(
        "entrada.cfop", "CFOP de devolução de venda",
        domain=[["grupo", "in", ["1", "2", "3"]]],
        help="Quando a venda saiu com o CFOP do fornecedor (ex.: 5102), a devolução entra com este (ex.: 1202).")
    cfop_devolucao_compra_id = fields.Many2one(
        "entrada.cfop", "CFOP de devolução de compra",
        domain=[["grupo", "in", ["5", "6", "7"]]],
        help="Quando a entrada usou o CFOP de entrada (ex.: 1102 ou 1403), a devolução sai com este (ex.: 5202 ou 5411).")
    cfop_devolucao_venda = fields.Char("CFOP de devolução de venda", help="4 números. Ex.: 1202.")
    cfop_devolucao_compra = fields.Char("CFOP de devolução de compra", help="4 números. Ex.: 5202.")
    nome = fields.Char("Quando usar", help="Ex.: venda de mercadoria, substituição tributária.")

    @computed("cfop_saida", "cfop_entrada")
    def _compute_display_name(self):
        for r in self:
            r.display_name = f"{r.cfop_saida} → {r.cfop_entrada}" + (
                f" (dev. venda {r.cfop_devolucao_venda})" if r.cfop_devolucao_venda else "")


def _cfop_da_tabela(model, codigo, grupos, rotulo, lado):
    achados = model.env["entrada.cfop"].search(Filter.and_(
        Filter.eq("codigo", codigo), Filter.eq("ativo", True)))
    propria = next((r for r in achados if r.company_id == model.env.company_id), None)
    geral = next((r for r in achados if r.company_id is None), None)
    escolhido = propria or geral
    if not escolhido:
        raise ValueError(f"{rotulo} {codigo} não está na tabela de CFOP vigente.")
    if (escolhido.grupo or "") not in grupos:
        raise ValueError(f"{rotulo} precisa ser um CFOP de {lado}.")
    if not escolhido.ativo:
        raise ValueError(f"{rotulo} {codigo} está inativo na tabela de CFOP.")
    return escolhido


def _cfop_regra_hook(model, vals, rec):
    def lado(campo_id, campo, grupos, rotulo, lado_nome):
        if vals.get(campo_id):
            cf = model.env["entrada.cfop"].browse([vals[campo_id]])
            if not cf:
                raise ValueError(f"{rotulo} não encontrado na tabela de CFOP.")
            if (cf.grupo or "") not in grupos:
                raise ValueError(f"{rotulo} precisa ser um CFOP de {lado_nome}.")
            if not cf.ativo:
                raise ValueError(f"{rotulo} está inativo na tabela de CFOP.")
            vals[campo] = cf.codigo
        elif campo in vals or rec is None:
            d = "".join(c for c in str(vals.get(campo) or "") if c.isdigit())
            if len(d) != 4:
                raise ValueError(f"Escolha o {rotulo.lower()} na tabela de CFOP.")
            vals[campo] = d
            vals[campo_id] = _cfop_da_tabela(model, d, grupos, rotulo, lado_nome).id

    def lado_opcional(campo_id, campo, grupos, rotulo, lado_nome):
        vazio = not vals.get(campo_id) and not str(vals.get(campo) or "").strip()
        if vazio:
            if rec is None or campo in vals or campo_id in vals:
                vals[campo] = None
                if campo_id in vals or rec is None:
                    vals[campo_id] = None
            return
        lado(campo_id, campo, grupos, rotulo, lado_nome)

    lado("cfop_saida_id", "cfop_saida", SAIDA_CFOP, "CFOP do fornecedor", "saída")
    lado("cfop_entrada_id", "cfop_entrada", ENTRADA_CFOP, "CFOP de entrada", "entrada")
    lado_opcional("cfop_devolucao_venda_id", "cfop_devolucao_venda", ENTRADA_CFOP,
                  "CFOP de devolução de venda", "entrada")
    lado_opcional("cfop_devolucao_compra_id", "cfop_devolucao_compra", SAIDA_CFOP,
                  "CFOP de devolução de compra", "saída")
    if "nome" in vals:
        vals["nome"] = str(vals.get("nome") or "").strip() or None
    return vals


CfopRegra._vals_hooks.append(_cfop_regra_hook)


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

from .lotes import lote_hook as _lote_hook  # noqa: E402  (regra de lote de medicamentos e vacinas)
Movimento._vals_hooks.append(_lote_hook)


# Responsável (comprador) da nota de entrada nasce com o usuário logado, se ele for comprador.
from mooduo.addons.mooduo_core.usuario_padrao import usar_usuario_logado  # noqa: E402

usar_usuario_logado(Nota, "responsavel_id", "comprador")
