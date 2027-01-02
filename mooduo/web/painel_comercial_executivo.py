"""Indicadores comerciais de compra/venda, sempre no recorte da Lista."""
from collections import Counter, defaultdict
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal

from .. import clock
from ..orm import AccessError, Filter
from ..orm.operacoes import modo_lab, leitura_economica_parcial_no_lab
from ..orm.politica_custo import VER_CUSTO, VER_MARGEM

_CONFIG = {
    "venda.pedido": ("venda.item", "vendedor_id", "Vendedores"),
    "compra.pedido": ("compra.item", "comprador_id", "Compradores"),
}
_ATIVOS = ("confirmado", "faturado")
_ZERO, _CEM, _CENT = Decimal(0), Decimal(100), Decimal("0.01")


def _lotes(modelo, recorte):
    anterior = None
    while True:
        filtro = Filter.and_(recorte, Filter.gt("id", anterior)) if anterior is not None else recorte
        lote = modelo._select(filtro, "id", 250, None)
        if not lote:
            return
        yield lote
        anterior = lote[-1]["id"]


def _d(valor):
    return Decimal(str(valor or 0))


def _q(valor):
    return _d(valor).quantize(_CENT, ROUND_HALF_UP)


def _moeda(v):
    return "R$ " + f"{_q(v):,.2f}".translate(str.maketrans({",": ".", ".": ","}))


def _numero(v):
    return f"{_q(v):.2f}".replace(".", ",")


def _autorizado(env, modelo):
    return modelo in env and env.acesso.pode(modelo, "read")


def _empresa(env, *fs):
    return Filter.and_(Filter.eq("company_id", env.company_id), *fs)


def _registros(env, nome, filtro, *, empresa=True):
    if not _autorizado(env, nome):
        return []
    try:
        return [r for lote in _lotes(env[nome], _empresa(env, filtro) if empresa else filtro) for r in lote]
    except AccessError:
        return []


def _filtrar_produtos(env, ids=(), categoria=None):
    if not ids or not _autorizado(env, "core.produto"):
        return {}
    f = []
    if ids:
        f.append(Filter.in_("id", list(ids)))
    if categoria:
        f.append(Filter.eq("categoria_id", categoria))
    return {r["id"]: r for r in _registros(env, "core.produto", Filter.and_(*f), empresa=False)}


def _ligados(env, modelo, campo, ids):
    """Leitura de filhos de pais já autorizados, preservando o RLS e empresa ativa."""
    if not ids:
        return []
    with env.acesso.interno():
        return [r for lote in _lotes(env[modelo], _empresa(env, Filter.in_(campo, list(ids))))
                for r in lote]


def _linhas(env, modelo, pedidos):
    return _ligados(env, _CONFIG[modelo][0], "pedido_id", [p["id"] for p in pedidos])


def _ids_com_itens(env, modelo, dominio, produto, categoria):
    if not _autorizado(env, "core.produto"):
        return []
    ids = []
    for lote in _lotes(env[modelo], dominio):
        lines = _linhas(env, modelo, lote)
        produtos = _filtrar_produtos(env, {i["produto_id"] for i in lines if i["produto_id"]}, categoria)
        ids.extend(i["pedido_id"] for i in lines if i["produto_id"] in produtos
                   and (not produto or i["produto_id"] == produto))
    return list(set(ids))


def _permite_cmv(env):
    return not modo_lab(env.conn) or all(leitura_economica_parcial_no_lab(env, c)
                                        for c in (VER_CUSTO, VER_MARGEM))


def exigir_painel_executivo(env):
    """Recusar o builder cruzado no lab, mesmo com os dois grupos econômicos.

    Ele usa linhas internas de outros módulos e valores ainda não revisados.
    O painel de compras isolado usa outra projeção e não passa por aqui.
    """
    if modo_lab(env.conn):
        raise AccessError("Painel comercial em revisão de permissões neste ambiente de teste.")


