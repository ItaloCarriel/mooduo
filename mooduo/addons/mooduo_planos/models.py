"""Planos: plano (código estável), versão (vigência, vitrine do site e campos fiscais) e as linhas da versão (preços,
limites, módulos e add-ons, ids nos gateways).

O banco garante as travas (``migrations/0001_planos.sql``); aqui ficam as mesmas regras com mensagem clara, a
numeração da versão e a empresa das linhas (sempre a da versão). Situação, publicação e encerramento não são campos
de formulário: mudam só pelo serviço (``servico.py``).
"""

from __future__ import annotations

import functools
import re

from mooduo.addons.mooduo_core import segmentos
from mooduo.orm import Model, computed, fields

ESTADOS_VERSAO = [("rascunho", "Rascunho"), ("publicada", "Publicada"), ("encerrada", "Encerrada")]
PERIODICIDADES = [("mensal", "Mensal"), ("anual", "Anual")]
TIPOS_LIMITE = [("quantidade", "Quantidade"), ("sim_nao", "Sim ou não")]
TIPOS_ITEM = [("modulo", "Módulo"), ("addon", "Add-on")]
TIPOS_DESCONTO = [("percentual", "Percentual"), ("valor", "Valor fixo")]
GATEWAYS = [("stripe", "Stripe"), ("asaas", "Asaas")]
MOEDAS = [("BRL", "Real (BRL)")]

CODIGO_RE = re.compile(r"^[a-z0-9-]+$")
CHAVE_RE = re.compile(r"^[a-z0-9_]+$")

# Campos fiscais da NFS-e da Mooduo registrados no plano da base central (parecer do Contador; o Fiscal confirma).
FISCAL_PADRAO = {"item_lc116": "01.05", "codigo_trib_nacional": "010501", "nbs": "1.1506.21.00",
                 "descricao_fiscal": "Empresa optante pelo Simples Nacional."}
TRIAL_DIAS_PADRAO = 3          # teste grátis de 3 dias (decisão do Italo, 07/12/2026)

# O que muda numa versão já publicada: a vitrine do site e a observação. O fim da vigência muda enquanto ela está
# publicada (para dar lugar à versão seguinte) e no Encerrar; os ids nos gateways mudam a qualquer momento.
CAMPOS_DA_VITRINE = ("visivel_site", "ordem", "destaque", "selo", "botao_rotulo", "botao_link", "observacao")


class PlanoErro(ValueError):
    pass


def _valor(model, vals, rec, campo):
    if campo in vals:
        return vals[campo]
    return getattr(rec, campo) if rec is not None else None


def _igual(model, campo, novo, atual) -> bool:
    try:
        novo = model._fields[campo].convert(novo)
    except (ValueError, TypeError):
        return False
    return (novo if novo not in ("",) else None) == (atual if atual not in ("",) else None)


def _codigo_do_plano(model, vals, rec):
    """Código em minúsculas, só letras, números e hífen. Não muda depois de criado (o site e a assinatura o usam)."""
    if "codigo" not in vals:
        return vals
    vals = dict(vals)
    codigo = (vals["codigo"] or "").strip().lower()
    if rec is not None:
        if codigo != (rec.codigo or ""):
            raise PlanoErro("O código do plano não muda depois de criado: crie outro plano.")
        vals["codigo"] = codigo
        return vals
    if not CODIGO_RE.match(codigo):
        raise PlanoErro("Código do plano: use só letras minúsculas, números e hífen (ex.: essencial).")
    vals["codigo"] = codigo
    return vals


