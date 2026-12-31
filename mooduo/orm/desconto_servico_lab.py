"""Autoridade de descontos na origem da OS, apenas no laboratório.

Não concede autorização de recebimento, venda, fatura, sincronização ou
movimentação. Não usa contexto sistema como prova da concessão.
"""
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP, localcontext
from uuid import UUID

from .desconto_pedido_lab import percentual
from .env import AccessError
from .operacoes import desconto_servico_parcial_no_lab, modo_lab

ORDEM = "svc.ordem"
ITEM = "svc.item"
CAB = {"peca": "desconto_peca", "servico": "desconto_servico"}
CAMPOS_ORDEM = frozenset({*CAB.values(), "company_id", "item_ids"})
CAMPOS_ITEM = frozenset({"desconto", "ordem_id", "tipo", "produto_id", "codigo", "company_id",
                        "quantidade", "preco_unitario"})
_NEGADO = "Você não tem permissão para aumentar o desconto da ordem de serviço."
_MOVER = "Não é permitido mover ou reclassificar item/OS com desconto neste laboratório."
_FECHADA = "A OS fechada ou cancelada não aceita alteração de desconto."


def ativo(model):
    return model._name in (ORDEM, ITEM) and modo_lab(model.env.conn)


def _direito(env):
    return bool(env.user_id and not env.acesso._sistema and desconto_servico_parcial_no_lab(env))


def _id(valor):
    if valor is None:
        raise AccessError(_MOVER)
    return valor if isinstance(valor, UUID) else UUID(str(valor))


def _tipo(valor):
    if valor not in CAB:
        raise ValueError("Informe o tipo de item da OS (peça ou serviço).")
    return valor


def _cab(pai, tipo):
    return percentual(getattr(pai, CAB[_tipo(tipo)]))


def _cabs(pai):
    return tuple(_cab(pai, tipo) for tipo in CAB)


def autorizar_item(antes, depois, cab_antes, cab_depois, mudou, empresa, direito):
    antes, depois = percentual(antes), percentual(depois)
    cab_antes, cab_depois = percentual(cab_antes), percentual(cab_depois)
    if mudou and any((antes, depois, cab_antes, cab_depois)):
        raise AccessError(_MOVER)
    if depois > antes and (not empresa or not direito):
        raise AccessError(_NEGADO)
    return depois > antes


def _valores_desconto(qtd, preco, desc, header):
    """Valores nominais do abatimento, antes e após arredondamento da linha.

    Não é uma autorização de preço nem cálculo de faturamento. A escala
    acompanha svc_item (16,4; 18,6; 8,4); evita ignorar aumento pequeno
    que seria arredondado para cima no banco.
    """
    from mooduo.addons.mooduo_core.desconto import desconto_efetivo

    with localcontext() as ctx:
        ctx.prec = 64

        def base(v):
            try:
                d = Decimal(str(v if v not in (None, "") else 0).replace(",", "."))
                if not d.is_finite() or not 0 <= d < Decimal("1e12"):
                    raise ValueError("Informe quantidade e valor unitário não negativos e válidos.")
                return d
            except InvalidOperation as exc:
                raise ValueError("Informe quantidade e valor unitário válidos.") from exc

        d, h = percentual(desc), percentual(header)
        if not (d or h):
            return Decimal(0), Decimal(0)
        q, p = base(qtd), base(preco)
        bruto = q * p * desconto_efetivo(d, h) / 100
        persistido = (q.quantize(Decimal("0.0001"), ROUND_HALF_UP)
                      * p.quantize(Decimal("0.000001"), ROUND_HALF_UP)
                      * desconto_efetivo(d.quantize(Decimal("0.0001"), ROUND_HALF_UP),
                                        h.quantize(Decimal("0.0001"), ROUND_HALF_UP)) / 100)
        return bruto, persistido


def autorizar_base(antes, depois, empresa, direito):
    aumentou = any(d > a for a, d in zip(antes, depois, strict=True))
    if aumentou and not (empresa and direito):
        raise AccessError(_NEGADO)
    return aumentou


