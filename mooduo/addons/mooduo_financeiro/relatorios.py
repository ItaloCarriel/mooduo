"""DRE, balanço, livro de caixa, balancete e livro razão.

A estrutura sai do plano: cada conta fica no grupo de prefixo mais longo
(o mesmo vínculo de ``fin.conta.grupo_id``). Só entra lançamento confirmado.

O sinal segue a natureza da conta. Ativo, custo e despesa são devedores
(débito menos crédito). Passivo, patrimônio e receita são credores
(crédito menos débito). Na DRE, dedução, custo e despesa aparecem como
redução da receita, pelo saldo devedor do período.
"""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal

from .models import cabe_no_prefixo
from .tabelas import grupo_interno

ZERO = Decimal("0.00")
CENT = Decimal("0.01")

# Blocos da DRE na ordem da demonstração. O prefixo é o do grupo no plano.
# natureza "credora": o valor do bloco é crédito − débito (receita).
# natureza "devedora": débito − crédito, e entra subtraindo na fórmula.
_DRE = [
    {"id": "bruta", "titulo": "Receita operacional bruta", "prefixos": ("3.1",), "natureza": "credora"},
    {"id": "deducao", "titulo": "(−) Deduções da receita", "prefixos": ("3.2",), "natureza": "devedora"},
    {"id": "liquida", "titulo": "Receita operacional líquida", "formula": ("bruta", "-", "deducao")},
    {"id": "custo", "titulo": "(−) Custo das mercadorias e dos serviços", "prefixos": ("4",), "natureza": "devedora"},
    {"id": "bruto", "titulo": "Lucro bruto", "formula": ("liquida", "-", "custo")},
    {"id": "desp_op", "titulo": "(−) Despesas operacionais",
     "prefixos": ("5.1.01", "5.1.02", "5.1.03", "5.1.05"), "natureza": "devedora"},
    {"id": "outras", "titulo": "Outras receitas operacionais", "prefixos": ("3.3",), "natureza": "credora"},
    {"id": "operacional", "titulo": "Resultado operacional", "formula": ("bruto", "-", "desp_op", "+", "outras")},
    {"id": "rec_fin", "titulo": "Receitas financeiras", "prefixos": ("3.4",), "natureza": "credora"},
    {"id": "desp_fin", "titulo": "(−) Despesas financeiras", "prefixos": ("5.1.04",), "natureza": "devedora"},
    {"id": "nao_op", "titulo": "Receitas não operacionais", "prefixos": ("3.5",), "natureza": "credora"},
]
def periodo(de: dt.date | None, ate: dt.date | None, hoje: dt.date | None = None) -> tuple[dt.date, dt.date]:
    """Ano corrente até hoje, quando as datas não vêm preenchidas."""
    hoje = hoje or dt.date.today()
    ate = ate or hoje
    de = de or dt.date(ate.year, 1, 1)
    if de > ate:
        de, ate = ate, de
    return de, ate


def _q(valor) -> Decimal:
    return Decimal(valor or 0).quantize(CENT)


def _natureza(tipo: str | None) -> str:
    return "devedora" if grupo_interno(tipo) in {"ativo", "despesa"} else "credora"


def _sinal(debito, credito, natureza: str) -> Decimal:
    debito, credito = _q(debito), _q(credito)
    return debito - credito if natureza == "devedora" else credito - debito


def _casa(prefixo: str, codigo: str) -> bool:
    return bool(prefixo) and cabe_no_prefixo(prefixo, prefixo, codigo)


def _grupos(env) -> list[dict]:
    out = []
    for r in env["fin.grupo_conta"].search(order="prefixo_inicial, nome"):
        row = r._records[0]
        if row.get("deleted_at"):
            continue
        ini = (row.get("prefixo_inicial") or "").strip()
        if not ini:
            continue
        out.append({"id": r.id, "prefixo": ini, "nome": r.nome or "", "pai": r.grupo_pai_id})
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


def _saldos(env, de: dt.date, ate: dt.date) -> dict:
    """Débito e crédito anteriores ao período e os do próprio período, por conta."""
    rows = env.conn.execute(
        """
        SELECT l.conta_id,
               COALESCE(SUM(l.debito)  FILTER (WHERE COALESCE(l.data, m.data) < %s), 0),
               COALESCE(SUM(l.credito) FILTER (WHERE COALESCE(l.data, m.data) < %s), 0),
               COALESCE(SUM(l.debito)  FILTER (WHERE COALESCE(l.data, m.data) >= %s), 0),
               COALESCE(SUM(l.credito) FILTER (WHERE COALESCE(l.data, m.data) >= %s), 0)
          FROM fin_movimento_linha l
          JOIN fin_movimento m ON m.id = l.movimento_id
         WHERE m.estado = 'lancado'
           AND l.conta_id IS NOT NULL
           AND COALESCE(l.data, m.data) <= %s
         GROUP BY l.conta_id
        """,
        (de, de, de, de, ate),
    ).fetchall()
    return {r[0]: {"deb_ant": _q(r[1]), "cred_ant": _q(r[2]), "deb": _q(r[3]), "cred": _q(r[4])} for r in rows}


