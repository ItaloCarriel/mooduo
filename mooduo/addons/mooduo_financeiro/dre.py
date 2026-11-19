"""DRE: Demonstração do Resultado do Exercício (Lei 6.404/76, art. 187), com comparação de períodos.

Estrutura (regime de competência, lançamentos confirmados):

    Receita operacional bruta
    (−) Deduções da receita                      devoluções, descontos e abatimentos, impostos sobre vendas
    = Receita operacional líquida                base da análise vertical (% da receita líquida)
    (−) Custo das mercadorias e dos serviços
    = Lucro bruto
    (−) Despesas operacionais                    administrativas, pessoal, tributárias e indedutíveis
    (+) Outras receitas operacionais
    = Resultado operacional antes do resultado financeiro
    (+) Receitas financeiras  (−) Despesas financeiras  = Resultado financeiro
    (+) Outras receitas não operacionais
    = Resultado antes do IRPJ e da CSLL
    (−) IRPJ e CSLL
    = Resultado do exercício

Cada conta entra no bloco do prefixo do plano (o mais específico vence). Conta de receita ou despesa fora de
qualquer bloco aparece em "Outras contas de resultado", para o resultado nunca ficar diferente do razão.
"""

from __future__ import annotations

import calendar
import datetime as dt
from decimal import Decimal

from .relatorios import ZERO, _caminho, _casa, _contas, _filtro_mov, _grupos, _pacote, _sinal
from .tabelas import grupo_interno

MESES = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"]
MAX_MESES = 24
NIVEL_GRUPO = 6          # primeiro nível de grupo mostrado: x.y.zz (os de cima repetem o nome do bloco)

# Primeiro prefixo que casa vence; IRPJ e CSLL saem das despesas tributárias para a linha própria.
REGRAS = (
    ("ir", ("5.1.03.001.006", "5.1.03.001.007")),
    ("bruta", ("3.1",)),
    ("deducao", ("3.2",)),
    ("custo", ("4",)),
    ("desp_op", ("5.1.01", "5.1.02", "5.1.03", "5.1.05")),
    ("outras", ("3.3",)),
    ("rec_fin", ("3.4",)),
    ("desp_fin", ("5.1.04",)),
    ("nao_op", ("3.5",)),
)
META = {
    "bruta": ("Receita operacional bruta", "credora"),
    "deducao": ("(−) Deduções da receita", "devedora"),
    "custo": ("(−) Custo das mercadorias e dos serviços", "devedora"),
    "desp_op": ("(−) Despesas operacionais", "devedora"),
    "outras": ("(+) Outras receitas operacionais", "credora"),
    "rec_fin": ("(+) Receitas financeiras", "credora"),
    "desp_fin": ("(−) Despesas financeiras", "devedora"),
    "nao_op": ("(+) Outras receitas não operacionais", "credora"),
    "extra": ("Outras contas de resultado", "credora"),
    "ir": ("(−) IRPJ e CSLL", "devedora"),
}
# Blocos que sempre aparecem; os demais só quando têm valor em alguma coluna.
SEMPRE = {"bruta", "deducao", "custo", "desp_op"}


# --------------------------------------------------------------------------- períodos
def fim_do_mes(ano: int, mes: int) -> dt.date:
    return dt.date(ano, mes, calendar.monthrange(ano, mes)[1])


def _meses_inteiros(de: dt.date, ate: dt.date) -> bool:
    return de.day == 1 and ate == fim_do_mes(ate.year, ate.month)


def periodo_anterior(de: dt.date, ate: dt.date) -> tuple[dt.date, dt.date]:
    """Período imediatamente antes, do mesmo tamanho (meses inteiros voltam o mesmo número de meses)."""
    ate1 = de - dt.timedelta(days=1)
    if _meses_inteiros(de, ate):
        n = (ate.year - de.year) * 12 + ate.month - de.month + 1
        ano, mes0 = divmod(de.year * 12 + de.month - 1 - n, 12)
        return dt.date(ano, mes0 + 1, 1), ate1
    dias = (ate - de).days + 1
    return ate1 - dt.timedelta(days=dias - 1), ate1


