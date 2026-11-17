"""Clientes: um cadastro de pessoas, com telas separadas para física e jurídica.

Tabelas de apoio (classe, grupo, classe fiscal) são compartilháveis e publicam
eventos. Grades e ligações viajam dentro do evento da pessoa. Saldos de
duplicata e cheque ficam na ficha, zerados, até existir o financeiro.
"""

from __future__ import annotations

from decimal import Decimal

from mooduo.orm import Model, fields, registry
from mooduo.orm.domain import Filter, Raw

from . import tabelas as T
from .campos import CAMPOS, LIMITE_GRADE, PAPEIS


def _digits(v) -> str | None:
    if v in (None, ""):
        return None
    d = "".join(ch for ch in str(v) if ch.isdigit())
    return d or None


# --------------------------------------------------------------------------- tabelas de apoio
class _Cadastro(Model):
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


class ClasseFiscal(_Cadastro):
    _name = "clientes.classe_fiscal"
    _description = "Classe fiscal"
    _rec_name = "nome"

    nome = fields.Char("Nome", required=True)


class Grupo(_Cadastro):
    _name = "clientes.grupo"
    _description = "Grupo de clientes"
    _order = "descricao"
    _rec_name = "descricao"

    descricao = fields.Char("Descrição", required=True)


class Classe(_Cadastro):
    _name = "clientes.classe"
    _description = "Classe de cliente"
    _rec_name = "nome"

    nome = fields.Char("Nome", required=True)
    mensagem_operador = fields.Text("Mensagem ao operador", help="Aparece para quem está vendendo.")
    tipo = fields.Char("Tipo")
    inativo = fields.Boolean("Inativa", default=False)
    itens_ids = fields.One2many("clientes.classe_item", "classe_id", "Negociação por produto", editable=True)
    clientes_ids = fields.One2many("core.parceiro", "classe_cliente_id", "Clientes desta classe")


class ClasseItem(Model):
    _name = "clientes.classe_item"
    _description = "Item da classe de cliente"
    _embedded = True
    _order = "id"
    _rec_name = "produto_id"

    classe_id = fields.Many2one("clientes.classe", "Classe", required=True)
    produto_id = fields.Many2one("core.produto", "Produto", required=True, check_company=True)
    prazo_medio = fields.Integer("Prazo médio (dias)")
    especie_pagamento = fields.Char("Espécie de pagamento")
    acrescimo_percentual = fields.Numeric("Acréscimo (%)", digits=(9, 4))
    acrescimo_valor = fields.Monetary("Acréscimo (R$)")
    valor_maximo = fields.Monetary("Valor máximo")
    tipo_desconto = fields.Char("Tipo de desconto")
    valor_classe = fields.Monetary("Valor da classe")
    valor_varejo = fields.Monetary("Valor de varejo")
    preco_fixo = fields.Boolean("Preço fixo", default=False)

    def _rule_domain(self):
        return Raw("EXISTS (SELECT 1 FROM clientes_classe c WHERE c.id = t.classe_id AND c.deleted_at IS NULL)", ())


class Avulso(Model):
    """Cliente do cupom que não entra na ficha completa. No posto leva placa e km."""

    _name = "clientes.avulso"
    _description = "Cliente avulso"
    _order = "nome"
    _rec_name = "nome"
    _company_scoped = True
    _sync_columns = True
    _sync_publish = True

    company_id = fields.Many2one("core.company", "Empresa", required=True)
    nome = fields.Char("Nome", required=True)
    endereco = fields.Char("Endereço")
    documento = fields.Char("CPF ou CNPJ")
    email = fields.Char("E-mail")
    inscricao_estadual = fields.Char("Inscrição estadual", help="No posto.")
    placa = fields.Char("Placa", help="No posto.")
    quilometragem = fields.Integer("Quilometragem", help="No posto.")
    contexto = fields.Selection(T.CONTEXTO_AVULSO, "Onde entrou", default="cupom")
    origin_node_id = fields.UUID(readonly=True)
    version = fields.Integer(readonly=True)
    cloud_version = fields.Integer(readonly=True)
    hlc = fields.Char(readonly=True)
    sync_status = fields.Char(readonly=True)
    local_created_at = fields.Datetime(readonly=True)
    local_updated_at = fields.Datetime(readonly=True)
    cloud_synced_at = fields.Datetime(readonly=True)
    deleted_at = fields.Datetime(readonly=True)


