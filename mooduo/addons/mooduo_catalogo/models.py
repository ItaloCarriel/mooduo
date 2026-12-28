"""Cadastro de Produto: tabelas de apoio, grades e os campos novos do ``core.produto``.

* Tabelas de apoio (NCM, CEST, grupo de tributação, fabricante, marca, linha,
  sublinha): cadastros compartilháveis entre empresas, com eventos na outbox.
* Grades do produto: modelos de linha (``_embedded``) gravados junto com o
  produto e enviados dentro do evento ``core.produto.alterado``.
* ``core.produto`` ganha os campos da especificação (``campos.CAMPOS``) e um
  gancho que mantém margens, preços, promoção e datas de auditoria coerentes.
"""

from __future__ import annotations

import copy
import datetime as dt
import uuid
from decimal import Decimal

from mooduo import clock
from mooduo.orm import Model, computed, fields, registry
from mooduo.orm.domain import Filter, Raw

from . import tabelas as T
from .campos import CAMPOS, CUSTO_DEPENDS, GRUPO_COPIA, PRICE_FIELDS, REDUCAO_BASE, calc_custo
from .cst_csosn import alinhar_cst_csosn, familia_compativel, mensagem_incompativel, wrap_company_write
from .generico import aplicar_genericos, default_fabricante, default_linha, default_marca, default_sublinha


# --------------------------------------------------------------------------- tabelas de apoio
class _Cadastro(Model):
    """Base das tabelas de apoio: compartilháveis, sincronizadas, arquiváveis."""

    _company_shareable = True
    _sync_columns = True
    _sync_publish = True
    _order = "nome"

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


def fmt_ncm(c: str | None) -> str:
    c = c or ""
    return f"{c[:4]}.{c[4:6]}.{c[6:]}" if len(c) == 8 else c


def fmt_cest(c: str | None) -> str:
    c = c or ""
    return f"{c[:2]}.{c[2:5]}.{c[5:]}" if len(c) == 7 else c


class Ncm(_Cadastro):
    _name = "fiscal.ncm"
    _description = "NCM"
    _order = "codigo"
    _rec_name = "codigo"

    codigo = fields.Char("Código NCM", required=True, help="8 números, sem pontos. Ex.: 09012100.")
    descricao = fields.Char("Descrição", required=True)
    ibpt_aliquota_nacional = fields.Numeric("IBPT nacional (%)", digits=(9, 4),
                                            help="Sugerido nos produtos novos com este NCM.")
    ibpt_aliquota_importada = fields.Numeric("IBPT importado (%)", digits=(9, 4))
    cest_ids = fields.Many2many("fiscal.cest", "fiscal_cest_ncm", "CESTs deste NCM", column1="ncm_id", column2="cest_id",
                                help="Um NCM pode ter vários CESTs, e um CEST vale para vários NCMs.")
    tributacao_ids = fields.One2many("fiscal.tributacao", "ncm_id", "Tributação por estado", editable=True)
    # reforma tributária: CBS é federal; IBS é estadual e municipal (as alíquotas de cada ente entram aqui)
    ibs_cbs_cst = fields.Selection(T.CST_IBS_CBS, "CST do IBS/CBS")
    ibs_cbs_classe_tributaria = fields.Char("Classificação tributária (cClassTrib)", help="6 números.")
    cbs_percentual = fields.Numeric("CBS – alíquota (%)", digits=(9, 4))
    cbs_reducao_percentual = fields.Numeric("CBS – redução (%)", digits=(9, 4))
    ibs_reducao_percentual = fields.Numeric("IBS – redução (%)", digits=(9, 4),
                                            help="Redução do IBS para este produto. A alíquota é do cadastro do estado e do município.")
    ibs_observacao = fields.Text("Observação")
    fundamento_federal = fields.Text("Fundamento legal (PIS, COFINS, IPI)", help="Norma, artigo/anexo/item e vigência de onde saíram os tributos federais.")
    fonte_federal = fields.Char("Fonte do fundamento (endereço)")

    @computed("codigo", "descricao")
    def _compute_display_name(self):
        for r in self:
            r.display_name = f"{fmt_ncm(r.codigo)} — {r.descricao}"


class Cest(_Cadastro):
    _name = "fiscal.cest"
    _description = "CEST"
    _order = "codigo"
    _rec_name = "codigo"

    codigo = fields.Char("Código CEST", required=True, help="7 números, sem pontos. Ex.: 0302100.")
    descricao = fields.Char("Descrição", required=True)
    segmento = fields.Char("Segmento", help="Ex.: Bebidas, Medicamentos, Combustíveis.")
    ncm_id = fields.Many2one("fiscal.ncm", "NCM principal", check_company=True)
    ncm_ids = fields.Many2many("fiscal.ncm", "fiscal_cest_ncm", "NCMs deste CEST", column1="cest_id", column2="ncm_id",
                               help="Um CEST pode valer para vários NCMs.")
    tributacao_ids = fields.One2many("fiscal.tributacao", "cest_id", "Tributação por estado", editable=True)
    fundamento_federal = fields.Text("Fundamento legal (PIS, COFINS, IPI)")
    fonte_federal = fields.Char("Fonte do fundamento federal (endereço)")
    fundamento_legal = fields.Text("Fundamento legal do CEST", help="Convênio ICMS 142/2018 e anexo/item em que o CEST está.")
    fonte_url = fields.Char("Fonte do CEST (endereço)")

    def unlink(self):
        """Tirar o CEST da lista do NCM arquiva o cadastro (cadastros não são apagados)."""
        return self.archive()

    @computed("codigo", "descricao")
    def _compute_display_name(self):
        for r in self:
            r.display_name = f"{fmt_cest(r.codigo)} — {r.descricao}"


class GrupoTributacao(_Cadastro):
    _name = "fiscal.grupo_tributacao"
    _description = "Grupo de tributação"

    nome = fields.Char("Nome do grupo", required=True)
    padrao = fields.Boolean("Grupo padrão", default=False,
                            help="Usado nos produtos com \"Usar o grupo de tributação padrão\" ligado.")
    uf = fields.Char("UF", help="Estado a que o grupo vale (RO, AC…). Em branco, vale para qualquer estado.")
    regime = fields.Selection(
        [("normal", "Lucro presumido ou real"), ("simples", "Simples Nacional e MEI")], "Regime tributário",
        help="Só aparece para empresas deste regime. Em branco, vale para qualquer regime.")
    apuracao_icms = fields.Selection(
        [("st", "ICMS ST"), ("antecipacao", "Antecipação tributária (AT)")], "Apuração do ICMS na entrada",
        help="Quando a empresa apura mais de um (Configurações › Entrada de NF-e), diz qual vale para os produtos deste grupo.")
    mva_percentual = fields.Numeric("MVA (%)", digits=(9, 4),
                                    help="Margem de valor agregado: base da antecipação (AT) e do ICMS ST apurados na entrada.")
    ibs_cbs_cst = fields.Selection(T.CST_IBS_CBS, "CST do IBS/CBS")
    ibs_cbs_classe_tributaria = fields.Char("Classificação tributária (cClassTrib)", help="6 números.")
    cbs_percentual = fields.Numeric("CBS (%)", digits=(9, 4))
    cbs_reducao_percentual = fields.Numeric("Redução da CBS (%)", digits=(9, 4))
    ibs_uf_reducao_percentual = fields.Numeric("Redução do IBS estadual (%)", digits=(9, 4))
    ibs_municipio_reducao_percentual = fields.Numeric("Redução do IBS municipal (%)", digits=(9, 4))
    observacao = fields.Text("Observação")
    reducoes_uf_ids = fields.One2many("catalogo.grupo_reducao_uf", "grupo_id", "Redução da base por estado", editable=True)
    vinculos_ids = fields.One2many("catalogo.grupo_vinculo", "grupo_id", "NCMs e CESTs do grupo", editable=True)


for _aba, _bloco, _item, _nome, _fld in CAMPOS:
    if _nome in GRUPO_COPIA and _nome not in GrupoTributacao._fields:
        GrupoTributacao._add_field(_nome, copy.deepcopy(_fld))