def mesmo_periodo_ano_anterior(de: dt.date, ate: dt.date) -> tuple[dt.date, dt.date]:
    def antes(d: dt.date) -> dt.date:
        try:
            return d.replace(year=d.year - 1)
        except ValueError:                       # 29/02
            return d.replace(year=d.year - 1, day=28)

    if ate == fim_do_mes(ate.year, ate.month):
        return antes(de), fim_do_mes(ate.year - 1, ate.month)
    return antes(de), antes(ate)


def rotulo(de: dt.date, ate: dt.date) -> str:
    if de.day == 1 and de.month == 1 and ate == dt.date(de.year, 12, 31):
        return str(de.year)
    if de.year == ate.year and de.month == ate.month and _meses_inteiros(de, ate):
        return f"{MESES[de.month - 1]}/{de.year}"
    if de.day == 1 and de.month in (1, 4, 7, 10) and ate == fim_do_mes(de.year, de.month + 2) and de.year == ate.year:
        return f"{(de.month - 1) // 3 + 1}º tri/{de.year}"
    return f"{de:%d/%m/%Y} a {ate:%d/%m/%Y}"


def _meses_do_periodo(de: dt.date, ate: dt.date) -> list[tuple[dt.date, dt.date]]:
    out, ano, mes = [], de.year, de.month
    while (ano, mes) <= (ate.year, ate.month):
        ini = max(de, dt.date(ano, mes, 1))
        fim = min(ate, fim_do_mes(ano, mes))
        out.append((ini, fim))
        ano, mes = (ano + 1, 1) if mes == 12 else (ano, mes + 1)
    return out


def colunas_do_periodo(de: dt.date, ate: dt.date, comparar: str = "") -> list[dict]:
    """Colunas da DRE: o período; com comparação, o período anterior ou o mesmo período do ano anterior;
    em "mensal", cada mês do período e o total."""
    if comparar == "mensal":
        meses = _meses_do_periodo(de, ate)[:MAX_MESES]
        cols = [{"de": a, "ate": b, "rotulo": f"{MESES[a.month - 1]}/{a.year}"} for a, b in meses]
        cols.append({"de": de, "ate": meses[-1][1], "rotulo": "Total", "total": True})
        return cols
    cols = [{"de": de, "ate": ate, "rotulo": rotulo(de, ate)}]
    if comparar == "anterior":
        a, b = periodo_anterior(de, ate)
        cols.append({"de": a, "ate": b, "rotulo": rotulo(a, b)})
    elif comparar == "ano":
        a, b = mesmo_periodo_ano_anterior(de, ate)
        cols.append({"de": a, "ate": b, "rotulo": rotulo(a, b)})
    return cols


# --------------------------------------------------------------------------- dados
def _movimento(env, de: dt.date, ate: dt.date, diarios, rascunho: bool) -> dict:
    cond, extra = _filtro_mov(diarios, rascunho)
    rows = env.conn.execute(
        f"""
        SELECT l.conta_id, COALESCE(SUM(l.debito), 0), COALESCE(SUM(l.credito), 0)
          FROM fin_movimento_linha l
          JOIN fin_movimento m ON m.id = l.movimento_id
         WHERE {cond}
           AND l.conta_id IS NOT NULL
           AND COALESCE(l.data, m.data) BETWEEN %s AND %s
         GROUP BY l.conta_id
        """,
        (*extra, de, ate),
    ).fetchall()
    return {r[0]: (Decimal(r[1]), Decimal(r[2])) for r in rows}


def bloco_da_conta(codigo: str, tipo: str | None) -> str | None:
    for bloco, prefixos in REGRAS:
        if any(_casa(p, codigo) for p in prefixos):
            return bloco
    if grupo_interno(tipo) in {"receita", "despesa"}:
        return "extra"
    return None


