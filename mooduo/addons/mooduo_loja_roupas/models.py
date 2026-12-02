"""Loja de roupas — modelo (produto-pai), grade de cores e tamanhos e variações.

* ``loja.modelo``: cadastro compartilhável (como as tabelas do catálogo). Guarda a categoria, o NCM e o grupo de
  tributação do catálogo, que cada variação herda no produto dela (o grupo traz CFOP, CST e PIS/COFINS da NFC-e).
* ``loja.grade``: linhas do modelo (``_embedded``) com os tamanhos e as cores permitidos; viajam no evento do modelo.
* ``loja.variacao``: modelo + cor + tamanho, sempre da empresa. Aponta para um ``core.produto`` próprio (SKU e estoque
  mínimo dele). O saldo é a soma de ``estoque.movimento`` do produto, o mesmo livro da entrada e do PDV.
"""

from __future__ import annotations

import re
import unicodedata
from decimal import Decimal

from mooduo.orm import Filter, Model, computed, fields
from mooduo.orm.domain import Raw

TIPOS_GRADE = [("tamanho", "Tamanho"), ("cor", "Cor")]


def _limpo(v) -> str:
    return re.sub(r"\s+", " ", str(v or "")).strip()


def codigo_sku(texto) -> str:
    """Parte de SKU: maiúsculas, sem acento e só letras e números (``Azul-marinho`` → ``AZULMARINHO``)."""
    s = unicodedata.normalize("NFKD", str(texto or "")).encode("ascii", "ignore").decode()
    return re.sub(r"[^A-Z0-9]", "", s.upper())


class _Sincronizado(Model):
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
    deleted_at = fields.Datetime(readonly=True)


# --------------------------------------------------------------------------- modelo
def _modelo_hook(model, vals: dict, rec) -> dict:
    if "nome" in vals or not rec:
        vals["nome"] = _limpo(vals.get("nome"))
        if not vals["nome"]:
            raise ValueError("Preencha o nome do modelo.")
    if "referencia" in vals or not rec:
        ref = codigo_sku(vals.get("referencia"))
        if not ref:
            raise ValueError("Preencha a referência do modelo (letras e números): ela abre o SKU de cada variação.")
        vals["referencia"] = ref
    for k in ("preco_base", "estoque_minimo"):
        if k in vals and vals[k] not in (None, "") and Decimal(str(vals[k]).replace(",", ".")) < 0:
            raise ValueError("Preço e estoque mínimo não podem ser negativos.")
    if "grade_ids" in vals:
        _grade_sem_repeticao(rec, vals["grade_ids"])
    return vals


def _grade_sem_repeticao(rec, cmds) -> None:
    """Barra tamanho ou cor repetido na grade antes de gravar, com mensagem dizendo qual valor se repete.

    Monta a grade como ficará (linhas atuais + comandos do formulário) e compara pelo código do SKU, a mesma chave
    usada para casar a variação com a grade: ``P`` e ``p`` ou ``Azul-marinho`` e ``Azul marinho`` são o mesmo valor.
    Sem isso o banco recusava pelo índice ``loja_grade_valor`` e o usuário só via "Esse registro já existe."
    """
    linhas: dict = {}
    if rec:
        for g in rec.env["loja.grade"].search(Filter.eq("modelo_id", rec.id), limit=1000):
            linhas[str(g.id)] = {"tipo": g.tipo, "valor": g.valor}
    novas = 0
    for cmd in cmds or []:
        if isinstance(cmd, dict):
            cmd = ("create", cmd)
        op = cmd[0]
        if op == "create":
            novas += 1
            linhas[f"nova-{novas}"] = dict(cmd[1])
        elif op == "update" and str(cmd[1]) in linhas:
            linhas[str(cmd[1])].update({k: v for k, v in dict(cmd[2]).items() if k in ("tipo", "valor")})
        elif op == "delete":
            linhas.pop(str(cmd[1]), None)
    vistos: dict = {}
    nomes = dict(TIPOS_GRADE)
    for ln in linhas.values():
        chave = (ln.get("tipo"), codigo_sku(ln.get("valor")))
        if not chave[1]:
            continue                                  # linha vazia: o gancho da grade dá a mensagem certa
        if chave in vistos:
            tipo = nomes.get(chave[0], "Valor").lower()
            artigo = "a" if chave[0] == "cor" else "o"
            outro, valor = _limpo(vistos[chave]), _limpo(ln.get("valor"))
            mesmo = outro if valor.upper() == outro.upper() else f"{outro} / {valor}"
            raise ValueError(f"Grade: {artigo} {tipo} {mesmo} aparece mais de uma vez. "
                             "Deixe uma linha só para cada tamanho e cada cor.")
        vistos[chave] = ln.get("valor")