class Tributacao(Model):
    """Tributação do NCM ou do CEST num estado. O NCM é tributado por padrão; o CEST (ICMS ST) pode ter a dele, com
    PIS/COFINS próprios. O produto recebe a do NCM e, por cima, a do CEST, no estado da empresa."""

    _name = "fiscal.tributacao"
    _description = "Tributação por estado"
    _embedded = True
    _order = "uf"
    _rec_name = "uf"

    ncm_id = fields.Many2one("fiscal.ncm", "NCM")
    cest_id = fields.Many2one("fiscal.cest", "CEST")
    uf = fields.Selection(T.UFS, "UF", required=True, help="Estado da empresa a que esta tributação vale.")
    apuracao_icms = fields.Selection(
        [("st", "ICMS ST"), ("antecipacao", "Antecipação tributária (AT)")], "Apuração do ICMS na entrada",
        help="Quando a compra vem sem ST e a empresa apura (Configurações › Entrada de NF-e).")
    mva_original = fields.Numeric("MVA original (%)", digits=(9, 4))
    mva_4 = fields.Numeric("MVA com alíquota de 4% (%)", digits=(9, 4))
    mva_7 = fields.Numeric("MVA com alíquota de 7% (%)", digits=(9, 4))
    mva_12 = fields.Numeric("MVA com alíquota de 12% (%)", digits=(9, 4))
    fundamento_legal = fields.Text("Fundamento legal", help="Norma, artigo/anexo/item e vigência de onde saiu esta tributação.")
    fonte_url = fields.Char("Fonte (endereço)")

    def _rule_domain(self):
        return Raw("(EXISTS (SELECT 1 FROM fiscal_ncm n WHERE n.id = t.ncm_id AND n.deleted_at IS NULL) "
                   "OR EXISTS (SELECT 1 FROM fiscal_cest c WHERE c.id = t.cest_id AND c.deleted_at IS NULL))", ())


# PIS, COFINS e IPI são federais (lei própria): ficam no NCM e no CEST, sem estado. ICMS, CFOP e MVA são por estado.
FEDERAIS = ("pis_cst_entrada", "cofins_cst_entrada", "pis_percentual_entrada", "cofins_percentual_entrada",
            "ipi_cst_entrada", "ipi_tipo_aliquota_entrada", "ipi_percentual_entrada", "pis_cst_saida", "cofins_cst_saida",
            "pis_percentual_saida", "cofins_percentual_saida", "ipi_cst_saida", "ipi_tipo_aliquota_saida")

for _aba, _bloco, _item, _nome, _fld in CAMPOS:
    if _nome in GRUPO_COPIA and _nome in FEDERAIS:
        for _cls in (Ncm, Cest):
            if _nome not in _cls._fields:
                _cls._add_field(_nome, copy.deepcopy(_fld))
    elif _nome in GRUPO_COPIA and _nome not in Tributacao._fields:
        Tributacao._add_field(_nome, copy.deepcopy(_fld))


def _tributacao_hook(model, vals, rec):
    cur = dict(rec._records[0]) if rec else {}
    m = {**cur, **vals}
    if "uf" in vals:
        vals["uf"] = "".join(ch for ch in str(vals["uf"] or "") if ch.isalpha()).upper()
        m["uf"] = vals["uf"]
    limpar_aliquota_icms(vals)
    limpar_reducao_base(vals)
    if len(m.get("uf") or "") != 2:
        raise ValueError("Informe a UF com 2 letras (ex.: RO).")
    if bool(m.get("ncm_id")) == bool(m.get("cest_id")):
        raise ValueError("A tributação é do NCM ou do CEST, não dos dois.")
    return vals


Tributacao._vals_hooks.append(_tributacao_hook)


class GrupoVinculo(Model):
    """NCM e/ou CEST do grupo. Escolher o CEST traz o NCM a que ele pertence (o cadastro do NCM lista os CESTs dele)."""

    _name = "catalogo.grupo_vinculo"
    _description = "NCM/CEST do grupo de tributação"
    _embedded = True
    _order = "id"
    _rec_name = "cest_id"

    grupo_id = fields.Many2one("fiscal.grupo_tributacao", "Grupo", required=True)
    cest_id = fields.Many2one("fiscal.cest", "CEST", check_company=True)
    ncm_id = fields.Many2one("fiscal.ncm", "NCM", check_company=True,
                             help="Vem do CEST escolhido. Sozinho, vale para todos os produtos com este NCM.")
    mva_original = fields.Numeric("MVA original (%)", digits=(9, 4))
    mva_4 = fields.Numeric("MVA com alíquota de 4% (%)", digits=(9, 4))
    mva_7 = fields.Numeric("MVA com alíquota de 7% (%)", digits=(9, 4))
    mva_12 = fields.Numeric("MVA com alíquota de 12% (%)", digits=(9, 4))

    def _rule_domain(self):
        return Raw("EXISTS (SELECT 1 FROM fiscal_grupo_tributacao g WHERE g.id = t.grupo_id AND g.deleted_at IS NULL)", ())


def _vinculo_hook(model, vals, rec):
    env = model.env
    cur = dict(rec._records[0]) if rec else {}
    m = {**cur, **vals}
    cest_id, ncm_id = m.get("cest_id"), m.get("ncm_id")
    if cest_id:
        cest = env["fiscal.cest"].browse([cest_id])
        ncms = list(cest.ncm_ids) if cest else []
        if ncms:
            trocou = rec is not None and "cest_id" in vals and "ncm_id" not in vals and str(cur.get("cest_id") or "") != str(cest_id)
            if (trocou or not ncm_id) and len(ncms) == 1:
                vals["ncm_id"] = ncm_id = ncms[0]               # CEST de um NCM só: o NCM acompanha
            elif ncm_id and str(ncm_id) not in {str(n) for n in ncms}:
                raise ValueError("Esse CEST pertence a outro NCM. Escolha o CEST e o NCM vem sozinho.")
    if not cest_id and not ncm_id:
        raise ValueError("Escolha o CEST (ou ao menos o NCM) da linha.")
    outro = [(Filter.eq("cest_id", cest_id),)] if cest_id else [(Filter.eq("ncm_id", ncm_id), Filter.is_null("cest_id"))]
    gid = m.get("grupo_id")
    meu_uf = ((env["fiscal.grupo_tributacao"].browse([gid]).uf if gid else "") or "").upper()
    for conds in outro:
        for ln in env["catalogo.grupo_vinculo"].search(Filter.and_(*conds), limit=50):
            if str(ln.grupo_id) != str(gid) and (not rec or ln.id != rec.id):
                g = env["fiscal.grupo_tributacao"].browse([ln.grupo_id])
                if (g.uf or "").upper() != meu_uf:          # o mesmo CEST/NCM pode estar em um grupo por estado
                    continue
                raise ValueError(f"Esse {'CEST' if cest_id else 'NCM'} já está no grupo \"{g.nome}\". "
                                 "Tire de lá antes de vincular a este.")
    return vals


GrupoVinculo._vals_hooks.append(_vinculo_hook)


class GrupoReducaoUf(Model):
    """Redução de ICMS e de ST por estado, no grupo de tributação (vai para o produto junto com o grupo)."""

    _name = "catalogo.grupo_reducao_uf"
    _description = "Redução da base do grupo por UF"
    _embedded = True
    _order = "uf"
    _rec_name = "uf"

    grupo_id = fields.Many2one("fiscal.grupo_tributacao", "Grupo", required=True)
    uf = fields.Selection(T.UFS, "UF", required=True)
    reducao_icms_percentual = fields.Numeric("Redução do ICMS (%)", digits=(9, 4))
    reducao_st_percentual = fields.Numeric("Redução da ST (%)", digits=(9, 4))
    aplica_consumidor = fields.Boolean("Consumidor final", default=False)
    aplica_contribuinte = fields.Boolean("Contribuinte de ICMS", default=False)
    aplica_produtor_rural = fields.Boolean("Produtor rural", default=False)

    def _rule_domain(self):
        return Raw("EXISTS (SELECT 1 FROM fiscal_grupo_tributacao g WHERE g.id = t.grupo_id AND g.deleted_at IS NULL)", ())


