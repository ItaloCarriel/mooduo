"""Conciliação dos cards de contas a pagar e a receber com o razão das contas de parceiro, só leitura.

``python -m mooduo contabil conciliacao --empresa <id>`` (pedido do Contador, seção 9.5 de ``a-pagar-a-receber``):

* **Contas de parceiro:** as próprias de cada parceiro (``core.parceiro.conta_pagamento_id`` e
  ``conta_recebimento_id``), os grupos onde elas nascem (``1.1.02.001`` e ``2.1.01.001``) e as contas padrão dos
  papéis "receber" e "pagar" (a da regra contábil da empresa e a do plano padrão: ``1.1.02.001.001`` CLIENTES e
  ``2.1.01.002.003`` DUPLICATA A PAGAR). Assim a FAC lançada na conta padrão de fornecedor entra (D1).
* **Sem compensar (CPC 26 R1, itens 32 a 35):** o saldo de cada parceiro fica do seu lado. Saldo devedor é a receber
  (inclusive o crédito com fornecedor de uma devolução de compra, D3); saldo credor é a pagar (inclusive o crédito do
  cliente). Nunca se abate um parceiro no outro, nem cliente com fornecedor. Dentro do mesmo parceiro e do mesmo grupo
  (clientes ou fornecedores) as contas se somam: a duplicata na conta padrão e o abatimento na conta própria do
  fornecedor são o mesmo título. O detalhe por conta × parceiro vem junto.
* **Parcelas incoerentes:** situação que não bate com ``valor − pago`` (D2).
* **Recebimentos de faturas estornadas:** pagamento ou recebimento em vigor de fatura estornada, com ou sem
  ``fin.parcela_baixa`` (D4). Só lista; o lançamento de correção é decisão do Contador e do Italo.

Nada aqui grava no banco nem cria conta: as contas padrão são procuradas por SQL (``servico.conta`` criaria a que
falta). O comando roda a transação em modo só leitura.
"""

from __future__ import annotations

from decimal import Decimal

ZERO = Decimal("0")
GRUPOS_PARCEIRO = {"receber": "1.1.02.001", "pagar": "2.1.01.001"}
REGRA_DO_PAPEL = {"receber": ("venda_mercadoria", "conta_debito_id"), "pagar": ("compra_mercadoria", "conta_credito_id")}
TIPOS_FATURA = ("venda", "compra", "devolucao_venda", "devolucao_compra")
LIMITE = 500


def _d(v) -> Decimal:
    return Decimal(str(v or 0)).quantize(Decimal("0.01"))


def _s(v) -> str:
    return str(_d(v))


# --------------------------------------------------------------------------- contas de parceiro
def contas_padrao_dos_papeis(env) -> dict:
    """{papel: [ids]} das contas padrão de "receber" e "pagar": a da regra contábil ativa da empresa e a do plano
    padrão (``servico.CONTAS``), da empresa ou compartilhada. Só lê."""
    from .servico import CONTAS

    cid = env.company_id
    out = {}
    for papel, (regra, coluna) in REGRA_DO_PAPEL.items():
        ids = set()
        try:
            for (conta_id,) in env.conn.execute(
                    f"""SELECT {coluna} FROM fin_regra_contabil
                         WHERE company_id = %s AND codigo = %s AND ativo AND deleted_at IS NULL AND {coluna} IS NOT NULL""",
                    (cid, regra)).fetchall():
                ids.add(conta_id)
        except Exception:  # noqa: BLE001 — banco sem a tabela de regras: vale só o plano padrão
            pass
        codigo = CONTAS[papel][0]
        for (conta_id,) in env.conn.execute(
                "SELECT id FROM fin_conta WHERE codigo = %s AND (company_id = %s OR company_id IS NULL)",
                (codigo, cid)).fetchall():
            ids.add(conta_id)
        out[papel] = sorted(ids, key=str)
    return out


