"""Marcação própria e consulta de ponto com escopo da empresa ativa."""
from __future__ import annotations

import uuid
from datetime import date, datetime, time, timedelta
from itertools import groupby
from html import escape
from urllib.parse import urlencode

from fastapi import APIRouter, Body, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse, Response

from mooduo import clock
from mooduo.addons.mooduo_ponto import servico as P

from . import busca_avancada as busca
from .app import eh_celular, env_of, load_context, render

router = APIRouter()
BASE = "/ponto/registros"
TAMANHO_PAGINA = 50
TIPOS = {"entrada": "Entrada", "saida": "Saída", "legado": "Não informado"}
ORIGENS = {"web": "Web", "mobile": "App"}
VISOES = ("lista", "kanban", "painel")
FILTROS_RAPIDOS = (("hoje", "periodo", "Hoje"), ("semana", "periodo", "Esta semana"),
                   ("entrada", "tipo", "Entradas"), ("saida", "tipo", "Saídas"))
AGRUPAMENTOS = {"funcionario": "Funcionário", "data": "Data", "tipo": "Tipo", "origem": "Origem"}
ORDENACAO_GRUPO = {"funcionario": "p.nome, m.parceiro_id", "data": "(m.momento AT TIME ZONE %s)::date DESC",
                    "tipo": "m.tipo", "origem": "m.origem"}
# Expressões fixas, nunca construídas a partir de identificadores do cliente.
DIMENSOES = {
    "filial": "v.filial", "centro_custo": "v.centro_custo", "departamento": "v.departamento",
    "gestor": "gu.nome", "escala": "j.nome",
}
ORDEM = {
    "nsr": "m.nsr", "funcionario": "p.nome", "momento": "m.momento",
    "tipo": "m.tipo", "origem": "m.origem",
}
COLUNAS = """m.nsr, p.nome, m.momento, m.tipo, m.origem,
             m.parceiro_id = a.parceiro_id, m.precisao_m"""
ORIGEM_SQL = """
  FROM ponto_marcacao m
  JOIN core_parceiro p ON p.id = m.parceiro_id
  JOIN core_user a ON a.id = %s AND a.ativo
  LEFT JOIN LATERAL (
      SELECT pv.* FROM ponto_vinculo pv
      WHERE pv.company_id = m.company_id AND pv.parceiro_id = m.parceiro_id
      ORDER BY pv.ativo DESC, pv.inicio DESC, pv.id LIMIT 1
  ) v ON TRUE
  LEFT JOIN ponto_jornada j ON j.id = v.jornada_id AND j.company_id = m.company_id
  LEFT JOIN core_user gu ON gu.id = v.gestor_id AND gu.ativo
 WHERE m.company_id = %s AND (
     a.is_admin OR m.parceiro_id = a.parceiro_id
     OR (v.ativo AND v.gestor_id = a.id AND v.inicio <= %s AND (v.fim IS NULL OR v.fim >= %s)
         AND m.momento >= (v.inicio::timestamp AT TIME ZONE %s))
 )
"""


def _contexto():
    # Respostas com dados pessoais nunca entram em caches compartilhados.
    return {"Cache-Control": "private, no-store"}


def _carimbo(momento, fuso):
    local = momento.astimezone(fuso)
    return local.isoformat(), local.strftime("%d/%m/%Y %H:%M:%S")


def _batida_json(nsr, momento, tipo, fuso):
    iso, exibicao = _carimbo(momento, fuso)
    return JSONResponse({"nsr": nsr, "momento": iso, "momento_exibicao": exibicao, "tipo": tipo}, headers=_contexto())


@router.get("/ponto")
def tela_ponto(request: Request):
    return render(request, "ponto.html", load_context(request))


@router.post("/ponto/marcar")
def marcar(request: Request, dados: dict = Body(...)):
    ctx = load_context(request)
    try:
        tipo = dados.get("tipo")
        if tipo not in P.TIPOS:
            raise P.PontoErro("Escolha Entrada ou Saída.")
        try:
            operacao_id = uuid.UUID(str(dados.get("operacao_id")))
        except (ValueError, TypeError):
            raise P.PontoErro("Identificador da marcação inválido. Volte e tente outra vez.") from None
        with env_of(ctx) as env:
            fuso = clock.fuso(env)
            res = P.registrar(
                env, foto_data_url=dados.get("foto"), latitude=dados.get("latitude"),
                longitude=dados.get("longitude"), precisao=dados.get("precisao"),
                origem="web", ip=request.client.host if request.client else None,
                tipo=tipo, operacao_id=operacao_id,
            )
    except P.PontoErro as erro:
        return JSONResponse({"erro": str(erro)}, status_code=400, headers=_contexto())
    return _batida_json(res["nsr"], res["momento"], res["tipo"], fuso)


