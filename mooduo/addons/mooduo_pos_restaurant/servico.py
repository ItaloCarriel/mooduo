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
from mooduo.formato import reais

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


_ALERGENOS = (("contem_gluten", "glúten"), ("contem_lactose", "lactose"), ("contem_ovo", "ovo"), ("contem_amendoim", "amendoim"),
              ("contem_castanhas", "castanhas"), ("contem_soja", "soja"), ("contem_peixe", "peixe"), ("contem_frutos_mar", "frutos do mar"))
_DIETA = (("vegano", "Vegano"), ("vegetariano", "Vegetariano"), ("sem_gluten", "Sem glúten"), ("sem_lactose", "Sem lactose"),
          ("picante", "Picante"))


def etiquetas_do_item(it) -> dict:
    """O que o cliente e a cozinha precisam saber do prato de relance: o que contém, a dieta e o aviso de álcool."""
    dieta = [r for f, r in _DIETA if getattr(it, f, False)]
    if "Vegano" in dieta and "Vegetariano" in dieta:
        dieta.remove("Vegetariano")                       # vegano já diz tudo
    return {"contem": [r for f, r in _ALERGENOS if getattr(it, f, False)], "dieta": dieta, "alcool": bool(getattr(it, "alcool", False))}


def receita_do_item(it) -> dict | None:
    """A ficha de preparo que a cozinha vê; ``None`` quando o prato não tem nada cadastrado."""
    r = {"item_id": str(it.id), "tempo": it.tempo_preparo or None, "pre": it.preparo_pre or "", "preparo": it.preparo or "",
         "montagem": it.preparo_montagem or "", "foto": bool(it.tem_foto_preparo), "v": str(getattr(it, "version", "") or "")}
    return r if (r["tempo"] or r["pre"] or r["preparo"] or r["montagem"] or r["foto"]) else None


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
    from mooduo.orm.operacoes import modo_lab
    from mooduo.orm.rest_comanda_lab import recalcular_total

    if modo_lab(env.conn):
        return recalcular_total(env, comanda)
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
    return env["rest.comanda"].create({
        "tipo": tipo, "mesa_id": mesa_id, "cliente_nome": cliente_nome or None,
        "client_request_id": client_request_id or None, "observacao": observacao or None,
    })


def preparar_comanda(model, vals, rec):
    """Gancho do modelo: vale também para a comanda criada pela tela (número, mesa livre, tipo coerente)."""
    env = model.env
    if rec:                                       # comanda que já existe: só segue a regra de estado
        if rec.estado != "aberta" and set(vals) - {"estado", "fechada_em", "total", "motivo_cancelamento", "venda_id",
                                                          "movimento_id", "fiscal_obs"}:
            raise RestauranteErro("Esta comanda não está aberta.")
        if "tipo" in vals and vals["tipo"] != rec.tipo:
            raise RestauranteErro("O tipo da comanda não muda depois de aberta.")
        if "mesa_id" in vals and vals["mesa_id"] != rec.mesa_id:   # trocar de mesa é o Mover do salão (migracao.py)
            nova = vals["mesa_id"]
            if rec.tipo == "salao" and not nova:
                raise RestauranteErro("A comanda de salão precisa de uma mesa.")
            if rec.tipo != "salao" and nova:
                raise RestauranteErro("Só a comanda de salão usa mesa.")
            # mesa ocupada ou livre quem confere é o migrar_mesa (trocar passa pelas duas ocupadas)
        return vals
    tipo = vals.get("tipo") or "salao"
    mesa_id = vals.get("mesa_id")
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
    if not vals.get("nome"):
        from ..mooduo_settings import sequencia as seq

        vals["nome"] = f"C{seq.proximo(env, 'rest.comanda', clock.hoje(env), company_id=vals.get('company_id'))}"
    vals.setdefault("aberta_em", clock.now())
    return vals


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


def adicionar_item(env, comanda_id, item_id, *, quantidade=1, modificadores=None, observacao: str = "", origem: str = "equipe"):
    """Lança o item na comanda gravando o preço e as escolhas do momento."""
    from mooduo.orm.operacoes import modo_lab

    args = dict(quantidade=quantidade, modificadores=modificadores, observacao=observacao, origem=origem)
    if modo_lab(env.conn):
        with env.conn.transaction():
            return _adicionar_item(env, comanda_id, item_id, **args)
    return _adicionar_item(env, comanda_id, item_id, **args)


def _adicionar_item(env, comanda_id, item_id, *, quantidade, modificadores, observacao, origem):
    from mooduo.orm.rest_comanda_lab import sem_pagamento_ativo, travar

    comanda = travar(env, _comanda_aberta(env, comanda_id))
    sem_pagamento_ativo(env, comanda)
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
        "observacao": observacao or None, "origem": origem, "estado": "novo", "subtotal": (unitario * qtd).quantize(CENT, ROUND_HALF_UP),
    })
    _recalcular(env, comanda)
    return linha


