"""Plano de contas e grupo de contas, no papel de account.account e account.group.

A conta tem código, nome e tipo. O grupo não é escolhido na conta: o código
cai no grupo de prefixo mais longo que o contém (1 cobre 1.01.001; 1.01 ganha
de 1). O grupo pai é o outro grupo, do mesmo âmbito, com prefixo mais curto
que também contém este.
"""

from __future__ import annotations

import datetime as dt
import logging
import re

from mooduo.orm import Model, computed, fields, post_write_hooks

from .regras_contabeis import LANCAMENTOS, REGIMES, limpar_cache
from .tabelas import CONCILIA_SEMPRE, GRUPOS_INTERNOS, TIPOS_CONTA, grupo_interno, traz_saldo_inicial

_reclassificando = False
log = logging.getLogger("mooduo.financeiro")

# Máscara do Plano Referencial (C31). Até a migração do referencial, só aviso no log: nenhuma conta
# de hoje casa com ela (plano contábil, seção 5.3 e risco 15). O bloqueio entra na Etapa 7b.
MASCARA_C31 = (re.compile(r"^[1-3](\.\d{2}){4,5}\.(\d{3}|\d{5})$"), re.compile(r"^9(\.\d{2}){3}\.\d{3}$"))
_avisados: set[str] = set()


def _avisar_mascara(codigo: str) -> None:
    if _reclassificando or not codigo or codigo in _avisados or any(m.match(codigo) for m in MASCARA_C31):
        return
    _avisados.add(codigo)
    log.warning("conta %s fora da máscara do Plano Referencial (C31): só aviso até a migração", codigo)


def cabe_no_prefixo(inicio: str | None, fim: str | None, codigo: str | None) -> bool:
    """O código está no intervalo do prefixo (comparação pelo tamanho do prefixo, como no Odoo)."""
    if not inicio or not codigo:
        return False
    fim = fim or inicio
    return inicio <= codigo[:len(inicio)] and codigo[:len(fim)] <= fim


def _ambito(company_id, outro) -> bool:
    """Grupo compartilhado vale para a conta da empresa. Conta compartilhada só usa grupo compartilhado."""
    if company_id is None:
        return outro is None
    return outro is None or outro == company_id


def _melhor(rows, codigo, company_id, *, pai_de: str | None = None, exceto=None):
    """Prefixo mais longo que contém o código. Para pai, o prefixo tem de ser mais curto que o do filho."""
    if not codigo:
        return None
    melhor, chave_melhor = None, (-1, -1)
    for row in rows:
        if row.get("id") == exceto or row.get("deleted_at"):
            continue
        if not _ambito(company_id, row.get("company_id")):
            continue
        ini = row.get("prefixo_inicial") or ""
        if not cabe_no_prefixo(ini, row.get("prefixo_final"), codigo):
            continue
        if pai_de is not None and len(ini) >= len(pai_de):
            continue
        # empate de tamanho: o grupo da própria empresa ganha do compartilhado
        chave = (len(ini), 1 if row.get("company_id") is not None else 0)
        if chave > chave_melhor:
            melhor, chave_melhor = row["id"], chave
    return melhor


class _Cadastro(Model):
    _company_shareable = True
    _sync_columns = True
    _sync_publish = True

    company_id = fields.Many2one("core.company", "Empresa")
    shared = fields.Boolean("Compartilhado", generated=True)
    origin_node_id = fields.UUID(readonly=True)
    version = fields.Integer(readonly=True)
    cloud_version = fields.Integer(readonly=True)
    hlc = fields.Char(readonly=True)
    sync_status = fields.Char(readonly=True)
    local_created_at = fields.Datetime("Cadastrado em", readonly=True)
    local_updated_at = fields.Datetime("Última alteração", readonly=True)
    cloud_synced_at = fields.Datetime(readonly=True)
    deleted_at = fields.Datetime(readonly=True)