def contas_de_parceiro(env) -> dict:
    """{conta_id: {"codigo", "nome", "origem": [...]}} de todas as contas de parceiro visíveis na empresa."""
    cid = env.company_id
    contas: dict = {}

    def marca(conta_id, origem):
        if conta_id:
            contas.setdefault(conta_id, set()).add(origem)

    for papel, ids in contas_padrao_dos_papeis(env).items():
        for i in ids:
            marca(i, f"padrao_{papel}")
    for pag, rec in env.conn.execute(
            """SELECT conta_pagamento_id, conta_recebimento_id FROM core_parceiro
                WHERE (company_id = %s OR company_id IS NULL)
                  AND (conta_pagamento_id IS NOT NULL OR conta_recebimento_id IS NOT NULL)""", (cid,)).fetchall():
        marca(pag, "parceiro_pagar")
        marca(rec, "parceiro_receber")
    for papel, grupo in GRUPOS_PARCEIRO.items():
        for (conta_id,) in env.conn.execute(
                "SELECT id FROM fin_conta WHERE codigo LIKE %s AND (company_id = %s OR company_id IS NULL)",
                (grupo + "%", cid)).fetchall():
            marca(conta_id, f"grupo_{papel}")
    if not contas:
        return {}
    rows = env.conn.execute("SELECT id, codigo, nome FROM fin_conta WHERE id = ANY(%s)", (list(contas),)).fetchall()
    return {r[0]: {"codigo": r[1], "nome": r[2], "origem": sorted(contas[r[0]])} for r in rows}


# --------------------------------------------------------------------------- razão por parceiro
def grupo_da_conta(codigo: str | None, origem) -> str:
    """``clientes`` (ativo, a receber) ou ``fornecedores`` (passivo, a pagar): pelo código; sem código, pela origem."""
    if (codigo or "").startswith("1."):
        return "clientes"
    if (codigo or "").startswith("2."):
        return "fornecedores"
    return "clientes" if any("receber" in o for o in origem) else "fornecedores"


def saldos_por_parceiro(env, contas: dict) -> dict:
    """Saldos do razão nos documentos lançados, por parceiro, separados em devedores e credores.

    O saldo de um parceiro soma só as contas do mesmo grupo (as de clientes entre si, as de fornecedores entre si):
    a duplicata lançada na conta padrão e o abatimento lançado na conta própria do mesmo fornecedor são o mesmo
    título. Nunca se compensa um parceiro com outro, nem cliente com fornecedor (CPC 26 R1, itens 32 a 35): o saldo
    devedor de fornecedor fica a receber e o saldo credor de cliente fica a pagar. ``detalhe_por_conta`` traz cada
    par conta × parceiro."""
    if not contas:
        return {"devedores": [], "credores": [], "zerados": 0, "detalhe_por_conta": []}
    rows = env.conn.execute(
        """SELECT l.conta_id, l.parceiro_id, p.nome, COALESCE(SUM(l.debito), 0), COALESCE(SUM(l.credito), 0)
             FROM fin_movimento_linha l
             JOIN fin_movimento m ON m.id = l.movimento_id
             LEFT JOIN core_parceiro p ON p.id = l.parceiro_id
            WHERE m.company_id = %s AND m.estado = 'lancado' AND l.conta_id = ANY(%s)
              AND COALESCE(l.tipo_linha, '') NOT IN ('secao', 'nota')
            GROUP BY l.conta_id, l.parceiro_id, p.nome""", (env.company_id, list(contas))).fetchall()
    detalhe, por_parceiro = [], {}
    for conta_id, parceiro_id, parceiro_nome, deb, cred in rows:
        info = contas[conta_id]
        saldo = _d(deb) - _d(cred)
        grupo = grupo_da_conta(info["codigo"], info["origem"])
        linha = {"conta_id": str(conta_id), "conta": info["codigo"], "conta_nome": info["nome"],
                 "origem_conta": info["origem"], "grupo": grupo,
                 "parceiro_id": str(parceiro_id) if parceiro_id else None,
                 "parceiro": parceiro_nome or "(sem parceiro na linha)",
                 "debito": _s(deb), "credito": _s(cred), "saldo": _s(saldo)}
        detalhe.append(linha)
        chave = (grupo, linha["parceiro_id"])
        acc = por_parceiro.setdefault(chave, {"grupo": grupo, "parceiro_id": linha["parceiro_id"],
                                              "parceiro": linha["parceiro"], "debito": ZERO, "credito": ZERO,
                                              "contas": []})
        acc["debito"] += _d(deb)
        acc["credito"] += _d(cred)
        acc["contas"].append({"conta": info["codigo"], "debito": _s(deb), "credito": _s(cred), "saldo": _s(saldo)})
    devedores, credores, zerados = [], [], 0
    for acc in por_parceiro.values():
        saldo = acc["debito"] - acc["credito"]
        item = {**acc, "debito": _s(acc["debito"]), "credito": _s(acc["credito"]), "saldo": str(abs(saldo)),
                "contas": sorted(acc["contas"], key=lambda c: c["conta"] or "")}
        if saldo > 0:
            devedores.append(item)
        elif saldo < 0:
            credores.append(item)
        else:
            zerados += 1
    chave = lambda x: (x["grupo"], x["parceiro"])  # noqa: E731
    return {"devedores": sorted(devedores, key=chave), "credores": sorted(credores, key=chave), "zerados": zerados,
            "detalhe_por_conta": sorted(detalhe, key=lambda x: (x["conta"] or "", x["parceiro"]))}


