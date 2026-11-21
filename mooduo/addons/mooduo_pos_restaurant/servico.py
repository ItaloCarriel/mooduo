"""Regras da comanda do restaurante.

* o preço e os modificadores ficam gravados na linha (snapshot);
* a mesma chave de terminal (``client_request_id``) nunca abre duas comandas;
* o item só cancela antes de entrar em preparo; depois, só o gerente, com motivo.
"""

from __future__ import annotations

import datetime as dt
from decimal import ROUND_HALF_UP, Decimal

from mooduo import clock
from mooduo.orm import Filter

ABERTOS = ("novo", "enviado", "preparando", "pronto", "entregue")
CANCELA_LIVRE = ("novo", "enviado")
CENT = Decimal("0.01")


class RestauranteErro(ValueError):
    """Erro de regra, com texto pronto para o operador."""


def _d(v) -> Decimal:
    return Decimal(str(v or 0))


def _hora(txt: str | None) -> dt.time | None:
    if not txt:
        return None
    try:
        h, m = str(txt).strip().split(":")
        return dt.time(int(h), int(m))
    except (ValueError, TypeError):
        raise RestauranteErro(f"Horário inválido: \"{txt}\". Use HH:MM.") from None


def item_disponivel_agora(item, agora: dt.datetime | None = None) -> bool:
    """Ativo, marcado como disponível e dentro da janela de horário (a janela pode virar a meia-noite)."""
    if not item.ativo or not item.disponivel:
        return False
    ini, fim = _hora(item.hora_inicio), _hora(item.hora_fim)
    if not ini and not fim:
        return True
    agora_t = (agora or dt.datetime.now()).time()      # relógio local do processo, como no resto do sistema
    ini, fim = ini or dt.time.min, fim or dt.time.max
    return ini <= agora_t <= fim if ini <= fim else (agora_t >= ini or agora_t <= fim)


def _comanda_aberta(env, comanda_id):
    comanda = env["rest.comanda"].browse([comanda_id])
    if not comanda:
        raise RestauranteErro("Comanda não encontrada nesta empresa.")
    if comanda.estado != "aberta":
        raise RestauranteErro("Esta comanda não está aberta.")
    return comanda


def _recalcular(env, comanda) -> Decimal:
    itens = env["rest.comanda_item"].search(Filter.eq("comanda_id", comanda.id), limit=2000)
    total = sum((_d(i.subtotal) for i in itens if i.estado != "cancelado"), Decimal("0")).quantize(CENT, ROUND_HALF_UP)
    comanda.write({"total": total})
    return total


def abrir_comanda(env, *, tipo: str = "salao", mesa_id=None, cliente_nome: str = "", client_request_id: str | None = None,
                  observacao: str = ""):
    """Abre a comanda. Repetir a mesma chave devolve a comanda que já existe."""
    if client_request_id:
        feita = env["rest.comanda"].search(Filter.eq("client_request_id", client_request_id), limit=1)
        if feita:
            return feita
    if tipo not in ("salao", "retirada", "delivery"):
        raise RestauranteErro("Escolha salão, retirada ou delivery.")
    if tipo == "salao":
        if not mesa_id:
            raise RestauranteErro("A comanda de salão precisa de uma mesa.")
        mesa = env["rest.mesa"].browse([mesa_id])
        if not mesa or not mesa.ativo:
            raise RestauranteErro("Mesa não encontrada ou inativa.")
        if env["rest.comanda"].search_count(Filter.and_(Filter.eq("mesa_id", mesa_id), Filter.eq("estado", "aberta"))):
            raise RestauranteErro(f"A mesa {mesa.nome} já tem uma comanda aberta.")
    elif mesa_id:
        raise RestauranteErro("Só a comanda de salão usa mesa.")
    from ..mooduo_settings import sequencia as seq

    numero = seq.proximo(env, "rest.comanda", clock.now().date())
    return env["rest.comanda"].create({
        "nome": f"C{numero}", "tipo": tipo, "mesa_id": mesa_id, "cliente_nome": cliente_nome or None,
        "client_request_id": client_request_id or None, "aberta_em": clock.now(), "observacao": observacao or None,
    })


def _escolhas(env, item, escolhidos) -> tuple[list[dict], Decimal]:
    """Confere as escolhas contra os grupos do item e devolve o snapshot e o extra por unidade."""
    ids = list(dict.fromkeys(escolhidos or []))
    opcoes = {m.id: m for m in env["rest.modificador"].browse(ids)} if ids else {}
    if len(opcoes) != len(ids):
        raise RestauranteErro("Há uma opção que não existe mais no cardápio.")
    vistos, extra, snapshot = set(), Decimal("0"), []
    ligados = env["rest.item_grupo"].search(Filter.eq("item_id", item.id), order="sequencia, id", limit=100)
    for lig in ligados:
        grupo = env["rest.grupo_mod"].browse([lig.grupo_id])
        if not grupo.ativo:
            continue
        do_grupo = [m for m in opcoes.values() if m.grupo_id == grupo.id]
        if any(not m.ativo for m in do_grupo):
            raise RestauranteErro(f"Uma opção de \"{grupo.nome}\" não está mais disponível.")
        if len(do_grupo) < (grupo.minimo or 0):
            raise RestauranteErro(f"Escolha ao menos {grupo.minimo} em \"{grupo.nome}\".")
        if grupo.maximo and len(do_grupo) > grupo.maximo:
            raise RestauranteErro(f"Escolha no máximo {grupo.maximo} em \"{grupo.nome}\".")
        for m in do_grupo:
            vistos.add(m.id)
            extra += _d(m.preco_extra)
            snapshot.append({"id": str(m.id), "grupo": grupo.nome, "nome": m.nome, "preco_extra": str(_d(m.preco_extra))})
    if set(opcoes) - vistos:
        raise RestauranteErro("Há uma opção que não pertence a este item.")
    return snapshot, extra


