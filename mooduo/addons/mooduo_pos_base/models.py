"""PDV base: caixa do terminal, sessão, venda e pagamento.

O caixa pertence ao terminal da empresa. A pessoa que entra registra a
movimentação nele; não existe um caixa por usuário. Cancelar venda depende
do grupo de acesso e, quando permitido, pede justificativa de 15 a 255
caracteres (o tamanho que a NFC-e exige).
"""

from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP

from mooduo import clock
from mooduo.orm import Filter, Model, computed, fields

PESO = {"kg", "g", "ton"}
CENT = Decimal("0.01")
MIL = Decimal("0.001")

PROTOCOLOS_BALANCA = [
    ("manual", "Digitada no caixa"),
    ("toledo", "Toledo (checkout)"),
    ("filizola", "Filizola (checkout)"),
    ("urano", "Urano (checkout)"),
    ("etiqueta", "Etiqueta de balança"),
]
ESTADOS_SESSAO = [("aberta", "Aberta"), ("fechada", "Fechada")]
TIPOS_MOVIMENTO_CAIXA = [
    ("abertura", "Abertura"),
    ("venda", "Venda"),
    ("recebimento", "Recebimento de título"),
    ("suprimento", "Suprimento"),
    ("sangria", "Sangria"),
    ("estorno", "Estorno"),
    ("fechamento", "Fechamento"),
]
ESTADOS_VENDA = [
    ("rascunho", "Em andamento"),
    ("suspensa", "Suspensa"),
    ("paga", "Paga"),
    ("cancelada", "Cancelada"),
    ("descartada", "Descartada"),
]
MODALIDADES = [
    ("balcao", "Balcão"),
    ("salao", "Salão"),
    ("retirada", "Retirada"),
    ("delivery", "Delivery"),
]
TIPOS_DESCONTO = [("nenhum", "Sem desconto"), ("percentual", "Percentual"), ("valor", "Valor")]
ORIGENS_QTD = [
    ("digitada", "Digitada"),
    ("balanca", "Balança de checkout"),
    ("etiqueta", "Etiqueta de balança"),
]
TIPOS_LOG = [
    ("cancelamento", "Cancelamento"),
    ("desconto", "Desconto"),
    ("sangria", "Sangria"),
    ("suprimento", "Suprimento"),
    ("abertura", "Abertura"),
    ("fechamento", "Fechamento"),
    ("recebimento", "Recebimento de título"),
    ("transferencia", "Transferência"),
    ("computador", "Caixa de outro computador"),
]


def _dinheiro(valor) -> Decimal:
    return Decimal(str(valor if valor not in (None, "") else 0)).quantize(CENT, ROUND_HALF_UP)


def _qtd(valor) -> Decimal:
    return Decimal(str(valor if valor not in (None, "") else 0)).quantize(MIL, ROUND_HALF_UP)


def _texto(valor) -> str:
    return str(valor or "").strip()


class _Empresa(Model):
    _company_scoped = True
    company_id = fields.Many2one("core.company", "Empresa", required=True)


class _Sincronizado(_Empresa):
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


class Caixa(_Sincronizado):
    """Terminal de caixa da empresa. A sessão aberta é deste terminal, não de uma pessoa."""

    _name = "fin.caixa"
    _description = "Caixa"
    _order = "codigo, nome"
    _rec_name = "nome"

    codigo = fields.Char("Código", required=True, help="Identifica o terminal. Ex.: CX01.")
    nome = fields.Char("Nome", required=True, help="Nome que aparece para quem opera. Ex.: Caixa 1.")
    ativo = fields.Boolean("Ativo", default=True)
    balanca_ativa = fields.Boolean(
        "Balança de checkout", default=False,
        help="Lê o peso no caixa na hora da venda. Sem balança, o peso é digitado.")
    balanca_protocolo = fields.Selection(
        PROTOCOLOS_BALANCA, "Protocolo da balança", default="manual",
        help="Toledo, Filizola e Urano são balanças de checkout. Etiqueta lê o código impresso na seção.")
    balanca_porta = fields.Char("Porta da balança", help="Ex.: COM3. Vazio enquanto a balança não está ligada.")
    balanca_velocidade = fields.Integer("Velocidade da balança", default=9600)
    etiqueta_prefixo = fields.Char(
        "Prefixo da etiqueta", default="2",
        help="Primeiro dígito do código de barras que a balança de etiquetas imprime. O usual é 2.")
    nome_computador = fields.Char(
        "Nome do computador", help="Nome da máquina onde o caixa roda. Capturado na criação; pode ser corrigido.")
    ip_local = fields.Char("IP local", help="Endereço IP da máquina na rede local. Ex.: 192.168.0.20.")
    mac = fields.Char("Endereço MAC", help="MAC da placa de rede da máquina. Ex.: 00:1A:2B:3C:4D:5E.")
    identificador_dispositivo = fields.Char(
        "Identificador do dispositivo", help="Identificador da máquina (GUID do Windows ou id do Linux).")
    identificador_terminal = fields.Char(
        "Identificador do terminal", help="Código único deste caixa. Gerado na criação e não muda.")

    @computed("codigo", "nome")
    def _compute_display_name(self):
        for r in self:
            r.display_name = f"{r.codigo} {r.nome}" if r.codigo else r.nome


