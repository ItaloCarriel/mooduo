"""DRE, balanço, livro de caixa, balancete e livro razão.

A estrutura sai do plano: cada conta fica no grupo de prefixo mais longo
(o mesmo vínculo de ``fin.conta.grupo_id``). Só entra lançamento confirmado.

O sinal segue a natureza da conta. Ativo, custo e despesa são devedores
(débito menos crédito). Passivo, patrimônio e receita são credores
(crédito menos débito). Na DRE, dedução, custo e despesa aparecem como
redução da receita, pelo saldo devedor do período.
"""

from __future__ import annotations

import calendar
import datetime as dt
import re
import uuid
from decimal import Decimal

from .models import cabe_no_prefixo
from .tabelas import grupo_interno

ZERO = Decimal("0.00")
CENT = Decimal("0.01")

def periodo(de: dt.date | None, ate: dt.date | None, hoje: dt.date | None = None) -> tuple[dt.date, dt.date]:
    """Ano corrente até hoje, quando as datas não vêm preenchidas."""
    hoje = hoje or dt.date.today()
    ate = ate or hoje
    de = de or dt.date(ate.year, 1, 1)
    if de > ate:
        de, ate = ate, de
    return de, ate


PERIODOS = [
    ("ano_hoje", "Ano até hoje"),
    ("mes", "Mês atual"),
    ("mes_anterior", "Mês anterior"),
    ("trimestre", "Trimestre atual"),
    ("trimestre_anterior", "Trimestre anterior"),
    ("ano", "Ano atual"),
    ("ano_anterior", "Ano anterior"),
    ("personalizado", "Personalizado"),
]


def _fim_do_mes(ano: int, mes: int) -> dt.date:
    return dt.date(ano, mes, calendar.monthrange(ano, mes)[1])


def periodo_por_atalho(chave: str, hoje: dt.date | None = None) -> tuple[dt.date, dt.date] | None:
    """Datas de um atalho de período (Odoo: este mês, mês passado, trimestre, ano). None se for personalizado."""
    hoje = hoje or dt.date.today()
    if chave == "ano_hoje":
        return dt.date(hoje.year, 1, 1), hoje
    if chave == "mes":
        return dt.date(hoje.year, hoje.month, 1), _fim_do_mes(hoje.year, hoje.month)
    if chave == "mes_anterior":
        ano, mes = (hoje.year - 1, 12) if hoje.month == 1 else (hoje.year, hoje.month - 1)
        return dt.date(ano, mes, 1), _fim_do_mes(ano, mes)
    if chave in ("trimestre", "trimestre_anterior"):
        tri = (hoje.month - 1) // 3
        ano = hoje.year
        if chave == "trimestre_anterior":
            tri, ano = (3, ano - 1) if tri == 0 else (tri - 1, ano)
        return dt.date(ano, tri * 3 + 1, 1), _fim_do_mes(ano, tri * 3 + 3)
    if chave == "ano":
        return dt.date(hoje.year, 1, 1), dt.date(hoje.year, 12, 31)
    if chave == "ano_anterior":
        return dt.date(hoje.year - 1, 1, 1), dt.date(hoje.year - 1, 12, 31)
    return None


def _q(valor) -> Decimal:
    return Decimal(valor or 0).quantize(CENT)


def _natureza(tipo: str | None) -> str:
    return "devedora" if grupo_interno(tipo) in {"ativo", "despesa"} else "credora"


def _sinal(debito, credito, natureza: str) -> Decimal:
    debito, credito = _q(debito), _q(credito)
    return debito - credito if natureza == "devedora" else credito - debito


def _casa(prefixo: str, codigo: str, fim: str | None = None) -> bool:
    return bool(prefixo) and cabe_no_prefixo(prefixo, fim or prefixo, codigo)


def _grupos(env) -> list[dict]:
    out = []
    for r in env["fin.grupo_conta"].search(order="prefixo_inicial, nome"):
        row = r._records[0]
        if row.get("deleted_at"):
            continue
        ini = (row.get("prefixo_inicial") or "").strip()
        if not ini:
            continue
        fim = (row.get("prefixo_final") or "").strip() or ini
        out.append({"id": r.id, "prefixo": ini, "fim": fim, "nome": r.nome or "", "pai": r.grupo_pai_id})
    return out


