"""Pedidos do iFood no restaurante.

O sistema busca os eventos do iFood a cada 30 segundos (polling, que o iFood aceita), cria a comanda de delivery ou
retirada, e depois o atendente confirma, avisa que está pronto e despacha. Cada evento é tratado uma vez só (o código do
evento é único) e só é confirmado ao iFood depois de tratado. O pedido já pago pelo aplicativo entra como pagamento
"online" na conta, até o total dos itens; taxa de entrega e cupons ficam só registrados no pedido.

As chamadas HTTP seguem a documentação do iFood (autenticação por client credentials, ``events:polling``,
``events/acknowledgment``, ``orders/{id}`` e as ações do pedido), mas não foram exercitadas contra a API real: só contra
respostas simuladas. A homologação do aplicativo no iFood é um passo à parte.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import time
import urllib.error
import urllib.parse
import urllib.request
from decimal import ROUND_HALF_UP, Decimal

from mooduo import clock
from mooduo.orm import Filter
from mooduo.orm.operacoes import modo_lab
from mooduo.orm.rest_pagamento_lab import criar_online, pagamentos_cancelamento, cancelar_online

from .servico import RestauranteErro, _d, _recalcular, avisar_kds, enviar_a_cozinha, fechar_comanda

log = logging.getLogger("mooduo.ifood")
BASE = "https://merchant-api.ifood.com.br"
CENT = Decimal("0.01")
PRAZO_CONFIRMAR = dt.timedelta(minutes=8)
INTERVALO_MIN_S = 30


class IfoodErro(RestauranteErro):
    """Falha ao falar com o iFood, com texto pronto para o operador."""


_tokens: dict[str, tuple[str, float]] = {}           # client_id -> (token, expira em segundos de relógio)


class Cliente:
    def __init__(self, client_id: str, client_secret: str, abrir=None):
        if not client_id or not client_secret:
            raise IfoodErro("Informe o Client ID e o Client Secret do iFood em Configurações › Restaurante.")
        self.client_id, self.secret = client_id, client_secret
        self._abrir = abrir or urllib.request.urlopen

    def _enviar(self, req: urllib.request.Request) -> tuple[int, bytes]:
        try:
            with self._abrir(req, timeout=20) as r:
                return int(getattr(r, "status", 200) or 200), r.read()
        except urllib.error.HTTPError as exc:
            if exc.code == 401:
                _tokens.pop(self.client_id, None)
                raise IfoodErro("O iFood recusou as credenciais (401). Confira o Client ID e o Client Secret.") from None
            raise IfoodErro(f"O iFood recusou o pedido (código {exc.code}).") from None
        except (urllib.error.URLError, TimeoutError, OSError):
            raise IfoodErro("Sem conexão com o iFood. Tentaremos de novo.") from None

    def _token(self) -> str:
        t = _tokens.get(self.client_id)
        if t and t[1] > time.time() + 60:
            return t[0]
        corpo = urllib.parse.urlencode({"grantType": "client_credentials", "clientId": self.client_id,
                                        "clientSecret": self.secret}).encode()
        req = urllib.request.Request(BASE + "/authentication/v1.0/oauth/token", data=corpo, method="POST")
        req.add_header("Content-Type", "application/x-www-form-urlencoded")
        _s, dados = self._enviar(req)
        try:
            r = json.loads(dados.decode() or "{}")
            token = r["accessToken"]
        except (ValueError, KeyError):
            raise IfoodErro("O iFood não devolveu o token de acesso.") from None
        _tokens[self.client_id] = (token, time.time() + int(r.get("expiresIn") or 3600))
        return token

    def _chamar(self, metodo: str, caminho: str, corpo=None):
        req = urllib.request.Request(BASE + caminho, method=metodo,
                                     data=json.dumps(corpo).encode() if corpo is not None else None)
        req.add_header("Authorization", f"Bearer {self._token()}")
        if corpo is not None:
            req.add_header("Content-Type", "application/json")
        status, dados = self._enviar(req)
        if status == 204 or not dados:
            return None
        try:
            return json.loads(dados.decode())
        except ValueError:
            return None

    def eventos(self) -> list[dict]:
        return self._chamar("GET", "/events/v1.0/events:polling") or []

    def confirmar_leitura(self, ids: list[str]) -> None:
        if ids:
            self._chamar("POST", "/events/v1.0/events/acknowledgment", [{"id": i} for i in ids])

    def pedido(self, ifood_id: str) -> dict:
        r = self._chamar("GET", f"/order/v1.0/orders/{ifood_id}")
        if not r:
            raise IfoodErro("O iFood não devolveu os dados do pedido.")
        return r

    def acao(self, ifood_id: str, acao: str) -> None:
        if acao not in ("confirm", "startPreparation", "readyToPickup", "dispatch"):
            raise IfoodErro("Ação desconhecida.")
        self._chamar("POST", f"/order/v1.0/orders/{ifood_id}/{acao}")


def _cfg(env, chave: str):
    from ..mooduo_settings.models import get_value

    try:
        return get_value(env, "restaurante." + chave)
    except Exception:  # noqa: BLE001
        return None


def do_ambiente(env, abrir=None) -> Cliente:
    return Cliente(str(_cfg(env, "ifood_client_id") or ""), str(_cfg(env, "ifood_client_secret") or ""), abrir)


# ------------------------------------------------------------------ pedido -> comanda
def _linha_preco(it: dict) -> tuple[Decimal, Decimal]:
    """(quantidade, preço unitário com complementos). ``totalPrice`` já soma os complementos."""
    qtd = _d(it.get("quantity") or 1)
    total = _d(it.get("totalPrice") if it.get("totalPrice") is not None else it.get("price"))
    return qtd, (total / qtd).quantize(CENT, ROUND_HALF_UP) if qtd else Decimal("0")


def importar_pedido(env, det: dict):
    """Cria a comanda e o registro do pedido do iFood. O mesmo pedido (mesmo código) devolve o que já existe."""
    if modo_lab(env.conn):
        with env.conn.transaction():
            return _importar_pedido(env, det)
    return _importar_pedido(env, det)


def _importar_pedido(env, det: dict):
    ifood_id = str(det.get("id") or "")
    if not ifood_id:
        raise IfoodErro("Pedido do iFood sem código.")
    feito = env["rest.ifood_pedido"].search(Filter.eq("ifood_id", ifood_id), limit=1)
    if feito:
        return feito
    tipo_ifood = det.get("orderType") or "DELIVERY"
    if tipo_ifood not in ("DELIVERY", "TAKEOUT"):
        raise IfoodErro(f"Tipo de pedido ainda não tratado: {tipo_ifood}.")
    cliente = det.get("customer") or {}
    entrega = (det.get("delivery") or {})
    end = entrega.get("deliveryAddress") or {}
    endereco = ", ".join(x for x in (end.get("formattedAddress") or end.get("streetName"), end.get("neighborhood"),
                                     end.get("complement"), end.get("city"), end.get("reference")) if x) or None
    display = str(det.get("displayId") or ifood_id[:8])
    comanda = env["rest.comanda"].create({
        "tipo": "delivery" if tipo_ifood == "DELIVERY" else "retirada", "cliente_nome": cliente.get("name") or None,
        "client_request_id": f"ifood-{ifood_id}", "observacao": f"iFood #{display}",
    })
    sem_codigo = 0
    for n, it in enumerate(det.get("items") or [], start=1):
        codigo = str(it.get("externalCode") or "")
        achado = env["rest.item"].search(Filter.eq("codigo_ifood", codigo), limit=1) if codigo else None
        if not achado:
            sem_codigo += 1
        qtd, unit = _linha_preco(it)
        mods = [{"id": str(o.get("id") or ""), "grupo": o.get("groupName") or "",
                 "nome": (o.get("name") or "") + (f" x{int(_d(o.get('quantity') or 1))}" if _d(o.get("quantity") or 1) > 1 else ""),
                 "preco_extra": str(_d(o.get("price")))} for o in (it.get("options") or [])]
        env["rest.comanda_item"].create({
            "comanda_id": comanda.id, "sequencia": n * 10, "item_id": achado.id if achado else None,
            "descricao": it.get("name") or "Item do iFood", "estacao": achado.estacao if achado else "cozinha",
            "quantidade": qtd, "preco_unitario": unit, "modificadores": mods, "observacao": (it.get("observations") or None),
            "origem": "ifood", "estado": "novo", "subtotal": (unit * qtd).quantize(CENT, ROUND_HALF_UP),
        })
    total_itens = _recalcular(env, comanda)
    total = det.get("total") or {}
    pagto = det.get("payments") or {}
    prepago = _d(pagto.get("prepaid"))
    if prepago > 0 and total_itens > 0:
        agora = clock.now()
        criar_online(env, comanda, {
            "comanda_id": comanda.id, "forma": "online", "valor": min(prepago, total_itens), "pessoa": "iFood",
            "estado": "pago", "criado_em": agora, "pago_em": agora, "client_request_id": f"ifood-pg-{ifood_id}"})
    agora = clock.now()
    pedido = env["rest.ifood_pedido"].create({
        "ifood_id": ifood_id, "display_id": display, "comanda_id": comanda.id, "estado": "PLACED", "tipo": tipo_ifood,
        "entregue_por": entrega.get("deliveredBy"), "cliente_nome": cliente.get("name"),
        "telefone": ((cliente.get("phone") or {}).get("number")), "endereco": endereco,
        "observacao": entrega.get("observations") or det.get("extraInfo"),
        "total_itens": total_itens, "taxa_entrega": _d(total.get("deliveryFee")), "beneficios": _d(total.get("benefits")),
        "total_ifood": _d(total.get("orderAmount")), "pago_online": prepago, "a_cobrar": _d(pagto.get("pending")),
        "sem_codigo": sem_codigo, "recebido_em": agora, "confirmar_ate": agora + PRAZO_CONFIRMAR,
    })
    avisar_kds(env)
    return pedido


# ------------------------------------------------------------------ ações do atendente
def _cliente(env, p, cliente):
    """O cliente da plataforma do pedido: iFood ou Delivery Much (a tela de delivery é uma só)."""
    if cliente:
        return cliente
    if getattr(p, "canal", "ifood") == "dmuch":
        from . import dmuch

        return dmuch.do_ambiente(env)
    return do_ambiente(env)


def _pedido(env, pedido_id):
    p = env["rest.ifood_pedido"].browse([pedido_id])
    if not p:
        raise RestauranteErro("Pedido do iFood não encontrado.")
    return p


def aceitar(env, pedido_id, cliente: Cliente | None = None):
    """Confirma no iFood e manda os itens para a cozinha."""
    p = _pedido(env, pedido_id)
    if p.estado != "PLACED":
        raise RestauranteErro("Este pedido já foi confirmado ou encerrado.")
    _cliente(env, p, cliente).acao(p.ifood_id, "confirm")
    p.write({"estado": "CONFIRMED", "erro": None})
    if p.comanda_id and env["rest.comanda"].browse([p.comanda_id]).estado == "aberta":
        try:
            enviar_a_cozinha(env, p.comanda_id)
        except RestauranteErro:
            pass
    return env["rest.ifood_pedido"].browse([p.id])


def avisar_pronto(env, pedido_id, cliente: Cliente | None = None):
    p = _pedido(env, pedido_id)
    if p.estado != "CONFIRMED":
        raise RestauranteErro("Só o pedido confirmado pode ser marcado como pronto.")
    _cliente(env, p, cliente).acao(p.ifood_id, "readyToPickup")
    p.write({"estado": "READY_TO_PICKUP"})
    return env["rest.ifood_pedido"].browse([p.id])


def despachar(env, pedido_id, cliente: Cliente | None = None):
    """Entrega própria: depois do "pronto", avisa que saiu para entrega."""
    p = _pedido(env, pedido_id)
    if p.entregue_por != "MERCHANT":
        raise RestauranteErro("A entrega deste pedido é da logística da Delivery Much." if p.canal == "dmuch"
                              else "A entrega deste pedido é do iFood: ele avisa quando o entregador pega.")
    if p.estado != "READY_TO_PICKUP":
        raise RestauranteErro("Avise que o pedido está pronto antes de despachar.")
    _cliente(env, p, cliente).acao(p.ifood_id, "dispatch")
    p.write({"estado": "DISPATCHED"})
    _entregar_itens(env, p)
    return env["rest.ifood_pedido"].browse([p.id])


def _entregar_itens(env, p) -> None:
    from contextlib import nullcontext

    from mooduo.orm.rest_comanda_lab import entregar_item_marketplace

    with env.conn.transaction() if modo_lab(env.conn) else nullcontext():
        for i in env["rest.comanda_item"].search(Filter.eq("comanda_id", p.comanda_id), limit=500):
            if i.estado in ("novo", "enviado", "preparando", "pronto"):
                entregar_item_marketplace(env, p, i)
        avisar_kds(env)


# ------------------------------------------------------------------ eventos
def _cancelar_comanda(env, p, motivo: str) -> None:
    """O iFood cancelou: encerra a comanda mesmo com item em preparo; estorno online é do iFood."""
    if not p.comanda_id:
        return
    comanda = env["rest.comanda"].browse([p.comanda_id])
    if comanda.estado != "aberta":
        return
    from mooduo.orm.rest_comanda_lab import cancelar_item_marketplace, encerrar, travar

    comanda = travar(env, comanda)
    pags = pagamentos_cancelamento(env, p)
    if pags is None:
        pags = env["rest.pagamento"].search(Filter.eq("comanda_id", comanda.id), limit=200)
    for pg in pags:
        if pg.estado != "cancelado":
            cancelar_online(env, p, pg)
    for i in env["rest.comanda_item"].search(Filter.eq("comanda_id", comanda.id), limit=500):
        if i.estado != "cancelado":
            cancelar_item_marketplace(env, p, i, motivo[:120])
    encerrar(env, comanda, {"estado": "cancelada", "motivo_cancelamento": motivo, "total": 0})
    avisar_kds(env)



def conferir_cancelamento_externo(env, p):
    from mooduo.orm.env import AccessError
    from .conta import PagamentoEmRevisao

    try:
        pagamentos_cancelamento(env, p)
    except AccessError:
        raise PagamentoEmRevisao(
            "Cancelamento do marketplace exige revisão dos pagamentos locais. "
            "Não cobre novamente; confira o pagamento com o responsável."
        ) from None


def cancelar_pedido_externo(env, p, motivo):
    if modo_lab(env.conn):
        with env.conn.transaction():
            conferir_cancelamento_externo(env, p)
            p.write({"estado": "CANCELLED", "erro": None})
            _cancelar_comanda(env, p, motivo)
    else:
        p.write({"estado": "CANCELLED", "erro": None})
        _cancelar_comanda(env, p, motivo)


def processar_evento(env, ev: dict, cliente: Cliente | None = None) -> bool:
    """Trata um evento. Devolve ``False`` se já tinha sido tratado antes."""
    eid = str(ev.get("id") or "")
    if not eid:
        return False
    if env["rest.ifood_evento"].search_count(Filter.eq("evento_id", eid)):
        return False
    codigo = ev.get("code") or ev.get("fullCode") or ""
    ifood_id = str(ev.get("orderId") or "")
    loja = str(_cfg(env, "ifood_merchant_id") or "").strip()
    if loja and ev.get("merchantId") and str(ev["merchantId"]) != loja:
        codigo = "IGNORADO"                                       # evento de outra loja: só registra
    else:
        p = env["rest.ifood_pedido"].search(Filter.eq("ifood_id", ifood_id), limit=1) if ifood_id else None
        if codigo == "PLC" or ev.get("fullCode") == "PLACED":
            novo = importar_pedido(env, (cliente or do_ambiente(env)).pedido(ifood_id))
            if _cfg(env, "ifood_confirmar_auto"):
                aceitar(env, novo.id, cliente)
        elif p:
            if codigo in ("CFM",) and p.estado == "PLACED":
                p.write({"estado": "CONFIRMED"})
            elif codigo == "RTP" and p.estado in ("PLACED", "CONFIRMED"):
                p.write({"estado": "READY_TO_PICKUP"})
            elif codigo == "DSP" and p.estado != "CONCLUDED":
                p.write({"estado": "DISPATCHED"})
                _entregar_itens(env, p)
            elif codigo == "CON":
                p.write({"estado": "CONCLUDED"})
                _entregar_itens(env, p)
                try:
                    fechar_comanda(env, p.comanda_id)
                except RestauranteErro as exc:                       # fica aberta para o atendente conferir a conta
                    p.write({"erro": f"Comanda não fechada sozinha: {exc}"[:500]})
            elif codigo == "CAN":
                motivo = ((ev.get("metadata") or {}).get("CANCEL_REASON")) or "Cancelado pelo iFood"
                cancelar_pedido_externo(env, p, motivo)
    env["rest.ifood_evento"].create({"evento_id": eid, "codigo": codigo, "pedido_ifood": ifood_id or None,
                                     "recebido_em": clock.now()})
    return True


def sincronizar(env, cliente: Cliente | None = None) -> dict:
    """Busca os eventos novos, trata e confirma a leitura dos que deram certo."""
    cliente = cliente or do_ambiente(env)
    eventos = cliente.eventos()
    certos, falhas, novos = [], 0, 0
    for ev in eventos:
        try:
            with env.conn.transaction():                              # um evento ruim não desfaz os outros
                if processar_evento(env, ev, cliente):
                    novos += 1
            certos.append(str(ev.get("id")))
        except Exception as exc:  # noqa: BLE001 — o evento volta no próximo polling
            falhas += 1
            log.warning("evento %s do iFood não tratado: %s", ev.get("id"), exc)
    cliente.confirmar_leitura(certos)
    return {"recebidos": len(eventos), "novos": novos, "falhas": falhas}


_ultimo: dict = {}


def tick_ifood() -> None:
    """Chamado pelo agendador: percorre as empresas com o iFood ligado, no máximo uma vez a cada 30 s por empresa."""
    from mooduo import db

    with db.init_pool().connection() as conn:
        empresas = [r[0] for r in conn.execute("SELECT id FROM core_company").fetchall()]
    for cid in empresas:
        if time.monotonic() - _ultimo.get(cid, 0) < INTERVALO_MIN_S:
            continue
        try:
            with db.pooled_env(user_id=None, company_id=cid, company_ids=[cid]) as env:
                if "rest.ifood_pedido" not in env or not _cfg(env, "ifood_ativo"):
                    continue
                _ultimo[cid] = time.monotonic()
                sincronizar(env)
        except Exception:  # noqa: BLE001 — a busca nunca derruba o agendador
            log.exception("busca de pedidos do iFood falhou (empresa %s)", cid)
    try:                                           # a Delivery Much usa o mesmo agendador e a mesma tela
        from .dmuch import tick_dmuch

        tick_dmuch()
    except Exception:  # noqa: BLE001
        log.exception("busca da Delivery Much falhou")
