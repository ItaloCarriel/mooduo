"""Fechamento da compra do portal, em etapas de e-commerce.

Jornada: endereço → entrega padrão calculada por cidade/bairro → forma de
pagamento → revisão do resumo → confirmação. A confirmação reaproveita o
caminho normal de venda, sem fluxo paralelo: ``confirmar_venda`` (conta
analítica, carrinho de entrega e fatura com parcelas/contas a receber) e
``lancar`` (partidas contábeis, baixa de estoque e pedido faturado).

Nesta base não há checkout público do site: a tela
``/entregas/fechamento/<pedido>`` é o passo pronto para o checkout usar quando
ele entrar, recebendo o pedido já montado. Preço de entrega nunca vem da tela;
é recalculado no servidor a partir do método padrão configurado.
"""

from __future__ import annotations

import uuid
from decimal import Decimal

from ...orm import Filter
from ..mooduo_fatura import servico as FAT
from . import conta_cliente as CONTA
from . import cupom as CUP
from . import entrega_padrao as PAD


class FechamentoErro(RuntimeError):
    """Texto pronto para o cliente/operador."""


def formas_de_pagamento(env, parceiro_id=None, company_id=None) -> list[dict]:
    """Formas ativas da empresa, marcando a preferida salva pelo cliente."""
    if "pgto.forma" not in env:
        return []
    company_id = company_id or env.company_id
    preferida = ""
    if parceiro_id and "entrega.forma_pagamento_cliente" in env:
        rec = env["entrega.forma_pagamento_cliente"].search(Filter.and_(
            Filter.eq("company_id", company_id), Filter.eq("parceiro_id", parceiro_id),
            Filter.eq("ativo", True), Filter.eq("padrao", True)), limit=1)
        preferida = str(rec.forma_id) if rec else ""
    return [{"id": str(f.id), "nome": f.nome, "tipo": f.tipo,
             "preferida": str(f.id) == preferida}
            for f in env["pgto.forma"].search(Filter.and_(
                Filter.eq("company_id", company_id), Filter.eq("ativo", True)), order="nome")]


def condicoes_de_pagamento(env, company_id=None) -> list[dict]:
    if "pgto.condicao" not in env:
        return []
    return [{"id": str(c.id), "nome": c.nome, "resumo": getattr(c, "resumo", "") or ""}
            for c in env["pgto.condicao"].search(Filter.and_(
                Filter.eq("company_id", company_id or env.company_id),
                Filter.eq("ativo", True)), order="nome")]


def _eh_operador(env) -> bool:
    """Equipe interna fecha qualquer pedido da empresa; cliente, só o dele.

    Operador é o administrador ou quem tem parceiro de funcionário ligado ao
    usuário (o cadastro automático cria esse vínculo para a equipe). Cliente
    do portal tem parceiro só de cliente: para ele, o fechamento é amarrado
    ao próprio pedido — pedido alheio simplesmente "não existe" aqui.
    """
    if not env.user_id:
        return True
    from ..mooduo_core.models import is_admin

    if is_admin(env):
        return True
    # Sem auto-criar vínculo: usuário sem parceiro ligado não é equipe.
    parceiro = CONTA.parceiro_vinculado(env)
    return bool(parceiro and getattr(parceiro, "eh_funcionario", False))


def _pedido_e_parceiro(env, pedido_id):
    pedido = env["venda.pedido"].browse([pedido_id])
    if not pedido:
        return None, None
    if not _eh_operador(env):
        parceiro = CONTA.parceiro_vinculado(env)
        if not parceiro or pedido.parceiro_id != parceiro.id \
                or pedido.company_id != env.company_id:
            return None, None
    parceiro = env["core.parceiro"].browse([pedido.parceiro_id]) if pedido.parceiro_id else None
    return pedido, parceiro


