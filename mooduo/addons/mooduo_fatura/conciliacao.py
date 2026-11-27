"""Conciliação do extrato no mesmo critério do Odoo.

Cada linha do arquivo vira um lançamento. A sugestão casa o valor com o saldo
de uma parcela em aberto, no sentido certo (crédito com fatura de cliente,
débito com fatura de fornecedor). A baixa automática só acontece quando sobra
um único candidato e o nome do parceiro ou o número da fatura aparece no texto.
Confirmar grava o recebimento ou o pagamento no diário da conta, como a baixa
manual da fatura.
"""

from __future__ import annotations

import unicodedata
from datetime import date
from decimal import Decimal

from ...orm import Filter
from .extrato_arquivo import ExtratoArquivoErro, ler
from .servico import FaturaErro, pagar_ou_receber

ZERO = Decimal("0")
CENTAVOS = Decimal("0.02")
ENTRADA = {"venda", "devolucao_compra"}
SAIDA = {"compra", "devolucao_venda"}


class ExtratoErro(Exception):
    """O extrato não pôde ser importado ou a linha não pôde ser conciliada."""


def importar(env, conta_id, nome_arquivo: str, conteudo: bytes):
    conta = env["fin.conta_bancaria"].browse([conta_id])
    if not conta or not conta.ativo:
        raise ExtratoErro("Escolha uma conta bancária ativa.")
    try:
        formato, cab, linhas = ler(nome_arquivo, conteudo)
    except ExtratoArquivoErro as exc:
        raise ExtratoErro(str(exc)) from exc
    novas = []
    repetidas = 0
    vistos: set[str] = set()
    for item in linhas:
        chave = item["identificador"]
        if chave in vistos:
            repetidas += 1
            continue
        vistos.add(chave)
        ja = env["fin.extrato_bancario"].search(Filter.and_(
            Filter.eq("conta_bancaria_id", conta.id),
            Filter.eq("identificador_externo", chave),
        ), limit=1)
        if ja:
            repetidas += 1
            continue
        novas.append(item)
    if not novas:
        raise ExtratoErro("Esse extrato já foi importado nesta conta. Nenhum lançamento novo.")
    datas = [item["data"] for item in novas]
    dados = {
        "conta_bancaria_id": conta.id,
        "nome": (nome_arquivo or "Extrato")[:120],
        "formato": formato,
        "data_inicio": min(datas),
        "data_fim": max(datas),
        "arquivo_nome": (nome_arquivo or "")[:180],
        "conta_arquivo": cab.get("conta_arquivo") or "",
    }
    if cab.get("saldo_final") is not None:
        dados["saldo_final"] = cab["saldo_final"]
    extrato = env["fin.extrato"].create(dados)
    for item in novas:
        env["fin.extrato_bancario"].create({
            "extrato_id": extrato.id,
            "conta_bancaria_id": conta.id,
            "identificador_externo": item["identificador"],
            "data": item["data"],
            "valor": item["valor"],
            "tipo": item["tipo"],
            "descricao": item["descricao"],
            "documento": item["documento"],
        })
    return extrato, repetidas


def ficha(env, extrato) -> list[dict]:
    """Linhas do extrato com até três parcelas candidatas, da mais parecida para a menos."""
    linhas = list(env["fin.extrato_bancario"].search(Filter.eq("extrato_id", extrato.id), order="data, id"))
    indice = _indice(env)
    saida = []
    for linha in linhas:
        sugestoes = [] if linha.conciliado else _sugerir(linha, indice)
        saida.append({"linha": linha, "sugestoes": sugestoes[:8], "automatica": _unica_forte(sugestoes)})
    return saida


def conciliar_sugestoes(env, extrato) -> int:
    """Confirma só o que o Odoo conciliaria sozinho: um candidato, valor igual e nome ou número no texto."""
    diario = _diario(env, extrato.conta_bancaria_id)
    feitas = 0
    for item in ficha(env, extrato):
        if not item["automatica"]:
            continue
        _baixar(env, item["linha"], item["sugestoes"][0], diario)
        feitas += 1
    _fechar_se_completo(env, extrato)
    return feitas


def conciliar_linha(env, extrato, linha_id, parcela_id) -> None:
    linha = env["fin.extrato_bancario"].browse([linha_id])
    if not linha or linha.extrato_id != extrato.id:
        raise ExtratoErro("Lançamento não encontrado neste extrato.")
    if linha.conciliado:
        raise ExtratoErro("Esta linha já está conciliada.")
    candidata = next((s for s in _sugerir(linha, _indice(env)) if s["parcela"].id == parcela_id), None)
    if candidata is None:
        parcela = env["fin.parcela"].browse([parcela_id])
        if not parcela or parcela.situacao != "aberta":
            raise ExtratoErro("A parcela não está em aberto.")
        mov = env["fin.movimento"].browse([parcela.movimento_id])
        if not _sentido_certo(linha.tipo, mov.tipo) or mov.estado != "lancado":
            raise ExtratoErro("Essa parcela não é do mesmo sentido do lançamento (entrada com cliente, saída com fornecedor).")
        if abs(Decimal(str(linha.valor)) - Decimal(str(parcela.saldo))) > CENTAVOS and Decimal(str(linha.valor)) > Decimal(str(parcela.saldo)):
            raise ExtratoErro("O valor do extrato é maior que o saldo da parcela. Ajuste a fatura antes de conciliar.")
        parceiro = env["core.parceiro"].browse([parcela.parceiro_id]) if parcela.parceiro_id else None
        candidata = {"parcela": parcela, "movimento": mov, "parceiro": parceiro, "pontos": 40, "regra": "escolha manual"}
    _baixar(env, linha, candidata, _diario(env, extrato.conta_bancaria_id))
    _fechar_se_completo(env, extrato)