@router.get("/ponto/confirmar/{operacao_id}")
def confirmar(request: Request, operacao_id: uuid.UUID):
    ctx = load_context(request)
    with env_of(ctx) as env:
        linha = env.conn.execute(
            """SELECT m.nsr, m.momento, m.tipo
                 FROM ponto_marcacao m JOIN core_user u ON u.parceiro_id = m.parceiro_id
                WHERE u.id = %s AND u.ativo AND m.company_id = %s AND m.operacao_id = %s""",
            (ctx["user"]["id"], ctx["company_id"], operacao_id),
        ).fetchone()
        fuso = clock.fuso(env)
    if linha is None:
        return JSONResponse({"erro": "Marcação não encontrada."}, status_code=404, headers=_contexto())
    return _batida_json(*linha, fuso)


@router.get("/ponto/foto/{nsr}")
def foto(request: Request, nsr: int):
    """Foto disponível somente para o titular; gestão não amplia esta permissão."""
    ctx = load_context(request)
    with env_of(ctx) as env:
        row = env.conn.execute(
            """SELECT m.foto, m.foto_mime FROM ponto_marcacao m
                 JOIN core_user u ON u.parceiro_id = m.parceiro_id AND u.id = %s AND u.ativo
                WHERE m.company_id = %s AND m.nsr = %s""",
            (ctx["user"]["id"], ctx["company_id"], nsr),
        ).fetchone()
    if row is None:
        return Response(status_code=404, headers=_contexto())
    return Response(content=bytes(row[0]), media_type=row[1], headers=_contexto())


def _parametros(request, hoje):
    qs = request.query_params
    visao = qs.get("visao")
    visao = visao if visao in VISOES else "lista"
    if visao == "lista" and eh_celular(request):
        visao = "kanban"
    filtros = {k: qs.get(k, "").strip()[:140] for k in ("q", "inicio", "fim", "tipo", "origem", *DIMENSOES)}
    selecionados = list(dict.fromkeys(k for k in qs.getlist("f") if k in {r[0] for r in FILTROS_RAPIDOS}))
    if selecionados:
        filtros["f"] = selecionados
    grupo = qs.get("g")
    if grupo in AGRUPAMENTOS:
        filtros["g"] = grupo
    periodo = next((k for k in reversed(selecionados) if k in ("hoje", "semana")), "")
    if periodo and not (filtros["inicio"] or filtros["fim"]):
        ini = hoje if periodo == "hoje" else hoje - timedelta(days=hoje.weekday())
        filtros["inicio"], filtros["fim"] = ini.isoformat(), (hoje if periodo == "hoje" else ini + timedelta(days=6)).isoformat()
    tipos = [k for k in selecionados if k in ("entrada", "saida")]
    if not filtros["tipo"] and len(tipos) == 1:
        filtros["tipo"] = tipos[0]
    if visao == "painel" and not (filtros["inicio"] or filtros["fim"]):
        filtros["inicio"] = filtros["fim"] = hoje.isoformat()
    for chave in ("inicio", "fim"):
        if filtros[chave]:
            try:
                dt = date.fromisoformat(filtros[chave])
                if not 1900 <= dt.year <= 2200:
                    raise ValueError
                filtros[chave] = dt.isoformat()
            except ValueError:
                raise HTTPException(400, "Informe datas válidas.") from None
    if filtros["inicio"] and filtros["fim"] and filtros["fim"] < filtros["inicio"]:
        raise HTTPException(400, "O fim do período deve ser igual ou posterior ao início.")
    if filtros["tipo"] not in ("", *TIPOS) or filtros["origem"] not in ("", *ORIGENS):
        raise HTTPException(400, "Tipo ou origem desconhecidos.")
    ordem = qs.get("ordem", "momento")
    filtros["ordem"] = ordem if ordem in ORDEM else "momento"
    filtros["direcao"] = "asc" if qs.get("direcao") == "asc" else "desc"
    try:
        pagina = min(1_000_000, max(1, int(qs.get("pagina", "1"))))
    except ValueError:
        pagina = 1
    return visao, filtros, pagina


