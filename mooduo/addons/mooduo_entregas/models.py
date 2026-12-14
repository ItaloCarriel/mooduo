"""Modelos do app Entregas.

Além da regra histórica do carrinho, o app guarda a configuração da entrega
padrão do portal e os dados da área do cliente (endereços, preferência de
pagamento sem dado sensível e avaliações pós-entrega). São cadastros por
empresa; valores de entrega só administradores alteram.
"""

from __future__ import annotations

import re
import unicodedata
from decimal import Decimal, InvalidOperation

from mooduo.orm import AccessError, Filter, Model, fields

from ..mooduo_fatura.models import CarrinhoItem

UFS = [(u, u) for u in ("AC", "AL", "AM", "AP", "BA", "CE", "DF", "ES", "GO", "MA", "MG", "MS", "MT", "PA", "PB",
                        "PE", "PI", "PR", "RJ", "RN", "RO", "RR", "RS", "SC", "SE", "SP", "TO")]


def normalizar_localidade(valor: str | None) -> str:
    """Chave de comparação de cidade/bairro: sem acento/caixa e com espaços simples."""
    texto = unicodedata.normalize("NFKD", str(valor or ""))
    texto = "".join(c for c in texto if not unicodedata.combining(c)).casefold()
    return re.sub(r"[^a-z0-9]+", " ", texto).strip()


def _exigir_admin(env, acao: str) -> None:
    from ..mooduo_core.models import is_admin

    if not is_admin(env):
        raise AccessError(f"Só administradores podem {acao} os métodos de entrega.")


def _decimal(valor, rotulo: str) -> Decimal:
    try:
        texto = str(valor).replace("R$", "").replace(" ", "")
        if "," in texto:
            texto = texto.replace(".", "").replace(",", ".")
        numero = Decimal(texto)
    except (InvalidOperation, ValueError, AttributeError):
        raise ValueError(f"{rotulo}: informe um valor como 15,00.") from None
    if numero < 0:
        raise ValueError(f"{rotulo}: o valor não pode ser negativo.")
    return numero.quantize(Decimal("0.01"))


class _Empresa(Model):
    _company_scoped = True
    company_id = fields.Many2one("core.company", "Empresa", required=True)


class MetodoEntrega(_Empresa):
    """Método de entrega padrão do portal (ex.: entrega local por cidade/bairro)."""

    _name = "entrega.metodo"
    _table = "entrega_metodo"
    _description = "Método de entrega"
    _order = "padrao desc, nome"
    _rec_name = "nome"

    nome = fields.Char("Método de entrega", required=True, default="Entrega padrão")
    padrao = fields.Boolean(
        "Usar no fechamento da compra", default=True,
        help="O método padrão é o que o portal usa para puxar o valor pelo endereço informado.")
    prazo = fields.Char("Prazo estimado", help="Texto mostrado ao cliente, ex.: hoje, em até 2 horas.")
    permite_retirada = fields.Boolean(
        "Permitir retirada na loja", default=False,
        help="No fechamento, o cliente pode escolher retirar na loja, sem valor de entrega.")
    endereco_retirada = fields.Char(
        "Onde retirar", help="Endereço/instrução mostrado ao cliente que escolhe retirar.")
    frete_gratis_acima = fields.Numeric(
        "Frete grátis a partir de (R$)", digits=(16, 2),
        help="Valor das mercadorias (já com desconto) a partir do qual a entrega padrão sai grátis. "
             "Em branco: sem frete grátis por faixa.")
    observacao = fields.Text("Observações")
    ativo = fields.Boolean("Ativo", default=True)
    local_ids = fields.One2many("entrega.metodo_local", "metodo_id", "Valores por cidade e bairro", editable=True)
    janela_ids = fields.One2many("entrega.metodo_janela", "metodo_id", "Janelas de entrega", editable=True)

    def create_batch(self, rows):
        _exigir_admin(self.env, "configurar")
        rs = super().create_batch(rows)
        for rec in rs:
            rec._garantir_um_padrao()
        return rs

    def write(self, vals):
        _exigir_admin(self.env, "configurar")
        rs = super().write(vals)
        if vals.get("padrao") or vals.get("ativo"):
            for rec in rs:
                rec._garantir_um_padrao()
        return rs

    def archive(self):
        _exigir_admin(self.env, "configurar")
        return super().archive()

    def _garantir_um_padrao(self):
        if not self.padrao or not self.ativo:
            return
        outros = self.env["entrega.metodo"].search(Filter.and_(
            Filter.eq("company_id", self.company_id), Filter.eq("padrao", True),
            Filter.ne("id", self.id)))
        for outro in outros:
            outro.write({"padrao": False})