def _numerar_versao(model, vals, rec):
    """Número da versão por plano (1, 2, 3...), na criação; a empresa é a do plano."""
    if rec is not None:
        if "plano_id" in vals and not _igual(model, "plano_id", vals["plano_id"], rec.plano_id):
            raise PlanoErro("A versão não muda de plano.")
        return vals
    env = model.env
    vals = dict(vals)
    plano = env["pln.plano"].browse([vals.get("plano_id")]) if vals.get("plano_id") else None
    if not plano:
        raise PlanoErro("Escolha o plano da versão.")
    vals["company_id"] = plano.company_id
    env.conn.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (f"pln_versao:{plano.id}",))
    vals["numero"] = env.conn.execute("SELECT coalesce(max(numero), 0) + 1 FROM pln_versao WHERE plano_id = %s",
                                      (plano.id,)).fetchone()[0]
    for campo, valor in FISCAL_PADRAO.items():          # o formulário manda os campos vazios: vazio vira o padrão
        if vals.get(campo) in (None, ""):
            vals[campo] = valor
    if vals.get("trial_dias") in (None, ""):
        vals["trial_dias"] = TRIAL_DIAS_PADRAO
    return vals


def _versao_editavel(model, vals, rec):
    """Publicada ou encerrada, a versão só muda a vitrine do site. Preço, limite, módulo e fiscal: versão nova."""
    if rec is None or rec.estado == "rascunho":
        inicio, fim = _valor(model, vals, rec, "valido_de"), _valor(model, vals, rec, "valido_ate")
        try:
            inicio = model._fields["valido_de"].convert(inicio) if inicio else None
            fim = model._fields["valido_ate"].convert(fim) if fim else None
        except (ValueError, TypeError):
            return vals
        if inicio and fim and fim < inicio:
            raise PlanoErro("O fim da vigência tem de ser igual ou depois do início.")
        return _desconto_coerente(model, vals, rec)
    for campo, novo in vals.items():
        if campo in CAMPOS_DA_VITRINE or campo == "gateway_ids":
            continue
        if campo == "valido_ate" and rec.estado == "publicada":
            fim = model._fields["valido_ate"].convert(novo) if novo else None
            if fim and fim < rec.valido_de:
                raise PlanoErro("O fim da vigência tem de ser igual ou depois do início.")
            continue
        if campo in ("preco_ids", "limite_ids", "item_ids") and not novo:
            continue
        if not _igual(model, campo, novo, getattr(rec, campo, None)):
            rotulo = model._fields[campo].string if campo in model._fields else campo
            raise PlanoErro(f"Versão publicada não muda ({rotulo}): use Nova versão.")
    return vals


def _desconto_coerente(model, vals, rec):
    """Só o campo do tipo de desconto escolhido fica preenchido (percentual ou valor fixo)."""
    if not {"desconto_tipo", "desconto_percentual", "desconto_valor_centavos"} & set(vals):
        return vals
    vals = dict(vals)
    tipo = _valor(model, vals, rec, "desconto_tipo") or None
    if tipo != "percentual":
        vals["desconto_percentual"] = None
    if tipo != "valor":
        vals["desconto_valor_centavos"] = None
    return vals


def _da_versao(model, vals, rec, *, so_rascunho: bool = True):
    """Linha da versão: a empresa é a da versão; preço, limite e módulo só mudam com a versão em rascunho."""
    env = model.env
    vals = dict(vals)
    versao_id = vals["versao_id"] if "versao_id" in vals else (rec.versao_id if rec is not None else None)
    versao = env["pln.versao"].browse([versao_id]) if versao_id else None
    if not versao:
        raise PlanoErro("A linha precisa de uma versão do plano.")
    if so_rascunho and versao.estado != "rascunho":
        raise PlanoErro("Versão publicada não muda: use Nova versão.")
    if rec is not None and "versao_id" in vals and not _igual(model, "versao_id", vals["versao_id"], rec.versao_id):
        raise PlanoErro("A linha não muda de versão.")
    vals["company_id"] = versao.company_id
    return vals


def _linha_da_versao(model, vals, rec):
    return _da_versao(model, vals, rec)


def _gateway_da_versao(model, vals, rec):
    vals = _da_versao(model, vals, rec, so_rascunho=False)
    if "id_externo" in vals:
        vals["id_externo"] = (vals["id_externo"] or "").strip()
    return vals