def dominio_comercial(env, modelo, dominio, f):
    """Mesmo filtro de empresa, fornecedor e itens no painel e na Lista."""
    exigir_painel_executivo(env)
    dominio = _empresa(env, dominio)
    if modelo == "compra.pedido" and f.fornecedor:
        dominio = Filter.and_(dominio, Filter.eq("parceiro_id", f.fornecedor))
    if f.metrica == "ativos":
        dominio = Filter.and_(dominio, Filter.in_("estado", list(_ATIVOS)))
    if f.produto or f.categoria:
        dados = _ids_com_itens(env, modelo, dominio, f.produto, f.categoria)
        dominio = Filter.and_(dominio, Filter.in_("id", dados))
    if f.metrica == "com_cmv":
        if not _permite_cmv(env):
            raise AccessError("Você não tem permissão para consultar o recorte de CMV e margem.")
        dados = _cmv(env, modelo, dominio, f)
        dominio = Filter.and_(dominio, Filter.in_("id", list(dados["pedidos"])))
    if f.metrica == "prazo_baixa":
        dados = _prazo(env, modelo, dominio, f)
        dominio = Filter.and_(dominio, Filter.in_("id", list(dados["pedidos"])))
    if f.metrica == "cobertura":
        dados = _cobertura(env, dominio, f) if modelo == "venda.pedido" else {"pedidos": []}
        dominio = Filter.and_(dominio, Filter.in_("id", list(dados["pedidos"])))
    if f.metrica == "recebimento_pendente":
        dados = _recebimento_pendente(env, dominio, f) if modelo == "compra.pedido" else {"pedidos": []}
        dominio = Filter.and_(dominio, Filter.in_("id", list(dados["pedidos"])))
    return dominio


def _pedido_novo():
    return {"dinheiro": _ZERO, "pedidos": 0, "por_dia": defaultdict(Decimal),
            "produto_valor": defaultdict(Decimal), "produto_qtd": defaultdict(Decimal),
            "produto_por_dia": defaultdict(lambda: defaultdict(lambda: [_ZERO, _ZERO])),
            "fornecedor_valor": defaultdict(Decimal), "categoria_valor": defaultdict(Decimal),
            "confirmado": _ZERO, "faturado": _ZERO,
            "estados": Counter(), "nomes": {}, "unidades": {}, "ids": []}


def _agregar(env, modelo, dominio, f):
    out = _pedido_novo()
    try:
        for lote in _lotes(env[modelo], dominio):
            ativos = {p["id"]: p for p in lote if p["estado"] in _ATIVOS}
            out["estados"].update(p["estado"] for p in lote)
            out["pedidos"] += len(lote)
            out["ids"].extend(ativos)
            linhas = _linhas(env, modelo, list(ativos.values()))
            ps = _filtrar_produtos(env, {i["produto_id"] for i in linhas if i["produto_id"]}, f.categoria)
            valores = defaultdict(Decimal)
            for i in linhas:
                p = ativos[i["pedido_id"]]
                sku = i["produto_id"]
                if ((f.produto and sku != f.produto) or (f.categoria and sku not in ps)):
                    continue
                qtd = _d(i["quantidade"])
                valor = qtd * _d(i["preco_unitario"])
                valor *= ((1 - _d(i["desconto"]) / _CEM) * (1 - _d(p["desconto_percentual"]) / _CEM))
                valores[p["id"]] += valor
                if sku not in ps:
                    continue
                out["nomes"][sku] = ps[sku]["nome"]
                out["unidades"][sku] = ps[sku].get("uom") or ""
                out["produto_valor"][sku] += valor
                out["produto_qtd"][sku] += qtd
                if p["data"]:
                    out["produto_por_dia"][sku][p["data"]][0] += valor
                    out["produto_por_dia"][sku][p["data"]][1] += qtd
                if cat := ps[sku].get("categoria_id"):
                    out["categoria_valor"][cat] += valor
            for p in ativos.values():
                valor = _q(valores[p["id"]])
                out["dinheiro"] += valor
                out[p["estado"]] += valor
                if p["data"]:
                    out["por_dia"][p["data"]] += valor
                if p["parceiro_id"]:
                    out["fornecedor_valor"][p["parceiro_id"]] += valor
    except AccessError:
        return None
    return out


