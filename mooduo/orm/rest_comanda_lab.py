"""Estado e vínculos fiscais da comanda: fronteira nativa somente de laboratório."""

from contextvars import ContextVar
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from uuid import UUID

from .domain import Filter, compile_domain

from .env import AccessError
from .operacoes import modo_lab

CAMPOS = frozenset({"estado", "fechada_em", "motivo_cancelamento", "venda_id", "movimento_id"})
TAXA_MENSAGEM = "Taxa de serviço em revisão. Use a ação nativa de ajustar a taxa da comanda."
TOTAL_MENSAGEM = "Total da comanda em revisão. Use o recálculo nativo com acesso a todos os itens."
MENSAGEM = "Situação e vínculos da comanda em revisão. Use as ações nativas da comanda."
_cap = ContextVar("rest_comanda_lab_autorizacao", default=None)
_cap_andamento = ContextVar("rest_item_lab_andamento", default=None)
_cap_transferencia = ContextVar("rest_item_lab_transferencia", default=None)


ESCOPO = "Use uma comanda aberta e acessível da empresa ativa."
ANDAMENTO = "Não é permitido forjar ou reiniciar o andamento do item. Use as ações nativas da comanda."
TRANSFERENCIA = "Transferência de itens em revisão. Use a divisão de conta ou junção nativa."
SNAPSHOT_ITEM = frozenset({"item_id", "quantidade", "preco_unitario", "subtotal", "modificadores", "origem"})
SNAPSHOT_MENSAGEM = "Não altere os valores do item já lançado. Confira o pedido e use o cancelamento nativo."


def _empresa(env, vals):
    cid = env.company_id
    if not cid or cid not in env.company_ids or str(vals.get("company_id", cid)) != str(cid):
        raise AccessError(ESCOPO)
    return cid


def validar_criacao(model, vals):
    if not modo_lab(model.env.conn):
        return
    _empresa(model.env, vals)
    if (vals.get("estado", "aberta") != "aberta"
            or any(vals.get(k) is not None for k in CAMPOS - {"estado"})):
        raise AccessError(MENSAGEM)
    # A comanda nasce sem saldo pré-fixado. O valor é apurado pelo
    # serviço a partir das linhas; não aceite um valor fornecido no
    # cadastro nem outro valor injetado após hooks ou preparação.
    try:
        zero = Decimal(str(vals.get("total", 0))).is_zero()
    except (InvalidOperation, TypeError, ValueError):
        zero = False
    if not zero:
        raise AccessError("Total da comanda deve iniciar em zero. Lance os itens para calcular a conta.")
    if vals.get("taxa_servico_pct") is not None:
        raise AccessError(TAXA_MENSAGEM)


def _pais(model, rows):
    env = model.env
    pai = env["rest.comanda"]
    ids = set()
    for row in rows:
        _empresa(env, row)
        try:
            ids.add(UUID(str(row.get("comanda_id"))))
        except (ValueError, TypeError) as exc:
            raise AccessError(ESCOPO) from exc
    # Mesmo ordenamento do fechamento/junção: primeiro pais, depois filhos.
    for oid in sorted(ids):
        dom = Filter.and_(pai._regra_final("read"), pai._base_domain(),
                          Filter.eq("id", oid), Filter.eq("company_id", env.company_id),
                          Filter.eq("estado", "aberta"))
        where, params = compile_domain(dom, pai._column_types())
        if not env.conn.execute("SELECT t.id FROM rest_comanda t WHERE " + where +
                                " FOR UPDATE OF t", params).fetchone():
            raise AccessError(ESCOPO)
    return ids


def validar_itens_criacao(model, rows):
    if modo_lab(model.env.conn):
        for oid in sorted(_pais(model, rows)):
            _sem_pagamento_ativo_id(model.env, oid)
        for row in rows:
            if (row.get("estado", "novo") != "novo"
                    or row.get("enviado_em") is not None
                    or row.get("motivo_cancelamento") is not None):
                raise AccessError(ANDAMENTO)


