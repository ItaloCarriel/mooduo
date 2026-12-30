"""Pagamento e baixa no balcão, dentro da comanda (salão e barbearia).

Reaproveita o que já existe: ``servico.receber`` (fatura da comanda), as formas de pagamento (``pgto.forma``) e o caixa
(``mooduo_pos_base.caixa``: sessão aberta, ``receber_titulo`` baixa a parcela e registra o movimento do caixa). Não
manda mensagem. A NFS-e automática (opcional, desligada por padrão no serviço) sai só DEPOIS da baixa no caixa
(``servico.emitir_nfse_automatica``): falha da nota vira aviso na comanda e não desfaz o pagamento.
"""

from __future__ import annotations

from decimal import Decimal

from mooduo.orm import Filter
from mooduo.formato import reais

from . import agenda as AG
from . import servico as SV
from .servico import OsErro

ZERO = Decimal("0.00")
CENT = Decimal("0.01")


def _caixa(env, obrigatorio: bool = True):
    """O serviço de caixa (``mooduo_pos_base``). O código está sempre no disco: quem diz se o módulo existe neste banco
    é o ``env`` (instalação com perfil sem PDV, ex.: ``mooduo_interno``)."""
    if "fin.caixa" not in env:
        if not obrigatorio:
            return None
        raise OsErro("O módulo de Caixa não está instalado nesta empresa.")
    from mooduo.addons.mooduo_pos_base import caixa as C

    return C


def _din(valor) -> Decimal:
    try:
        return Decimal(str(valor or 0)).quantize(CENT)
    except Exception:  # noqa: BLE001
        raise OsErro("Informe um valor como 150,00.") from None


def formas_de_balcao(env) -> list:
    """Formas que quitam na hora (crediário não: ele é dívida)."""
    return [f for f in env["pgto.forma"].search(Filter.eq("ativo", True), order="nome", limit=50)
            if (f.tipo or "") != "crediario"]


def caixas_para_abrir(env) -> list:
    """Caixas ativos de balcão ou de recebimento (os que recebem título)."""
    C = _caixa(env)
    return [c for c in env["fin.caixa"].search(Filter.eq("ativo", True), order="codigo", limit=50)
            if C.tipo_do_caixa(c) in C.TIPOS_DO_ATALHO]


def garantir_caixa(env):
    """O caixa do balcão da empresa. Sem nenhum, cria o «Caixa do balcão» (tipo recebimento, o do segmento Serviços)."""
    achados = caixas_para_abrir(env)
    if achados:
        return achados[0]
    C = _caixa(env)
    tipo = "recebimento" if "recebimento" in C.tipos_da_empresa(env) else "balcao"
    return env["fin.caixa"].create({"codigo": "BALCAO", "nome": "Caixa do balcão", "tipo": tipo})


def abrir_caixa(env, usuario_id, fundo=0, caixa_id=None):
    """Abre o turno do usuário no caixa escolhido (ou no do balcão). Já tendo turno aberto, devolve o dele."""
    C = _caixa(env)
    atual = C.sessao_para_receber(env, usuario_id)
    if atual is not None:
        return atual
    caixa = env["fin.caixa"].browse([caixa_id]) if caixa_id else garantir_caixa(env)
    if not caixa:
        raise OsErro("Caixa não encontrado.")
    if C.sessao_aberta(env, caixa.id) is not None:
        raise OsErro(f"O {caixa.nome} já está aberto por outra pessoa. Use outro caixa ou peça para fechar o turno.")
    try:
        return C.abrir(env, caixa.id, _din(fundo), usuario_id)
    except C.CaixaErro as exc:
        raise OsErro(str(exc)) from None


def _parcelas(env, ordem) -> list:
    if not ordem.movimento_id:
        return []
    return list(env["fin.parcela"].search(Filter.eq("movimento_id", ordem.movimento_id), order="numero, vencimento",
                                          limit=200))


def pagamentos_da_ordem(env, ordem) -> list[dict]:
    """Recebimentos feitos na comanda (os estornados ficam de fora)."""
    ids = [p.id for p in _parcelas(env, ordem)]
    if not ids:
        return []
    saida = []
    for m in env["fin.movimento_caixa"].search(Filter.and_(Filter.eq("origem_modelo", "fin.parcela"),
                                                           Filter.in_("origem_id", ids),
                                                           Filter.eq("tipo", "recebimento")),
                                               order="criado_em", limit=200):
        estornado = env["fin.movimento_caixa"].search_count(Filter.and_(
            Filter.eq("origem_modelo", "fin.movimento_caixa"), Filter.eq("origem_id", m.id),
            Filter.eq("tipo", "estorno")))
        if estornado:
            continue
        forma = env["pgto.forma"].browse([m.forma_id]) if m.forma_id else None
        sessao = env["fin.sessao_caixa"].browse([m.sessao_id])
        caixa = env["fin.caixa"].browse([sessao.caixa_id]) if sessao else None
        saida.append({"id": m.id, "quando": m.criado_em, "valor": _din(m.valor), "forma": forma.nome if forma else "",
                      "caixa": caixa.nome if caixa else ""})
    return saida


