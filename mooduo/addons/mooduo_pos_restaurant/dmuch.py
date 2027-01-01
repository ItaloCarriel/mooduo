"""Pedidos da Delivery Much no restaurante.

A API da Delivery Much (versão 2.0) não tem webhook: o sistema faz polling em ``GET /orders`` a cada 30 segundos, cria a
comanda de delivery ou retirada, avisa a Delivery Much que recebeu (``/receive``) e o atendente aceita (``/accept``),
marca como pronto (``/ready``) ou recusa (``/cancel``, só antes do aceite). Pedido não aceito em 15 minutos a plataforma
cancela e põe a loja offline, por isso o prazo aparece na tela. A entrega é da logística da Delivery Much.

O status do pedido é conferido a cada busca: cancelamento (por tempo, pela loja ou pelo painel) encerra a comanda, e
"entregue" fecha a conta quando está quitada. O CPF/CNPJ do cliente chega depois do aceite e vai para a nota.

Autenticação, rotas e campos seguem a especificação pública (api-v2.yaml) e o PDF de orientações, mas a integração só
foi exercitada contra respostas simuladas: o aplicativo precisa de credenciais de desenvolvimento e de homologação da
Delivery Much (ver docs/restaurante/INTEGRACAO_DELIVERY_MUCH.md).
"""

from __future__ import annotations

import base64
import datetime as dt
import json
import logging
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from decimal import ROUND_HALF_UP, Decimal

from mooduo import clock
from mooduo.orm import Filter
from mooduo.orm.operacoes import modo_lab
from mooduo.orm.rest_pagamento_lab import criar_online
from mooduo.formato import reais

from .ifood import _entregar_itens, cancelar_pedido_externo, conferir_cancelamento_externo
from .servico import RestauranteErro, _d, _recalcular, avisar_kds, enviar_a_cozinha, fechar_comanda

log = logging.getLogger("mooduo.dmuch")
CENT = Decimal("0.01")
PRAZO_ACEITE = dt.timedelta(minutes=15)
INTERVALO_MIN_S = 30
UUID_RX = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
AMBIENTES = {
    "teste": {"auth": "https://devmuch-api.auth0.com", "api": "https://api.devmuch.io"},
    "producao": {"auth": "https://auth.deliverymuch.com.br", "api": "https://api.deliverymuch.com.br"},
}
ACAO_DM = {"confirm": "accept", "readyToPickup": "ready"}          # nomes do iFood -> rotas da Delivery Much
PREFIXO = "dm:"


class DmuchErro(RestauranteErro):
    """Falha ao falar com a Delivery Much, com texto pronto para o operador."""


_tokens: dict[tuple, tuple[str, float]] = {}


def uuids_do_token(token: str) -> list[str]:
    """Os UUIDs das lojas do usuário: a Delivery Much os coloca em uma lista nas claims do JWT."""
    try:
        corpo = token.split(".")[1]
        payload = json.loads(base64.urlsafe_b64decode(corpo + "=" * (-len(corpo) % 4)).decode())
    except (IndexError, ValueError):
        return []
    achados: list[str] = []

    def varrer(v):
        if isinstance(v, dict):
            for x in v.values():
                varrer(x)
        elif isinstance(v, list):
            for x in v:
                if isinstance(x, str) and UUID_RX.match(x):
                    achados.append(x.lower())
                else:
                    varrer(x)

    varrer(payload)
    return list(dict.fromkeys(achados))