def validar_itens_mutacao(model, vals, perm, fase=None):
    if not modo_lab(model.env.conn):
        return
    env = model.env
    env.acesso.exigir(model._name, perm)
    _empresa(env, vals)
    # Preço, quantidade, complementos e origem são um snapshot do pedido
    # lançado. Não há ação nativa que os reescreva; a correção do pedido
    # cancela a linha e lança outra. Conferir também as fases após hooks.
    if SNAPSHOT_ITEM.intersection(vals):
        raise AccessError(SNAPSHOT_MENSAGEM)
    transferencia = _cap_transferencia.get()
    transferindo = transferencia is not None and transferencia[0] is env and transferencia[1] == tuple(model.ids)
    if "comanda_id" in vals or transferindo:
        if (not transferindo or perm != "write" or transferencia[2] != vals
                or transferencia[3] != fase):
            raise AccessError(TRANSFERENCIA)
    consulta = """SELECT id,company_id,comanda_id,estado FROM rest_comanda_item
        WHERE id=ANY(%s::uuid[]) ORDER BY id"""
    origens = env.conn.execute(consulta, (model.ids,)).fetchall()
    if len(origens) != len(model.ids):
        raise AccessError(ESCOPO)
    rows = [dict(company_id=cid, comanda_id=oid) for _, cid, oid, _ in origens]
    _pais(model, rows + [{**r, **vals} for r in rows])
    model._travar_regra_mutacao_lab(perm)
    if env.conn.execute(consulta, (model.ids,)).fetchall() != origens:
        # Alteração concorrente antes da trava: não operar sobre outra origem.
        raise AccessError(ESCOPO)
    if transferindo:
        if any(oid != transferencia[4] for _, _, oid, _ in origens):
            raise AccessError(TRANSFERENCIA)
        _cap_transferencia.set((*transferencia[:3], fase + 1, transferencia[4]))
    cap = _cap_andamento.get()
    vinculado = cap is not None and cap[0] is env and cap[1] == tuple(model.ids)
    if (vals.get("estado") in ("enviado", "preparando", "pronto", "entregue", "cancelado")
            or {"enviado_em", "motivo_cancelamento"}.intersection(vals) or vinculado):
        if (not vinculado or perm != "write" or cap[2] != vals or cap[3] != fase
                or any(origem not in cap[4] for _, _, _, origem in origens)):
            raise AccessError(ANDAMENTO)
        _cap_andamento.set((*cap[:3], fase + 1, cap[4]))
    if "estado" in vals:
        destino = vals["estado"]
        for _, _, _, origem in origens:
            # Nenhuma ação nativa retorna à fila inicial ou reativa um
            # cancelamento. A entrega pode ser cancelada pela ação legítima,
            # mas não voltar diretamente ao preparo. Todos os avanços e
            # cancelamentos passam pela capacidade nativa acima.
            if ((destino == "novo" and origem != "novo")
                    or (origem == "cancelado" and destino != "cancelado")
                    or (origem == "entregue" and destino not in ("entregue", "cancelado"))):
                raise AccessError(ANDAMENTO)


def enviar_item(env, linha, agora):
    """Envio nativo: só um item novo, com hora fornecida pelo serviço."""
    vals = {"estado": "enviado", "enviado_em": agora}
    if not modo_lab(env.conn):
        return linha.write(vals)
    if linha.env is not env or len(linha.ids) != 1 or agora is None:
        raise AccessError(ANDAMENTO)
    with env.conn.transaction():
        validar_itens_mutacao(linha, {}, "write")
        atual = env["rest.comanda_item"].browse(linha.ids)
        if not atual or atual.estado != "novo" or atual.enviado_em is not None:
            raise AccessError(ANDAMENTO)
        marker = _cap_andamento.set((env, tuple(atual.ids), vals, 0, ("novo",)))
        try:
            atual.write(dict(vals))
            if _cap_andamento.get()[3] != 4:
                raise AccessError(ANDAMENTO)
        finally:
            _cap_andamento.reset(marker)
        return atual