def _caminho(codigo: str, grupos: list[dict]) -> list[tuple[str, str]]:
    """Grupos que contêm o código, do prefixo mais curto ao mais longo."""
    casam = [g for g in grupos if _casa(g["prefixo"], codigo)]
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


def _emitir(no: dict, nivel: int, campos: tuple[str, ...], linhas: list[dict]) -> None:
    for conta in sorted(no["contas"], key=lambda c: (c["codigo"], c["nome"])):
        if _zerado({k: conta[k] for k in campos}):
            continue
        linhas.append({
            "nivel": nivel, "classe": "conta", "codigo": conta["codigo"], "nome": conta["nome"],
            "grupo": conta.get("grupo") or "", "valores": [conta[k] for k in campos],
            "conta_id": conta.get("id"),
        })
    for chave, filho in sorted(no["filhos"].items(), key=lambda kv: kv[0][0]):
        if not _tem_detalhe(filho, campos):
            continue
        prefixo, nome = chave
        linhas.append({
            "nivel": nivel, "classe": "grupo", "codigo": prefixo, "nome": nome, "grupo": "",
            "valores": [filho["tot"][k] for k in campos],
        })
        _emitir(filho, nivel + 1, campos, linhas)


def _base(env, de, ate) -> tuple[list[dict], list[dict], dict]:
    grupos = _grupos(env)
    contas = _contas(env)
    saldos = _saldos(env, de, ate)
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


def montar_dre(env, de: dt.date, ate: dt.date) -> dict:
    grupos, contas, _saldos_map = _base(env, de, ate)
    usados: set[uuid.UUID] = set()
    linhas: list[dict] = []
    acc: dict[str, Decimal] = {}

    def valor_bloco(conta, natureza: str) -> Decimal:
        return _sinal(conta["deb"], conta["cred"], natureza)

    for bloco in _DRE:
        if "formula" in bloco:
            valor = ZERO
            op = "+"
            for parte in bloco["formula"]:
                if parte in {"+", "-"}:
                    op = parte
                    continue
                valor = valor + acc[parte] if op == "+" else valor - acc[parte]
            acc[bloco["id"]] = valor
            linhas.append(_total(bloco["titulo"], [valor]))
            continue
        natureza = bloco["natureza"]
        itens = []
        for conta in contas:
            if conta["id"] in usados or not any(_casa(p, conta["codigo"]) for p in bloco["prefixos"]):
                continue
            usados.add(conta["id"])
            item = dict(conta)
            item["valor"] = valor_bloco(conta, natureza)
            itens.append(item)
        total = sum((i["valor"] for i in itens), ZERO)
        acc[bloco["id"]] = total
        linhas.append(_total(bloco["titulo"], [total]))
        linhas.extend(_linhas_da_arvore(itens, grupos, ("valor",), nivel=1))

    outras = []
    for conta in contas:
        if conta["id"] in usados or grupo_interno(conta["tipo"]) not in {"receita", "despesa"}:
            continue
        item = dict(conta)
        item["valor"] = _sinal(conta["deb"], conta["cred"], "credora")
        outras.append(item)
    extra = sum((i["valor"] for i in outras if i["valor"] != ZERO), ZERO)
    if extra != ZERO:
        linhas.append(_total("Outras contas de resultado", [extra]))
        linhas.extend(_linhas_da_arvore(outras, grupos, ("valor",), nivel=1))
    resultado = (acc["operacional"] + acc["rec_fin"] - acc["desp_fin"] + acc["nao_op"] + extra)
    linhas.append(_total("Resultado do exercício", [resultado]))
    return _pacote("DRE", "dre", de, ate, ("Valor",), linhas,
                   nota="Receitas pelo saldo credor do período. Deduções, custos e despesas pelo saldo devedor.")


def _secao_balanco(conta: dict) -> str | None:
    codigo = conta["codigo"]
    interno = grupo_interno(conta["tipo"])
    if codigo.startswith(("2.5", "2.7")) or interno == "patrimonio":
        return "pl"
    if interno == "ativo" or codigo.startswith("1"):
        return "ativo"
    if interno == "passivo" or codigo.startswith("2"):
        return "passivo"
    return None


def montar_balanco(env, de: dt.date, ate: dt.date) -> dict:
    grupos, contas, _saldos_map = _base(env, de, ate)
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
    return _pacote("Balanço patrimonial", "balanco", de, ate, ("Saldo",), linhas, nota=nota)


