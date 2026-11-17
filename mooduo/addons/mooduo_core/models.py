"""Modelos do mooduo_core."""

from __future__ import annotations

from mooduo.orm import Model, computed, fields


def format_cnpj(c: str | None) -> str:
    c = (c or "").strip()
    if len(c) != 14:
        return c
    return f"{c[:2]}.{c[2:5]}.{c[5:8]}/{c[8:12]}-{c[12:]}"


def format_doc(d: str | None) -> str:
    d = (d or "").strip()
    if len(d) == 11:
        return f"{d[:3]}.{d[3:6]}.{d[6:9]}-{d[9:]}"
    return format_cnpj(d)


class Company(Model):
    _name = "core.company"
    _description = "Empresa (CNPJ)"
    _order = "razao_social"
    _rec_name = "razao_social"

    group_id = fields.Many2one("core.company_group", required=True)
    parent_id = fields.Many2one("core.company", "Matriz")
    cnpj = fields.Char("CNPJ", required=True)
    cnpj_raiz = fields.Char("CNPJ raiz", generated=True)
    razao_social = fields.Char("Razão social", required=True)
    nome_fantasia = fields.Char("Nome fantasia")
    segmento = fields.Char("Segmento", required=True)
    uf = fields.Char("UF", required=True)
    municipio_ibge = fields.Char("Município (IBGE)", required=True)
    crt = fields.Integer("CRT", required=True)
    ativo = fields.Boolean(default=True)

    @computed("nome_fantasia", "razao_social", "cnpj")
    def _compute_display_name(self):
        for c in self:
            c.display_name = f"{c.nome_fantasia or c.razao_social} ({format_cnpj(c.cnpj)})"


class User(Model):
    _name = "core.user"
    _description = "Usuário"
    _order = "nome"

    login = fields.Char(required=True)
    nome = fields.Char(required=True)
    password_hash = fields.Char(required=True)
    company_id = fields.Many2one("core.company", "Empresa padrão", required=True)
    ativo = fields.Boolean(default=True)
    is_admin = fields.Boolean("Administrador", default=False)


class Produto(Model):
    _name = "core.produto"
    _description = "Produto"
    _order = "nome"
    _company_shareable = True
    _sync_columns = True
    _sync_publish = True

    company_id = fields.Many2one("core.company", "Empresa")
    shared = fields.Boolean("Compartilhado", generated=True)
    sku = fields.Char("Código (SKU)", required=True, help="Código que o operador vê e digita.")
    gtin = fields.Char("Código de barras")
    nome = fields.Char("Nome", required=True)
    uom = fields.Char("Unidade", default="un")
    preco_base = fields.Numeric("Preço de varejo", default=0)
    ativo = fields.Boolean(default=True)
    origin_node_id = fields.UUID(readonly=True)
    version = fields.Integer(readonly=True)
    cloud_version = fields.Integer(readonly=True)
    hlc = fields.Char(readonly=True)
    sync_status = fields.Char(readonly=True)
    local_created_at = fields.Datetime("Cadastrado em", readonly=True)
    local_updated_at = fields.Datetime("Última alteração", readonly=True)
    cloud_synced_at = fields.Datetime(readonly=True)
    deleted_at = fields.Datetime(readonly=True)

    @computed("sku", "nome")
    def _compute_display_name(self):
        for p in self:
            p.display_name = f"[{p.sku}] {p.nome}"


class Parceiro(Model):
    _name = "core.parceiro"
    _description = "Cliente / Parceiro"
    _order = "nome"
    _company_shareable = True
    _sync_columns = True
    _sync_publish = True

    company_id = fields.Many2one("core.company", "Empresa")
    shared = fields.Boolean("Compartilhado", generated=True)
    nome = fields.Char("Nome", required=True)
    cpf_cnpj = fields.Char("CPF/CNPJ")
    email = fields.Char("E-mail")
    telefone = fields.Char("Telefone")
    municipio_ibge = fields.Char("Município (IBGE)")
    consentimento_lgpd = fields.Json("Consentimento LGPD")
    origin_node_id = fields.UUID(readonly=True)
    version = fields.Integer(readonly=True)
    cloud_version = fields.Integer(readonly=True)
    hlc = fields.Char(readonly=True)
    sync_status = fields.Char(readonly=True)
    local_created_at = fields.Datetime(readonly=True)
    local_updated_at = fields.Datetime(readonly=True)
    cloud_synced_at = fields.Datetime(readonly=True)
    deleted_at = fields.Datetime(readonly=True)

    @computed("nome", "cpf_cnpj")
    def _compute_display_name(self):
        for p in self:
            p.display_name = f"{p.nome} — {format_doc(p.cpf_cnpj)}" if p.cpf_cnpj else p.nome