class MetodoEntregaLocal(_Empresa):
    """Valor do método numa cidade; bairro em branco é o valor padrão da cidade."""

    _name = "entrega.metodo_local"
    _table = "entrega_metodo_local"
    _description = "Valor de entrega por localidade"
    _order = "cidade, bairro"
    _rec_name = "cidade"
    _embedded = True

    metodo_id = fields.Many2one("entrega.metodo", "Método de entrega", required=True, check_company=True)
    cidade = fields.Char("Cidade", required=True)
    uf = fields.Selection(UFS, "UF")
    bairro = fields.Char("Bairro", help="Em branco: valor padrão para qualquer bairro desta cidade.")
    valor = fields.Numeric("Valor da entrega (R$)", digits=(16, 2), required=True, default=0)
    ativo = fields.Boolean("Ativo", default=True)

    def create_batch(self, rows):
        _exigir_admin(self.env, "configurar")
        return super().create_batch(rows)

    def write(self, vals):
        _exigir_admin(self.env, "configurar")
        return super().write(vals)

    def unlink(self):
        _exigir_admin(self.env, "configurar")
        return super().unlink()


def _metodo_local_hook(model, vals, rec):
    vals = dict(vals)
    atual = dict(rec._records[0]) if rec else {}
    cidade = str(vals.get("cidade", atual.get("cidade")) or "").strip()
    bairro = str(vals.get("bairro", atual.get("bairro")) or "").strip() or None
    uf = str(vals.get("uf", atual.get("uf")) or "").strip().upper() or None
    if not cidade:
        raise ValueError("Informe a cidade do valor de entrega.")
    if uf and uf not in {u for u, _ in UFS}:
        raise ValueError("UF inválida. Use a sigla do estado, como RO.")
    if "cidade" in vals or rec is None:
        vals["cidade"] = cidade
    if "bairro" in vals or rec is None:
        vals["bairro"] = bairro
    if "uf" in vals or rec is None:
        vals["uf"] = uf
    if "valor" in vals or rec is None:
        vals["valor"] = _decimal(vals.get("valor", atual.get("valor", 0)), "Valor da entrega")

    metodo_id = vals.get("metodo_id", atual.get("metodo_id"))
    if metodo_id:
        chave = (normalizar_localidade(cidade), uf or "", normalizar_localidade(bairro))
        for linha in model.env["entrega.metodo_local"].search(Filter.eq("metodo_id", metodo_id)):
            if rec and linha.id == rec.id:
                continue
            outra = (normalizar_localidade(linha.cidade), (linha.uf or "").upper(),
                     normalizar_localidade(linha.bairro))
            if outra == chave:
                local = cidade + (f"/{uf}" if uf else "") + (f" — {bairro}" if bairro else " (padrão da cidade)")
                raise ValueError(f"Já existe valor de entrega para {local} neste método. Edite a linha existente.")
    return vals


MetodoEntregaLocal._vals_hooks.append(_metodo_local_hook)


def _hora(valor, rotulo: str) -> str:
    texto = str(valor or "").strip()
    m = re.fullmatch(r"([01]?\d|2[0-3]):([0-5]\d)", texto)
    if not m:
        raise ValueError(f"{rotulo}: informe a hora como 08:00.")
    return f"{int(m.group(1)):02d}:{m.group(2)}"


class MetodoEntregaJanela(_Empresa):
    """Janela (faixa de horário) em que a entrega padrão pode ser escolhida."""

    _name = "entrega.metodo_janela"
    _table = "entrega_metodo_janela"
    _description = "Janela de entrega"
    _order = "sequencia, hora_inicio"
    _rec_name = "rotulo"
    _embedded = True

    metodo_id = fields.Many2one("entrega.metodo", "Método de entrega", required=True, check_company=True)
    rotulo = fields.Char("Nome da janela", help="Ex.: Manhã. Em branco, mostra só o horário.")
    hora_inicio = fields.Char("Das", required=True)
    hora_fim = fields.Char("Até", required=True)
    sequencia = fields.Integer("Ordem", default=10)
    ativo = fields.Boolean("Ativo", default=True)

    @property
    def texto(self) -> str:
        faixa = f"{self.hora_inicio}–{self.hora_fim}"
        return f"{self.rotulo} · {faixa}" if self.rotulo else faixa

    def create_batch(self, rows):
        _exigir_admin(self.env, "configurar")
        return super().create_batch(rows)

    def write(self, vals):
        _exigir_admin(self.env, "configurar")
        return super().write(vals)

    def unlink(self):
        _exigir_admin(self.env, "configurar")
        return super().unlink()