class SessaoCaixa(_Sincronizado):
    _name = "fin.sessao_caixa"
    _description = "Sessão de caixa"
    _order = "aberta_em desc"
    _rec_name = "estado"

    caixa_id = fields.Many2one("fin.caixa", "Caixa", required=True, check_company=True)
    estado = fields.Selection(ESTADOS_SESSAO, "Situação", required=True, default="aberta")
    fundo_troco = fields.Monetary("Fundo de troco", required=True)
    aberta_em = fields.Datetime("Aberta em")
    aberta_por = fields.Many2one("core.user", "Aberta por")
    fechada_em = fields.Datetime("Fechada em")
    fechada_por = fields.Many2one("core.user", "Fechada por")
    observacao = fields.Text("Observação")
    movimento_ids = fields.One2many("fin.movimento_caixa", "sessao_id", "Movimentos")
    forma_ids = fields.One2many("fin.sessao_forma", "sessao_id", "Conferência por forma", editable=True)

    @computed("caixa_id", "estado")
    def _compute_display_name(self):
        for r in self:
            caixa = r.env["fin.caixa"].browse([r.caixa_id]) if r.caixa_id else None
            rotulo = f"{caixa.codigo} {caixa.nome}" if caixa else "Caixa"
            r.display_name = f"{rotulo} ({'aberto' if r.estado == 'aberta' else 'fechado'})"


class MovimentoCaixa(_Sincronizado):
    _name = "fin.movimento_caixa"
    _description = "Movimento de caixa"
    _order = "criado_em desc"
    _rec_name = "tipo"

    sessao_id = fields.Many2one("fin.sessao_caixa", "Sessão", required=True, check_company=True)
    tipo = fields.Selection(TIPOS_MOVIMENTO_CAIXA, "Tipo", required=True)
    forma_id = fields.Many2one("pgto.forma", "Forma de pagamento", check_company=True)
    valor = fields.Monetary("Valor", required=True)
    usuario_id = fields.Many2one("core.user", "Operador")
    origem_modelo = fields.Char("Origem")
    origem_id = fields.UUID("Documento de origem")
    motivo = fields.Text("Motivo")
    criado_em = fields.Datetime("Criado em")


class SessaoForma(_Empresa):
    """Valor do sistema e valor contado de uma forma, no fechamento do caixa."""

    _name = "fin.sessao_forma"
    _description = "Conferência da forma de pagamento"
    _order = "forma_id"
    _rec_name = "forma_id"
    _embedded = True

    sessao_id = fields.Many2one("fin.sessao_caixa", "Sessão", required=True)
    forma_id = fields.Many2one("pgto.forma", "Forma de pagamento", required=True, check_company=True)
    valor_sistema = fields.Monetary("Valor do sistema", default=0)
    valor_contado = fields.Monetary("Valor contado", default=0)
    diferenca = fields.Monetary("Diferença", generated=True)


