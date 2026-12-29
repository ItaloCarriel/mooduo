"""Edição e criação manual de desconto em item, exclusivamente no laboratório.

A cópia de OS/fatura sem concessão explícita ainda não foi autorizada;
este recorte não protege exclusão, preço ou sync.
"""
from uuid import UUID

from .desconto_pedido_lab import _direito, percentual
from .env import AccessError
from .operacoes import modo_lab

CAMPOS = frozenset({"desconto", "pedido_id", "company_id"})
_NEGADO = "Você não tem permissão para aumentar o desconto do item na empresa ativa."
_MOVER = "Você não tem permissão para transferir um item com desconto entre pedidos ou empresas."


def ativo(model):
    return model._name == "venda.item" and "desconto" in model._fields and modo_lab(model.env.conn)


def autorizar(antes, depois, cab_antes, cab_depois, mudou_vinculo, empresa, direito):
    antes, depois = percentual(antes), percentual(depois)
    cab_antes, cab_depois = percentual(cab_antes), percentual(cab_depois)
    # Não transportar desconto concedido nem herdar um desconto de outro
    # pedido por uma edição de vínculo. O fluxo de transferência não foi
    # validado como fonte de autorização.
    if mudou_vinculo and any((antes, depois, cab_antes, cab_depois)):
        raise AccessError(_MOVER)
    if depois > antes and (not empresa or not direito):
        raise AccessError(_NEGADO)
    return depois > antes


def _id(valor):
    if valor is None:
        raise AccessError(_MOVER)
    return valor if isinstance(valor, UUID) else UUID(str(valor))


def validar_mutacao(model, vals, perm="write", action="alterado"):
    if not ativo(model) or not CAMPOS & vals.keys():
        return
    if perm != "write" or action != "alterado":
        raise AccessError(_NEGADO)
    env = model.env
    atuais = model.browse(model.ids)
    if set(atuais.ids) != set(model.ids):
        raise AccessError(_NEGADO)
    # Sempre pai(s) antes do item. Releitura depois dos locks impede
    # usar um pedido de origem que mudou durante a espera.
    origem = {r.id: r.pedido_id for r in atuais}
    destino = _id(vals["pedido_id"]) if "pedido_id" in vals else None
    pedidos = set(origem.values())
    if destino is not None:
        pedidos.add(destino)
    pais = env["venda.pedido"].browse(sorted(pedidos, key=str))
    if set(pais.ids) != pedidos:
        raise AccessError(_MOVER)
    pais._travar_regra_mutacao_lab("write")
    model._travar_regra_mutacao_lab(perm)
    atuais = model.browse(model.ids)
    pais = env["venda.pedido"].browse(pais.ids)
    por_id = {p.id: p for p in pais}
    if set(atuais.ids) != set(model.ids) or set(por_id) != pedidos:
        raise AccessError(_NEGADO)
    from mooduo.addons.mooduo_core.desconto import checar_limite_desconto, desconto_efetivo

    for item in atuais:
        if item.pedido_id != origem[item.id]:
            raise AccessError(_MOVER)
        pai = por_id[item.pedido_id]
        novo_pai = por_id[destino or pai.id]
        nova_empresa = _id(vals.get("company_id", item.company_id))
        if pai.company_id != item.company_id or novo_pai.company_id != nova_empresa:
            raise AccessError(_MOVER)
        desc = percentual(vals.get("desconto", item.desconto))
        muda = pai.id != novo_pai.id or item.company_id != nova_empresa
        ativa = item.company_id == nova_empresa == env.company_id
        if autorizar(item.desconto, desc, pai.desconto_percentual, novo_pai.desconto_percentual,
                     muda, ativa, _direito(env)):
            checar_limite_desconto(env, desconto_efetivo(desc, novo_pai.desconto_percentual),
                                  anterior=desconto_efetivo(item.desconto, pai.desconto_percentual))


def validar_criacao(model, rows):
    """Uma linha nova não possui desconto anterior concedido.

    Não confia em referência textual de OS, contexto sistema ou valor vindo
    de hook. Cópia derivada de OS exige um recorte posterior de proveniência.
    """
    if not ativo(model):
        return
    env = model.env
    positivos = [(row, percentual(row.get("desconto", 0))) for row in rows]
    positivos = [(row, desc) for row, desc in positivos if desc > 0]
    if not positivos:
        return
    if not env.company_id or not _direito(env):
        raise AccessError(_NEGADO)
    # O write no pai é exigido também para a criação direta de linha, pois
    # ela modifica economicamente o pedido. Trave todos os pais na mesma
    # ordem da edição; depois releia os cabeçalhos sob RLS/regra nativas.
    pedidos = {_id(row.get("pedido_id")) for row, _ in positivos}
    pais = env["venda.pedido"].browse(sorted(pedidos, key=str))
    if set(pais.ids) != pedidos:
        raise AccessError(_NEGADO)
    pais._travar_regra_mutacao_lab("write")
    por_id = {p.id: p for p in env["venda.pedido"].browse(pais.ids)}
    if set(por_id) != pedidos:
        raise AccessError(_NEGADO)
    from mooduo.addons.mooduo_core.desconto import checar_limite_desconto, desconto_efetivo

    for row, desc in positivos:
        pai = por_id[_id(row["pedido_id"])]
        if _id(row.get("company_id", env.company_id)) != pai.company_id or pai.company_id != env.company_id:
            raise AccessError(_NEGADO)
        checar_limite_desconto(env, desconto_efetivo(desc, pai.desconto_percentual),
                              anterior=desconto_efetivo(0, pai.desconto_percentual))
