"""Cadastros do ponto: jornada de trabalho e vínculo do funcionário com a jornada (Fase 1).

A marcação (``ponto_marcacao``) não tem modelo aqui de propósito: ela só é gravada por ``servico.registrar``, em SQL,
e nunca é alterada. Jornada e vínculo são cadastros comuns, por empresa, e só administradores (RH) alteram.

As regras rodam sobre os valores que vão ser gravados (antes do INSERT ou UPDATE), para o usuário ver a mensagem de
negócio e não um erro de banco.
"""

from __future__ import annotations

from datetime import date

from mooduo import clock
from mooduo.orm import AccessError, DomainError, Filter, Model, computed, fields

REGIMES = [("mensalista", "Mensalista"), ("horista", "Horista"), ("flexivel", "Flexível"), ("movel", "Móvel")]
CAMPOS_JORNADA = ("minutos_dia", "tolerancia_atraso_min", "tolerancia_extra_min")
DOMINIO_FUNCIONARIO = [["company_id", "=", "$empresa"], ["eh_funcionario", "=", True], ["ativo", "=", True]]
CAMPOS_VINCULO = ("parceiro_id", "jornada_id", "inicio", "fim", "ativo", "gestor_id")


def _exigir_admin(env, acao: str) -> None:
    from ..mooduo_core.models import is_admin

    if not is_admin(env):
        raise AccessError(f"Só administradores podem {acao} jornadas e vínculos de ponto.")


def _checar_jornada(v: dict) -> None:
    minutos = v.get("minutos_dia")
    if minutos is None or not 0 < int(minutos) <= 1440:
        raise DomainError("A carga diária deve ficar entre 1 e 1440 minutos.")
    if int(v.get("tolerancia_atraso_min") or 0) < 0 or int(v.get("tolerancia_extra_min") or 0) < 0:
        raise DomainError("As tolerâncias não podem ser negativas.")


def _data(valor) -> date | None:
    if valor in (None, ""):
        return None
    return valor if isinstance(valor, date) else date.fromisoformat(str(valor)[:10])


def _checar_vinculo(env, v: dict, id_atual=None, *, checar_funcionario=True) -> None:
    if checar_funcionario:
        pessoa = env["core.parceiro"].search_count(Filter.and_(
            Filter.eq("id", v.get("parceiro_id")),
            Filter.eq("company_id", env.company_id),
            Filter.eq("eh_funcionario", True),
            Filter.eq("ativo", True),
        ))
        if not pessoa:
            raise DomainError("Escolha um funcionário ativo da empresa atual.")
    inicio, fim = _data(v.get("inicio")), _data(v.get("fim"))
    if fim and inicio and fim < inicio:
        raise DomainError("A data de fim não pode ser anterior à data de início.")
    if v.get("gestor_id") and not env.conn.execute(
        """SELECT 1 FROM core_user u WHERE u.id = %s AND u.ativo
           AND (u.company_id = %s OR EXISTS (
               SELECT 1 FROM core_user_company uc WHERE uc.user_id = u.id AND uc.company_id = %s))""",
        (v["gestor_id"], env.company_id, env.company_id),
    ).fetchone():
        raise DomainError("Escolha um gestor ativo com acesso a esta empresa.")
    if not v.get("ativo", True):
        return
    jornada_ativa = env["ponto.jornada"].search_count(Filter.and_(
        Filter.eq("id", v["jornada_id"]), Filter.eq("ativo", True)))
    if not jornada_ativa:
        raise DomainError("Esta jornada está arquivada. Escolha uma jornada ativa.")
    termos = [Filter.eq("parceiro_id", v["parceiro_id"]), Filter.eq("ativo", True)]
    if id_atual is not None:
        termos.append(Filter.ne("id", id_atual))
    if env["ponto.vinculo"].search_count(Filter.and_(*termos)):
        raise DomainError("Este funcionário já tem um vínculo ativo nesta empresa. Encerre o anterior antes.")


class _Empresa(Model):
    _company_scoped = True
    company_id = fields.Many2one("core.company", "Empresa", required=True)