def _avulso_hook(model, vals, rec):
    if "documento" in vals:
        vals["documento"] = _digits(vals["documento"])
        if vals["documento"] and len(vals["documento"]) not in (11, 14):
            raise ValueError("CPF precisa ter 11 números e CNPJ 14 números, sem pontos ou traços.")
    if vals.get("contexto") == "posto":
        # placa e quilometragem são opcionais, mas o posto é o único lugar em que entram
        pass
    nome = vals.get("nome") if "nome" in vals else (rec.nome if rec else "")
    if not (nome or "").strip():
        raise ValueError("Preencha o nome de quem está no cupom.")
    return vals


Avulso._vals_hooks.append(_avulso_hook)


# --------------------------------------------------------------------------- grades e ligações da pessoa
class _Linha(Model):
    _embedded = True
    _order = "id"

    pessoa_id = fields.Many2one("core.parceiro", "Pessoa", required=True)

    def _rule_domain(self):
        return Raw("EXISTS (SELECT 1 FROM core_parceiro p WHERE p.id = t.pessoa_id AND p.deleted_at IS NULL)", ())


class ReferenciaComercial(_Linha):
    _name = "clientes.referencia_comercial"
    _description = "Referência comercial"
    _rec_name = "nome"
    nome = fields.Char("Nome", required=True)
    telefone = fields.Char("Telefone")
    observacao = fields.Char("Observação")


class PessoaAutorizada(_Linha):
    _name = "clientes.pessoa_autorizada"
    _description = "Pessoa autorizada"
    _rec_name = "nome"
    nome = fields.Char("Nome", required=True)
    grau_parentesco = fields.Char("Grau de parentesco")
    telefone = fields.Char("Telefone")


class ReferenciaPessoal(_Linha):
    _name = "clientes.referencia_pessoal"
    _description = "Referência pessoal"
    _rec_name = "nome"
    nome = fields.Char("Nome", required=True)
    telefone = fields.Char("Telefone")
    observacao = fields.Char("Observação")


class AvalistaReferencia(_Linha):
    _name = "clientes.avalista_referencia"
    _description = "Referência do avalista"
    _rec_name = "nome"
    nome = fields.Char("Nome", required=True)
    telefone = fields.Char("Telefone")
    observacao = fields.Char("Observação")


class PropriedadeRural(_Linha):
    _name = "clientes.propriedade_rural"
    _description = "Propriedade rural"
    _rec_name = "nome"
    nome = fields.Char("Nome da propriedade", required=True)
    inscricao_estadual = fields.Char("Inscrição estadual")
    municipio = fields.Char("Município")
    uf = fields.Selection(T.UFS, "UF")
    area_hectares = fields.Numeric("Área (ha)", digits=(14, 3))
    nirf = fields.Char("NIRF")


class Prescricao(_Linha):
    _name = "clientes.prescricao"
    _description = "Prescrição"
    _rec_name = "descricao"
    descricao = fields.Char("Descrição", required=True)
    medico = fields.Char("Médico")
    data = fields.Date("Data")
    observacao = fields.Text("Observação")


class PessoaSenha(_Linha):
    _name = "clientes.pessoa_senha"
    _description = "Senha"
    _rec_name = "descricao"
    descricao = fields.Char("Descrição", required=True)
    senha = fields.Char("Senha")


class ObservacaoLivre(_Linha):
    _name = "clientes.observacao_livre"
    _description = "Observação livre"
    _rec_name = "texto"
    texto = fields.Text("Texto", required=True)
    data = fields.Date("Data")


class EmailEnvio(_Linha):
    _name = "clientes.email_envio"
    _description = "E-mail"
    _rec_name = "assunto"
    destinatario = fields.Char("Destinatário")
    assunto = fields.Char("Assunto", required=True)
    corpo = fields.Text("Mensagem")
    enviado_em = fields.Datetime("Enviado em")