def _limite(env, tipo, antes, depois, cab_antigo, cab_novo):
    from mooduo.addons.mooduo_core.desconto import checar_limite_desconto, desconto_efetivo
    from mooduo.addons.mooduo_service.servico import OsErro, _teto

    efetivo = desconto_efetivo(depois, cab_novo)
    anterior = desconto_efetivo(antes, cab_antigo)
    teto = _teto(env, _tipo(tipo))
    if efetivo > teto:
        raise OsErro(f"O desconto efetivo passa do máximo configurado ({teto}%).")
    checar_limite_desconto(env, efetivo, anterior=anterior)


def _pais(env, ids):
    env.acesso.exigir(ORDEM, "read")
    env.acesso.exigir(ORDEM, "write")
    pais = env[ORDEM].browse(sorted(ids, key=str))
    if set(pais.ids) != ids:
        raise AccessError(_MOVER)
    pais._travar_regra_mutacao_lab("write")
    por_id = {r.id: r for r in env[ORDEM].browse(pais.ids)}
    if set(por_id) != ids:
        raise AccessError(_MOVER)
    return por_id


def _aberta(pai):
    if pai.estado != "aberta":
        raise AccessError(_FECHADA)


def conferir_subtotal(vals, item=None):
    """Não aceite um total avulso produzido por uma escrita ou hook interno.

    Use a fórmula nativa com os dados efetivos da linha relida. Não altera
    a política de preço/comissão, nem constitui prova do total fiscal.
    """
    if item is not None and not {"quantidade", "preco_unitario", "desconto", "subtotal"} & vals.keys():
        return
    from mooduo.addons.mooduo_service.servico import _subtotal_item

    def valor(campo):
        return vals.get(campo, getattr(item, campo) if item is not None else 0)

    qtd, preco, desc = valor("quantidade"), valor("preco_unitario"), percentual(valor("desconto"))
    erro_total = "O total do item deve ser calculado pela quantidade, valor e desconto."
    try:
        with localcontext() as ctx:
            ctx.prec = 64
            q, p = Decimal(str(qtd or 0)), Decimal(str(preco or 0))
            if not q.is_finite() or not p.is_finite():
                raise ValueError(erro_total)
            esperado = _subtotal_item(q, p, desc)
            informado = Decimal(str(valor("subtotal")))
            # O hook nativo calcula antes de o PostgreSQL arredondar cada
            # numeric. Não permita gravar um subtotal que estará incorreto
            # após esse arredondamento. Não ajuste silenciosamente o preço.
            esperado_db = _subtotal_item(
                q.quantize(Decimal("0.0001"), ROUND_HALF_UP),
                p.quantize(Decimal("0.000001"), ROUND_HALF_UP),
                desc.quantize(Decimal("0.0001"), ROUND_HALF_UP))
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(erro_total) from exc
    if not informado.is_finite() or informado != esperado:
        raise ValueError(erro_total)
    if informado != esperado_db:
        raise ValueError("Revise as casas decimais de quantidade, valor unitário e desconto: "
                         "o arredondamento do banco altera o total do item.")


def validar_criacao(model, rows, *, preparado=False):
    if not ativo(model):
        return
    env = model.env
    if model._name == ORDEM:
        for row in rows:
            from .cancelar_servico_lab import validar_criacao_aberta

            validar_criacao_aberta(env, row)
            empresa = _id(row.get("company_id", env.company_id))
            for tipo, campo in CAB.items():
                desc = percentual(row.get(campo, 0))
                if desc:
                    if empresa != env.company_id or not _direito(env):
                        raise AccessError(_NEGADO)
                    _limite(env, tipo, 0, 0, 0, desc)
        return
    # Autoridade positiva antes dos hooks; depois deles, valide o tipo
    # efetivamente derivado do cadastro e a empresa/teto real do pai.
    positivos = [(row, percentual(row.get("desconto", 0))) for row in rows]
    if not preparado:
        if any(desc for _, desc in positivos) and not _direito(env):
            raise AccessError(_NEGADO)
        # Pai antes de qualquer hook de valores. A linha pode derivar o tipo.
        pais = _pais(env, {_id(row.get("ordem_id")) for row, _ in positivos})
        for pai in pais.values():
            _aberta(pai)
        return
    pais = _pais(env, {_id(row.get("ordem_id")) for row, _ in positivos})
    for row, desc in positivos:
        pai = pais[_id(row["ordem_id"])]
        _aberta(pai)
        empresa = _id(row.get("company_id", env.company_id))
        tipo = _tipo(row.get("tipo", "peca"))
        header = _cab(pai, tipo)
        # Nova linha sob cabeçalho com desconto também concede abatimento.
        if (desc or header) and (empresa != env.company_id or pai.company_id != empresa or not _direito(env)):
            raise AccessError(_NEGADO)
        if pai.company_id != empresa:
            raise AccessError(_MOVER)
        _limite(env, tipo, 0, desc, 0, header)
        conferir_subtotal(row)


