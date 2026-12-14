"""PDF financeiro somente das contrapartidas selecionadas em A Pagar/A Receber."""
from __future__ import annotations

from collections import defaultdict
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request

from ..addons.mooduo_fatura import relatorios_contas as R, servico as F
from ..addons.mooduo_settings.relatorio import layout_efetivo
from ..orm import AccessError, Filter
from . import relatorios_listas as L
from .app import env_of, load_context, render

router = APIRouter(prefix="/contas")
MAX_SELECAO = 1000
OPCOES = {
    "pagar": {"aging": "Aging a pagar", "posicao": "Posição de títulos a pagar",
              "pagamentos": "Pagamentos realizados"},
    "receber": {"aging": "Aging a receber", "inadimplencia": "Inadimplência na data-base",
                "clientes": "Análise por cliente", "recebimentos": "Recebimentos realizados"},
}
CAIXA = {"pagamentos", "recebimentos"}


def opcoes_selecao(papel):
    return [(f"/contas/{papel}/imprimir/{k}/pdf", rotulo) for k, rotulo in OPCOES[papel].items()]


def _ids(form):
    bruto = form.getlist("ids")
    if not bruto or len(bruto) > MAX_SELECAO:
        raise HTTPException(422, "Selecione de 1 a 1.000 registros de contas para imprimir.")
    try:
        return sorted({UUID(str(a)) for a in bruto})
    except ValueError as exc:
        raise HTTPException(422, "A seleção contém um identificador inválido.") from exc


class SelecaoIncompativel(Exception):
    def __init__(self, motivo: str, documento: str = ""):
        super().__init__(motivo)
        self.motivo = motivo
        self.documento = documento


def _grupo_legado(env, ln, mov):
    """Não divide uma partida por aproximação: exige o vínculo contábil verificável do grupo inteiro."""
    contras = env.conn.execute(
        """SELECT id,parcela_id FROM fin_movimento_linha
            WHERE company_id=%s AND movimento_id=%s AND tipo_linha='contrapartida'""",
        (env.company_id, mov.id),
    ).fetchall()
    if [i for i, rel in contras if rel is None] != [ln.id]:
        raise SelecaoIncompativel("Há mais de uma contrapartida sem vínculo neste documento.", mov.nome)
    relacionados = {rel for _, rel in contras if rel}
    restantes = {i for i, in env.conn.execute(
        """SELECT id FROM fin_parcela WHERE company_id=%s AND movimento_id=%s""",
        (env.company_id, mov.id),
    ).fetchall()} - relacionados
    if not restantes:
        raise SelecaoIncompativel("Esta linha não tem uma parcela verificável associada.", mov.nome)
    if len(restantes) > MAX_SELECAO:
        raise SelecaoIncompativel("O grupo de parcelas excede o limite de impressão.", mov.nome)
    pars = tuple(env["fin.parcela"].search(Filter.and_(
        Filter.eq("company_id", env.company_id), Filter.eq("movimento_id", mov.id), Filter.in_("id", restantes))))
    if {p.id for p in pars} != restantes:
        raise AccessError("Há títulos selecionados indisponíveis para esta impressão.")
    if len({p.numero for p in pars}) != len(pars):
        raise SelecaoIncompativel("Há parcelas com numeração repetida neste documento.", mov.nome)
    nominal = abs((ln.debito or R.ZERO) - (ln.credito or R.ZERO))
    total = sum((p.valor or R.ZERO for p in pars), R.ZERO)
    if not nominal or total != nominal:
        raise SelecaoIncompativel("O valor original das parcelas não confere com a contrapartida selecionada.", mov.nome)
    return pars