def _endereco_inicial(env, pedido, parceiro, endereco_id=None) -> tuple[dict, str]:
    """Endereço escolhido, padrão salvo ou o do cadastro — nessa ordem."""
    if endereco_id:
        rec = PAD.endereco_salvo(env, pedido.parceiro_id, pedido.company_id, endereco_id)
        return PAD.endereco_para_dict(rec), str(rec.id)
    salvos = PAD.enderecos_do_cliente(env, pedido.parceiro_id, pedido.company_id)
    padrao = next((e for e in salvos if e["padrao"]), salvos[0] if salvos else None)
    if padrao:
        return padrao, padrao["id"]
    return PAD.endereco_do_parceiro(parceiro), ""


def preparar(env, pedido_id, endereco_id=None) -> dict | None:
    """Abre o fechamento: endereço inicial + entrega padrão puxada automaticamente.

    Só mexe no pedido em rascunho e só quando ainda não há entrega ou a atual
    já é a padrão. Frete de transportadora escolhido pelo operador não é
    sobrescrito só por abrir a tela.
    """
    pedido, parceiro = _pedido_e_parceiro(env, pedido_id)
    if not pedido:
        return None
    try:
        endereco, selecionado = _endereco_inicial(env, pedido, parceiro, endereco_id)
    except PAD.EntregaPadraoErro as exc:
        raise FechamentoErro(str(exc)) from None
    # Cupom primeiro: a faixa de frete grátis olha o valor já com o desconto.
    cupom_resultado = CUP.recalcular(env, pedido) if pedido.estado == "rascunho" else None
    if cupom_resultado and cupom_resultado.get("removido"):
        pedido = env["venda.pedido"].browse([pedido.id])
    resultado = None
    if pedido.estado == "rascunho" and endereco.get("cidade"):
        resultado = PAD.aplicar_no_pedido(env, pedido, endereco)
        pedido = env["venda.pedido"].browse([pedido.id])
    if cupom_resultado and cupom_resultado.get("removido") and resultado is None:
        resultado = {"situacao": "cupom_removido", "mensagem": cupom_resultado["mensagem"]}
    return {"endereco": endereco, "endereco_id": selecionado, "entrega_resultado": resultado,
            "cupom_resultado": cupom_resultado, "pedido": pedido}


def calcular_entrega(env, pedido_id, endereco: dict, *, endereco_id=None,
                     salvar_endereco: bool = False, rotulo_endereco: str = "Casa",
                     opcao: str = "entrega", janela: str = "") -> dict:
    """Etapa do endereço/entrega: valida, guarda o endereço e puxa o valor.

    ``opcao="retirada"`` dispensa o endereço de entrega (retirada na loja, sem
    valor). ``janela`` é a faixa de horário escolhida, conferida contra as
    janelas configuradas no método padrão. Endereço incompleto com CEP válido
    é completado pela consulta de CEP; se ela não responder, a validação
    pede o preenchimento manual — nunca trava.
    """
    pedido, parceiro = _pedido_e_parceiro(env, pedido_id)
    if not pedido:
        raise FechamentoErro("Pedido não encontrado.")
    if pedido.estado == "cancelado":
        raise FechamentoErro("Este pedido foi cancelado e não pode ser finalizado.")
    if pedido.estado != "rascunho":
        raise FechamentoErro("O pedido já foi confirmado; a entrega não muda mais no fechamento.")
    try:
        janela_texto = PAD.validar_janela(env, pedido.company_id, janela) \
            if opcao != "retirada" else ""
        if opcao == "retirada":
            resultado = PAD.aplicar_retirada(env, pedido)
            pedido.write({"entrega_janela": None})
            return {"endereco": PAD.limpar_endereco(endereco), "endereco_salvo": None,
                    "entrega_resultado": resultado,
                    "pedido": env["venda.pedido"].browse([pedido.id])}
        e = PAD.validar_endereco(PAD.completar_pelo_cep(endereco), exigir_completo=True)
        salvo = None
        if salvar_endereco and pedido.parceiro_id:
            salvo = PAD.salvar_endereco_do_cliente(
                env, pedido.parceiro_id, pedido.company_id, e,
                rotulo=rotulo_endereco, padrao=not bool(endereco_id), endereco_id=endereco_id)
        PAD.atualizar_endereco_do_parceiro(parceiro, e)
        resultado = PAD.aplicar_no_pedido(env, pedido, e, substituir_transportadora=True)
        if janela_texto:
            pedido.write({"entrega_janela": janela_texto})
    except PAD.EntregaPadraoErro as exc:
        raise FechamentoErro(str(exc)) from None
    return {"endereco": e, "endereco_salvo": salvo, "entrega_resultado": resultado,
            "pedido": env["venda.pedido"].browse([pedido.id])}