def situacao(env, ordem, usuario_id=None) -> dict:
    """Total, pago, saldo e o turno do usuário: o que a tela de pagamento da comanda mostra."""
    C = _caixa(env, obrigatorio=False)
    parcelas = _parcelas(env, ordem)
    if parcelas:
        total = sum((_din(p.valor) for p in parcelas), ZERO)
        saldo = sum((_din(p.saldo) for p in parcelas if p.situacao == "aberta"), ZERO)
    else:
        total = _din(getattr(ordem, "total", 0))
        saldo = total
    sessao = C.sessao_para_receber(env, usuario_id) if C else None
    return {"total": total, "saldo": saldo, "pago": total - saldo, "lancada": bool(parcelas),
            "sessao": sessao, "pagamentos": pagamentos_da_ordem(env, ordem)}


def pode_receber(env, ordem) -> bool:
    """O botão «Receber pagamento» da comanda: aberta com valor, ou já faturada com parcela em aberto."""
    if ordem.estado == "aberta":
        return bool((getattr(ordem, "total", 0) or 0) > 0)
    if ordem.estado == "fechada" and ordem.movimento_id:
        return bool(env["fin.parcela"].search_count(Filter.and_(Filter.eq("movimento_id", ordem.movimento_id),
                                                                Filter.eq("situacao", "aberta"))))
    return False


def _troco(env, itens, recebido) -> Decimal:
    """Troco do dinheiro: o que a cliente entregou menos o valor pago em dinheiro. Sem valor entregue, sem troco."""
    if recebido in (None, ""):
        return ZERO
    entregue = _din(recebido)
    em_dinheiro = sum((v for f, v in itens if (env["pgto.forma"].browse([f]).tipo or "") == "dinheiro"), ZERO)
    if em_dinheiro <= 0:
        raise OsErro("O dinheiro entregue só vale quando há pagamento em dinheiro.")
    if entregue < em_dinheiro:
        raise OsErro(f"A cliente entregou {reais(entregue)}, menos que os {reais(em_dinheiro)} a pagar em dinheiro.")
    return entregue - em_dinheiro


def concluir_horario(env, ordem_id) -> None:
    """O atendimento foi pago: o agendamento ligado a ele fica concluído (se a cliente já tinha chegado)."""
    for ag in env["svc.agendamento"].search(Filter.eq("ordem_id", ordem_id), limit=10):
        if ag.estado == "agendado":
            AG.mudar_estado(env, ag, "chegou")
            ag = env["svc.agendamento"].browse([ag.id])
        if ag.estado == "chegou":
            AG.mudar_estado(env, ag, "concluido")


def receber_no_balcao(env, ordem_id, pagamentos, usuario_id, chave: str = "", recebido=None) -> dict:
    """Recebe a comanda no balcão: lança a fatura (se ainda não foi), baixa as parcelas com as formas escolhidas e
    registra os movimentos no caixa do usuário. ``pagamentos`` é uma lista de ``(forma_id, valor)``; mais de uma forma
    divide o pagamento. Valor menor que o saldo deixa o resto em aberto na fatura. Devolve a situação nova."""
    C = _caixa(env)
    ordem = env["svc.ordem"].browse([ordem_id])
    if not ordem:
        raise OsErro("Comanda não encontrada nesta empresa.")
    from mooduo.orm.receber_servico_lab import validar_entrada

    ordem = validar_entrada(env, ordem, usuario_caixa=usuario_id, balcao=True)
    if ordem.estado == "cancelada":
        raise OsErro("Comanda cancelada não recebe pagamento. Reabra antes.")
    itens = [(f, _din(v)) for f, v in pagamentos if f and str(v or "").strip()]
    if not itens:
        raise OsErro("Escolha a forma de pagamento e o valor.")
    if any(v <= 0 for _f, v in itens):
        raise OsErro("Informe um valor maior que zero.")
    sessao = C.sessao_para_receber(env, usuario_id)
    if sessao is None:
        raise OsErro("Abra o caixa antes de receber: sem turno aberto o pagamento não entra no fechamento do dia.")
    troco = _troco(env, itens, recebido)
    faturou_agora = ordem.estado == "aberta"
    if faturou_agora:
        ordem = SV.prevalidar_descontos_balcao_lab(env, ordem)
        if SV.ramo(env) in SV.RAMOS_ATENDIMENTO:         # a comissão do cadastro entra nas linhas antes de faturar
            try:
                SV.lancar_comissao(env, ordem)
            except OsErro:
                pass                                       # sem comissão no cadastro ou sem profissional: segue sem
        SV.receber(env, ordem, emitir_nfse=False)        # a NFS-e automática sai depois da baixa no caixa
        ordem = env["svc.ordem"].browse([ordem_id])
    ordem = env["svc.ordem"].browse([ordem_id])
    parcelas = [p for p in _parcelas(env, ordem) if p.situacao == "aberta" and _din(p.saldo) > 0]
    saldo = sum((_din(p.saldo) for p in parcelas), ZERO)
    if saldo <= 0:
        raise OsErro("Esta comanda já está paga.")
    soma = sum((v for _f, v in itens), ZERO)
    if soma > saldo:
        raise OsErro(f"O valor ({reais(soma)}) passa do que falta receber ({reais(saldo)}).")
    chave = (chave or "").strip()
    fila = list(parcelas)
    for n, (forma_id, valor) in enumerate(itens, start=1):
        restante = valor
        k = 0
        while restante > 0 and fila:
            p = fila[0]
            parte = min(restante, _din(p.saldo))
            k += 1
            try:
                C.receber_titulo(env, sessao.id, p.id, forma_id, parte, usuario_id,
                                 f"os:{ordem_id}:{chave}:{n}:{k}" if chave else None)
            except C.CaixaErro as exc:
                raise OsErro(str(exc)) from None
            restante -= parte
            p = env["fin.parcela"].browse([p.id])
            if p.situacao != "aberta" or _din(p.saldo) <= 0:
                fila.pop(0)
    SV.registrar_evento(env, ordem_id, "pagamento", f"Recebido {reais(soma)} no balcão"
                        + (f" (troco {reais(troco)})" if troco > 0 else ""))
    st = situacao(env, env["svc.ordem"].browse([ordem_id]), usuario_id)
    if st["saldo"] <= 0:
        concluir_horario(env, ordem_id)
    st["troco"] = troco
    # só quando este pagamento lançou a fatura: comanda já faturada pelo «Receber» já tentou a nota lá
    st["nfse"] = _nfse_depois_da_baixa(env, ordem_id) if faturou_agora else None
    return st