class Jornada(_Empresa):
    _name = "ponto.jornada"
    _table = "ponto_jornada"
    _description = "Jornada de trabalho"
    _order = "nome"
    _rec_name = "nome"

    nome = fields.Char("Nome da jornada", required=True)
    regime = fields.Selection(REGIMES, "Regime", required=True, default="mensalista")
    minutos_dia = fields.Integer("Carga diária (minutos)", required=True, default=480,
                                 help="480 = 8 horas por dia.")
    tolerancia_atraso_min = fields.Integer("Tolerância de atraso (min)", default=0,
                                           help="Atraso dentro deste limite não conta como atraso.")
    tolerancia_extra_min = fields.Integer("Tolerância de hora extra (min)", default=0,
                                          help="Excesso dentro deste limite não conta como hora extra.")
    ativo = fields.Boolean("Ativa", default=True)

    def create_batch(self, rows):
        _exigir_admin(self.env, "cadastrar")
        for row in rows:
            _checar_jornada({"minutos_dia": 480, "tolerancia_atraso_min": 0, "tolerancia_extra_min": 0, **row})
        return super().create_batch(rows)

    def write(self, vals):
        _exigir_admin(self.env, "alterar")
        for rec in self:
            _checar_jornada({**{c: getattr(rec, c) for c in CAMPOS_JORNADA}, **vals})
        return super().write(vals)

    def archive(self):
        _exigir_admin(self.env, "arquivar")
        em_uso = self.env["ponto.vinculo"].search_count(Filter.and_(
            Filter.eq("jornada_id", self.id), Filter.eq("ativo", True)))
        if em_uso:
            raise DomainError("Há funcionários com vínculo ativo nesta jornada. Troque a jornada deles antes de arquivar.")
        return super().archive()


class Vinculo(_Empresa):
    _name = "ponto.vinculo"
    _table = "ponto_vinculo"
    _description = "Vínculo de ponto"
    _order = "ativo desc, inicio desc"

    parceiro_id = fields.Many2one("core.parceiro", "Funcionário", required=True, check_company=True,
                                 domain=DOMINIO_FUNCIONARIO)
    jornada_id = fields.Many2one("ponto.jornada", "Jornada", required=True, check_company=True)
    gestor_id = fields.Many2one("core.user", "Gestor responsável",
                               help="Este usuário poderá consultar os registros do vínculo, mas não editá-los.")
    filial = fields.Char("Filial")
    centro_custo = fields.Char("Centro de custo")
    departamento = fields.Char("Departamento")
    inicio = fields.Date("Início do vínculo", required=True, default=lambda env: clock.hoje(env))
    fim = fields.Date("Fim do vínculo", help="Em branco enquanto o vínculo estiver em vigor.")
    ativo = fields.Boolean("Ativo", default=True)

    @computed("parceiro_id")
    def _compute_display_name(self):
        for r in self:
            pessoa = r.env["core.parceiro"].browse([r.parceiro_id]) if r.parceiro_id else None
            r.display_name = pessoa.nome if pessoa is not None else "Vínculo de ponto"

    def create_batch(self, rows):
        _exigir_admin(self.env, "cadastrar")
        ativos_no_lote = set()
        for row in rows:
            v = {"ativo": True, **row}
            _checar_vinculo(self.env, v)
            if v.get("ativo", True):
                if v["parceiro_id"] in ativos_no_lote:
                    raise DomainError("Este funcionário aparece mais de uma vez com vínculo ativo no mesmo lançamento.")
                ativos_no_lote.add(v["parceiro_id"])
        return super().create_batch(rows)

    def write(self, vals):
        _exigir_admin(self.env, "alterar")
        for rec in self:
            trocou_funcionario = "parceiro_id" in vals and str(vals["parceiro_id"]) != str(rec.parceiro_id)
            if trocou_funcionario:
                # Serializa a troca com a inclusão de foto, que trava o mesmo vínculo.
                self.env.conn.execute("SELECT id FROM ponto_vinculo WHERE id = %s FOR UPDATE", (rec.id,))
                foto = self.env.conn.execute(
                    "SELECT 1 FROM ponto_foto_referencia WHERE vinculo_id = %s", (rec.id,),
                ).fetchone()
                if foto:
                    raise DomainError("Remova a foto de referência antes de trocar o funcionário do vínculo.")
            _checar_vinculo(self.env, {**{c: getattr(rec, c) for c in CAMPOS_VINCULO}, **vals},
                            id_atual=rec.id, checar_funcionario=trocou_funcionario)
        return super().write(vals)

    def archive(self):
        _exigir_admin(self.env, "encerrar")
        return super().archive()