class CategoriaProduto(_Cadastro):
    """Categoria do produto, com foto: organiza o catálogo e o cardápio do restaurante."""

    _name = "catalogo.categoria"
    _description = "Categoria de produto"
    _order = "sequencia, nome"
    _rec_name = "nome"

    nome = fields.Char("Nome da categoria", required=True)
    sequencia = fields.Integer("Ordem", default=10, help="Menor número aparece primeiro (no cardápio, por exemplo).")
    imagem = fields.Binary("Foto da categoria")


class Fabricante(_Cadastro):
    _name = "catalogo.fabricante"
    _description = "Fabricante"

    nome = fields.Char("Nome do fabricante", required=True)
    cnpj = fields.Char("CNPJ")


class Marca(_Cadastro):
    _name = "catalogo.marca"
    _description = "Marca"

    nome = fields.Char("Nome da marca", required=True)
    fabricante_id = fields.Many2one("catalogo.fabricante", "Fabricante", check_company=True)


class Linha(_Cadastro):
    _name = "catalogo.linha"
    _description = "Linha de produtos"

    nome = fields.Char("Nome da linha", required=True)


class Sublinha(_Cadastro):
    _name = "catalogo.sublinha"
    _description = "Sublinha de produtos"

    nome = fields.Char("Nome da sublinha", required=True)
    linha_id = fields.Many2one("catalogo.linha", "Linha", required=True, check_company=True)


class TipoProduto(_Cadastro):
    """Tipo do produto com as contas da fatura. A lista deixa de ser fixa.

    Não há conta de estoque provisório (entrada ou saída): só despesa, receita, CMV e estoque.
    """

    _name = "catalogo.tipo_produto"
    _description = "Tipo de produto"
    _order = "codigo, nome"
    _rec_name = "nome"

    codigo = fields.Char("Código", help="Código do SPED, registro 0200 (00, 01…). Opcional no tipo que você criar.")
    nome = fields.Char("Nome", required=True)
    conta_despesa_id = fields.Many2one(
        "fin.conta", "Conta de despesa", check_company=True,
        help="Compra que não entra no estoque. Ex.: material de uso e consumo.")
    conta_receita_id = fields.Many2one(
        "fin.conta", "Conta de receita", check_company=True,
        help="Crédito da fatura de cliente.")
    conta_cmv_id = fields.Many2one(
        "fin.conta", "Conta de CMV", check_company=True,
        help="Custo da mercadoria vendida, na fatura de cliente.")
    conta_estoque_id = fields.Many2one(
        "fin.conta", "Conta de estoque", check_company=True,
        help="Débito da compra e crédito da baixa na venda.")
    conta_devolucao_venda_id = fields.Many2one(
        "fin.conta", "Conta de devolução de venda", check_company=True,
        help="Débito da devolução de venda: dedução da receita bruta, sem estornar a conta de receita.")
    conta_devolucao_compra_id = fields.Many2one(
        "fin.conta", "Conta de devolução de compra", check_company=True,
        help="Crédito da devolução ao fornecedor: o estoque (ou a despesa, no tipo sem estoque).")

    @computed("codigo", "nome")
    def _compute_display_name(self):
        for r in self:
            r.display_name = f"{r.codigo} – {r.nome}" if r.codigo else r.nome

    @computed("nome", "linha_id")
    def _compute_display_name(self):
        for r in self:
            r.display_name = r.nome


def _clean_digits(n: int, label: str, key: str = "codigo"):
    def hook(model, vals, rec):
        if key in vals and vals[key] is not None:
            d = "".join(ch for ch in str(vals[key]) if ch.isdigit())
            if len(d) != n:
                raise ValueError(f"{label} precisa ter {n} números, sem pontos.")
            vals[key] = d
        return vals
    return hook


_CONTAS_TIPO = ("conta_despesa_id", "conta_receita_id", "conta_cmv_id", "conta_estoque_id",
                "conta_devolucao_venda_id", "conta_devolucao_compra_id")


def _tipo_produto_hook(model, vals, rec):
    if "nome" in vals:
        vals["nome"] = str(vals.get("nome") or "").strip()
        if not vals["nome"]:
            raise ValueError("Informe o nome do tipo de produto.")
    if "codigo" in vals:
        bruto = str(vals.get("codigo") or "").strip()
        vals["codigo"] = bruto or None
    if vals.get("shared"):
        empresa = None
    elif "company_id" in vals:
        empresa = vals["company_id"]
    elif rec is not None:
        empresa = rec.company_id
    else:
        empresa = model.env.company_id
    atual = rec._records[0] if rec else {}
    for campo in _CONTAS_TIPO:
        aid = vals[campo] if campo in vals else atual.get(campo)
        if not aid:
            continue
        conta = model.env["fin.conta"].browse([aid])
        if not conta:
            raise ValueError("Conta não encontrada.")
        if conta.company_id is None:
            continue
        if empresa is None:
            raise ValueError("Esta conta é de uma empresa. Tire “vale para todas” deste tipo, ou escolha uma conta compartilhada.")
        if conta.company_id != empresa:
            raise ValueError("A conta é de outra empresa.")
    return vals


TipoProduto._vals_hooks.append(_tipo_produto_hook)
Ncm._vals_hooks.append(_clean_digits(8, "O NCM"))
Cest._vals_hooks.append(_clean_digits(7, "O CEST"))


SIGLAS_ICMS = {"FF", "II", "NN"}


def limpar_aliquota_icms(vals: dict) -> None:
    """Percentual (19; 19,5; 20) ou sigla FF/II/NN; guarda como texto com vírgula."""
    if "icms_aliquota" not in vals:
        return
    v = vals["icms_aliquota"]
    if v is None or str(v).strip() == "":
        vals["icms_aliquota"] = None
        return
    t = str(v).strip().upper().replace("%", "").strip()
    if t in SIGLAS_ICMS:
        vals["icms_aliquota"] = t
        return
    try:
        n = Decimal(t.replace(",", "."))
    except Exception:  # noqa: BLE001
        raise ValueError("Alíquota de ICMS: informe um percentual (19, 19,5, 20…) ou FF, II ou NN.") from None
    if n < 0 or n > 100:
        raise ValueError("Alíquota de ICMS: o percentual vai de 0 a 100.")
    vals["icms_aliquota"] = f"{n.normalize():f}".replace(".", ",")


def limpar_reducao_base(vals: dict) -> None:
    """Redução da base do ICMS (CST 20): percentual maior que 0 e menor que 100. Zero ou vazio = sem redução."""
    k = "icms_reducao_base_percentual"
    if k not in vals:
        return
    v = vals[k]
    if v is None or str(v).strip() == "":
        vals[k] = None
        return
    try:
        n = Decimal(str(v).strip().replace("%", "").replace(",", "."))
    except Exception:  # noqa: BLE001
        raise ValueError("Redução da base do ICMS: informe um percentual (ex.: 41,6667).") from None
    if n == 0:
        vals[k] = None
    elif n < 0 or n >= 100:
        raise ValueError("Redução da base do ICMS: o percentual vai de 0 a menos de 100.")
    else:
        vals[k] = n


def cst_com_reducao(cst, reducao, regime: str):
    """Regime normal: CST 00 com redução da base é o CST 20 (e o 10, com ST, é o 70). Simples e MEI não mudam: o CSOSN
    não tem redução (20 → 102 na tabela de equivalência)."""
    if not cst or regime == "simples" or reducao in (None, ""):
        return cst
    try:
        if Decimal(str(reducao)) <= 0:
            return cst
    except Exception:  # noqa: BLE001
        return cst
    return {"00": "20", "10": "70"}.get(str(cst).strip(), cst)


def _grupo_hook(model, vals, rec):
    limpar_aliquota_icms(vals)
    limpar_reducao_base(vals)
    if vals.get("ibs_cbs_classe_tributaria"):
        d = "".join(ch for ch in str(vals["ibs_cbs_classe_tributaria"]) if ch.isdigit())
        if len(d) != 6:
            raise ValueError("A classificação tributária (cClassTrib) tem 6 números.")
        vals["ibs_cbs_classe_tributaria"] = d
    return vals