def _ordens(model, vals):
    env = model.env
    atuais = model.browse(model.ids)
    if set(atuais.ids) != set(model.ids):
        raise AccessError(_NEGADO)
    pais = _pais(env, set(atuais.ids))
    for pai in pais.values():
        _aberta(pai)
        nova_empresa = _id(vals.get("company_id", pai.company_id))
        antigas = _cabs(pai)
        novas = tuple(percentual(vals.get(campo, getattr(pai, campo))) for campo in CAB.values())
        # Todos os itens visíveis do mesmo pai são considerados sob o lock.
        maximos = {tipo: Decimal(0) for tipo in CAB}
        for tipo, desc in env.conn.execute(
                "SELECT tipo,COALESCE(max(desconto),0) FROM svc_item WHERE company_id=%s AND ordem_id=%s GROUP BY tipo",
                (pai.company_id, pai.id)):
            maximos[_tipo(tipo)] = percentual(desc)
        if nova_empresa != pai.company_id and (any(antigas) or any(novas) or any(maximos.values())):
            raise AccessError(_MOVER)
        for tipo, antes, depois in zip(CAB, antigas, novas):
            if depois > antes and (pai.company_id != env.company_id or nova_empresa != env.company_id or not _direito(env)):
                raise AccessError(_NEGADO)
            if CAB[tipo] in vals:
                _limite(env, tipo, maximos[tipo], maximos[tipo], antes, depois)
    return model.browse(sorted(pais, key=str))


def _travar_itens(model, vals, perm):
    env = model.env
    atuais = model.browse(model.ids)
    if set(atuais.ids) != set(model.ids):
        raise AccessError(_NEGADO)
    # Um cliente pode ter aberto a linha antes de outra transação movê-la
    # ou reclassificá-la. Não aplique uma concessão sobre outra origem,
    # mesmo se o ator também enxergar a nova OS.
    def vinculo(r):
        return r.ordem_id, r.company_id, r.tipo, r.produto_id, r.codigo

    esperado = {r.id: vinculo(r) for r in model}
    if {r.id: vinculo(r) for r in atuais} != esperado:
        raise AccessError(_MOVER)
    origem = {r.id: r.ordem_id for r in atuais}
    destino = _id(vals["ordem_id"]) if "ordem_id" in vals else None
    ids = set(origem.values())
    if destino is not None:
        ids.add(destino)
    pais = _pais(env, ids)
    model._travar_regra_mutacao_lab(perm)
    atuais = model.browse(model.ids)
    if set(atuais.ids) != set(model.ids):
        raise AccessError(_NEGADO)
    for item in atuais:
        if vinculo(item) != esperado[item.id]:
            raise AccessError(_MOVER)
    return atuais, pais, destino


def validar_exclusao(model):
    """Exclusão usa ACL nativa unlink e a mesma ordem de locks da edição.

    Não concede exclusão pelo direito de desconto; impede excluir linha de
    OS que fechou/mudou enquanto o ator aguardava o lock.
    """
    model.env.acesso.exigir(model._name, "read")
    model.env.acesso.exigir(model._name, "unlink")
    atuais, pais, _ = _travar_itens(model, {}, "unlink")
    for item in atuais:
        pai = pais[item.ordem_id]
        _aberta(pai)
        if item.company_id != pai.company_id or item.company_id != model.env.company_id:
            raise AccessError(_MOVER)
    return atuais