class Cliente:
    def __init__(self, client_id: str, client_secret: str, usuario: str, senha: str, ambiente: str = "teste", abrir=None):
        if not (client_id and client_secret):
            raise DmuchErro("Informe o Client ID e o Client Secret da Delivery Much em Configurações › Restaurante.")
        if not (usuario and senha):
            raise DmuchErro("Informe o usuário e a senha da loja na Delivery Much em Configurações › Restaurante.")
        self.url = AMBIENTES.get(ambiente, AMBIENTES["teste"])
        self.client_id, self.secret, self.usuario, self.senha = client_id, client_secret, usuario, senha
        self.ambiente = ambiente if ambiente in AMBIENTES else "teste"
        self._abrir = abrir or urllib.request.urlopen

    def _enviar(self, req: urllib.request.Request) -> tuple[int, bytes]:
        try:
            with self._abrir(req, timeout=20) as r:
                return int(getattr(r, "status", 200) or 200), r.read()
        except urllib.error.HTTPError as exc:
            if exc.code in (401, 403):
                _tokens.pop((self.ambiente, self.client_id, self.usuario), None)
                raise DmuchErro("A Delivery Much recusou o acesso (%s). Confira as credenciais; muitas tentativas bloqueiam o "
                                "usuário, e quem desbloqueia é a Delivery Much." % exc.code) from None
            if exc.code == 429:
                raise DmuchErro("A Delivery Much pediu para esperar (muitas chamadas). Tentaremos de novo.") from None
            raise DmuchErro(f"A Delivery Much recusou o pedido (código {exc.code}).") from None
        except (urllib.error.URLError, TimeoutError, OSError):
            raise DmuchErro("Sem conexão com a Delivery Much. Tentaremos de novo.") from None

    def _token(self) -> str:
        chave = (self.ambiente, self.client_id, self.usuario)
        t = _tokens.get(chave)
        if t and t[1] > time.time() + 60:
            return t[0]
        corpo = json.dumps({"grant_type": "password", "client_id": self.client_id, "client_secret": self.secret,
                            "username": self.usuario, "password": self.senha}).encode()
        req = urllib.request.Request(self.url["auth"] + "/oauth/token", data=corpo, method="POST")
        req.add_header("Content-Type", "application/json")
        _s, dados = self._enviar(req)
        try:
            r = json.loads(dados.decode() or "{}")
            token = r["access_token"]
        except (ValueError, KeyError):
            raise DmuchErro("A Delivery Much não devolveu o token de acesso.") from None
        _tokens[chave] = (token, time.time() + int(r.get("expires_in") or 3600))
        return token

    def _chamar(self, metodo: str, caminho: str, corpo=None, consulta: dict | None = None):
        url = self.url["api"] + caminho + (("?" + urllib.parse.urlencode(consulta)) if consulta else "")
        req = urllib.request.Request(url, method=metodo, data=json.dumps(corpo).encode() if corpo is not None else None)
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

    def lojas(self) -> list[str]:
        return uuids_do_token(self._token())

    def pedidos(self, loja: str | None = None) -> list[dict]:
        r = self._chamar("GET", "/orders", consulta={"company.id": loja} if loja else None)
        if isinstance(r, dict):
            r = r.get("orders") or r.get("data") or r.get("items") or []
        return r or []

    def receber(self, pedido_id: str) -> None:
        self._chamar("PATCH", f"/orders/{pedido_id}/receive")

    def acao(self, ifood_id: str, acao: str) -> None:
        """Mesma interface do iFood: ``confirm`` aceita e ``readyToPickup`` marca pronto (a entrega é da Delivery Much)."""
        rota = ACAO_DM.get(acao)
        if not rota:
            raise DmuchErro("Ação desconhecida ou que a Delivery Much faz sozinha.")
        self._chamar("PATCH", f"/orders/{ifood_id.removeprefix(PREFIXO)}/{rota}")

    def cancelar(self, ifood_id: str, motivo: str) -> None:
        self._chamar("PATCH", f"/orders/{ifood_id.removeprefix(PREFIXO)}/cancel", {"cancellation_description": motivo[:200]})

    def loja_online(self, loja: str, ligada: bool) -> None:
        self._chamar("PATCH", f"/companies/{loja}/{'online' if ligada else 'offline'}")

    def tempos(self, loja: str, entrega: int | None, retirada: int | None) -> None:
        corpo = {k: int(v) for k, v in (("delivery_time", entrega), ("pickup_time", retirada)) if v}
        if not corpo:
            raise DmuchErro("Informe o tempo de entrega e/ou de retirada, em minutos.")
        self._chamar("PATCH", f"/companies/{loja}", corpo)


def _cfg(env, chave: str):
    from ..mooduo_settings.models import get_value

    try:
        return get_value(env, "restaurante." + chave)
    except Exception:  # noqa: BLE001
        return None


def do_ambiente(env, abrir=None) -> Cliente:
    return Cliente(str(_cfg(env, "dmuch_client_id") or ""), str(_cfg(env, "dmuch_client_secret") or ""),
                   str(_cfg(env, "dmuch_usuario") or ""), str(_cfg(env, "dmuch_senha") or ""),
                   str(_cfg(env, "dmuch_ambiente") or "teste"), abrir)


def loja_da_empresa(env, cliente: Cliente) -> str | None:
    """A loja configurada ou, na falta, a única loja do token. Mais de uma sem escolha: erro claro."""
    fixa = str(_cfg(env, "dmuch_loja") or "").strip().lower()
    if fixa:
        return fixa
    lojas = cliente.lojas()
    if len(lojas) == 1:
        return lojas[0]
    if len(lojas) > 1:
        raise DmuchErro("O usuário tem mais de uma loja na Delivery Much: informe o código da loja em Configurações › Restaurante.")
    return None