GrupoTributacao._vals_hooks.append(_grupo_hook)


_LINHA_REDUCAO = ("uf", "reducao_icms_percentual", "reducao_st_percentual", "aplica_consumidor",
                  "aplica_contribuinte", "aplica_produtor_rural")


def grupo_do_ncm_cest(env, ncm_id, cest_id):
    """O CEST manda mais que o NCM: o grupo que tem o CEST; senão o que tem o NCM (sozinho ou com outro CEST)."""
    V = env["catalogo.grupo_vinculo"]
    G = env["fiscal.grupo_tributacao"]
    uf, regime = contexto_fiscal(env)

    def vale(v):                                     # só o grupo do estado e do regime da empresa
        g = G.browse([v.grupo_id])
        return bool(g) and (g.uf or "").upper() in ("", uf) and (g.regime or "") in ("", regime)

    def primeiro(cond):
        return next((v for v in V.search(cond, limit=50) if vale(v)), None)

    achado = None
    if cest_id:
        achado = primeiro(Filter.eq("cest_id", cest_id))
    if not achado and ncm_id:
        achado = (primeiro(Filter.and_(Filter.eq("ncm_id", ncm_id), Filter.is_null("cest_id")))
                  or primeiro(Filter.eq("ncm_id", ncm_id)))
    return G.browse([achado.grupo_id]) if achado else None


def contexto_fiscal(env, company_id=None) -> tuple[str, str]:
    """(UF, regime do grupo) da empresa ativa: 'simples' vale para Simples Nacional e MEI, 'normal' para o resto.

    Serve para escolher o grupo de tributação (que só distingue simples × normal). Para PIS/COFINS use
    ``regime_pis_cofins``, que separa Lucro Presumido de Lucro Real."""
    cid = company_id or env.company_id
    emp = env["core.company"].browse([cid]) if cid else None
    uf = (getattr(emp, "uf", "") or "").strip().upper()
    reg = getattr(emp, "regime_tributario", "") or ""
    return uf, ("simples" if reg in ("simples", "simples_excesso", "mei") else "normal")


def regime_pis_cofins(env, company_id=None) -> tuple[str, str]:
    """(regime, papel no monofásico) da empresa: regime 'simples', 'presumido', 'real' ou 'normal' (valor antigo)."""
    cid = company_id or env.company_id
    emp = env["core.company"].browse([cid]) if cid else None
    reg = getattr(emp, "regime_tributario", "") or ""
    papel = (getattr(emp, "papel_monofasico", "") or "") if emp else ""
    if reg in ("simples", "simples_excesso", "mei"):
        return "simples", papel
    return (reg if reg in ("presumido", "real") else "normal"), papel


CST_ENTRADA_COM_CREDITO = ("50", "51", "52", "53", "54", "55", "56", "60", "61", "62", "63", "64", "65", "66")
PAPEIS_MONOFASICO = [("revendedor", "Revendedor (atacado ou varejo)"), ("fabricante", "Fabricante"),
                     ("importador", "Importador")]


def ajustar_ao_regime(vals: dict, regime: str, papel: str | None = None) -> dict:
    """PIS/COFINS e CST/CSOSN do ICMS conforme o regime da empresa.

    * CST 06 (alíquota zero) continua 06; CST 01 sem alíquota continua 01 e fica como pendência do cadastro
      (nunca vira 05, que é substituição tributária).
    * Lucro Presumido e Lucro Real: a alíquota do CST 01 sai da tabela com vigência do regime
      (mooduo_financeiro/data/aliquotas_pis_cofins.csv). No Presumido a entrada nunca gera crédito (CST 70).
    * Monofásico (saída 04 ou 02 na regra): o papel da empresa decide. Revendedor: CST 04, alíquota zero.
      Fabricante ou importador: CST 02 com a alíquota da regra (03, por unidade, ainda não é emitido).
    * Simples e MEI: o que era tributado (01) vira 99 sem alíquota, e a entrada não gera crédito (CST 70).
    * O CST/CSOSN do ICMS é convertido pela tabela de equivalência (00 ↔ 102 no Simples; ver cst_csosn.py)."""
    from mooduo.addons.mooduo_financeiro import aliquotas_pis_cofins as aliq

    out = dict(vals)
    for pre in ("pis", "cofins"):
        cst = out.get(f"{pre}_cst_saida")
        if regime in ("presumido", "real", "normal") and papel and cst in ("02", "04"):
            if papel == "revendedor":
                cst = out[f"{pre}_cst_saida"] = "04"
                out[f"{pre}_percentual_saida"] = Decimal("0")
            elif papel in ("fabricante", "importador"):
                out[f"{pre}_cst_saida"] = cst = "02"
        if regime in ("presumido", "real") and cst == "01":
            out[f"{pre}_percentual_saida"] = aliq.aliquota(regime, pre)
        if regime == "real" and (out.get(f"{pre}_cst_entrada") or "") in CST_ENTRADA_COM_CREDITO:
            out[f"{pre}_percentual_entrada"] = aliq.aliquota(regime, pre)
        if regime in ("simples", "presumido"):
            if regime == "simples" and cst == "01":
                out[f"{pre}_cst_saida"], out[f"{pre}_percentual_saida"] = "99", Decimal("0")
            if (out.get(f"{pre}_cst_entrada") or "") in CST_ENTRADA_COM_CREDITO:
                out[f"{pre}_cst_entrada"] = "70"
            if f"{pre}_percentual_entrada" in out:
                out[f"{pre}_percentual_entrada"] = Decimal("0")
    if out.get("icms_cst_csosn"):
        grupo = "simples" if regime == "simples" else "normal"
        novo = alinhar_cst_csosn(out["icms_cst_csosn"], grupo)
        if novo:
            out["icms_cst_csosn"] = novo
        out["icms_cst_csosn"] = cst_com_reducao(out["icms_cst_csosn"], out.get("icms_reducao_base_percentual"), grupo)
        if grupo != "simples" and out["icms_cst_csosn"] not in ("00", "10", "20", "70"):
            for k in REDUCAO_BASE:          # isenção, suspensão, ST retido…: não há base a reduzir
                if k in out:
                    out[k] = None
    return out


def dados_fiscais(env, ncm_id, cest_id, company_id=None) -> tuple[dict, bool]:
    """(valores, achou): tributação do NCM e, por cima, a do CEST.

    PIS, COFINS e IPI (federais) vêm do próprio NCM/CEST; ICMS, CFOP e MVA, da linha do estado da empresa.
    Já ajustada ao regime da empresa. ``achou`` é falso quando nada está cadastrado.
    A redução da base do ICMS acompanha a regra: se a regra do estado não tem redução, o produto fica sem (None)."""
    uf, _grupo = contexto_fiscal(env, company_id)
    regime, papel = regime_pis_cofins(env, company_id)
    out: dict = {}
    achou = False
    achou_icms = False
    for campo, ref, modelo in (("ncm_id", ncm_id, "fiscal.ncm"), ("cest_id", cest_id, "fiscal.cest")):
        if not ref:
            continue
        rec = env[modelo].browse([ref])
        if rec:
            fed = {k: rec._records[0][k] for k in FEDERAIS if rec._records[0].get(k) is not None}
            if fed:
                out.update(fed)
                achou = True
        if uf:
            ln = env["fiscal.tributacao"].search(Filter.and_(Filter.eq(campo, ref), Filter.eq("uf", uf)), limit=1)
            if ln:
                out.update({k: v for k, v in ln._records[0].items() if v is not None and k not in ("id", "ncm_id", "cest_id")})
                achou = achou_icms = True
    if achou_icms:
        for k in REDUCAO_BASE:
            out.setdefault(k, None)
    return (ajustar_ao_regime(out, regime, papel) if out else {}), achou


def tributacao_do_ncm_cest(env, ncm_id, cest_id, company_id=None) -> dict:
    """Valores de tributação que o produto recebe: os do NCM (tributado por padrão) e, por cima, os do CEST."""
    dados, _ = dados_fiscais(env, ncm_id, cest_id, company_id)
    return {k: v for k, v in dados.items() if k in GRUPO_COPIA}


