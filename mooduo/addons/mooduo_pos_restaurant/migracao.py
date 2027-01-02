"""Migração de mesa: o cliente troca de lugar, duas mesas viram uma, duas turmas trocam de mesa, a conta se divide.

* **mover**: a comanda da mesa de origem passa para uma mesa livre.
* **juntar**: duas mesas ocupadas viram uma conta só; os itens da origem vão para a comanda do destino e a da origem se encerra.
* **trocar**: duas mesas ocupadas trocam de comanda entre si (cada turma continua com a própria conta).
* **lugar**: duas mesas trocam de lugar no mapa (vale também para mesas livres, ex.: reorganizar o salão).
* **itens**: só alguns itens vão para outra mesa (dividir a conta); o destino abre a comanda se estiver livre.

Itens, pedidos de cozinha, pagamentos pendentes e a taxa de serviço acompanham; o que já foi pago não se mistura.
"""

from __future__ import annotations

from mooduo import clock
from mooduo.orm import Filter

from .salao import comanda_aberta_da_mesa
from .servico import RestauranteErro, _recalcular, avisar_kds

MODOS = ("mover", "juntar", "trocar", "lugar")


def _mesa(env, mesa_id):
    m = env["rest.mesa"].browse([mesa_id])
    if not m:
        raise RestauranteErro("Mesa não encontrada.")
    if not m.ativo:
        raise RestauranteErro(f"A {m.nome} está inativa.")
    return m


def _anotar(comanda, texto: str) -> None:
    hora = clock.local(clock.now(), comanda.env).strftime("%d/%m %H:%M")
    antiga = (comanda.observacao or "").strip()
    comanda.write({"observacao": (antiga + "\n" if antiga else "") + f"[{hora}] {texto}"})


def _sem_pagamento_recebido(env, comanda) -> None:
    if any(p.estado == "pago" for p in env["rest.pagamento"].search(Filter.eq("comanda_id", comanda.id), limit=500)):
        raise RestauranteErro(f"A comanda {comanda.nome} já tem pagamento recebido: feche essa conta ou estorne o pagamento antes.")


def migrar_mesa(env, origem_id, destino_id, modo: str = "auto"):
    """Devolve (modo aplicado, comanda resultante ou None)."""
    if origem_id == destino_id:
        raise RestauranteErro("Escolha outra mesa de destino.")
    origem, destino = _mesa(env, origem_id), _mesa(env, destino_id)
    c_o, c_d = comanda_aberta_da_mesa(env, origem.id), comanda_aberta_da_mesa(env, destino.id)
    if modo == "auto":
        modo = "mover" if (c_o and not c_d) else ("lugar" if not c_o else "")
        if not modo:
            raise RestauranteErro("As duas mesas estão ocupadas: escolha juntar as contas ou trocar as mesas.")
    if modo not in MODOS:
        raise RestauranteErro("Escolha o que fazer com as mesas.")

    if modo == "lugar":
        a = {"area_id": origem.area_id, "linha": origem.linha, "coluna": origem.coluna}
        b = {"area_id": destino.area_id, "linha": destino.linha, "coluna": destino.coluna}
        if not (a["linha"] and a["coluna"]) or not (b["linha"] and b["coluna"]):
            from .salao import mapa

            pos = {m["id"]: m for m in mapa(env)}                 # mesa sem posição própria usa a que o mapa lhe dá
            for d, m in ((a, origem), (b, destino)):
                d["linha"], d["coluna"] = pos[m.id]["linha"], pos[m.id]["coluna"]
        origem.write(b)
        destino.write(a)
        return "lugar", None

    if not c_o:
        raise RestauranteErro(f"A {origem.nome} não tem comanda aberta para levar.")
    if modo == "mover":
        if c_d:
            raise RestauranteErro(f"A {destino.nome} está ocupada: junte as contas ou troque as mesas.")
        c_o.write({"mesa_id": destino.id})
        _anotar(c_o, f"Veio da {origem.nome} para a {destino.nome}.")
        avisar_kds(env)
        return "mover", c_o
    if not c_d:
        raise RestauranteErro(f"A {destino.nome} está livre: basta mover a comanda.")
    if modo == "trocar":
        c_o.write({"mesa_id": destino.id})
        c_d.write({"mesa_id": origem.id})
        _anotar(c_o, f"Trocou da {origem.nome} para a {destino.nome}.")
        _anotar(c_d, f"Trocou da {destino.nome} para a {origem.nome}.")
        avisar_kds(env)
        return "trocar", c_o
    # juntar
    from mooduo.orm.operacoes import modo_lab

    if modo_lab(env.conn):
        with env.conn.transaction():
            return _juntar(env, c_o, c_d, origem, destino)
    return _juntar(env, c_o, c_d, origem, destino)