def _metodo_janela_hook(model, vals, rec):
    vals = dict(vals)
    atual = dict(rec._records[0]) if rec else {}
    inicio = _hora(vals.get("hora_inicio", atual.get("hora_inicio")), "Início da janela")
    fim = _hora(vals.get("hora_fim", atual.get("hora_fim")), "Fim da janela")
    if fim <= inicio:
        raise ValueError("A janela de entrega precisa terminar depois de começar (ex.: 08:00 às 12:00).")
    vals["hora_inicio"], vals["hora_fim"] = inicio, fim
    if "rotulo" in vals or rec is None:
        vals["rotulo"] = str(vals.get("rotulo", atual.get("rotulo")) or "").strip()[:60] or None
    return vals


MetodoEntregaJanela._vals_hooks.append(_metodo_janela_hook)


class Cupom(_Empresa):
    """Cupom de desconto do fechamento da compra.

    O desconto vale sobre as mercadorias (depois dos descontos dos itens e do
    pedido) e fica gravado no pedido; na fatura entra como desconto efetivo
    das linhas. Só administradores criam/alteram cupons.
    """

    _name = "entrega.cupom"
    _table = "entrega_cupom"
    _description = "Cupom de desconto"
    _order = "codigo"
    _rec_name = "codigo"

    codigo = fields.Char("Código do cupom", required=True,
                         help="O que o cliente digita no fechamento, ex.: BEMVINDO10.")
    descricao = fields.Char("Descrição")
    tipo = fields.Selection([("percentual", "Percentual (%)"), ("valor", "Valor fixo (R$)")],
                            "Tipo de desconto", required=True, default="percentual")
    valor = fields.Numeric("Desconto", digits=(16, 2), required=True, default=0,
                           help="Percentual ou valor em reais, conforme o tipo.")
    valor_minimo = fields.Numeric("Compra mínima (R$)", digits=(16, 2), default=0,
                                  help="Valor mínimo das mercadorias para o cupom valer. Zero: sem mínimo.")
    validade_inicio = fields.Date("Válido a partir de")
    validade_fim = fields.Date("Válido até")
    limite_usos = fields.Integer("Limite de usos", default=0,
                                 help="Zero: sem limite. Conta os pedidos confirmados/faturados com o cupom.")
    ativo = fields.Boolean("Ativo", default=True)

    def create_batch(self, rows):
        _exigir_admin(self.env, "configurar")
        return super().create_batch(rows)

    def write(self, vals):
        _exigir_admin(self.env, "configurar")
        return super().write(vals)

    def archive(self):
        _exigir_admin(self.env, "configurar")
        return super().archive()


def normalizar_codigo_cupom(codigo: str | None) -> str:
    return re.sub(r"\s+", "", str(codigo or "")).upper()