def _chave_do_limite(model, vals, rec):
    vals = dict(vals)
    if "chave" in vals:
        chave = (vals["chave"] or "").strip().lower()
        if not CHAVE_RE.match(chave):
            raise PlanoErro("Chave do limite: use letras minúsculas, números e sublinhado (ex.: usuarios, notas_mes).")
        vals["chave"] = chave
    ilimitado = _valor(model, vals, rec, "ilimitado")
    valor = _valor(model, vals, rec, "valor")
    tipo = _valor(model, vals, rec, "tipo") or "quantidade"
    if tipo == "sim_nao" and (ilimitado or str(valor) not in ("0", "1")):
        raise PlanoErro("Limite do tipo sim ou não: use o valor 1 (sim) ou 0 (não), sem Ilimitado.")
    if not ilimitado and valor in (None, ""):
        raise PlanoErro("Informe o valor do limite ou marque Ilimitado.")
    if ilimitado:
        vals["valor"] = None
    return vals


@functools.lru_cache(maxsize=1)
def modulos_conhecidos() -> dict[str, str]:
    """Módulos que existem nos manifestos e podem ser instalados: código → nome de exibição."""
    from mooduo.config import settings
    from mooduo.modules.manifest import load_manifests

    return {n: (m.display_name or n) for n, m in load_manifests(settings.addons_path).items() if m.installable}


def _item_valido(model, vals, rec):
    """O módulo existe nos manifestos; o ramo existe no cadastro; só o add-on tem valor e periodicidade próprios."""
    vals = dict(vals)
    if "modulo" in vals:
        modulo = (vals["modulo"] or "").strip()
        if modulo not in modulos_conhecidos():
            raise PlanoErro(f"Módulo {modulo or '(vazio)'} não existe ou não pode ser instalado.")
        vals["modulo"] = modulo
    if "ramo" in vals:
        ramo = (vals["ramo"] or "").strip() or None
        if ramo and ramo not in segmentos.ATIVIDADE:
            raise PlanoErro(f"Ramo {ramo} não existe no cadastro de ramos.")
        vals["ramo"] = ramo
    if (_valor(model, vals, rec, "tipo") or "modulo") == "modulo":
        if _valor(model, vals, rec, "valor_addon_centavos") not in (None, "") or _valor(
                model, vals, rec, "periodicidade_addon") not in (None, ""):
            raise PlanoErro("Valor e periodicidade próprios são só do add-on: o módulo está no preço do plano.")
    return vals


class _Empresa(Model):
    _company_scoped = True
    company_id = fields.Many2one("core.company", "Empresa", required=True)


class Plano(_Empresa):
    _name = "pln.plano"
    _description = "Plano"
    _order = "ordem, nome"
    _rec_name = "nome"
    _vals_hooks = [_codigo_do_plano]

    codigo = fields.Char("Código", required=True,
                         help="Estável e único (ex.: essencial). Só letras minúsculas, números e hífen. Não muda depois.")
    nome = fields.Char("Nome", required=True)
    resumo = fields.Text("Resumo", help="Uma ou duas frases para o card do plano no site.")
    ativo = fields.Boolean("Ativo", default=True)
    situacao = fields.Selection(ESTADOS_VERSAO, "Situação", readonly=True, default="rascunho",
                                help="Da versão vigente: publicada, encerrada ou só rascunhos.")
    versao_vigente_id = fields.Many2one("pln.versao", "Versão vigente", readonly=True)
    preco_mensal_txt = fields.Char("Preço mensal", readonly=True)
    preco_anual_txt = fields.Char("Preço anual", readonly=True)
    visivel_site = fields.Boolean("Visível no site", readonly=True)
    ordem = fields.Integer("Ordem", readonly=True, default=10)
    criado_em = fields.Datetime("Criado em", readonly=True)
    versao_ids = fields.One2many("pln.versao", "plano_id", "Versões")

    def write(self, vals):
        res = super().write(vals)
        if "ativo" in vals:                         # arquivado some do site: o resumo da lista acompanha
            from .servico import atualizar_resumo

            for p in self:
                atualizar_resumo(self.env, p.id)
        return res

    def unlink(self):
        """Plano não se apaga: arquiva-se (o banco recusa apagar o que tem versão publicada)."""
        raise PlanoErro("Plano não é apagado: use Arquivar.")


