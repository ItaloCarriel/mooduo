"""Liberação parcial de desconto manual no cabeçalho de pedido de venda.

Cupom tem guarda separada de origem; não conecta desconto de itens, preço, fatura, serviço ou PDV.
"""
from decimal import Decimal, InvalidOperation

from . import cupom_pedido_lab as cupom
from .env import AccessError
from .operacoes import desconto_pedido_parcial_no_lab, modo_lab

CAMPO = "desconto_percentual"
_NEGADO = "Você não tem permissão para aumentar o desconto do pedido na empresa ativa."


def percentual(valor):
    if valor is None or valor == "" or isinstance(valor, bool):
        raise ValueError("Informe um percentual de desconto entre 0 e 100.")
    try:
        d = Decimal(str(valor))
    except (InvalidOperation, ValueError) as exc:
        raise ValueError("Informe um percentual de desconto entre 0 e 100.") from exc
    if not d.is_finite() or not 0 <= d <= 100:
        raise ValueError("Informe um percentual de desconto entre 0 e 100.")
    return d


def autorizar(antes, depois, origem, destino, empresa, direito):
    antes, depois = percentual(antes), percentual(depois)
    if origem != destino and (antes or depois):
        raise AccessError("Você não tem permissão para transferir um pedido com desconto para outra empresa.")
    if depois > antes and (not direito or not empresa or origem != empresa or destino != empresa):
        raise AccessError(_NEGADO)
    return depois > antes


def ativo(model):
    return model._name == "venda.pedido" and CAMPO in model._fields and modo_lab(model.env.conn)


def _direito(env):
    return bool(env.user_id and not env.acesso._sistema and desconto_pedido_parcial_no_lab(env))


def _limite(env, antes, depois, maior_item, vals):
    from mooduo.addons.mooduo_core.desconto import checar_limite_desconto, desconto_efetivo

    candidatas = [maior_item]
    # A grade também pode adicionar itens com desconto ao mesmo pedido.
    for cmd in vals.get("item_ids") or []:
        dados = cmd if isinstance(cmd, dict) else (
            cmd[-1] if isinstance(cmd, (list, tuple)) and cmd and isinstance(cmd[-1], dict) else {})
        if "desconto" in dados:
            candidatas.append(percentual(dados["desconto"]))
    maior = max(candidatas)
    checar_limite_desconto(env, desconto_efetivo(maior, depois), anterior=desconto_efetivo(maior_item, antes))


def validar_criacao(model, rows):
    if not ativo(model):
        return
    env = model.env
    for row in rows:
        cupom.validar_criacao(row)
        if CAMPO not in row:
            continue
        empresa = row.get("company_id", env.company_id)
        novo = percentual(row[CAMPO])
        if autorizar(0, novo, empresa, empresa, env.company_id, _direito(env)):
            _limite(env, Decimal(0), novo, Decimal(0), row)


def validar_mutacao(model, vals, perm="write", action="alterado"):
    if not ativo(model) or not ({CAMPO, "company_id"} | cupom.CAMPOS) & vals.keys():
        return
    if perm != "write" or action != "alterado":
        raise AccessError(_NEGADO)
    env = model.env
    env.acesso.exigir(model._name, "read")
    model._travar_regra_mutacao_lab(perm)
    for rid in model.ids:
        row = env.conn.execute("SELECT company_id, desconto_percentual, cupom_codigo, cupom_desconto_valor, estado "
                               "FROM venda_pedido WHERE id=%s",
                               (rid,)).fetchone()
        if row is None:
            raise AccessError(_NEGADO)
        empresa, antes, codigo, valor, estado = row
        cupom.validar_mutacao(model, vals, {"company_id": empresa, "cupom_codigo": codigo,
                                             "cupom_desconto_valor": valor, "estado": estado}, perm, action)
        novo = percentual(vals.get(CAMPO, antes))
        if autorizar(antes, novo, empresa, vals.get("company_id", empresa), env.company_id, _direito(env)):
            # Limite efetivo nativo, também para chamadas de escrita direta.
            # O lock é do cabeçalho: não alegamos proteção concorrente dos itens.
            maior = env.conn.execute(
                "SELECT COALESCE(max(desconto),0) FROM venda_item WHERE company_id=%s AND pedido_id=%s",
                (empresa, rid),
            ).fetchone()[0]
            _limite(env, antes, novo, maior, vals)
