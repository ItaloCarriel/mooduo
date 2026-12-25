"""Persistência das campanhas, mantida separada do motor puro."""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from mooduo import clock
from mooduo.orm import AccessError, Filter, Model, fields

from .promocoes import Campanha, Regra, decimal

TIPOS = [("percentual", "Desconto percentual"), ("valor", "Desconto em reais"),
         ("preco", "Preço fixo"), ("progressivo", "Leve mais, pague menos"), ("faixas", "Desconto por faixas"), ("brinde", "Brinde")]
ESTADOS = [("rascunho", "Rascunho"), ("liberada", "Liberada"), ("pausada", "Pausada"),
           ("encerrada", "Encerrada"), ("cancelada", "Cancelada")]
SITUACOES = [("rascunho", "Rascunho"), ("agendada", "Agendada"), ("ativa", "Ativa"),
            ("pausada", "Pausada"), ("encerrada", "Encerrada"), ("cancelada", "Cancelada")]


def _exigir_admin(env):
    from mooduo.addons.mooduo_core.models import is_admin
    if not is_admin(env):
        raise AccessError("Somente administradores configuram promoções.")


def _travar(env, rid):
    env.conn.execute("SELECT id FROM catalogo_promocao WHERE company_id=%s AND id=%s FOR UPDATE",
                     (env.company_id, rid))


def _empresa_ativa(env, empresa):
    if env.company_id is None or str(empresa) != str(env.company_id):
        raise AccessError("A promoção deve pertencer à empresa ativa.")


def _numero(v, padrao=0):
    return decimal(v if v not in (None, "") else padrao)


def _datas_locais(env, vals):
    vals = dict(vals)
    for k in ("inicio", "fim"):
        if k in vals and vals[k] not in (None, ""):
            dt = vals[k] if isinstance(vals[k], datetime) else datetime.fromisoformat(str(vals[k]))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=clock.fuso(env))
            vals[k] = dt
    return vals


def _campanha(row):
    canais = frozenset(k for k in ("pdv", "vendas", "ecommerce") if row.get("canal_" + k, True))
    return Campanha(str(row["id"]), str(row["company_id"]), row["nome"], row["inicio"], row["fim"],
                    estado=row.get("estado", "rascunho"), canais=canais,
                    prioridade=int(row.get("prioridade", 10)), acumulavel=bool(row.get("acumulavel", False)),
                    valor_minimo_pedido=_numero(row.get("valor_minimo_pedido")),
                    grupos_clientes=frozenset({str(row["grupo_cliente_id"])}) if row.get("grupo_cliente_id") else frozenset(),
                    formas_pagamento=frozenset(str(f) for f in row.get("forma_ids", ()) or ()),
                    cupom=row.get("cupom") or "",
                    exige_cliente_identificado=bool(row.get("exige_cliente_identificado", False)))


def _validar_beneficio(row):
    tipo = row.get("tipo", "percentual")
    valor = _numero(row.get("valor"))
    leve, pague = int(row.get("leve") or 0), int(row.get("pague") or 0)
    if tipo == "percentual" and not 0 < valor < 100:
        raise ValueError("Informe um percentual maior que 0 e menor que 100.")
    if tipo in {"preco", "valor"} and valor <= 0:
        raise ValueError("Informe um valor positivo.")
    if row.get("modo_faixas", "todas") not in {"todas", "excedentes"}:
        raise ValueError("Modo das faixas inválido.")
    if tipo == "progressivo" and not 0 < pague < leve:
        raise ValueError("Informe Leve N, Pague M, com 0 < M < N.")


def _regra(row, campanha, beneficio, faixas=()):
    return Regra(str(row["id"]), campanha, beneficio["tipo"],
                 produto=str(row["produto_id"]) if row.get("produto_id") else "",
                 categoria=str(row["categoria_id"]) if row.get("categoria_id") else "",
                 quantidade_minima=_numero(row.get("quantidade_minima"), 1),
                 valor=_numero(beneficio.get("valor")),
                 leve=int(beneficio.get("leve") or 0), pague=int(beneficio.get("pague") or 0),
                 preco_minimo=_numero(row.get("preco_minimo"), "0.01"),
                 margem_minima=_numero(row.get("margem_minima")),
                 limite_itens=_numero(row["limite_itens"]) if row.get("limite_itens") is not None else None,
                 produto_brinde=str(row["produto_brinde_id"]) if row.get("produto_brinde_id") else "",
                 quantidade_brinde=_numero(row.get("quantidade_brinde")),
                 modo_faixas=beneficio.get("modo_faixas", "todas"), faixas=faixas)