def montar_balancete(env, de: dt.date, ate: dt.date) -> dict:
    grupos, contas, _saldos_map = _base(env, de, ate)
    campos = ("anterior", "deb", "cred", "saldo")
    itens = []
    for conta in contas:
        if conta["anterior"] == ZERO and conta["deb"] == ZERO and conta["cred"] == ZERO:
            continue
        item = dict(conta)
        # No balancete o saldo é devedor: positivo no débito, credor entre parênteses. A coluna fecha.
        item["anterior"] = _sinal(conta["deb_ant"], conta["cred_ant"], "devedora")
        item["saldo"] = _sinal(conta["deb_ant"] + conta["deb"], conta["cred_ant"] + conta["cred"], "devedora")
        itens.append(item)
    linhas = _linhas_da_arvore(itens, grupos, campos)
    deb = sum((c["deb"] for c in itens), ZERO)
    cred = sum((c["cred"] for c in itens), ZERO)
    linhas.append(_total("Total do período", [None, deb, cred, None]))
    fecha = "Débitos e créditos do período conferem." if deb == cred else "Os débitos do período não fecham com os créditos."
    nota = fecha + " Saldo devedor é positivo. Saldo credor aparece entre parênteses."
    return _pacote("Balancete de verificação", "balancete", de, ate,
                   ("Anterior", "Débito", "Crédito", "Saldo"), linhas, nota=nota)


def _eh_caixa(conta: dict) -> bool:
    return conta["tipo"] == "asset_cash" or conta["codigo"].startswith("1.1.01")


def _lancamentos(env, de, ate, ids: list) -> list[dict]:
    if not ids:
        return []
    rows = env.conn.execute(
        """
        SELECT l.conta_id, COALESCE(l.data, m.data), m.id, m.nome, COALESCE(l.nome, m.ref, ''),
               COALESCE(l.debito, 0), COALESCE(l.credito, 0)
          FROM fin_movimento_linha l
          JOIN fin_movimento m ON m.id = l.movimento_id
         WHERE m.estado = 'lancado'
           AND l.conta_id = ANY(%s)
           AND COALESCE(l.data, m.data) >= %s
           AND COALESCE(l.data, m.data) <= %s
         ORDER BY COALESCE(l.data, m.data), m.nome, l.sequencia, l.id
        """,
        (ids, de, ate),
    ).fetchall()
    return [{
        "conta_id": r[0], "data": r[1], "movimento_id": r[2], "documento": r[3] or "",
        "historico": r[4] or "", "debito": _q(r[5]), "credito": _q(r[6]),
    } for r in rows]


def _livros(contas: list[dict], linhas: list[dict]) -> list[dict]:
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
            saida.append({**ln, "saldo": saldo})
        livros.append({
            "conta_id": conta["id"], "codigo": conta["codigo"], "nome": conta["nome"],
            "grupo": conta["grupo"], "anterior": conta["anterior"], "final": saldo, "linhas": saida,
        })
    return livros


def montar_caixa(env, de: dt.date, ate: dt.date) -> dict:
    _grupos_lista, contas, _saldos_map = _base(env, de, ate)
    caixas = [c for c in contas if _eh_caixa(c)]
    livros = _livros(caixas, _lancamentos(env, de, ate, [c["id"] for c in caixas]))
    return _pacote("Livro de caixa", "caixa", de, ate, (), [], livros=livros,
                   nota="Contas de banco e caixa, e as do grupo Disponibilidades (1.1.01). Saldo em natureza devedora.")


def montar_razao(env, de: dt.date, ate: dt.date, conta_id: uuid.UUID | None = None) -> dict:
    _grupos_lista, contas, _saldos_map = _base(env, de, ate)
    if conta_id:
        contas = [c for c in contas if c["id"] == conta_id]
    else:
        contas = [c for c in contas if c["anterior"] != ZERO or c["deb"] != ZERO or c["cred"] != ZERO]
    livros = _livros(contas, _lancamentos(env, de, ate, [c["id"] for c in contas]))
    escolhida = None
    if conta_id:
        achou = env["fin.conta"].browse([conta_id])
        if achou:
            escolhida = {"id": achou.id, "nome": achou.display_name}
    return _pacote("Livro razão", "razao", de, ate, (), [], livros=livros, conta=escolhida,
                   nota="Cada conta abre com o grupo do plano a que o código está vinculado.")


def _pacote(titulo, chave, de, ate, colunas, linhas, *, nota="", livros=None, conta=None) -> dict:
    return {
        "titulo": titulo, "chave": chave, "de": de, "ate": ate, "colunas": colunas,
        "linhas": linhas, "livros": livros or [], "nota": nota, "conta": conta,
    }


def nome_pdf(doc: dict) -> str:
    return f"{doc['titulo']} {doc['de']:%d-%m-%Y} a {doc['ate']:%d-%m-%Y}.pdf"