def _contas(env) -> list[dict]:
    out = []
    for r in env["fin.conta"].search(order="codigo, nome"):
        row = r._records[0]
        if row.get("deleted_at"):
            continue
        out.append({
            "id": r.id, "codigo": (r.codigo or "").strip(), "nome": r.nome or "",
            "tipo": r.tipo or "", "grupo_id": r.grupo_id,
        })
    return out


def _filtro_mov(diarios=None, rascunho: bool = False) -> tuple[str, list]:
    """Condição SQL sobre o lançamento: só os confirmados (com rascunhos, se pedido) e, se houver, só dos diários."""
    estados = ["lancado", "rascunho"] if rascunho else ["lancado"]
    sql, params = "m.estado = ANY(%s)", [estados]
    if diarios:
        sql += " AND m.diario_id = ANY(%s)"
        params.append(list(diarios))
    return sql, params


def _saldos(env, de: dt.date, ate: dt.date, diarios=None, rascunho: bool = False) -> dict:
    """Débito e crédito anteriores ao período e os do próprio período, por conta."""
    cond, extra = _filtro_mov(diarios, rascunho)
    rows = env.conn.execute(
        f"""
        SELECT l.conta_id,
               COALESCE(SUM(l.debito)  FILTER (WHERE COALESCE(l.data, m.data) < %s), 0),
               COALESCE(SUM(l.credito) FILTER (WHERE COALESCE(l.data, m.data) < %s), 0),
               COALESCE(SUM(l.debito)  FILTER (WHERE COALESCE(l.data, m.data) >= %s), 0),
               COALESCE(SUM(l.credito) FILTER (WHERE COALESCE(l.data, m.data) >= %s), 0)
          FROM fin_movimento_linha l
          JOIN fin_movimento m ON m.id = l.movimento_id
         WHERE {cond}
           AND l.conta_id IS NOT NULL
           AND COALESCE(l.data, m.data) <= %s
         GROUP BY l.conta_id
        """,
        (de, de, de, de, *extra, ate),
    ).fetchall()
    return {r[0]: {"deb_ant": _q(r[1]), "cred_ant": _q(r[2]), "deb": _q(r[3]), "cred": _q(r[4])} for r in rows}


def _caminho(codigo: str, grupos: list[dict]) -> list[tuple[str, str]]:
    """Grupos que contêm o código, do prefixo mais curto ao mais longo."""
    casam = [g for g in grupos if _casa(g["prefixo"], codigo, g.get("fim"))]
    casam.sort(key=lambda g: (len(g["prefixo"]), g["prefixo"]))
    return [(g["prefixo"], g["nome"]) for g in casam]


def _grupo_imediato(codigo: str, grupos: list[dict]) -> str:
    caminho = _caminho(codigo, grupos)
    if not caminho:
        return ""
    prefixo, nome = caminho[-1]
    return f"{prefixo} {nome}".strip()


def _novo_no() -> dict:
    return {"filhos": {}, "contas": []}


def _montar_arvore(itens: list[dict], grupos: list[dict]) -> dict:
    raiz = _novo_no()
    for item in itens:
        no = raiz
        for chave in _caminho(item["codigo"], grupos):
            no = no["filhos"].setdefault(chave, _novo_no())
        no["contas"].append(item)
    return raiz


def _somar(no: dict, campos: tuple[str, ...]) -> dict:
    tot = {k: ZERO for k in campos}
    for conta in no["contas"]:
        for k in campos:
            tot[k] += conta[k]
    for filho in no["filhos"].values():
        sub = _somar(filho, campos)
        for k in campos:
            tot[k] += sub[k]
    no["tot"] = tot
    return tot


def _zerado(tot: dict) -> bool:
    return all(v == ZERO for v in tot.values())