class _Empresa(Model):
    _company_scoped = True
    company_id = fields.Many2one("core.company", "Empresa", required=True)


class Promocao(_Empresa):
    _name = "catalogo.promocao"
    _description = "Campanha promocional"
    _order = "inicio desc, nome"
    nome = fields.Char("Promoção", required=True)
    estado = fields.Selection(ESTADOS, "Estado", required=True, default="rascunho")
    inicio = fields.Datetime("Início", required=True)
    fim = fields.Datetime("Término", required=True)
    tipo = fields.Selection(TIPOS, "Tipo de benefício", required=True, default="percentual")
    valor = fields.Numeric("Valor do benefício", digits=(16, 2), default=Decimal("0"))
    leve = fields.Integer("Leve", default=0)
    pague = fields.Integer("Pague", default=0)
    modo_faixas = fields.Selection([("todas", "Todas as unidades"),
                                    ("excedentes", "Somente unidades excedentes")],
                                   "Aplicar desconto em", required=True, default="todas")
    faixa_ids = fields.One2many("catalogo.promocao_faixa", "promocao_id", "Faixas", editable=True)
    canal_pdv = fields.Boolean("PDV", default=True)
    canal_vendas = fields.Boolean("Pedidos de venda", default=True)
    canal_ecommerce = fields.Boolean("E-commerce", default=True)
    prioridade = fields.Integer("Prioridade", default=10)
    acumulavel = fields.Boolean("Acumulável", default=False)
    valor_minimo_pedido = fields.Monetary("Valor mínimo do pedido", default=Decimal("0"))
    exige_cliente_identificado = fields.Boolean("Exigir cliente identificado", default=False,
        help="Cliente ativo cadastrado na empresa; na loja online, conta autenticada vinculada ao cadastro ERP. Consumidor final genérico não participa.")
    grupo_cliente_id = fields.Many2one("clientes.grupo", "Grupo de clientes", check_company=True)
    forma_pagamento_id = fields.Many2one("pgto.forma", "Forma de pagamento", check_company=True)
    forma_ids = fields.Many2many("pgto.forma", "catalogo_promocao_forma", "Formas de pagamento",
        column1="promocao_id", column2="forma_id")
    cupom = fields.Char("Código de cupom")
    observacao = fields.Text("Observações")
    criado_em = fields.Datetime("Criada em", readonly=True)
    qtd_regras = fields.Integer("Regras", compute=lambda rec: len(rec.regra_ids or []), depends=("regra_ids",))
    regra_ids = fields.One2many("catalogo.promocao_regra", "promocao_id", "Produtos e categorias", editable=True)
    situacao = fields.Selection(SITUACOES, "Situação",
        compute=lambda rec: _campanha(rec._records[0]).situacao(clock.now()),
        depends=("estado", "inicio", "fim"))
    canais = fields.Char("Canais",
        compute=lambda rec: ", ".join(v for k, v in (("canal_pdv", "PDV"), ("canal_vendas", "Vendas"),
                       ("canal_ecommerce", "E-commerce")) if rec._records[0].get(k)),
        depends=("canal_pdv", "canal_vendas", "canal_ecommerce"))

    def _normalizar_formas(self, vals):
        vals = dict(vals)
        # Compatibilidade de clientes antigos que enviavam somente uma forma.
        if "forma_pagamento_id" in vals:
            unica = vals.pop("forma_pagamento_id")
            if "forma_ids" in vals:
                raise ValueError("Informe as formas de pagamento em um único campo.")
            vals["forma_ids"] = [unica] if unica else []
        if "forma_ids" in vals:
            ids = self._fields["forma_ids"].convert(vals["forma_ids"])
            formas = self.env["pgto.forma"].browse(ids)
            if len(formas) != len(set(ids)) or any(
                    f.company_id != self.env.company_id or not f.ativo for f in formas):
                raise AccessError("Selecione formas ativas da empresa atual.")
            vals["forma_ids"] = ids
        return vals

    def create_batch(self, rows):
        _exigir_admin(self.env)
        for row in rows:
            _empresa_ativa(self.env, row.get("company_id", self.env.company_id))
            if row.get("estado", "rascunho") != "rascunho":
                raise ValueError("Crie a campanha em rascunho.")
        normalizadas = []
        for row in rows:
            row = _datas_locais(self.env, self._normalizar_formas(row))
            _validar_beneficio(row)
            if not row.get("inicio") or not row.get("fim") or row["fim"] <= row["inicio"]:
                raise ValueError("Informe início e término; o término deve ser posterior ao início.")
            normalizadas.append(row)
        return super().create_batch(normalizadas)

    def write(self, vals):
        _exigir_admin(self.env)
        for rid in sorted(self.ids, key=str):
            _travar(self.env, rid)
        for rec in self.browse(self.ids):
            _empresa_ativa(self.env, rec.company_id)
            if "company_id" in vals:
                _empresa_ativa(self.env, vals["company_id"])
            if rec.estado != "rascunho" or vals.get("estado", "rascunho") != "rascunho":
                raise ValueError("Campanhas liberadas não são editáveis; use o controle de situação.")
        vals = _datas_locais(self.env, self._normalizar_formas(vals))
        for rec in self.browse(self.ids):
            combinados = {**rec._records[0], **vals}
            _validar_beneficio(combinados)
            if not combinados["inicio"] or not combinados["fim"] or combinados["fim"] <= combinados["inicio"]:
                raise ValueError("O término deve ser posterior ao início.")
        return super().write(vals)

    def transicionar(self, destino):
        _exigir_admin(self.env)
        if len(self.ids) != 1:
            raise ValueError("Selecione uma campanha.")
        _travar(self.env, self.id)
        atual = self.browse(self.id)
        if not atual:
            raise AccessError("Campanha não encontrada.")
        _empresa_ativa(self.env, atual.company_id)
        transicoes = {
            "rascunho": {"liberada", "cancelada"},
            "liberada": {"pausada", "encerrada", "cancelada"},
            "pausada": {"liberada", "encerrada", "cancelada"},
        }
        if destino not in transicoes.get(atual.estado, set()):
            raise ValueError("Transição de campanha não permitida.")
        if destino == "liberada":
            if atual.tipo == "brinde":
                raise ValueError("Brinde requer reserva de estoque e operação fiscal próprias. "
                                 "Mantenha a campanha em rascunho até a integração estar disponível.")
            if atual.fim <= clock.now():
                raise ValueError("A vigência já terminou.")
            if not regras_da_campanha(self.env, atual):
                raise ValueError("Adicione produtos ou categorias antes de liberar a campanha.")
        return super(Promocao, atual).write({"estado": destino})

    def archive(self):
        raise ValueError("Use o encerramento ou o cancelamento da campanha para preservar seu histórico.")


