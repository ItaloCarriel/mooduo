"""Área do cliente do portal: compras, entregas, endereços, pagamento e avaliações.

A autoridade é sempre o parceiro ligado ao usuário logado
(``core_user.parceiro_id``). Nenhuma função aceita parceiro vindo da tela como
prova de identidade; ids de pedido/endereço são conferidos contra esse
parceiro e contra a empresa ativa.
"""

from __future__ import annotations

import uuid
from decimal import Decimal

from ...orm import Filter
from . import entrega_padrao as PAD


class ContaClienteErro(RuntimeError):
    """Texto pronto para o cliente."""


def parceiro_vinculado(env):
    """Parceiro já ligado ao usuário, SEM criar vínculo (decisão de acesso).

    Diferente de parceiro_do_usuario: aqui nada é criado — usuário sem vínculo
    não vira funcionário por abrir uma tela.
    """
    if not env.user_id or not env.company_id:
        return None
    row = env.conn.execute(
        "SELECT parceiro_id FROM core_user WHERE id = %s AND ativo", (env.user_id,)).fetchone()
    if not row or not row[0]:
        return None
    parceiro = env["core.parceiro"].search(Filter.and_(
        Filter.eq("id", row[0]),
        Filter.or_(Filter.eq("company_id", env.company_id), Filter.is_null("company_id"))), limit=1)
    return parceiro or None


def parceiro_do_usuario(env):
    """Parceiro do usuário logado na empresa ativa, ou None."""
    if not env.user_id or not env.company_id:
        return None
    row = env.conn.execute(
        "SELECT parceiro_id, company_id FROM core_user WHERE id = %s AND ativo", (env.user_id,)).fetchone()
    if not row:
        return None
    if not row[0] and row[1] == env.company_id:
        # Usuário antigo/sem vínculo: o cadastro automático cria e liga o parceiro
        # na empresa dele, como já acontece ao criar usuário.
        try:
            from ..mooduo_clientes.cadastro_automatico import garantir_do_usuario

            with env.conn.transaction():
                garantir_do_usuario(env, env["core.user"].browse([env.user_id]))
            row = env.conn.execute(
                "SELECT parceiro_id, company_id FROM core_user WHERE id = %s", (env.user_id,)).fetchone()
        except Exception:  # noqa: BLE001 — sem vínculo, a tela mostra o estado vazio claro
            return None
    if not row or not row[0]:
        return None
    parceiro = env["core.parceiro"].search(Filter.and_(
        Filter.eq("id", row[0]),
        Filter.or_(Filter.eq("company_id", env.company_id), Filter.is_null("company_id"))), limit=1)
    return parceiro or None


def _carrinho_do_pedido(env, pedido_id):
    return env["ped.carrinho"].search(Filter.and_(
        Filter.eq("venda_id", pedido_id), Filter.eq("tipo", "entrega")), limit=1) or None


def _status_compra(env, pedido, carrinho) -> tuple[str, str]:
    """(código, texto) no vocabulário do cliente, sem inventar rastreio."""
    if pedido.estado == "cancelado":
        return "cancelado", "Cancelado"
    if carrinho and carrinho.estado != "cancelado":
        itens = list(env["ped.carrinho_item"].search(Filter.eq("carrinho_id", carrinho.id)))
        if carrinho.estado == "concluido" or (
                itens and all(Decimal(str(i.quantidade_feita or 0)) >= Decimal(str(i.quantidade or 0))
                              for i in itens)):
            return "entregue", "Entregue"
        if carrinho.estado == "parcial" or any(
                Decimal(str(i.quantidade_feita or 0)) > 0 for i in itens):
            return "parcial", "Entrega parcial — parte já chegou"
    if pedido.estado == "rascunho":
        return "aguardando_fechamento", "Aguardando fechamento"
    if carrinho and carrinho.estado == "pendente":
        return "a_caminho", "Preparando para entrega"
    if pedido.estado == "faturado":
        return "confirmado", "Compra confirmada"
    return "confirmado", "Pedido confirmado"


