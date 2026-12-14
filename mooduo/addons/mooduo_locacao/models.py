"""Locação (Fase 1): bens, seções e cláusulas, modelos de contrato, contratos, retirada e devolução.

O que o banco garante fica em ``migrations/0001_locacao.sql``: a reserva do bem nas datas (trigger com trava por bem), o
item que não se apaga nem muda de bem ou de datas depois de reservado, e a cláusula copiada que não se altera. Aqui ficam
os modelos, a numeração do contrato e a regra de acesso ao cliente: quem não enxerga o cliente no cadastro de clientes
não enxerga o contrato, nem os bens, cláusulas e fotos dele.
"""

from __future__ import annotations

from contextvars import ContextVar
from decimal import Decimal

from mooduo import clock
from mooduo.orm import Filter, Model, computed, fields
from mooduo.orm.domain import Raw, compile_domain

from .contrato_relatorio import validar_modelo

TIPOS_BEM = [("impressora", "Impressora"), ("veiculo", "Veículo"), ("equipamento", "Equipamento")]
SITUACOES_BEM = [("disponivel", "Disponível"), ("locado", "Locado"), ("manutencao", "Em manutenção")]
ESTADOS_CONTRATO = [("rascunho", "Rascunho"), ("assinado", "Assinado"), ("em_andamento", "Em andamento"),
                    ("encerrado", "Encerrado"), ("cancelado", "Cancelado")]
ESTADOS_ITEM = [("pendente", "Pendente"), ("retirado", "Retirado"), ("devolvido", "Devolvido"), ("cancelado", "Cancelado")]
TIPOS_FOTO = [("retirada", "Retirada"), ("devolucao", "Devolução")]
PERIODICIDADES = [("impressao", "Por impressão"), ("diaria", "Diária"), ("semanal", "Semanal"), ("mensal", "Mensal"),
                  ("anual", "Anual"), ("fixo", "Fixo")]
CAMPOS_DE_VALOR = ("quantidade", "valor_unitario", "periodicidade")
CONGELAR_RELATORIO = ContextVar("locacao_congelar_relatorio", default=False)


def preco_do_bem(env, bem_id, periodicidade=None, *, somente_visiveis=False):
    """(valor, periodicidade) da tabela para o bem: preço do próprio bem antes do preço do tipo de bem. ``None`` se não
    há preço. Com periodicidade, só essa; sem ela, a primeira que houver.
    A prévia do formulário respeita também as permissões de leitura da tabela de preços."""
    if somente_visiveis:
        bem = env["loc.bem"].browse(bem_id)
        if not bem or not bem.ativo or bem.company_id != env.company_id:
            return None
        tabela = env["loc.preco"]
        base = Filter.and_(Filter.eq("company_id", env.company_id), Filter.eq("ativo", True),
                           Filter.eq("periodicidade", periodicidade) if periodicidade else Filter.TRUE)
        preco = tabela.search(Filter.and_(base, Filter.eq("bem_id", bem.id)), order="id", limit=1)
        if not preco:
            preco = tabela.search(Filter.and_(base, Filter.is_null("bem_id"), Filter.eq("tipo", bem.tipo)),
                                  order="id", limit=1)
        return (preco.valor, preco.periodicidade) if preco else None
    row = env.conn.execute(
        """SELECT p.valor, p.periodicidade
             FROM loc_preco p JOIN loc_bem b ON b.id = %(bem)s
            WHERE p.company_id = %(cid)s AND p.ativo
              AND (p.bem_id = b.id OR (p.bem_id IS NULL AND p.tipo = b.tipo))
              AND (%(per)s::text IS NULL OR p.periodicidade = %(per)s::text)
            ORDER BY (p.bem_id IS NULL), p.id
            LIMIT 1""",
        {"bem": bem_id, "cid": env.company_id, "per": periodicidade or None}).fetchone()
    return (row[0], row[1]) if row else None


def _cliente_sql(env, coluna: str) -> Raw:
    """Só os clientes que a pessoa enxerga, pelas mesmas regras do cadastro de clientes (empresa e ``acesso_regra``)."""
    cli = env["core.parceiro"]
    no_do_cliente = Filter.and_(cli._rule_domain(), env.acesso.dominio(cli, "read"))
    sql_, params = compile_domain(no_do_cliente, cli._column_types(), alias="p")
    return Raw(f"{coluna} IN (SELECT p.id FROM core_parceiro p WHERE {sql_})", tuple(params))