def _tem_detalhe(no: dict, campos: tuple[str, ...]) -> bool:
    """Há conta com valor nesta folha. O total do grupo pode ser zero e as contas, não."""
    if any(not _zerado({k: conta[k] for k in campos}) for conta in no["contas"]):
        return True
    return any(_tem_detalhe(filho, campos) for filho in no["filhos"].values())


def _ids(no: dict, campos: tuple[str, ...]) -> list:
    """Contas com valor neste grupo (para abrir os itens de diário do valor clicado)."""
    achados = [c["id"] for c in no["contas"] if c.get("id") and not _zerado({k: c[k] for k in campos})]
    for filho in no["filhos"].values():
        achados.extend(_ids(filho, campos))
    return achados


def _emitir(no: dict, nivel: int, campos: tuple[str, ...], linhas: list[dict]) -> None:
    for conta in sorted(no["contas"], key=lambda c: (c["codigo"], c["nome"])):
        if _zerado({k: conta[k] for k in campos}):
            continue
        linhas.append({
            "nivel": nivel, "classe": "conta", "codigo": conta["codigo"], "nome": conta["nome"],
            "grupo": conta.get("grupo") or "", "valores": [conta[k] for k in campos],
            "conta_id": conta.get("id"), "contas": [conta["id"]] if conta.get("id") else [],
        })
    for chave, filho in sorted(no["filhos"].items(), key=lambda kv: kv[0][0]):
        if not _tem_detalhe(filho, campos):
            continue
        prefixo, nome = chave
        linhas.append({
            "nivel": nivel, "classe": "grupo", "codigo": prefixo, "nome": nome, "grupo": "",
            "valores": [filho["tot"][k] for k in campos], "contas": _ids(filho, campos),
        })
        _emitir(filho, nivel + 1, campos, linhas)


def _base(env, de, ate, diarios=None, rascunho: bool = False) -> tuple[list[dict], list[dict], dict]:
    grupos = _grupos(env)
    contas = _contas(env)
    saldos = _saldos(env, de, ate, diarios, rascunho)
    for conta in contas:
        s = saldos.get(conta["id"], {"deb_ant": ZERO, "cred_ant": ZERO, "deb": ZERO, "cred": ZERO})
        conta.update(s)
        natureza = _natureza(conta["tipo"])
        conta["natureza"] = natureza
        conta["anterior"] = _sinal(s["deb_ant"], s["cred_ant"], natureza)
        conta["saldo"] = _sinal(s["deb_ant"] + s["deb"], s["cred_ant"] + s["cred"], natureza)
        conta["periodo"] = _sinal(s["deb"], s["cred"], natureza)
        conta["grupo"] = _grupo_imediato(conta["codigo"], grupos)
    return grupos, contas, saldos


def _linhas_da_arvore(itens: list[dict], grupos: list[dict], campos: tuple[str, ...], nivel: int = 0) -> list[dict]:
    arvore = _montar_arvore(itens, grupos)
    _somar(arvore, campos)
    linhas: list[dict] = []
    _emitir(arvore, nivel, campos, linhas)
    return linhas


def _total(titulo: str, valores: list[Decimal], nivel: int = 0) -> dict:
    return {"nivel": nivel, "classe": "total", "codigo": "", "nome": titulo, "grupo": "", "valores": valores}


def montar_dre(env, de: dt.date, ate: dt.date, **filtros) -> dict:
    """DRE do período. Filtros: comparar, detalhe, av, diarios, rascunho (ver dre.montar)."""
    from . import dre

    return dre.montar(env, de, ate, **filtros)


def _secao_balanco(conta: dict) -> str | None:
    codigo = conta["codigo"]
    interno = grupo_interno(conta["tipo"])
    if interno == "fora":                   # compensação fica fora do Balanço (E1), antes de qualquer regra
        return None
    if codigo.startswith(("2.5", "2.7")) or interno == "patrimonio":
        return "pl"
    if interno == "ativo" or codigo.startswith("1"):
        return "ativo"
    if interno == "passivo" or codigo.startswith("2"):
        return "passivo"
    return None