def _reaplicar_entrega_padrao(env, pedido, parceiro) -> None:
    """Depois do cupom, a faixa de frete grátis é reavaliada na hora."""
    if getattr(pedido, "frete_transportadora", None) != PAD.CODIGO_PADRAO or not parceiro:
        return
    endereco = PAD.endereco_do_parceiro(parceiro)
    if endereco.get("cidade"):
        PAD.aplicar_no_pedido(env, pedido, endereco)


def aplicar_cupom(env, pedido_id, codigo: str) -> dict:
    pedido, parceiro = _pedido_e_parceiro(env, pedido_id)
    if not pedido:
        raise FechamentoErro("Pedido não encontrado.")
    try:
        resultado = CUP.aplicar(env, pedido, codigo)
    except CUP.CupomErro as exc:
        raise FechamentoErro(str(exc)) from None
    _reaplicar_entrega_padrao(env, env["venda.pedido"].browse([pedido.id]), parceiro)
    return {"cupom_resultado": resultado, "pedido": env["venda.pedido"].browse([pedido.id])}


def remover_cupom(env, pedido_id) -> dict:
    pedido, parceiro = _pedido_e_parceiro(env, pedido_id)
    if not pedido:
        raise FechamentoErro("Pedido não encontrado.")
    try:
        resultado = CUP.remover(env, pedido)
    except CUP.CupomErro as exc:
        raise FechamentoErro(str(exc)) from None
    _reaplicar_entrega_padrao(env, env["venda.pedido"].browse([pedido.id]), parceiro)
    return {"cupom_resultado": resultado, "pedido": env["venda.pedido"].browse([pedido.id])}