def _parcelas(env, papel, ids):
    visitas = tuple(env["fin.movimento_linha"].search(Filter.and_(
        Filter.eq("company_id", env.company_id), Filter.in_("id", ids))))
    if len(visitas) != len(ids):
        raise AccessError("Há itens selecionados que não estão disponíveis na empresa ativa.")
    mids = {ln.movimento_id for ln in visitas}
    movimentos = {m.id: m for m in env["fin.movimento"].search(Filter.and_(
        Filter.eq("company_id", env.company_id), Filter.in_("id", mids), Filter.eq("estado", "lancado")))}
    if len(movimentos) != len(mids):
        raise AccessError("A seleção contém documento não lançado ou indisponível.")
    saida = set()
    grupos = 0
    for ln in visitas:
        mov = movimentos[ln.movimento_id]
        if (ln.tipo_linha != "contrapartida" or mov.estorno_de
                or F.lado_da_partida(ln.debito, ln.credito, mov.tipo) != papel):
            raise HTTPException(422, "Selecione apenas títulos do lado indicado.")
        if ln.parcela_id:
            pars = env["fin.parcela"].search(Filter.and_(
                Filter.eq("company_id", env.company_id), Filter.eq("movimento_id", mov.id),
                Filter.eq("id", ln.parcela_id)), limit=2)
            if len(pars) != 1:
                raise SelecaoIncompativel("O vínculo desta contrapartida com a parcela não pôde ser validado.", mov.nome)
        else:
            pars = _grupo_legado(env, ln, mov)
            grupos += len(pars) > 1
        saida.update(p.id for p in pars)
        if len(saida) > MAX_SELECAO:
            raise SelecaoIncompativel("A seleção excede mil parcelas; escolha menos linhas.")
    return saida, grupos


def _somar(dados, campo):
    return sum((item[campo] for item in dados), R.ZERO)


def _corpo(titulo, modo, corte, n, titulos, eventos, grupos=0, linhas=0):
    incertos = [t for t in titulos if t["incerto"]]
    aptos = [t for t in titulos if not t["incerto"]]
    abertos = [t for t in aptos if t["saldo"] > 0]
    movimentos = [e for e in eventos if e["tem_caixa"]]
    html = f"<h2>{L._e(titulo)}</h2><p class=\"rel-resumo\">Somente títulos selecionados: {n}. Data-base: {L._data(corte)}."
    if modo in CAIXA or modo == "clientes":
        html += " Histórico comprovado até a data-base."
    html += "</p>"
    if grupos:
        html += f"<p>{linhas} linha(s) marcada(s). Uma linha legada pode representar várias parcelas do mesmo documento quando o vínculo e o total original conferem.</p>"
    if incertos:
        html += "<p>Os títulos com histórico incompleto estão identificados abaixo e não compõem os saldos.</p>"
    if modo in CAIXA:
        # Aplicado é valor registrado para o título escolhido, não o caixa integral do lançamento.
        html += "<p>Movimentos de caixa e banco com baixa vinculada. Valores aplicados apenas aos títulos selecionados; os estornos entram com sinal negativo.</p>"
        itens = [[L._data(e["data"]), e["documento"], e["tipo"], e["titulo"]["documento"], e["titulo"]["nome"],
                  L._brl(e["valor"])] for e in sorted(movimentos, key=lambda e: (e["data"], str(e["id"])))]
        html += L._tabela(["Data", "Movimento", "Tipo", "Título", "Parceiro", "Aplicado ao título"], itens,
                         ["Total aplicado", "", "", "", "", L._brl(_somar(movimentos, "valor"))], {5})
    elif modo == "clientes":
        html += "<p>O recebido e o saldo consideram só os títulos selecionados. Prazo médio: dias da emissão à baixa, ponderados pelo valor recebido não estornado.</p>"
        numero = defaultdict(list)
        feitos = defaultdict(list)
        for t in aptos:
            numero[t["nome"], t["parceiro"]].append(t)
        for ev in movimentos:
            t = ev["titulo"]
            if not t["incerto"]:
                feitos[t["nome"], t["parceiro"]].append(ev)
        linhas = []
        for k, docs in sorted(numero.items(), key=lambda item: item[0][0]):
            feitos_k = feitos[k]
            ativos = [e for e in feitos_k if not e["estornado"]]
            peso = _somar(ativos, "valor")
            prazo = sum((e["valor"] * max(0, (e["data"] - e["titulo"]["data"]).days) for e in ativos), R.ZERO)
            linhas.append([k[0], L._brl(_somar(feitos_k, "valor")), L._brl(_somar(docs, "saldo")),
                           f"{prazo / peso:.1f} dias".replace(".", ",") if peso else "—"])
        html += L._tabela(["Cliente", "Recebido e aplicado", "Em aberto na data-base", "Prazo médio"], linhas,
                         alinhar_direita={1, 2, 3})
    else:
        if modo == "aging":
            faixas = [[rotulo, L._brl(_somar([a for a in abertos if a["faixa"] == rotulo], "saldo"))]
                      for rotulo in R.FAIXAS]
            html += L._tabela(["Faixa de vencimento", "Saldo"], faixas, alinhar_direita={1})
        if modo == "inadimplencia":
            abertos = [a for a in abertos if a["vencimento"] < corte]
        linhas = [[t["documento"], str(t["numero"]), t["nome"], L._data(t["vencimento"]), t["faixa"],
                   L._brl(t["valor"]), L._brl(t["saldo"])] for t in abertos]
        html += L._tabela(["Título", "Parcela", "Parceiro", "Vencimento", "Faixa", "Valor original", "Saldo na data-base"],
                         linhas, ["Total", "", "", "", "", "", L._brl(_somar(abertos, "saldo"))], {5, 6})
    if incertos:
        html += "<h3>Histórico incompleto</h3>" + L._tabela(
            ["Título", "Parcela", "Parceiro", "Vencimento"],
            [[t["documento"], str(t["numero"]), t["nome"], L._data(t["vencimento"])] for t in incertos])
    return html


