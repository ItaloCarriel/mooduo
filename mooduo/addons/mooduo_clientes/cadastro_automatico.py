"""Empresa e usuário também são parceiros: o cadastro nasce sozinho e acompanha o que muda.

* **Empresa** vira uma pessoa jurídica (razão social, nome fantasia, CNPJ, inscrição, endereço, telefone e e-mail) marcada como
  cliente e fornecedor, para as vendas e compras entre as empresas do grupo.
* **Usuário** vira uma pessoa física marcada como funcionário e também como cliente, na empresa padrão dele.

A ligação fica em ``parceiro_id`` na empresa e no usuário. Se já existe um parceiro com o mesmo CNPJ (ou, no usuário, o mesmo e-mail
de funcionário) ele é ligado em vez de duplicado. Quando a empresa ou o usuário muda de nome, contato ou situação, o parceiro
acompanha; o caminho de volta não existe de propósito (o parceiro guarda dados que o usuário e a empresa não têm).

Falha ao criar o parceiro nunca impede o cadastro do usuário ou da empresa: o motivo vai para o registro e o preenchimento da subida
do sistema tenta de novo.
"""

from __future__ import annotations

import contextlib
import contextvars
import logging

from mooduo.orm import Filter
from mooduo.orm.registry import post_write_hooks

log = logging.getLogger("mooduo.clientes.automatico")

_tocando: contextvars.ContextVar[bool] = contextvars.ContextVar("cadastro_automatico_tocando", default=False)
OBSERVACAO_EMPRESA = "Cadastro criado automaticamente a partir da empresa. Os dados acompanham o cadastro da empresa."
OBSERVACAO_USUARIO = "Cadastro criado automaticamente a partir do usuário. Nome e situação acompanham o cadastro do usuário."


@contextlib.contextmanager
def _env_da_empresa(env, *empresas):
    """O mesmo ambiente, com as empresas dadas liberadas (a nova empresa ainda não está entre as do criador).

    Mesma conexão e mesma transação; o contexto original volta ao sair."""
    from mooduo.orm import Environment

    permitidas = list(dict.fromkeys([*env.company_ids, *[e for e in empresas if e]]))
    novo = Environment(env.conn, user_id=env.user_id, company_id=empresas[0] if empresas and empresas[0] else env.company_id,
                       company_ids=permitidas, node_id=env.node_id, node_tag=env.node_tag)
    novo.apply_db_context()
    try:
        yield novo
    finally:
        env.apply_db_context()


def _so_existentes(vals: dict) -> dict:
    from mooduo.orm import registry

    campos = registry.get("core.parceiro")._fields
    return {k: v for k, v in vals.items() if k in campos and v not in (None, "")}


def vals_da_empresa(c) -> dict:
    return _so_existentes({
        "tipo_pessoa": "juridica", "nome": c.razao_social, "razao_social": c.razao_social, "nome_fantasia": c.nome_fantasia,
        "cnpj": c.cnpj, "inscricao_estadual": c.inscricao_estadual, "cep": c.cep, "logradouro": c.logradouro, "numero": c.numero,
        "complemento": c.complemento, "bairro": c.bairro, "cidade": c.municipio, "estado": c.uf, "municipio_ibge": c.municipio_ibge,
        "telefone": c.telefone, "email": c.email, "eh_cliente": True, "eh_fornecedor": True, "ativo": bool(c.ativo),
        "observacao": OBSERVACAO_EMPRESA})


def vals_do_usuario(u) -> dict:
    email = u.login if "@" in (u.login or "") else None
    return _so_existentes({
        "tipo_pessoa": "fisica", "nome": u.nome, "email": email, "eh_cliente": True, "eh_funcionario": True,
        "trabalha_para_empresa": True, "codigo_funcionario": u.login, "ativo": bool(u.ativo), "observacao": OBSERVACAO_USUARIO})