NOTA_RECLASSIFICACAO = (
    "Reclassificação de apresentação: os grupos do Ativo não circulante foram separados em Realizável a longo prazo, "
    "Imobilizado, (−) Depreciação acumulada e Intangível a partir de {data}. Os saldos de períodos anteriores aparecem "
    "na nova apresentação. Nenhum valor, total ou resultado foi alterado (CPC 26, §41).")


def nota_reclassificacao(env) -> str | None:
    """Nota do Contador (C1, C27) quando a migração 0006 reclassificou um banco que já existia."""
    try:
        with env.conn.transaction():
            if env.conn.execute("SELECT to_regclass('fin_mig_0006_bkp')").fetchone()[0] is None:
                return None
            row = env.conn.execute(
                "SELECT valor_novo FROM fin_mig_0006_bkp WHERE tabela = 'nota' AND coluna = 'aplicada_em' LIMIT 1"
            ).fetchone()
    except Exception:  # noqa: BLE001 — sem a tabela de migração, sem nota
        return None
    if not row or not row[0]:
        return None
    data = dt.date.fromisoformat(row[0])
    return NOTA_RECLASSIFICACAO.format(data=f"{data:%d/%m/%Y}")


def montar_balanco(env, de: dt.date, ate: dt.date, diarios=None, rascunho: bool = False) -> dict:
    grupos, contas, _saldos_map = _base(env, de, ate, diarios, rascunho)
    linhas: list[dict] = []
    totais = {}
    for secao, titulo in (("ativo", "Ativo"), ("passivo", "Passivo"), ("pl", "Patrimônio líquido")):
        itens = []
        for conta in contas:
            if _secao_balanco(conta) != secao or conta["saldo"] == ZERO:
                continue
            item = dict(conta)
            item["valor"] = conta["saldo"]
            itens.append(item)
        total = sum((i["valor"] for i in itens), ZERO)
        totais[secao] = total
        linhas.append(_total(titulo, [total]))
        linhas.extend(_linhas_da_arvore(itens, grupos, ("valor",), nivel=1))
    resultado = sum(
        (_sinal(c["deb_ant"] + c["deb"], c["cred_ant"] + c["cred"], "credora")
         for c in contas if grupo_interno(c["tipo"]) in {"receita", "despesa"}),
        ZERO,
    )
    totais["pl"] += resultado
    linhas.append(_total("Resultado nas contas de receita, custo e despesa", [resultado], nivel=1))
    linhas.append(_total("Total do patrimônio líquido", [totais["pl"]]))
    linhas.append(_total("Total do passivo e do patrimônio líquido", [totais["passivo"] + totais["pl"]]))
    diferenca = totais["ativo"] - (totais["passivo"] + totais["pl"])
    nota = "Ativo confere com passivo e patrimônio líquido."
    if diferenca != ZERO:
        linhas.append(_total("Diferença de balanço", [diferenca]))
        nota = "A diferença é ativo menos passivo e patrimônio. Um lançamento que não fecha deixa saldo aqui."
    doc = _pacote("Balanço patrimonial", "balanco", de, ate, ("Saldo",), linhas, nota=nota)
    doc["janelas"] = [(None, ate)]                        # saldo acumulado até a data
    doc["nota_reclassificacao"] = nota_reclassificacao(env)
    return doc


SINTETICA_RESULTADO = "Resultados de exercícios anteriores não encerrados"


def exercicio_inicio(env) -> str:
    """``MM-DD`` do início do exercício social, lido da matriz da raiz (C21, C30). Padrão 01-01."""
    raiz = env.company_id
    try:
        from mooduo.addons.mooduo_core.models import ancestors
        from mooduo.addons.mooduo_settings.models import get_value

        cadeia = ancestors(env.conn, env.company_id) if env.company_id else []
        if cadeia:
            raiz = cadeia[-1][0]
        alvo = env if raiz == env.company_id else env.with_company(raiz)
        valor = str(get_value(alvo, "financeiro.exercicio_inicio") or "01-01")
    except Exception:  # noqa: BLE001 — sem o módulo de configurações (ou a raiz fora das empresas permitidas)
        valor = "01-01"
    return valor if re.fullmatch(r"(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])", valor) else "01-01"


