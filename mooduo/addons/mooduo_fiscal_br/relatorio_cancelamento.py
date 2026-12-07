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


def relatorio(env, cid) -> dict:
    rows = env.conn.execute(
        """SELECT id, company_id, documento, chave, chave_acesso, ambiente, tp_emis, situacao, motivo,
                  atualizado_em, data_documento, data_cancelamento, data_cancelamento_origem, xml_autorizado
             FROM fiscal_emitido
            WHERE company_id = %s AND situacao = 'cancelada'
            ORDER BY documento, chave""", (cid,)).fetchall()
    preenchidas, sem_data = [], []
    por_origem: dict[str, int] = {}
    for r in rows:
        (_id, _cid, documento, chave, _ca, ambiente, tp_emis, _sit, motivo, atualizado, data_doc, dcanc, origem,
         xml_aut) = r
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
        sem_data.append({**base, "razao": razao, "eventos": len(eventos)})
    return {
        "empresa_id": str(cid),
        "canceladas": len(rows),
        "com_data": len(preenchidas),
        "sem_data": len(sem_data),
        "por_origem": por_origem,
        "preenchidas": preenchidas,
        "sem_data_detalhe": sem_data,
    }