def _cmv(env, modelo, dominio, f):
    """Subamostra de itens faturados com pares de CMV lançados; não usa compras como custo."""
    if not _permite_cmv(env):
        raise AccessError("Você não tem permissão para consultar CMV e margem.")
    lab = modo_lab(env.conn)
    vazio = {"pedidos": set(), "valor": _ZERO, "custo": _ZERO,
             "produtos": defaultdict(lambda: [_ZERO, _ZERO]), "nomes": {}, "categorias": defaultdict(Decimal)}
    if modelo != "venda.pedido" or not all(
        _autorizado(env, m) for m in ("venda.pedido", "fin.movimento", "fin.movimento_linha", "core.produto")
    ):
        return vazio
    for lote in _lotes(env[modelo], dominio):
        ids = [p["id"] for p in lote if p["estado"] in _ATIVOS]
        if not ids:
            continue
        docs = _registros(env, "fin.movimento", Filter.and_(
            Filter.in_("venda_id", ids), Filter.eq("estado", "lancado"), Filter.eq("tipo", "venda"),
            Filter.is_null("estorno_de"), Filter.eq("estornado", False)))
        por_doc = {r["id"]: r["venda_id"] for r in docs}
        if not por_doc:
            continue
        # Regras de acesso da linha financeira são verificadas sem modo interno.
        linhas = _registros(env, "fin.movimento_linha", Filter.and_(
            Filter.in_("movimento_id", list(por_doc)), Filter.in_("tipo_linha", ["produto", "custo"])))
        produtos = _filtrar_produtos(env, {r["produto_id"] for r in linhas if r["produto_id"]}, f.categoria)
        if lab:
            produtos = {k: row for k, row in produtos.items() if row.get("company_id") == env.company_id}
        por_par = {}
        receita = defaultdict(lambda: [_ZERO, _ZERO])
        custo = defaultdict(lambda: [_ZERO, _ZERO])
        for row in linhas:
            sku, mid = row["produto_id"], row["movimento_id"]
            if sku not in produtos or (f.produto and sku != f.produto):
                continue
            chave = mid, sku
            if row["tipo_linha"] == "produto":
                receita[chave][0] += _d(row["total"])
                receita[chave][1] += _d(row["quantidade"])
            elif row["sequencia"] >= 8000:
                por_par[(chave, row["sequencia"])] = row
        for (chave, seq), row in por_par.items():
            par = por_par.get((chave, seq + 1))
            if (seq % 2 == 0 and par and row["debito"] and row["debito"] == par["credito"]
                    and row["quantidade"] == par["quantidade"] and row["conta_id"] != par["conta_id"]):
                custo[chave][0] += _d(row["debito"])
                custo[chave][1] += _d(row["quantidade"])
        for (doc, sku), (valor, qtd) in receita.items():
            vcmv, qcmv = custo[(doc, sku)]
            if qtd <= 0 or qtd != qcmv or vcmv <= 0:
                continue
            vazio["pedidos"].add(por_doc[doc])
            vazio["valor"] += valor
            vazio["custo"] += vcmv
            vazio["produtos"][sku][0] += valor
            vazio["produtos"][sku][1] += vcmv
            vazio["nomes"][sku] = produtos[sku]["nome"]
            if cat := produtos[sku].get("categoria_id"):
                vazio["categorias"][cat] += valor - vcmv
    return vazio