def inicio_exercicio(env, dia: dt.date) -> dt.date:
    """Primeiro dia do exercício social que contém ``dia``."""
    mes, d = (int(x) for x in exercicio_inicio(env).split("-"))
    ini = dt.date(dia.year, mes, min(d, 28) if mes == 2 else d)
    return ini if ini <= dia else ini.replace(year=dia.year - 1)


def _lados(conta_ou_grupo: dict, valores: list) -> list[str]:
    """D/C do Anterior e do Atual pelo lado real do saldo (valores com sinal devedor); zero pela natureza."""
    natureza = _natureza(conta_ou_grupo["tipo"]) if conta_ou_grupo.get("tipo") else (
        "devedora" if (conta_ou_grupo.get("codigo") or "1")[:1] in ("1", "4", "5") else "credora")
    out = []
    for v in (valores[0], valores[3]):
        v = v or ZERO
        out.append("D" if v > 0 else "C" if v < 0 else ("D" if natureza == "devedora" else "C"))
    return out


def montar_balancete(env, de: dt.date, ate: dt.date, diarios=None, rascunho: bool = False) -> dict:
    """Balancete de verificação (Etapa 13a, O5): receita e despesa zeradas no início do exercício social, com o
    resultado dos exercícios anteriores ainda sem encerramento numa linha sintética; D/C pelo lado real do saldo
    (``ind``: Anterior e Atual); compensação em quadro próprio (Etapa 2). Os ``valores`` seguem com sinal
    devedor (positivo devedor, negativo credor): as conferências somam direto."""
    grupos, contas, _saldos_map = _base(env, de, ate, diarios, rascunho)
    ini = inicio_exercicio(env, de)
    antes = _saldos(env, ini, ini, diarios, rascunho) if ini > dt.date.min else {}
    campos = ("anterior", "deb", "cred", "saldo")
    itens, compensacao = [], []
    sintetica = ZERO
    for conta in contas:
        if conta["anterior"] == ZERO and conta["deb"] == ZERO and conta["cred"] == ZERO:
            continue
        item = dict(conta)
        deb_ant, cred_ant = conta["deb_ant"], conta["cred_ant"]
        if grupo_interno(conta["tipo"]) in {"receita", "despesa"}:
            # o que é de exercício anterior sai da conta e vai para a linha sintética (até existir o encerramento)
            fora = antes.get(conta["id"], {"deb_ant": ZERO, "cred_ant": ZERO})
            sintetica += _sinal(fora["deb_ant"], fora["cred_ant"], "devedora")
            deb_ant, cred_ant = deb_ant - fora["deb_ant"], cred_ant - fora["cred_ant"]
        # No balancete o saldo é devedor: positivo no débito, credor negativo. A coluna fecha.
        item["anterior"] = _sinal(deb_ant, cred_ant, "devedora")
        item["saldo"] = _sinal(deb_ant + conta["deb"], cred_ant + conta["cred"], "devedora")
        if item["anterior"] == ZERO and conta["deb"] == ZERO and conta["cred"] == ZERO:
            continue
        (compensacao if grupo_interno(conta["tipo"]) == "fora" else itens).append(item)
    linhas = _linhas_da_arvore(itens, grupos, campos)
    por_codigo = {c["codigo"]: c for c in itens + compensacao}
    for ln in linhas:
        ln["ind"] = _lados(por_codigo.get(ln["codigo"], {"codigo": ln["codigo"]}) if ln["classe"] == "conta"
                           else {"codigo": ln["codigo"]}, ln["valores"])
    deb = sum((c["deb"] for c in itens), ZERO)
    cred = sum((c["cred"] for c in itens), ZERO)
    nota = ""
    if sintetica != ZERO:
        sint = {"nivel": 0, "classe": "sintetica", "codigo": "", "nome": SINTETICA_RESULTADO, "grupo": "",
                "valores": [sintetica, ZERO, ZERO, sintetica], "contas": []}
        sint["ind"] = _lados({"codigo": "2"}, sint["valores"])
        linhas.append(sint)
        nota += (f" A linha \"{SINTETICA_RESULTADO}\" é transitória e gerencial: soma receitas e despesas de antes de "
                 f"{ini:%d/%m/%Y} enquanto o encerramento do exercício não é lançado.")
    linhas.append(_total("Total do período", [None, deb, cred, None]))
    fecha = "Débitos e créditos do período conferem." if deb == cred else "Os débitos do período não fecham com os créditos."
    nota = fecha + " Saldos com D (devedor) ou C (credor) pelo lado real. Receitas e despesas começam no exercício " \
        f"iniciado em {ini:%d/%m/%Y}." + nota
    if compensacao:
        # Quadro à parte (E1): as contas de compensação não entram no total do período.
        linhas.append({**_total("Contas de compensação", [None] * 4), "quadro": "compensacao"})
        for ln in _linhas_da_arvore(compensacao, grupos, campos, nivel=1):
            ln["ind"] = _lados(por_codigo.get(ln["codigo"], {"codigo": ln["codigo"]}) if ln["classe"] == "conta"
                               else {"codigo": "9"}, ln["valores"])
            linhas.append({**ln, "quadro": "compensacao"})
        cd = sum((c["deb"] for c in compensacao), ZERO)
        cc = sum((c["cred"] for c in compensacao), ZERO)
        linhas.append({**_total("Total das contas de compensação", [None, cd, cc, None]), "quadro": "compensacao"})
        nota += " As contas de compensação ficam em quadro próprio, fora do total do período."
    doc = _pacote("Balancete de verificação", "balancete", de, ate,
                  ("Anterior", "Débito", "Crédito", "Saldo"), linhas, nota=nota)
    doc["janelas"] = [(None, de - dt.timedelta(days=1)), (de, ate), (de, ate), (None, ate)]
    doc["exercicio_inicio"] = ini
    return doc