def _baixar(env, linha, candidata, diario) -> None:
    saldo = Decimal(str(candidata["parcela"].saldo or 0))
    valor = Decimal(str(linha.valor))
    if valor - saldo > CENTAVOS:
        raise ExtratoErro("O valor do extrato é maior que o saldo da parcela. Ajuste a fatura antes de conciliar.")
    contra = env["fin.movimento_linha"].search(Filter.and_(
        Filter.eq("parcela_id", candidata["parcela"].id), Filter.eq("tipo_linha", "contrapartida")), limit=1)
    if not contra:
        raise ExtratoErro("A parcela não tem linha a pagar ou a receber para baixar.")
    try:
        pag = pagar_ou_receber(env, contra.id, diario.id, data=linha.data, valor=valor)
    except FaturaErro as exc:
        raise ExtratoErro(str(exc)) from exc
    parceiro = candidata["parceiro"]
    env["fin.conciliacao_bancaria"].create({
        "extrato_id": linha.id,
        "movimento_id": pag.id,
        "estado": "confirmada",
        "regra": candidata["regra"],
        "confianca": candidata["pontos"],
        "diferenca": saldo - valor,
    })
    linha.write({
        "conciliado": True,
        "movimento_id": pag.id,
        "parceiro_id": parceiro.id if parceiro else None,
    })


def _fechar_se_completo(env, extrato) -> None:
    aberto = env["fin.extrato_bancario"].search(Filter.and_(
        Filter.eq("extrato_id", extrato.id), Filter.eq("conciliado", False)), limit=1)
    if not aberto and extrato.estado != "conciliado":
        extrato.write({"estado": "conciliado"})


def _diario(env, conta_id):
    dia = env["fin.diario"].search(Filter.and_(
        Filter.eq("conta_bancaria_id", conta_id), Filter.eq("tipo", "banco")), limit=1)
    if not dia:
        raise ExtratoErro("Cadastre um diário do tipo Banco nesta conta bancária antes de conciliar.")
    return dia


def _indice(env) -> list[dict]:
    parcelas = list(env["fin.parcela"].search(Filter.and_(
        Filter.eq("situacao", "aberta"), Filter.gt("saldo", 0)), limit=3000))
    if not parcelas:
        return []
    movs = {m.id: m for m in env["fin.movimento"].search(Filter.in_("id", list({p.movimento_id for p in parcelas})))}
    pids = list({p.parceiro_id for p in parcelas if p.parceiro_id})
    pessoas = {p.id: p for p in env["core.parceiro"].search(Filter.in_("id", pids))} if pids else {}
    saida = []
    for parcela in parcelas:
        mov = movs.get(parcela.movimento_id)
        if not mov or mov.estado != "lancado" or mov.tipo not in ENTRADA | SAIDA:
            continue
        saida.append({"parcela": parcela, "movimento": mov, "parceiro": pessoas.get(parcela.parceiro_id)})
    return saida


def _sugerir(linha, indice: list[dict]) -> list[dict]:
    valor = Decimal(str(linha.valor))
    texto = _norm(linha.descricao or "")
    doc = _norm(linha.documento or "")
    saida = []
    for item in indice:
        if not _sentido_certo(linha.tipo, item["movimento"].tipo):
            continue
        saldo = Decimal(str(item["parcela"].saldo or 0))
        exato = abs(saldo - valor) <= CENTAVOS
        nome = item["parceiro"].nome if item["parceiro"] else ""
        nome_bate = bool(nome and _nome_no_texto(nome, texto))
        ref = _norm(item["movimento"].nome or "")
        doc_bate = bool(ref and len(ref) >= 3 and (ref in texto or (doc and doc in ref)))
        # Valor menor que o saldo só entra na lista quando o texto cita o parceiro ou a fatura.
        # Sem isso, uma tarifa pequena casaria com toda parcela em aberto.
        if not exato and not (valor < saldo and (nome_bate or doc_bate)):
            continue
        pontos = 40 if exato else 20
        regra = "valor"
        if nome_bate:
            pontos += 40
            regra = "valor e parceiro"
        if doc_bate:
            pontos += 30
            regra = "valor e documento"
        if isinstance(linha.data, date) and item["parcela"].vencimento:
            if abs((item["parcela"].vencimento - linha.data).days) <= 7:
                pontos += 10
        saida.append({**item, "pontos": min(pontos, 100), "regra": regra})
    saida.sort(key=lambda s: (-s["pontos"], str(s["parcela"].vencimento or ""), str(s["parcela"].id)))
    return saida


def _unica_forte(sugestoes: list[dict]) -> bool:
    fortes = [s for s in sugestoes if s["pontos"] >= 80 and s["regra"] != "escolha manual"]
    return len(fortes) == 1 and fortes[0] is sugestoes[0]


def _sentido_certo(tipo_linha: str, tipo_movimento: str) -> bool:
    return tipo_movimento in (ENTRADA if tipo_linha == "credito" else SAIDA)


def _norm(texto: str) -> str:
    base = unicodedata.normalize("NFD", texto or "")
    base = "".join(c for c in base if unicodedata.category(c) != "Mn")
    return " ".join(base.lower().split())


def _nome_no_texto(nome: str, texto: str) -> bool:
    partes = [p for p in _norm(nome).split() if len(p) >= 4]
    return any(p in texto for p in partes)