def resumo(env, pedido_id, *, endereco: dict | None = None, endereco_id: str = "",
           entrega_resultado: dict | None = None) -> dict | None:
    pedido, parceiro = _pedido_e_parceiro(env, pedido_id)
    if not pedido:
        return None
    if endereco is None:
        endereco, endereco_id = _endereco_inicial(env, pedido, parceiro, endereco_id or None)
    itens = [{"descricao": it.descricao or "", "quantidade": Decimal(str(it.quantidade or 0)),
              "preco_unitario": Decimal(str(it.preco_unitario or 0)),
              "subtotal": Decimal(str(it.subtotal or 0))}
             for it in env["venda.item"].search(Filter.eq("pedido_id", pedido.id), order="sequencia")]
    frete = Decimal(str(getattr(pedido, "frete_valor", None) or 0))
    formas = formas_de_pagamento(env, pedido.parceiro_id, pedido.company_id)
    forma_id = str(pedido.forma_pagamento_id) if pedido.forma_pagamento_id else ""
    if not forma_id:
        forma_id = next((f["id"] for f in formas if f["preferida"]), "")
    metodo = PAD.metodo_padrao(env, pedido.company_id)
    faixa = getattr(metodo, "frete_gratis_acima", None) if metodo else None
    return {
        "pedido": pedido, "cliente": parceiro.display_name if parceiro else "",
        "cep_cliente": endereco.get("cep", ""),
        "endereco": endereco, "endereco_id": endereco_id,
        "endereco_texto": PAD.formatar_endereco(endereco),
        "enderecos_salvos": PAD.enderecos_do_cliente(env, pedido.parceiro_id, pedido.company_id),
        "entrega_resultado": entrega_resultado,
        "metodo_entrega": ({"nome": metodo.nome, "prazo": metodo.prazo or "",
                            "permite_retirada": bool(getattr(metodo, "permite_retirada", False)),
                            "endereco_retirada": getattr(metodo, "endereco_retirada", None) or "",
                            "frete_gratis_acima": Decimal(str(faixa)) if faixa is not None else None}
                           if metodo else None),
        "opcao_entrega": "retirada" if getattr(pedido, "frete_transportadora", None) == PAD.CODIGO_RETIRADA
                         else "entrega",
        "janelas": PAD.janelas_do_metodo(env, pedido.company_id),
        "janela_escolhida": getattr(pedido, "entrega_janela", None) or "",
        "cupom_codigo": getattr(pedido, "cupom_codigo", None) or "",
        "cupom_desconto": Decimal(str(getattr(pedido, "cupom_desconto_valor", None) or 0)),
        "itens": itens, "subtotal": Decimal(str(pedido.subtotal or 0)),
        "desconto": Decimal(str(pedido.desconto_valor or 0)),
        "frete": frete, "frete_servico": getattr(pedido, "frete_servico", None) or "",
        "frete_prazo": getattr(pedido, "frete_prazo", None) or "",
        "frete_cep": getattr(pedido, "frete_cep_destino", None) or "",
        "frete_transportadora": getattr(pedido, "frete_transportadora", None) or "",
        "total": Decimal(str(pedido.total or 0)),
        "formas": formas, "condicoes": condicoes_de_pagamento(env, pedido.company_id),
        "forma_id": forma_id,
        "condicao_id": str(pedido.condicao_id) if pedido.condicao_id else "",
        "pode_finalizar": pedido.estado in {"rascunho", "confirmado"},
        "ja_finalizado": pedido.estado == "faturado",
    }