def _recebimento_pendente(env, dominio, f):
    """Valor proporcional do que falta nos carrinhos com correspondência 1:1 comprovada."""
    out = {"valor": _ZERO, "pedidos": set(), "amostra": 0}
    if not _autorizado(env, "ped.carrinho"):
        return out
    for lote in _lotes(env["compra.pedido"], Filter.and_(dominio, Filter.in_("estado", _ATIVOS))):
        ids = [p["id"] for p in lote]
        carrinhos = _registros(env, "ped.carrinho", Filter.and_(Filter.in_("compra_id", ids),
                           Filter.eq("tipo", "recebimento"), Filter.ne("estado", "cancelado")))
        if not carrinhos:
            continue
        por_pedido = Counter(c["compra_id"] for c in carrinhos)
        carr = {c["compra_id"]: c["id"] for c in carrinhos if por_pedido[c["compra_id"]] == 1}
        linhas = _linhas(env, "compra.pedido", lote)
        produtos = _filtrar_produtos(env, {i["produto_id"] for i in linhas if i["produto_id"]}, f.categoria)
        recebidos = defaultdict(list)
        for x in _ligados(env, "ped.carrinho_item", "carrinho_id", carr.values()):
            recebidos[(x["carrinho_id"], x["produto_id"], x["sequencia"])].append(x)
        chaves = Counter((i["pedido_id"], i["produto_id"], i["sequencia"]) for i in linhas)
        subtotais = defaultdict(Decimal)
        descontos = {p["id"]: _d(p["desconto_percentual"]) for p in lote}
        rastreados = set()
        for i in linhas:
            pid, sku, seq = i["pedido_id"], i["produto_id"], i["sequencia"]
            if not sku or pid not in carr or (f.produto and sku != f.produto) or (f.categoria and sku not in produtos):
                continue
            equivalentes = recebidos[(carr[pid], sku, seq)]
            if len(equivalentes) != 1 or chaves[(pid, sku, seq)] != 1:
                continue
            x = equivalentes[0]
            if _d(x["quantidade"]) != _d(i["quantidade"]):
                continue
            rastreados.add(pid)
            if (qtd := _d(i["quantidade"]) - _d(x["quantidade_feita"])) <= 0:
                continue
            subtotais[pid] += (qtd * _d(i["preco_unitario"]) * (1 - _d(i["desconto"]) / _CEM)
                               * (1 - descontos[pid] / _CEM))
        out["amostra"] += len(rastreados)
        out["pedidos"].update(subtotais)
        out["valor"] += sum((_q(v) for v in subtotais.values()), _ZERO)
    return out


def _prazo(env, modelo, dominio, f):
    """Prazo realizado ponderado pelo valor aplicado, só baixas confirmadas e sem estorno."""
    from ..addons.mooduo_fatura.relatorios_contas import carregar

    out = {"pedidos": set(), "dias": _ZERO, "valor": _ZERO}
    if not all(_autorizado(env, m) for m in ("fin.parcela", "fin.parcela_baixa", "fin.movimento", "fin.movimento_linha")):
        return out
    v = modelo == "venda.pedido"
    campo = "venda_id" if v else "compra_id"
    ids = [r["id"] for lote in _lotes(env[modelo], Filter.and_(dominio, Filter.in_("estado", _ATIVOS))) for r in lote]
    if not ids:
        return out
    comp = _registros(env, "fin.movimento", Filter.and_(Filter.in_(campo, ids),
                      Filter.eq("tipo", "venda" if v else "compra"), Filter.eq("estado", "lancado")))
    docs = {r["id"]: r[campo] for r in comp}
    if not docs:
        return out
    corte = min(f.ate, clock.hoje(env)) if f.ate else clock.hoje(env)
    try:
        _, eventos = carregar(env, corte)
    except AccessError:
        return out
    for e in eventos:
        t = e["titulo"]
        if (t["movimento"] not in docs or t["incerto"] or e["tipo"] != "Baixa" or e["estornado"]
                or not e["tem_caixa"] or e["valor"] <= 0 or (f.de and e["data"] < f.de)
                or not t["data"] or t["data"] > e["data"]):
            continue
        out["pedidos"].add(docs[t["movimento"]])
        out["dias"] += (e["data"] - t["data"]).days * e["valor"]
        out["valor"] += e["valor"]
    return out