# campo do parceiro que acompanha cada campo da empresa / do usuário
ESPELHO_EMPRESA = {"razao_social": ("nome", "razao_social"), "nome_fantasia": ("nome_fantasia",), "cnpj": ("cnpj",),
                   "inscricao_estadual": ("inscricao_estadual",), "cep": ("cep",), "logradouro": ("logradouro",),
                   "numero": ("numero",), "complemento": ("complemento",), "bairro": ("bairro",), "municipio": ("cidade",),
                   "uf": ("estado",), "municipio_ibge": ("municipio_ibge",), "telefone": ("telefone",), "email": ("email",),
                   "ativo": ("ativo",)}
ESPELHO_USUARIO = {"nome": ("nome",), "ativo": ("ativo",)}


class _SemParceiro(Exception):
    pass


def _modo_automatico():
    from mooduo.addons.mooduo_clientes import models as M

    return M.AUTOMATICO


def _criar(env_da_empresa, vals: dict):
    token = _modo_automatico().set(True)               # o parceiro automático não exige CPF/CNPJ do usuário
    try:
        return env_da_empresa["core.parceiro"].create(vals)
    finally:
        _modo_automatico().reset(token)


def garantir_da_empresa(env, c) -> bool:
    """Cria (ou liga) o parceiro da empresa. Devolve se ficou ligado."""
    if c.parceiro_id:
        return True
    with _env_da_empresa(env, c.id) as e:
        achado = e["core.parceiro"].search(Filter.eq("cnpj", c.cnpj), limit=1) if c.cnpj else None
        ocupado = bool(achado and e.conn.execute("SELECT 1 FROM core_company WHERE parceiro_id = %s", (achado.id,)).fetchone())
        parceiro = achado if (achado and not ocupado) else _criar(e, {**vals_da_empresa(c), "company_id": c.id})
        _gravar_ligacao(e, "core.company", c.id, parceiro.id)
    return True


def _email_unico(e, email):
    if not email:
        return None
    r = list(e["core.parceiro"].search(Filter.and_(Filter.eq("email", email), Filter.eq("eh_funcionario", True)), limit=2))
    if len(r) != 1:
        return None
    ocupado = e.conn.execute("SELECT 1 FROM core_user WHERE parceiro_id = %s", (r[0].id,)).fetchone()
    return None if ocupado else r[0]


def _marcar_cliente(parceiro) -> None:
    """O parceiro do usuário é funcionário e também cliente (cadastro antigo, só funcionário, ganha o papel)."""
    if parceiro.eh_cliente:
        return
    token = _modo_automatico().set(True)               # marcar o papel não exige CPF/CNPJ do usuário
    try:
        parceiro.write({"eh_cliente": True})
    finally:
        _modo_automatico().reset(token)


def garantir_do_usuario(env, u) -> bool:
    cid = u.company_id
    if u.parceiro_id:
        linha = env.conn.execute("SELECT company_id FROM core_parceiro WHERE id = %s", (u.parceiro_id,)).fetchone()
        with _env_da_empresa(env, cid, linha[0] if linha else None) as e:
            parceiro = e["core.parceiro"].browse([u.parceiro_id])
            if parceiro:
                _marcar_cliente(parceiro)
        return True
    with _env_da_empresa(env, cid) as e:
        vals = vals_do_usuario(u)
        parceiro = _email_unico(e, vals.get("email")) or _criar(e, {**vals, "company_id": cid})
        _marcar_cliente(parceiro)                      # funcionário antigo ligado pelo e-mail também vira cliente
        _gravar_ligacao(e, "core.user", u.id, parceiro.id)
    return True


def _gravar_ligacao(env, modelo: str, rid, parceiro_id) -> None:
    """Grava a ligação direto no banco: o ORM só deixa administrador alterar usuário e empresa, e a ligação é do sistema."""
    tabela = "core_company" if modelo == "core.company" else "core_user"
    env.conn.execute(f"UPDATE {tabela} SET parceiro_id = %s WHERE id = %s", (parceiro_id, rid))


