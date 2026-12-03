"""Pacotes de banho e tosa (Fase 2): o que a loja vende, a venda ao pet, o saldo e o uso por OS fechada.

Regras:
* Ao vender, as sessões e o preço vêm do pacote (podem ser ajustados) e a validade conta a partir da venda.
* Ao fechar (receber) uma OS de um pet com pacote válido e saldo, desconta uma sessão. Uma vez por OS (chave única).
* Sem saldo ou vencido, o pacote fica "Esgotado" ou "Vencido" e aparece em ``pacotes_a_renovar``.
"""

from __future__ import annotations

from datetime import timedelta

from mooduo import clock
from mooduo.orm import Filter, Model, computed, fields
from mooduo.orm.registry import post_write_hooks

from ..mooduo_service import models as _servico  # noqa: F401  (a OS precisa estar registrada)


class _Empresa(Model):
    _company_scoped = True
    company_id = fields.Many2one("core.company", "Empresa", required=True)


class Pacote(_Empresa):
    """O que a loja vende: um número de sessões de banho e tosa, com validade e preço."""

    _name = "petshop.pacote"
    _description = "Pacote de banho e tosa"
    _order = "nome"
    _rec_name = "nome"

    nome = fields.Char("Pacote", required=True, help="Ex.: 10 banhos, 4 tosas, banho + tosa mensal.")
    sessoes = fields.Integer("Sessões", required=True, default=10)
    validade_dias = fields.Integer("Validade (dias)", default=90, help="Contada a partir da venda.")
    preco = fields.Monetary("Preço", default=0)
    observacao = fields.Char("Observação")
    ativo = fields.Boolean("Ativo", default=True)


def _valida_pacote(model, vals, rec):
    if "sessoes" in vals and int(vals["sessoes"] or 0) <= 0:
        raise ValueError("Informe ao menos uma sessão no pacote.")
    if "validade_dias" in vals and int(vals["validade_dias"] or 0) <= 0:
        raise ValueError("A validade precisa ter ao menos um dia.")
    if "nome" in vals:
        vals["nome"] = str(vals.get("nome") or "").strip()
        if not vals["nome"]:
            raise ValueError("Informe o nome do pacote.")
    return vals


Pacote._vals_hooks.append(_valida_pacote)


class Venda(_Empresa):
    """Um pacote vendido a um pet. O saldo e a validade ficam aqui; cada OS fechada gera um uso."""

    _name = "petshop.pacote_venda"
    _description = "Pacote vendido"
    _order = "validade_ate, id"
    _rec_name = "pacote_id"

    pacote_id = fields.Many2one("petshop.pacote", "Pacote", required=True, check_company=True)
    ativo_id = fields.Many2one("svc.ativo", "Pet", required=True, check_company=True)
    vendido_em = fields.Date("Vendido em")
    validade_ate = fields.Date("Válido até")
    sessoes = fields.Integer("Sessões compradas", required=True)
    preco = fields.Monetary("Preço", default=0)
    observacao = fields.Char("Observação")
    uso_ids = fields.One2many("petshop.pacote_uso", "venda_id", "Sessões usadas", editable=False)
    usadas = fields.Integer("Usadas", readonly=True, compute=lambda rec: _usadas(rec), depends=("uso_ids",))
    saldo = fields.Integer("Saldo", readonly=True, compute=lambda rec: _saldo(rec), depends=("sessoes", "uso_ids"))
    situacao = fields.Char("Situação", readonly=True, compute=lambda rec: _situacao(rec),
                           depends=("sessoes", "uso_ids", "validade_ate"))

    @computed("pacote_id", "ativo_id")
    def _compute_display_name(self):
        """O nome do pacote e o pet ("Pacote 4 banhos — Rex"), não o id do pacote."""
        # nomes direto da tabela: browse do pet carrega as relações dele (os pacotes vendidos) e voltaria aqui
        pacotes = _nomes(self.env, "petshop_pacote", [r._records[0].get("pacote_id") for r in self])
        pets = _nomes(self.env, "svc_ativo", [r._records[0].get("ativo_id") for r in self])
        for r in self:
            row = r._records[0]
            nome = pacotes.get(str(row.get("pacote_id"))) or "Pacote"
            pet = pets.get(str(row.get("ativo_id")))
            r.display_name = f"{nome} — {pet}" if pet else nome