def reaplicar_em_produtos(env, ncm_ids=(), cest_ids=()) -> int:
    """Mudou a tributação de um NCM ou CEST: os produtos que o usam recebem os valores novos (no estado de cada empresa).

    Não mexe em produto com grupo de tributação escolhido nem em quem usa a tributação padrão."""
    if "core.produto" not in env or not (ncm_ids or cest_ids):
        return 0
    P = env["core.produto"]
    conds = []
    if ncm_ids:
        conds.append(Filter.in_("ncm_id", list(ncm_ids)))
    if cest_ids:
        conds.append(Filter.in_("cest_id", list(cest_ids)))
    n = 0
    for p in P.search(Filter.and_(Filter.or_(*conds), Filter.is_null("grupo_tributacao_id")), limit=100000):
        if p.usar_tributacao_padrao or getattr(p, "travar_tributacao", False):
            continue                                   # padrão do grupo, ou travado pelo usuário: não sobrescreve
        dados, achou = dados_fiscais(env, p.ncm_id, p.cest_id, p.company_id)
        vals = {k: v for k, v in dados.items() if k in GRUPO_COPIA}
        if achou and vals:
            p.write(vals)
            n += 1
    return n


def _ao_mudar_tributacao(orig):
    def write(self, vals):
        res = orig(self, vals)
        if set(vals) & (set(FEDERAIS) | {"tributacao_ids"} | set(GRUPO_COPIA) | {"uf", "mva_original", "mva_4", "mva_7", "mva_12"}):
            ncms, cests = set(), set()
            for r in self:
                row = r._records[0]
                if self._name == "fiscal.ncm":
                    ncms.add(row["id"])
                elif self._name == "fiscal.cest":
                    cests.add(row["id"])
                else:
                    ncms.add(row.get("ncm_id"))
                    cests.add(row.get("cest_id"))
            reaplicar_em_produtos(self.env, [i for i in ncms if i], [i for i in cests if i])
        return res
    return write


# PIS e COFINS têm o mesmo CST; o da saída sugere o da entrada (50 com crédito, 70 sem, 98/99 outras)
CST_ENTRADA_DA_SAIDA = {"01": "50", "02": "50", "03": "50", "04": "70", "05": "70", "06": "70", "07": "70", "08": "70",
                        "09": "70", "49": "98", "99": "99"}


def _espelhar_cst(model, vals, rec):
    cur = dict(rec._records[0]) if rec else {}
    for lado in ("saida", "entrada"):
        p, c = f"pis_cst_{lado}", f"cofins_cst_{lado}"
        if vals.get(p) and not vals.get(c) and (c in vals or not cur.get(c)):
            vals[c] = vals[p]
        elif vals.get(c) and not vals.get(p) and (p in vals or not cur.get(p)):
            vals[p] = vals[c]
    if vals.get("pis_cst_saida") and not cur.get("pis_cst_entrada") and "pis_cst_entrada" not in vals:
        entrada = CST_ENTRADA_DA_SAIDA.get(vals["pis_cst_saida"])
        if entrada:
            vals["pis_cst_entrada"] = vals["cofins_cst_entrada"] = entrada
    return vals


PERCENTUAIS = ("cbs_percentual", "cbs_reducao_percentual", "ibs_reducao_percentual", "ibpt_aliquota_nacional", "ibpt_aliquota_importada", "pis_percentual_entrada", "cofins_percentual_entrada",
               "ipi_percentual_entrada", "pis_percentual_saida", "cofins_percentual_saida", "icms_aliquota_credito",
               "icms_fecoep_percentual", "icms_st_mva_percentual", "icms_st_aliquota", "mva_original", "mva_4", "mva_7", "mva_12")


def _zero_vira_vazio(model, vals, rec):
    """Percentual zero (0 ou 0,00) não se guarda: fica em branco. Em branco já vale como zero nas contas."""
    for k in PERCENTUAIS:
        v = vals.get(k)
        if v is not None and v != "":
            try:
                if Decimal(str(v).replace(",", ".")) == 0:
                    vals[k] = None
            except Exception:  # noqa: BLE001 — texto inválido: quem converte reclama
                pass
    return vals


def _classe_tributaria(model, vals, rec):
    if vals.get("ibs_cbs_classe_tributaria"):
        d = "".join(ch for ch in str(vals["ibs_cbs_classe_tributaria"]) if ch.isdigit())
        if len(d) != 6:
            raise ValueError("A classificação tributária (cClassTrib) tem 6 números.")
        vals["ibs_cbs_classe_tributaria"] = d
    return vals


def _cest_ncm_principal(model, vals, rec):
    """O NCM informado no CEST entra também na lista de NCMs dele."""
    if vals.get("ncm_id") and "ncm_ids" not in vals:
        atuais = list(rec.ncm_ids) if rec else []
        if vals["ncm_id"] not in atuais:
            vals["ncm_ids"] = atuais + [vals["ncm_id"]]
    return vals


Cest._vals_hooks.append(_cest_ncm_principal)
Ncm._vals_hooks.append(_classe_tributaria)
Ncm._vals_hooks.append(_zero_vira_vazio)
Cest._vals_hooks.append(_zero_vira_vazio)
Tributacao._vals_hooks.append(_zero_vira_vazio)

Ncm._vals_hooks.append(_espelhar_cst)
Cest._vals_hooks.append(_espelhar_cst)
Ncm.write = _ao_mudar_tributacao(Ncm.write)
Cest.write = _ao_mudar_tributacao(Cest.write)
Tributacao.write = _ao_mudar_tributacao(Tributacao.write)


def valores_do_grupo(env, grupo_id, produto=None) -> dict:
    """Tributação que o grupo leva para o produto (só o que o grupo preencheu) e as linhas de redução por UF."""
    g = env["fiscal.grupo_tributacao"].browse([grupo_id])
    if not g:
        return {}
    row = g._records[0]
    out = {k: row[k] for k in GRUPO_COPIA if row.get(k) is not None}
    for k in REDUCAO_BASE:                           # a redução é do grupo: grupo sem redução tira a do produto
        out.setdefault(k, None)
    linhas = list(env["catalogo.grupo_reducao_uf"].search(Filter.eq("grupo_id", grupo_id), order="uf"))
    if linhas:
        cmds = []
        if produto:
            cmds += [("delete", ln.id) for ln in env["catalogo.produto_reducao_uf"].search(Filter.eq("produto_id", produto.id))]
        cmds += [{k: ln._records[0][k] for k in _LINHA_REDUCAO} for ln in linhas]
        out["reducoes_uf_ids"] = cmds
    return out


def _grupo_write(self, vals):
    # (definida antes da troca abaixo: _grupo_write_orig é o write original)
    res = _grupo_write_orig(self, vals)
    tocou = set(vals) & (set(GRUPO_COPIA) | {"reducoes_uf_ids"})
    if tocou and "core.produto" in self.env:
        P = self.env["core.produto"]
        for g in self:
            for p in P.search(Filter.eq("grupo_tributacao_id", g.id), limit=100000):
                if getattr(p, "travar_tributacao", False):
                    continue                           # produto travado: a mudança do grupo não o sobrescreve
                novos = valores_do_grupo(self.env, g.id, p)
                if novos:
                    p.write(novos)
    return res


_grupo_write_orig = GrupoTributacao.write
GrupoTributacao.write = _grupo_write


# --------------------------------------------------------------------------- grades do produto
class _Linha(Model):
    """Linha de grade do produto. Visível só quando o produto é visível (RLS + regra)."""

    _embedded = True
    _order = "id"

    produto_id = fields.Many2one("core.produto", "Produto", required=True)

    def _rule_domain(self):
        return Raw("EXISTS (SELECT 1 FROM core_produto p WHERE p.id = t.produto_id AND p.deleted_at IS NULL)", ())