class PromocaoRegra(_Empresa):
    _name = "catalogo.promocao_regra"
    _description = "Regra promocional"
    _embedded = True
    _order = "id"
    _rec_name = "produto_id"
    promocao_id = fields.Many2one("catalogo.promocao", "Campanha", required=True, check_company=True)
    produto_id = fields.Many2one("core.produto", "Produto", check_company=True)
    categoria_id = fields.Many2one("catalogo.categoria", "Categoria", check_company=True)
    quantidade_minima = fields.Numeric("Quantidade mínima", digits=(16, 3), default=Decimal("1"))
    preco_minimo = fields.Monetary("Preço mínimo", default=Decimal("0.01"))
    margem_minima = fields.Numeric("Margem mínima (%)", digits=(9, 4), default=Decimal("0"))
    limite_itens = fields.Numeric("Limite de itens", digits=(16, 3))
    produto_brinde_id = fields.Many2one("core.produto", "Produto de brinde", check_company=True)
    quantidade_brinde = fields.Numeric("Quantidade de brinde", digits=(16, 3))

    def _validar_campanha(self, cid):
        _exigir_admin(self.env)
        _travar(self.env, cid)
        rec = self.env["catalogo.promocao"].browse(cid)
        if not rec or rec.estado != "rascunho":
            raise ValueError("Somente campanhas em rascunho podem ser alteradas.")
        _empresa_ativa(self.env, rec.company_id)

    def create_batch(self, rows):
        for row in rows:
            _empresa_ativa(self.env, row.get("company_id", self.env.company_id))
            self._validar_campanha(row.get("promocao_id"))
        return super().create_batch(rows)

    def write(self, vals):
        for rec in self:
            self._validar_campanha(rec.promocao_id)
            if "promocao_id" in vals and str(vals["promocao_id"]) != str(rec.promocao_id):
                raise AccessError("Não é permitido transferir uma regra a outra campanha.")
            if "company_id" in vals:
                _empresa_ativa(self.env, vals["company_id"])
        return super().write(vals)

    def unlink(self):
        for rec in self:
            self._validar_campanha(rec.promocao_id)
        return super().unlink()