def _soma(itens, grupo=None) -> Decimal:
    return sum((Decimal(x["saldo"]) for x in itens if grupo is None or x["grupo"] == grupo), ZERO)


# --------------------------------------------------------------------------- parcelas
def motivo_incoerencia(situacao: str | None, valor, pago, saldo=None) -> str | None:
    """Por que a situação da parcela não bate com ``valor − pago`` (``None`` se bate). Cancelada sempre bate."""
    if situacao == "cancelada":
        return None
    resta = _d(valor) - _d(pago)
    if situacao == "paga" and resta > 0:
        return "paga com valor − pago > 0"
    if situacao == "aberta" and _d(valor) > 0 and resta <= 0:
        return "aberta com valor − pago <= 0"
    if saldo is not None:
        if situacao == "aberta" and _d(saldo) != max(resta, ZERO):
            return "saldo diferente de valor − pago"
        if situacao != "aberta" and _d(saldo) != 0:
            return "saldo diferente de zero fora de aberta"
    return None


def parcelas_incoerentes(env) -> list[dict]:
    """Parcelas de documentos lançados cuja situação não bate com ``valor − pago`` (ou cujo saldo não bate)."""
    rows = env.conn.execute(
        """SELECT p.id, m.id, m.nome, m.tipo, m.estornado, m.estorno_de IS NOT NULL, p.numero, p.vencimento,
                  p.valor, p.pago, p.saldo, p.situacao,
                  (SELECT COALESCE(SUM(b.valor), 0) FROM fin_parcela_baixa b WHERE b.parcela_id = p.id AND NOT b.estornada),
                  (SELECT string_agg(DISTINCT pm.nome, ', ') FROM fin_movimento_linha l
                     JOIN fin_movimento pm ON pm.id = l.pagamento_id WHERE l.parcela_id = p.id)
             FROM fin_parcela p JOIN fin_movimento m ON m.id = p.movimento_id
            WHERE p.company_id = %s AND m.estado = 'lancado'
            ORDER BY m.nome, p.numero""", (env.company_id,)).fetchall()
    out = []
    for (pid, mid, nome, tipo, estornado, e_estorno, numero, venc, valor, pago, saldo, situacao, baixas,
         pagamento_linha) in rows:
        motivo = motivo_incoerencia(situacao, valor, pago, saldo)
        if motivo:
            out.append({"parcela_id": str(pid), "movimento_id": str(mid), "documento": nome, "tipo": tipo,
                        "documento_estornado": bool(estornado), "documento_de_estorno": bool(e_estorno),
                        "numero": numero, "vencimento": str(venc) if venc else None, "valor": _s(valor),
                        "pago": _s(pago), "saldo": _s(saldo), "situacao": situacao,
                        "valor_menos_pago": _s(_d(valor) - _d(pago)), "baixas": _s(baixas),
                        "pagamento_na_linha": pagamento_linha, "motivo": motivo})
    return out