# ------------------------------------------------------------------ pedido -> comanda
def _data(v) -> dt.datetime | None:
    try:
        return dt.datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except (ValueError, TypeError):
        return None


def _produtos(det: dict) -> list[dict]:
    p = det.get("products") or []
    return [p] if isinstance(p, dict) else list(p)


def _preco_unitario(produtos: list[dict], subtotal: Decimal) -> tuple[bool, bool]:
    """(total_price é unitário?, bate com o subtotal?). A documentação diz "unitário, considerando quantidade": o subtotal
    do pedido decide qual leitura vale; sem coincidência, vale o total da linha."""
    linha = sum((_d(p.get("total_price")) for p in produtos), Decimal("0"))
    unitario = sum((_d(p.get("total_price")) * _d(p.get("quantity") or 1) for p in produtos), Decimal("0"))
    if abs(unitario - subtotal) < Decimal("0.02") and abs(linha - subtotal) >= Decimal("0.02"):
        return True, True
    return False, abs(linha - subtotal) < Decimal("0.02")


def _modificadores(prod: dict) -> list[dict]:
    mods = []
    for g in prod.get("groups") or []:
        for sg in g.get("subgroups") or []:
            for it in sg.get("items") or []:
                q = int(_d(it.get("quantity") or 1))
                mods.append({"id": str(it.get("id") or ""), "grupo": g.get("name") or sg.get("name") or "",
                             "nome": (it.get("name") or "") + (f" x{q}" if q > 1 else ""),
                             "preco_extra": str((_d(it.get("price")) * max(q, 1)).quantize(CENT, ROUND_HALF_UP))})
    return mods


def estado_local(det: dict) -> str:
    if det.get("status") == "CANCELED":
        return "CANCELLED"
    stage = det.get("stage")
    if det.get("status") == "CLOSED" or stage == "DELIVERED":
        return "CONCLUDED"
    return {"CONFIRMED": "CONFIRMED", "READY": "READY_TO_PICKUP"}.get(stage, "PLACED")


def _cpf(det: dict) -> str | None:
    bruto = re.sub(r"\D", "", str(det.get("invoice_document_number") or (det.get("consumer") or {}).get("cpf") or ""))
    return bruto if len(bruto) in (11, 14) else None


def importar_pedido(env, det: dict):
    """Cria a comanda e o registro do pedido. O mesmo pedido (mesmo código) devolve o que já existe."""
    if modo_lab(env.conn):
        with env.conn.transaction():
            return _importar_pedido(env, det)
    return _importar_pedido(env, det)