def _eh_caixa(conta: dict) -> bool:
    return conta["tipo"] == "asset_cash" or conta["codigo"].startswith("1.1.01")


def _lancamentos(env, de, ate, ids: list, diarios=None, rascunho: bool = False) -> list[dict]:
    if not ids:
        return []
    cond, extra = _filtro_mov(diarios, rascunho)
    rows = env.conn.execute(
        f"""
        SELECT l.conta_id, COALESCE(l.data, m.data), m.id, m.nome, COALESCE(l.nome, m.ref, ''),
               COALESCE(l.debito, 0), COALESCE(l.credito, 0)
          FROM fin_movimento_linha l
          JOIN fin_movimento m ON m.id = l.movimento_id
         WHERE {cond}
           AND l.conta_id = ANY(%s)
           AND COALESCE(l.data, m.data) >= %s
           AND COALESCE(l.data, m.data) <= %s
         ORDER BY COALESCE(l.data, m.data), m.nome, l.sequencia, l.id
        """,
        (*extra, ids, de, ate),
    ).fetchall()
    return [{
        "conta_id": r[0], "data": r[1], "movimento_id": r[2], "documento": r[3] or "",
        "historico": r[4] or "", "debito": _q(r[5]), "credito": _q(r[6]),
    } for r in rows]


def indicador_dc(saldo: Decimal, natureza: str) -> tuple[Decimal, str]:
    """Saldo positivo e o lado real dele (D ou C), como o IND_DC do I155. Saldo zero: o lado da natureza."""
    lado = "D" if natureza == "devedora" else "C"
    if saldo < ZERO:
        lado = "C" if lado == "D" else "D"
    return abs(saldo), lado