class Venda(_Sincronizado):
    _name = "pos.venda"
    _description = "Venda"
    _order = "local_created_at desc"
    _rec_name = "numero"

    caixa_id = fields.Many2one("fin.caixa", "Caixa", required=True, check_company=True)
    sessao_id = fields.Many2one("fin.sessao_caixa", "Sessão de caixa", check_company=True)
    numero = fields.Char("Número")
    estado = fields.Selection(ESTADOS_VENDA, "Situação", required=True, default="rascunho")
    modalidade = fields.Selection(MODALIDADES, "Modalidade", required=True, default="balcao")
    cliente_id = fields.Many2one("core.parceiro", "Cliente", check_company=True)
    cliente_documento = fields.Char("CPF/CNPJ", help="Opcional. A venda segue sem cliente.")
    cliente_nome = fields.Char("Nome do cliente")
    usuario_id = fields.Many2one("core.user", "Operador")
    total_bruto = fields.Monetary("Total bruto", default=0)
    desconto_tipo = fields.Selection(TIPOS_DESCONTO, "Desconto no total", default="nenhum")
    desconto_percentual = fields.Numeric("Desconto no total (%)", digits=(8, 4), default=0)
    desconto_valor = fields.Monetary("Desconto no total (R$)", default=0)
    desconto = fields.Monetary("Desconto", default=0)
    total_liquido = fields.Monetary("Total", default=0)
    justificativa = fields.Text(
        "Justificativa",
        help="Obrigatória para cancelar. De 15 a 255 caracteres, como a NFC-e pede.")
    suspensa_em = fields.Datetime("Suspensa em")
    paga_em = fields.Datetime("Paga em")
    cancelada_em = fields.Datetime("Cancelada em")
    documento_fiscal_id = fields.Many2one("fiscal.emitido", "Documento fiscal", check_company=True)
    movimento_id = fields.Many2one(
        "fin.movimento", "Fatura", check_company=True,
        help="Fatura de cliente gerada ao fechar a venda.")
    item_ids = fields.One2many("pos.venda_item", "venda_id", "Itens", editable=True)
    pagamento_ids = fields.One2many("pos.pagamento", "venda_id", "Pagamentos", editable=True)

    def create_batch(self, rows):
        from mooduo.orm.operacoes import modo_lab

        if rows and modo_lab(self.env.conn):
            from .desconto_lab import CAMPOS_DESCONTO

            # Um novo cupom nasce sem desconto total. A alteração passa pela
            # venda persistida e sua trava; não existe desconto inicial oculto.
            if any(r.get("desconto_tipo") not in (None, "", "nenhum") or
                   any(_dinheiro(r.get(k)) != 0 for k in CAMPOS_DESCONTO - {"desconto_tipo"}) for r in rows):
                raise ValueError("Crie a venda sem desconto total e aplique o desconto em seguida.")
            if any(str(r.get("company_id") or self.env.company_id) != str(self.env.company_id) for r in rows):
                raise ValueError("Venda de outra empresa.")
            with self.env.conn.transaction():
                return super().create_batch(rows)
        return super().create_batch(rows)

    def write(self, vals, *, motivo=None, somente_vazia=False):
        from mooduo.orm.operacoes import exigir_no_lab, modo_lab

        if not self or not modo_lab(self.env.conn):
            return super().write(vals)
        from .auditoria_item import registrar_descarte, resumo_descarte, travar_venda
        from .desconto_lab import CAMPOS_DESCONTO, conferir, snapshot

        with self.env.conn.transaction():
            for rec in sorted(self, key=lambda r: str(r.id)):
                anterior = travar_venda(self.env, rec.id)
                atual = self.browse([rec.id])
                if not atual:
                    raise ValueError("Venda inacessível.")
                if "company_id" in vals and vals["company_id"] != atual.company_id:
                    raise ValueError("Não é permitido transferir a venda para outra empresa.")
                novo = vals.get("estado", anterior)
                desconto = bool(CAMPOS_DESCONTO & vals.keys())
                if desconto and (anterior != "rascunho" or novo != anterior or "item_ids" in vals):
                    raise ValueError("Altere o desconto em uma operação separada, na venda em andamento.")
                if anterior == "descartada":
                    if vals == {"estado": "descartada"}:
                        continue
                    raise ValueError("Uma venda descartada não pode ser alterada ou reaberta.")
                # Encerrar a venda não pode ser desfeito por uma escrita ORM
                # para contornar as travas de edição dos itens. O cancelamento
                # nativo de uma venda paga continua no seu fluxo próprio.
                if anterior in ("paga", "cancelada") and novo != anterior:
                    if not (anterior == "paga" and novo == "cancelada"):
                        raise ValueError("Uma venda encerrada não pode ser reaberta.")
                if novo == "descartada" and anterior != novo:
                    if anterior not in ("rascunho", "suspensa"):
                        raise ValueError("Só dá para descartar venda em andamento ou suspensa.")
                    if set(vals) != {"estado"}:
                        raise ValueError("Descarte a venda em uma operação separada.")
                    resumo = resumo_descarte(self.env, rec.id)
                    if resumo[0] and somente_vazia:
                        raise ValueError("Este terminal já tem uma venda em andamento. Suspenda ou descarte antes de retomar.")
                    if resumo[0]:
                        exigir_no_lab(self.env, "pdv.descartar", empresa=atual.company_id)
                    super(Venda, atual).write(vals)
                    if resumo[0]:
                        registrar_descarte(self.env, rec.id, anterior, resumo, motivo)
                else:
                    antes = snapshot(self.env, rec.id) if desconto else None
                    super(Venda, atual).write(vals)
                    if antes is not None:
                        conferir(self.env, rec.id, antes, motivo)
            object.__setattr__(self, "_records", self.browse(self.ids)._records)
        return self

    @computed("numero", "estado")
    def _compute_display_name(self):
        for r in self:
            r.display_name = r.numero or "Venda em andamento"


