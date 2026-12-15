"""Interface de relatórios de contas: filtros e links preservam o recorte."""
from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from urllib.parse import urlencode
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse

from ..addons.mooduo_fatura import relatorios_contas as R
from ..addons.mooduo_fatura.servico import _hoje
from ..orm import AccessError, Filter
from .app import brl, env_of, load_context, render

router = APIRouter()
BASE = "/contas/relatorios"
AP = "pagar"
AR = "receber"
MODOS = {
    "ap-aging": ("Aging a pagar", AP),
    "ap-conciliacao": ("Conciliação a pagar", AP),
    "ap-posicao": ("Posição de títulos a pagar", AP),
    "ap-pagamentos": ("Pagamentos realizados", AP),
    "ar-aging": ("Aging a receber", AR),
    "ar-inadimplencia": ("Inadimplência por período", AR),
    "ar-clientes": ("Análise por cliente", AR),
    "ar-recebimentos": ("Recebimentos realizados", AR),
    "fluxo": ("Fluxo de caixa projetado", None),
    "painel": ("Painel financeiro", None),
    "aging": ("Aging consolidado", None),
}


def _data(valor, padrao):
    try:
        return date.fromisoformat(valor) if valor else padrao
    except ValueError as exc:
        raise HTTPException(422, "Data inválida.") from exc


def _uuid(valor):
    try:
        return UUID(valor) if valor else None
    except ValueError as exc:
        raise HTTPException(422, "Filtro inválido.") from exc


def _total(itens, chave="saldo"):
    return sum((i[chave] for i in itens), R.ZERO)


def _realizados(eventos):
    por_mov = {}
    for b in eventos:
        r = por_mov.setdefault(b["id"], {**b, "aplicado": R.ZERO, "titulos": [],
                                       "valor_caixa": b["caixa"] if b["valor"] > 0 else -b["caixa"]})
        r["aplicado"] += b["valor"]
        r["titulos"].append(b["titulo"])
    return sorted(por_mov.values(), key=lambda i: (i["data"], str(i["id"])), reverse=True)