def _livros(contas: list[dict], linhas: list[dict]) -> list[dict]:
    """Razão e caixa. ``saldo``/``anterior``/``final`` seguem com sinal pela natureza (cálculo e testes);
    ``*_dc`` e ``*_ind`` são o que a tela e o PDF mostram: valor positivo e o lado real do saldo (Etapa 14, O4)."""
    por_conta: dict = {}
    for ln in linhas:
        por_conta.setdefault(ln["conta_id"], []).append(ln)
    livros = []
    for conta in contas:
        movimentos = por_conta.get(conta["id"], [])
        if conta["anterior"] == ZERO and not movimentos:
            continue
        saldo = conta["anterior"]
        natureza = conta["natureza"]
        saida = []
        for ln in movimentos:
            saldo += _sinal(ln["debito"], ln["credito"], natureza)
            valor, ind = indicador_dc(saldo, natureza)
            saida.append({**ln, "saldo": saldo, "saldo_dc": valor, "saldo_ind": ind})
        ant_dc, ant_ind = indicador_dc(conta["anterior"], natureza)
        fim_dc, fim_ind = indicador_dc(saldo, natureza)
        livros.append({
            "conta_id": conta["id"], "codigo": conta["codigo"], "nome": conta["nome"],
            "grupo": conta["grupo"], "anterior": conta["anterior"], "final": saldo, "linhas": saida,
            "natureza": natureza, "anterior_dc": ant_dc, "anterior_ind": ant_ind, "final_dc": fim_dc, "final_ind": fim_ind,
        })
    return livros


def montar_caixa(env, de: dt.date, ate: dt.date, diarios=None, rascunho: bool = False) -> dict:
    _grupos_lista, contas, _saldos_map = _base(env, de, ate, diarios, rascunho)
    caixas = [c for c in contas if _eh_caixa(c)]
    livros = _livros(caixas, _lancamentos(env, de, ate, [c["id"] for c in caixas], diarios, rascunho))
    return _pacote("Livro de caixa", "caixa", de, ate, (), [], livros=livros,
                   nota="Contas de banco e caixa, e as do grupo Disponibilidades (1.1.01). Saldo positivo, com D (devedor) "
                        "ou C (credor) pelo lado real do saldo.")


def _zerar_resultado_no_exercicio(env, contas, de, diarios=None, rascunho: bool = False) -> None:
    """Razão: o anterior das contas de receita e despesa começa no início do exercício (Etapa 13a, como o balancete)."""
    ini = inicio_exercicio(env, de)
    antes = _saldos(env, ini, ini, diarios, rascunho)
    for c in contas:
        fora = antes.get(c["id"])
        if fora and grupo_interno(c["tipo"]) in {"receita", "despesa"}:
            c["deb_ant"] -= fora["deb_ant"]
            c["cred_ant"] -= fora["cred_ant"]
            c["anterior"] = _sinal(c["deb_ant"], c["cred_ant"], c["natureza"])


def montar_razao(env, de: dt.date, ate: dt.date, conta_id: uuid.UUID | None = None, diarios=None,
                 rascunho: bool = False) -> dict:
    _grupos_lista, contas, _saldos_map = _base(env, de, ate, diarios, rascunho)
    _zerar_resultado_no_exercicio(env, contas, de, diarios, rascunho)
    if conta_id:
        contas = [c for c in contas if c["id"] == conta_id]
    else:
        contas = [c for c in contas if c["anterior"] != ZERO or c["deb"] != ZERO or c["cred"] != ZERO]
    livros = _livros(contas, _lancamentos(env, de, ate, [c["id"] for c in contas], diarios, rascunho))
    escolhida = None
    if conta_id:
        achou = env["fin.conta"].browse([conta_id])
        if achou:
            escolhida = {"id": achou.id, "nome": achou.display_name}
    return _pacote("Livro razão", "razao", de, ate, (), [], livros=livros, conta=escolhida,
                   nota="Cada conta abre com o grupo do plano a que o código está vinculado. O saldo é positivo, com D "
                        "(devedor) ou C (credor) pelo lado real do saldo.")


def _pacote(titulo, chave, de, ate, colunas, linhas, *, nota="", livros=None, conta=None) -> dict:
    return {
        "titulo": titulo, "chave": chave, "de": de, "ate": ate, "colunas": colunas,
        "linhas": linhas, "livros": livros or [], "nota": nota, "conta": conta,
    }


def nome_pdf(doc: dict) -> str:
    return f"{doc['titulo']} {doc['de']:%d-%m-%Y} a {doc['ate']:%d-%m-%Y}.pdf"
