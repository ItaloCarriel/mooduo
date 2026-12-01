"""Terminal do garçom com fila local: o aparelho guarda as operações quando falta conexão e envia em lote depois.

Cada operação leva uma chave única criada no aparelho. A chave já vista não é refeita (devolve o resultado de antes), então
reenviar depois de uma queda de rede nunca duplica item. A operação recusada por regra (item indisponível, mesa fechada…)
volta com o motivo para o garçom ver; erro inesperado desfaz o lote inteiro e o aparelho tenta de novo.
"""

from __future__ import annotations

import uuid
from decimal import Decimal

from mooduo import clock
from mooduo.orm import Filter

from . import salao as SL
from .servico import RestauranteErro, adicionar_item, enviar_a_cozinha

MAX_LOTE = 200


def _uuid(v, rotulo: str):
    try:
        return uuid.UUID(str(v))
    except (ValueError, TypeError):
        raise RestauranteErro(f"{rotulo} inválido.") from None


def _comanda_da_op(env, op: dict):
    if op.get("mesa_id"):
        return SL.abrir_mesa(env, _uuid(op["mesa_id"], "Mesa"))
    if op.get("comanda_id"):
        c = env["rest.comanda"].browse([_uuid(op["comanda_id"], "Comanda")])
        if not c:
            raise RestauranteErro("Comanda não encontrada nesta empresa.")
        return c
    raise RestauranteErro("Informe a mesa ou a comanda.")


def _executar(env, op: dict) -> None:
    tipo = op.get("tipo")
    if tipo == "abrir_mesa":
        _comanda_da_op(env, op)
    elif tipo == "lancar":
        comanda = _comanda_da_op(env, op)
        mods = [_uuid(m, "Opção") for m in (op.get("modificadores") or [])]
        adicionar_item(env, comanda.id, _uuid(op.get("item_id"), "Item"), quantidade=op.get("quantidade") or 1,
                       modificadores=mods, observacao=str(op.get("observacao") or "")[:120])
    elif tipo == "enviar":
        enviar_a_cozinha(env, _comanda_da_op(env, op).id)
    else:
        raise RestauranteErro("Operação desconhecida.")


def aplicar_lote(env, operacoes: list[dict]) -> list[dict]:
    """Aplica as operações na ordem. Devolve, para cada uma: ``{chave, ok, erro, repetida}``."""
    if not isinstance(operacoes, list) or len(operacoes) > MAX_LOTE:
        raise RestauranteErro(f"Envie até {MAX_LOTE} operações por vez.")
    saida = []
    for op in operacoes:
        chave = str((op or {}).get("chave") or "")
        if not chave or len(chave) > 80:
            saida.append({"chave": chave, "ok": False, "erro": "Operação sem chave.", "repetida": False})
            continue
        antes = env["rest.terminal_op"].search(Filter.eq("chave", chave), limit=1)
        if antes:
            saida.append({"chave": chave, "ok": bool(antes.ok), "erro": antes.erro, "repetida": True})
            continue
        try:
            with env.conn.transaction():                        # a operação recusada não deixa nada pela metade
                _executar(env, op)
            ok, erro = True, None
        except RestauranteErro as exc:
            ok, erro = False, str(exc)
        env["rest.terminal_op"].create({"chave": chave, "tipo": str(op.get("tipo") or "")[:30], "ok": ok, "erro": erro,
                                        "criado_em": clock.now()})
        saida.append({"chave": chave, "ok": ok, "erro": erro, "repetida": False})
    return saida


def dados_do_terminal(env) -> dict:
    """O que o aparelho guarda para trabalhar sem conexão: mesas (com a comanda aberta) e o cardápio de agora."""
    def _s(v):
        return str(v) if isinstance(v, (Decimal, uuid.UUID)) else v

    mesas = [{"id": str(m["id"]), "nome": m["nome"], "lugares": m["lugares"], "ocupada": bool(m["comanda_id"]),
              "comanda": m["comanda"], "linha": m["linha"], "coluna": m["coluna"], "total": _s(m["total"]),
              "esperando": m["esperando"], "chamado": m["chamado"]} for m in SL.mapa(env)]
    fotos_cat = SL.fotos_das_categorias(env)
    cardapio = [{"categoria": cat, "foto": str(fotos_cat[cat]) if cat in fotos_cat else None, "itens": [
        {"id": str(i["id"]), "nome": i["nome"], "preco": _s(i["preco"]), "descricao": i["descricao"], "foto": i["foto"],
         "v": i["v"], "tempo": i["tempo"], "porcao": i["porcao"], "calorias": i["calorias"], "contem": i["contem"],
         "dieta": i["dieta"], "alcool": i["alcool"],
         "grupos": [{"id": str(g["id"]), "nome": g["nome"], "minimo": g["minimo"], "maximo": g["maximo"],
                     "opcoes": [{"id": str(o["id"]), "nome": o["nome"], "extra": _s(o["extra"])} for o in g["opcoes"]]}
                    for g in i["grupos"]]} for i in lista]} for cat, lista in SL.cardapio_disponivel(env)]
    return {"gerado_em": clock.now().isoformat(), "mesas": mesas, "cardapio": cardapio}