def _no() -> dict:
    return {"filhos": {}, "contas": []}


def _arvore(itens: list[dict], grupos: list[dict], n: int) -> dict:
    raiz = _no()
    for it in itens:
        no, ultimo = raiz, None
        for prefixo, nome in _caminho(it["codigo"], grupos):
            if len(prefixo) < NIVEL_GRUPO or nome == ultimo:       # nível de cima ou nome repetido
                continue
            ultimo = nome
            no = no["filhos"].setdefault((prefixo, nome), _no())
        no["contas"].append(it)
    _totais(raiz, n)
    return raiz


def _ids(no: dict) -> list:
    achados = [c["id"] for c in no["contas"]]
    for filho in no["filhos"].values():
        achados.extend(_ids(filho))
    return achados


def _totais(no: dict, n: int) -> list[Decimal]:
    tot = [ZERO] * n
    for conta in no["contas"]:
        tot = [a + b for a, b in zip(tot, conta["valores"])]
    for filho in no["filhos"].values():
        tot = [a + b for a, b in zip(tot, _totais(filho, n))]
    no["tot"] = tot
    return tot


# --------------------------------------------------------------------------- montagem
def montar(env, de: dt.date, ate: dt.date, comparar: str = "", detalhe: str = "grupos", av: bool | None = None,
           diarios=None, rascunho: bool = False) -> dict:
    if comparar not in ("", "anterior", "ano", "mensal"):
        comparar = ""
    if detalhe not in ("resumo", "grupos", "contas"):
        detalhe = "grupos"
    colunas = colunas_do_periodo(de, ate, comparar)
    mensal = comparar == "mensal"
    n = len(colunas)
    if av is None:
        av = comparar == ""                       # % da receita líquida: ligado só com uma coluna
    av = bool(av) and not mensal
    variacao = comparar in ("anterior", "ano")

    grupos, contas = _grupos(env), _contas(env)
    meses = colunas[:-1] if mensal else colunas
    movs = [_movimento(env, c["de"], c["ate"], diarios, rascunho) for c in meses]

    por_bloco: dict[str, list[dict]] = {b: [] for b in META}
    for conta in contas:
        bloco = bloco_da_conta(conta["codigo"], conta["tipo"])
        if not bloco:
            continue
        natureza = META[bloco][1]
        vals = [_sinal(*m.get(conta["id"], (ZERO, ZERO)), natureza) for m in movs]
        if mensal:
            vals.append(sum(vals, ZERO))
        if any(v != ZERO for v in vals):
            por_bloco[bloco].append({**conta, "valores": vals})
    tot = {b: [sum((c["valores"][k] for c in por_bloco[b]), ZERO) for k in range(n)] for b in META}

    def comb(*termos) -> list[Decimal]:
        return [sum((s * lista[k] for s, lista in termos), ZERO) for k in range(n)]

    sub = {}
    sub["liquida"] = comb((1, tot["bruta"]), (-1, tot["deducao"]))
    sub["bruto"] = comb((1, sub["liquida"]), (-1, tot["custo"]))
    sub["operacional"] = comb((1, sub["bruto"]), (-1, tot["desp_op"]), (1, tot["outras"]))
    sub["financeiro"] = comb((1, tot["rec_fin"]), (-1, tot["desp_fin"]))
    sub["lair"] = comb((1, sub["operacional"]), (1, sub["financeiro"]), (1, tot["nao_op"]), (1, tot["extra"]))
    sub["resultado"] = comb((1, sub["lair"]), (-1, tot["ir"]))
    liquida = sub["liquida"]

    def tem(valores) -> bool:
        return any(v != ZERO for v in valores)

    linhas: list[dict] = []

    def linha(classe, tipo, nivel, nome, valores, *, codigo="", id_=None, pai=None, conta_id=None, filhos=False,
              contas=None):
        row = {
            "classe": classe, "tipo": tipo, "nivel": nivel, "nome": nome, "codigo": codigo, "grupo": "",
            "valores": list(valores), "id": id_, "pai": pai, "conta_id": conta_id, "tem_filhos": filhos,
            "contas": contas or [],
        }
        if av:
            row["avs"] = [(v / liquida[k] * 100).quantize(Decimal("0.1")) if liquida[k] != ZERO else None
                          for k, v in enumerate(valores)]
        if variacao:
            a, b = valores[0], valores[1]
            row["var"] = a - b
            row["var_pct"] = ((a - b) / abs(b) * 100).quantize(Decimal("0.1")) if b != ZERO else None
        if nivel == 0:
            row["oculto"] = False
        elif detalhe == "resumo":
            row["oculto"] = True
        elif detalhe == "grupos":
            row["oculto"] = not (nivel == 1 and classe in ("grupo", "conta"))
        else:
            row["oculto"] = False
        linhas.append(row)

    def emitir(no: dict, nivel: int, pai: str, bloco: str) -> None:
        for (prefixo, nome), filho in sorted(no["filhos"].items(), key=lambda kv: kv[0][0]):
            gid = f"g:{bloco}:{prefixo}"
            linha("grupo", "grupo", nivel, nome, filho["tot"], codigo=prefixo, id_=gid, pai=pai,
                  filhos=bool(filho["filhos"] or filho["contas"]), contas=_ids(filho))
            emitir(filho, nivel + 1, gid, bloco)
        for conta in sorted(no["contas"], key=lambda c: (c["codigo"], c["nome"])):
            linha("conta", "conta", nivel, conta["nome"], conta["valores"], codigo=conta["codigo"],
                  id_=f"c:{conta['id']}", pai=pai, conta_id=conta["id"], contas=[conta["id"]])

    def bloco(bid: str) -> None:
        if bid not in SEMPRE and not tem(tot[bid]):
            return
        titulo = META[bid][0]
        itens = por_bloco[bid]
        raiz = _arvore(itens, grupos, n)
        linha("total", "bloco", 0, titulo, tot[bid], id_=f"b:{bid}", filhos=bool(itens), contas=[c["id"] for c in itens])
        emitir(raiz, 1, f"b:{bid}", bid)

    def subtotal(chave: str, titulo: str) -> None:
        linha("total", "subtotal", 0, titulo, sub[chave], id_=f"s:{chave}")

    bloco("bruta")
    bloco("deducao")
    subtotal("liquida", "Receita operacional líquida")
    bloco("custo")
    subtotal("bruto", "Lucro bruto")
    bloco("desp_op")
    bloco("outras")
    subtotal("operacional", "Resultado operacional antes do resultado financeiro")
    bloco("rec_fin")
    bloco("desp_fin")
    if tem(tot["rec_fin"]) or tem(tot["desp_fin"]):
        subtotal("financeiro", "Resultado financeiro")
    bloco("nao_op")
    bloco("extra")
    if any(tem(tot[b]) for b in ("rec_fin", "desp_fin", "nao_op", "extra", "ir")):
        subtotal("lair", "Resultado antes do IRPJ e da CSLL")
    bloco("ir")
    subtotal("resultado", "Resultado do exercício")

    rotulos = [c["rotulo"] for c in colunas]
    notas = ["Regime de competência, só lançamentos confirmados."]
    if rascunho:
        notas = ["Regime de competência, com lançamentos em rascunho."]
    if av:
        notas.append("% é sobre a receita operacional líquida.")
    doc = _pacote("DRE", "dre", de, ate, tuple(rotulos), linhas, nota=" ".join(notas))
    doc.update({
        "periodos": colunas, "variacao": variacao, "av": av, "detalhe": detalhe, "comparar": comparar,
        "mensal": mensal, "rascunho": rascunho, "diarios": list(diarios or []),
        "janelas": [(c["de"], c["ate"]) for c in colunas],
    })
    return doc