def mover_andamento(env, linha, acao):
    """Transição nativa da cozinha; ACL, origem e payload verificados sob trava."""
    acoes = {
        "iniciar": (("enviado",), "preparando"),
        "pronto": (("enviado", "preparando"), "pronto"),
        "voltar": (("pronto",), "preparando"),
        "entregar": (("pronto",), "entregue"),
    }
    if acao not in acoes:
        raise AccessError(ANDAMENTO)
    origens, destino = acoes[acao]
    vals = {"estado": destino}
    if not modo_lab(env.conn):
        return linha.write(vals)
    if linha.env is not env or len(linha.ids) != 1:
        raise AccessError(ANDAMENTO)
    with env.conn.transaction():
        validar_itens_mutacao(linha, {}, "write")
        atual = env["rest.comanda_item"].browse(linha.ids)
        if not atual or atual.estado not in origens or atual.enviado_em is None:
            raise AccessError(ANDAMENTO)
        marker = _cap_andamento.set((env, tuple(atual.ids), vals, 0, origens))
        try:
            atual.write(dict(vals))
            if _cap_andamento.get()[3] != 4:
                raise AccessError(ANDAMENTO)
        finally:
            _cap_andamento.reset(marker)
        return atual


def entregar_item_marketplace(env, pedido, linha):
    """Entrega externa após a transição do pedido pelo serviço nativo."""
    vals = {"estado": "entregue"}
    if not modo_lab(env.conn):
        return linha.write(vals)
    if (pedido.env is not env or pedido._name != "rest.ifood_pedido" or len(pedido.ids) != 1
            or linha.env is not env or linha._name != "rest.comanda_item" or len(linha.ids) != 1):
        raise AccessError(ANDAMENTO)
    origens = ("novo", "enviado", "preparando", "pronto")
    with env.conn.transaction():
        env.acesso.exigir("rest.ifood_pedido", "write")
        pedido._travar_regra_mutacao_lab("write")
        p = env["rest.ifood_pedido"].browse(pedido.ids)
        if (not p or p.company_id != env.company_id or not p.comanda_id
                or p.canal not in ("ifood", "dmuch")
                or p.estado not in ("DISPATCHED", "CONCLUDED")):
            raise AccessError(ANDAMENTO)
        validar_itens_mutacao(linha, {}, "write")
        atual = env["rest.comanda_item"].browse(linha.ids)
        if not atual or atual.comanda_id != p.comanda_id or atual.estado not in origens:
            raise AccessError(ANDAMENTO)
        marker = _cap_andamento.set((env, tuple(atual.ids), vals, 0, origens))
        try:
            atual.write(dict(vals))
            if _cap_andamento.get()[3] != 4:
                raise AccessError(ANDAMENTO)
        finally:
            _cap_andamento.reset(marker)
        return atual


def _gravar_cancelamento(env, atual, motivo, origens):
    if not atual or atual.estado not in origens:
        raise AccessError(ANDAMENTO)
    vals = {"estado": "cancelado", "motivo_cancelamento": motivo}
    marker = _cap_andamento.set((env, tuple(atual.ids), vals, 0, origens))
    try:
        atual.write(dict(vals))
        if _cap_andamento.get()[3] != 4:
            raise AccessError(ANDAMENTO)
    finally:
        _cap_andamento.reset(marker)
    return atual