def _acompanhar(env, rec, mudou_tudo, espelho: dict, empresas: list) -> None:
    """O que mudou na empresa ou no usuário vai para o parceiro ligado."""
    mudou = set(mudou_tudo) & set(espelho)
    if not mudou or not rec.parceiro_id:
        return
    vals = {}
    for campo in mudou:
        v = getattr(rec, campo)
        for destino in espelho[campo]:
            vals[destino] = v if v not in ("",) else None
    with _env_da_empresa(env, *empresas) as e:
        p = e["core.parceiro"].browse([rec.parceiro_id])
        if not p:
            return
        token = _modo_automatico().set(True)
        try:
            p.write(vals)
        finally:
            _modo_automatico().reset(token)


def _depois_de_gravar(records, action) -> None:
    nome = getattr(records, "_name", "")
    if nome not in ("core.company", "core.user") or _tocando.get() or not records:
        return
    env = records.env
    if "parceiro_id" not in records._fields:                # módulo de clientes não instalado
        return
    mudou_tudo = getattr(records, "_touched", ())
    for rec in records:
        try:
            with env.conn.transaction():                    # ponto de retorno: falha aqui não desfaz o cadastro
                if action == "criado":
                    (garantir_da_empresa if nome == "core.company" else garantir_do_usuario)(env, rec)
                elif nome == "core.company":
                    garantir_da_empresa(env, rec)           # empresa que ficou sem (falha anterior) ganha agora
                    _acompanhar(env, rec, mudou_tudo, ESPELHO_EMPRESA, [rec.id])
                else:
                    garantir_do_usuario(env, rec)
                    _acompanhar(env, rec, mudou_tudo, ESPELHO_USUARIO, [rec.company_id])
        except Exception:  # noqa: BLE001 — o cadastro do usuário e da empresa nunca depende do parceiro
            log.warning("cadastro automático de %s %s não feito", nome, rec.id, exc_info=True)


def garantir(conn) -> dict:
    """Subida do sistema: quem já existia (inclusive o administrador da demonstração) sem parceiro ganha o cadastro."""
    from mooduo import db

    feitos = {"empresas": 0, "usuarios": 0, "falhas": 0}
    try:
        empresas = [r[0] for r in conn.execute("SELECT id FROM core_company WHERE parceiro_id IS NULL ORDER BY razao_social")]
        usuarios = [(r[0], r[1]) for r in conn.execute(
            "SELECT u.id, u.company_id FROM core_user u LEFT JOIN core_parceiro p ON p.id = u.parceiro_id "
            "WHERE u.parceiro_id IS NULL OR NOT p.eh_cliente ORDER BY u.nome")]   # sem parceiro, ou parceiro ainda só funcionário
    except Exception:  # noqa: BLE001 — banco sem a coluna (módulo de clientes não instalado)
        return feitos
    for cid in empresas:
        try:
            with db.env_transaction(conn, user_id=None, company_id=cid, company_ids=[cid]) as env:
                if garantir_da_empresa(env, env["core.company"].browse([cid])):
                    feitos["empresas"] += 1
        except Exception:  # noqa: BLE001
            feitos["falhas"] += 1
            log.warning("parceiro da empresa %s não criado", cid, exc_info=True)
    for uid, cid in usuarios:
        try:
            with db.env_transaction(conn, user_id=uid, company_id=cid, company_ids=[cid]) as env:
                if garantir_do_usuario(env, env["core.user"].browse([uid])):
                    feitos["usuarios"] += 1
        except Exception:  # noqa: BLE001
            feitos["falhas"] += 1
            log.warning("parceiro do usuário %s não criado", uid, exc_info=True)
    return feitos


if _depois_de_gravar not in post_write_hooks:
    post_write_hooks.append(_depois_de_gravar)