class VendaItem(_Empresa):
    _name = "pos.venda_item"
    _description = "Item da venda"
    _order = "sequencia, id"
    _rec_name = "descricao"
    _embedded = True

    venda_id = fields.Many2one("pos.venda", "Venda", required=True)
    sequencia = fields.Integer("Ordem", default=10)
    produto_id = fields.Many2one("core.produto", "Produto", required=True, check_company=True)
    descricao = fields.Char("Descrição", required=True)
    codigo = fields.Char("Código")
    gtin = fields.Char("Código de barras")
    uom = fields.Char("Unidade", default="un")
    pesado = fields.Boolean("Vendido por peso", default=False)
    quantidade = fields.Numeric("Quantidade", digits=(16, 3), required=True)
    origem_quantidade = fields.Selection(ORIGENS_QTD, "Origem da quantidade", default="digitada")
    leitura_balanca = fields.Char("Leitura da balança")
    balanca_estavel = fields.Boolean("Peso estável", default=False)
    preco_unitario = fields.Monetary("Preço unitário", required=True)
    desconto_tipo = fields.Selection(TIPOS_DESCONTO, "Desconto", default="nenhum")
    desconto_percentual = fields.Numeric("Desconto (%)", digits=(8, 4), default=0)
    desconto_valor = fields.Monetary("Desconto (R$)", default=0)
    desconto = fields.Monetary("Desconto aplicado", default=0)
    subtotal = fields.Monetary("Subtotal", default=0)

    def create_batch(self, rows):
        from mooduo.orm.operacoes import modo_lab

        if not rows or not modo_lab(self.env.conn):
            return super().create_batch(rows)
        from .auditoria_item import travar_venda
        from .desconto_lab import conferir, snapshot

        # A inclusão e o descarte usam a mesma trava; um rascunho que deixou
        # de estar vazio não pode ser descartado sem passar pela permissão.
        with self.env.conn.transaction():
            snapshots = {}
            for venda_id in sorted({str(r.get("venda_id")) for r in rows}):
                if venda_id == "None":
                    raise ValueError("Escolha a venda.")
                if travar_venda(self.env, venda_id) != "rascunho":
                    raise ValueError("Somente vendas em andamento podem receber itens.")
                snapshots[venda_id] = snapshot(self.env, venda_id)
            if any(str(r.get("company_id") or self.env.company_id) != str(self.env.company_id) for r in rows):
                raise ValueError("Item de outra empresa.")
            criados = super().create_batch(rows)
            for venda_id, antes in snapshots.items():
                conferir(self.env, venda_id, antes)
            return criados

    def write(self, vals, *, motivo=None):
        from mooduo.orm.operacoes import exigir_no_lab, modo_lab

        if not self or not modo_lab(self.env.conn):
            return super().write(vals)
        from .auditoria_item import contexto, registrar
        from .desconto_lab import conferir, snapshot

        # Não deixar um lote parcialmente alterado se qualquer autorização ou log falhar.
        ids = self.ids
        with self.env.conn.transaction():
            for item in sorted(self, key=lambda r: (str(r.venda_id), str(r.id))):
                atual = contexto(item)
                antes = dict(atual._records[0])
                for campo in ("company_id", "venda_id", "produto_id"):
                    if campo in vals and vals[campo] != antes[campo]:
                        raise ValueError("Não é permitido transferir a identidade de um item.")
                reducao = "quantidade" in vals and _qtd(vals["quantidade"]) < antes["quantidade"]
                if reducao:
                    exigir_no_lab(self.env, "pdv.reduzir_quantidade", empresa=atual.company_id)
                desconto_anterior = snapshot(self.env, atual.venda_id)
                super(VendaItem, atual).write(vals)
                conferir(self.env, atual.venda_id, desconto_anterior, motivo)
                if atual.quantidade < antes["quantidade"]:
                    registrar(self.env, "pdv.reduzir_quantidade", antes, atual, motivo=motivo)
            object.__setattr__(self, "_records", self.browse(ids)._records)
        return self

    def unlink(self, *, motivo=None):
        from mooduo.orm.operacoes import exigir_no_lab, modo_lab

        if not self or not modo_lab(self.env.conn):
            return super().unlink()
        from .auditoria_item import contexto, registrar
        from .desconto_lab import conferir, snapshot

        with self.env.conn.transaction():
            for item in sorted(self, key=lambda r: (str(r.venda_id), str(r.id))):
                atual = contexto(item)
                exigir_no_lab(self.env, "pdv.retirar_item", empresa=atual.company_id)
                antes = dict(atual._records[0])
                desconto_anterior = snapshot(self.env, atual.venda_id)
                super(VendaItem, atual).unlink()
                conferir(self.env, antes["venda_id"], desconto_anterior, motivo)
                registrar(self.env, "pdv.retirar_item", antes, motivo=motivo)