class Versao(_Empresa):
    _name = "pln.versao"
    _description = "Versão do plano"
    _order = "plano_id, numero desc"
    _rec_name = "numero"
    _vals_hooks = [_numerar_versao, _versao_editavel]

    plano_id = fields.Many2one("pln.plano", "Plano", required=True)
    numero = fields.Integer("Versão", readonly=True)
    estado = fields.Selection(ESTADOS_VERSAO, "Situação", readonly=True, default="rascunho")
    # Vigência
    valido_de = fields.Date("Válido de", required=True)
    valido_ate = fields.Date("Válido até", help="Vazio: sem data para terminar. Encerrar preenche com a data de hoje.")
    trial_dias = fields.Integer("Teste grátis (dias)", default=TRIAL_DIAS_PADRAO, help="0: sem teste grátis.")
    # Site
    visivel_site = fields.Boolean("Visível no site", default=False)
    ordem = fields.Integer("Ordem no site", default=10)
    destaque = fields.Boolean("Destaque", default=False)
    selo = fields.Char("Selo", help="Ex.: Mais escolhido.")
    botao_rotulo = fields.Char("Rótulo do botão", help="Ex.: Começar teste.")
    botao_link = fields.Char("Link do botão")
    # Fiscal
    item_lc116 = fields.Char("Item da LC 116")
    codigo_trib_nacional = fields.Char("Código de tributação nacional")
    nbs = fields.Char("NBS")
    descricao_fiscal = fields.Text("Descrição fiscal")
    conta_receita = fields.Char("Conta de receita", help="Código da conta no plano de contas da base central.")
    conta_receita_diferida = fields.Char("Conta de receita diferida", help="Plano anual: receita apropriada 1/12 por mês.")
    taxa_implantacao_centavos = fields.Integer("Taxa de implantação (centavos)", help="R$ 150,00 = 15000.")
    reajuste_indice = fields.Char("Índice de reajuste")
    reajuste_data_base = fields.Date("Data-base do reajuste")
    desconto_tipo = fields.Selection(TIPOS_DESCONTO, "Tipo de desconto")
    desconto_percentual = fields.Numeric("Desconto (%)", digits=(5, 2))
    desconto_valor_centavos = fields.Integer("Desconto (centavos)")
    desconto_prazo_meses = fields.Integer("Prazo do desconto (meses)")
    observacao = fields.Text("Observação")
    publicado_em = fields.Datetime("Publicada em", readonly=True)
    publicado_por = fields.Many2one("core.user", "Publicada por", readonly=True)
    encerrado_em = fields.Datetime("Encerrada em", readonly=True)
    preco_ids = fields.One2many("pln.preco", "versao_id", "Preços", editable=True)
    limite_ids = fields.One2many("pln.limite", "versao_id", "Limites", editable=True)
    item_ids = fields.One2many("pln.item", "versao_id", "Módulos e add-ons", editable=True)
    gateway_ids = fields.One2many("pln.gateway", "versao_id", "Gateways", editable=True)

    @computed("plano_id", "numero")
    def _compute_display_name(self):
        ids = list({v.plano_id for v in self if v.plano_id})
        nomes = dict(self.env.conn.execute("SELECT id, nome FROM pln_plano WHERE id = ANY(%s)", (ids,)).fetchall()) \
            if ids else {}
        for v in self:
            v.display_name = f"{nomes.get(v.plano_id) or 'Plano'} · Versão {v.numero or '?'}"

    def create_batch(self, rows):
        rs = super().create_batch(rows)
        self._resumo({r.plano_id for r in rs})
        return rs

    def write(self, vals):
        res = super().write(vals)
        self._resumo({r.plano_id for r in self})
        return res

    def _resumo(self, plano_ids) -> None:
        """A vitrine (visível no site, ordem) e o fim da vigência mudam o resumo do plano na lista."""
        from .servico import atualizar_resumo

        for pid in plano_ids:
            if pid:
                atualizar_resumo(self.env, pid)