class PromocaoFaixa(_Empresa):
    _name = "catalogo.promocao_faixa"
    _description = "Faixa de desconto"
    _embedded = True
    _order = "quantidade"
    _rec_name = "quantidade"
    promocao_id = fields.Many2one("catalogo.promocao", "Campanha", required=True, check_company=True)
    quantidade = fields.Numeric("A partir de (quantidade)", digits=(16, 3), required=True)
    percentual = fields.Numeric("Desconto (%)", digits=(9, 4), required=True)

    def _validar(self, cid, row=None):
        _exigir_admin(self.env)
        _travar(self.env, cid)
        rec = self.env["catalogo.promocao"].browse(cid)
        if not rec or rec.estado != "rascunho":
            raise ValueError("Somente campanhas em rascunho podem ser alteradas.")
        _empresa_ativa(self.env, rec.company_id)
        if row is not None:
            if rec.tipo != "faixas":
                raise ValueError("Selecione Desconto por faixas.")
            if _numero(row.get("quantidade")) <= 0 or not 0 < _numero(row.get("percentual")) < 100:
                raise ValueError("Informe quantidade positiva e percentual entre 0 e 100.")

    def create_batch(self, rows):
        for row in rows:
            _empresa_ativa(self.env, row.get("company_id", self.env.company_id))
            self._validar(row.get("promocao_id"), row)
        return super().create_batch(rows)

    def write(self, vals):
        for rec in self:
            if "promocao_id" in vals and str(vals["promocao_id"]) != str(rec.promocao_id):
                raise AccessError("Não é permitido transferir uma faixa a outra campanha.")
            _empresa_ativa(self.env, vals.get("company_id", rec.company_id))
            self._validar(rec.promocao_id, {**rec._records[0], **vals})
        return super().write(vals)

    def unlink(self):
        for rec in self:
            self._validar(rec.promocao_id)
        return super().unlink()


def faixas_da_campanha(env, cid, promocao_id):
    return tuple(env.conn.execute(
        "SELECT quantidade,percentual FROM catalogo_promocao_faixa "
        "WHERE company_id=%s AND promocao_id=%s ORDER BY quantidade LIMIT 51",
        (cid, promocao_id)).fetchall())


def regras_da_campanha(env, promocao):
    """Lê apenas linhas da campanha e empresa ativa, para simulação e integração."""
    _empresa_ativa(env, promocao.company_id)
    row = promocao._records[0]
    campanha = _campanha(row)
    linhas = env["catalogo.promocao_regra"].search(Filter.and_(
        Filter.eq("company_id", env.company_id), Filter.eq("promocao_id", promocao.id)), limit=1001)
    if len(linhas) > 1000:
        raise ValueError("Limite de regras por campanha excedido.")
    faixas = faixas_da_campanha(env, promocao.company_id, promocao.id) if row["tipo"] == "faixas" else ()
    return [_regra(r._records[0], campanha, row, faixas) for r in linhas]