class Modelo(_Sincronizado):
    _name = "loja.modelo"
    _description = "Modelo de roupa"
    _order = "nome"
    _company_shareable = True
    _vals_hooks = [_modelo_hook]

    company_id = fields.Many2one("core.company", "Empresa")
    shared = fields.Boolean("Compartilhado", generated=True)
    nome = fields.Char("Nome do modelo", required=True, help="Ex.: Camiseta básica gola careca.")
    referencia = fields.Char("Referência", required=True,
                             help="Abre o SKU das variações: referência-cor-tamanho (ex.: CAMBAS-AZUL-P).")
    categoria_id = fields.Many2one("catalogo.categoria", "Categoria", check_company=True)
    ncm_id = fields.Many2one("fiscal.ncm", "NCM", check_company=True,
                             help="Vai para o produto de cada variação. Sem grupo de tributação, a tributação vem do NCM.")
    grupo_tributacao_id = fields.Many2one(
        "fiscal.grupo_tributacao", "Grupo de tributação", check_company=True,
        domain=[{"ou": [["uf", "vazio", None], ["uf", "=", "$uf_empresa"]]},
                {"ou": [["regime", "vazio", None], ["regime", "=", "$regime_grupo"]]}],
        help="Vai para o produto de cada variação nova e preenche CFOP, CST/CSOSN, PIS/COFINS e IBS/CBS, "
             "como no Cadastro de Produto. Sem ele a NFC-e da variação depende da tributação do NCM.")
    preco_base = fields.Numeric("Preço de varejo", digits=(14, 2), default=Decimal("0"))
    estoque_minimo = fields.Numeric("Estoque mínimo sugerido", digits=(14, 3), default=Decimal("0"),
                                    help="Valor inicial do estoque mínimo de cada variação nova. Depois, cada uma tem o seu.")
    observacao = fields.Text("Observação")
    grade_ids = fields.One2many("loja.grade", "modelo_id", "Grade (tamanhos e cores)", editable=True)

    @computed("referencia", "nome")
    def _compute_display_name(self):
        for m in self:
            m.display_name = f"[{m.referencia}] {m.nome}"


# --------------------------------------------------------------------------- grade
def _grade_hook(model, vals: dict, rec) -> dict:
    if "tipo" in vals or not rec:
        if vals.get("tipo") not in dict(TIPOS_GRADE):
            raise ValueError("Grade: escolha se a linha é tamanho ou cor.")
    if "valor" in vals or not rec:
        vals["valor"] = _limpo(vals.get("valor"))
        if not codigo_sku(vals["valor"]):
            raise ValueError("Grade: preencha o tamanho ou a cor (com letras ou números).")
    return vals


class Grade(Model):
    _name = "loja.grade"
    _description = "Grade do modelo (tamanho ou cor)"
    _order = "tipo, sequencia, id"
    _rec_name = "valor"
    _embedded = True
    _vals_hooks = [_grade_hook]

    modelo_id = fields.Many2one("loja.modelo", "Modelo", required=True)
    tipo = fields.Selection(TIPOS_GRADE, "Tipo", required=True)
    valor = fields.Char("Valor", required=True, help="Ex.: P, M, G, 38 ou Azul.")
    sequencia = fields.Integer("Ordem", default=10)

    def _rule_domain(self):
        return Raw("EXISTS (SELECT 1 FROM loja_modelo m WHERE m.id = t.modelo_id AND m.deleted_at IS NULL)", ())