def _url(filtros, caminho=BASE, **trocas):
    params = {**filtros, **trocas}
    query = urlencode({k: v for k, v in params.items() if v not in (None, "")}, doseq=True)
    return f"{caminho}?{query}" if query else caminho


def _escopo(ctx, hoje, fuso):
    return [ctx["user"]["id"], ctx["company_id"], hoje, hoje, str(fuso)]


def _estado_url(request, filtros):
    """Links preservam filtros explícitos; atalhos relativos não ficam congelados em datas."""
    return {k: v for k, v in filtros.items() if k not in ("tipo", "inicio", "fim") or request.query_params.get(k)}


def _facetas(estado, visao):
    rotulos = {"q": "Busca", "inicio": "De", "fim": "Até", "tipo": "Tipo", "origem": "Origem",
               "filial": "Filial", "centro_custo": "Centro de custo", "departamento": "Departamento",
               "gestor": "Gestor", "escala": "Escala de trabalho"}
    for chave, rotulo in rotulos.items():
        valor = estado.get(chave)
        if valor:
            escolha = TIPOS.get(valor, valor) if chave == "tipo" else ORIGENS.get(valor, valor) if chave == "origem" else valor
            if chave in ("inicio", "fim"):
                escolha = date.fromisoformat(valor).strftime("%d/%m/%Y")
            yield {"kind": "text" if chave == "q" else "filter", "label": f"{rotulo}: {escolha}",
                   "remove": _url(estado, visao=visao, **{chave: None})}
    selecionados = estado.get("f", [])
    for chave, _, rotulo in FILTROS_RAPIDOS:
        if chave in selecionados:
            yield {"kind": "filter", "label": rotulo,
                   "remove": _url(estado, visao=visao, f=[k for k in selecionados if k != chave])}
    if estado.get("g"):
        yield {"kind": "group", "label": AGRUPAMENTOS[estado["g"]], "remove": _url(estado, visao=visao, g=None)}


def _grupos(linhas, grupo, fuso, estado, visao):
    if not grupo and visao == "kanban":
        grupo = "tipo"
    if not grupo:
        return []
    def chave(r):
        return {"funcionario": r[-1], "data": r[2].astimezone(fuso).date(), "tipo": r[3], "origem": r[4]}[grupo]

    saida = []
    for codigo, itens in groupby(linhas, key=chave):
        itens = list(itens)
        primeiro = itens[0]
        rotulo = {"funcionario": primeiro[1], "data": primeiro[2].astimezone(fuso).strftime("%d/%m/%Y"),
                  "tipo": TIPOS.get(primeiro[3], "Não informado"), "origem": ORIGENS.get(primeiro[4], "Não informado")}
        saida.append({"codigo": codigo, "rotulo": rotulo[grupo], "itens": [_fmt(r[:7], estado, visao, fuso) for r in itens]})
    if visao == "kanban" and not estado.get("g"):
        dados = {g["codigo"]: g for g in saida}
        return [dados.get(k, {"rotulo": TIPOS[k], "itens": []}) for k in ("entrada", "saida")] + (
            [dados[None]] if None in dados else []
        )
    return saida


def _condicoes(filtros, fuso):
    clausulas, args = [], []
    if filtros["inicio"]:
        clausulas.append("m.momento >= %s")
        args.append(datetime.combine(date.fromisoformat(filtros["inicio"]), time.min, fuso))
    if filtros["fim"]:
        clausulas.append("m.momento < %s")
        args.append(datetime.combine(date.fromisoformat(filtros["fim"]) + timedelta(days=1), time.min, fuso))
    if filtros["q"]:
        clausulas.append("(strpos(lower(p.nome), lower(%s)) > 0 OR m.nsr::text = %s)")
        args.extend([filtros["q"], filtros["q"]])
    if filtros["tipo"] == "legado":
        clausulas.append("m.tipo IS NULL")
    elif filtros["tipo"]:
        clausulas.append("m.tipo = %s")
        args.append(filtros["tipo"])
    elif {"entrada", "saida"} <= set(filtros.get("f", [])):
        clausulas.append("m.tipo IN ('entrada', 'saida')")
    if filtros["origem"]:
        clausulas.append("m.origem = %s")
        args.append(filtros["origem"])
    for k, expressao in DIMENSOES.items():
        if filtros[k]:
            clausulas.append(f"{expressao} = %s")
            args.append(filtros[k])
    return "".join(f" AND {expr}" for expr in clausulas), args