class GrupoConta(_Cadastro):
    _name = "fin.grupo_conta"
    _description = "Grupo de contas"
    _order = "prefixo_inicial, nome"
    _rec_name = "nome"

    nome = fields.Char("Nome", required=True)
    prefixo_inicial = fields.Char(
        "Prefixo inicial",
        help="A conta entra aqui quando o código começa neste intervalo. Ex.: 1 cobre 1.01.001.")
    prefixo_final = fields.Char(
        "Prefixo final",
        help="Se ficar vazio, repete o prefixo inicial. Ex.: de 1.01 até 1.09.")
    grupo_pai_id = fields.Many2one(
        "fin.grupo_conta", "Grupo pai", readonly=True, check_company=True,
        help="O grupo de prefixo mais curto que contém este. Calculado pelo código.")
    contas_ids = fields.One2many("fin.conta", "grupo_id", "Contas deste grupo")

    @computed("prefixo_inicial", "nome")
    def _compute_display_name(self):
        for r in self:
            r.display_name = f"{r.prefixo_inicial} {r.nome}" if r.prefixo_inicial else r.nome


class Conta(_Cadastro):
    _name = "fin.conta"
    _description = "Conta"
    _order = "codigo, nome"
    _rec_name = "nome"

    codigo = fields.Char("Código", required=True, help="Ex.: 1.01.001. A consulta e o grupo usam este código.")
    nome = fields.Char("Nome da conta", required=True)
    tipo = fields.Selection(TIPOS_CONTA, "Tipo", required=True,
                            help="Usado nos relatórios e no fechamento: define se o saldo passa para o ano seguinte.")
    conciliavel = fields.Boolean(
        "Permite conciliação", default=False,
        help="Casa lançamentos desta conta (fatura com pagamento). A receber e a pagar conciliam sempre.")
    obsoleta = fields.Boolean("Obsoleta", default=False, help="Continua no histórico e some das escolhas novas.")
    nao_comercial = fields.Boolean(
        "Não comercial", default=False,
        help="Em contas a receber ou a pagar, separa operação que não é compra nem venda.")
    observacao = fields.Text("Notas internas")
    grupo_id = fields.Many2one(
        "fin.grupo_conta", "Grupo", readonly=True, check_company=True,
        help="Calculado pelo prefixo do código. O prefixo mais longo ganha.")
    grupo_interno = fields.Selection(GRUPOS_INTERNOS, "Grupo interno", readonly=True)
    traz_saldo_inicial = fields.Boolean(
        "Traz o saldo para o próximo exercício", readonly=True,
        help="Ativo, passivo e patrimônio levam o saldo. Receita e despesa começam zeradas.")

    @computed("codigo", "nome")
    def _compute_display_name(self):
        for r in self:
            r.display_name = f"{r.codigo} {r.nome}" if r.codigo else r.nome


class RegraContabil(_Cadastro):
    """Conta de débito e de crédito de uma movimentação do sistema, por empresa e por regime tributário.

    As regras nascem do padrão (``regras_contabeis.REGRAS``) e o contador ajusta cada uma aqui.
    """

    _name = "fin.regra_contabil"
    _description = "Regra contábil"
    _order = "ordem, codigo"
    _rec_name = "nome"

    company_id = fields.Many2one("core.company", "Empresa", required=True)
    codigo = fields.Char("Movimentação", required=True,
                         help="Identificador fixo da movimentação. O sistema procura a regra por ele.")
    grupo = fields.Char("Grupo")
    nome = fields.Char("Nome", required=True)
    regime = fields.Selection(REGIMES, "Regime", required=True,
                              help="A regra do regime da empresa vale mais que a de todos os regimes.")
    conta_debito_id = fields.Many2one("fin.conta", "Conta de débito", check_company=True,
                                      help="Vazio quando a movimentação não gera lançamento nesse regime.")
    conta_credito_id = fields.Many2one("fin.conta", "Conta de crédito", check_company=True,
                                       help="Vazio quando a movimentação não gera lançamento nesse regime.")
    lancamento = fields.Selection(LANCAMENTOS, "Situação", required=True,
                                  help="Já lança: o sistema faz o lançamento hoje. Só configurada: a conta está definida, "
                                       "mas o lançamento ainda não existe.")
    justificativa = fields.Text("Por que estas contas")
    ordem = fields.Integer("Ordem")
    ativo = fields.Boolean("Ativa", default=True)

    @computed("nome", "regime")
    def _compute_display_name(self):
        for r in self:
            r.display_name = f"{r.nome} ({r.regime})" if r.regime and r.regime != "todos" else r.nome