def _juntar(env, c_o, c_d, origem, destino):
    from mooduo.orm.rest_comanda_lab import encerrar, transferir_itens, travar_transferencia
    from mooduo.orm.operacoes import modo_lab

    if modo_lab(env.conn):
        c_o, c_d = travar_transferencia(env, c_o, c_d)
    _sem_pagamento_recebido(env, c_o)
    linhas = list(env["rest.comanda_item"].search(Filter.eq("comanda_id", c_o.id), limit=2000))
    transferir_itens(env, c_o, c_d, linhas, juntar=True)
    for p in env["rest.pagamento"].search(Filter.eq("comanda_id", c_o.id), limit=500):
        if p.estado == "pendente":
            p.write({"estado": "cancelado"})
    encerrar(env, c_o, {"estado": "cancelada", "motivo_cancelamento": f"Juntada à comanda {c_d.nome} ({destino.nome})", "total": 0})
    _recalcular(env, c_d)
    _anotar(c_d, f"Juntou a comanda {c_o.nome} da {origem.nome}.")
    avisar_kds(env)
    return "juntar", env["rest.comanda"].browse([c_d.id])


def mover_itens(env, comanda_id, linha_ids: list, destino_mesa_id):
    """Divide a conta: leva só os itens escolhidos para a comanda do destino (que abre se a mesa estiver livre)."""
    from mooduo.orm.operacoes import modo_lab

    if modo_lab(env.conn):
        # Se o destino ainda não existe, sua criação também reverte caso
        # haja pagamento, linha inválida ou falha de recálculo.
        with env.conn.transaction():
            return _mover_itens(env, comanda_id, linha_ids, destino_mesa_id)
    return _mover_itens(env, comanda_id, linha_ids, destino_mesa_id)


def _mover_itens(env, comanda_id, linha_ids, destino_mesa_id):
    from mooduo.orm.rest_comanda_lab import transferir_itens
    from .servico import _comanda_aberta, abrir_comanda

    c_o = _comanda_aberta(env, comanda_id)
    if not linha_ids:
        raise RestauranteErro("Marque os itens que vão para a outra mesa.")
    destino = _mesa(env, destino_mesa_id)
    if c_o.mesa_id == destino.id:
        raise RestauranteErro("Os itens já estão nessa mesa.")
    linhas = [i for i in env["rest.comanda_item"].search(Filter.eq("comanda_id", c_o.id), limit=2000) if i.id in set(linha_ids)]
    if len(linhas) != len(set(linha_ids)):
        raise RestauranteErro("Algum item marcado não é desta comanda.")
    if any(i.estado == "cancelado" for i in linhas):
        raise RestauranteErro("Item cancelado não vai para outra mesa.")
    c_d = comanda_aberta_da_mesa(env, destino.id) or abrir_comanda(env, tipo="salao", mesa_id=destino.id)
    transferir_itens(env, c_o, c_d, linhas)
    _recalcular(env, c_o)
    _recalcular(env, c_d)
    n = len(linhas)
    _anotar(c_o, f"{n} item(ns) foram para a {destino.nome}.")
    _anotar(c_d, f"{n} item(ns) vieram da comanda {c_o.nome}.")
    avisar_kds(env)
    return env["rest.comanda"].browse([c_d.id])
