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
import logging
import re
import uuid
from decimal import Decimal

from .models import cabe_no_prefixo
from .tabelas import grupo_interno

ZERO = Decimal("0.00")
CENT = Decimal("0.01")

log = logging.getLogger("mooduo.financeiro")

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
    "Reclassificação para fins de comparação (CPC 26 (R1), §41). Natureza: reclassificação de apresentação no Ativo "
    "não circulante, sem lançamento contábil. Os saldos do Imobilizado (grupo 1.2.01.003), da (−) Depreciação "
    "acumulada (contas 1.2.1.004) e do Intangível (grupos 1.2.01.005 e 1.2.01.006), antes apresentados dentro do Ativo "
    "realizável a longo prazo, passaram a ser apresentados em subgrupos próprios do Ativo não circulante. Valores "
    "reclassificados, na posição de {data_balanco}: Imobilizado R$ {imob}; (−) Depreciação acumulada R$ {dep}; "
    "Intangível, líquido da amortização, R$ {intang}. Motivo: a Lei 6.404/1976, art. 178, §1º, II, divide o Ativo não "
    "circulante em realizável a longo prazo, investimentos, imobilizado e intangível. A apresentação anterior era erro "
    "de classificação, e não mudança de política contábil. A nova apresentação vale para todos os períodos mostrados, "
    "inclusive os anteriores a {data_migracao}, data em que o sistema passou a usá-la. O total do Ativo não circulante, "
    "o total do Ativo e o resultado não foram alterados.")

# Classes reclassificadas pela Etapa 4 (parecer do Contador, seção 1): códigos de conta por prefixo.
RECLASSIFICADAS = {
    "imob": ("1.2.01.003",),
    "dep": ("1.2.1.004",),
    "intang": ("1.2.01.005", "1.2.01.006"),
}


def _moeda(valor: Decimal) -> str:
    """R$ no padrão brasileiro (1.234,56; negativo com sinal), como no Balanço."""
    texto = f"{abs(_q(valor)):,.2f}".replace(",", "_").replace(".", ",").replace("_", ".")
    return f"-{texto}" if valor < 0 else texto


def _valores_reclassificados(contas: list[dict]) -> dict[str, Decimal]:
    """Saldo de cada classe na data do Balanço, com o sinal do Balanço (natureza da conta)."""
    out = {k: ZERO for k in RECLASSIFICADAS}
    for c in contas:
        for chave, prefixos in RECLASSIFICADAS.items():
            if any(c["codigo"] == p or c["codigo"].startswith(p + ".") for p in prefixos):
                out[chave] += c["saldo"]
    return out


def nota_reclassificacao(env, ate: dt.date | None = None, contas: list[dict] | None = None) -> str | None:
    """Nota do Contador (C1, C27; CPC 26 §41 a, b e c) quando a migração 0006 reclassificou um banco que já existia.

    ``ate`` é a posição do Balanço e ``contas`` as contas com o saldo nessa data (de ``_base``): dão o valor de cada
    classe reclassificada. Sem elas, a nota sai com zero (uso fora do Balanço)."""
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
    valores = _valores_reclassificados(contas or [])
    return NOTA_RECLASSIFICACAO.format(
        data_balanco=f"{(ate or data):%d/%m/%Y}", data_migracao=f"{data:%d/%m/%Y}",
        imob=_moeda(valores["imob"]), dep=_moeda(abs(valores["dep"])), intang=_moeda(valores["intang"]))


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
    # Até existir o encerramento (E4): o resultado de exercícios anteriores e o do exercício corrente em duas linhas,
    # com o mesmo início de exercício do balancete (o exercício que contém a data do Balanço). O total do PL não muda.
    ini = inicio_exercicio(env, ate)
    antes = _saldos(env, ini, ini, diarios, rascunho)
    anteriores = corrente = ZERO
    for c in contas:
        if grupo_interno(c["tipo"]) not in {"receita", "despesa"}:
            continue
        fora = antes.get(c["id"], {"deb_ant": ZERO, "cred_ant": ZERO})
        anteriores += _sinal(fora["deb_ant"], fora["cred_ant"], "credora")
        corrente += _sinal(c["deb_ant"] + c["deb"] - fora["deb_ant"], c["cred_ant"] + c["cred"] - fora["cred_ant"],
                           "credora")
    totais["pl"] += anteriores + corrente
    linhas.append(_total(SINTETICA_RESULTADO, [anteriores], nivel=1))
    linhas.append(_total(RESULTADO_CORRENTE, [corrente], nivel=1))
    linhas.append(_total("Total do patrimônio líquido", [totais["pl"]]))
    linhas.append(_total("Total do passivo e do patrimônio líquido", [totais["passivo"] + totais["pl"]]))
    diferenca = totais["ativo"] - (totais["passivo"] + totais["pl"])
    nota = "Ativo confere com passivo e patrimônio líquido."
    if diferenca != ZERO:
        linhas.append(_total("Diferença de balanço", [diferenca]))
        nota = "A diferença é ativo menos passivo e patrimônio. Um lançamento que não fecha deixa saldo aqui."
    nota += (f" \"{SINTETICA_RESULTADO}\" é transitória e gerencial: receitas e despesas de antes de {ini:%d/%m/%Y} "
             f"enquanto o encerramento do exercício não é lançado. \"{RESULTADO_CORRENTE}\" vai de {ini:%d/%m/%Y} a "
             f"{ate:%d/%m/%Y}.")
    nota += _aviso_exercicio(env)
    doc = _pacote("Balanço patrimonial", "balanco", de, ate, ("Saldo",), linhas, nota=nota)
    doc["janelas"] = [(None, ate)]                        # saldo acumulado até a data
    doc["exercicio_inicio"] = ini
    doc["nota_reclassificacao"] = nota_reclassificacao(env, ate, contas)
    return doc


