"""Agenda de serviços: quadro do dia (uma coluna por recurso) ou da semana, e as ações do agendamento."""

from __future__ import annotations

import datetime as dt
import uuid

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from ..addons.mooduo_service import agenda as AG
from ..addons.mooduo_service import lembrete as LB
from ..addons.mooduo_service.servico import OsErro, termos_do_ramo
from ..orm import Filter
from ..views import ramo_do_env
from .records import CONFIG

router = APIRouter()

H0, H1, HPX = 7, 21, 56            # o quadro vai das 07h às 21h; cada hora ocupa 56 px
ESTADO_ROTULO = dict([("agendado", "Agendado"), ("chegou", "Chegou"), ("concluido", "Concluído"),
                      ("cancelado", "Cancelado"), ("faltou", "Faltou")])


def _web():
    from .app import env_of, friendly_error, load_context, render, toast, url_with

    return env_of, friendly_error, load_context, render, toast, url_with


def _data(v: str | None, padrao: dt.date) -> dt.date:
    """Dia pedido na URL. Fora de 2000–2100 (ou ilegível) volta ao padrão: ``?dia=9999-12-31`` estourava a conta do
    dia seguinte e dava erro 500."""
    try:
        dia = dt.date.fromisoformat(v) if v else padrao
    except ValueError:
        return padrao
    return dia if AG.ANO_MIN <= dia.year <= AG.ANO_MAX else padrao


def _faixas(itens: list[dict]) -> None:
    """Eventos que se sobrepõem na mesma coluna ficam lado a lado: define ``faixa`` e ``faixas`` de cada um."""
    itens.sort(key=lambda e: (e["ini"], e["fim"]))
    grupo: list[dict] = []
    fim_grupo = None

    def fechar():
        if not grupo:
            return
        pontas: list[dt.datetime] = []
        for e in grupo:
            for i, ponta in enumerate(pontas):
                if ponta <= e["ini"]:
                    e["faixa"], pontas[i] = i, e["fim"]
                    break
            else:
                e["faixa"] = len(pontas)
                pontas.append(e["fim"])
        for e in grupo:
            e["faixas"] = len(pontas)

    for e in itens:
        if grupo and e["ini"] >= fim_grupo:
            fechar()
            grupo.clear()
            fim_grupo = None
        grupo.append(e)
        fim_grupo = e["fim"] if fim_grupo is None else max(fim_grupo, e["fim"])
    fechar()


def _bloco(a, recursos: dict, tecnicos: dict, clientes: dict | None = None, servicos: dict | None = None) -> dict:
    ini, fim = AG._sem_tz(a.inicio), AG._sem_tz(a.fim)
    clientes, servicos = clientes or {}, servicos or {}
    return {"id": a.id, "titulo": a.titulo or "Agendamento", "estado": a.estado, "ini": ini, "fim": fim,
            "recurso": recursos.get(a.recurso_id, ""), "tecnico": tecnicos.get(a.tecnico_id, ""),
            "cliente": clientes.get(a.cliente_id, ""), "servico": servicos.get(a.tipo_id, ""),
            "observacao": (a.observacao or "").strip(), "hora": f"{ini:%H:%M}–{fim:%H:%M}"}


def _posicao(e: dict, dia: dt.date) -> None:
    topo = max((e["ini"] - dt.datetime.combine(dia, dt.time(H0))).total_seconds() / 3600, 0)
    fim = min((e["fim"] - dt.datetime.combine(dia, dt.time(H0))).total_seconds() / 3600, H1 - H0)
    e["top"] = round(topo * HPX)
    e["altura"] = max(round((fim - topo) * HPX), 22)