def _linha_do_tempo(env, pedido, carrinho, codigo: str) -> list[dict]:
    """Etapas da compra a partir dos estados/datas que o sistema já registra.

    Nada de rastreio inventado: cada etapa vem do pedido, da fatura ou do
    carrinho de entrega (estado, previsão, código de rastreio e quantidades
    já entregues). Etapa sem data conhecida fica sem data.
    """
    retirada = getattr(pedido, "frete_transportadora", None) == "retirada"
    etapas: list[dict] = []

    def etapa(titulo, estado, data=None, detalhe=""):
        etapas.append({"titulo": titulo, "estado": estado, "data": data, "detalhe": detalhe})

    if codigo == "cancelado":
        etapa("Pedido cancelado", "atual", pedido.data)
        return etapas
    if pedido.estado == "rascunho":
        etapa("Aguardando fechamento", "atual", pedido.data,
              "Finalize a compra para confirmarmos o pedido.")
        etapa("Compra confirmada", "pendente")
        etapa("Pronto para retirada" if retirada else "A caminho", "pendente")
        etapa("Retirado" if retirada else "Entregue", "pendente")
        return etapas
    etapa("Compra confirmada", "feito", pedido.data)
    fatura = env["fin.movimento"].search(Filter.and_(
        Filter.eq("venda_id", pedido.id), Filter.eq("tipo", "venda")), limit=1)
    if fatura:
        etapa("Fatura gerada", "feito", fatura.data,
              "Pagamento confirmado no fechamento." if fatura.estado == "lancado" else "")
    itens = list(env["ped.carrinho_item"].search(Filter.eq("carrinho_id", carrinho.id))) if carrinho else []
    feito = sum((Decimal(str(i.quantidade_feita or 0)) for i in itens), Decimal("0"))
    total_qtd = sum((Decimal(str(i.quantidade or 0)) for i in itens), Decimal("0"))
    previsao = getattr(carrinho, "frete_previsao", None) if carrinho else None
    rastreio = (getattr(carrinho, "frete_rastreio", None) or "") if carrinho else ""
    janela = getattr(pedido, "entrega_janela", None) or ""
    if codigo == "entregue":
        etapa("Pronto para retirada" if retirada else "A caminho", "feito",
              carrinho.data if carrinho else None,
              f"Rastreio {rastreio}" if rastreio else "")
        etapa("Retirado" if retirada else "Entregue", "atual", None,
              "Todos os itens foram entregues." if not retirada else "Retirada concluída.")
    elif codigo == "parcial":
        etapa("Entrega parcial", "atual", carrinho.data if carrinho else None,
              f"{feito.normalize():f} de {total_qtd.normalize():f} itens já chegaram."
              + (f" Previsão do restante: {previsao.strftime('%d/%m/%Y')}." if previsao else ""))
        etapa("Entregue", "pendente", previsao)
    else:
        detalhe = []
        if janela:
            detalhe.append(f"Janela escolhida: {janela}")
        if previsao:
            detalhe.append(f"Previsão: {previsao.strftime('%d/%m/%Y')}")
        if rastreio:
            detalhe.append(f"Rastreio {rastreio}")
        etapa("Pronto para retirada" if retirada else "Preparando para entrega", "atual",
              carrinho.data if carrinho else None, " · ".join(detalhe))
        etapa("Retirado" if retirada else "Entregue", "pendente", previsao)
    return etapas


