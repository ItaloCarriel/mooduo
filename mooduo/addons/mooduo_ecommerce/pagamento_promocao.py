"""Classificação comercial explícita das opções de pagamento do checkout.

O desconto depende de todos os meios possíveis na opção. A modalidade
'a combinar' é uma condição comercial declarada pelo lojista, não a
confirmação de que recebeu dinheiro ou que o cliente já pagou.
"""
from __future__ import annotations

from decimal import Decimal

from . import pagamentos as P
from .servico import LojaErro, _rows
from .vinculo_comercial import _admin

ROTULOS = {"manual": "Pagamento combinado", "pix": "Pix", "cartao_credito": "Cartão de crédito"}


def _componentes(opcao):
    if opcao["tipo"] == "a_combinar":
        return ("manual",)
    if opcao["tipo"] not in {"infinitepay", "mercado_pago"}:
        return ()
    comps = tuple(opcao.get("componentes", ()))
    return comps if comps and set(comps) <= {"pix", "cartao_credito"} else ()


def _lock(env, opcao_id, *, exclusivo=False):
    # Inclusive quando não há linhas ainda: evita phantom de um vínculo novo.
    sufixo = "" if exclusivo else "_shared"
    env.conn.execute("SELECT pg_advisory_xact_lock" + sufixo + "(hashtextextended(%s,0))",
                     (f"ecommerce-pagamento-promocao:{env.company_id}:{opcao_id}",))


def opcoes(env):
    # R$ 1 é um valor admitido por ambos os gateways. Isto lista opções
    # configuradas, não afirma que a opção aceita o total de um pedido.
    return P.opcoes(env, Decimal(1))


def _opcao(env, opcao_id):
    return next((o for o in opcoes(env) if o["id"] == opcao_id), None)


def _mapeamentos(env, opcao_id, *, bloquear=False):
    return _rows(env, """SELECT v.componente,f.id,f.nome,f.tipo FROM ecommerce_pagamento_promocao v
        JOIN pgto_forma f ON f.id=v.forma_id AND f.company_id=v.company_id
        WHERE v.company_id=%s AND v.opcao_id=%s AND f.ativo"""
        + (" FOR SHARE OF v,f" if bloquear else ""), (env.company_id, opcao_id))


def formas(env, opcao, *, bloquear=False):
    if not opcao:
        return ()
    if bloquear:
        _lock(env, opcao["id"])
    componentes = _componentes(opcao)
    mapa = {r["componente"]: r for r in _mapeamentos(env, opcao["id"], bloquear=bloquear)}
    if not componentes or any(c not in mapa or (c != "manual" and mapa[c]["tipo"] != c) for c in componentes):
        return ()
    return tuple(sorted({str(mapa[c]["id"]) for c in componentes}))


def cotar(env, opcao_id, *, bloquear=False):
    if not opcao_id:
        return None, ()
    if bloquear:
        # Bloqueia a configuração usada para determinar os componentes reais
        # até a criação do checkout, além das formas ERP e do vínculo.
        from . import mercadopago, online

        if opcao_id == online.OPCAO:
            env.conn.execute("SELECT 1 FROM ecommerce_infinitepay_config WHERE company_id=%s FOR SHARE",
                             (env.company_id,)).fetchall()
        elif opcao_id in mercadopago.IDS:
            env.conn.execute("SELECT pg_advisory_xact_lock_shared(hashtextextended(%s,0))",
                             ("ecommerce-mp:" + str(env.company_id),))
            env.conn.execute("SELECT 1 FROM ecommerce_mp_config WHERE company_id=%s AND ativo FOR SHARE",
                             (env.company_id,)).fetchall()
        else:
            env.conn.execute("SELECT 1 FROM ecommerce_forma_pagamento WHERE company_id=%s AND id=%s FOR SHARE",
                             (env.company_id, opcao_id)).fetchall()
    opcao = _opcao(env, opcao_id)
    return opcao, formas(env, opcao, bloquear=bloquear)


def salvar(env, opcao_id, mapeamentos):
    _admin(env)
    _lock(env, opcao_id, exclusivo=True)
    opcao = _opcao(env, opcao_id)
    if not opcao:
        raise LojaErro("Selecione uma opção disponível nesta empresa.")
    componentes = _componentes(opcao)
    if not componentes or set(mapeamentos) != set(componentes):
        raise LojaErro("Informe somente os meios da opção selecionada.")
    for c, forma_id in mapeamentos.items():
        if forma_id is None:
            continue
        f = env.conn.execute("SELECT tipo FROM pgto_forma WHERE company_id=%s AND id=%s AND ativo FOR SHARE",
                             (env.company_id, forma_id)).fetchone()
        if not f or (c != "manual" and f[0] != c):
            raise LojaErro("Selecione uma forma ERP ativa e compatível desta empresa.")
    with env.conn.transaction():
        env.conn.execute("DELETE FROM ecommerce_pagamento_promocao WHERE company_id=%s AND opcao_id=%s",
                         (env.company_id, opcao_id))
        for c, forma_id in mapeamentos.items():
            if forma_id is not None:
                env.conn.execute("""INSERT INTO ecommerce_pagamento_promocao
                    (company_id,opcao_id,componente,forma_id) VALUES (%s,%s,%s,%s)""",
                    (env.company_id, opcao_id, c, forma_id))


def cadastros(env):
    _admin(env)
    linhas = []
    for opcao in opcoes(env):
        m = {r["componente"]: r for r in _mapeamentos(env, opcao["id"])}
        comps = _componentes(opcao)
        linhas.append({**opcao, "ativo": bool(formas(env, opcao)), "meios": ", ".join(ROTULOS[c] for c in comps),
                      "vinculos": ", ".join(m[c]["nome"] for c in comps if c in m) or "—"})
    return linhas


def ficha(env, opcao_id):
    _admin(env)
    opcao = _opcao(env, opcao_id)
    if not opcao:
        return None
    m = {r["componente"]: r["id"] for r in _mapeamentos(env, opcao_id)}
    candidatas = _rows(env, "SELECT id,nome,tipo FROM pgto_forma WHERE company_id=%s AND ativo ORDER BY nome,id",
                       (env.company_id,))
    return {**opcao, "componentes": [{"codigo": c, "nome": ROTULOS[c], "atual": m.get(c),
                                     "candidatas": [f for f in candidatas if c == "manual" or f["tipo"] == c]}
                                    for c in _componentes(opcao)]}