@router.get("/servicos/agenda", response_class=HTMLResponse)
def agenda(request: Request):
    env_of, _fe, load_context, render, _toast, url_with = _web()
    ctx = load_context(request)
    qp = request.query_params
    modo = "semana" if qp.get("modo") == "semana" else "dia"
    with env_of(ctx) as env:
        hoje_d = AG.hoje(env)
        dia = _data(qp.get("dia"), hoje_d)
        recurso_sel = qp.get("recurso") or ""
        try:
            recurso_id = uuid.UUID(recurso_sel) if recurso_sel else None
        except ValueError:
            recurso_id, recurso_sel = None, ""
        recursos_ativos = list(env["svc.recurso"].search(Filter.eq("ativo", True), order="nome", limit=50))
        nomes_rec = {r.id: r.nome for r in env["svc.recurso"].search(Filter.TRUE, limit=200)}
        # na agenda vai só o nome: o display_name leva o CPF/CNPJ, que poluía o bloco e aparecia para a equipe toda
        nomes_tec = {p.id: LB._nome_curto(p) for p in env["core.parceiro"].search(
            Filter.and_(Filter.eq("ativo", True), Filter.eq("eh_funcionario", True)), limit=200)}
        if modo == "semana":
            inicio = dia - dt.timedelta(days=dia.weekday())
            dias = [inicio + dt.timedelta(days=i) for i in range(7)]
            fim_periodo = inicio + dt.timedelta(days=7)
        else:
            inicio, dias, fim_periodo = dia, [dia], dia + dt.timedelta(days=1)
        ags = AG.do_periodo(env, inicio, fim_periodo, recurso_id)
        from .servico_web import papel_do_env

        papel, tecnico_logado = papel_do_env(env)
        if papel == "tecnico":                                   # o técnico só enxerga os horários dele
            ags = [a for a in ags if a.tecnico_id == tecnico_logado]
        ids_cli = list({a.cliente_id for a in ags if a.cliente_id})
        nomes_cli = {p.id: LB._nome_curto(p) for p in env["core.parceiro"].search(
            Filter.in_("id", ids_cli), limit=max(len(ids_cli), 1))} if ids_cli else {}
        nomes_srv = {t.id: t.nome for t in env["svc.tipo"].search(Filter.TRUE, limit=200)}
        blocos = [_bloco(a, nomes_rec, nomes_tec, nomes_cli, nomes_srv) for a in ags]

    colunas = []
    if modo == "semana":
        for d in dias:
            colunas.append({"titulo": f"{('seg','ter','qua','qui','sex','sáb','dom')[d.weekday()]} {d:%d/%m}", "dia": d,
                            "recurso_id": recurso_sel, "hoje": d == hoje_d,
                            "eventos": [e for e in blocos if e["ini"].date() == d]})
    else:
        alvo = [r for r in recursos_ativos if not recurso_id or r.id == recurso_id]
        for r in alvo:
            colunas.append({"titulo": r.nome, "dia": dia, "recurso_id": str(r.id),
                            "eventos": [e for e in blocos if e["recurso"] == r.nome]})
        sem = [e for e in blocos if not e["recurso"] or e["recurso"] not in {r.nome for r in alvo}]
        if sem or not colunas:
            colunas.append({"titulo": "Sem recurso", "dia": dia, "recurso_id": "", "eventos": sem})
    for c in colunas:
        for e in c["eventos"]:
            _posicao(e, c["dia"])
        _faixas(c["eventos"])

    passo = dt.timedelta(days=7 if modo == "semana" else 1)
    horas = list(range(H0, H1))
    return render(request, "servicos_agenda.html", ctx, modo=modo, dia=dia, colunas=colunas, horas=horas, hpx=HPX,
                  recursos=recursos_ativos, recurso_sel=recurso_sel,
                  anterior=url_with(request, dia=(dia - passo).isoformat()),
                  proximo=url_with(request, dia=(dia + passo).isoformat()),
                  hoje_url=url_with(request, dia=None), estados=ESTADO_ROTULO,
                  url_dia=url_with(request, modo=None), url_semana=url_with(request, modo="semana"),
                  titulo_periodo=(f"{dias[0]:%d/%m} a {dias[-1]:%d/%m/%Y}" if modo == "semana"
                                  else f"{('segunda','terça','quarta','quinta','sexta','sábado','domingo')[dia.weekday()]}, {dia:%d/%m/%Y}"))