class Pagamento(_Empresa):
    """Uma fatia do recebimento. Crediário guarda o título em movimento_id e a parcela em aberto."""

    _name = "pos.pagamento"
    _description = "Pagamento da venda"
    _order = "criado_em"
    _rec_name = "valor"
    _embedded = True

    venda_id = fields.Many2one("pos.venda", "Venda", required=True)
    forma_id = fields.Many2one("pgto.forma", "Forma de pagamento", required=True, check_company=True)
    valor = fields.Monetary("Valor aplicado", required=True)
    valor_recebido = fields.Monetary("Valor recebido", required=True)
    troco = fields.Monetary("Troco", default=0)
    movimento_id = fields.Many2one(
        "fin.movimento", "Título a receber", check_company=True,
        help="Preenchido no crediário: a fatura do cliente fica em aberto.")
    parcela_id = fields.Many2one(
        "fin.parcela", "Parcela em aberto", check_company=True,
        help="Parcela do crediário que ainda não foi recebida.")
    nsu = fields.Char("NSU")
    autorizacao = fields.Char("Autorização")
    criado_em = fields.Datetime("Criado em")


class RegraGrupo(Model):
    """O que o grupo pode fazer no caixa. Cancelar é uma escolha do grupo, não um papel fixo."""

    _name = "pos.regra_grupo"
    _description = "Permissão do PDV por grupo"
    _order = "grupo_id"
    _rec_name = "grupo_id"

    grupo_id = fields.Many2one("acesso.grupo", "Grupo", required=True)
    pode_cancelar = fields.Boolean(
        "Pode cancelar venda", default=False,
        help="Quem está neste grupo cancela venda. O cancelamento sempre pede justificativa.")
    pode_autorizar_desconto = fields.Boolean(
        "Pode autorizar desconto", default=False,
        help="Autoriza desconto acima do limite configurado na empresa.")


class Log(_Empresa):
    _name = "pos.log"
    _description = "Log do caixa"
    _order = "criado_em desc"
    _rec_name = "tipo"

    tipo = fields.Selection(TIPOS_LOG, "Operação", required=True)
    venda_id = fields.Many2one("pos.venda", "Venda", check_company=True)
    sessao_id = fields.Many2one("fin.sessao_caixa", "Sessão", check_company=True)
    usuario_id = fields.Many2one("core.user", "Operador")
    justificativa = fields.Text("Justificativa")
    detalhe = fields.Json("Detalhe")
    criado_em = fields.Datetime("Criado em")