class ReferenciaColaborador(_Linha):
    _name = "clientes.referencia_colaborador"
    _description = "Referência com colaborador"
    _rec_name = "descricao"
    colaborador_id = fields.Many2one("core.parceiro", "Colaborador", required=True, check_company=True)
    descricao = fields.Char("Descrição")


class ContaBancaria(_Linha):
    _name = "clientes.conta_bancaria"
    _description = "Conta bancária"
    _rec_name = "banco"
    banco = fields.Char("Banco", required=True)
    agencia = fields.Char("Agência")
    conta = fields.Char("Conta")
    digitos = fields.Char("Dígitos")
    documento_favorecido = fields.Char("CPF ou CNPJ do favorecido")
    favorecido_proprio = fields.Boolean("O favorecido é a própria pessoa", default=False)


class TanqueLeite(_Linha):
    _name = "clientes.tanque_leite"
    _description = "Tanque de leite"
    _rec_name = "identificacao"
    identificacao = fields.Char("Identificação", required=True)
    capacidade_litros = fields.Numeric("Capacidade (litros)", digits=(14, 3))
    observacao = fields.Char("Observação")


# --------------------------------------------------------------------------- core.parceiro
Pessoa = registry.get("core.parceiro")

for _item, _nome, _fld, _pf, _pj in CAMPOS:
    if _fld is not None and _nome not in Pessoa._fields:
        Pessoa._add_field(_nome, _fld)

Pessoa._add_field("tipo_pessoa", fields.Selection(T.TIPO_PESSOA, "Pessoa", default="fisica"))
Pessoa._add_field("pagamento_avista", fields.Boolean(
    "Pagamento à vista", default=False, help="Marcado no cadastro rápido de quem paga à vista."))
for _saldo, _rotulo in (
    ("duplicata_aberta", "Duplicata em aberto"),
    ("duplicata_vencida", "Duplicata vencida"),
    ("debito_cheque", "Débito em cheque"),
    ("cheque_sem_saldo", "Cheque sem saldo"),
    ("saldo_documento_credito", "Saldo do documento de crédito"),
):
    Pessoa._add_field(_saldo, fields.Monetary(_rotulo, default=Decimal("0.00")))


# Campos calculados (sem coluna) para o topo da ficha: o que o vendedor precisa ver de relance.
def _cidade_uf(rec) -> str | None:
    r = rec._records[0]
    cid, uf = (r.get("cidade") or "").strip(), (r.get("estado") or "").strip()
    return f"{cid}/{uf}" if cid and uf else (cid or uf or None)


def credito_restante(r: dict) -> Decimal:
    if not r.get("credito_autorizado"):
        return Decimal("0.00")
    resto = Decimal(str(r.get("limite_credito") or 0)) - Decimal(str(r.get("duplicata_aberta") or 0)) \
        - Decimal(str(r.get("debito_cheque") or 0))
    return max(resto, Decimal("0.00"))


def situacao_credito(r: dict) -> str:
    """Bloqueado / Com vencidos / Limite usado / Liberado / Só à vista."""
    if r.get("solicitar_autorizacao_venda"):
        return "Bloqueado: pede autorização"
    if Decimal(str(r.get("duplicata_vencida") or 0)) > 0 or Decimal(str(r.get("cheque_sem_saldo") or 0)) > 0:
        return "Com vencidos"
    if not r.get("credito_autorizado"):
        return "Só à vista"
    if credito_restante(r) <= 0:
        return "Limite usado"
    return "Liberado"


Pessoa._add_field("cidade_uf", fields.Char("Cidade/UF", compute=_cidade_uf, depends=("cidade", "estado")))
Pessoa._add_field("credito_restante", fields.Monetary(
    "Crédito disponível", compute=lambda rec: credito_restante(rec._records[0]),
    depends=("credito_autorizado", "limite_credito", "duplicata_aberta", "debito_cheque")))
Pessoa._add_field("situacao_credito", fields.Char(
    "Situação", compute=lambda rec: situacao_credito(rec._records[0]),
    depends=("solicitar_autorizacao_venda", "duplicata_vencida", "cheque_sem_saldo", "credito_autorizado",
             "limite_credito", "duplicata_aberta", "debito_cheque")))