def _cupom_hook(model, vals, rec):
    vals = dict(vals)
    atual = dict(rec._records[0]) if rec else {}
    codigo = normalizar_codigo_cupom(vals.get("codigo", atual.get("codigo")))
    if not codigo:
        raise ValueError("Informe o código do cupom.")
    vals["codigo"] = codigo
    tipo = vals.get("tipo", atual.get("tipo")) or "percentual"
    if tipo not in ("percentual", "valor"):
        raise ValueError("Tipo de cupom inválido.")
    vals["tipo"] = tipo
    if "valor" in vals or rec is None:
        vals["valor"] = _decimal(vals.get("valor", atual.get("valor", 0)), "Desconto do cupom")
        if tipo == "percentual" and vals["valor"] > 100:
            raise ValueError("O cupom percentual fica entre 0 e 100%.")
        if vals["valor"] <= 0:
            raise ValueError("Informe o desconto do cupom (maior que zero).")
    if "valor_minimo" in vals or rec is None:
        vals["valor_minimo"] = _decimal(
            vals.get("valor_minimo", atual.get("valor_minimo", 0)), "Compra mínima do cupom")
    inicio = vals.get("validade_inicio", atual.get("validade_inicio"))
    fim = vals.get("validade_fim", atual.get("validade_fim"))
    if inicio and fim and str(fim) < str(inicio):
        raise ValueError("A validade do cupom termina antes de começar.")
    limite = vals.get("limite_usos", atual.get("limite_usos", 0))
    try:
        limite = int(limite or 0)
    except (TypeError, ValueError):
        raise ValueError("Limite de usos: informe um número inteiro (zero é sem limite).") from None
    if limite < 0:
        raise ValueError("Limite de usos: o valor não pode ser negativo.")
    vals["limite_usos"] = limite
    company_id = vals.get("company_id", atual.get("company_id"))
    if company_id:
        for outro in model.env["entrega.cupom"].search(Filter.and_(
                Filter.eq("company_id", company_id), Filter.eq("codigo", codigo))):
            if rec and outro.id == rec.id:
                continue
            raise ValueError(f"Já existe um cupom com o código {codigo} nesta empresa.")
    return vals


Cupom._vals_hooks.append(_cupom_hook)


class EnderecoCliente(_Empresa):
    """Endereço salvo pelo cliente para reaproveitar no fechamento da compra."""

    _name = "entrega.endereco_cliente"
    _table = "entrega_endereco_cliente"
    _description = "Endereço do cliente"
    _order = "padrao desc, rotulo, cidade, bairro"
    _rec_name = "rotulo"

    parceiro_id = fields.Many2one("core.parceiro", "Cliente", required=True, check_company=True)
    rotulo = fields.Char("Nome do endereço", required=True, default="Casa")
    cep = fields.Char("CEP")
    logradouro = fields.Char("Endereço")
    numero = fields.Char("Número")
    complemento = fields.Char("Complemento")
    bairro = fields.Char("Bairro")
    cidade = fields.Char("Cidade", required=True)
    uf = fields.Selection(UFS, "UF")
    padrao = fields.Boolean("Endereço padrão", default=False)
    ativo = fields.Boolean("Ativo", default=True)

    def create_batch(self, rows):
        rs = super().create_batch(rows)
        for rec in rs:
            rec._garantir_um_padrao()
        return rs

    def write(self, vals):
        rs = super().write(vals)
        if vals.get("padrao") or vals.get("ativo"):
            for rec in rs:
                rec._garantir_um_padrao()
        return rs

    def _garantir_um_padrao(self):
        if not self.padrao or not self.ativo:
            return
        outros = self.env["entrega.endereco_cliente"].search(Filter.and_(
            Filter.eq("company_id", self.company_id), Filter.eq("parceiro_id", self.parceiro_id),
            Filter.eq("padrao", True), Filter.ne("id", self.id)))
        for outro in outros:
            outro.write({"padrao": False})


def _endereco_cliente_hook(model, vals, rec):
    vals = dict(vals)
    atual = dict(rec._records[0]) if rec else {}
    for campo in ("rotulo", "logradouro", "numero", "complemento", "bairro", "cidade"):
        if campo in vals or rec is None:
            vals[campo] = str(vals.get(campo, atual.get(campo)) or "").strip() or None
    if not vals.get("rotulo", atual.get("rotulo")):
        vals["rotulo"] = "Casa"
    if not vals.get("cidade", atual.get("cidade")):
        raise ValueError("Informe a cidade do endereço.")
    cep = re.sub(r"\D", "", str(vals.get("cep", atual.get("cep")) or ""))
    if cep and len(cep) != 8:
        raise ValueError("O CEP precisa ter 8 números.")
    if "cep" in vals or rec is None:
        vals["cep"] = cep or None
    uf = str(vals.get("uf", atual.get("uf")) or "").strip().upper() or None
    if uf and uf not in {u for u, _ in UFS}:
        raise ValueError("UF inválida. Use a sigla do estado, como RO.")
    if "uf" in vals or rec is None:
        vals["uf"] = uf
    return vals


EnderecoCliente._vals_hooks.append(_endereco_cliente_hook)