# --------------------------------------------------------------------------- pagamentos de fatura estornada
def _em_vigor(pag) -> bool:
    return bool(pag) and pag.estado == "lancado" and not pag.estornado and not pag.estorno_de and not pag.devolucao_de_id \
        and (pag.origem or "") != "Comissão"


def pagamentos_sem_baixa(env, mov) -> list:
    """Pagamentos ou recebimentos em vigor da fatura que **não** deixaram ``fin.parcela_baixa`` viva nela.

    São os que o estorno da fatura não acha (``_pagamentos_da_fatura`` só segue a baixa): o recebimento antigo, o do
    PDV ou o do extrato. Acha pelo vínculo da linha (``fin.movimento_linha.pagamento_id``) e pelo lançamento de
    pagamento com ``origem`` = nome da fatura (``pagar_ou_receber`` grava assim)."""
    if not mov or mov.tipo not in TIPOS_FATURA or mov.estorno_de:
        return []
    ids = set()
    for (pid,) in env.conn.execute(
            "SELECT DISTINCT pagamento_id FROM fin_movimento_linha WHERE movimento_id = %s AND pagamento_id IS NOT NULL",
            (mov.id,)).fetchall():
        ids.add(pid)
    if mov.nome:
        for (pid,) in env.conn.execute(
                """SELECT id FROM fin_movimento WHERE company_id = %s AND tipo = 'lancamento' AND origem = %s
                      AND (ref LIKE 'Recebimento — %%' OR ref LIKE 'Pagamento — %%')""",
                (env.company_id, mov.nome)).fetchall():
            ids.add(pid)
    ids.discard(mov.id)
    if not ids:
        return []
    com_baixa = {r[0] for r in env.conn.execute(
        """SELECT DISTINCT b.pagamento_id FROM fin_parcela_baixa b JOIN fin_parcela p ON p.id = b.parcela_id
            WHERE p.movimento_id = %s AND NOT b.estornada AND b.pagamento_id = ANY(%s)""", (mov.id, list(ids))).fetchall()}
    out = []
    for pid in sorted(ids - com_baixa, key=str):
        pag = env["fin.movimento"].browse([pid])
        if _em_vigor(pag):
            out.append(pag)
    return out


def aviso_pagamentos_sem_baixa(pags) -> str:
    """Texto do aviso do estorno (e da narração do documento de estorno)."""
    if not pags:
        return ""
    separadores = str.maketrans(",.", ".,")
    itens = ", ".join(f"{p.nome} (R$ {format(_d(p.valor_total), ',.2f').translate(separadores)})" for p in pags)
    return (f"Atenção: {itens} sem baixa na parcela não foi estornado junto. Nenhum lançamento automático foi feito: "
            "o tratamento (crédito do cliente ou devolução do dinheiro) depende da decisão do Contador/Italo.")