SINTETICA_RESULTADO = "Resultados de exercícios anteriores não encerrados"
RESULTADO_CORRENTE = "Resultado do exercício corrente"
# Não é "Ajustes de exercícios anteriores" (CPC 23: correção de erro de exercício encerrado, lançada no PL, C33).
NAO_CONFUNDIR = ("Não é \"Ajustes de exercícios anteriores\" (CPC 23, correção de erro de exercício já encerrado): "
                 "é o resultado de anos anteriores ainda não transferido ao patrimônio líquido por falta do encerramento.")
EXERCICIO_PADRAO = "01-01"
_MM_DD = re.compile(r"(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])")


def exercicio_info(env) -> tuple[str, str | None]:
    """``MM-DD`` do início do exercício social e o aviso quando caiu no padrão por falha (C21, C30).

    Lê ``financeiro.exercicio_inicio`` pela herança de ``get_value``: a empresa ativa, senão a matriz mais próxima
    que tiver o valor (``mooduo_settings.models.get_values_info``), senão o padrão 01-01. O exercício é da pessoa
    jurídica: o valor fica na matriz e as filiais herdam. Erro de leitura ou valor inválido vira 01-01 com aviso no
    log, e o aviso volta para a nota do relatório (parecer do Contador, seção 3, itens 3 e 4)."""
    if not env.company_id:
        return EXERCICIO_PADRAO, None
    try:
        from mooduo.addons.mooduo_settings.models import get_value

        valor = get_value(env, "financeiro.exercicio_inicio")
    except Exception as exc:  # noqa: BLE001 — sem o módulo de configurações ou erro de leitura: padrão com aviso
        log.warning("exercício social: falha ao ler financeiro.exercicio_inicio da empresa %s (%s); usando 01-01",
                    env.company_id, exc)
        return EXERCICIO_PADRAO, ("O início do exercício social não pôde ser lido e foi usado o padrão 01/01. "
                                  "Confira a configuração da matriz.")
    valor = str(valor or EXERCICIO_PADRAO)
    if not _MM_DD.fullmatch(valor):
        log.warning("exercício social: valor inválido %r em financeiro.exercicio_inicio da empresa %s; usando 01-01",
                    valor, env.company_id)
        return EXERCICIO_PADRAO, (f"O início do exercício social gravado ({valor}) é inválido e foi usado o padrão "
                                  "01/01. Confira a configuração da matriz.")
    return valor, None


def exercicio_inicio(env) -> str:
    """``MM-DD`` do início do exercício social (ver ``exercicio_info``). Padrão 01-01."""
    return exercicio_info(env)[0]


def _aviso_exercicio(env) -> str:
    aviso = exercicio_info(env)[1]
    return f" {aviso}" if aviso else ""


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


# Conta de apuração do resultado (C21): o grupo do PL é o de 2º nível no caminho dela (2 › 2.5 PATRIMÔNIO LÍQUIDO).
CONTA_APURACAO = "2.5.03.001.003"