def _cobertura(env, dominio, f):
    """Saldo atual / média diária de saídas comprovadas do SKU das faturas no recorte."""
    out = {"pedidos": set(), "dias": None, "saldo": _ZERO, "saidas": _ZERO}
    if not (f.produto and f.de and all(_autorizado(env, m) for m in
                                      ("estoque.movimento", "fin.movimento", "core.produto"))):
        return out
    fim = min(f.ate, clock.hoje(env)) if f.ate else clock.hoje(env)
    if fim < f.de:
        return out
    ids = [r["id"] for lote in _lotes(env["venda.pedido"], Filter.and_(
           dominio, Filter.in_("estado", _ATIVOS))) for r in lote]
    if not ids:
        return out
    docs = _registros(env, "fin.movimento", Filter.and_(Filter.in_("venda_id", ids),
                      Filter.eq("estado", "lancado"), Filter.eq("tipo", "venda"), Filter.eq("estornado", False)))
    por_doc = {d["id"]: d["venda_id"] for d in docs if d["data"] and f.de <= d["data"] <= fim}
    if not por_doc:
        return out
    movs = _registros(env, "estoque.movimento", Filter.eq("produto_id", f.produto))
    revertidos = {m["estornado_de"] for m in movs if m["estornado_de"]}
    fuso = clock.fuso(env)
    for m in movs:
        quando = m["criado_em"]
        if (quando and f.de <= quando.astimezone(fuso).date() <= fim and m["id"] not in revertidos
                and m["origem"] in ("fatura_venda", "pos.venda", "ordem_servico", "devolucao_venda")
                and (m["origem"] != "fatura_venda" or m["origem_id"] not in por_doc)):
            return out  # O consumo do SKU não é totalmente rastreável na lista de vendas.
    saidas = [m for m in movs if m["origem"] == "fatura_venda" and m["origem_id"] in por_doc
              and m["id"] not in revertidos and _d(m["quantidade"]) < 0]
    if not saidas:
        return out
    out["pedidos"] = {por_doc[m["origem_id"]] for m in saidas}
    out["saidas"] = -sum((_d(m["quantidade"]) for m in saidas), _ZERO)
    out["saldo"] = sum((_d(m["quantidade"]) for m in movs), _ZERO)
    out["dias"] = max(_ZERO, out["saldo"]) * Decimal((fim - f.de).days + 1) / out["saidas"]
    return out


def _card(titulo, valor, sub, href=None, tom="info", formato=None):
    return {"titulo": titulo, "valor": valor, "sub": sub, "href": href, "tom": tom, "formato": formato}


def _serie(titulo, tipo, entradas, nota=""):
    """Entradas: (rótulo, número, valor formatado, href), preservando impressão de valores negativos."""
    entradas = list(entradas)
    base = max((abs(_d(n)) for _, n, _, _ in entradas), default=0)
    return {"titulo": titulo, "tipo": tipo, "nota": nota, "itens": [
        {"rotulo": r, "numero": n, "valor": v, "pct": abs(_d(n)) * 100 / base if base else 0, "href": h}
        for r, n, v, h in entradas
    ]}


def _top(dados):
    return sorted(dados, key=lambda k: (-dados[k], str(k)))[:8]