def finalizar(env, pedido_id, *, forma_pagamento_id: str = "", condicao_id: str = "",
              pagamento_externo: bool = False,
              endereco: dict | None = None, endereco_id: str = "",
              salvar_endereco: bool = False, rotulo_endereco: str = "Casa",
              opcao: str = "entrega", janela: str = "", cupom: str = "") -> dict:
    """Conclui a compra e gera todos os lançamentos, pelo caminho normal de venda.

    Com endereço informado, a entrega padrão é recalculada no servidor antes de
    confirmar (o total nunca depende de valor vindo da tela). Idempotente no
    que importa: pedido já faturado devolve o que já existe, sem duplicar.
    """
    pedido, _parceiro = _pedido_e_parceiro(env, pedido_id)
    if not pedido:
        raise FechamentoErro("Pedido não encontrado.")
    if pedido.estado == "cancelado":
        raise FechamentoErro("Este pedido foi cancelado e não pode ser finalizado.")

    entrega_resultado = None
    if pedido.estado == "rascunho":
        # Cupom digitado na tela entra antes de fechar; cupom já aplicado é
        # reconferido (validade/mínimo/limite) — inválido barra com erro claro.
        try:
            if cupom and cupom.strip().upper() != (getattr(pedido, "cupom_codigo", None) or ""):
                CUP.aplicar(env, pedido, cupom)
                pedido = env["venda.pedido"].browse([pedido.id])
            else:
                CUP.recalcular(env, pedido, exigir_valido=True)
                pedido = env["venda.pedido"].browse([pedido.id])
        except CUP.CupomErro as exc:
            raise FechamentoErro(str(exc)) from None
    if endereco is not None and pedido.estado == "rascunho":
        calculo = calcular_entrega(
            env, pedido.id, endereco, endereco_id=endereco_id or None,
            salvar_endereco=salvar_endereco, rotulo_endereco=rotulo_endereco,
            opcao=opcao, janela=janela)
        entrega_resultado = calculo["entrega_resultado"]
        pedido = calculo["pedido"]
    elif pedido.estado == "rascunho" and opcao == "retirada":
        calculo = calcular_entrega(env, pedido.id, {}, opcao="retirada")
        entrega_resultado = calculo["entrega_resultado"]
        pedido = calculo["pedido"]
    if pedido.estado == "rascunho" and opcao != "retirada" \
            and getattr(pedido, "frete_transportadora", None) != PAD.CODIGO_RETIRADA:
        if janela and endereco is None:
            try:
                pedido.write({"entrega_janela": PAD.validar_janela(env, pedido.company_id, janela)})
            except PAD.EntregaPadraoErro as exc:
                raise FechamentoErro(str(exc)) from None
            pedido = env["venda.pedido"].browse([pedido.id])
        janelas = PAD.janelas_do_metodo(env, pedido.company_id)
        if janelas and not (janela or getattr(pedido, "entrega_janela", None)):
            raise FechamentoErro("Escolha a janela de entrega (faixa de horário) para finalizar.")

    vals = {}
    if forma_pagamento_id:
        try:
            fid = uuid.UUID(forma_pagamento_id)
        except ValueError:
            raise FechamentoErro("Forma de pagamento inválida. Escolha uma da lista.") from None
        forma = env["pgto.forma"].search(Filter.and_(
            Filter.eq("id", fid), Filter.eq("company_id", pedido.company_id),
            Filter.eq("ativo", True)), limit=1) if "pgto.forma" in env else None
        if not forma:
            raise FechamentoErro("Essa forma de pagamento não está disponível. Escolha outra da lista.")
        vals["forma_pagamento_id"] = fid
    if condicao_id:
        try:
            cid = uuid.UUID(condicao_id)
        except ValueError:
            raise FechamentoErro("Condição de pagamento inválida. Escolha uma da lista.") from None
        condicao = env["pgto.condicao"].search(Filter.and_(
            Filter.eq("id", cid), Filter.eq("company_id", pedido.company_id),
            Filter.eq("ativo", True)), limit=1) if "pgto.condicao" in env else None
        if not condicao:
            raise FechamentoErro("Essa condição de pagamento não está disponível. Escolha outra da lista.")
        vals["condicao_id"] = cid

    if pagamento_externo:
        # Checkout externo (InfinitePay): pagamento único lá fora; sem forma
        # nem condição internas, a fatura nasce com uma parcela a receber,
        # que a confirmação do provedor baixa. Nunca marca pago aqui.
        vals = {"forma_pagamento_id": None, "condicao_id": None}
    if pedido.estado == "rascunho":
        if not pagamento_externo and not (vals.get("forma_pagamento_id") or pedido.forma_pagamento_id):
            raise FechamentoErro("Escolha a forma de pagamento para finalizar a compra.")
        if vals:
            pedido.write(vals)
        pedido = FAT.confirmar_venda(env, env["venda.pedido"].browse([pedido.id]), preco_congelado=True)
    elif vals and pedido.estado == "confirmado" and not pagamento_externo:
        pedido.write(vals)

    fatura = FAT._fatura_aberta(env, "venda_id", pedido.id) or FAT.faturar_venda(env, pedido)
    if fatura.estado == "rascunho":
        fatura = FAT.lancar(env, fatura)
    pedido = env["venda.pedido"].browse([pedido.id])
    parcelas = list(env["fin.parcela"].search(Filter.eq("movimento_id", fatura.id), order="numero"))
    carrinho = next(iter(env["ped.carrinho"].search(Filter.eq("venda_id", pedido.id), limit=1)), None)
    return {"pedido": pedido, "fatura": fatura, "parcelas": parcelas, "carrinho": carrinho,
            "entrega_resultado": entrega_resultado,
            "total": Decimal(str(pedido.total or 0))}