def _importar_pedido(env, det: dict):
    oid = str(det.get("id") or "")
    if not oid:
        raise DmuchErro("Pedido da Delivery Much sem código.")
    chave = PREFIXO + oid
    feito = env["rest.ifood_pedido"].search(Filter.eq("ifood_id", chave), limit=1)
    if feito:
        return feito
    entrega = det.get("delivery_form") or {}
    metodo = entrega.get("method") or "DELIVERY"
    if metodo not in ("DELIVERY", "PICKUP"):
        raise DmuchErro(f"Tipo de entrega ainda não tratado: {metodo}.")
    cliente = det.get("consumer") or {}
    end = entrega.get("address") or {}
    endereco = ", ".join(x for x in (", ".join(y for y in (end.get("street"), end.get("number")) if y), end.get("district"),
                                     end.get("complement"), end.get("city"), end.get("reference")) if x) or None
    codigo = str(det.get("code") or oid[:8])
    pagto = det.get("payment") or {}
    forma = ((pagto.get("payment_form") or {}).get("method")) or "MONEY"
    comanda = env["rest.comanda"].create({
        "tipo": "delivery" if metodo == "DELIVERY" else "retirada", "cliente_nome": cliente.get("name") or None,
        "client_request_id": f"dmuch-{oid}", "observacao": f"Delivery Much #{codigo}", "consumidor_cpf": _cpf(det),
    })
    produtos = _produtos(det)
    subtotal_api = _d(pagto.get("subtotal"))
    unitario, confere = _preco_unitario(produtos, subtotal_api)
    sem_codigo = 0
    for n, p in enumerate(produtos, start=1):
        erp = str(p.get("id_erp") or "")
        achado = env["rest.item"].search(Filter.eq("codigo_dmuch", erp), limit=1) if erp else None
        if not achado:
            sem_codigo += 1
        qtd = _d(p.get("quantity") or 1) or Decimal("1")
        preco = _d(p.get("total_price"))
        unit = (preco if unitario else (preco / qtd)).quantize(CENT, ROUND_HALF_UP)
        tamanho = (((p.get("size_options") or {}).get("size")) or {}).get("name")
        env["rest.comanda_item"].create({
            "comanda_id": comanda.id, "sequencia": n * 10, "item_id": achado.id if achado else None,
            "descricao": (p.get("name") or "Item da Delivery Much") + (f" ({tamanho})" if tamanho else ""),
            "estacao": achado.estacao if achado else "cozinha", "quantidade": qtd, "preco_unitario": unit,
            "modificadores": _modificadores(p), "observacao": (p.get("comment") or None), "origem": "ifood",
            "estado": "novo", "subtotal": (unit * qtd).quantize(CENT, ROUND_HALF_UP),
        })
    total_itens = _recalcular(env, comanda)
    total = _d(pagto.get("total"))
    online = forma == "ONLINE"
    if online and total_itens > 0:
        agora = clock.now()
        criar_online(env, comanda, {
            "comanda_id": comanda.id, "forma": "online", "valor": min(total, total_itens), "pessoa": "Delivery Much",
            "estado": "pago", "criado_em": agora, "pago_em": agora, "client_request_id": f"dmuch-pg-{oid}"})
    agora = clock.now()
    criado = _data(det.get("created_at")) or agora
    nota = None if confere else "Conferir os valores: a soma dos itens difere do subtotal informado pela Delivery Much."
    troco = _d((pagto.get("payment_form") or {}).get("change") or pagto.get("change"))
    obs = (f"Pagamento: {'online' if online else ('máquina' if forma == 'MACHINE' else 'dinheiro')}"
           + (f", troco para {reais(troco)}" if troco > 0 and forma == "MONEY" else ""))
    pedido = env["rest.ifood_pedido"].create({
        "canal": "dmuch", "ifood_id": chave, "display_id": codigo, "comanda_id": comanda.id, "estado": estado_local(det),
        "tipo": "DELIVERY" if metodo == "DELIVERY" else "TAKEOUT", "entregue_por": "DELIVERY_MUCH",
        "cliente_nome": cliente.get("name"), "telefone": cliente.get("phone"), "endereco": endereco, "observacao": obs,
        "total_itens": total_itens, "taxa_entrega": _d(pagto.get("delivery")),
        "beneficios": _d((pagto.get("coupon") or {}).get("discount")), "total_ifood": total,
        "pago_online": total if online else Decimal("0"), "a_cobrar": Decimal("0") if online else total,
        "sem_codigo": sem_codigo, "recebido_em": agora, "confirmar_ate": criado + PRAZO_ACEITE, "erro": nota,
    })
    avisar_kds(env)
    return pedido


# ------------------------------------------------------------------ conferência do status
def _conciliar(env, p, det: dict) -> None:
    """Põe o pedido local de acordo com o status que a Delivery Much mostra (aceite pelo gestor, cancelamento, entrega)."""
    novo = estado_local(det)
    if modo_lab(env.conn) and novo == "CANCELLED" and p.estado not in ("CANCELLED", "CONCLUDED"):
        conferir_cancelamento_externo(env, p)
    cpf = _cpf(det)
    if cpf and p.comanda_id:
        comanda = env["rest.comanda"].browse([p.comanda_id])
        if comanda.estado == "aberta" and comanda.consumidor_cpf != cpf:
            comanda.write({"consumidor_cpf": cpf})
    if cpf is None and (det.get("consumer") or {}).get("phone") and not p.telefone:
        p.write({"telefone": det["consumer"]["phone"]})
    if novo == p.estado or p.estado in ("CANCELLED", "CONCLUDED"):
        return
    if novo == "CANCELLED":
        motivo = det.get("cancellation_description") or det.get("cancellation_description_consumer") or {
            "TIME_OUT": "Não aceito em 15 minutos", "COMPANY": "Rejeitado pela loja", "PANEL": "Cancelado pelo painel"
        }.get(det.get("cancellation_reason"), "Cancelado pela Delivery Much")
        cancelar_pedido_externo(env, p, motivo)
        return
    p.write({"estado": novo})
    if novo in ("CONFIRMED", "READY_TO_PICKUP") and p.comanda_id:      # aceito fora do sistema: vai para a cozinha também
        if env["rest.comanda"].browse([p.comanda_id]).estado == "aberta":
            try:
                enviar_a_cozinha(env, p.comanda_id)
            except RestauranteErro:
                pass
    if novo == "CONCLUDED":
        _entregar_itens(env, p)
        try:
            fechar_comanda(env, p.comanda_id)
        except RestauranteErro as exc:
            p.write({"erro": f"Comanda não fechada sozinha: {exc}"[:500]})