def _inserir_sintetica_no_pl(linhas: list[dict], grupos: list[dict], valor: Decimal) -> None:
    """Põe a linha sintética logo depois do grupo do Patrimônio líquido, como filha dele, e soma o valor nos totais
    do grupo e dos grupos acima (o PL do balancete passa a mostrar o resultado ainda não encerrado, como o Balanço).
    Sem o grupo do PL no balancete, a linha fica no fim, no nível 0 (como antes)."""
    caminho = [p for p, _n in _caminho(CONTA_APURACAO, grupos)]
    nivel_pl = min(1, len(caminho) - 1)
    pl = caminho[nivel_pl] if caminho else None
    acima = set(caminho[: nivel_pl + 1])                                 # o grupo do PL e os grupos acima dele
    sint = {"nivel": 0, "classe": "sintetica", "codigo": "", "nome": SINTETICA_RESULTADO, "grupo": "",
            "valores": [valor, ZERO, ZERO, valor], "contas": []}
    sint["ind"] = _lados({"tipo": "equity"}, sint["valores"])            # natureza do PL (credora), não a do Passivo
    pos = None
    for i, ln in enumerate(linhas):
        if ln["classe"] == "grupo" and ln["codigo"] == pl:
            sint["nivel"] = ln["nivel"] + 1
            pos = i + 1
            while pos < len(linhas) and linhas[pos]["nivel"] > ln["nivel"]:
                pos += 1
            break
    if pos is None:
        linhas.append(sint)
        return
    for ln in linhas:
        if ln["classe"] == "grupo" and ln["codigo"] in acima:
            ln["valores"] = [ln["valores"][0] + valor, *ln["valores"][1:3], ln["valores"][3] + valor]
            ln["ind"] = _lados({"codigo": ln["codigo"]}, ln["valores"])
    linhas.insert(pos, sint)


def _totais_dos_saldos(linhas: list[dict]) -> list[dict]:
    """Σ dos saldos devedores e Σ dos credores, no Anterior e no Saldo (contas e linha sintética; sem grupos nem
    compensação). As duas linhas devem ser iguais: é o fechamento que o leitor vê (parecer, seção 2.4)."""
    deb_ant = cred_ant = deb_atu = cred_atu = ZERO
    for ln in linhas:
        if ln["classe"] not in ("conta", "sintetica") or ln.get("quadro") == "compensacao":
            continue
        ant, atual = ln["valores"][0] or ZERO, ln["valores"][3] or ZERO
        deb_ant, cred_ant = deb_ant + max(ant, ZERO), cred_ant + max(-ant, ZERO)
        deb_atu, cred_atu = deb_atu + max(atual, ZERO), cred_atu + max(-atual, ZERO)
    return [
        {**_total("Total dos saldos devedores", [deb_ant, None, None, deb_atu]), "ind": ["D", "D"]},
        {**_total("Total dos saldos credores", [cred_ant, None, None, cred_atu]), "ind": ["C", "C"]},
    ]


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
        _inserir_sintetica_no_pl(linhas, grupos, sintetica)
        nota += (f" A linha \"{SINTETICA_RESULTADO}\" fica no Patrimônio líquido e é transitória e gerencial: soma "
                 f"receitas e despesas de antes de {ini:%d/%m/%Y} enquanto o encerramento do exercício não é lançado. "
                 + NAO_CONFUNDIR)
    linhas.append(_total("Total do período", [None, deb, cred, None]))
    linhas.extend(_totais_dos_saldos(linhas))
    fecha = "Débitos e créditos do período conferem." if deb == cred else "Os débitos do período não fecham com os créditos."
    nota = fecha + " Saldos com D (devedor) ou C (credor) pelo lado real. Receitas e despesas começam no exercício " \
        f"iniciado em {ini:%d/%m/%Y}." + nota + " Os totais dos saldos devedores e credores do Anterior e do Saldo " \
        "devem ser iguais." + _aviso_exercicio(env)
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


def montar_razao(env, de: dt.date, ate: dt.date, conta_id: uuid.UUID | None = None, diarios=None,
                 rascunho: bool = False) -> dict:
    _grupos_lista, contas, _saldos_map = _base(env, de, ate, diarios, rascunho)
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
                        "(devedor) ou C (credor) pelo lado real do saldo. O saldo anterior é o saldo contábil de todos "
                        "os lançamentos até a véspera do período, inclusive nas contas de receita e despesa: elas só "
                        "zeram com o lançamento de encerramento do exercício.")


def _pacote(titulo, chave, de, ate, colunas, linhas, *, nota="", livros=None, conta=None) -> dict:
    return {
        "titulo": titulo, "chave": chave, "de": de, "ate": ate, "colunas": colunas,
        "linhas": linhas, "livros": livros or [], "nota": nota, "conta": conta,
    }


def nome_pdf(doc: dict) -> str:
    return f"{doc['titulo']} {doc['de']:%d-%m-%Y} a {doc['ate']:%d-%m-%Y}.pdf"