class FormaPagamentoCliente(_Empresa):
    """Preferência de pagamento do cliente, sem dado sensível.

    Não é cofre de cartão: guarda só qual forma ativa da empresa o cliente
    prefere usar. Número de cartão, token e credencial nunca entram aqui.
    """

    _name = "entrega.forma_pagamento_cliente"
    _table = "entrega_forma_pagamento_cliente"
    _description = "Forma de pagamento preferida do cliente"
    _order = "padrao desc, apelido"
    _rec_name = "apelido"

    parceiro_id = fields.Many2one("core.parceiro", "Cliente", required=True, check_company=True)
    forma_id = fields.Many2one("pgto.forma", "Forma de pagamento", required=True, check_company=True)
    apelido = fields.Char("Nome para identificar", required=True)
    padrao = fields.Boolean("Preferida", default=False)
    ativo = fields.Boolean("Ativo", default=True)

    def create_batch(self, rows):
        rs = super().create_batch(rows)
        for rec in rs:
            rec._garantir_um_padrao()
        return rs

    def write(self, vals):
        rs = super().write(vals)
        if vals.get("padrao") or vals.get("ativo"):
            for rec in rs:
                rec._garantir_um_padrao()
        return rs

    def _garantir_um_padrao(self):
        if not self.padrao or not self.ativo:
            return
        outros = self.env["entrega.forma_pagamento_cliente"].search(Filter.and_(
            Filter.eq("company_id", self.company_id), Filter.eq("parceiro_id", self.parceiro_id),
            Filter.eq("padrao", True), Filter.ne("id", self.id)))
        for outro in outros:
            outro.write({"padrao": False})


class AvaliacaoCompra(_Empresa):
    """Avaliação de uma compra entregue, feita pelo próprio cliente."""

    _name = "entrega.avaliacao_compra"
    _table = "entrega_avaliacao_compra"
    _description = "Avaliação da compra"
    _order = "criado_em desc"
    _rec_name = "pedido_id"

    parceiro_id = fields.Many2one("core.parceiro", "Cliente", required=True, check_company=True)
    pedido_id = fields.Many2one("venda.pedido", "Pedido", required=True, check_company=True)
    nota = fields.Integer("Nota", required=True)
    comentario = fields.Text("Comentário")
    criado_em = fields.Datetime("Avaliado em", readonly=True)


def _avaliacao_hook(model, vals, rec):
    vals = dict(vals)
    atual = dict(rec._records[0]) if rec else {}
    nota = vals.get("nota", atual.get("nota"))
    try:
        nota = int(nota)
    except (TypeError, ValueError):
        raise ValueError("Escolha uma nota de 1 a 5.") from None
    if not 1 <= nota <= 5:
        raise ValueError("Escolha uma nota de 1 a 5.")
    vals["nota"] = nota
    if "comentario" in vals:
        vals["comentario"] = str(vals.get("comentario") or "").strip()[:2000] or None
    return vals


AvaliacaoCompra._vals_hooks.append(_avaliacao_hook)


class AvaliacaoItem(_Empresa):
    """Avaliação de um item/produto de uma compra entregue, pelo próprio cliente."""

    _name = "entrega.avaliacao_item"
    _table = "entrega_avaliacao_item"
    _description = "Avaliação do item da compra"
    _order = "criado_em desc"
    _rec_name = "item_id"

    parceiro_id = fields.Many2one("core.parceiro", "Cliente", required=True, check_company=True)
    pedido_id = fields.Many2one("venda.pedido", "Pedido", required=True, check_company=True)
    item_id = fields.Many2one("venda.item", "Item do pedido", required=True, check_company=True)
    produto_id = fields.Many2one("core.produto", "Produto", check_company=True)
    nota = fields.Integer("Nota", required=True)
    comentario = fields.Text("Comentário")
    criado_em = fields.Datetime("Avaliado em", readonly=True)


AvaliacaoItem._vals_hooks.append(_avaliacao_hook)


def _registrar_exige_o_app(model, vals, rec):
    if rec is None or "quantidade_feita" not in vals:
        return vals
    novo, antes = Decimal(str(vals["quantidade_feita"] or 0)), Decimal(str(rec.quantidade_feita or 0))
    if novo != antes:
        from .acesso import conferir

        # diminuir o que já foi registrado desfaz a entrega (e reabre o concluído): só o Administrador
        conferir(model.env, "registrar" if novo > antes else "reabrir")
    return vals


if _registrar_exige_o_app not in CarrinhoItem._vals_hooks:
    CarrinhoItem._vals_hooks.append(_registrar_exige_o_app)