class ReducaoUf(_Linha):
    _name = "catalogo.produto_reducao_uf"
    _description = "Redução de ICMS por UF"
    _rec_name = "uf"

    uf = fields.Selection(T.UFS, "UF", required=True)
    reducao_icms_percentual = fields.Numeric("Redução do ICMS (%)", digits=(9, 4))
    reducao_st_percentual = fields.Numeric("Redução da ST (%)", digits=(9, 4))
    aplica_consumidor = fields.Boolean("Consumidor", default=False)
    aplica_contribuinte = fields.Boolean("Contribuinte", default=False)
    aplica_produtor_rural = fields.Boolean("Produtor rural", default=False)


class OrigemCombustivel(_Linha):
    _name = "catalogo.produto_origem_combustivel"
    _description = "Origem do combustível"
    _rec_name = "uf"

    indicador_importacao = fields.Selection(T.INDICADOR_IMPORTACAO, "Indicador", required=True)
    uf = fields.Selection(T.UFS, "UF de origem", required=True)
    percentual_originario_uf = fields.Numeric("Percentual (%)", digits=(9, 4), required=True)


class EspeciePagamento(_Linha):
    _name = "catalogo.produto_especie_pagamento"
    _description = "Espécie de pagamento aceita"
    _rec_name = "especie"

    especie = fields.Selection(T.ESPECIES_PAGAMENTO, "Forma de pagamento", required=True)


class Semelhante(_Linha):
    _name = "catalogo.produto_semelhante"
    _description = "Produto semelhante"
    _rec_name = "descricao"

    codigo_barras = fields.Char("Código de barras", required=True)
    descricao = fields.Char("Descrição")
    quantidade = fields.Numeric("Quantidade", digits=(14, 3), default=Decimal("1"))
    valor_unitario = fields.Monetary("Valor unitário")
    principal = fields.Boolean("Principal", default=False)


class PrecoFilial(_Linha):
    _name = "catalogo.produto_preco_filial"
    _description = "Replicação de preço por filial"
    _rec_name = "filial_id"

    filial_id = fields.Many2one("core.company", "Filial", required=True)
    varejo_percentual = fields.Numeric("Varejo (%)", digits=(9, 4))
    varejo_valor = fields.Monetary("Varejo (R$)")
    atacado_percentual = fields.Numeric("Atacado (%)", digits=(9, 4))
    atacado_valor = fields.Monetary("Atacado (R$)")


class ReferenciaFornecedor(_Linha):
    _name = "catalogo.produto_referencia_fornecedor"
    _description = "Referência do fornecedor"
    _rec_name = "referencia"

    fornecedor_id = fields.Many2one("core.parceiro", "Fornecedor", required=True)
    referencia = fields.Char("Código no fornecedor", required=True)
    descricao = fields.Char("Descrição no fornecedor")
    unidade_compra = fields.Char("Unidade de compra")
    fator_conversao = fields.Numeric("Fator de conversão", digits=(14, 4), default=Decimal("1"),
                                     help="Quantas unidades de venda vêm em 1 unidade de compra.")


def _digits_hook(model, vals, rec):
    if vals.get("codigo_barras"):
        vals["codigo_barras"] = "".join(ch for ch in str(vals["codigo_barras"]) if ch.isdigit()) or None
        if not vals["codigo_barras"]:
            raise ValueError("Semelhantes: o código de barras tem só números.")
    return vals


Semelhante._vals_hooks.append(_digits_hook)


# --------------------------------------------------------------------------- core.produto
Produto = registry.get("core.produto")
if "ncm" in Produto._fields:  # o NCM em texto virou a busca ncm_id (migração 0001)
    Produto._remove_field("ncm")

for _aba, _bloco, _item, _nome, _fld in CAMPOS:
    if _fld is not None and _nome not in Produto._fields:
        Produto._add_field(_nome, _fld)

# Trava contra a reaplicação em massa (mudança da tributação do NCM/CEST/UF ou do grupo): migração 0025.
Produto._add_field("travar_tributacao", fields.Boolean(
    "Travar tributação", default=False,
    help="Ligado, mudar a tributação do NCM, do CEST, do estado ou do grupo não altera este produto. "
         "Editar o próprio produto continua valendo."))


def _disponivel_do_produto(rec):
    """Quantidade disponível = soma dos movimentos de estoque (entrada, saída, estorno), a mesma conta da tela de estoque.

    Sem o livro de estoque (instalação sem Entrada/Estoque, ex.: perfil ``mooduo_interno``), é zero."""
    if "estoque.movimento" not in rec.env:
        return Decimal("0")
    from ..mooduo_estoque.servico import saldo

    return saldo(rec.env, rec.id)


# O campo deixa de ser um número digitado/importado: é o saldo real dos movimentos (antes ficava zerado).
if "estoque_atual" in Produto._fields:
    Produto._remove_field("estoque_atual")
Produto._add_field("estoque_atual", fields.Numeric("Quantidade disponível", digits=(14, 3), readonly=True,
                                                compute=_disponivel_do_produto))


# Comprado e vendido: só para mostrar no cadastro do produto. Sem coluna e sem cálculo na leitura (senão cada busca de
# produto faria duas somas por linha): a tela do produto os preenche (``web/records.py::estoque_do_produto``) com
# ``mooduo_estoque.servico.comprado`` e ``vendido``.
Produto._add_field("qtd_comprada", fields.Numeric("Comprado", digits=(14, 3), readonly=True, store=False))
Produto._add_field("qtd_vendida", fields.Numeric("Vendido", digits=(14, 3), readonly=True, store=False))


def _tipo_padrao(env):
    if "catalogo.tipo_produto" not in env:
        return None
    achou = env["catalogo.tipo_produto"].search(Filter.and_(
        Filter.eq("codigo", "00"), Filter.is_null("company_id")), limit=1)
    return achou.id if achou else None


if "tipo_produto" in Produto._fields:
    Produto._fields["tipo_produto"].default = _tipo_padrao

for _campo, _default in (
    ("fabricante_id", default_fabricante),
    ("marca_id", default_marca),
    ("linha_id", default_linha),
    ("sublinha_id", default_sublinha),
):
    if _campo in Produto._fields:
        Produto._fields[_campo].default = _default


def promocao_vigente(row: dict, hoje: dt.date | None = None) -> bool:
    if not row.get("em_promocao") or not row.get("preco_promocao"):
        return False
    hoje = hoje or clock.hoje()
    ini, fim = row.get("promocao_inicio"), row.get("promocao_fim")
    return (ini is None or ini <= hoje) and (fim is None or hoje <= fim)


def preco_venda_atual(row: dict, hoje: dt.date | None = None) -> Decimal:
    if promocao_vigente(row, hoje):
        return Decimal(str(row["preco_promocao"]))
    return Decimal(str(row.get("preco_base") or 0))


Produto._add_field("imagem", fields.Binary("Imagem"))
Produto._add_field("promocao_vigente", fields.Boolean(
    "Promoção valendo hoje", compute=lambda rec: promocao_vigente(rec._records[0]),
    depends=("em_promocao", "preco_promocao", "promocao_inicio", "promocao_fim")))
Produto._add_field("preco_venda_atual", fields.Monetary(
    "Preço de venda hoje", compute=lambda rec: preco_venda_atual(rec._records[0]),
    depends=("preco_base", "em_promocao", "preco_promocao", "promocao_inicio", "promocao_fim")))


def _dec(v) -> Decimal | None:
    if v in (None, ""):
        return None
    try:
        return Decimal(str(v).replace(",", "."))
    except Exception:  # noqa: BLE001
        raise ValueError(f"Valor inválido: {v}") from None


Q2 = Decimal("0.01")
Q4 = Decimal("0.0001")


def _eh_linha_generica(env, linha_id) -> bool:
    """A linha "genérica" é o padrão de produto novo: escolher uma sublinha de outra linha troca por ela."""
    from .generico import id_generico

    try:
        return str(id_generico(env, "catalogo.linha")) == str(linha_id)
    except Exception:  # noqa: BLE001 — sem os genéricos, nada a trocar
        return False


