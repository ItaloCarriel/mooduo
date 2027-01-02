"""Conta da comanda: taxa de serviço, divisão e pagamentos (dinheiro, cartão e Pix).

No modo manual o Pix entra recebido na hora, igual dinheiro e cartão, sem gateway.
Com gateway, o Pix é conferido nele (o aviso recebido só dispara a conferência).
Confirmar duas vezes não paga duas vezes.
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from mooduo import clock
from mooduo.orm import Filter
from mooduo.formato import reais

from . import gateways
from .servico import RestauranteErro, _comanda_aberta, _d

CENT = Decimal("0.01")


class PagamentoEmRevisao(RestauranteErro):
    """A escrituração da comanda ainda não foi validada no laboratório."""


def exigir_caixa_revisado(env):
    from ..mooduo_pos_base.caixa import financeiro_em_revisao

    # No LAB, o gancho de caixa não consegue registrar uma venda monetária.
    # Não dependa da visibilidade do caixa pelo operador nem de uma sessão
    # aberta neste instante: uma cobrança pode ser confirmada mais tarde.
    if financeiro_em_revisao(env):
        raise PagamentoEmRevisao(
            "Recebimento e fechamento de comandas em revisão neste laboratório. "
            "Não cobre novamente; confira o pagamento com o responsável."
        )


def _taxa_padrao(env) -> Decimal:
    from ..mooduo_settings.models import get_value

    try:
        return _d(get_value(env, "restaurante.taxa_servico"))
    except Exception:  # noqa: BLE001
        return Decimal("0")


def _pagamentos(env, comanda_id):
    return list(env["rest.pagamento"].search(Filter.eq("comanda_id", comanda_id), order="criado_em, id", limit=500))


def conta(env, comanda_id) -> dict:
    """Subtotal, taxa de serviço, total, quanto já foi pago, o Pix em espera e o que falta."""
    c = env["rest.comanda"].browse([comanda_id])
    if not c:
        raise RestauranteErro("Comanda não encontrada nesta empresa.")
    pct = c.taxa_servico_pct if c.taxa_servico_pct is not None else (_taxa_padrao(env) if c.tipo == "salao" else Decimal("0"))
    subtotal = _d(c.total)
    taxa = (subtotal * _d(pct) / 100).quantize(CENT, ROUND_HALF_UP)
    pags = _pagamentos(env, comanda_id)
    pago = sum((_d(p.valor) for p in pags if p.estado == "pago"), Decimal("0"))
    pendente = sum((_d(p.valor) for p in pags if p.estado == "pendente"), Decimal("0"))
    total = subtotal + taxa
    return {"subtotal": subtotal, "taxa_pct": _d(pct), "taxa": taxa, "total": total, "pago": pago, "pendente": pendente,
            "restante": max(total - pago - pendente, Decimal("0")), "a_pagar": max(total - pago, Decimal("0"))}


def definir_taxa(env, comanda_id, pct) -> None:
    """Muda a taxa desta comanda (0 quando o cliente recusa)."""
    comanda = _comanda_aberta(env, comanda_id)
    from mooduo.orm.operacoes import modo_lab
    from mooduo.orm.rest_comanda_lab import TaxaComPagamento, definir_taxa_nativa

    if modo_lab(env.conn):
        try:
            pct = _d(pct)
        except (InvalidOperation, ValueError, TypeError):
            raise RestauranteErro("A taxa de serviço fica entre 0 e 30%.") from None
        if not pct.is_finite() or not 0 <= pct <= 30:
            raise RestauranteErro("A taxa de serviço fica entre 0 e 30%.")
        try:
            definir_taxa_nativa(env, comanda, pct)
        except TaxaComPagamento as exc:
            raise RestauranteErro(str(exc)) from exc
        return
    pct = _d(pct)
    if pct < 0 or pct > 30:
        raise RestauranteErro("A taxa de serviço fica entre 0 e 30%.")
    if any(p.estado != "cancelado" for p in _pagamentos(env, comanda_id)):
        raise RestauranteErro("A conta já tem pagamento. Cancele-os para mudar a taxa.")
    comanda.write({"taxa_servico_pct": pct})


def dividir_igual(env, comanda_id, partes: int) -> list[Decimal]:
    """Divide o que falta pagar em partes iguais; os centavos que sobram vão para as primeiras."""
    from ..mooduo_settings.models import get_value

    if get_value(env, "restaurante.dividir_conta") is False:
        raise RestauranteErro("A divisão de conta está desligada nas configurações.")
    if not isinstance(partes, int) or partes < 2 or partes > 30:
        raise RestauranteErro("Divida entre 2 e 30 pessoas.")
    restante = conta(env, comanda_id)["restante"]
    if restante <= 0:
        raise RestauranteErro("Não há nada a dividir.")
    centavos = int((restante * 100).to_integral_value())
    base, sobra = divmod(centavos, partes)
    return [Decimal(base + (1 if i < sobra else 0)) / 100 for i in range(partes)]


def _gateway(env, gateway: gateways.GatewayPix | None = None) -> gateways.GatewayPix | None:
    """O gateway da empresa; configuração incompleta (sem token/e-mail) é erro do operador, não falha do sistema."""
    try:
        return gateway or gateways.do_ambiente(env)
    except gateways.GatewayErro as exc:
        raise RestauranteErro(str(exc)) from None


def _pix_manual(env) -> bool:
    from ..mooduo_settings.models import get_value

    return (get_value(env, "restaurante.pix_gateway") or "manual") == "manual"


def registrar_pagamento(env, comanda_id, forma: str, valor, *, pessoa: str = "", client_request_id: str | None = None,
                        gateway: gateways.GatewayPix | None = None):
    """Dinheiro, cartão e Pix manual entram pagos. Pix com gateway gera a cobrança e fica pendente."""
    if client_request_id:
        feito = env["rest.pagamento"].search(Filter.eq("client_request_id", client_request_id), limit=1)
        if feito:
            return feito
    comanda = _comanda_aberta(env, comanda_id)
    if forma not in ("dinheiro", "cartao_credito", "cartao_debito", "pix"):
        raise RestauranteErro("Escolha dinheiro, cartão ou Pix.")
    valor = _d(valor).quantize(CENT, ROUND_HALF_UP)
    if valor <= 0:
        raise RestauranteErro("O valor precisa ser maior que zero.")
    c = conta(env, comanda_id)
    if c["total"] <= 0:
        raise RestauranteErro("A conta está zerada.")
    if valor > c["restante"]:
        raise RestauranteErro(f"O valor passa do que falta pagar ({reais(c['restante'])}).")
    exigir_caixa_revisado(env)
    agora = clock.now()
    vals = {"comanda_id": comanda.id, "forma": forma, "valor": valor, "pessoa": pessoa or None,
            "client_request_id": client_request_id or None, "criado_em": agora}
    if forma == "pix" and gateway is None and _pix_manual(env):
        vals.update({"estado": "pago", "pago_em": agora})
    elif forma == "pix":
        gw = _gateway(env, gateway)
        if gw is None:
            raise RestauranteErro("O Pix está desligado. Escolha o gateway em Configurações › Restaurante.")
        ref = client_request_id or f"{comanda.id}-{len(_pagamentos(env, comanda_id)) + 1}"
        try:
            cob = gw.criar(valor, f"Comanda {comanda.nome}", str(ref))
        except gateways.GatewayErro as exc:
            raise RestauranteErro(str(exc)) from None
        vals.update({"estado": "pendente", "pix_id": cob["id"], "pix_copia_cola": cob["copia_cola"]})
    else:
        vals.update({"estado": "pago", "pago_em": agora})
    return env["rest.pagamento"].create(vals)


def confirmar_pix(env, pagamento_id, gateway: gateways.GatewayPix | None = None) -> bool:
    """Pergunta ao gateway e, se pago, baixa o pagamento. Repetir é seguro. Devolve se está pago."""
    p = env["rest.pagamento"].browse([pagamento_id])
    if not p or p.forma != "pix":
        raise RestauranteErro("Pagamento Pix não encontrado.")
    if p.estado == "pago":
        return True
    if p.estado == "cancelado":
        raise RestauranteErro("Este Pix foi cancelado.")
    exigir_caixa_revisado(env)
    gw = _gateway(env, gateway)
    if gw is None:
        raise RestauranteErro("O Pix está desligado. Escolha o gateway em Configurações › Restaurante.")
    try:
        quitou = gw.pago(p.pix_id)
    except gateways.GatewayErro as exc:
        raise RestauranteErro(str(exc)) from None
    if quitou:
        p.write({"estado": "pago", "pago_em": clock.now()})
    return quitou


def confirmar_pix_por_codigo(env, pix_id: str, gateway=None) -> bool:
    """Para o aviso do gateway: acha o pagamento pelo código e confere. Código desconhecido não faz nada."""
    p = env["rest.pagamento"].search(Filter.eq("pix_id", pix_id), limit=1)
    return confirmar_pix(env, p.id, gateway) if p else False


def cancelar_pagamento(env, pagamento_id) -> None:
    """Só cancela o que ainda não foi pago (Pix pendente). Pagamento recebido não se apaga aqui."""
    p = env["rest.pagamento"].browse([pagamento_id])
    if not p:
        raise RestauranteErro("Pagamento não encontrado.")
    _comanda_aberta(env, p.comanda_id)
    if p.estado == "pago":
        raise RestauranteErro("Este pagamento já foi recebido e não pode ser cancelado aqui.")
    from mooduo.orm.operacoes import modo_lab

    if modo_lab(env.conn):
        if p.estado == "cancelado":
            return
        exigir_caixa_revisado(env)
    p.write({"estado": "cancelado"})


_ROTULO_FORMA = {"dinheiro": "Dinheiro", "cartao_credito": "Cartão de crédito", "cartao_debito": "Cartão de débito",
                 "pix": "Pix", "online": "Pago no aplicativo"}


def dados_da_conferencia(env, comanda_id) -> dict:
    """Tudo o que a folha de conferência mostra ao cliente: itens, taxa, total e o que já foi pago."""
    c = env["rest.comanda"].browse([comanda_id])
    if not c:
        raise RestauranteErro("Comanda não encontrada nesta empresa.")
    resumo = conta(env, comanda_id)
    mesa = env["rest.mesa"].browse([c.mesa_id]) if c.mesa_id else None
    empresa = env["core.company"].browse([env.company_id])
    itens = [{"quantidade": f"{i.quantidade.normalize():f}", "descricao": i.descricao, "unitario": i.preco_unitario,
              "subtotal": i.subtotal, "modificadores": [m.get("nome", "") for m in (i.modificadores or [])],
              "observacao": i.observacao or ""}
             for i in env["rest.comanda_item"].search(Filter.eq("comanda_id", comanda_id), order="sequencia, id", limit=500)
             if i.estado != "cancelado"]
    pagamentos = [{"forma": _ROTULO_FORMA.get(p.forma, p.forma), "pessoa": p.pessoa or "", "valor": p.valor, "estado": p.estado}
                  for p in _pagamentos(env, comanda_id) if p.estado != "cancelado"]
    return {"id": c.id, "comanda": c.nome, "tipo": c.tipo, "mesa": mesa.nome if mesa else "", "cliente": c.cliente_nome or "",
            "aberta_em": c.aberta_em, "agora": clock.now(), "empresa": empresa.nome_fantasia or empresa.razao_social,
            "cnpj": getattr(empresa, "cnpj", None) or "", "itens": itens, "pagamentos": pagamentos,
            "subtotal": resumo["subtotal"], "taxa_pct": resumo["taxa_pct"], "taxa": resumo["taxa"], "total": resumo["total"],
            "restante": resumo["restante"], "pago": resumo["pago"]}