def _contrato_sql(env, coluna: str) -> Raw:
    """Contratos cujo cliente a pessoa enxerga (vale para o item, a cláusula e a foto, que seguem o contrato)."""
    cliente = _cliente_sql(env, "c.cliente_id")
    return Raw(f"{coluna} IN (SELECT c.id FROM loc_contrato c WHERE {cliente.sql})", cliente.params)


def _numerar_contrato(model, vals, rec):
    """Número do contrato por empresa (LOC-000001…), na criação. A trava por empresa evita dois números iguais."""
    if rec is not None:
        return vals
    env = model.env
    vals = dict(vals)
    cid = vals.get("company_id") or env.company_id
    vals.setdefault("criado_em", clock.now())
    if not vals.get("numero"):
        env.conn.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (f"loc_contrato:{str(cid).lower()}",))
        n = env.conn.execute("SELECT coalesce(max(numero), 0) + 1 FROM loc_contrato WHERE company_id = %s", (cid,)).fetchone()[0]
        vals["numero"] = n
    return vals


def _igual(model, campo: str, novo, atual) -> bool:
    try:
        novo = model._fields[campo].convert(novo)
    except (ValueError, TypeError):
        return False
    return (novo or None) == (atual or None)


def _contrato_so_em_rascunho(model, vals, rec):
    """Assinado, o contrato não troca cliente, modelo nem período: quem muda é o cancelamento, pelo serviço."""
    if "relatorio_congelado" in vals and not CONGELAR_RELATORIO.get():
        raise ValueError("O relatório congelado só pode ser gravado no momento da assinatura.")
    if rec is None or rec.estado == "rascunho":
        return vals
    for campo in ("cliente_id", "modelo_id", "inicio", "fim"):
        if campo in vals and not _igual(model, campo, vals[campo], getattr(rec, campo)):
            raise ValueError("Contrato assinado não muda de cliente, modelo nem período. Cancele e faça outro.")
    return vals


def _data_do_campo(model, vals, rec, campo: str):
    """Valor do campo no que vai ser gravado: o que veio em ``vals`` (convertido) ou o que o registro já tem."""
    if campo in vals:
        return model._fields[campo].convert(vals[campo])
    return getattr(rec, campo) if rec is not None else None


def _datas_do_contrato(model, vals, rec):
    """Início e fim são do cabeçalho e valem para todos os bens. Sem uma delas, ou com o fim antes do início, recusa
    com a mensagem da tela do contrato (não a da linha de bem)."""
    if rec is not None and not ({"inicio", "fim"} & set(vals)):
        return vals
    inicio = _data_do_campo(model, vals, rec, "inicio")
    fim = _data_do_campo(model, vals, rec, "fim")
    if not inicio or not fim:
        raise ValueError("Preencha o início e o fim do contrato: as datas valem para todos os bens.")
    if fim < inicio:
        raise ValueError("O fim do contrato tem de ser igual ou depois do início.")
    return vals


def _datas_do_bem(model, vals, rec):
    """Cada bem do contrato tem as datas do cabeçalho, na criação e em qualquer alteração (o servidor copia; a tela
    não manda data nenhuma). Assim a reserva e a disponibilidade sempre seguem o período do contrato."""
    contrato_id = vals["contrato_id"] if "contrato_id" in vals else (rec.contrato_id if rec is not None else None)
    if not contrato_id:
        return vals
    env = model.env
    vals = dict(vals)
    if (vals.get("bem_id") and "produto_id" not in vals
            and (rec is None or not _igual(model, "bem_id", vals["bem_id"], rec.bem_id))):
        bem = env["loc.bem"].browse([vals["bem_id"]])
        if bem:
            vals["produto_id"] = bem.produto_id
    contrato = env["loc.contrato"].browse([contrato_id])
    if contrato:
        vals["inicio"] = contrato.inicio
        vals["fim"] = contrato.fim
    return vals