def sincronizar(env, cliente: Cliente | None = None) -> dict:
    """Busca os pedidos, cria os novos, confere o status dos conhecidos e avisa a Delivery Much que recebeu."""
    cliente = cliente or do_ambiente(env)
    loja = loja_da_empresa(env, cliente)
    pedidos = cliente.pedidos(loja)
    novos = falhas = 0
    for det in pedidos:
        try:
            with env.conn.transaction():                              # um pedido ruim não desfaz os outros
                chave = PREFIXO + str(det.get("id") or "")
                p = env["rest.ifood_pedido"].search(Filter.eq("ifood_id", chave), limit=1)
                if p:
                    _conciliar(env, p, det)
                elif det.get("status") == "OPENED":
                    p = importar_pedido(env, det)
                    novos += 1
                    if _cfg(env, "dmuch_confirmar_auto") and p.estado == "PLACED":
                        from .ifood import aceitar

                        aceitar(env, p.id, cliente)
            if p and not det.get("integrated"):
                try:
                    cliente.receber(str(det["id"]))                   # fora da transação: falha só repete no próximo ciclo
                except DmuchErro as exc:
                    log.warning("receive do pedido %s: %s", det.get("id"), exc)
        except Exception as exc:  # noqa: BLE001
            falhas += 1
            log.warning("pedido %s da Delivery Much não tratado: %s", det.get("id"), exc)
    return {"recebidos": len(pedidos), "novos": novos, "falhas": falhas}


# ------------------------------------------------------------------ ações do atendente
def recusar(env, pedido_id, motivo: str, cliente: Cliente | None = None):
    """Rejeita o pedido (só antes do aceite) e encerra a comanda."""
    p = env["rest.ifood_pedido"].browse([pedido_id])
    if not p or p.canal != "dmuch":
        raise RestauranteErro("Pedido da Delivery Much não encontrado.")
    if p.estado != "PLACED":
        raise RestauranteErro("A Delivery Much só deixa recusar o pedido que ainda aguarda aceite.")
    if not (motivo or "").strip():
        raise RestauranteErro("Informe o motivo da recusa.")
    if modo_lab(env.conn):
        conferir_cancelamento_externo(env, p)
    (cliente or do_ambiente(env)).cancelar(p.ifood_id, motivo.strip())
    cancelar_pedido_externo(env, p, motivo.strip())
    return env["rest.ifood_pedido"].browse([p.id])


def loja_aberta(env, ligada: bool, cliente: Cliente | None = None) -> None:
    """Abre ou fecha a loja na Delivery Much. Sem abrir, a loja nunca aparece online no marketplace."""
    cliente = cliente or do_ambiente(env)
    loja = loja_da_empresa(env, cliente)
    if not loja:
        raise DmuchErro("Não achei a loja no token. Informe o código da loja em Configurações › Restaurante.")
    cliente.loja_online(loja, ligada)


def alterar_tempos(env, entrega, retirada, cliente: Cliente | None = None) -> None:
    def minutos(v):
        try:
            n = int(v) if str(v or "").strip() else None
        except ValueError:
            raise DmuchErro("Tempo em minutos, só números.") from None
        if n is not None and not 1 <= n <= 600:
            raise DmuchErro("O tempo fica entre 1 e 600 minutos.")
        return n

    cliente = cliente or do_ambiente(env)
    loja = loja_da_empresa(env, cliente)
    if not loja:
        raise DmuchErro("Não achei a loja no token. Informe o código da loja em Configurações › Restaurante.")
    cliente.tempos(loja, minutos(entrega), minutos(retirada))


_ultimo: dict = {}


def tick_dmuch() -> None:
    """Agendador: percorre as empresas com a Delivery Much ligada, no máximo uma vez a cada 30 s por empresa."""
    from mooduo import db

    with db.init_pool().connection() as conn:
        empresas = [r[0] for r in conn.execute("SELECT id FROM core_company").fetchall()]
    for cid in empresas:
        if time.monotonic() - _ultimo.get(cid, 0) < INTERVALO_MIN_S:
            continue
        try:
            with db.pooled_env(user_id=None, company_id=cid, company_ids=[cid]) as env:
                if "rest.ifood_pedido" not in env or not _cfg(env, "dmuch_ativo"):
                    continue
                _ultimo[cid] = time.monotonic()
                sincronizar(env)
        except Exception:  # noqa: BLE001 — a busca nunca derruba o agendador
            log.exception("busca de pedidos da Delivery Much falhou (empresa %s)", cid)