def _nfse_depois_da_baixa(env, ordem_id) -> str | None:
    """NFS-e automática da comanda, depois do pagamento já baixado no caixa. Só tenta se o serviço manda (opção
    desligada por padrão) e se a fatura ainda não tem NFS-e autorizada; nunca levanta erro."""
    ordem = env["svc.ordem"].browse([ordem_id])
    if not ordem or not ordem.movimento_id:
        return None
    try:
        if "fiscal.emitido" in env and env["fiscal.emitido"].search(Filter.and_(
                Filter.eq("origem_modelo", "fin.movimento"), Filter.eq("origem_id", str(ordem.movimento_id)),
                Filter.eq("documento", "nfse_nacional"), Filter.eq("situacao", "autorizada")), limit=1):
            return None                                     # já emitida (segundo pagamento da mesma comanda)
        return SV.emitir_nfse_automatica(env, ordem, env["fin.movimento"].browse([ordem.movimento_id]))
    except Exception as exc:  # noqa: BLE001 — a nota nunca derruba o pagamento
        return f"NFS-e automática não emitida: {exc}"[:300]


def recibo(env, ordem) -> dict:
    """Dados do recibo da comanda: o que foi feito, quanto custou e como foi pago. Não tem valor fiscal."""
    empresa = env["core.company"].browse([ordem.company_id])
    itens = []
    for it in env["svc.item"].search(Filter.eq("ordem_id", ordem.id), order="sequencia, id", limit=200):
        itens.append({"descricao": it.descricao or it.codigo or "—", "quantidade": it.quantidade,
                      "preco": _din(it.preco_unitario), "subtotal": _din(it.subtotal)})
    pro = env["core.parceiro"].browse([ordem.funcionario_id]) if ordem.funcionario_id else None
    cli = env["core.parceiro"].browse([ordem.parceiro_id]) if ordem.parceiro_id else None
    st = situacao(env, ordem)
    return {"empresa": (empresa.nome_fantasia or empresa.razao_social) if empresa else "", "numero": ordem.nome or "",
            "cliente": (cli.nome or "") if cli else "", "profissional": (pro.nome or "") if pro else "",
            "data": ordem.data_entrada, "itens": itens, "total": st["total"], "pago": st["pago"], "saldo": st["saldo"],
            "pagamentos": st["pagamentos"], "lancada": st["lancada"]}


def turno_para_fechar(env, usuario_id) -> dict:
    """O turno aberto do usuário e o que o sistema espera em cada forma (fundo de troco entra no dinheiro)."""
    C = _caixa(env)
    sessao = C.sessao_para_receber(env, usuario_id)
    if not sessao:
        raise OsErro("Você não tem caixa aberto para fechar.")
    caixa = env["fin.caixa"].browse([sessao.caixa_id])
    linhas = C.previa_fechamento(env, sessao.id)
    return {"sessao": sessao, "caixa": caixa.nome if caixa else "", "linhas": linhas,
            "esperado": sum((l["valor_sistema"] for l in linhas), ZERO)}


def fechar_turno(env, usuario_id, contagens: dict) -> list[dict]:
    """Fecha o turno conferindo cada forma (sistema x contado). Toda forma com valor no turno precisa ser contada."""
    t = turno_para_fechar(env, usuario_id)
    faltam = [l["nome"] for l in t["linhas"] if l["forma_id"] not in contagens]
    if faltam:
        raise OsErro("Informe o valor contado em: " + ", ".join(faltam) + ".")
    return _caixa(env).fechar_sessao(env, t["sessao"].id, contagens, usuario_id)