def _caixa_hook(model, vals, rec):
    cur = dict(rec._records[0]) if rec else {}
    nome = _texto(vals.get("nome", cur.get("nome")))
    codigo = _texto(vals.get("codigo", cur.get("codigo")))
    if not nome:
        raise ValueError("Preencha o nome do caixa.")
    if not codigo:
        raise ValueError("Preencha o código do caixa.")
    vals["nome"] = nome
    vals["codigo"] = codigo
    if "balanca_velocidade" in vals and vals["balanca_velocidade"] not in (None, ""):
        try:
            velocidade = int(vals["balanca_velocidade"])
        except (TypeError, ValueError):
            raise ValueError("Velocidade da balança: use um número inteiro, por exemplo 9600.") from None
        if velocidade <= 0:
            raise ValueError("Velocidade da balança: use um número maior que zero.")
        vals["balanca_velocidade"] = velocidade
    if "etiqueta_prefixo" in vals and vals["etiqueta_prefixo"] not in (None, ""):
        prefixo = _texto(vals["etiqueta_prefixo"])
        if not prefixo.isdigit():
            raise ValueError("Prefixo da etiqueta: use só dígitos. O usual é 2.")
        vals["etiqueta_prefixo"] = prefixo
    outros = model.search(Filter.eq("codigo", codigo))
    meu = cur.get("id")
    if any(r.id != meu for r in outros):
        raise ValueError(f"Já existe um caixa com o código {codigo} nesta empresa.")
    return vals


def _sessao_hook(model, vals, rec):
    cur = dict(rec._records[0]) if rec else {}
    estado = vals.get("estado", cur.get("estado") or "aberta")
    if "fundo_troco" in vals or rec is None:
        fundo = _dinheiro(vals.get("fundo_troco", cur.get("fundo_troco")))
        if fundo < 0:
            raise ValueError("O fundo de troco não pode ser negativo.")
        vals["fundo_troco"] = fundo
    if estado == "aberta":
        caixa_id = vals.get("caixa_id", cur.get("caixa_id"))
        if not caixa_id:
            raise ValueError("Escolha o caixa (terminal) para abrir.")
        outros = model.search(Filter.and_(Filter.eq("caixa_id", caixa_id), Filter.eq("estado", "aberta")))
        meu = cur.get("id")
        if any(r.id != meu for r in outros):
            raise ValueError("Este terminal já tem um caixa aberto. Feche esse caixa antes de abrir outro.")
    if estado == "fechada" and not vals.get("fechada_em") and not cur.get("fechada_em"):
        vals["fechada_em"] = clock.now()
    if rec is None and "aberta_em" not in vals:
        vals["aberta_em"] = clock.now()
    return vals


def dinheiro_na_gaveta(env, sessao_id, ignorar_id=None) -> Decimal:
    """Dinheiro que deve estar na gaveta agora: fundo de troco + vendas, recebimentos e suprimentos em dinheiro
    - sangrias e estornos em dinheiro. A venda já entra pelo valor pago (o troco não entra na gaveta).
    Mesma conta da conferência do fechamento (``caixa.sistema_por_forma``)."""
    sessao = env["fin.sessao_caixa"].browse([sessao_id])
    if not sessao:
        return Decimal("0.00")
    dinheiro = {f.id for f in env["pgto.forma"].search(Filter.eq("tipo", "dinheiro"), limit=500)}
    saldo = _dinheiro(sessao.fundo_troco)
    for m in env["fin.movimento_caixa"].search(Filter.eq("sessao_id", sessao.id), limit=20000):
        if m.id == ignorar_id or m.tipo not in ("venda", "recebimento", "suprimento", "sangria", "estorno"):
            continue
        if m.forma_id is not None and m.forma_id not in dinheiro:
            continue                       # cartão, PIX...: não está na gaveta
        valor = _dinheiro(m.valor)
        saldo += valor if m.tipo in ("venda", "recebimento", "suprimento") else -valor
    return saldo