def _compra_dict(env, pedido, *, detalhe: bool = False) -> dict:
    carrinho = _carrinho_do_pedido(env, pedido.id)
    codigo, texto = _status_compra(env, pedido, carrinho)
    avaliacoes_item = {}
    if "entrega.avaliacao_item" in env:
        for rec in env["entrega.avaliacao_item"].search(Filter.and_(
                Filter.eq("company_id", pedido.company_id),
                Filter.eq("parceiro_id", pedido.parceiro_id),
                Filter.eq("pedido_id", pedido.id))):
            avaliacoes_item[str(rec.item_id)] = {"nota": rec.nota, "comentario": rec.comentario or ""}
    itens = []
    for it in env["venda.item"].search(Filter.eq("pedido_id", pedido.id), order="sequencia"):
        itens.append({
            "id": str(it.id), "produto_id": str(it.produto_id) if it.produto_id else "",
            "descricao": it.descricao or "Item",
            "quantidade": Decimal(str(it.quantidade or 0)),
            "preco_unitario": Decimal(str(it.preco_unitario or 0)),
            "subtotal": Decimal(str(it.subtotal or 0)),
            "avaliacao": avaliacoes_item.get(str(it.id)),
            "pode_avaliar": codigo == "entregue" and str(it.id) not in avaliacoes_item,
        })
    forma = None
    if pedido.forma_pagamento_id and "pgto.forma" in env:
        rec = env["pgto.forma"].browse([pedido.forma_pagamento_id])
        forma = rec.nome if rec else None
    avaliacao = None
    if "entrega.avaliacao_compra" in env:
        rec = env["entrega.avaliacao_compra"].search(Filter.and_(
            Filter.eq("company_id", pedido.company_id), Filter.eq("parceiro_id", pedido.parceiro_id),
            Filter.eq("pedido_id", pedido.id)), limit=1)
        if rec:
            avaliacao = {"nota": rec.nota, "comentario": rec.comentario or ""}
    out = {
        "id": str(pedido.id), "nome": pedido.nome or "Pedido em aberto",
        "data": pedido.data, "estado": pedido.estado,
        "status_codigo": codigo, "status": texto,
        "itens": itens, "itens_qtd": len(itens),
        "subtotal": Decimal(str(pedido.subtotal or 0)),
        "desconto": Decimal(str(pedido.desconto_valor or 0)),
        "entrega": Decimal(str(getattr(pedido, "frete_valor", None) or 0)),
        "entrega_servico": getattr(pedido, "frete_servico", None) or "",
        "entrega_prazo": getattr(pedido, "frete_prazo", None) or "",
        "total": Decimal(str(pedido.total or 0)),
        "forma_pagamento": forma or "",
        "entrega_estado": carrinho.estado if carrinho else "",
        "previsao": getattr(carrinho, "frete_previsao", None) if carrinho else None,
        "rastreio": (getattr(carrinho, "frete_rastreio", None) or "") if carrinho else "",
        "retirada": getattr(pedido, "frete_transportadora", None) == "retirada",
        "janela": getattr(pedido, "entrega_janela", None) or "",
        "cupom_codigo": getattr(pedido, "cupom_codigo", None) or "",
        "cupom_desconto": Decimal(str(getattr(pedido, "cupom_desconto_valor", None) or 0)),
        "linha_do_tempo": _linha_do_tempo(env, pedido, carrinho, codigo),
        "avaliacao": avaliacao,
        "pode_avaliar": codigo == "entregue" and avaliacao is None,
    }
    if detalhe:
        faturas = []
        for mov in env["fin.movimento"].search(Filter.eq("venda_id", pedido.id), order="data desc"):
            parcelas = [{
                "numero": p.numero, "vencimento": p.vencimento,
                "valor": Decimal(str(p.valor or 0)), "estado": p.situacao,
            } for p in env["fin.parcela"].search(Filter.eq("movimento_id", mov.id), order="numero")]
            faturas.append({
                "nome": mov.nome or "Fatura", "estado": mov.estado,
                "total": Decimal(str(getattr(mov, "valor_total", None) or 0)), "parcelas": parcelas,
            })
        out["faturas"] = faturas
    return out


def compras(env, parceiro) -> list[dict]:
    pedidos = env["venda.pedido"].search(Filter.and_(
        Filter.eq("company_id", env.company_id), Filter.eq("parceiro_id", parceiro.id)))
    return [_compra_dict(env, p) for p in pedidos]


def compra(env, parceiro, pedido_id) -> dict | None:
    try:
        rid = uuid.UUID(str(pedido_id))
    except (ValueError, AttributeError):
        return None
    pedido = env["venda.pedido"].search(Filter.and_(
        Filter.eq("id", rid), Filter.eq("company_id", env.company_id),
        Filter.eq("parceiro_id", parceiro.id)), limit=1)
    return _compra_dict(env, pedido, detalhe=True) if pedido else None


def a_caminho(env, parceiro) -> list[dict]:
    return [c for c in compras(env, parceiro) if c["status_codigo"] in {"a_caminho", "parcial"}]


def para_avaliar(env, parceiro) -> list[dict]:
    return [c for c in compras(env, parceiro) if c["pode_avaliar"]]


def avaliadas(env, parceiro) -> list[dict]:
    return [c for c in compras(env, parceiro) if c["avaliacao"]]