def enviar_a_cozinha(env, comanda_id) -> int:
    """Os itens novos passam para "enviado" (é a lista que o KDS vai mostrar). Devolve quantos foram."""
    from mooduo.orm.operacoes import modo_lab

    if modo_lab(env.conn):
        with env.conn.transaction():
            return _enviar_a_cozinha(env, comanda_id)
    return _enviar_a_cozinha(env, comanda_id)


def _enviar_a_cozinha(env, comanda_id):
    from mooduo.orm.rest_comanda_lab import enviar_item

    comanda = _comanda_aberta(env, comanda_id)
    novos = env["rest.comanda_item"].search(Filter.and_(Filter.eq("comanda_id", comanda.id), Filter.eq("estado", "novo")),
                                            limit=500)
    if not novos:
        raise RestauranteErro("Não há itens novos para enviar.")
    agora = clock.now()
    for n in novos:
        enviar_item(env, n, agora)
    avisar_kds(env)
    return len(novos)


def cancelar_item(env, linha_id, *, motivo: str = "", gerente: bool = False):
    from mooduo.orm.operacoes import modo_lab

    if modo_lab(env.conn):
        with env.conn.transaction():
            return _cancelar_item(env, linha_id, motivo=motivo, gerente=gerente)
    return _cancelar_item(env, linha_id, motivo=motivo, gerente=gerente)


def _cancelar_item(env, linha_id, *, motivo, gerente):
    from mooduo.orm.operacoes import modo_lab
    from mooduo.orm.rest_comanda_lab import cancelar_item_nativo, travar
    from mooduo.orm.env import AccessError

    linha = env["rest.comanda_item"].browse([linha_id])
    if not linha:
        raise RestauranteErro("Item da comanda não encontrado.")
    comanda = travar(env, _comanda_aberta(env, linha.comanda_id))
    if modo_lab(env.conn):
        linha = env["rest.comanda_item"].browse([linha_id])
        if not linha or linha.comanda_id != comanda.id:
            raise AccessError("A comanda do item mudou. Confira antes de cancelar.")
    if linha.estado == "cancelado":
        raise RestauranteErro("Este item já está cancelado.")
    if linha.estado not in CANCELA_LIVRE:
        if not gerente:
            raise RestauranteErro("O item já entrou em preparo: só o gerente cancela.")
        if not (motivo or "").strip():
            raise RestauranteErro("Informe o motivo para cancelar um item em preparo.")
    cancelar_item_nativo(env, linha, motivo, gerente=gerente)
    _recalcular(env, comanda)
    avisar_kds(env)
    return env["rest.comanda_item"].browse([linha_id]) if modo_lab(env.conn) else linha


def fechar_comanda(env, comanda_id):
    """Fecha a comanda com tudo entregue e a conta quitada (taxa de serviço incluída)."""
    from mooduo.orm.operacoes import modo_lab

    if modo_lab(env.conn):
        with env.conn.transaction():
            return _fechar_comanda(env, comanda_id)
    return _fechar_comanda(env, comanda_id)


def _fechar_comanda(env, comanda_id):
    from mooduo.orm.rest_comanda_lab import encerrar, travar
    from mooduo.orm.operacoes import modo_lab

    comanda = travar(env, _comanda_aberta(env, comanda_id))
    itens = env["rest.comanda_item"].search(Filter.eq("comanda_id", comanda.id), limit=2000)
    vivos = [i for i in itens if i.estado != "cancelado"]
    if not vivos:
        raise RestauranteErro("A comanda não tem itens. Cancele-a em vez de fechar.")
    pendentes = [i for i in vivos if i.estado != "entregue"]
    if pendentes:
        raise RestauranteErro(f"Há {len(pendentes)} item(ns) ainda não entregue(s).")
    from .conta import conta, exigir_caixa_revisado

    c = conta(env, comanda.id)
    if c["pendente"] > 0:
        raise RestauranteErro("Há Pix aguardando confirmação.")
    if c["a_pagar"] > 0:
        raise RestauranteErro(f"Falta pagar {reais(c['a_pagar'])} da conta.")
    if c["total"] > 0 or c["pago"] > 0:
        exigir_caixa_revisado(env)
    comanda = encerrar(env, comanda, {"estado": "fechada", "fechada_em": clock.now()})
    if modo_lab(env.conn):
        comanda.write({"fiscal_obs": "Faturamento da comanda em revisão; nenhuma nota foi emitida."})
    else:
        from .faturamento import ao_fechar

        ao_fechar(env, comanda.id)
    return env["rest.comanda"].browse([comanda.id])


def cancelar_comanda(env, comanda_id, *, motivo: str):
    from mooduo.orm.operacoes import modo_lab

    if modo_lab(env.conn):
        with env.conn.transaction():
            return _cancelar_comanda(env, comanda_id, motivo=motivo)
    return _cancelar_comanda(env, comanda_id, motivo=motivo)