class Preco(_Empresa):
    _name = "pln.preco"
    _description = "Preço da versão do plano"
    _order = "periodicidade"
    _rec_name = "periodicidade"
    _embedded = True
    _vals_hooks = [_linha_da_versao]

    versao_id = fields.Many2one("pln.versao", "Versão", required=True)
    periodicidade = fields.Selection(PERIODICIDADES, "Periodicidade", required=True, default="mensal")
    valor_centavos = fields.Integer("Valor (centavos)", required=True,
                                    help="R$ 99,90 = 9990. 0 = grátis. O anual é preço próprio, não desconto.")
    moeda = fields.Selection(MOEDAS, "Moeda", default="BRL")


class Limite(_Empresa):
    _name = "pln.limite"
    _description = "Limite da versão do plano"
    _order = "ordem, chave"
    _rec_name = "chave"
    _embedded = True
    _vals_hooks = [_linha_da_versao, _chave_do_limite]

    versao_id = fields.Many2one("pln.versao", "Versão", required=True)
    chave = fields.Char("Chave", required=True, help="usuarios, empresas, pdvs, notas_mes, armazenamento_gb...")
    tipo = fields.Selection(TIPOS_LIMITE, "Tipo", default="quantidade")
    valor = fields.Integer("Valor", help="Sim ou não: 1 = sim, 0 = não.")
    ilimitado = fields.Boolean("Ilimitado", default=False)
    rotulo_site = fields.Char("Rótulo no site", help="Ex.: 3 usuários.")
    ordem = fields.Integer("Ordem", default=10)


class Item(_Empresa):
    _name = "pln.item"
    _description = "Módulo ou add-on da versão do plano"
    _order = "ordem, modulo"
    _rec_name = "modulo"
    _embedded = True
    _vals_hooks = [_linha_da_versao, _item_valido]

    versao_id = fields.Many2one("pln.versao", "Versão", required=True)
    tipo = fields.Selection(TIPOS_ITEM, "Tipo", default="modulo")
    modulo = fields.Char("Módulo", required=True, help="Código do módulo no manifesto (ex.: mooduo_financeiro).")
    rotulo = fields.Char("Rótulo", help="Como aparece no site. Vazio: o nome do módulo.")
    incluido = fields.Boolean("Incluído", default=True)
    valor_addon_centavos = fields.Integer("Valor do add-on (centavos)")
    periodicidade_addon = fields.Selection(PERIODICIDADES, "Periodicidade do add-on")
    ramo = fields.Selection(segmentos.OPCOES, "Ramo", help="Vazio: vale para todos os ramos.")
    ordem = fields.Integer("Ordem", default=10)


class Gateway(_Empresa):
    _name = "pln.gateway"
    _description = "Id da versão do plano num gateway"
    _order = "gateway, periodicidade"
    _rec_name = "gateway"
    _embedded = True
    _vals_hooks = [_gateway_da_versao]

    versao_id = fields.Many2one("pln.versao", "Versão", required=True)
    gateway = fields.Selection(GATEWAYS, "Gateway", required=True)
    periodicidade = fields.Selection(PERIODICIDADES, "Periodicidade", help="Stripe: um id por preço (mensal, anual).")
    id_externo = fields.Char("Id no gateway", required=True)


import sys  # noqa: E402

if "mooduo.web.planos_web" not in sys.modules:
    from mooduo.web import planos_web as _planos_web  # noqa: E402,F401