def avaliar(env, parceiro, pedido_id, nota, comentario: str = "") -> dict:
    compra_detalhe = compra(env, parceiro, pedido_id)
    if compra_detalhe is None:
        raise ContaClienteErro("Compra não encontrada na sua conta.")
    if compra_detalhe["avaliacao"]:
        raise ContaClienteErro("Esta compra já foi avaliada.")
    if compra_detalhe["status_codigo"] != "entregue":
        raise ContaClienteErro("Só dá para avaliar depois que a entrega for concluída.")
    rec = env["entrega.avaliacao_compra"].create({
        "company_id": env.company_id, "parceiro_id": parceiro.id,
        "pedido_id": uuid.UUID(compra_detalhe["id"]), "nota": nota,
        "comentario": (comentario or "").strip() or None,
    })
    return {"nota": rec.nota, "comentario": rec.comentario or ""}


def avaliar_item(env, parceiro, pedido_id, item_id, nota, comentario: str = "") -> dict:
    """Avaliação de um item da compra entregue, sem duplicar por item."""
    compra_detalhe = compra(env, parceiro, pedido_id)
    if compra_detalhe is None:
        raise ContaClienteErro("Compra não encontrada na sua conta.")
    item = next((i for i in compra_detalhe["itens"] if i["id"] == str(item_id)), None)
    if item is None:
        raise ContaClienteErro("Esse item não está nesta compra.")
    if item["avaliacao"]:
        raise ContaClienteErro("Este item já foi avaliado.")
    if compra_detalhe["status_codigo"] != "entregue":
        raise ContaClienteErro("Só dá para avaliar depois que a entrega for concluída.")
    rec = env["entrega.avaliacao_item"].create({
        "company_id": env.company_id, "parceiro_id": parceiro.id,
        "pedido_id": uuid.UUID(compra_detalhe["id"]), "item_id": uuid.UUID(item["id"]),
        "produto_id": uuid.UUID(item["produto_id"]) if item["produto_id"] else None,
        "nota": nota, "comentario": (comentario or "").strip() or None,
    })
    return {"nota": rec.nota, "comentario": rec.comentario or ""}


# --------------------------------------------------------------------------- endereços
def enderecos(env, parceiro) -> list[dict]:
    return PAD.enderecos_do_cliente(env, parceiro.id, env.company_id)


def salvar_endereco(env, parceiro, endereco: dict, *, rotulo: str = "Casa",
                    padrao: bool = False, endereco_id=None) -> dict:
    try:
        return PAD.salvar_endereco_do_cliente(
            env, parceiro.id, env.company_id, endereco,
            rotulo=rotulo, padrao=padrao, endereco_id=endereco_id)
    except PAD.EntregaPadraoErro as exc:
        raise ContaClienteErro(str(exc)) from None


def definir_endereco_padrao(env, parceiro, endereco_id) -> dict:
    rec = PAD.endereco_salvo(env, parceiro.id, env.company_id, endereco_id)
    rec.write({"padrao": True})
    return PAD.endereco_para_dict(env["entrega.endereco_cliente"].browse([rec.id]))


def remover_endereco(env, parceiro, endereco_id) -> None:
    rec = PAD.endereco_salvo(env, parceiro.id, env.company_id, endereco_id)
    era_padrao = bool(rec.padrao)
    rec.write({"ativo": False, "padrao": False})
    if era_padrao:
        restantes = enderecos(env, parceiro)
        if restantes:
            definir_endereco_padrao(env, parceiro, restantes[0]["id"])


# --------------------------------------------------------------------------- formas de pagamento
def formas_aceitas(env) -> list[dict]:
    if "pgto.forma" not in env:
        return []
    return [{"id": str(f.id), "nome": f.nome, "tipo": f.tipo}
            for f in env["pgto.forma"].search(Filter.and_(
                Filter.eq("company_id", env.company_id), Filter.eq("ativo", True)), order="nome")]


def preferencias_pagamento(env, parceiro) -> list[dict]:
    if "entrega.forma_pagamento_cliente" not in env:
        return []
    nomes = {f["id"]: f["nome"] for f in formas_aceitas(env)}
    out = []
    for rec in env["entrega.forma_pagamento_cliente"].search(Filter.and_(
            Filter.eq("company_id", env.company_id), Filter.eq("parceiro_id", parceiro.id),
            Filter.eq("ativo", True))):
        out.append({"id": str(rec.id), "forma_id": str(rec.forma_id),
                    "forma_nome": nomes.get(str(rec.forma_id), "Forma de pagamento"),
                    "apelido": rec.apelido, "padrao": bool(rec.padrao)})
    return out