def _itens(model, vals, perm):
    env = model.env
    atuais, pais, destino = _travar_itens(model, vals, perm)
    for item in atuais:
        pai, novo = pais[item.ordem_id], pais[destino or item.ordem_id]
        _aberta(pai)
        _aberta(novo)
        empresa = _id(vals.get("company_id", item.company_id))
        if pai.company_id != item.company_id or empresa != novo.company_id:
            raise AccessError(_MOVER)
        tipo = _tipo(vals.get("tipo", item.tipo))
        desc = percentual(vals.get("desconto", item.desconto))
        mudou_prod = any(k in vals and str(vals[k] or "") != str(getattr(item, k) or "")
                         for k in ("produto_id", "codigo"))
        mudou = (pai.id != novo.id or empresa != item.company_id or tipo != item.tipo or mudou_prod)
        # Produto/código pode redefinir o tipo no hook; não transportar qualquer
        # desconto existente ou herdado nessa operação ainda não validada.
        if mudou and (desc or percentual(item.desconto) or any(_cabs(pai)) or any(_cabs(novo))):
            raise AccessError(_MOVER)
        autorizar_item(item.desconto, desc, _cab(pai, item.tipo), _cab(novo, tipo),
                       mudou, empresa == item.company_id == env.company_id, _direito(env))
        # Aumentar quantidade/preço de uma linha já descontada pode ampliar
        # o abatimento mesmo mantendo/reduzindo o percentual. Revalide a
        # concessão do valor e o limite atual, inclusive após os hooks.
        if {"quantidade", "preco_unitario"} & vals.keys():
            anterior = _valores_desconto(item.quantidade, item.preco_unitario, item.desconto, _cab(pai, item.tipo))
            futuro = _valores_desconto(vals.get("quantidade", item.quantidade),
                                     vals.get("preco_unitario", item.preco_unitario), desc, _cab(novo, tipo))
            if autorizar_base(anterior, futuro, empresa == item.company_id == env.company_id, _direito(env)):
                _limite(env, tipo, 0, desc, 0, _cab(novo, tipo))
        _limite(env, tipo, item.desconto, desc, _cab(pai, item.tipo), _cab(novo, tipo))
    return atuais


def validar_mutacao(model, vals, perm="write", action="alterado"):
    if not ativo(model):
        return model
    if model._name == ORDEM:
        from .cancelar_servico_lab import CAMPOS_TRANSICAO, escopo_transicao_ativo, validar_estado_cancelado

        from .receber_servico_lab import escopo_ativo

        if CAMPOS_TRANSICAO & vals.keys() or escopo_ativo(model) or escopo_transicao_ativo(model):
            if perm != "write" or action != "alterado":
                raise AccessError(_NEGADO)
            model = validar_estado_cancelado(model, vals)
    campos = CAMPOS_ORDEM if model._name == ORDEM else CAMPOS_ITEM
    # Mesmo edição textual em svc.item executa o hook que recalcula o
    # subtotal. A linha deve ser relida e travada antes desse cálculo.
    if model._name != ITEM and not campos & vals.keys():
        return model
    if perm != "write" or action != "alterado":
        raise AccessError(_NEGADO)
    model.env.acesso.exigir(model._name, "read")
    model.env.acesso.exigir(model._name, "write")
    return _ordens(model, vals) if model._name == ORDEM else _itens(model, vals, perm)


def validar_copia_para_venda(env, ordem, itens, descontos):
    """Pré-validação da cópia, não uma concessão derivada da OS.

    O chamador usa a mesma lista de descontos para criar o pedido. O
    controle nativo da criação continua obrigatório e revalida o ator.
    """
    from mooduo.addons.mooduo_core.desconto import checar_limite_desconto

    positivos = [(it, percentual(desc)) for it, desc in zip(itens, descontos, strict=True)]
    positivos = [(it, desc) for it, desc in positivos if desc > 0]
    if not positivos:
        return
    from .desconto_pedido_lab import _direito as direito_venda

    if (not env.company_id or ordem.company_id != env.company_id
            or not direito_venda(env)):
        raise AccessError("Você não tem permissão para copiar o desconto da OS para a venda na empresa ativa.")
    env.acesso.exigir("venda.pedido", "create")
    env.acesso.exigir("venda.item", "create")
    env.acesso.exigir("venda.pedido", "write")
    for it, desc in positivos:
        if it.ordem_id != ordem.id or it.company_id != ordem.company_id:
            raise AccessError("O item com desconto não pertence à OS da empresa ativa.")
        checar_limite_desconto(env, desc, anterior=Decimal(0))