@router.get(BASE, response_class=HTMLResponse)
@router.get(BASE + "/{modo}", response_class=HTMLResponse)
def relatorio_contas(request: Request, modo: str = "painel"):
    if modo not in MODOS:
        raise HTTPException(404, "Relatório não encontrado.")
    titulo, lado = MODOS[modo]
    p = request.query_params
    ctx = load_context(request)
    with env_of(ctx) as env:
        modelos = ["fin.parcela", "fin.movimento", "fin.movimento_linha", "fin.parcela_baixa", "fin.conta"]
        if not env.acesso.app_visivel("financeiro") or any(not env.acesso.pode(m, "read") for m in modelos):
            raise AccessError("Sem permissão para consultar os relatórios financeiros.")
        hoje = _hoje(env)
        corte = _data(p.get("corte"), hoje)
        if not date(1900, 1, 1) <= corte <= hoje:
            raise HTTPException(422, "A data-base deve estar entre 1900 e hoje.")
        de = _data(p.get("de"), corte.replace(day=1))
        ate = _data(p.get("ate"), corte + timedelta(days=30) if modo == "fluxo" else corte)
        if not (date(1900, 1, 1) <= de <= ate <= date(2200, 1, 1)) or (
                modo != "fluxo" and ate > corte):
            raise HTTPException(422, "Confira as datas: o período realizado não pode ultrapassar a data-base.")
        if modo == "fluxo" and not (corte <= ate <= corte + timedelta(days=366)):
            raise HTTPException(422, "A projeção aceita até 366 dias após a data-base.")
        titulos, baixas = R.carregar(env, corte)
        razao = R.razao_contas(env, corte) if modo == "ap-conciliacao" else []
        caixa = R.razao_contas(env, corte, "asset_cash") if modo in ("painel", "fluxo") else []
        ids_etiquetas = {i for t in titulos for i in t["etiquetas"]}
        etiquetas = {}
        if ids_etiquetas and "etiqueta.gerencial" in env and env.acesso.pode("etiqueta.gerencial", "read"):
            etiquetas = {e.id: e.nome for e in env["etiqueta.gerencial"].search(
                Filter.in_("id", list(ids_etiquetas)))}

    sem_parceiro = p.get("parceiro") == "sem"
    parceiro = _uuid(p.get("parceiro")) if not sem_parceiro else None
    resp = _uuid(p.get("responsavel"))
    etiqueta = _uuid(p.get("etiqueta"))
    conta = _uuid(p.get("conta"))
    if modo == "ap-conciliacao":
        parceiro = resp = etiqueta = None
        sem_parceiro = False
    grupo = p.get("faixa", "")
    lista = [t for t in titulos if (not lado or t["lado"] == lado)
             and (not parceiro or t["parceiro"] == parceiro) and (not sem_parceiro or not t["parceiro"])
             and (not resp or t["resp_id"] == resp)
             and (not etiqueta or etiqueta in t["etiquetas"]) and (not conta or t["conta"] == conta)]
    incertos = [t for t in lista if t["incerto"]]
    abertos = [t for t in lista if not t["incerto"] and t["saldo"] > 0]
    permitidos = {t["id"] for t in lista}
    eventos = [b for b in baixas if b["parcela_id"] in permitidos and b["tem_caixa"] and de <= b["data"] <= ate]
    linhas = abertos
    resumo = []
    clientes = []
    conciliacao = []
    fluxo = []
    grafico = []

    def link(destino, **extra):
        filtro = {"corte": corte.isoformat()}
        if destino in ("ar-inadimplencia", "ar-clientes", "ap-pagamentos", "ar-recebimentos", "painel"):
            filtro.update({"de": de.isoformat(), "ate": min(ate, corte).isoformat()})
        filtro.update({k: p[k] for k in ("parceiro", "responsavel", "etiqueta", "conta") if p.get(k)})
        filtro.update({k: v for k, v in extra.items() if v is not None})
        return f"{BASE}/{destino}?" + urlencode(filtro)

    if modo in ("ap-aging", "ar-aging", "aging"):
        resumo = [{"rotulo": f, "valor": _total(t for t in abertos if t["faixa"] == f),
                   "url": link(modo, faixa=f)} for f in R.FAIXAS]
        if grupo in R.FAIXAS:
            linhas = [t for t in abertos if t["faixa"] == grupo]
    elif modo == "ar-inadimplencia":
        linhas = [t for t in abertos if t["vencimento"] < corte and de <= t["vencimento"] <= ate]
    elif modo == "ar-clientes":
        dados = {}
        apropriar = defaultdict(list)
        for b in eventos:
            apropriar[b["parcela_id"]].append(b)
        for t in lista:
            k = t["parceiro"]
            c = dados.setdefault(k, {"nome": t["nome"], "pago": R.ZERO, "saldo": R.ZERO,
                                     "numerador": R.ZERO, "eventos": [], "url": link(modo, parceiro=k or "sem")})
            if not t["incerto"]:
                c["saldo"] += t["saldo"]
            for b in apropriar[t["id"]]:
                c["pago"] += b["valor"]
                if not b["estornado"]:
                    c["numerador"] += b["valor"] * max(0, (b["data"] - t["data"]).days)
                    c["peso"] = c.get("peso", R.ZERO) + b["valor"]
                c["eventos"].append(b)
        for c in dados.values():
            c["prazo"] = c["numerador"] / c["peso"] if c.get("peso") else None
        clientes = sorted(dados.values(), key=lambda c: (-c["saldo"], c["nome"]))
    elif modo == "ap-conciliacao":
        saldos = defaultdict(lambda: R.ZERO)
        for t in abertos:
            saldos[t["conta"]] += t["saldo"]
        mapa = {a["id"]: a for a in razao if not conta or conta == a["id"]}
        for k in saldos.keys() | mapa.keys():
            a = mapa.get(k)
            conciliacao.append({"nome": a["nome"] if a else "Conta fora do grupo a pagar / sem classificação",
                                "auxiliar": saldos[k], "razao": a["razao"] if a else R.ZERO,
                                "dif": saldos[k] - (a["razao"] if a else R.ZERO),
                                "url": f"/financeiro/relatorios/razao?de=1900-01-01&ate={corte}&conta={k}"
                                if k else None})
        conciliacao.sort(key=lambda x: x["nome"])
    elif modo == "fluxo":
        agenda = defaultdict(lambda: {AP: R.ZERO, AR: R.ZERO, "titulos": []})
        for t in abertos:
            if t["vencimento"] <= ate:
                dia = max(corte, t["vencimento"])
                agenda[dia][t["lado"]] += t["saldo"]
                agenda[dia]["titulos"].append(t)
        acumulado = R.ZERO
        for dia, a in sorted(agenda.items()):
            liquido = a[AR] - a[AP]
            acumulado += liquido
            fluxo.append({"dia": dia, "entrada": a[AR], "saida": a[AP], "liquido": liquido,
                          "acumulado": acumulado, "projetado": _total(caixa, "razao") + acumulado, "titulos": a["titulos"]})
    elif modo == "painel":
        grafico = [{"faixa": f, "valores": [
            {"lado": label, "valor": _total(t for t in abertos if t["faixa"] == f and t["lado"] == k),
             "url": link(f"{prefixo}-aging", faixa=f)}
            for prefixo, k, label in (("ap", AP, "A pagar"), ("ar", AR, "A receber"))
        ]} for f in R.FAIXAS]
        maior = max((v["valor"] for g in grafico for v in g["valores"]), default=R.ZERO)
        for g in grafico:
            for v in g["valores"]:
                v["pct"] = int(v["valor"] * 100 / maior) if maior else 0
        for prefixo, chave, rotulo in (("ap", AP, "A pagar"), ("ar", AR, "A receber")):
            resumo.append({"rotulo": rotulo, "valor": _total(t for t in abertos if t["lado"] == chave),
                           "url": link(f"{prefixo}-aging")})
        for destino, k, titulo_card in (("ap-pagamentos", AP, "Pagamentos no período"),
                                         ("ar-recebimentos", AR, "Recebimentos no período")):
            movimentos = _realizados(b for b in eventos if b["titulo"]["lado"] == k)
            resumo.append({"rotulo": titulo_card, "valor": _total(movimentos, "valor_caixa"),
                           "url": link(destino)})
        resumo.extend([
            {"rotulo": "A receber em atraso", "valor": _total(
                t for t in abertos if t["lado"] == AR and t["vencimento"] < corte),
             "url": link("ar-inadimplencia", de="1900-01-01", ate=corte)},
            {"rotulo": "Saldo contábil de caixa e bancos", "valor": _total(caixa, "razao"),
             "url": f"/financeiro/relatorios/caixa?de=1900-01-01&ate={corte}"},
            {"rotulo": "Posição líquida em aberto", "valor": _total(t for t in abertos if t["lado"] == AR)
             - _total(t for t in abertos if t["lado"] == AP), "url": link("aging")},
        ])

    realizados = _realizados(eventos) if modo in ("ap-pagamentos", "ar-recebimentos") else []
    lista_opcoes = {"parceiros": {}, "responsaveis": {}, "etiquetas": etiquetas}
    for t in titulos:
        if not lado or t["lado"] == lado:
            if t["parceiro"]:
                lista_opcoes["parceiros"][t["parceiro"]] = t["nome"]
            if t["resp_id"]:
                lista_opcoes["responsaveis"][t["resp_id"]] = t["responsavel"] or "Responsável"
    return render(request, "contas_relatorios.html", ctx, base=BASE, modo=modo, titulo=titulo, lado=lado,
                  modos=MODOS, brl=brl, corte=corte, de=de, ate=ate, grupo=grupo, link=link,
                  linhas=linhas, resumo=resumo, grafico=grafico, clientes=clientes, conciliacao=conciliacao, fluxo=fluxo,
                  incertos=incertos, realizados=realizados, parceiro=parceiro, sem_parceiro=sem_parceiro, resp=resp,
                  etiqueta=etiqueta, opcoes=lista_opcoes, saldo_lista=_total(linhas),
                  caixa_total=_total(realizados, "valor_caixa"), caixa_base=_total(caixa, "razao"))