def _valores_do_bem(model, vals, rec):
    """Quantidade, valor unitário, periodicidade e total da linha. Ao escolher o bem, o valor vem da tabela de preços
    (se o usuário não mandou um valor). Depois de assinado, nada disso muda (o banco também recusa)."""
    env = model.env
    if rec is not None and rec.travado:
        for campo in CAMPOS_DE_VALOR:
            if campo in vals and not _igual(model, campo, vals[campo], getattr(rec, campo)):
                raise ValueError("Bem reservado por contrato assinado: quantidade e valor não mudam. "
                                 "Cancele o contrato e faça outro.")
        return vals
    vals = dict(vals)
    if "quantidade" not in vals and (rec is None or rec.quantidade is None):
        vals["quantidade"] = 1
    bem_id = vals["bem_id"] if "bem_id" in vals else (rec.bem_id if rec is not None else None)
    if bem_id and "valor_unitario" not in vals and (rec is None or "bem_id" in vals):
        preco = preco_do_bem(env, bem_id, vals.get("periodicidade"))
        if preco:
            vals["valor_unitario"] = preco[0]
            vals.setdefault("periodicidade", preco[1])
    qtd = _data_do_campo(model, vals, rec, "quantidade")
    valor = _data_do_campo(model, vals, rec, "valor_unitario")
    vals["total"] = (qtd * valor).quantize(Decimal("0.01")) if qtd is not None and valor is not None else None
    return vals




class _Empresa(Model):
    _company_scoped = True
    company_id = fields.Many2one("core.company", "Empresa", required=True)


class Bem(_Empresa):
    _name = "loc.bem"
    _description = "Bem locável"
    _order = "identificacao"
    _rec_name = "identificacao"

    produto_id = fields.Many2one("core.produto", "Produto (catálogo)", required=True,
                                 help="Produto do estoque. Cada unidade alugada é um bem, com o próprio número de série ou placa.")
    tipo = fields.Selection(TIPOS_BEM, "Tipo", required=True, default="equipamento")
    identificacao = fields.Char("Número de série ou placa", required=True)
    situacao = fields.Selection(SITUACOES_BEM, "Situação", default="disponivel")
    medidor = fields.Integer("Última leitura do medidor", help="Só para impressora: a leitura da última retirada ou devolução.")
    observacao = fields.Text("Observação")
    ativo = fields.Boolean("Ativo", default=True)


class Secao(_Empresa):
    _name = "loc.secao"
    _description = "Seção de cláusulas"
    _order = "nome"
    _rec_name = "nome"

    nome = fields.Char("Nome", required=True, help="Ex.: Objeto, Pagamento, Responsabilidades.")
    codigo = fields.Char("Código do modelo pronto", help="Só nas seções que vêm com o módulo: a garantia não as duplica.")
    ativo = fields.Boolean("Ativo", default=True)
    clausula_ids = fields.One2many("loc.secao_clausula", "secao_id", "Cláusulas desta seção", editable=True)


class Clausula(_Empresa):
    _name = "loc.clausula"
    _description = "Cláusula"
    _order = "titulo"
    _rec_name = "titulo"

    titulo = fields.Char("Título", required=True)
    texto = fields.Text("Texto", required=True,
                        help="Variáveis que o contrato preenche: {cliente}, {bem}, {inicio}, {fim} e {numero}.")
    codigo = fields.Char("Código do modelo pronto", help="Só nas cláusulas que vêm com o módulo: a garantia não as duplica.")
    ativo = fields.Boolean("Ativo", default=True)


class SecaoClausula(_Empresa):
    """Cláusula dentro de uma seção, na ordem da seção. A mesma cláusula serve a várias seções."""

    _name = "loc.secao_clausula"
    _description = "Cláusula da seção"
    _order = "ordem, id"
    _rec_name = "ordem"

    secao_id = fields.Many2one("loc.secao", "Seção", required=True)
    clausula_id = fields.Many2one("loc.clausula", "Cláusula", required=True)
    ordem = fields.Integer("Ordem", default=1)


class Modelo(_Empresa):
    _name = "loc.modelo"
    _description = "Modelo de contrato"
    _order = "nome"
    _rec_name = "nome"
    _vals_hooks = [validar_modelo]

    nome = fields.Char("Nome", required=True)
    observacao = fields.Text("Observação")
    xml_relatorio = fields.Text("XML do relatório")
    codigo = fields.Char("Código do modelo pronto", help="Só nos modelos que vêm com o módulo: a garantia não os duplica.")
    ativo = fields.Boolean("Ativo", default=True)
    secao_ids = fields.One2many("loc.modelo_secao", "modelo_id", "Seções, em ordem", editable=True)