def _fmt(item, filtros, visao, fuso):
    n, pessoa, momento, tipo, origem, titular, precisao = item
    iso, exibicao = _carimbo(momento, fuso)
    return {
        "nsr": n, "funcionario": pessoa, "momento": iso, "momento_exibicao": exibicao,
        "origem": origem, "tipo": tipo,
        "tipo_codigo": tipo or "legado", "pode_ver_foto": titular, "precisao_m": precisao,
        "url": _url(filtros, f"{BASE}/{n}", visao=visao),
        "foto_url": f"/ponto/foto/{n}" if titular else None,
    }


def _vinculos_escopo(conn, ctx, hoje):
    return conn.execute(
        """SELECT v.parceiro_id, v.filial, v.centro_custo, v.departamento, gu.nome, j.nome
             FROM ponto_vinculo v
             JOIN core_user a ON a.id = %s AND a.ativo
             JOIN core_parceiro p ON p.id = v.parceiro_id AND p.ativo
             JOIN ponto_jornada j ON j.id = v.jornada_id AND j.company_id = v.company_id
             LEFT JOIN core_user gu ON gu.id = v.gestor_id AND gu.ativo
            WHERE v.company_id = %s AND v.ativo AND v.inicio <= %s AND (v.fim IS NULL OR v.fim >= %s)
              AND (a.is_admin OR a.parceiro_id = v.parceiro_id OR a.id = v.gestor_id)""",
        (ctx["user"]["id"], ctx["company_id"], hoje, hoje),
    ).fetchall()


def _tempo_em_pares(eventos):
    """Soma somente intervalos completos e sequências sem ambiguidades de cada pessoa."""
    total = timedelta()
    for _, grupo in groupby(eventos, key=lambda linha: linha[0]):
        inicio = None
        for _, momento, tipo in grupo:
            if tipo == "entrada" and inicio is None:
                inicio = momento
            elif tipo == "saida" and inicio is not None and momento >= inicio:
                total += momento - inicio
                inicio = None
            else:
                return None
        if inicio is not None:
            return None
    return int(total.total_seconds()) // 60


def _horas_texto(minutos):
    horas, minutos = divmod(minutos, 60)
    return f"{horas} h {minutos:02d} min" if minutos else f"{horas} h"


def _indicadores(conn, consulta, args, filtros, vinculos):
    # Não estima faltas ou jornada a partir de pares incompletos, nem trata integração desligada como zero.
    calc = conn.execute(
        "SELECT count(*), count(*) FILTER (WHERE m.tipo = 'entrada'),"
        " count(*) FILTER (WHERE m.tipo = 'saida')" + consulta, args,
    ).fetchone()
    total, entradas, saidas = calc
    selecionados = [v for v in vinculos if all(
        not filtros[k] or filtros[k] == v[i] for i, k in enumerate(DIMENSOES, 1)
    )]
    indisponiveis = (
        "trabalhando", "intervalo", "atrasados", "ausentes", "taxa_presenca", "horas_trabalhadas",
        "horas_previstas", "horas_extras", "horas_nao_realizadas", "banco_horas", "absenteismo",
        "faltas", "atrasos", "completo", "incompleto", "sem_marcacao",
    )
    indicadores = {k: {"valor": None} for k in indisponiveis}
    indicadores.update({
        "ativos": {"valor": len(selecionados), "nota": "Vínculos ativos no recorte organizacional"},
        "total": {"valor": total, "url": _url(filtros, visao="lista")},
    })
    # Não pareia uma seleção com tipo/origem/busca parcial, nem materializa volumes ilimitados.
    if total and total <= 20000 and filtros["inicio"] and filtros["fim"] and not (
        filtros["tipo"] or filtros["origem"] or filtros["q"]
    ):
        eventos = conn.execute(
            "SELECT m.parceiro_id, m.momento, m.tipo" + consulta +
            " ORDER BY m.parceiro_id, m.momento, m.nsr", args,
        ).fetchall()
        minutos = _tempo_em_pares(eventos)
        if minutos is not None:
            indicadores["horas_trabalhadas"] = {
                "valor": _horas_texto(minutos), "nota": "Pares completos no período",
                "url": _url(filtros, visao="lista"),
            }
    graficos = {"marcacoes": [
        {"label": TIPOS[t], "valor": n, "maximo": max(total, 1),
         "url": _url(filtros, visao="lista", tipo=t)}
        for t, n in (("entrada", entradas), ("saida", saidas), ("legado", total - entradas - saidas))
        if (not filtros["tipo"] or t == filtros["tipo"])
    ]}
    return indicadores, graficos


