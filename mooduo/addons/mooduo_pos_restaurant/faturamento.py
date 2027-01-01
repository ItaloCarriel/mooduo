"""Fatura e NFC-e da comanda fechada.

A comanda ou a mesa fechada vira pedido de venda e fatura de cliente (consumidor final, com CPF/CNPJ opcional) e a
NFC-e sai na hora, dessa fatura, pelo emissor fiscal que o sistema já tem. A taxa de serviço não entra na fatura nem na nota (fica
registrada na narração). O recebimento já feito na conta (dinheiro, cartão, Pix) não baixa as parcelas: a baixa
continua no Financeiro, como nas ordens de serviço.
"""

from __future__ import annotations

import re

from mooduo.orm import Filter
from mooduo.formato import reais

from ..mooduo_fatura.servico import FaturaErro, _hoje, confirmar_venda, faturar_venda, lancar
from .servico import RestauranteErro


def consumidor_final(env, cpf_cnpj: str | None = None):
    """O parceiro da venda ao balcão: um só "Consumidor final" ou, com CPF/CNPJ, um cadastro por documento."""
    doc = re.sub(r"\D", "", cpf_cnpj or "")
    if doc and len(doc) not in (11, 14):
        raise RestauranteErro("O CPF ou CNPJ da nota precisa ter 11 ou 14 números.")
    P = env["core.parceiro"]
    if doc:
        achou = P.search(Filter.eq("cpf_cnpj", doc), limit=1)
        if achou:
            return achou
        try:
            return P.create({"nome": f"Consumidor {doc}", "tipo_pessoa": "fisica" if len(doc) == 11 else "juridica",
                             "eh_cliente": True, "cpf_cnpj": doc})
        except ValueError as exc:
            raise RestauranteErro(f"CPF ou CNPJ inválido para a nota: {exc}") from None
    achou = P.search(Filter.and_(Filter.eq("nome", "Consumidor final"), Filter.eq("eh_cliente", True)), limit=1)
    return achou or P.create({"nome": "Consumidor final", "tipo_pessoa": "fisica", "eh_cliente": True})


def faturar_comanda(env, comanda_id):
    """Pedido de venda e fatura de cliente da comanda fechada. Repetir devolve a fatura que já existe."""
    comanda = env["rest.comanda"].browse([comanda_id])
    if not comanda:
        raise RestauranteErro("Comanda não encontrada nesta empresa.")
    from mooduo.orm.operacoes import modo_lab

    if comanda.movimento_id:
        mov = env["fin.movimento"].browse([comanda.movimento_id])
        if modo_lab(env.conn) and (comanda.company_id != env.company_id or comanda.estado != "fechada"
                                   or not mov or mov.company_id != env.company_id or mov.tipo != "venda"
                                   or not comanda.venda_id or mov.venda_id != comanda.venda_id):
            raise RestauranteErro("Vínculo fiscal da comanda em revisão.")
        return mov
    if comanda.estado != "fechada":
        raise RestauranteErro("Só a comanda fechada vira fatura.")
    if modo_lab(env.conn):
        raise RestauranteErro("Faturamento da comanda em revisão; nenhum documento novo foi gerado.")
    itens = [i for i in env["rest.comanda_item"].search(Filter.eq("comanda_id", comanda.id), order="sequencia, id", limit=2000)
             if i.estado != "cancelado"]
    if not itens:
        raise RestauranteErro("A comanda não tem itens para faturar.")
    cliente = consumidor_final(env, comanda.consumidor_cpf)
    linhas = []
    for n, i in enumerate(itens, start=1):
        produto = env["rest.item"].browse([i.item_id]).produto_id if i.item_id else None
        mods = ", ".join(m.get("nome", "") for m in (i.modificadores or []))
        linhas.append({"sequencia": n * 10, "produto_id": produto, "descricao": i.descricao + (f" ({mods})" if mods else ""),
                       "quantidade": i.quantidade, "preco_unitario": i.preco_unitario, "desconto": 0})
    from .conta import conta

    c = conta(env, comanda.id)
    nota = f"Comanda {comanda.nome}" + (f". Taxa de serviço de {reais(c['taxa'])} cobrada à parte." if c["taxa"] > 0 else "")
    try:
        with env.conn.transaction():          # ponto de retorno: se algo falhar, pedido e fatura pela metade não ficam
            pedido = env["venda.pedido"].create({
                "parceiro_id": cliente.id, "data": _hoje(env), "ref": comanda.nome,
                "item_ids": [("create", ln) for ln in linhas],
            })
            pedido = confirmar_venda(env, pedido)
            mov = faturar_venda(env, pedido)
            mov.write({"narracao": nota, "origem": comanda.nome, "ref": comanda.nome})
            mov = lancar(env, mov)
    except FaturaErro as exc:
        raise RestauranteErro(str(exc)) from None
    comanda.write({"venda_id": pedido.id, "movimento_id": mov.id, "fiscal_obs": None})
    return env["fin.movimento"].browse([mov.id])


def emitir_nfce(env, comanda_id, *, levantar: bool = True) -> str | None:
    """Emite a NFC-e da fatura da comanda (gerando a fatura antes, se faltar). Devolve a situação do documento.

    Com erro fiscal, anota o motivo na comanda. ``levantar=False`` devolve ``None`` em vez de lançar o erro, para a tela
    poder gravar a anotação (uma exceção desfaria a transação inteira)."""
    from ..mooduo_fiscal_br import faturamento as FB
    from ..mooduo_fiscal_br import servico as FS

    from mooduo.orm.operacoes import modo_lab

    if modo_lab(env.conn):
        raise RestauranteErro("Emissão fiscal da comanda em revisão; nenhuma nota foi emitida.")
    mov = faturar_comanda(env, comanda_id)
    try:
        res = FB.emitir_fatura(env, mov.id, documento="nfce", permitir_producao=FS.ambiente_configurado(env) == 1)
    except Exception as exc:  # noqa: BLE001 — erro fiscal vira texto para o operador, sem derrubar a comanda
        msg = str(exc) or exc.__class__.__name__
        env["rest.comanda"].browse([comanda_id]).write({"fiscal_obs": f"NFC-e não emitida: {msg}"[:500]})
        if not levantar:
            return None
        raise RestauranteErro(f"NFC-e não emitida: {msg}") from None
    env["rest.comanda"].browse([comanda_id]).write({"fiscal_obs": None})
    return str(getattr(res, "situacao", "") or "")


def ao_fechar(env, comanda_id) -> None:
    """Comanda ou mesa fechada vira fatura e a NFC-e sai na hora.

    Falha fica anotada; a comanda já está fechada. NFC-e em contingência é autorizada quando a SEFAZ responde.
    """
    from mooduo.orm.operacoes import modo_lab

    if modo_lab(env.conn):
        raise RestauranteErro("Emissão fiscal da comanda em revisão; nenhuma nota foi emitida.")
    try:
        from ..mooduo_fiscal_br import servico as FS

        FS.autorizar_contingencias(env)
    except Exception:  # noqa: BLE001 — autorizar a fila não pode desfazer a comanda
        pass
    try:
        faturar_comanda(env, comanda_id)
    except RestauranteErro as exc:
        env["rest.comanda"].browse([comanda_id]).write({"fiscal_obs": f"Faturamento automático não feito: {exc}"[:500]})
        return
    emitir_nfce(env, comanda_id, levantar=False)