def _cancelar_comanda(env, comanda_id, *, motivo):
    from mooduo.orm.rest_comanda_lab import cancelar_item_nativo, encerrar, sem_pagamento_ativo, travar

    comanda = travar(env, _comanda_aberta(env, comanda_id))
    if not (motivo or "").strip():
        raise RestauranteErro("Informe o motivo do cancelamento.")
    itens = env["rest.comanda_item"].search(Filter.eq("comanda_id", comanda.id), limit=2000)
    if any(i.estado in ("preparando", "pronto", "entregue") for i in itens):
        raise RestauranteErro("Há itens já preparados: cancele-os com o gerente antes.")
    pagamentos = list(env["rest.pagamento"].search(Filter.eq("comanda_id", comanda.id), limit=500))
    if any(p.estado == "pago" for p in pagamentos):
        raise RestauranteErro("Já há pagamento recebido nesta comanda. Estorne-o antes de cancelar.")
    if any(p.estado == "pendente" for p in pagamentos):
        from .conta import exigir_caixa_revisado

        exigir_caixa_revisado(env)
    sem_pagamento_ativo(env, comanda)
    for p in pagamentos:
        if p.estado == "pendente":
            p.write({"estado": "cancelado"})
    for i in itens:
        if i.estado != "cancelado":
            cancelar_item_nativo(env, i, motivo.strip())
    comanda = encerrar(env, comanda, {"estado": "cancelada", "motivo_cancelamento": motivo.strip(), "total": 0})
    avisar_kds(env)
    return comanda


# ------------------------------------------------------------------ KDS (tela da cozinha)
CANAL_KDS = "rest_kds"
NA_COZINHA = ("enviado", "preparando", "pronto")
# ação -> (estados de origem, estado de destino). "pronto" também vale direto do "enviado" (item rápido).
ACOES_KDS = {
    "iniciar": (("enviado",), "preparando"),
    "pronto": (("enviado", "preparando"), "pronto"),
    "entregar": (("pronto",), "entregue"),
    "voltar": (("pronto",), "preparando"),
}


def avisar_kds(env) -> None:
    """Avisa as telas da cozinha (LISTEN/NOTIFY). O aviso só sai quando a transação grava."""
    if env.company_id is not None:
        env.conn.execute("SELECT pg_notify(%s, %s)", (CANAL_KDS, str(env.company_id)))


def mover_item(env, linha_id, acao: str):
    """Andamento do item na cozinha: iniciar, pronto (bump), entregar ou voltar."""
    if acao not in ACOES_KDS:
        raise RestauranteErro("Ação desconhecida.")
    origem, _ = ACOES_KDS[acao]
    linha = env["rest.comanda_item"].browse([linha_id])
    if not linha:
        raise RestauranteErro("Item da comanda não encontrado.")
    _comanda_aberta(env, linha.comanda_id)
    if linha.estado not in origem:
        raise RestauranteErro("O item não está num estado que permita isso.")
    from mooduo.orm.rest_comanda_lab import mover_andamento

    linha = mover_andamento(env, linha, acao)
    avisar_kds(env)
    return linha


def fila_kds(env, estacao: str | None = None) -> list[dict]:
    """Itens na cozinha, os mais antigos primeiro, com o tipo do pedido e há quantos minutos esperam."""
    dom = Filter.in_("estado", NA_COZINHA)
    if estacao and estacao != "todas":
        dom = Filter.and_(dom, Filter.eq("estacao", estacao))
    agora = clock.now()
    comandas: dict = {}
    mesas: dict = {}
    pratos: dict = {}
    saida = []
    for i in env["rest.comanda_item"].search(dom, order="enviado_em, sequencia", limit=500):
        c = comandas.get(i.comanda_id)
        if c is None:
            c = comandas[i.comanda_id] = env["rest.comanda"].browse([i.comanda_id])
            mesa = env["rest.mesa"].browse([c.mesa_id]) if c.mesa_id else None
            mesas[i.comanda_id] = mesa.nome if mesa else ""
        if c.estado != "aberta":
            continue
        if i.item_id and i.item_id not in pratos:
            pratos[i.item_id] = env["rest.item"].browse([i.item_id])
        prato = pratos.get(i.item_id)
        espera = int((agora - i.enviado_em).total_seconds() // 60) if i.enviado_em else 0
        saida.append({
            "id": str(i.id), "comanda": c.nome, "tipo": c.tipo, "mesa": mesas[i.comanda_id], "cliente": c.cliente_nome or "",
            "descricao": i.descricao, "quantidade": f"{i.quantidade.normalize():f}", "modificadores": [m.get("nome") for m in (i.modificadores or [])],
            "observacao": i.observacao or "", "estacao": i.estacao, "estado": i.estado, "espera_min": max(espera, 0),
            "alergenos": etiquetas_do_item(prato)["contem"] if prato else [], "receita": receita_do_item(prato) if prato else None,
        })
    return saida