@router.get(BASE)
def registros_ponto(request: Request):
    ctx = load_context(request)
    with env_of(ctx) as env:
        fuso = clock.fuso(env)
        hoje = clock.now().astimezone(fuso).date()
        visao, filtros, pagina = _parametros(request, hoje)
        estado = _estado_url(request, filtros)
        favoritos = []
        if visao != "painel":
            chave = busca.chave_favorito_ponto(env.company_id)
            if not request.query_params:
                favorito = busca.favorito_padrao(env, ctx["user"]["id"], chave)
                if favorito:
                    return RedirectResponse(f"{BASE}?visao={visao}&{favorito}", status_code=303, headers=_contexto())
            favoritos = [{**fav, "consulta": f"visao={visao}&{fav['consulta']}"}
                         for fav in busca.listar_favoritos(env, ctx["user"]["id"], chave)]
        condicoes, params = _condicoes(filtros, fuso)
        consulta = ORIGEM_SQL + condicoes
        args = [*_escopo(ctx, hoje, fuso), *params]
        vinculos = _vinculos_escopo(env.conn, ctx, hoje)
        opcoes = {
            k: [{"valor": v, "rotulo": v} for v in sorted({item[i] for item in vinculos if item[i]})]
            for i, k in enumerate(DIMENSOES, 1)
        }
        opcoes.update({
            "tipo": [{"valor": k, "rotulo": v} for k, v in TIPOS.items()],
            "origem": [{"valor": k, "rotulo": v} for k, v in ORIGENS.items()],
        })
        indicadores, graficos = {}, {}
        linhas = []
        total = 0
        if visao == "painel":
            indicadores, graficos = _indicadores(env.conn, consulta, args, filtros, vinculos)
        else:
            total = env.conn.execute("SELECT count(*)" + consulta, args).fetchone()[0]
            pagina = min(pagina, max(1, (total + TAMANHO_PAGINA - 1) // TAMANHO_PAGINA))
            ord_sql = ORDEM[filtros["ordem"]]
            direcao = filtros["direcao"]
            grupo = filtros.get("g") or ("tipo" if visao == "kanban" else "")
            prefixo = f"{ORDENACAO_GRUPO[grupo]} NULLS LAST, " if grupo else ""
            args_grupo = (str(fuso),) if grupo == "data" else ()
            linhas = env.conn.execute(
                "SELECT " + COLUNAS + ", m.parceiro_id" + consulta + f" ORDER BY {prefixo}{ord_sql} {direcao} NULLS LAST, m.nsr DESC"
                " LIMIT %s OFFSET %s",
                (*args, *args_grupo, TAMANHO_PAGINA, (pagina - 1) * TAMANHO_PAGINA),
            ).fetchall()
    offset = (pagina - 1) * TAMANHO_PAGINA
    links = {v: _url(estado, visao=v) for v in VISOES}
    links["limpar"] = _url({}, visao=visao)
    sorts = {k: _url(estado, visao=visao, ordem=k, direcao=(
        "desc" if filtros["ordem"] == k and filtros["direcao"] == "asc" else "asc"))
        for k in ORDEM}
    resposta = render(
        request, "ponto_registros.html", ctx, visao=visao,
        registros=[_fmt(l[:7], estado, visao, fuso) for l in linhas], filtros=filtros, opcoes=opcoes,
        grupos=_grupos(linhas, filtros.get("g"), fuso, estado, visao),
        favoritos=favoritos, busca_modelo=busca.PONTO_REGISTROS if visao != "painel" else "",
        busca_facetas=list(_facetas(estado, visao)), busca_rapidos=FILTROS_RAPIDOS,
        busca_grupos=list(AGRUPAMENTOS.items()),
        busca_hidden={k: v for k, v in {"visao": visao, **estado}.items() if k != "q"},
        estado=estado,
        paginacao={"rotulo": f"{offset + 1}–{offset + len(linhas)} / {total}" if total else "0 / 0",
                   "anterior": _url(estado, visao=visao, pagina=pagina - 1) if pagina > 1 else None,
                   "proxima": _url(estado, visao=visao, pagina=pagina + 1) if offset + len(linhas) < total else None},
        links=links, sorts=sorts, indicadores=indicadores, graficos=graficos, integracao_ativa=False,
    )
    resposta.headers.update(_contexto())
    return resposta


@router.get(BASE + "/{nsr}")
def registro_ponto(request: Request, nsr: int):
    ctx = load_context(request)
    with env_of(ctx) as env:
        fuso = clock.fuso(env)
        hoje = clock.now().astimezone(fuso).date()
        visao, filtros, _ = _parametros(request, hoje)
        condicoes, params = _condicoes(filtros, fuso)
        args = [*_escopo(ctx, hoje, fuso), *params]
        consulta = ORIGEM_SQL + condicoes
        ordem = f'{ORDEM[filtros["ordem"]]} {filtros["direcao"]} NULLS LAST, m.nsr DESC'
        linha = env.conn.execute(
            f"""WITH visiveis AS (
                SELECT {COLUNAS},
                    lag(m.nsr) OVER (ORDER BY {ordem}) AS anterior,
                    lead(m.nsr) OVER (ORDER BY {ordem}) AS proximo,
                    row_number() OVER (ORDER BY {ordem}) AS posicao, count(*) OVER () AS total
                {consulta}
            ) SELECT * FROM visiveis WHERE nsr = %s""", (*args, nsr),
        ).fetchone()
    if linha is None:
        raise HTTPException(404, "Registro de ponto não encontrado.")
    anterior, proxima, posicao, total = linha[-4:]
    registro = {**_fmt(linha[:-4], filtros, visao, fuso), "empresa": ctx["active_company"]}
    resposta = render(
        request, "ponto_registro_form.html", ctx, registro=registro, posicao=posicao, total=total,
        anterior_url=_url(filtros, f"{BASE}/{anterior}", visao=visao) if anterior else None,
        proxima_url=_url(filtros, f"{BASE}/{proxima}", visao=visao) if proxima else None,
        voltar_url=_url(filtros, visao=visao),
    )
    resposta.headers.update(_contexto())
    return resposta


@router.get("/ponto/relatorios/registros-por-origem")
def relatorio_origem(request: Request):
    """PDF de conferência dos registros selecionados, sem ampliar o escopo da consulta."""
    ctx = load_context(request)
    try:
        nsrs = sorted({int(n) for n in request.query_params.getlist("nsr")})
        if not nsrs or len(nsrs) > 100 or not all(0 < n < 2**63 for n in nsrs):
            raise ValueError
    except ValueError:
        raise HTTPException(400, "Selecione de 1 a 100 registros de ponto válidos.") from None
    with env_of(ctx) as env:
        fuso = clock.fuso(env)
        hoje = clock.now().astimezone(fuso).date()
        linhas = env.conn.execute(
            "SELECT " + COLUNAS + ORIGEM_SQL + " AND m.nsr = ANY(%s) ORDER BY m.origem, m.nsr",
            (*_escopo(ctx, hoje, fuso), nsrs),
        ).fetchall()
    if len(linhas) != len(nsrs):
        raise HTTPException(404, "Um ou mais registros não estão disponíveis.")
    contagem = {origem: sum(l[4] == k for l in linhas) for k, origem in ORIGENS.items()}
    trs = []
    for l in linhas:
        reg = _fmt(l, {}, "lista", fuso)
        trs.append("<tr>" + "".join(
            f"<td>{escape(str(v))}</td>" for v in (ORIGENS[reg["origem"]], reg["nsr"], reg["funcionario"],
                                                    reg["momento_exibicao"], TIPOS[reg["tipo"] or "legado"])
        ) + "</tr>")
    documento = (
        '<html lang="pt-BR"><meta charset="utf-8"><style>@page{size:A4;margin:16mm}'
        'body{font:11pt sans-serif}table{border-collapse:collapse;width:100%}th,td'
        '{text-align:left;border-bottom:1px solid #ddd;padding:5px}thead{display:table-header-group}'
        'tr{break-inside:avoid}</style><body><h1>Registros de ponto por origem</h1>'
        f'<p>{escape(ctx["active_company"])} · {len(nsrs)} registros selecionados</p>'
        f'<p>Web: {contagem["Web"]} · App: {contagem["App"]}</p><table><thead><tr>'
        '<th>Origem</th><th>NSR</th><th>Funcionário</th><th>Data e hora</th><th>Tipo</th></tr>'
        f'</thead><tbody>{"".join(trs)}</tbody></table></body></html>'
    )
    from weasyprint import HTML

    return Response(HTML(string=documento).write_pdf(), media_type="application/pdf", headers={
        **_contexto(), "Content-Disposition": 'inline; filename="Registros_de_ponto_por_origem.pdf"',
    })