def _regra_gravada(records, action) -> None:
    if records._name == "fin.regra_contabil":
        limpar_cache(records.env)


if _regra_gravada not in post_write_hooks:
    post_write_hooks.append(_regra_gravada)


def _empresa(model, vals, rec) -> object:
    cur = rec._records[0] if rec else {}
    if vals.get("shared"):
        return None
    if "company_id" in vals:
        return vals["company_id"]
    if rec is not None:
        return cur.get("company_id")
    return model.env.company_id


def _linhas(env, modelo) -> list[dict]:
    return [dict(r._records[0]) for r in env[modelo].search()]


def _grupo_hook(model, vals, rec):
    cur = dict(rec._records[0]) if rec else {}
    nome = (vals.get("nome") if "nome" in vals else cur.get("nome") or "") or ""
    if not str(nome).strip():
        raise ValueError("Preencha o nome do grupo de contas.")
    if "nome" in vals:
        vals["nome"] = str(nome).strip()
    ini = vals.get("prefixo_inicial", cur.get("prefixo_inicial"))
    fim = vals.get("prefixo_final", cur.get("prefixo_final"))
    ini = (str(ini).strip() if ini else "") or None
    fim = (str(fim).strip() if fim else "") or None
    if fim and not ini:
        raise ValueError("Preencha o prefixo inicial. O prefixo final só fecha o intervalo.")
    if ini and not fim:
        fim = ini
    if ini and fim and fim < ini:
        raise ValueError("O prefixo final não pode ser menor que o inicial.")
    if "prefixo_inicial" in vals or "prefixo_final" in vals or rec is None:
        vals["prefixo_inicial"] = ini
        vals["prefixo_final"] = fim
    cid = _empresa(model, vals, rec)
    codigo = ini or ""
    if codigo:
        vals["grupo_pai_id"] = _melhor(
            _linhas(model.env, "fin.grupo_conta"), codigo, cid, pai_de=codigo, exceto=cur.get("id"))
    else:
        vals["grupo_pai_id"] = None
    return vals


def _conta_hook(model, vals, rec):
    cur = dict(rec._records[0]) if rec else {}
    m = {**cur, **vals}
    nome = (m.get("nome") or "")
    codigo = (m.get("codigo") or "")
    if not str(nome).strip():
        raise ValueError("Preencha o nome da conta.")
    if not str(codigo).strip():
        raise ValueError("Preencha o código da conta.")
    if "nome" in vals or rec is None:
        vals["nome"] = str(nome).strip()
    if "codigo" in vals or rec is None:
        vals["codigo"] = str(codigo).strip()
    tipo = m.get("tipo")
    if not tipo:
        raise ValueError("Escolha o tipo da conta.")
    vals["grupo_interno"] = grupo_interno(tipo)
    vals["traz_saldo_inicial"] = traz_saldo_inicial(tipo)
    if tipo in CONCILIA_SEMPRE:
        vals["conciliavel"] = True
    if tipo == "off_balance" and vals.get("conciliavel", m.get("conciliavel")):
        # Odoo (account_account.py:184-193): conta de compensação não concilia nem leva imposto
        raise ValueError("Conta de compensação (fora do balanço) não pode permitir conciliação.")
    if "codigo" in vals or rec is None:
        _avisar_mascara(vals.get("codigo", codigo))
    cid = _empresa(model, vals, rec)
    vals["grupo_id"] = _melhor(_linhas(model.env, "fin.grupo_conta"), vals.get("codigo", codigo), cid)
    return vals


GrupoConta._vals_hooks.append(_grupo_hook)
Conta._vals_hooks.append(_conta_hook)


def reclassificar(env) -> None:
    """Recalcula pai dos grupos e grupo das contas depois que um prefixo muda."""
    grupos = _linhas(env, "fin.grupo_conta")
    for row in grupos:
        ini = row.get("prefixo_inicial") or ""
        pai = _melhor(grupos, ini, row.get("company_id"), pai_de=ini, exceto=row["id"]) if ini else None
        if pai != row.get("grupo_pai_id"):
            env["fin.grupo_conta"].browse([row["id"]])._do_write({"grupo_pai_id": pai}, "alterado")
    for row in _linhas(env, "fin.conta"):
        grupo = _melhor(grupos, row.get("codigo"), row.get("company_id"))
        if grupo != row.get("grupo_id"):
            env["fin.conta"].browse([row["id"]])._do_write({"grupo_id": grupo}, "alterado")


