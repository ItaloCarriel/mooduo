"""Regras da interface administrativa, sem mudar os fluxos autônomos do ORM."""

from __future__ import annotations

from ..addons.mooduo_core.usuario_padrao import parceiro_do_usuario
from ..orm import registry


def _valor(vals, rec, campo):
    return vals[campo] if campo in vals else getattr(rec, campo, None)


def _rascunho(rec):
    return rec is None or rec.estado == "rascunho"


def _cadastro_parceiro(env, pid, empresa):
    if not pid:
        return None
    p = env["core.parceiro"].browse([pid])
    if not p or (p.company_id and str(p.company_id) != str(empresa) and not p.shared):
        return None
    return p


def _parceiro_operador(env, empresa):
    if env.user_id is None:
        return
    row = env.conn.execute("SELECT parceiro_id FROM core_user WHERE id = %s", (env.user_id,)).fetchone()
    p = _cadastro_parceiro(env, row[0] if row else None, empresa)
    if p is None or not p.ativo:
        raise ValueError(
            "Seu usuário precisa estar vinculado a um parceiro ativo desta empresa "
            "ou compartilhado. Peça a um administrador para ajustar em Configurações → Usuários."
        )


def _pagamento(env, mid, modelo, empresa, rotulo):
    if not mid:
        raise ValueError(f"Informe a {rotulo}.")
    m = env[modelo].browse([mid])
    if not m or not m.ativo or str(m.company_id) != str(empresa):
        raise ValueError(f"Selecione uma {rotulo} ativa desta empresa.")


def limpar_pedido_venda(env, vals, rec=None):
    if not _rascunho(rec):
        return vals
    empresa = getattr(rec, "company_id", None) or env.company_id
    _parceiro_operador(env, empresa)
    _pagamento(env, _valor(vals, rec, "forma_pagamento_id"), "pgto.forma", empresa, "forma de pagamento")
    vendedor = _valor(vals, rec, "vendedor_id")
    if not vendedor:
        vendedor = parceiro_do_usuario(env if empresa == env.company_id else env.with_company(empresa))
        if not vendedor:
            raise ValueError(
                "Informe o vendedor. Para preenchê-lo automaticamente, marque o parceiro "
                "vinculado ao seu usuário como Funcionário e Vendedor."
            )
        vals["vendedor_id"] = vendedor
    p = _cadastro_parceiro(env, vendedor, empresa)
    if p is None or not (p.ativo and p.eh_funcionario and p.eh_vendedor):
        raise ValueError("Selecione um vendedor ativo da empresa ou compartilhado, cadastrado como funcionário.")
    return vals


def validar_confirmacao_venda(env, rec):
    vals = limpar_pedido_venda(env, {}, rec)
    if vals:
        rec.write(vals)


def limpar_fatura_cliente(env, vals, rec=None):
    if _rascunho(rec) and _valor(vals, rec, "tipo") == "venda":
        empresa = getattr(rec, "company_id", None) or env.company_id
        _parceiro_operador(env, empresa)
        _pagamento(env, _valor(vals, rec, "condicao_id"), "pgto.condicao", empresa, "condição de pagamento")
    return vals


def limpar_usuario_interno(env, vals, rec=None):
    if "core.parceiro" not in env or "parceiro_id" not in registry.get("core.user")._fields:
        return vals
    pid = _valor(vals, rec, "parceiro_id")
    if not pid:
        raise ValueError("O usuário precisa estar vinculado a um parceiro. Preencha o campo Parceiro.")
    empresa = _valor(vals, rec, "company_id") or env.company_id
    permitidas = _valor(vals, rec, "company_ids")
    if permitidas and str(empresa) not in {str(cid) for cid in permitidas}:
        raise ValueError("Empresa padrão: precisa ser uma das empresas permitidas.")
    p = _cadastro_parceiro(env, pid, empresa)
    parceiro_anterior = getattr(rec, "parceiro_id", None)
    if p is None or (not p.ativo and str(pid) != str(parceiro_anterior)):
        raise ValueError("Selecione um parceiro ativo da empresa padrão do usuário ou compartilhado.")
    outro = env.conn.execute(
        "SELECT id FROM core_user WHERE parceiro_id = %s", (pid,)
    ).fetchone()
    if outro and str(outro[0]) != str(getattr(rec, "id", None)):
        raise ValueError("Este parceiro já está vinculado a outro usuário. Selecione outro cadastro.")
    return vals