def _dia(vals, key, label):
    if key not in vals or vals[key] in (None, ""):
        return
    n = int(vals[key])
    if not 1 <= n <= 31:
        raise ValueError(f"{label} fica entre 1 e 31.")
    vals[key] = n


def _recontar(env, pessoa_id, campo, cmds) -> int:
    fld = Pessoa._fields[campo]
    atual = env[fld.comodel].search_count(Filter.eq("pessoa_id", pessoa_id)) if pessoa_id else 0
    for cmd in cmds or []:
        op = "create" if isinstance(cmd, dict) else cmd[0]
        if op == "create":
            atual += 1
        elif op == "delete":
            atual -= 1
    return atual


def _checar_grades(env, pessoa_id, vals):
    for campo, (limite, rotulo) in LIMITE_GRADE.items():
        if campo in vals and _recontar(env, pessoa_id, campo, vals[campo]) > limite:
            raise ValueError(f"Dá para guardar até {limite} {rotulo}.")


def preparar_pessoa(env, vals: dict, rec=None) -> dict:
    cur = dict(rec._records[0]) if rec else {}
    for k in ("cpf", "cnpj", "cpf_cnpj", "conjuge_cpf", "documento_favorecido"):
        if k in vals:
            vals[k] = _digits(vals[k])
    if vals.get("cpf") and len(vals["cpf"]) != 11:
        raise ValueError("O CPF precisa ter 11 números, sem pontos.")
    if vals.get("cnpj") and len(vals["cnpj"]) != 14:
        raise ValueError("O CNPJ precisa ter 14 números, sem pontos.")
    if vals.get("conjuge_cpf") and len(vals["conjuge_cpf"]) != 11:
        raise ValueError("O CPF do cônjuge precisa ter 11 números, sem pontos.")
    if vals.get("documento_favorecido") and len(vals["documento_favorecido"]) not in (11, 14):
        raise ValueError("O CPF ou CNPJ do favorecido precisa ter 11 ou 14 números.")
    if vals.get("cpf_cnpj") and len(vals["cpf_cnpj"]) not in (11, 14):
        raise ValueError("CPF precisa ter 11 números e CNPJ 14 números, sem pontos ou traços.")

    m = {**cur, **vals}
    if not rec and not m.get("tipo_pessoa"):
        doc = m.get("cpf_cnpj") or ""
        vals["tipo_pessoa"] = "juridica" if len(doc) == 14 else "fisica"
        m["tipo_pessoa"] = vals["tipo_pessoa"]
    tipo = m.get("tipo_pessoa") or "fisica"

    if tipo == "juridica":
        if m.get("cnpj"):
            vals["cpf_cnpj"] = m["cnpj"]
        elif m.get("cpf_cnpj") and len(str(m["cpf_cnpj"])) == 14 and not m.get("cnpj"):
            vals["cnpj"] = m["cpf_cnpj"]
        razao = (m.get("razao_social") or "").strip()
        nome = (m.get("nome") or "").strip()
        if not razao and not nome:
            raise ValueError("Preencha a razão social.")
        if not razao and nome:
            vals["razao_social"] = nome
        if not nome:
            vals["nome"] = razao or nome
    else:
        nome = (m.get("nome") or "").strip()
        if not nome:
            raise ValueError("Preencha o nome do cliente.")
        if m.get("cpf"):
            vals["cpf_cnpj"] = m["cpf"]
        elif m.get("cpf_cnpj") and len(str(m["cpf_cnpj"])) == 11 and not m.get("cpf"):
            vals["cpf"] = m["cpf_cnpj"]

    if (m.get("enquadramento_fiscal") == "produtor_rural") and tipo == "juridica":
        raise ValueError("Pessoa jurídica não usa o enquadramento de produtor rural. "
                         "Escolha consumidor final ou contribuinte de ICMS.")
    _dia(vals, "dia_pagamento", "O dia de pagamento")
    _dia(vals, "dia_vencimento", "O dia de vencimento")
    if rec is None and not any(m.get(p) for p in PAPEIS):
        vals["eh_cliente"] = True

    from mooduo.addons.mooduo_settings.models import get_value

    doc = vals.get("cpf_cnpj", m.get("cpf_cnpj"))
    if not doc and get_value(env, "contatos.exigir_documento"):
        raise ValueError("Preencha o CPF ou CNPJ: esta empresa exige o documento dos clientes.")
    _checar_grades(env, cur.get("id"), vals)
    for k in ("telefone", "telefone_2", "email"):
        if k in vals and isinstance(vals[k], str):
            vals[k] = vals[k].strip() or None
    return vals