def _conferir_numeros_do_produto(vals: dict, m: dict) -> None:
    """Estoque mínimo e máximo não são negativos e os descontos ficam entre 0 e 100%.
    (O tamanho do GTIN não é conferido aqui: cadastros e testes antigos usam códigos internos curtos.)"""
    for campo, rotulo in (("estoque_minimo", "O estoque mínimo"), ("estoque_maximo", "O estoque máximo")):
        v = vals.get(campo)
        if v is not None and Decimal(str(v)) < 0:
            raise ValueError(f"{rotulo} não pode ser negativo.")
    for campo, rotulo in (("desconto_maximo_percentual", "O desconto máximo"),
                          ("desconto_avista_percentual", "O desconto à vista")):
        v = vals.get(campo)
        if v is not None and not (0 <= Decimal(str(v)) <= 100):
            raise ValueError(f"{rotulo} fica entre 0 e 100%.")


def _conferir_gtin(vals: dict, cur: dict, m: dict) -> None:
    """Código de barras (GTIN) com 8, 12, 13 ou 14 números e o dígito verificador certo. Vazio vale. Só confere o que foi
    digitado agora e mudou (cadastro antigo não trava) e não confere o produto marcado como "Não valida GTIN"."""
    from mooduo.addons.mooduo_core.documentos import gtin_valido, so_digitos

    if "gtin" not in vals:
        return
    bruto = vals["gtin"].strip() if isinstance(vals["gtin"], str) else vals["gtin"]
    if m.get("nao_valida_gtin"):
        vals["gtin"] = bruto or None
        return
    vals["gtin"] = so_digitos(bruto) or None
    novo = vals["gtin"]
    if not novo or novo == (so_digitos(cur.get("gtin")) or None):
        return
    if not gtin_valido(novo):
        raise ValueError("Código de barras inválido: use 8, 12, 13 ou 14 números com o dígito de controle certo "
                         "(EAN/GTIN). Se o produto não tem código de barras oficial, deixe em branco ou marque "
                         "\"Não valida GTIN\".")


def produto_vals_hook(model, vals: dict, rec) -> dict:
    """Regras do Cadastro de Produto aplicadas antes de gravar (criação e alteração).

    * inativo ↔ ativo, com a data em que ficou inativo;
    * "usar tributação padrão" escolhe o grupo marcado como padrão;
    * sublinha precisa ser da linha escolhida (e preenche a linha se faltar);
    * preço ↔ margem: margem mudou sozinha → preço = custo × (1 + margem/100);
      preço ou custo mudou → margem = (preço ÷ custo − 1) × 100;
    * percentual de atacado → preço de atacado = varejo × (1 − %/100);
    * promoção: percentual ↔ valor, datas coerentes;
    * datas de auditoria: última alteração de preço, empresa que cadastrou.
    """
    env = model.env
    limpar_aliquota_icms(vals)
    limpar_reducao_base(vals)
    cur = dict(rec._records[0]) if rec else {}
    for k in list(vals):
        f = Produto._fields.get(k)
        if isinstance(f, fields.Numeric) and isinstance(vals[k], str):
            vals[k] = f.convert(vals[k].replace(",", ".")) if vals[k].strip() else None
    m = {**cur, **vals}
    now = clock.now()
    _conferir_numeros_do_produto(vals, m)
    _conferir_gtin(vals, cur, m)

    if not rec:
        aplicar_genericos(env, vals)
        m = {**cur, **vals}


    # situação
    if "inativo" in vals and vals["inativo"] is not None:
        vals["ativo"] = not vals["inativo"]
    elif "ativo" in vals and vals["ativo"] is not None:
        vals["inativo"] = not vals["ativo"]
    if "inativo" in vals:
        if vals["inativo"] and not cur.get("inativo"):
            vals["inativo_desde"] = now
        elif not vals["inativo"] and cur.get("inativo"):
            vals["inativo_desde"] = None

    # grupo de tributação padrão
    if m.get("usar_tributacao_padrao") and ("usar_tributacao_padrao" in vals or "grupo_tributacao_id" in vals or not rec):
        g = env["fiscal.grupo_tributacao"].search(Filter.eq("padrao", True), order="company_id, nome", limit=1)
        if not g:
            raise ValueError("Nenhum grupo de tributação está marcado como padrão. Marque um em "
                             "Catálogo › Tabelas › Grupos de tributação.")
        vals["grupo_tributacao_id"] = g.id

    # NCM/CEST escolhidos apontam para um grupo; o grupo escolhido preenche a tributação do produto
    mudou = any(k in vals and str(vals[k] or "") != str(cur.get(k) or "") for k in ("ncm_id", "cest_id"))
    grupo_explicito = "grupo_tributacao_id" in vals and str(vals["grupo_tributacao_id"] or "") != str(cur.get("grupo_tributacao_id") or "")
    if mudou and not grupo_explicito and not m.get("usar_tributacao_padrao"):
        trib = tributacao_do_ncm_cest(env, m.get("ncm_id"), m.get("cest_id"), m.get("company_id") or env.company_id)
        if trib:                                       # a tributação do NCM/CEST do estado da empresa
            vals.update(trib)
            if cur.get("grupo_tributacao_id"):
                vals["grupo_tributacao_id"] = None
        else:                                          # sem ela: o grupo de tributação ligado ao NCM/CEST, se houver
            g = grupo_do_ncm_cest(env, m.get("ncm_id"), m.get("cest_id"))
            if g:
                vals["grupo_tributacao_id"] = g.id
    novo = vals.get("grupo_tributacao_id")
    if novo and str(novo) != str(cur.get("grupo_tributacao_id") or ""):
        vals.update(valores_do_grupo(env, novo if not isinstance(novo, str) else uuid.UUID(novo), rec if rec else None))

    # CST/CSOSN conforme o regime da empresa do produto (00 ↔ 102, e o restante da tabela).
    cid = m.get("company_id") or env.company_id
    codigo = vals["icms_cst_csosn"] if "icms_cst_csosn" in vals else m.get("icms_cst_csosn")
    if codigo and ("icms_cst_csosn" in vals or "company_id" in vals or mudou or not rec
                   or "icms_reducao_base_percentual" in vals):
        _, regime = contexto_fiscal(env, cid)
        novo = alinhar_cst_csosn(codigo, regime)
        if novo is None and not familia_compativel(codigo, regime):
            raise ValueError(mensagem_incompativel(codigo, regime, m.get("nome")))
        if novo and novo != str(codigo).strip():
            vals["icms_cst_csosn"] = novo
        reducao = vals["icms_reducao_base_percentual"] if "icms_reducao_base_percentual" in vals \
            else cur.get("icms_reducao_base_percentual")
        com_reducao = cst_com_reducao(vals.get("icms_cst_csosn", codigo), reducao, regime)
        if com_reducao != str(vals.get("icms_cst_csosn", codigo)).strip():
            vals["icms_cst_csosn"] = com_reducao          # normal: 00 com redução da base é o CST 20

    # linha × sublinha
    if m.get("sublinha_id") and ("sublinha_id" in vals or "linha_id" in vals):
        sub = env["catalogo.sublinha"].browse([m["sublinha_id"]])
        if not sub:
            raise ValueError("Sublinha: escolha uma opção da lista.")
        if not m.get("linha_id") or (sub.linha_id != m["linha_id"] and _eh_linha_generica(env, m["linha_id"])):
            vals["linha_id"] = sub.linha_id          # linha vazia ou a genérica (padrão do cadastro): vem da sublinha
        elif sub.linha_id != m["linha_id"]:
            raise ValueError("A sublinha escolhida não pertence à linha do produto. Troque a linha ou a sublinha.")

    # sugestão de IBPT pelo NCM
    if vals.get("ncm_id") and m.get("ibpt_aliquota_nacional") is None:
        n = env["fiscal.ncm"].browse([vals["ncm_id"]])
        if n and n.ibpt_aliquota_nacional is not None:
            vals.setdefault("ibpt_aliquota_nacional", n.ibpt_aliquota_nacional)
            if m.get("ibpt_aliquota_importada") is None and n.ibpt_aliquota_importada is not None:
                vals.setdefault("ibpt_aliquota_importada", n.ibpt_aliquota_importada)

    # preços e margens
    cost_changed = any(k in vals for k in CUSTO_DEPENDS)

    def price_margin(preco_k, margem_k, tipo):
        mm = {**cur, **vals}
        custo = calc_custo(mm, tipo)
        if not custo:
            return
        if margem_k in vals and preco_k not in vals and vals[margem_k] is not None:
            vals[preco_k] = (custo * (1 + _dec(vals[margem_k]) / 100)).quantize(Q2)
        elif (preco_k in vals or cost_changed) and mm.get(preco_k):
            vals[margem_k] = ((_dec(mm[preco_k]) / custo - 1) * 100).quantize(Q2)

    price_margin("preco_base", "margem_varejo", "varejo")
    mm = {**cur, **vals}
    pct = _dec(mm.get("percentual_atacado"))
    if pct and "preco_atacado" not in vals and ("percentual_atacado" in vals or "preco_base" in vals):
        vals["preco_atacado"] = (_dec(mm.get("preco_base") or 0) * (1 - pct / 100)).quantize(Q2)
    price_margin("preco_atacado", "margem_atacado", "atacado")
    price_margin("preco_revendedor", "margem_revenda", "varejo")

    # promoção
    mm = {**cur, **vals}
    varejo = _dec(mm.get("preco_base")) or Decimal(0)
    if "percentual_promocao" in vals and "preco_promocao" not in vals and vals["percentual_promocao"] is not None:
        vals["preco_promocao"] = (varejo * (1 - _dec(vals["percentual_promocao"]) / 100)).quantize(Q2)
    elif ("preco_promocao" in vals or "preco_base" in vals) and mm.get("preco_promocao") and varejo:
        vals["percentual_promocao"] = ((1 - _dec(mm["preco_promocao"]) / varejo) * 100).quantize(Q2)
    mm = {**cur, **vals}
    if mm.get("em_promocao") and not mm.get("preco_promocao"):
        raise ValueError("Informe o preço promocional (ou o desconto da promoção) para ligar a promoção.")
    ini, fim = mm.get("promocao_inicio"), mm.get("promocao_fim")
    if ini and fim and fields.Date().convert(fim) < fields.Date().convert(ini):
        raise ValueError("A promoção termina antes de começar. Confira as datas.")

    # auditoria
    if not rec:
        vals["preco_alterado_em"] = now
        vals.setdefault("empresa_cadastro_id", env.company_id)
        if vals.get("inativo"):
            vals["inativo_desde"] = now
    elif any(k in vals and _dec(vals[k]) != _dec(cur.get(k)) for k in PRICE_FIELDS):
        vals["preco_alterado_em"] = now
    return vals