def adicionar_item(env, comanda_id, item_id, *, quantidade=1, modificadores=None, observacao: str = ""):
    """Lança o item na comanda gravando o preço e as escolhas do momento."""
    comanda = _comanda_aberta(env, comanda_id)
    qtd = _d(quantidade)
    if qtd <= 0:
        raise RestauranteErro("A quantidade precisa ser maior que zero.")
    item = env["rest.item"].browse([item_id])
    if not item:
        raise RestauranteErro("Item do cardápio não encontrado.")
    if not item_disponivel_agora(item):
        raise RestauranteErro(f"\"{item.nome}\" não está disponível agora.")
    snapshot, extra = _escolhas(env, item, modificadores)
    unitario = (_d(item.preco) + extra).quantize(CENT, ROUND_HALF_UP)
    ordem = env["rest.comanda_item"].search_count(Filter.eq("comanda_id", comanda.id)) + 1
    linha = env["rest.comanda_item"].create({
        "comanda_id": comanda.id, "sequencia": ordem * 10, "item_id": item.id, "descricao": item.nome,
        "estacao": item.estacao, "quantidade": qtd, "preco_unitario": unitario, "modificadores": snapshot,
        "observacao": observacao or None, "estado": "novo", "subtotal": (unitario * qtd).quantize(CENT, ROUND_HALF_UP),
    })
    _recalcular(env, comanda)
    return linha


def enviar_a_cozinha(env, comanda_id) -> int:
    """Os itens novos passam para "enviado" (é a lista que o KDS vai mostrar). Devolve quantos foram."""
    comanda = _comanda_aberta(env, comanda_id)
    novos = env["rest.comanda_item"].search(Filter.and_(Filter.eq("comanda_id", comanda.id), Filter.eq("estado", "novo")),
                                            limit=500)
    if not novos:
        raise RestauranteErro("Não há itens novos para enviar.")
    agora = clock.now()
    for n in novos:
        n.write({"estado": "enviado", "enviado_em": agora})
    return len(novos)


def cancelar_item(env, linha_id, *, motivo: str = "", gerente: bool = False):
    linha = env["rest.comanda_item"].browse([linha_id])
    if not linha:
        raise RestauranteErro("Item da comanda não encontrado.")
    comanda = _comanda_aberta(env, linha.comanda_id)
    if linha.estado == "cancelado":
        raise RestauranteErro("Este item já está cancelado.")
    if linha.estado not in CANCELA_LIVRE:
        if not gerente:
            raise RestauranteErro("O item já entrou em preparo: só o gerente cancela.")
        if not (motivo or "").strip():
            raise RestauranteErro("Informe o motivo para cancelar um item em preparo.")
    linha.write({"estado": "cancelado", "motivo_cancelamento": (motivo or "").strip() or None})
    _recalcular(env, comanda)
    return linha


def fechar_comanda(env, comanda_id):
    """Fecha a comanda sem item pendente de entrega (a conta e o pagamento entram no incremento 3)."""
    comanda = _comanda_aberta(env, comanda_id)
    itens = env["rest.comanda_item"].search(Filter.eq("comanda_id", comanda.id), limit=2000)
    vivos = [i for i in itens if i.estado != "cancelado"]
    if not vivos:
        raise RestauranteErro("A comanda não tem itens. Cancele-a em vez de fechar.")
    pendentes = [i for i in vivos if i.estado != "entregue"]
    if pendentes:
        raise RestauranteErro(f"Há {len(pendentes)} item(ns) ainda não entregue(s).")
    comanda.write({"estado": "fechada", "fechada_em": clock.now()})
    return comanda


def cancelar_comanda(env, comanda_id, *, motivo: str):
    comanda = _comanda_aberta(env, comanda_id)
    if not (motivo or "").strip():
        raise RestauranteErro("Informe o motivo do cancelamento.")
    itens = env["rest.comanda_item"].search(Filter.eq("comanda_id", comanda.id), limit=2000)
    if any(i.estado in ("preparando", "pronto", "entregue") for i in itens):
        raise RestauranteErro("Há itens já preparados: cancele-os com o gerente antes.")
    for i in itens:
        if i.estado != "cancelado":
            i.write({"estado": "cancelado", "motivo_cancelamento": motivo.strip()})
    comanda.write({"estado": "cancelada", "motivo_cancelamento": motivo.strip(), "total": 0})
    return comanda