# --------------------------------------------------------------------------- variação
def _variacao_hook(model, vals: dict, rec) -> dict:
    """Cor e tamanho precisam estar na grade do modelo; o modelo e a combinação não mudam depois de criada."""
    if rec and any(k in vals for k in ("modelo_id", "cor", "tamanho", "produto_id")):
        raise ValueError("Modelo, cor, tamanho e produto da variação não mudam. Arquive e gere outra.")
    if rec:
        return vals
    modelo = model.env["loja.modelo"].browse(vals.get("modelo_id")) if vals.get("modelo_id") else None
    if not modelo:
        raise ValueError("Escolha o modelo da variação.")
    grade = model.env["loja.grade"].search(Filter.eq("modelo_id", modelo.id), limit=1000)
    for tipo, campo in (("cor", "cor"), ("tamanho", "tamanho")):
        permitidos = {codigo_sku(g.valor): g.valor for g in grade if g.tipo == tipo}
        achado = permitidos.get(codigo_sku(vals.get(campo)))
        if not achado:
            raise ValueError(f"{campo.capitalize()} {_limpo(vals.get(campo)) or '(vazio)'} não está na grade do modelo "
                             f"{modelo.nome}.")
        vals[campo] = achado                     # grava como está na grade (mesma grafia em todas as variações)
    return vals


class Variacao(_Sincronizado):
    _name = "loja.variacao"
    _description = "Variação do modelo (cor e tamanho)"
    _order = "modelo_id, cor, tamanho"
    _rec_name = "cor"
    _company_scoped = True
    _vals_hooks = [_variacao_hook]

    company_id = fields.Many2one("core.company", "Empresa", required=True)
    modelo_id = fields.Many2one("loja.modelo", "Modelo", required=True, check_company=True)
    produto_id = fields.Many2one("core.produto", "Produto (SKU)", required=True, check_company=True,
                                 help="Produto do catálogo desta variação: SKU, preço, estoque mínimo e estoque.")
    cor = fields.Char("Cor", required=True)
    tamanho = fields.Char("Tamanho", required=True)
    # Leitura das telas (sem coluna, não viajam no evento): SKU e mínimo vêm do produto; saldo, dos movimentos de estoque.
    sku = fields.Char("SKU", compute=lambda v: v._do_estoque("sku"))
    estoque_minimo = fields.Numeric("Estoque mínimo", digits=(14, 3), compute=lambda v: v._do_estoque("estoque_minimo"))
    saldo = fields.Numeric("Saldo", digits=(14, 3), compute=lambda v: v._do_estoque("saldo"))

    def _load_extras_de_verdade(self, rows: list[dict]) -> None:
        self._carregar_estoque(rows)              # uma consulta para a página inteira, não uma por linha
        super()._load_extras_de_verdade(rows)

    def _do_estoque(self, campo: str):
        self._carregar_estoque(self._records)
        return self._records[0].get(campo)

    def _carregar_estoque(self, rows: list[dict]) -> None:
        falta = [r for r in rows if r.get("produto_id") and "saldo" not in r]
        if not falta:
            return
        from .servico import ZERO, _saldos

        ids = list({r["produto_id"] for r in falta})
        produtos = {pid: (sku, minimo) for pid, sku, minimo in self.env.conn.execute(
            "SELECT id, sku, estoque_minimo FROM core_produto WHERE id = ANY(%s::uuid[])", ([str(i) for i in ids],))}
        saldos = _saldos(self.env, ids) if self.env.company_id else {}
        for r in falta:
            sku, minimo = produtos.get(r["produto_id"], (None, None))
            r["sku"] = sku
            r["estoque_minimo"] = Decimal(str(minimo)) if minimo is not None else ZERO
            r["saldo"] = saldos.get(r["produto_id"], ZERO)

    @computed("cor", "tamanho")
    def _compute_display_name(self):
        for v in self:
            v.display_name = f"{v.cor} / {v.tamanho}"


# --------------------------------------------------------------------------- condicional (peças com a cliente)
SITUACOES_CONDICIONAL = [("aberta", "Aberta"), ("encerrada", "Encerrada")]
SITUACOES_PECA = [("aberta", "Com a cliente"), ("devolvida", "Devolvida"), ("vendida", "Vendida")]


