"""Painel de compras restrito a documentos próprios, no laboratório.

Sem agregados cruzados de estoque, vendas, caixa, entrada fiscal ou
faturas. Não reaproveita o builder executivo enquanto esses caminhos
não forem auditados, nem usa ACL interna para ocultar linhas.
"""
from collections import Counter
from datetime import date
from decimal import Decimal, InvalidOperation

from ..addons.mooduo_fatura.models import ESTADOS_PEDIDO
from ..orm import AccessError, Filter
from ..orm.custo_compras_lab import ITEM, PEDIDO, permitido

LIMITE = 300
PARAMETROS = frozenset(("periodo", "de", "ate", "estado"))


def validar_parametros(params):
    if any(k not in PARAMETROS for k in params):
        raise AccessError("Filtro não disponível no painel de compras deste recorte.")
    if hasattr(params, "getlist") and any(len(params.getlist(k)) != 1 for k in params):
        raise AccessError("Filtro duplicado no painel de compras.")
    if params.get("periodo", "") not in ("", "hoje", "semana", "mes", "30d", "todos"):
        raise AccessError("Período inválido no painel de compras.")
    if params.get("estado", "") not in ("", *dict(ESTADOS_PEDIDO)):
        raise AccessError("Situação inválida no painel de compras.")
    for k in ("de", "ate"):
        if params.get(k):
            try:
                if len(params[k]) != 10:
                    raise ValueError()
                date.fromisoformat(params[k])
            except (ValueError, TypeError) as exc:
                raise AccessError("Data inválida no painel de compras.") from exc


def _card(titulo, valor, *, formato=None, sub=""):
    return {"titulo": titulo, "valor": valor, "formato": formato, "sub": sub}


def _ponto(rotulo, n, base):
    return {"rotulo": rotulo, "valor": n, "numero": n, "pct": n * 100 / base if base else 0}


def agregar(rows):
    """Agrega somente a projeção autorizada; valores ausentes não viram zero."""
    estados, dias = Counter(), Counter()
    valor_total = Decimal(0)
    valor_confirmado = Decimal(0)
    for row in rows:
        if "total" not in row or row.get("estado") not in dict(ESTADOS_PEDIDO):
            raise AccessError("Valor ou situação da compra indisponível.")
        try:
            total = Decimal(str(row["total"]))
        except (InvalidOperation, TypeError, ValueError) as exc:
            raise AccessError("Valor de compra indisponível.") from exc
        if not total.is_finite():
            raise AccessError("Valor de compra indisponível.")
        valor_total += total
        if row["estado"] in ("confirmado", "faturado"):
            valor_confirmado += total
        estados[row["estado"]] += 1
        if row.get("data"):
            dias[row["data"]] += 1
    n = len(rows)
    datas = sorted(dias)[-14:]
    maior = max((dias[d] for d in datas), default=0)
    return {
        "cards": [
            _card("Pedidos no recorte", n),
            _card("Em rascunho", estados["rascunho"]),
            _card("Valor dos pedidos no recorte", valor_total, formato="brl", sub="Inclui os estados selecionados."),
            _card("Valor dos confirmados e faturados", valor_confirmado, formato="brl",
                  sub="Valor de pedidos, não de caixa ou faturas."),
        ],
        "graficos": [
            {"titulo": "Pedidos por situação", "tipo": "pizza",
             "itens": [_ponto(rotulo, estados[estado], n) for estado, rotulo in ESTADOS_PEDIDO] if n else []},
            {"titulo": "Pedidos por dia • últimos 14 dias com movimento", "tipo": "linha",
             "itens": [_ponto(d.strftime("%d/%m/%Y"), dias[d], maior) for d in datas]},
        ],
        "notas": [],
    }


def dados(env, recorte):
    if not permitido(env) or not env.company_id or env.company_id not in env.company_ids:
        raise AccessError("Você precisa de permissão para visualizar custos de compras.")
    # Só período e estado; não enviar domínio externo, relações, metas ou
    # interseções comerciais para a consulta de valores.
    if any(getattr(recorte, campo, None) for campo in
           ("responsavel", "produto", "categoria", "fornecedor", "dia", "metrica", "vazio", "meta")):
        raise AccessError("Recorte de compras não revisado.")
    m = env[PEDIDO]
    dominio = [Filter.eq("company_id", env.company_id)]
    if recorte.de:
        dominio.append(Filter.ge("data", recorte.de))
    if recorte.ate:
        dominio.append(Filter.le("data", recorte.ate))
    if recorte.estado:
        if recorte.estado not in dict(ESTADOS_PEDIDO):
            raise AccessError("Situação inválida.")
        dominio.append(Filter.eq("estado", recorte.estado))
    dom = Filter.and_(*dominio)
    recs = m.search(dom, order="id", limit=LIMITE + 1)
    if len(recs) > LIMITE or m.search_count(dom) != len(recs):
        raise AccessError("Recorte muito grande ou alterado. Reduza o período de compras.")
    if recs and env[ITEM].search_count(Filter.and_(Filter.in_("pedido_id", recs.ids),
                                                        Filter.eq("company_id", env.company_id))) > 10000:
        raise AccessError("Recorte de itens muito grande. Reduza o período de compras.")
    rows = recs.read()
    if (len(rows) != len(recs) or {r["id"] for r in rows} != set(recs.ids)
            or any(r.get("company_id") != env.company_id for r in rows) or not permitido(env)):
        raise AccessError("Recorte de compras indisponível nesta empresa.")
    return agregar(rows)