def dados(env, modelo, dominio, link, *, recorte, cruzar):
    exigir_painel_executivo(env)
    from ..addons.mooduo_fatura.models import ESTADOS_PEDIDO

    v = modelo == "venda.pedido"
    f = recorte
    a = _agregar(env, modelo, dominio, f)
    if a is None:
        return {"cards": [], "graficos": [], "notas": ["Sem acesso aos pedidos do recorte."]}
    ativos = sum(a["estados"][e] for e in _ATIVOS)
    lim = min(f.ate, clock.hoje(env)) if f.ate else None
    cards = [
        _card("Vendido no período" if v else "Compras no período", a["dinheiro"],
              "Pedidos confirmados e faturados, após descontos. Não é caixa nem receita contábil.",
              link(metrica="ativos"), formato="brl"),
        _card("Pedidos no recorte", a["pedidos"], "Inclui os estados selecionados.", link(), "info"),
    ]
    if v:
        cards.append(_card("Ticket médio", _q(a["dinheiro"] / ativos) if ativos else "—",
                           "Valor vendido dividido pela quantidade de pedidos confirmados e faturados.",
                           link(metrica="ativos"), formato="brl" if ativos else None))
        cards.append(_card("Atingimento da meta", _numero(a["dinheiro"] * 100 / f.meta) + "%" if f.meta else "—",
                           "Meta informada para esta consulta." if f.meta else
                           "Informe uma meta no filtro. Nenhuma meta foi presumida.", link(metrica="ativos")))
    else:
        cards.append(_card("Confirmados a faturar", a["confirmado"],
                           "Total confirmado e ainda não faturado. Não equivale a saldo pendente de entrega.",
                           link(estado="confirmado"), formato="brl"))
        cards.append(_card("Compras faturadas", a["faturado"], "Valor dos pedidos em situação Faturado.",
                           link(estado="faturado"), formato="brl"))
        pend = _recebimento_pendente(env, dominio, f)
        cards.append(_card("A receber de fornecedores", pend["valor"] if pend["amostra"] else "—",
                           ("Valor proporcional dos itens ainda não recebidos, só nos carrinhos rastreáveis."
                            if pend["amostra"] else "Nenhum carrinho de recebimento rastreável no recorte."),
                           link(metrica="recebimento_pendente") if pend["amostra"] else None,
                           formato="brl" if pend["amostra"] else None))
    estados = _serie("Pedidos por situação", "pizza",
                     ((rotulo, a["estados"][e], a["estados"][e], link(estado=e)) for e, rotulo in ESTADOS_PEDIDO))
    dias = sorted(a["por_dia"])[-30:]
    tendencia = _serie("Vendas por dia" if v else "Compras por dia", "linha",
                       ((d.strftime("%d/%m"), a["por_dia"][d], _moeda(a["por_dia"][d]),
                         link(dia=d, metrica="ativos")) for d in dias))
    notas = []
    if f.categoria or f.produto:
        notas.append("O painel soma só os itens da categoria ou do produto escolhido. A Lista mostra os pedidos que contêm esses itens e o valor integral de cada pedido.")
    if v:
        notas.append("Canal e conversão: o pedido de venda não tem vínculo padronizado com as oportunidades ou sessões da loja. O painel não mistura esses registros.")
    else:
        notas.append("OTIF: o recebimento guarda a quantidade acumulada e a previsão, mas não a data efetiva confiável de cada conclusão. Sem esse histórico, não é possível medir entrega completa no prazo.")
    if f.camada == "operacional":
        return {"cards": cards, "graficos": [estados, tendencia], "notas": notas}

    graficos = [tendencia]
    if v and f.meta and f.de and lim and lim >= f.de:
        n = (f.ate - f.de).days + 1
        acumulado = _ZERO
        dias_comparados = []
        inicio_grafico = max(f.de, lim - timedelta(days=29))
        acumulado = sum((v for d, v in a["por_dia"].items() if d < inicio_grafico), _ZERO)
        for i in range((lim - inicio_grafico).days + 1):
            d = inicio_grafico + timedelta(days=i)
            acumulado += a["por_dia"].get(d, _ZERO)
            alvo = f.meta * Decimal((d - f.de).days + 1) / n
            dias_comparados.append((d, acumulado, alvo))
        entrada = [(d.strftime("%d/%m"), realizado, f"{_moeda(realizado)} / meta {_moeda(alvo)}",
                    link(ate=d, metrica="ativos")) for d, realizado, alvo in dias_comparados]
        g = _serie("Receita acumulada vs. meta", "linha", entrada,
                   "Linha contínua: realizado. Linha tracejada: meta distribuída pelo período. Últimos 30 dias.")
        escala = max(max(abs(real), meta) for _, real, meta in dias_comparados)
        for i, (_, real, meta) in zip(g["itens"], dias_comparados, strict=True):
            i["pct"] = abs(real) * 100 / escala
            i["meta_pct"] = meta * 100 / escala
        g["linha_meta"] = True
        graficos.append(g)
    if v:
        graficos.append(_serie("Produtos por valor vendido", "barra",
                               ((a["nomes"][p], a["produto_valor"][p], _moeda(a["produto_valor"][p]),
                                 link(produto=p, metrica="ativos")) for p in _top(a["produto_valor"]))))
        un = sorted(set(a["unidades"].values()))
        for unidade in un[:8]:
            pesos = {p: q for p, q in a["produto_qtd"].items() if a["unidades"].get(p) == unidade}
            if not unidade:
                continue
            graficos.append(_serie(f"Volume vendido · {unidade}", "barra",
                                   ((a["nomes"][p], pesos[p], _numero(pesos[p]), link(produto=p, metrica="ativos"))
                                    for p in _top(pesos)), "Comparação somente entre itens da mesma unidade."))
    else:
        parceiros = _registros(env, "core.parceiro", Filter.in_("id", _top(a["fornecedor_valor"])), empresa=False)
        noms = {p["id"]: p["nome"] for p in parceiros}
        categorias = _registros(env, "catalogo.categoria", Filter.in_("id", _top(a["categoria_valor"])), empresa=False)
        cats = {p["id"]: p["nome"] for p in categorias}
        graficos.extend([
            _serie("Compras por fornecedor", "barra", ((noms[p], a["fornecedor_valor"][p],
                   _moeda(a["fornecedor_valor"][p]), link(fornecedor=p, metrica="ativos"))
                   for p in _top(a["fornecedor_valor"]) if p in noms)),
            _serie("Compras por categoria", "barra", ((cats[p], a["categoria_valor"][p],
                   _moeda(a["categoria_valor"][p]), link(categoria=p, metrica="ativos"))
                   for p in _top(a["categoria_valor"]) if p in cats)),
        ])
        sku_top = [f.produto] if f.produto and f.produto in a["nomes"] else _top(a["produto_valor"])[:3]
        if modo_lab(env.conn):
            if not leitura_economica_parcial_no_lab(env, VER_CUSTO):
                sku_top = []
            else:
                # Só publicar série unitária de produtos da origem ativa.
                permitidos = _filtrar_produtos(env, sku_top)
                sku_top = [p for p in sku_top if p in permitidos
                           and permitidos[p].get("company_id") == env.company_id]
        for produto in sku_top:
            graficos.append(_serie("Custo unitário · " + a["nomes"][produto], "linha",
                                   ((d.strftime("%d/%m"), x[0] / x[1], _moeda(x[0] / x[1]),
                                     link(dia=d, produto=produto, metrica="ativos"))
                                    for d, x in sorted(a["produto_por_dia"][produto].items())[-30:] if x[1] > 0),
                                   "Média ponderada de um único produto, após descontos."))
        if not sku_top:
            notas.append("Custo unitário indisponível neste recorte ou sem autorização." if modo_lab(env.conn)
                         else "A evolução de custo unitário requer compras de produtos cadastrados.")
    if f.camada == "gerencial":
        return {"cards": cards, "graficos": graficos, "notas": notas}

    # A visão integrada não propaga comprador/vendedor/fornecedor para o lado que não dispõe do mesmo recorte.
    outro = "compra.pedido" if v else "venda.pedido"
    if not (f.fornecedor or f.responsavel or f.estado) and _autorizado(env, outro):
        fd, vl = cruzar(outro)
        b = _agregar(env, outro, fd, f)
        if b is not None:
            fornecimento, demanda = ((b, a) if v else (a, b))
            graficos.append(_serie("Compras x vendas · valores de pedidos", "barra", (
                ("Compras", fornecimento["dinheiro"], _moeda(fornecimento["dinheiro"]),
                 (vl if v else link)(metrica="ativos")),
                ("Vendas", demanda["dinheiro"], _moeda(demanda["dinheiro"]),
                 (link if v else vl)(metrica="ativos")),
            ), "Comparação de valores negociados, não margem nem equivalência de unidades."))
    else:
        notas.append("Comparação integrada indisponível com filtro exclusivo de um módulo ou sem acesso ao outro.")
    venda_disponivel = v or (not (f.fornecedor or f.responsavel or f.estado) and _autorizado(env, "venda.pedido"))
    vd, vlink = (dominio, link) if v else (cruzar("venda.pedido") if venda_disponivel else (None, None))
    if venda_disponivel and _permite_cmv(env):
        cmv = _cmv(env, "venda.pedido", vd, f)
        if cmv["pedidos"]:
            rec, custo = cmv["valor"], cmv["custo"]
            margem = rec - custo
            cards.append(_card("Margem bruta · itens com CMV", _q(margem),
                               f"Receita dos itens {_moeda(rec)} − CMV {_moeda(custo)}. Só faturas lançadas vinculadas, sem devoluções.",
                               vlink(metrica="com_cmv"), "ok", "brl"))
            valores = {p: x[0] - x[1] for p, x in cmv["produtos"].items()}
            graficos.append(_serie("Margem por produto · itens com CMV", "barra",
                                   ((cmv["nomes"][p], valores[p], _moeda(valores[p]),
                                     vlink(produto=p, metrica="com_cmv")) for p in _top(valores))))
            if cmv["categorias"]:
                categorias = _registros(env, "catalogo.categoria", Filter.in_("id", _top(cmv["categorias"])), empresa=False)
                nomes = {c["id"]: c["nome"] for c in categorias}
                graficos.append(_serie("Margem por categoria · itens com CMV", "barra",
                                ((nomes[c], cmv["categorias"][c], _moeda(cmv["categorias"][c]),
                                  vlink(categoria=c, metrica="com_cmv")) for c in _top(cmv["categorias"]) if c in nomes)))
        else:
            notas.append("Margem bruta: nenhum item acessível com a receita e o CMV correspondente comprovados nos lançamentos.")
    elif venda_disponivel:
        notas.append("CMV e margem indisponíveis com suas permissões atuais.")
    if venda_disponivel:
        estoque = _cobertura(env, vd, f)
        if estoque["dias"] is not None:
            cards.append(_card("Cobertura de estoque", _numero(estoque["dias"]) + " dias",
                               f"Saldo atual {_numero(estoque['saldo'])}; saídas de faturas no recorte {_numero(estoque['saidas'])}. "
                               "O link exibe as vendas da média diária.", vlink(metrica="cobertura")))
        else:
            notas.append("Cobertura: requer produto, período finito e saídas integralmente rastreáveis na Lista de Vendas.")

    nativo = _prazo(env, modelo, dominio, f)
    tempos = {}
    if nativo["valor"]:
        tempos[modelo] = nativo["dias"] / nativo["valor"]
        cards.append(_card("Prazo médio realizado · " + ("receber" if v else "pagar"), _numero(tempos[modelo]) + " dias",
                           "Dias da emissão à baixa com caixa, ponderados pelo valor aplicado, sem estornos.",
                           link(metrica="prazo_baixa")))
    if not (f.fornecedor or f.responsavel or f.estado) and _autorizado(env, outro):
        fd, href = cruzar(outro)
        op = _prazo(env, outro, fd, f)
        if op["valor"]:
            tempos[outro] = op["dias"] / op["valor"]
            cards.append(_card("Prazo médio realizado · " + ("pagar" if v else "receber"), _numero(tempos[outro]) + " dias",
                               "Baixas com caixa ponderadas pelo valor, sem estornos.", href(metrica="prazo_baixa")))
    if len(tempos) == 2:
        pv, pc = tempos["venda.pedido"], tempos["compra.pedido"]
        _, clink = (dominio, link) if not v else cruzar("compra.pedido")
        graficos.append(_serie(f"Diferença de prazo: {_numero(pv - pc)} dias", "barra", (
            ("Recebimento", pv, _numero(pv) + " dias", vlink(metrica="prazo_baixa")),
            ("Pagamento", pc, _numero(pc) + " dias", clink(metrica="prazo_baixa")),
        ), "Diferença entre prazos efetivos de recebimento e pagamento, não é o ciclo completo de caixa."))
    if not tempos:
        notas.append("Prazo médio realizado: nenhum pagamento com caixa verificável nas baixas vinculadas aos pedidos.")
    return {"cards": cards, "graficos": graficos, "notas": notas}