def _pessoa_hook(model, vals, rec):
    return preparar_pessoa(model.env, vals, rec)


Pessoa._vals_hooks.append(_pessoa_hook)


def _money(v) -> Decimal:
    return Decimal(str(v or 0))


def consulta_registro(rec) -> dict:
    """Números que o operador vê ao escolher a pessoa na venda."""
    r = rec._records[0]
    aberta = _money(r.get("duplicata_aberta"))
    cheque = _money(r.get("debito_cheque"))
    limite = _money(r.get("limite_credito"))
    restante = (limite - aberta - cheque) if r.get("credito_autorizado") else Decimal("0")
    if restante < 0:
        restante = Decimal("0")
    nome = r.get("razao_social") or r.get("nome")
    return {
        "id": str(r["id"]),
        "codigo": r.get("codigo"),
        "nome": nome,
        "limite_credito": limite,
        "duplicata_em_aberto": aberta,
        "duplicata_vencida": _money(r.get("duplicata_vencida")),
        "debito_cheque": cheque,
        "debito_cheque_e_duplicata": aberta + cheque,
        "cheque_sem_saldo": _money(r.get("cheque_sem_saldo")),
        "credito_restante": restante,
        "saldo_documento_credito": _money(r.get("saldo_documento_credito")),
    }


def buscar_pessoas(env, q: str, limit: int = 20):
    """Busca por nome ou código. Vazio devolve recordset vazio (não a base inteira)."""
    q = (q or "").strip()
    if not q:
        return env["core.parceiro"].browse([])
    conds = [Filter.ilike("nome", q), Filter.ilike("razao_social", q), Filter.ilike("nome_fantasia", q),
             Filter.ilike("apelido", q)]
    if q.isdigit() and len(q) <= 18:
        conds.append(Filter.eq("codigo", int(q)))
    if q.isdigit() and len(q) in (11, 14):
        conds.append(Filter.eq("cpf_cnpj", q))
    return env["core.parceiro"].search(Filter.or_(*conds), order="nome", limit=limit)


def consulta_venda(env, q: str) -> list[dict]:
    """Números da ficha para o operador na venda."""
    return [consulta_registro(r) for r in buscar_pessoas(env, q)]


def pdv_pessoa(env, rec) -> dict:
    """O que o caixa precisa da ficha. O cadastro completo fica na retaguarda."""
    r = rec._records[0]

    def s(v):
        return None if v is None else str(v)

    classe = env["clientes.classe"].browse([r["classe_cliente_id"]]) if r.get("classe_cliente_id") else None
    nome = r.get("razao_social") or r.get("nome")
    return {
        "id": str(r["id"]),
        "codigo": r.get("codigo"),
        "nome": nome,
        "documento": r.get("cpf_cnpj"),
        "endereco": {
            "logradouro": r.get("logradouro"), "numero": r.get("numero"), "bairro": r.get("bairro"),
            "cidade": r.get("cidade"), "estado": r.get("estado"), "cep": r.get("cep"),
        },
        "limite_credito": s(r.get("limite_credito")),
        "credito_autorizado": bool(r.get("credito_autorizado")),
        "classe_cliente_id": str(r["classe_cliente_id"]) if r.get("classe_cliente_id") else None,
        "classe": classe.nome if classe else None,
        "tipo_preco": r.get("tipo_preco") or "varejo",
        "placa": r.get("placa"),
        "senha_venda_prazo": r.get("senha_venda_prazo"),
        "exigir_placa_venda": bool(r.get("exigir_placa_venda")),
        "solicitar_autorizacao_venda": bool(r.get("solicitar_autorizacao_venda")),
    }