Produto._vals_hooks.append(produto_vals_hook)


def registrar_estoque(env, quantidades: dict) -> int:
    """Importação de estoque (ex.: inventário ou PDV): grava estoque atual e a data da importação."""
    P = env["core.produto"]
    now = clock.now()
    n = 0
    for pid, qtd in quantidades.items():
        rec = P.browse([pid])
        if rec:
            rec._do_write({"estoque_atual": Decimal(str(qtd)), "estoque_importado_em": now}, "alterado")
            n += 1
    return n


# --------------------------------------------------------------------------- leitura para o PDV
def pdv_record(env, rec, hoje: dt.date | None = None) -> dict:
    """Visão compacta do produto para o caixa (PDV): só o que a venda usa."""
    r = rec._records[0]

    def s(v):
        return None if v is None else str(v)

    ncm = env["fiscal.ncm"].browse([r["ncm_id"]]) if r.get("ncm_id") else None
    cest = env["fiscal.cest"].browse([r["cest_id"]]) if r.get("cest_id") else None
    barras = [r["gtin"]] if r.get("gtin") else []
    for ln in env["catalogo.produto_semelhante"].search(Filter.eq("produto_id", r["id"])):
        if ln.codigo_barras and ln.codigo_barras not in barras:
            barras.append(ln.codigo_barras)
    vig = promocao_vigente(r, hoje)
    return {
        "id": str(r["id"]),
        "codigo_interno": r.get("codigo_interno"),
        "codigo": r["sku"],
        "codigo_barras": r.get("gtin"),
        "codigos_barras": barras,
        "nome": r["nome"],
        "unidade": r.get("uom"),
        "ativo": not r.get("inativo"),
        "precos": {
            "varejo": s(r.get("preco_base")), "atacado": s(r.get("preco_atacado")),
            "quantidade_minima_atacado": s(r.get("quantidade_minima_atacado")),
            "prazo": s(r.get("preco_prazo")), "caixa": s(r.get("preco_caixa")),
            "revendedor": s(r.get("preco_revendedor")), "venda_atual": s(preco_venda_atual(r, hoje)),
        },
        "promocao": {
            "vigente": vig, "preco": s(r.get("preco_promocao")), "percentual": s(r.get("percentual_promocao")),
            "inicio": r["promocao_inicio"].isoformat() if r.get("promocao_inicio") else None,
            "fim": r["promocao_fim"].isoformat() if r.get("promocao_fim") else None,
        },
        "estoque": {"atual": s(r.get("estoque_atual")), "valida": not r.get("nao_valida_estoque")},
        "venda": {
            "balanca": bool(r.get("balanca")), "por_peso": bool(r.get("balanca_por_peso")),
            "fracionado": bool(r.get("fracionado")), "permite_desconto": not r.get("nao_permite_desconto"),
            "desconto_maximo": s(r.get("desconto_maximo_percentual")),
            "permite_alterar_descricao": bool(r.get("permite_alterar_descricao")),
        },
        "ncm": ncm.codigo if ncm else None,
        "cest": cest.codigo if cest else None,
        "cfop": r.get("cfop_saida"),
        "tributacao": {
            "origem": r.get("origem_mercadoria"), "cst_csosn": r.get("icms_cst_csosn"),
            "icms_aliquota": s(r.get("icms_aliquota")), "fecoep": s(r.get("icms_fecoep_percentual")),
            "reducoes_uf": [
                {"uf": ln.uf, "reducao_icms": s(ln.reducao_icms_percentual), "reducao_st": s(ln.reducao_st_percentual)}
                for ln in env["catalogo.produto_reducao_uf"].search(Filter.eq("produto_id", r["id"]))],
            "pis": {"cst": r.get("pis_cst_saida"), "aliquota": s(r.get("pis_percentual_saida"))},
            "cofins": {"cst": r.get("cofins_cst_saida"), "aliquota": s(r.get("cofins_percentual_saida"))},
            "ibpt": {"nacional": s(r.get("ibpt_aliquota_nacional")), "importada": s(r.get("ibpt_aliquota_importada"))},
            "ibs_cbs": {"cst": r.get("ibs_cbs_cst"), "classe": r.get("ibs_cbs_classe_tributaria"),
                        "cbs": s(r.get("cbs_percentual")), "reducao_cbs": s(r.get("cbs_reducao_percentual")),
                        "reducao_ibs_uf": s(r.get("ibs_uf_reducao_percentual")),
                        "reducao_ibs_municipio": s(r.get("ibs_municipio_reducao_percentual"))},
            "imposto_seletivo": {"cst": r.get("imposto_seletivo_cst"),
                                 "classe": r.get("imposto_seletivo_classe_tributaria")},
        },
        "versao": r.get("version"),
        "alterado_em": r["local_updated_at"].isoformat() if r.get("local_updated_at") else None,
    }

wrap_company_write()


# --------------------------------------------------------------------------- papel da empresa no monofásico
from mooduo.addons.mooduo_core.models import Company as _Company  # noqa: E402

if "papel_monofasico" not in _Company._fields:
    _Company._add_field("papel_monofasico", fields.Selection(
        PAPEIS_MONOFASICO, "Papel no PIS/COFINS monofásico",
        help="Revendedor: produto monofásico sai com CST 04, sem PIS/COFINS, e precisa da natureza da receita. "
             "Fabricante ou importador: sai com CST 02, com a alíquota da lei. Em branco, a regra do NCM fica como está."))


# Modelos de campanhas fazem parte do Catálogo; sem dependência dos canais.
from . import promocoes_models as _promocoes_models  # noqa: F401,E402
