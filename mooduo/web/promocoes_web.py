"""Retaguarda das campanhas do catálogo; não realiza vendas ou pagamentos."""
from __future__ import annotations

from datetime import timedelta
from urllib.parse import urlencode
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from ..addons.mooduo_catalogo import promocoes_relatorios as relat
from ..addons.mooduo_catalogo.promocoes_models import SITUACOES, conflitos_potenciais, dominio_situacao
from ..orm import Filter
from .records import CONFIG

router = APIRouter()
BASE = "/catalogo/promocoes"
MODELO = "catalogo.promocao"


def botoes(rec):
    saida = []
    if rec.estado == "rascunho":
        saida.append({"label": "Agendar", "method": "post", "primary": True, "url": f"{BASE}/{rec.id}/liberar"})
    elif rec.estado == "pausada":
        saida.append({"label": "Reativar", "method": "post", "primary": True, "url": f"{BASE}/{rec.id}/liberar"})
    elif rec.estado == "liberada":
        saida.append({"label": "Pausar", "method": "post", "url": f"{BASE}/{rec.id}/pausar"})
    if rec.estado in {"liberada", "pausada"}:
        saida.append({"label": "Encerrar", "method": "post", "url": f"{BASE}/{rec.id}/encerrar",
                      "confirm": "A promoção deixará de ser válida para novas vendas."})
    saida.append({"label": "Resultados", "method": "get", "url": relat.BASE + "?" + urlencode(
        {"dp": "1", "dp_metrica": "prom_usos", "dp_produto": str(rec.id), "view": "list"})})
    return saida


CONFIG[MODELO]["flow_buttons"] = botoes
CONFIG[MODELO]["painel_url"] = BASE + "/painel"


def _ctx(request):
    from .app import load_context
    ctx = load_context(request)
    if not ctx["user"]["is_admin"]:
        raise HTTPException(403)
    return ctx


@router.post(BASE + "/{rid:uuid}/{acao}")
def transicionar(request: Request, rid: UUID, acao: str):
    from .app import env_of, friendly_error, toast
    ctx = _ctx(request)
    destino = {"liberar": "liberada", "pausar": "pausada", "encerrar": "encerrada"}.get(acao)
    if not destino:
        raise HTTPException(404)
    try:
        with env_of(ctx) as env:
            # Serializa liberações via esta tela, para tornar o aviso visível
            # também se dois gestores agendarem simultaneamente.
            if destino == "liberada":
                env.conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",
                                 (f"catalogo.promocao.liberacao:{env.company_id}",))
            rec = env[MODELO].browse(rid)
            if not rec or rec.company_id != env.company_id:
                raise HTTPException(404)
            rec.transicionar(destino)
            conflitos = conflitos_potenciais(env, rec) if destino == "liberada" else []
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", friendly_error(exc))
    else:
        if conflitos:
            nomes = ", ".join(str(c[1])[:100] for c in conflitos[:3])
            mais = " e outras" if len(conflitos) > 3 else ""
            toast(request, "warning", "Situação atualizada. Possível sobreposição com "
                  f"{nomes}{mais}. Confira prioridades e acumulação; o preço mínimo e a margem continuam protegidos.")
        else:
            toast(request, "success", "Situação atualizada.")
    return RedirectResponse(f"{BASE}/{rid}", status_code=303)


CANAIS = (("", "Todos"), ("pdv", "PDV"), ("vendas", "Vendas"), ("ecommerce", "E-commerce"))