def formas_usadas(env, parceiro) -> list[dict]:
    nomes = {f["id"]: f["nome"] for f in formas_aceitas(env)}
    usadas: dict[str, dict] = {}
    for pedido in env["venda.pedido"].search(Filter.and_(
            Filter.eq("company_id", env.company_id), Filter.eq("parceiro_id", parceiro.id))):
        if pedido.forma_pagamento_id and str(pedido.forma_pagamento_id) in nomes:
            item = usadas.setdefault(str(pedido.forma_pagamento_id), {
                "id": str(pedido.forma_pagamento_id),
                "nome": nomes[str(pedido.forma_pagamento_id)], "compras": 0})
            item["compras"] += 1
    return sorted(usadas.values(), key=lambda i: i["nome"])


def salvar_preferencia_pagamento(env, parceiro, forma_id, *, apelido: str = "",
                                 padrao: bool = False) -> dict:
    """Guarda só a preferência por uma forma aceita. Nunca dado de cartão."""
    try:
        fid = uuid.UUID(str(forma_id))
    except (ValueError, AttributeError):
        raise ContaClienteErro("Escolha uma forma de pagamento da lista.") from None
    forma = env["pgto.forma"].search(Filter.and_(
        Filter.eq("id", fid), Filter.eq("company_id", env.company_id),
        Filter.eq("ativo", True)), limit=1) if "pgto.forma" in env else None
    if not forma:
        raise ContaClienteErro("Essa forma de pagamento não está disponível nesta loja.")
    apelido = (apelido or forma.nome).strip()[:80] or forma.nome
    existente = env["entrega.forma_pagamento_cliente"].search(Filter.and_(
        Filter.eq("company_id", env.company_id), Filter.eq("parceiro_id", parceiro.id),
        Filter.eq("forma_id", fid)), limit=1)
    if existente:
        existente.write({"apelido": apelido, "padrao": bool(padrao) or bool(existente.padrao),
                         "ativo": True})
        rec = existente
    else:
        if not preferencias_pagamento(env, parceiro):
            padrao = True
        rec = env["entrega.forma_pagamento_cliente"].create({
            "company_id": env.company_id, "parceiro_id": parceiro.id, "forma_id": fid,
            "apelido": apelido, "padrao": bool(padrao), "ativo": True})
    return {"id": str(rec.id), "forma_id": str(fid), "forma_nome": forma.nome,
            "apelido": apelido, "padrao": bool(rec.padrao)}


def _preferencia(env, parceiro, preferencia_id):
    try:
        rid = uuid.UUID(str(preferencia_id))
    except (ValueError, AttributeError):
        raise ContaClienteErro("Forma de pagamento salva inválida.") from None
    rec = env["entrega.forma_pagamento_cliente"].search(Filter.and_(
        Filter.eq("id", rid), Filter.eq("company_id", env.company_id),
        Filter.eq("parceiro_id", parceiro.id), Filter.eq("ativo", True)), limit=1)
    if not rec:
        raise ContaClienteErro("Essa forma de pagamento não está na sua conta.")
    return rec


def definir_preferencia_padrao(env, parceiro, preferencia_id) -> None:
    _preferencia(env, parceiro, preferencia_id).write({"padrao": True})


def remover_preferencia_pagamento(env, parceiro, preferencia_id) -> None:
    rec = _preferencia(env, parceiro, preferencia_id)
    era_padrao = bool(rec.padrao)
    rec.write({"ativo": False, "padrao": False})
    if era_padrao:
        restantes = preferencias_pagamento(env, parceiro)
        if restantes:
            definir_preferencia_padrao(env, parceiro, restantes[0]["id"])


def resumo(env, parceiro) -> dict:
    todas = compras(env, parceiro)
    return {
        "cliente": parceiro.display_name,
        "compras": todas,
        "a_caminho": [c for c in todas if c["status_codigo"] in {"a_caminho", "parcial"}],
        "para_avaliar": [c for c in todas if c["pode_avaliar"]],
        "avaliadas": [c for c in todas if c["avaliacao"]],
        "enderecos": enderecos(env, parceiro),
        "endereco_cadastro": PAD.endereco_do_parceiro(parceiro),
        "endereco_cadastro_texto": PAD.formatar_endereco(PAD.endereco_do_parceiro(parceiro)),
        "formas_aceitas": formas_aceitas(env),
        "preferencias": preferencias_pagamento(env, parceiro),
        "formas_usadas": formas_usadas(env, parceiro),
    }