def cancelar_item_nativo(env, linha, motivo, *, gerente=False):
    """Preserva a política da rota: preparo só com administrador e motivo."""
    motivo = (motivo or "").strip() or None
    if not modo_lab(env.conn):
        return linha.write({"estado": "cancelado", "motivo_cancelamento": motivo})
    if linha.env is not env or linha._name != "rest.comanda_item" or len(linha.ids) != 1:
        raise AccessError(ANDAMENTO)
    with env.conn.transaction():
        c = travar(env, env["rest.comanda"].browse([linha.comanda_id]))
        sem_pagamento_ativo(env, c)
        validar_itens_mutacao(linha, {}, "write")
        atual = env["rest.comanda_item"].browse(linha.ids)
        if not atual or atual.comanda_id != c.id:
            raise AccessError(ANDAMENTO)
        origens = ("novo", "enviado")
        if atual.estado not in origens:
            admin = env.user_id is None or bool(env.conn.execute(
                "SELECT 1 FROM core_user WHERE id=%s AND ativo AND is_admin",
                (env.user_id,)).fetchone())
            if not gerente or not admin or not motivo:
                raise AccessError(ANDAMENTO)
            origens += ("preparando", "pronto", "entregue")
        return _gravar_cancelamento(env, atual, motivo, origens)


def cancelar_item_marketplace(env, pedido, linha, motivo):
    """Somente pedido cancelado e vinculado, após conciliação dos pagamentos."""
    if not modo_lab(env.conn):
        return linha.write({"estado": "cancelado", "motivo_cancelamento": motivo})
    if (pedido.env is not env or pedido._name != "rest.ifood_pedido" or len(pedido.ids) != 1
            or linha.env is not env or linha._name != "rest.comanda_item" or len(linha.ids) != 1
            or not str(motivo or "").strip()):
        raise AccessError(ANDAMENTO)
    with env.conn.transaction():
        env.acesso.exigir("rest.ifood_pedido", "write")
        pedido._travar_regra_mutacao_lab("write")
        p = env["rest.ifood_pedido"].browse(pedido.ids)
        if (not p or p.company_id != env.company_id or not p.comanda_id
                or p.canal not in ("ifood", "dmuch") or p.estado != "CANCELLED"):
            raise AccessError(ANDAMENTO)
        c = travar(env, env["rest.comanda"].browse([p.comanda_id]))
        sem_pagamento_ativo(env, c)
        validar_itens_mutacao(linha, {}, "write")
        atual = env["rest.comanda_item"].browse(linha.ids)
        if not atual or atual.comanda_id != c.id:
            raise AccessError(ANDAMENTO)
        return _gravar_cancelamento(env, atual, motivo, ("novo", "enviado", "preparando", "pronto", "entregue"))


def validar_mutacao(model, vals, fase):
    if not modo_lab(model.env.conn):
        return
    cid = _empresa(model.env, vals)
    model._travar_regra_mutacao_lab("write")
    if model.env.conn.execute("""SELECT count(*) FROM rest_comanda
        WHERE id=ANY(%s::uuid[]) AND company_id=%s""",
                              (model.ids, cid)).fetchone()[0] != len(model.ids):
        raise AccessError(ESCOPO)
    cap = _cap.get()
    vinculado = cap is not None and cap[0] is model.env and cap[1] == tuple(model.ids)
    if not CAMPOS.intersection(vals) and not {"total", "taxa_servico_pct"}.intersection(vals) and not vinculado:
        return
    if not vinculado or cap[2] != vals or cap[3] != fase:
        if CAMPOS.intersection(vals):
            raise AccessError(MENSAGEM)
        if "total" in vals:
            raise AccessError(TOTAL_MENSAGEM)
        if "taxa_servico_pct" in vals:
            raise AccessError(TAXA_MENSAGEM)
        raise AccessError(MENSAGEM)
    _cap.set((*cap[:3], fase + 1))