class ModeloSecao(_Empresa):
    _name = "loc.modelo_secao"
    _description = "Seção do modelo"
    _order = "ordem, id"
    _rec_name = "ordem"

    modelo_id = fields.Many2one("loc.modelo", "Modelo", required=True)
    secao_id = fields.Many2one("loc.secao", "Seção", required=True)
    ordem = fields.Integer("Ordem", default=1)


def _preco_exige_bem_ou_tipo(model, vals, rec):
    bem = vals["bem_id"] if "bem_id" in vals else (rec.bem_id if rec is not None else None)
    tipo = vals["tipo"] if "tipo" in vals else (rec.tipo if rec is not None else None)
    if not bem and not tipo:
        raise ValueError("Escolha o bem ou o tipo de bem deste preço.")
    return vals


class Preco(_Empresa):
    """Tabela de preços: o valor de um bem (ou de todos os bens de um tipo) por periodicidade. Ao escolher o bem no
    contrato, o valor unitário vem daqui. Franquia e excedente da impressora ficam aqui para a cobrança (fase 2)."""

    _name = "loc.preco"
    _description = "Preço de locação"
    _order = "bem_id, tipo, periodicidade"
    _rec_name = "periodicidade"
    _vals_hooks = [_preco_exige_bem_ou_tipo]

    bem_id = fields.Many2one("loc.bem", "Bem", help="Preço deste bem. Vazio: vale o tipo de bem abaixo.")
    tipo = fields.Selection(TIPOS_BEM, "Tipo de bem", help="Vale para os bens deste tipo que não têm preço próprio.")
    periodicidade = fields.Selection(PERIODICIDADES, "Periodicidade", required=True, default="mensal")
    valor = fields.Numeric("Valor", digits=(16, 2), required=True)
    franquia = fields.Integer("Franquia de páginas", help="Só para impressora: páginas incluídas no valor.")
    valor_excedente = fields.Numeric("Valor do excedente por página", digits=(16, 2), help="Só para impressora.")
    ativo = fields.Boolean("Ativo", default=True)


class Contrato(_Empresa):
    _name = "loc.contrato"
    _description = "Contrato de locação"
    _order = "numero desc"
    _rec_name = "numero"
    _vals_hooks = [_numerar_contrato, _contrato_so_em_rascunho, _datas_do_contrato]

    numero = fields.Integer("Número", help="Gerado ao criar, por empresa.")
    cliente_id = fields.Many2one("core.parceiro", "Cliente", required=True)
    modelo_id = fields.Many2one("loc.modelo", "Modelo de contrato")
    inicio = fields.Date("Início", required=True)
    fim = fields.Date("Fim", required=True)
    total = fields.Numeric("Total", digits=(16, 2), help="Soma dos totais dos bens. Calculado ao gravar os bens.")
    estado = fields.Selection(ESTADOS_CONTRATO, "Situação", default="rascunho")
    assinado_em = fields.Datetime("Assinado em")
    relatorio_congelado = fields.Json("Relatório emitido")
    observacao = fields.Text("Observação")
    criado_em = fields.Datetime("Criado em")
    item_ids = fields.One2many("loc.contrato_item", "contrato_id", "Bens do contrato", editable=True)
    clausula_ids = fields.One2many("loc.contrato_clausula", "contrato_id", "Cláusulas assinadas")

    @computed("numero")
    def _compute_display_name(self):
        for c in self:
            c.display_name = f"LOC-{int(c.numero or 0):06d}"

    def _rule_domain(self):
        return Filter.and_(super()._rule_domain(), _cliente_sql(self.env, "t.cliente_id"))

    def write(self, vals):
        """Em rascunho, trocar Início ou Fim do cabeçalho leva as datas a todos os bens. Depois de gravar o cabeçalho,
        porque cada bem lê as datas do contrato no banco."""
        res = super().write(vals)
        if {"inicio", "fim"} & set(vals):
            with self.env.acesso.sistema():
                for c in self:
                    if c.estado != "rascunho":
                        continue
                    itens = self.env["loc.contrato_item"].search(Filter.eq("contrato_id", c.id))
                    if itens:
                        itens.write({"inicio": c.inicio, "fim": c.fim})
        return res