def recebimentos_de_faturas_estornadas(env) -> list[dict]:
    """Pagamentos e recebimentos em vigor de faturas estornadas, com ou sem baixa viva."""
    out = []
    rows = env.conn.execute(
        """SELECT id FROM fin_movimento WHERE company_id = %s AND estornado AND estado = 'lancado'
              AND estorno_de IS NULL AND tipo = ANY(%s) ORDER BY nome""", (env.company_id, list(TIPOS_FATURA))).fetchall()
    for (fid,) in rows:
        fat = env["fin.movimento"].browse([fid])
        sem = {p.id for p in pagamentos_sem_baixa(env, fat)}
        com = [r[0] for r in env.conn.execute(
            """SELECT DISTINCT b.pagamento_id FROM fin_parcela_baixa b JOIN fin_parcela p ON p.id = b.parcela_id
                WHERE p.movimento_id = %s AND NOT b.estornada""", (fid,)).fetchall()]
        estorno = env.conn.execute(
            "SELECT nome FROM fin_movimento WHERE estorno_de = %s ORDER BY nome LIMIT 1", (fid,)).fetchone()
        for pid in sorted(sem | set(com), key=str):
            pag = env["fin.movimento"].browse([pid])
            if not _em_vigor(pag):
                continue
            linhas = env.conn.execute(
                """SELECT c.codigo, COALESCE(SUM(l.debito), 0), COALESCE(SUM(l.credito), 0)
                     FROM fin_movimento_linha l JOIN fin_conta c ON c.id = l.conta_id
                    WHERE l.movimento_id = %s GROUP BY c.codigo ORDER BY c.codigo""", (pid,)).fetchall()
            out.append({"fatura": fat.nome, "fatura_id": str(fid), "tipo_fatura": fat.tipo,
                        "estorno": estorno[0] if estorno else None, "pagamento": pag.nome, "pagamento_id": str(pid),
                        "data": str(pag.data) if pag.data else None, "valor": _s(pag.valor_total),
                        "com_baixa": pid not in sem,
                        "partidas": [{"conta": c, "debito": _s(d), "credito": _s(k)} for c, d, k in linhas]})
    return out


# --------------------------------------------------------------------------- relatório
def conciliar(env, cid, a=None) -> dict:
    """Relatório completo da empresa ativa. Só lê."""
    from .servico import contas_em_aberto

    contas = contas_de_parceiro(env)
    saldos = saldos_por_parceiro(env, contas)
    cards = contas_em_aberto(env)
    razao_receber = _soma(saldos["devedores"])
    razao_pagar = _soma(saldos["credores"])
    incoerentes = parcelas_incoerentes(env)
    estornadas = recebimentos_de_faturas_estornadas(env)
    return {
        "empresa_id": str(cid), "acao": "conciliacao", "aplicado": False, "so_leitura": True,
        "contas_de_parceiro": sorted(({"conta_id": str(k), **v} for k, v in contas.items()),
                                     key=lambda x: x["codigo"] or "")[:LIMITE],
        "contas_de_parceiro_total": len(contas),
        "resumo": {
            "card_receber": _s(cards["receber"]["total"]), "card_receber_parcelas": cards["receber"]["quantidade"],
            "razao_receber_saldos_devedores": _s(razao_receber),
            "razao_receber_de_clientes": _s(_soma(saldos["devedores"], "clientes")),
            "razao_receber_de_fornecedores": _s(_soma(saldos["devedores"], "fornecedores")),
            "diferenca_receber": _s(_d(cards["receber"]["total"]) - razao_receber),
            "card_pagar": _s(cards["pagar"]["total"]), "card_pagar_parcelas": cards["pagar"]["quantidade"],
            "razao_pagar_saldos_credores": _s(razao_pagar),
            "razao_pagar_a_fornecedores": _s(_soma(saldos["credores"], "fornecedores")),
            "razao_pagar_a_clientes": _s(_soma(saldos["credores"], "clientes")),
            "diferenca_pagar": _s(_d(cards["pagar"]["total"]) - razao_pagar),
            "parcelas_incoerentes": len(incoerentes),
            "valor_menos_pago_das_incoerentes": _s(sum((Decimal(x["valor_menos_pago"]) for x in incoerentes), ZERO)),
            "recebimentos_de_faturas_estornadas": len(estornadas),
            "recebimentos_sem_baixa": sum(1 for x in estornadas if not x["com_baixa"]),
        },
        "saldos_devedores": saldos["devedores"][:LIMITE], "saldos_credores": saldos["credores"][:LIMITE],
        "parceiros_zerados": saldos["zerados"],
        "detalhe_por_conta": saldos["detalhe_por_conta"][:LIMITE],
        "parcelas_incoerentes": incoerentes[:LIMITE],
        "recebimentos_de_faturas_estornadas": estornadas[:LIMITE],
        "observacao": "Saldos sem compensação (CPC 26 R1, itens 32 a 35). Nenhuma correção é feita por este comando.",
    }