def _acao(request: Request, rid: uuid.UUID, fn, ok: str, destino=None):
    env_of, friendly_error, load_context, _render, toast, _u = _web()
    ctx = load_context(request)
    volta = f"/servicos/agendamentos/{rid}"
    ramo_atual = ""
    try:
        with env_of(ctx) as env:
            ramo_atual = ramo_do_env(env)
            ag = env["svc.agendamento"].browse([rid])
            if not ag:
                raise OsErro("Agendamento não encontrado nesta empresa.")
            res = fn(env, ag)
            if destino and res:
                volta = destino(res)
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", termos_do_ramo(str(exc) if isinstance(exc, OsErro) else friendly_error(exc), ramo_atual))
        return RedirectResponse(volta, status_code=303)
    toast(request, "success", termos_do_ramo(ok, ramo_atual))      # salão: "Atendimento aberto…", não "OS aberta…"
    return RedirectResponse(volta, status_code=303)


@router.post("/servicos/agendamentos/{rid}/estado/{novo}")
def ag_estado(request: Request, rid: uuid.UUID, novo: str):
    if novo not in ("chegou", "cancelado", "faltou", "concluido"):
        return RedirectResponse(f"/servicos/agendamentos/{rid}", status_code=303)
    return _acao(request, rid, lambda env, ag: AG.mudar_estado(env, ag, novo), f"Agendamento: {ESTADO_ROTULO[novo].lower()}.")


@router.post("/servicos/agendamentos/{rid}/gerar-os")
def ag_gerar_os(request: Request, rid: uuid.UUID):
    return _acao(request, rid, AG.gerar_os, "OS aberta a partir do agendamento.", destino=lambda o: f"/servicos/{o.id}")


def botoes(rec) -> list[dict]:
    if not rec or not rec.id:
        return []
    base = f"/servicos/agendamentos/{rec.id}"
    out = []
    if rec.estado in ("agendado", "chegou") and not rec.ordem_id:
        out.append({"url": base + "/gerar-os", "label": "Gerar OS", "primary": True})
    if rec.estado == "agendado":
        out.append({"url": base + "/estado/chegou", "label": "Chegou"})
        out.append({"url": base + "/estado/faltou", "label": "Faltou"})
    if rec.estado == "chegou":
        out.append({"url": base + "/estado/concluido", "label": "Concluir"})
    if rec.estado in ("agendado", "chegou"):
        out.append({"url": base + "/estado/cancelado", "label": "Cancelar",
                    "confirm": "O horário fica livre. Dá para marcar outro depois.", "confirm_title": "Cancelar o agendamento?"})
    if rec.ordem_id:
        out.append({"url": f"/servicos/{rec.ordem_id}", "label": "Abrir OS", "method": "get"})
    from ..addons.mooduo_service.servico import RAMOS_ATENDIMENTO

    ramo_atual = ramo_do_env(rec.env)
    if ramo_atual in RAMOS_ATENDIMENTO and rec.cliente_id:     # lembrete e confirmação do horário (só enfileiram)
        if rec.estado == "agendado":
            out.append({"url": base + "/mensagem/confirmacao", "label": "Pedir confirmação"})
            out.append({"url": base + "/mensagem/lembrete", "label": "Enviar lembrete"})
        out.append({"url": base + "/mensagens", "label": "Mensagens", "method": "get"})
    if ramo_atual in RAMOS_ATENDIMENTO and rec.estado in ("agendado", "chegou"):
        # salão e barbearia: um clique inicia (chegou + comanda) e outro finaliza e cobra, no lugar de Gerar/Chegou/Concluir
        fluxo = {"/gerar-os", "/estado/chegou", "/estado/concluido"}
        out = [b for b in out if not any(b["url"].endswith(x) for x in fluxo)]
        if rec.estado == "agendado" or not rec.ordem_id:
            out.insert(0, {"url": base + "/iniciar", "label": "Iniciar atendimento",
                           "primary": rec.estado == "agendado"})
        if rec.estado == "chegou" and rec.cliente_id:
            out.insert(0, {"url": base + "/finalizar", "label": "Finalizar e cobrar", "primary": True})
    if ramo_atual in RAMOS_ATENDIMENTO:                     # salão: "Gerar atendimento", não "Gerar OS"
        for b in out:
            b["label"] = termos_do_ramo(b["label"], ramo_atual)
    return out


if "svc.agendamento" in CONFIG:
    CONFIG["svc.agendamento"]["flow_buttons"] = botoes
    CONFIG["svc.agendamento"]["prefill"] = ("inicio", "fim", "recurso_id", "tecnico_id", "cliente_id")