class ContratoItem(_Empresa):
    """Um bem do contrato. As datas são sempre as do cabeçalho do contrato (copiadas pelo servidor). Reservado
    (``travado``) a partir da assinatura."""

    _name = "loc.contrato_item"
    _description = "Bem do contrato"
    _order = "id"
    _rec_name = "estado"
    _embedded = True
    _vals_hooks = [_datas_do_bem, _valores_do_bem]

    contrato_id = fields.Many2one("loc.contrato", "Contrato", required=True)
    bem_id = fields.Many2one("loc.bem", "Bem", required=True)
    produto_id = fields.Many2one("core.produto", "Produto")
    quantidade = fields.Numeric("Quantidade", digits=(16, 4), default=1)
    valor_unitario = fields.Numeric("Valor unitário", digits=(16, 2),
                                    help="Vem da tabela de preços ao escolher o bem; pode ser alterado na linha.")
    periodicidade = fields.Selection(PERIODICIDADES, "Periodicidade", help="Da tabela de preços do bem.")
    total = fields.Numeric("Total", digits=(16, 2), help="Quantidade × valor unitário.")
    inicio = fields.Date("Início", required=True, help="Igual ao início do contrato.")
    fim = fields.Date("Fim", required=True, help="Igual ao fim do contrato.")
    estado = fields.Selection(ESTADOS_ITEM, "Situação", default="pendente")
    travado = fields.Boolean("Reserva o bem", default=False)
    retirada_em = fields.Datetime("Retirado em")
    retirada_por = fields.Many2one("core.user", "Retirada por")
    leitura_inicial = fields.Integer("Medidor na retirada")
    checklist_retirada = fields.Json("Checklist da retirada")
    devolucao_em = fields.Datetime("Devolvido em")
    devolucao_por = fields.Many2one("core.user", "Devolução por")
    leitura_final = fields.Integer("Medidor na devolução")
    checklist_devolucao = fields.Json("Checklist da devolução")
    observacao = fields.Text("Observação")

    def _rule_domain(self):
        return Filter.and_(super()._rule_domain(), _contrato_sql(self.env, "t.contrato_id"))

    def _recalcular_total(self, contrato_ids) -> None:
        """Total do cabeçalho = soma dos totais dos bens. Conta interna: roda com a visão do sistema."""
        with self.env.acesso.sistema():
            for cid in {c for c in contrato_ids if c}:
                itens = self.env["loc.contrato_item"].search(Filter.eq("contrato_id", cid))
                total = sum((i.total or Decimal("0") for i in itens), Decimal("0"))
                self.env["loc.contrato"].browse([cid]).write({"total": total})

    def create_batch(self, rows):
        rs = super().create_batch(rows)
        self._recalcular_total([r.contrato_id for r in rs])
        return rs

    def write(self, vals):
        antes = [r.contrato_id for r in self]
        res = super().write(vals)
        self._recalcular_total(antes + [r.contrato_id for r in self])
        return res

    def unlink(self):
        ids = [r.contrato_id for r in self]
        super().unlink()
        self._recalcular_total(ids)


class ContratoClausula(_Empresa):
    """Cláusula copiada no assinar: o texto já com as variáveis preenchidas. Não muda depois (trigger no banco)."""

    _name = "loc.contrato_clausula"
    _description = "Cláusula do contrato"
    _order = "ordem, id"
    _rec_name = "titulo"

    contrato_id = fields.Many2one("loc.contrato", "Contrato", required=True)
    ordem = fields.Integer("Ordem", default=1)
    secao_nome = fields.Char("Seção")
    titulo = fields.Char("Título", required=True)
    texto = fields.Text("Texto", required=True)

    def _rule_domain(self):
        return Filter.and_(super()._rule_domain(), _contrato_sql(self.env, "t.contrato_id"))


class Foto(_Empresa):
    """Foto da retirada ou da devolução, guardada no banco (até 5 MB, JPG, PNG, WEBP ou GIF)."""

    _name = "loc.foto"
    _description = "Foto do bem"
    _order = "criado_em, id"
    _rec_name = "nome"

    item_id = fields.Many2one("loc.contrato_item", "Bem do contrato", required=True)
    tipo = fields.Selection(TIPOS_FOTO, "Momento", required=True)
    nome = fields.Char("Arquivo")
    mime = fields.Char("Tipo")
    tamanho = fields.Integer("Tamanho (bytes)")
    dados = fields.Binary("Conteúdo")
    criado_em = fields.Datetime("Enviada em")

    def _rule_domain(self):
        contrato = _contrato_sql(self.env, "i.contrato_id")
        return Filter.and_(super()._rule_domain(),
                           Raw(f"t.item_id IN (SELECT i.id FROM loc_contrato_item i WHERE {contrato.sql})", contrato.params))