def conflitos_potenciais(env, promocao):
    """Campanhas liberadas com possível vigência/canal/alvo simultâneos.

    Aviso conservador: não considera saldo, condições comerciais ou futuras
    mudanças de categoria. Não promete que um conflito ocorrerá, nem altera
    o preço. A empresa ativa é a fronteira também para produtos compartilhados.
    """
    _exigir_admin(env)
    _empresa_ativa(env, promocao.company_id)
    return env.conn.execute("""
        SELECT p.id,p.nome,p.prioridade,p.acumulavel
        FROM catalogo_promocao p JOIN catalogo_promocao alvo
          ON alvo.company_id=p.company_id
        WHERE alvo.company_id=%s AND alvo.id=%s AND p.id<>alvo.id
          AND p.estado='liberada' AND p.fim>%s
          AND p.inicio<alvo.fim AND alvo.inicio<p.fim
          AND ((p.canal_pdv AND alvo.canal_pdv) OR
               (p.canal_vendas AND alvo.canal_vendas) OR
               (p.canal_ecommerce AND alvo.canal_ecommerce))
          AND EXISTS (
            SELECT 1 FROM catalogo_promocao_regra a
            JOIN catalogo_promocao_regra b ON b.company_id=a.company_id
            LEFT JOIN core_produto pa ON pa.id=a.produto_id
              AND (pa.company_id=a.company_id OR pa.company_id IS NULL)
            LEFT JOIN core_produto pb ON pb.id=b.produto_id
              AND (pb.company_id=b.company_id OR pb.company_id IS NULL)
            WHERE a.company_id=alvo.company_id AND a.promocao_id=alvo.id
              AND b.promocao_id=p.id
              AND (a.produto_id=b.produto_id OR a.categoria_id=b.categoria_id
                   OR a.categoria_id=pb.categoria_id OR b.categoria_id=pa.categoria_id)
          )
        ORDER BY p.prioridade DESC,p.id LIMIT 4
        """, (env.company_id, promocao.id, clock.now())).fetchall()


def dominio_situacao(estado, agora=None):
    agora = agora or clock.now()
    liberada = Filter.eq("estado", "liberada")
    if estado == "agendada":
        return Filter.and_(liberada, Filter.gt("inicio", agora))
    if estado == "ativa":
        return Filter.and_(liberada, Filter.le("inicio", agora), Filter.gt("fim", agora))
    if estado == "encerrada":
        return Filter.or_(Filter.eq("estado", "encerrada"), Filter.and_(liberada, Filter.le("fim", agora)))
    if estado in {"rascunho", "pausada", "cancelada"}:
        return Filter.eq("estado", estado)
    return Filter.in_("id", [])


class PromocaoUso(_Empresa):
    """Histórico imutável na interface. Só o serviço transacional grava."""
    _name = "catalogo.promocao_uso"
    _description = "Utilização de promoção"
    _rec_name = "referencia"
    _order = "reservado_em desc, id"
    referencia = fields.Char("Referência", readonly=True)
    canal = fields.Selection([("pdv", "PDV"), ("vendas", "Vendas"), ("ecommerce", "E-commerce")], "Canal", readonly=True)
    estado = fields.Selection([("reservado", "Reservado"), ("confirmado", "Confirmado"),
                              ("liberado", "Liberado"), ("estornado", "Estornado")], "Situação", readonly=True)
    bruto = fields.Monetary("Valor bruto", readonly=True)
    liquido = fields.Monetary("Valor líquido", readonly=True)
    desconto = fields.Monetary("Desconto", compute=lambda r: r.bruto - r.liquido, depends=("bruto", "liquido"))
    reservado_em = fields.Datetime("Reserva", readonly=True)
    confirmado_em = fields.Datetime("Confirmação", readonly=True)
    encerrado_em = fields.Datetime("Encerramento", readonly=True)
    campanhas = fields.Char("Campanhas", compute=lambda r: _nomes_usados(r), depends=())

    def _regra_final(self, perm="read"):
        _exigir_admin(self.env)
        if perm != "read":
            raise AccessError("Histórico promocional somente para leitura.")
        return Filter.and_(super()._regra_final(perm), Filter.eq("company_id", self.env.company_id))

    def create_batch(self, rows):
        raise AccessError("Histórico promocional somente para leitura.")

    def write(self, vals):
        raise AccessError("Histórico promocional somente para leitura.")

    def unlink(self):
        raise AccessError("Histórico promocional somente para leitura.")

    def archive(self):
        raise AccessError("Histórico promocional somente para leitura.")


def _nomes_usados(rec):
    snapshot = rec._records[0].get("snapshot") or {}
    nomes = snapshot.get("campanhas", {})
    return ", ".join(sorted({nomes.get(b["campanha"], "Campanha") for b in snapshot.get("descontos", [])}))