def _checar_sangria(model, sessao_id, valor: Decimal, ignorar_id=None) -> None:
    """Sangria não tira mais dinheiro do que há na gaveta (vale para a tela, a API e qualquer outro caminho)."""
    if not sessao_id:
        return
    import uuid as _uuid

    try:
        sessao_id = _uuid.UUID(str(sessao_id))
    except (ValueError, TypeError, AttributeError):
        return                              # id inválido: a validação da sessão responde adiante
    # trava a sessão: duas sangrias ao mesmo tempo não passam juntas do saldo
    model.env.conn.execute("SELECT 1 FROM fin_sessao_caixa WHERE id = %s FOR UPDATE", (sessao_id,))
    disponivel = dinheiro_na_gaveta(model.env, sessao_id, ignorar_id)
    if valor > disponivel:
        texto = f"{max(disponivel, Decimal('0.00')):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
        raise ValueError(f"A sangria passa do dinheiro que há na gaveta. Disponível agora: R$ {texto}.")


def _movimento_hook(model, vals, rec):
    cur = dict(rec._records[0]) if rec else {}
    tipo = vals.get("tipo", cur.get("tipo"))
    if not tipo:
        raise ValueError("Escolha o tipo do movimento de caixa.")
    if "valor" in vals or rec is None:
        valor = _dinheiro(vals.get("valor", cur.get("valor")))
        if tipo == "abertura" and valor < 0:
            raise ValueError("O fundo de troco não pode ser negativo.")
        if tipo in ("venda", "recebimento", "suprimento", "sangria", "estorno") and valor <= 0:
            raise ValueError("Informe um valor maior que zero.")
        vals["valor"] = valor
    if tipo in ("sangria", "suprimento"):
        motivo = _texto(vals.get("motivo", cur.get("motivo")))
        if len(motivo) < 3:
            raise ValueError("Informe o motivo da sangria ou do suprimento, com pelo menos 3 caracteres.")
        vals["motivo"] = motivo
    if tipo == "sangria" and ("valor" in vals or "sessao_id" in vals or rec is None):
        _checar_sangria(model, vals.get("sessao_id", cur.get("sessao_id")), vals["valor"] if "valor" in vals
                        else _dinheiro(cur.get("valor")), cur.get("id"))
    if rec is None and "criado_em" not in vals:
        vals["criado_em"] = clock.now()
    return vals


def _desconto_da_linha(bruto: Decimal, tipo: str, percentual, valor) -> Decimal:
    if tipo == "percentual":
        pct = Decimal(str(percentual or 0))
        if pct < 0 or pct > 100:
            raise ValueError("O desconto percentual precisa ficar entre 0 e 100.")
        return (bruto * pct / Decimal("100")).quantize(CENT, ROUND_HALF_UP)
    if tipo == "valor":
        fixo = _dinheiro(valor)
        if fixo < 0:
            raise ValueError("O desconto não pode ser negativo.")
        return fixo
    return Decimal("0.00")


def _item_hook(model, vals, rec):
    cur = dict(rec._records[0]) if rec else {}
    m = {**cur, **vals}
    if not m.get("produto_id"):
        raise ValueError("Escolha o produto.")
    descricao = _texto(m.get("descricao"))
    if not descricao:
        raise ValueError("Preencha a descrição do item.")
    vals["descricao"] = descricao
    qtd = _qtd(m.get("quantidade"))
    if rec and "quantidade" in vals and qtd < _qtd(cur.get("quantidade")):
        from mooduo.orm.operacoes import exigir_no_lab

        exigir_no_lab(model.env, "pdv.reduzir_quantidade", empresa=cur.get("company_id"))
    if qtd <= 0:
        raise ValueError("A quantidade precisa ser maior que zero.")
    vals["quantidade"] = qtd
    preco = _dinheiro(m.get("preco_unitario"))
    if preco < 0:
        raise ValueError("O preço unitário não pode ser negativo.")
    vals["preco_unitario"] = preco
    uom = _texto(m.get("uom") or "un") or "un"
    vals["uom"] = uom
    vals["pesado"] = uom in PESO
    bruto = (qtd * preco).quantize(CENT, ROUND_HALF_UP)
    tipo = m.get("desconto_tipo") or "nenhum"
    desconto = _desconto_da_linha(bruto, tipo, m.get("desconto_percentual"), m.get("desconto_valor"))
    if desconto > bruto:
        raise ValueError("O desconto do item não pode ser maior que o valor do item.")
    vals["desconto"] = desconto
    vals["subtotal"] = bruto - desconto
    return vals


def _documento(valor: str) -> str:
    digitos = "".join(c for c in valor if c.isdigit())
    if len(digitos) not in (11, 14):
        raise ValueError("Informe um CPF com 11 dígitos ou um CNPJ com 14.")
    return digitos