@router.post("/{papel}/imprimir/{modo}/pdf")
async def imprimir_selecao_pdf(request: Request, papel: str, modo: str):
    titulo = OPCOES.get(papel, {}).get(modo)
    if not titulo:
        raise HTTPException(404)
    form = await request.form(max_fields=MAX_SELECAO + 12)
    ctx = load_context(request)
    try:
        ids = _ids(form)
        with env_of(ctx) as env:
            modelos = ("fin.movimento_linha", "fin.movimento", "fin.parcela", "fin.parcela_baixa", "fin.conta")
            if not env.acesso.app_visivel("financeiro") or any(not env.acesso.pode(m, "read") for m in modelos):
                raise AccessError("Sem permissão para imprimir relatórios de contas.")
            corte = F._hoje(env)
            ids_parcelas, grupos = _parcelas(env, papel, ids)
            titulos, eventos = R.carregar(env, corte, parcelas=ids_parcelas)
            if {p["id"] for p in titulos if p["lado"] == papel} != ids_parcelas:
                raise AccessError("Há títulos selecionados indisponíveis para esta impressão.")
            corpo = _corpo(titulo, modo, corte, len(ids_parcelas), titulos, eventos, grupos, len(ids))
            lay = layout_efetivo(env)
    except SelecaoIncompativel as exc:
        return _erro_selecao(request, ctx, papel, exc.motivo, exc.documento, 422)
    except AccessError:
        return _erro_selecao(request, ctx, papel,
                             "Há linhas indisponíveis para esta impressão na empresa ativa.", "", 403)
    except HTTPException as exc:
        if exc.status_code != 422:
            raise
        return _erro_selecao(request, ctx, papel, str(exc.detail), "", 422)
    resp = L._pdf(lay, corpo, titulo)
    arquivo = resp.headers["Content-Disposition"]
    resp.headers["Content-Disposition"] = "inline" + arquivo.removeprefix("attachment")
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Content-Security-Policy"] = "frame-ancestors 'none'"
    resp.headers["Cache-Control"] = "private, no-store"
    return resp


def _erro_selecao(request, ctx, papel, motivo, documento, codigo):
    resp = render(request, "contas_impressao_incompatibilidade.html", ctx, lado=papel, motivo=motivo,
                  documento=documento)
    resp.status_code = codigo
    resp.headers["Cache-Control"] = "private, no-store"
    return resp