class Uso(_Empresa):
    """Uma sessão descontada, por OS fechada. A OS é única: nunca desconta duas vezes."""

    _name = "petshop.pacote_uso"
    _description = "Sessão do pacote usada"
    _order = "usado_em desc, id"
    _rec_name = "ordem_id"

    venda_id = fields.Many2one("petshop.pacote_venda", "Pacote vendido", required=True, check_company=True)
    ordem_id = fields.Many2one("svc.ordem", "Ordem de serviço", required=True, check_company=True)
    usado_em = fields.Date("Usado em")

    @computed("ordem_id")
    def _compute_display_name(self):
        """A OS que usou a sessão (OS/2026/00001), não o id dela."""
        ordens = _nomes(self.env, "svc_ordem", [r._records[0].get("ordem_id") for r in self])
        for r in self:
            r.display_name = ordens.get(str(r._records[0].get("ordem_id"))) or "Sessão usada"


def _nomes(env, tabela: str, ids) -> dict:
    """{id: nome} lido direto da tabela (o RLS da empresa vale do mesmo jeito)."""
    ids = list({i for i in ids if i})
    if not ids:
        return {}
    rows = env.conn.execute(f"SELECT id, nome FROM {tabela} WHERE id = ANY(%s)", (ids,)).fetchall()
    return {str(i): n for i, n in rows}


def _linha(rec):
    return rec._records[0] if rec._records else None


def _usadas(rec) -> int:
    r = _linha(rec)
    if not r or not r.get("id"):
        return 0
    return rec.env["petshop.pacote_uso"].search_count(Filter.eq("venda_id", r["id"]))


def _saldo(rec) -> int:
    r = _linha(rec)
    if not r:
        return 0
    return int(r.get("sessoes") or 0) - _usadas(rec)


def _situacao(rec) -> str:
    r = _linha(rec)
    if not r:
        return ""
    if _saldo(rec) <= 0:
        return "Esgotado"
    if r.get("validade_ate") and r["validade_ate"] < clock.hoje(rec.env):
        return "Vencido"
    return "Ativo"


def _preparar_venda(model, vals, rec):
    """Ao vender: sessões, preço e validade vêm do pacote (podem ser ajustados antes de salvar)."""
    if rec is None or not len(rec):
        if not vals.get("pacote_id"):
            raise ValueError("Escolha o pacote.")
        pacote = model.env["petshop.pacote"].browse([vals["pacote_id"]])
        if not pacote:
            raise ValueError("Pacote não encontrado.")
        vals.setdefault("sessoes", pacote.sessoes)
        vals.setdefault("preco", pacote.preco)
        hoje = clock.hoje(model.env)
        vals.setdefault("vendido_em", hoje)
        vals.setdefault("validade_ate", hoje + timedelta(days=int(pacote.validade_dias or 90)))
    if int(vals.get("sessoes", 1) or 0) <= 0:
        raise ValueError("Informe ao menos uma sessão no pacote.")
    return vals


Venda._vals_hooks.append(_preparar_venda)


def _consumir_ao_fechar(records, action) -> None:
    """Ao fechar (receber) uma OS de pet com pacote válido e saldo, desconta uma sessão. Uma vez por OS."""
    if getattr(records, "_name", "") != "svc.ordem" or action != "alterado":
        return
    if "estado" not in (getattr(records, "_touched", ()) or ()):
        return
    env = records.env
    hoje = clock.hoje(env)
    for ordem in records:
        o = ordem._records[0]
        if o.get("estado") != "fechada" or not o.get("ativo_id"):
            continue
        if env["petshop.pacote_uso"].search_count(Filter.eq("ordem_id", o["id"])):
            continue                                                  # esta OS já descontou
        vendas = env["petshop.pacote_venda"].search(
            Filter.and_(Filter.eq("ativo_id", o["ativo_id"]), Filter.ge("validade_ate", hoje)),
            order="validade_ate, id", limit=20)
        for v in vendas:
            if v.saldo > 0:
                env["petshop.pacote_uso"].create({"venda_id": v.id, "ordem_id": o["id"], "usado_em": hoje})
                break


if _consumir_ao_fechar not in post_write_hooks:
    post_write_hooks.append(_consumir_ao_fechar)


def pacotes_a_renovar(env, dias: int = 15) -> list:
    """Pacotes que acabam: sem saldo ou com 1 sessão, ou vencendo em até ``dias``. Base do aviso de renovação (Fase 3)."""
    limite = clock.hoje(env) + timedelta(days=dias)
    vendas = env["petshop.pacote_venda"].search(Filter.TRUE, order="validade_ate", limit=2000)
    return [v for v in vendas if v.saldo <= 1 or v.validade_ate <= limite]
