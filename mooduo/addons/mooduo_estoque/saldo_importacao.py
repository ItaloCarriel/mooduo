"""Saldo inicial da importação de produtos; não representa compra, ajuste ou título."""
from __future__ import annotations

import re
import uuid
from decimal import Decimal

from mooduo import clock
from mooduo.addons.mooduo_core import segmentos
from mooduo.addons.mooduo_financeiro import regras_contabeis
from mooduo.orm import AccessError, Filter
from mooduo.orm.operacoes import modo_lab

ORIGEM = "saldo_inicial_importacao"


def disponivel(env):
    if modo_lab(env.conn):
        return False  # ainda não revisto: inclui custo e comparação de saldo histórico
    if env.company_id is None or not all(m in env for m in ("estoque.ponto", "estoque.movimento")):
        return False
    if "mooduo_estoque" in segmentos.desligados(env.conn, env.company_id):
        return False
    if "/estoque" in segmentos.prefixos_ocultos(env.conn):
        return False
    if not env.conn.execute(
        "SELECT 1 FROM mooduo_module_state WHERE name = 'mooduo_estoque' AND state = 'installed'"
    ).fetchone():
        return False
    return (env.acesso.pode("estoque.ponto", "read")
            and all(env.acesso.pode("estoque.movimento", p) for p in ("read", "create")))


def numero(texto, *, casas, inteiras, rotulo):
    valor = str(texto or "").strip()
    if not valor:
        return None
    sufixo = rf"[0-9]{{1,{casas}}}"
    if re.fullmatch(rf"[0-9]{{1,{inteiras}}}(?:[.,]{sufixo})?", valor):
        valor = valor.replace(",", ".")
    elif re.fullmatch(rf"[0-9]{{1,3}}(?:\.[0-9]{{3}})+,{sufixo}", valor):
        valor = valor.replace(".", "").replace(",", ".")
    else:
        raise ValueError(f"{rotulo}: use um número não negativo, com até {casas} casas decimais.")
    v = Decimal(valor)
    if v >= Decimal(10) ** inteiras:
        raise ValueError(f"{rotulo}: valor fora do limite.")
    return v


def produto_por_codigo(env, sku):
    if not sku:
        return None
    produtos = env["core.produto"]
    codigo = str(sku).strip().upper()
    local = produtos.search(Filter.and_(Filter.eq("sku", codigo), Filter.eq("company_id", env.company_id)), limit=1)
    if local:
        return local
    return produtos.search(Filter.and_(Filter.eq("sku", codigo), Filter.is_null("company_id")), limit=1) or None


def _deposito(env, valor):
    co = env["estoque.ponto"]
    nome = " ".join(valor.split())
    if not nome or len(nome) > 150:
        raise ValueError("Depósito: informe um nome de até 150 caracteres.")
    try:
        codigo = uuid.UUID(nome)
    except ValueError:
        codigo = None
    dominio = Filter.eq("company_id", env.company_id)
    if codigo:
        opcoes = list(co.search(Filter.and_(dominio, Filter.eq("id", codigo)), limit=1))
        if not opcoes:
            raise ValueError("Depósito: esse ID não está disponível na empresa ativa.")
    else:
        opcoes = list(co.search(dominio, limit=5001))
        if len(opcoes) > 5000:
            raise ValueError("Depósito: informe o ID para localizar o depósito entre mais de 5 mil cadastros.")
        opcoes = [p for p in opcoes if " ".join(p.nome.split()).casefold() == nome.casefold()]
    if len(opcoes) > 1:
        raise ValueError("Depósito: nome ambíguo na empresa ativa. Informe o ID correto.")
    if opcoes:
        if not opcoes[0].ativo:
            raise ValueError("Depósito: o cadastro com esse nome está inativo.")
        return opcoes[0], False
    return co.create({"nome": nome, "company_id": env.company_id}), True


def aplicar(env, produto, dados):
    if modo_lab(env.conn):
        raise AccessError("Importação de saldo inicial indisponível até a revisão das permissões.")
    qtd = numero(dados.get("_saldo_inicial"), casas=4, inteiras=12, rotulo="Saldo inicial")
    custo = numero(dados.get("_saldo_custo"), casas=6, inteiras=10, rotulo="Custo do saldo inicial")
    nome_ponto = dados.get("_saldo_deposito", "")
    if not nome_ponto:
        if qtd:
            raise ValueError("Informe o depósito da linha ou o depósito padrão para as linhas sem depósito.")
        return {}
    row = produto._records[0]
    if row.get("company_id") not in (None, env.company_id):
        raise ValueError("O produto não pertence à empresa ativa nem é compartilhado.")
    ponto, criado = _deposito(env, nome_ponto)
    efeitos = {"depositos_criados": int(criado)}
    if not qtd:
        return efeitos
    if not row.get("ativo") or row.get("controla_lote") or row.get("mao_de_obra") or regras_contabeis.tipo_sem_estoque(env, produto.id):
        raise ValueError("Saldo inicial: o produto está inativo, controla lote ou não é um item de estoque.")
    cid = env.company_id
    chave = uuid.uuid5(uuid.NAMESPACE_URL, f"mooduo:saldo-inicial:{cid}:{produto.id}:{ponto.id}")
    anterior = env.conn.execute(
        "SELECT quantidade, custo_unitario FROM estoque_movimento WHERE company_id=%s AND produto_id=%s "
        "AND ponto_id=%s AND origem=%s AND origem_id=%s",
        (cid, produto.id, ponto.id, ORIGEM, chave),
    ).fetchone()
    if anterior:
        if anterior != (qtd, custo or None):
            raise ValueError("Já existe saldo inicial diferente neste depósito. Use um ajuste de inventário para corrigir.")
        efeitos["saldos_repetidos"] = 1
        return efeitos
    if env.conn.execute(
        "SELECT 1 FROM estoque_movimento WHERE company_id=%s AND produto_id=%s AND ponto_id=%s LIMIT 1",
        (cid, produto.id, ponto.id),
    ).fetchone():
        raise ValueError("Já há movimento para o produto neste depósito. Use um ajuste de inventário.")
    env["estoque.movimento"]._registrar_movimento({
        "id": chave, "company_id": cid, "ponto_id": ponto.id, "produto_id": produto.id, "tipo": "entrada",
        "quantidade": qtd, "custo_unitario": custo or None, "origem": ORIGEM, "origem_id": chave,
        "usuario_id": env.user_id, "observacao": "Saldo inicial da importação de produtos", "criado_em": clock.now(),
    })
    efeitos["saldos_lancados"] = 1
    return efeitos