@router.get(BASE + "/painel", response_class=HTMLResponse)
def painel(request: Request, estado: str = "", canal: str = "", de: str = "", ate: str = ""):
    from .app import env_of, render
    ctx = _ctx(request)
    if estado not in dict(SITUACOES):
        estado = ""
    if canal not in dict(CANAIS):
        canal = ""
    with env_of(ctx) as env:
        m = env[MODELO]
        env.acesso.exigir(MODELO, "read")
        try:
            de, ate = relat.periodo(env, de, ate)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        base = relat.campanhas(env, de, ate, canal=canal)
        recorte = Filter.and_(base, dominio_situacao(estado)) if estado else base
        total = m.search_count(recorte)

        def link(s="", c="", view="list", *, metrica="prom_campanhas", periodo=None):
            a, b = periodo or (de, ate)
            alvo = BASE if metrica == "prom_campanhas" else relat.BASE
            return alvo + "?" + urlencode({"view": view, "dp": "1", "dp_de": a, "dp_ate": b,
                                          "dp_estado": s, "dp_responsavel": c, "dp_metrica": metrica})

        cards = [{"titulo": "Campanhas", "valor": total, "sub": "", "href": link(estado, canal), "tom": "destaque"}]
        itens = []
        for s, lbl in SITUACOES:
            if estado and estado != s:
                continue
            n = m.search_count(Filter.and_(recorte, dominio_situacao(s)))
            href = link(s, canal)
            itens.append({"rotulo": lbl, "valor": n, "numero": n, "pct": 100*n/total if total else 0, "href": href})
            if s in {"ativa", "agendada", "encerrada"} and (not estado or estado == s):
                cards.append({"titulo": lbl + "s", "valor": n, "sub": "", "href": href,
                              "tom": "bom" if s == "ativa" else "info"})
        canais = []
        for c, lbl in CANAIS[1:]:
            if canal and canal != c:
                continue
            n = m.search_count(Filter.and_(recorte, Filter.eq("canal_" + c, True)))
            canais.append({"rotulo": lbl, "valor": n, "numero": n, "pct": 100*n/total if total else 0,
                           "href": link(estado, c)})
        r = relat.resumo(env, de, ate, estado, canal)
        inicio_ant = de - timedelta(days=(ate - de).days + 1)
        fim_ant = de - timedelta(days=1)
        ant = relat.resumo(env, inicio_ant, fim_ant, estado, canal)
        alvo = link(estado, canal, metrica="prom_usos")
        cards.extend([
            {"titulo": "Pedidos com promoção", "valor": r["pedidos"], "href": alvo, "tom": "info",
             "sub": f'Período anterior: {ant["pedidos"]}'},
            {"titulo": "Unidades beneficiadas", "valor": relat.quantidade_ptbr(r["quantidade"]), "href": alvo, "tom": "info"},
            {"titulo": "Receita dos pedidos", "valor": r["receita"], "formato": "brl", "href": alvo, "tom": "bom"},
            {"titulo": "Descontos concedidos", "valor": r["desconto"], "formato": "brl", "href": alvo, "tom": "alerta"},
            {"titulo": "Margem com custo registrado", "valor": r["margem"] if r["margem"] is not None else "—",
             "formato": "brl" if r["margem"] is not None else "", "href": link(estado, canal, metrica="prom_custo"),
             "sub": f'{r["com_custo"]} de {r["pedidos"]} pedidos', "tom": "info"},
        ])
        from .renderer import brl
        receita = []
        vendas_canais = []
        for c, lbl in CANAIS[1:]:
            if canal and canal != c:
                continue
            valor = relat.resumo(env, de, ate, estado, c)["receita"]
            vendas_canais.append({"rotulo": lbl, "valor": brl(valor), "numero": valor,
                                  "pct": 100*valor/r["receita"] if r["receita"] else 0,
                                  "href": link(estado, c, metrica="prom_usos")})
        pico = max(r["receita"], ant["receita"])
        for rotulo, dados, href in (("Anterior", ant, link(estado, canal, metrica="prom_usos", periodo=(inicio_ant, fim_ant))),
                                      ("Atual", r, alvo)):
            receita.append({"rotulo": rotulo, "valor": brl(dados["receita"]), "numero": dados["receita"],
                            "pct": 100*dados["receita"]/pico if pico else 0, "href": href})
    return render(request, "painel_modulos.html", ctx, titulo="Promoções", painel_url=BASE + "/painel",
                  lista_url=link(estado, canal), kanban_url=link(estado, canal, "kanban"), kanban_no_celular=True,
                  filtros=[{"nome": "de", "rotulo": "Início", "valor": de.isoformat(), "tipo": "date"},
                           {"nome": "ate", "rotulo": "Fim", "valor": ate.isoformat(), "tipo": "date"},
                           {"nome": "estado", "rotulo": "Situação", "valor": estado,
                            "opcoes": [("", "Todas"), *SITUACOES]},
                           {"nome": "canal", "rotulo": "Canal", "valor": canal, "opcoes": CANAIS}],
                  cards=cards, graficos=[{"titulo": "Campanhas por situação", "tipo": "barra", "itens": itens},
                                         {"titulo": "Campanhas por canal", "tipo": "barra", "itens": canais},
                                         {"titulo": "Receita atual x anterior", "tipo": "barra", "itens": receita},
                                         {"titulo": "Receita por canal", "tipo": "barra", "itens": vendas_canais}],
                  atalhos=[])