def travar(env, comanda):
    """ACL/record rule sob trava; uma comanda aberta da empresa ativa."""
    if not modo_lab(env.conn):
        return comanda
    if len(comanda.ids) != 1 or comanda.env is not env:
        raise AccessError(MENSAGEM)
    env.acesso.exigir("rest.comanda", "write")
    comanda._travar_regra_mutacao_lab("write")
    atual = env["rest.comanda"].browse(comanda.ids)
    if (not atual or atual.company_id != env.company_id or atual.estado != "aberta"
            or atual.venda_id or atual.movimento_id):
        raise AccessError(MENSAGEM)
    # Após travar o pai, estabilize as linhas existentes antes de o fluxo
    # nativo consultar ou alterar seus estados. Novas linhas que precisam
    # da FK esperam pela trava do pai.
    for tabela in ("rest_pagamento", "rest_comanda_item"):
        env.conn.execute(f"""SELECT id FROM {tabela} WHERE company_id=%s AND comanda_id=%s
            ORDER BY id FOR UPDATE""", (env.company_id, atual.id)).fetchall()
    return atual


def sem_pagamento_ativo(env, comanda):
    if modo_lab(env.conn):
        _sem_pagamento_ativo_id(env, comanda.id)


def _sem_pagamento_ativo_id(env, oid):
    if env.conn.execute("""SELECT 1 FROM rest_pagamento WHERE company_id=%s AND comanda_id=%s
            AND estado<>'cancelado' ORDER BY id LIMIT 1 FOR UPDATE""", (env.company_id, oid)).fetchone():
        raise AccessError("Pagamento da comanda em revisão. Não cobre novamente; confira o pagamento com o responsável.")


def travar_transferencia(env, origem, destino):
    """Ambos os pais antes dos filhos, com autoridade e pagamentos conferidos."""
    if origem.env is not env or destino.env is not env or origem.id == destino.id:
        raise AccessError(TRANSFERENCIA)
    _pais(env["rest.comanda_item"], [
        {"comanda_id": origem.id}, {"comanda_id": destino.id},
    ])
    travadas = {c.id: travar(env, c) for c in sorted((origem, destino), key=lambda c: c.id)}
    for c in travadas.values():
        sem_pagamento_ativo(env, c)
    return travadas[origem.id], travadas[destino.id]


def transferir_itens(env, origem, destino, linhas, *, juntar=False):
    """Capacidade descartável para a seleção nativa estabilizada sob trava."""
    if not modo_lab(env.conn):
        for linha in linhas:
            linha.write({"comanda_id": destino.id})
        return
    with env.conn.transaction():
        origem, destino = travar_transferencia(env, origem, destino)
        ids = [linha.id for linha in linhas]
        if any(linha.env is not env or linha._name != "rest.comanda_item" for linha in linhas):
            raise AccessError(TRANSFERENCIA)
        if juntar:
            # Não encerrar uma conta deixando itens históricos invisíveis
            # ou além do limite da busca nativa na origem.
            todos = env.conn.execute("""SELECT id FROM rest_comanda_item
                WHERE company_id=%s AND comanda_id=%s""", (env.company_id, origem.id)).fetchall()
            if {r[0] for r in todos} != set(ids):
                raise AccessError(TRANSFERENCIA)
        for oid in ids:
            linha = env["rest.comanda_item"].browse([oid])
            if not linha or linha.comanda_id != origem.id or (not juntar and linha.estado == "cancelado"):
                raise AccessError(TRANSFERENCIA)
            vals = {"comanda_id": destino.id}
            marker = _cap_transferencia.set((env, tuple(linha.ids), vals, 0, origem.id))
            try:
                linha.write(dict(vals))
                if _cap_transferencia.get()[3] != 4:
                    raise AccessError(TRANSFERENCIA)
            finally:
                _cap_transferencia.reset(marker)


class TaxaComPagamento(AccessError):
    """Uma comanda com pagamento ativo não pode mudar a taxa."""


