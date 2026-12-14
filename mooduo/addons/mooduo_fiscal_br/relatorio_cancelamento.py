"""Relatório (só leitura) da data de cancelamento dos documentos fiscais — etapa 6a, spec do Fiscal §6.

Lista, por empresa, as canceladas com a origem da data (``retorno``, ``estimada``, ``local``) e as canceladas que
continuam sem data, com a razão: ``sem_evento``, ``antes_da_emissao`` ou ``xml_ilegivel``. Não grava nada.
"""

from __future__ import annotations

from mooduo import clock

from .cancelamento import EVENTOS_CANCELAMENTO, instante_emissao
from .repositorio import XmlIlegivel, instante_cancelamento


def _eventos(env, cid, doc) -> list[tuple]:
    tipos = list(EVENTOS_CANCELAMENTO.get(doc[2] or "", ()))
    if not tipos:
        return []
    chaves = [c for c in (doc[3], doc[4]) if c]
    return env.conn.execute(
        """SELECT tp_evento, momento, xml FROM fiscal_evento
            WHERE company_id = %s AND documento = %s AND chave = ANY(%s) AND tp_evento = ANY(%s)
            ORDER BY momento, id""", (cid, doc[2], chaves, tipos)).fetchall()


def _estado_mov(estado, estornado) -> str:
    if estornado:
        return "estornada"
    return {"lancado": "lancada", "cancelado": "cancelada", "rascunho": "rascunho"}.get(estado or "", estado or "?")


def estado_da_origem(env, cid, modelo, origem_id) -> dict:
    """Estado da origem da nota (só leitura): a fatura (fin.movimento) e a venda do PDV (pos.venda) estão lançadas,
    estornadas ou canceladas. É o que o Contador precisa ver para cada cancelada sem_evento."""
    saida = {"origem_modelo": modelo, "origem_id": str(origem_id) if origem_id else None,
             "fatura": None, "venda_pdv": None}
    if not modelo or not origem_id:
        return {**saida, "nota": "nota sem origem registrada"}
    if modelo == "fin.movimento":
        r = env.conn.execute("SELECT nome, estado, estornado FROM fin_movimento WHERE company_id = %s AND id::text = %s",
                             (cid, str(origem_id))).fetchone()
        saida["fatura"] = {"nome": r[0], "estado": _estado_mov(r[1], r[2])} if r else {"estado": "nao_encontrada"}
    elif modelo == "pos.venda":
        existe = env.conn.execute("SELECT to_regclass('pos_venda') IS NOT NULL").fetchone()[0]
        r = env.conn.execute(
            """SELECT v.estado, m.nome, m.estado, m.estornado
                 FROM pos_venda v LEFT JOIN fin_movimento m ON m.id = v.movimento_id AND m.company_id = v.company_id
                WHERE v.company_id = %s AND v.id::text = %s""", (cid, str(origem_id))).fetchone() if existe else None
        if r:
            saida["venda_pdv"] = {"estado": r[0]}
            saida["fatura"] = {"nome": r[1], "estado": _estado_mov(r[2], r[3])} if r[1] else None
        else:
            saida["venda_pdv"] = {"estado": "nao_encontrada"}
    else:
        saida["nota"] = "origem de outro modelo"
    return saida


def relatorio(env, cid) -> dict:
    rows = env.conn.execute(
        """SELECT id, company_id, documento, chave, chave_acesso, ambiente, tp_emis, situacao, motivo,
                  atualizado_em, data_documento, data_cancelamento, data_cancelamento_origem, xml_autorizado,
                  origem_modelo, origem_id
             FROM fiscal_emitido
            WHERE company_id = %s AND situacao = 'cancelada'
            ORDER BY documento, chave""", (cid,)).fetchall()
    preenchidas, sem_data = [], []
    por_origem: dict[str, int] = {}
    for r in rows:
        (_id, _cid, documento, chave, _ca, ambiente, tp_emis, _sit, motivo, atualizado, data_doc, dcanc, origem,
         xml_aut, origem_modelo, origem_id) = r
        base = {"documento": documento, "chave": chave, "ambiente": ambiente, "tp_emis": tp_emis,
                "motivo": motivo, "atualizado_em": str(atualizado) if atualizado else None,
                "data_documento": str(data_doc) if data_doc else None}
        if dcanc is not None:
            local = clock.local(dcanc, env)
            por_origem[origem] = por_origem.get(origem, 0) + 1
            preenchidas.append({**base, "data_cancelamento": dcanc.isoformat(), "origem": origem,
                                "data_local": local.date().isoformat()})
            continue
        eventos = _eventos(env, cid, r)
        if not eventos:
            razao = "sem_evento"
        else:
            ilegivel = False
            instantes = []
            for _tp, momento, xml in eventos:
                try:
                    inst = instante_cancelamento(documento, xml)
                except XmlIlegivel:
                    ilegivel = True
                    continue
                except ValueError:          # sem TZD: não é data legível
                    continue
                if inst is not None:
                    instantes.append(inst)
            emissao = instante_emissao(xml_aut)
            if instantes and emissao is not None and min(instantes) < emissao:
                razao = "antes_da_emissao"
            elif ilegivel and not instantes:
                razao = "xml_ilegivel"
            else:
                # evento existe mas sem data legível: o backfill usaria o momento (estimada). Se continua NULL,
                # o backfill ainda não rodou ou a data foi recusada.
                razao = "evento_sem_data_legivel"
        item = {**base, "razao": razao, "eventos": len(eventos)}
        if razao == "sem_evento":
            item["estado_da_origem"] = estado_da_origem(env, cid, origem_modelo, origem_id)
        sem_data.append(item)
    return {
        "empresa_id": str(cid),
        "canceladas": len(rows),
        "com_data": len(preenchidas),
        "sem_data": len(sem_data),
        "por_origem": por_origem,
        "preenchidas": preenchidas,
        "sem_data_detalhe": sem_data,
    }