def _venda_hook(model, vals, rec):
    cur = dict(rec._records[0]) if rec else {}
    estado = vals.get("estado", cur.get("estado") or "rascunho")
    if "cliente_documento" in vals and vals["cliente_documento"]:
        vals["cliente_documento"] = _documento(_texto(vals["cliente_documento"]))
    if estado == "suspensa" and not vals.get("suspensa_em") and not cur.get("suspensa_em"):
        vals["suspensa_em"] = clock.now()
    if estado == "paga" and not vals.get("paga_em") and not cur.get("paga_em"):
        vals["paga_em"] = clock.now()
    if estado == "cancelada":
        texto = _texto(vals.get("justificativa", cur.get("justificativa")))
        if len(texto) < 15 or len(texto) > 255:
            raise ValueError(
                "A justificativa do cancelamento precisa ter entre 15 e 255 caracteres. A NFC-e exige esse tamanho.")
        vals["justificativa"] = texto
        if not vals.get("cancelada_em") and not cur.get("cancelada_em"):
            vals["cancelada_em"] = clock.now()
        if not vals.get("sessao_id") and not cur.get("sessao_id"):
            raise ValueError("Esta venda não está num caixa aberto. Não há o que cancelar.")
    for campo, rotulo in (("total_bruto", "O total bruto"), ("desconto", "O desconto"), ("total_liquido", "O total")):
        if campo in vals and _dinheiro(vals[campo]) < 0:
            raise ValueError(f"{rotulo} não pode ser negativo.")
    return vals


def _pagamento_hook(model, vals, rec):
    cur = dict(rec._records[0]) if rec else {}
    m = {**cur, **vals}
    if not m.get("forma_id"):
        raise ValueError("Escolha a forma de pagamento.")
    valor = _dinheiro(m.get("valor"))
    if valor <= 0:
        raise ValueError("O valor do pagamento precisa ser maior que zero.")
    recebido = _dinheiro(m.get("valor_recebido", valor))
    if recebido < valor:
        raise ValueError("O valor recebido não pode ser menor que o valor do pagamento.")
    troco = (recebido - valor).quantize(CENT, ROUND_HALF_UP)
    forma = model.env["pgto.forma"].browse([m["forma_id"]])
    if forma and forma.tipo != "dinheiro" and troco > 0:
        raise ValueError("Troco só existe no pagamento em dinheiro.")
    vals["valor"] = valor
    vals["valor_recebido"] = recebido
    vals["troco"] = troco
    if rec is None and "criado_em" not in vals:
        vals["criado_em"] = clock.now()
    return vals


def _regra_hook(model, vals, rec):
    from mooduo.addons.mooduo_core.models import _so_admin

    _so_admin(model.env, "quem pode cancelar venda e autorizar desconto")
    if rec is None and not vals.get("grupo_id"):
        raise ValueError("Escolha o grupo de acesso.")
    return vals


def _log_hook(model, vals, rec):
    cur = dict(rec._records[0]) if rec else {}
    tipo = vals.get("tipo", cur.get("tipo"))
    if tipo == "cancelamento":
        texto = _texto(vals.get("justificativa", cur.get("justificativa")))
        if len(texto) < 15 or len(texto) > 255:
            raise ValueError(
                "A justificativa do cancelamento precisa ter entre 15 e 255 caracteres. A NFC-e exige esse tamanho.")
        vals["justificativa"] = texto
    if rec is None and "criado_em" not in vals:
        vals["criado_em"] = clock.now()
    if rec is None and "detalhe" not in vals:
        vals["detalhe"] = {}
    return vals


Caixa._vals_hooks.append(_caixa_hook)
SessaoCaixa._vals_hooks.append(_sessao_hook)
MovimentoCaixa._vals_hooks.append(_movimento_hook)
Venda._vals_hooks.append(_venda_hook)
VendaItem._vals_hooks.append(_item_hook)
Pagamento._vals_hooks.append(_pagamento_hook)
RegraGrupo._vals_hooks.append(_regra_hook)
Log._vals_hooks.append(_log_hook)

from . import terminal as _terminal  # noqa: E402,F401  (computador do caixa, série da NFC-e e impressoras)
from . import caixa as _caixa  # noqa: E402,F401  (tipo do caixa, recebimento de títulos e comandas no caixa)