def definir_taxa_nativa(env, comanda, pct):
    """Capacidade descartável: somente taxa válida antes de receber."""
    if not modo_lab(env.conn):
        raise AccessError(TAXA_MENSAGEM)
    try:
        pct = Decimal(str(pct))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise AccessError(TAXA_MENSAGEM) from exc
    if not pct.is_finite() or not 0 <= pct <= 30:
        raise AccessError(TAXA_MENSAGEM)
    with env.conn.transaction():
        c = travar(env, comanda)
        # A ação anterior consultava o modelo de pagamentos com ACL de
        # leitura. A consulta integral não concede esse direito ao garçom.
        env.acesso.exigir("rest.pagamento", "read")
        try:
            sem_pagamento_ativo(env, c)
        except AccessError as exc:
            raise TaxaComPagamento("A conta já tem pagamento. Cancele-os para mudar a taxa.") from exc
        vals = {"taxa_servico_pct": pct.quantize(Decimal("0.01"), ROUND_HALF_UP)}
        marker = _cap.set((env, tuple(c.ids), vals, 0))
        try:
            c.write(dict(vals))
            if _cap.get()[3] != 4:
                raise AccessError(TAXA_MENSAGEM)
        finally:
            _cap.reset(marker)
        return c


def recalcular_total(env, comanda):
    """Subtotal integral e autorizado, somente da comanda aberta sob trava."""
    with env.conn.transaction():
        c = travar(env, comanda)
        itens = env["rest.comanda_item"]
        where, params = compile_domain(
            Filter.and_(itens._regra_final("read"), itens._base_domain()),
            itens._column_types(),
        )
        # Não truncar em 2000 registros nem calcular sobre um subconjunto
        # visível. O total de itens ocultos não sai desta consulta.
        n, visiveis, subtotal = env.conn.execute(
            "SELECT count(*), count(*) FILTER (WHERE " + where + "), "
            "coalesce(sum(t.subtotal) FILTER (WHERE " + where + "), 0) "
            "FROM rest_comanda_item t WHERE t.company_id=%s AND t.comanda_id=%s "
            "AND t.estado<>'cancelado'",
            (*params, *params, env.company_id, c.id),
        ).fetchone()
        if n != visiveis:
            raise AccessError(TOTAL_MENSAGEM)
        total = Decimal(str(subtotal)).quantize(Decimal("0.01"), ROUND_HALF_UP)
        vals = {"total": total}
        marker = _cap.set((env, tuple(c.ids), vals, 0))
        try:
            c.write(dict(vals))
            if _cap.get()[3] != 4:
                raise AccessError(TOTAL_MENSAGEM)
        finally:
            _cap.reset(marker)
        return total


def encerrar(env, comanda, vals):
    """Capacidade exata, descartável; somente cancelamento sem recebimentos ou fechamento zero."""
    if not modo_lab(env.conn):
        return comanda.write(vals)
    with env.conn.transaction():
        c = travar(env, comanda)
        sem_pagamento_ativo(env, c)
        itens = env.conn.execute("""SELECT estado,subtotal FROM rest_comanda_item
            WHERE company_id=%s AND comanda_id=%s AND estado<>'cancelado' ORDER BY id FOR UPDATE""",
                                  (env.company_id, c.id)).fetchall()
        if vals.get("estado") == "cancelada":
            if (set(vals) != {"estado", "motivo_cancelamento", "total"}
                    or not str(vals["motivo_cancelamento"] or "").strip()
                    or Decimal(str(vals["total"])) != 0 or itens):
                raise AccessError(MENSAGEM)
        elif vals.get("estado") == "fechada":
            if (set(vals) != {"estado", "fechada_em"} or not vals["fechada_em"]
                    or not itens or Decimal(str(c.total)) != 0
                    or any(estado != "entregue" or Decimal(str(subtotal)) != 0 for estado, subtotal in itens)):
                raise AccessError(MENSAGEM)
        else:
            raise AccessError(MENSAGEM)
        marker = _cap.set((env, tuple(c.ids), dict(vals), 0))
        try:
            c.write(vals)
            if _cap.get()[3] != 4:
                raise AccessError(MENSAGEM)
        finally:
            _cap.reset(marker)
        return c