class Condicional(_Sincronizado):
    """Peças que a cliente leva para experimentar. Cada peça fica "aberta" até ser devolvida ou virar venda."""

    _name = "loja.condicional"
    _description = "Condicional (peças com a cliente)"
    _order = "data_saida desc, id"
    _rec_name = "numero"
    _company_scoped = True
    _sync_publish = True

    company_id = fields.Many2one("core.company", "Empresa", required=True)
    numero = fields.Char("Número")
    cliente_id = fields.Many2one("core.parceiro", "Cliente", required=True, check_company=True)
    data_saida = fields.Date("Saída", required=True)
    prazo = fields.Date("Devolver até", required=True)
    situacao = fields.Selection(SITUACOES_CONDICIONAL, "Situação", required=True, default="aberta")
    observacao = fields.Text("Observação")
    encerrada_em = fields.Datetime("Encerrada em")
    item_ids = fields.One2many("loja.condicional_item", "condicional_id", "Peças", editable=True)


class CondicionalItem(Model):
    _name = "loja.condicional_item"
    _description = "Peça da condicional"
    _rec_name = "descricao"
    _embedded = True

    condicional_id = fields.Many2one("loja.condicional", "Condicional", required=True)
    produto_id = fields.Many2one("core.produto", "Produto", required=True)
    descricao = fields.Char("Peça", required=True)
    quantidade = fields.Numeric("Quantidade", digits=(14, 3), default=Decimal("1"))
    preco = fields.Numeric("Preço", digits=(14, 2), default=Decimal("0"))
    situacao = fields.Selection(SITUACOES_PECA, "Situação", required=True, default="aberta")
    venda_id = fields.Many2one("pos.venda", "Venda do PDV")
    baixa_em = fields.Datetime("Devolvida ou vendida em")

    def _rule_domain(self):
        return Raw("EXISTS (SELECT 1 FROM loja_condicional c WHERE c.id = t.condicional_id)", ())


# --------------------------------------------------------------------------- orçamento
SITUACOES_ORCAMENTO = [("rascunho", "Rascunho"), ("enviado", "Enviado"), ("aprovado", "Aprovado"),
                       ("recusado", "Recusado"), ("convertido", "Convertido em venda")]


class Orcamento(_Sincronizado):
    """Proposta de preço. Não reserva estoque. O status "expirado" é calculado pela validade, na tela."""

    _name = "loja.orcamento"
    _description = "Orçamento da loja"
    _order = "validade desc, id"
    _rec_name = "numero"
    _company_scoped = True
    _sync_publish = True

    company_id = fields.Many2one("core.company", "Empresa", required=True)
    numero = fields.Char("Número")
    cliente_id = fields.Many2one("core.parceiro", "Cliente", check_company=True)
    situacao = fields.Selection(SITUACOES_ORCAMENTO, "Situação", required=True, default="rascunho")
    validade = fields.Date("Válido até", required=True)
    enviado_em = fields.Datetime("Enviado em")
    decidido_em = fields.Datetime("Decidido em")
    motivo_recusa = fields.Char("Motivo da recusa")
    venda_id = fields.Many2one("pos.venda", "Venda do PDV")
    observacao = fields.Text("Observação")
    item_ids = fields.One2many("loja.orcamento_item", "orcamento_id", "Peças", editable=True)


class OrcamentoItem(Model):
    _name = "loja.orcamento_item"
    _description = "Peça do orçamento"
    _rec_name = "descricao"
    _embedded = True

    orcamento_id = fields.Many2one("loja.orcamento", "Orçamento", required=True)
    produto_id = fields.Many2one("core.produto", "Produto", required=True)
    descricao = fields.Char("Peça", required=True)
    quantidade = fields.Numeric("Quantidade", digits=(14, 3), default=Decimal("1"))
    preco = fields.Numeric("Preço", digits=(14, 2), default=Decimal("0"))

    def _rule_domain(self):
        return Raw("EXISTS (SELECT 1 FROM loja_orcamento o WHERE o.id = t.orcamento_id)", ())
