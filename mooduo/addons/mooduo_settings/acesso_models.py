"""Controle de acesso: grupos, permissões por modelo e regras de registro (o modelo do Odoo; ver ``mooduo/orm/acesso.py``)."""

from __future__ import annotations

import json

from mooduo.orm import Model, fields, registry

PERM_NOMES = ("perm_read", "perm_write", "perm_create", "perm_unlink")


def _so_admin(env) -> None:
    from mooduo.addons.mooduo_core.models import _so_admin as barrar

    barrar(env, "o controle de acesso")


class Grupo(Model):
    """Papel que se dá às pessoas: por aplicativo, com níveis que se herdam (Administrador inclui Usuário)."""

    _name = "acesso.grupo"
    _description = "Grupo de acesso"
    _order = "categoria, nivel, nome"
    _rec_name = "nome"

    nome = fields.Char("Nome", required=True, help="Ex.: Usuário, Administrador, Garçom.")
    categoria = fields.Char("Aplicativo", required=True,
                            help="Chave do aplicativo a que o grupo pertence (vendas, restaurante…). É o que mostra ou esconde o aplicativo.")
    nivel = fields.Integer("Nível", default=10, help="Ordem dentro do aplicativo: 10 usuário, 20 administrador.")
    descricao = fields.Text("Descrição")
    sistema = fields.Boolean("Do sistema", default=False, readonly=True,
                             help="Criado pelo Mooduo para cada aplicativo. Dá para ajustar permissões, mas não excluir.")
    codigo_operacao = fields.Char("Código da liberação", readonly=True)
    padrao = fields.Boolean("Padrão para novos usuários", default=False,
                            help="Todo usuário novo já entra neste grupo.")
    ativo = fields.Boolean("Ativo", default=True)
    implica_ids = fields.Many2many("acesso.grupo", "acesso_grupo_implica", "Inclui os grupos", column1="grupo_id",
                                   column2="implica_id", help="Quem está neste grupo também tem os acessos destes.")
    usuario_ids = fields.Many2many("core.user", "acesso_usuario_grupo", "Usuários", column1="grupo_id", column2="user_id")
    permissao_ids = fields.One2many("acesso.permissao", "grupo_id", "Permissões por cadastro", editable=True)
    regra_ids = fields.One2many("acesso.regra", "grupo_id", "Regras de registro", editable=True)


class Permissao(Model):
    _name = "acesso.permissao"
    _description = "Permissão por cadastro"
    _order = "model"
    _rec_name = "model"
    _embedded = True

    grupo_id = fields.Many2one("acesso.grupo", "Grupo", required=True)
    model = fields.Char("Cadastro (modelo)", required=True, help="Nome técnico do cadastro, ex.: rest.pagamento, venda.pedido.")
    perm_read = fields.Boolean("Ver")
    perm_write = fields.Boolean("Alterar")
    perm_create = fields.Boolean("Criar")
    perm_unlink = fields.Boolean("Arquivar")


class Regra(Model):
    _name = "acesso.regra"
    _description = "Regra de registro"
    _order = "model, nome"
    _rec_name = "nome"
    _embedded = True

    nome = fields.Char("Nome", required=True)
    model = fields.Char("Cadastro (modelo)", required=True)
    grupo_id = fields.Many2one("acesso.grupo", "Grupo", help="Vazio: a regra vale para todos os usuários.")
    dominio = fields.Text("Filtro", default="[]",
                          help='Filtro tipado, o mesmo das buscas. Ex.: [["company_id", "=", "$empresa"]] ou [["user_id", "=", "$usuario"]].')
    perm_read = fields.Boolean("Ver", default=True)
    perm_write = fields.Boolean("Alterar", default=True)
    perm_create = fields.Boolean("Criar", default=True)
    perm_unlink = fields.Boolean("Arquivar", default=True)
    ativo = fields.Boolean("Ativa", default=True)


def _modelo_valido(vals: dict, rec) -> None:
    nome = str(vals.get("model", getattr(rec, "model", "")) if rec is not None and len(rec) == 1 else vals.get("model", "")).strip()
    if "model" in vals:
        vals["model"] = nome
        if nome not in registry.keys():
            raise ValueError(f"O cadastro {nome!r} não existe. Use o nome técnico, ex.: rest.pagamento.")


def _hook_grupo(model, vals, rec):
    _so_admin(model.env)
    if "nome" in vals:
        vals["nome"] = str(vals["nome"] or "").strip()
        if not vals["nome"]:
            raise ValueError("Informe o nome do grupo.")
    if "categoria" in vals:
        vals["categoria"] = str(vals["categoria"] or "").strip().lower()
        if not vals["categoria"]:
            raise ValueError("Informe o aplicativo do grupo.")
    return vals


def _hook_permissao(model, vals, rec):
    _so_admin(model.env)
    _modelo_valido(vals, rec)
    return vals


def _hook_regra(model, vals, rec):
    _so_admin(model.env)
    _modelo_valido(vals, rec)
    if "dominio" in vals or "model" in vals:
        texto = str(vals.get("dominio", getattr(rec, "dominio", "[]") if rec is not None and len(rec) == 1 else "[]") or "[]")
        alvo = vals.get("model") or (rec.model if rec is not None and len(rec) == 1 else None)
        try:
            estrutura = json.loads(texto)
        except ValueError:
            raise ValueError('O filtro precisa ser uma lista no formato [["campo", "=", valor]].') from None
        if alvo:
            from mooduo.orm.safe_api import parse_domain

            try:
                parse_domain(estrutura, model.env, registry.get(alvo))
            except Exception as exc:  # noqa: BLE001
                raise ValueError(f"Filtro da regra inválido: {exc}") from None
        vals["dominio"] = texto
    return vals


Grupo._vals_hooks.append(_hook_grupo)
Permissao._vals_hooks.append(_hook_permissao)
Regra._vals_hooks.append(_hook_regra)

# o usuário enxerga os próprios grupos (o outro lado da mesma relação)
registry.get("core.user")._add_field("grupo_ids", fields.Many2many(
    "acesso.grupo", "acesso_usuario_grupo", "Grupos de acesso", column1="user_id", column2="grupo_id",
    help="O que a pessoa pode ver e fazer em cada aplicativo. Administrador passa por tudo."))


def _usuario_novo(records, action) -> None:
    """Usuário criado entra nos grupos marcados como padrão (o administrador troca na ficha da pessoa)."""
    if getattr(records, "_name", "") != "core.user" or action != "criado":
        return
    from . import acesso_padrao

    for u in records:
        try:
            with records.env.conn.transaction():
                acesso_padrao.grupos_padrao_para_novo_usuario(records.env.conn, u.id)
        except Exception:  # noqa: BLE001 — banco sem as tabelas de acesso
            pass


from mooduo.orm import post_write_hooks  # noqa: E402

if _usuario_novo not in post_write_hooks:
    post_write_hooks.append(_usuario_novo)