def _apos_gravar(records, action) -> None:
    global _reclassificando
    if _reclassificando or not records or records._name not in ("fin.grupo_conta", "fin.conta"):
        return
    if records._name == "fin.conta" and action != "arquivado":
        return  # a própria conta já recebeu o grupo no gancho
    _reclassificando = True
    try:
        reclassificar(records.env)
    finally:
        _reclassificando = False
log = logging.getLogger("mooduo.financeiro")

# Máscara do Plano Referencial (C31). Até a migração do referencial, só aviso no log: nenhuma conta
# de hoje casa com ela (plano contábil, seção 5.3 e risco 15). O bloqueio entra na Etapa 7b.
MASCARA_C31 = (re.compile(r"^[1-3](\.\d{2}){4,5}\.(\d{3}|\d{5})$"), re.compile(r"^9(\.\d{2}){3}\.\d{3}$"))
_avisados: set[str] = set()


def _avisar_mascara(codigo: str) -> None:
    if _reclassificando or not codigo or codigo in _avisados or any(m.match(codigo) for m in MASCARA_C31):
        return
    _avisados.add(codigo)
    log.warning("conta %s fora da máscara do Plano Referencial (C31): só aviso até a migração", codigo)


if _apos_gravar not in post_write_hooks:
    post_write_hooks.append(_apos_gravar)


# --------------------------------------------------------------------------- histórico da conta (fin_conta_versao)
def versionar(env, conta_ids, hoje=None) -> int:
    """Código, nome e tipo de cada conta com vigência (plano contábil, Etapa 4; spec 3.3).

    A conta sem versão ganha a inicial. Se o código, o nome ou o tipo mudou, a versão aberta fecha na
    véspera e abre outra a partir de hoje (no mesmo dia, a versão aberta de hoje é só atualizada).
    Devolve quantas versões foram gravadas.
    """
    if not conta_ids:
        return 0
    if env.conn.execute("SELECT to_regclass('fin_conta_versao')").fetchone()[0] is None:
        return 0                                         # banco antes da migração 0006
    from mooduo import clock

    hoje = hoje or clock.hoje(env)
    gravadas = 0
    rows = env.conn.execute(
        """SELECT c.id, c.company_id, c.codigo, c.nome, c.tipo, v.id, v.codigo, v.nome, v.tipo, v.valido_de
             FROM fin_conta c
             LEFT JOIN fin_conta_versao v ON v.conta_id = c.id AND v.valido_ate IS NULL
            WHERE c.id = ANY(%s)""", (list(conta_ids),)).fetchall()
    for cid, emp, codigo, nome, tipo, vid, vcod, vnome, vtipo, vde in rows:
        if vid is not None and (vcod, vnome, vtipo) == (codigo, nome, tipo):
            continue
        if vid is not None and vde >= hoje:
            env.conn.execute("UPDATE fin_conta_versao SET codigo=%s, nome=%s, tipo=%s WHERE id=%s",
                             (codigo, nome, tipo, vid))
        else:
            motivo = "versão inicial"
            if vid is not None:
                env.conn.execute("UPDATE fin_conta_versao SET valido_ate=%s WHERE id=%s",
                                 (hoje - dt.timedelta(days=1), vid))
                motivo = "alteração de " + ", ".join(
                    n for n, a, b in (("código", vcod, codigo), ("nome", vnome, nome), ("tipo", vtipo, tipo)) if a != b)
            env.conn.execute(
                """INSERT INTO fin_conta_versao (id, company_id, conta_id, codigo, nome, tipo, valido_de, motivo)
                   VALUES (gen_random_uuid(), %s, %s, %s, %s, %s, %s, %s)""",
                (emp, cid, codigo, nome, tipo, hoje, motivo))
        gravadas += 1
    return gravadas


def _versionar_apos_gravar(records, action) -> None:
    if records and records._name == "fin.conta" and action != "arquivado":
        versionar(records.env, [r.id for r in records])


if _versionar_apos_gravar not in post_write_hooks:
    post_write_hooks.append(_versionar_apos_gravar)
