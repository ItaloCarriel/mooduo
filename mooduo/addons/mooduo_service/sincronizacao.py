"""Sincronização do Serviços com a nuvem: só as empresas de ramos que se registram publicam eventos.

Os modelos de agenda e comanda do Serviços têm colunas de sincronização e ``_sync_publish``, mas cada evento só nasce se a
empresa for de um ramo registrado em ``ATIVIDADES_QUE_SINCRONIZAM`` (``servicos.salao`` e ``servicos.barbearia`` se registram
nos módulos deles). Oficina, assistência técnica e pet shop continuam como antes: nada é publicado e nada muda para elas.

* A linha embutida (item, checklist, técnico, apontamento, aprovação) viaja dentro do evento da OS; quando ela muda, a OS
  é regravada para o evento levar a linha nova (``_sync_pai`` nos modelos filhos, tratado em ``mooduo_sync``).
* ``publicar_existentes`` manda os registros que já existiam quando o ramo passou a sincronizar.
"""

from __future__ import annotations

import time

# Atividades (ramo do cadastro da empresa) que publicam eventos. Os módulos de ramo acrescentam a sua ao carregar.
ATIVIDADES_QUE_SINCRONIZAM: set[str] = set()

# Modelos raiz publicados (as linhas embutidas viajam dentro deles).
MODELOS_PUBLICADOS = ("svc.tipo", "svc.situacao", "svc.recurso", "svc.agendamento", "svc.ordem")

_cache: dict = {}
_TTL = 10.0


def limpar_cache() -> None:
    _cache.clear()


def empresa_sincroniza(env, company_id) -> bool:
    """A empresa é de um ramo que publica eventos? (Cache curto: a regravação de um registro consulta a cada escrita.)"""
    if not ATIVIDADES_QUE_SINCRONIZAM or company_id is None:
        return False
    agora = time.monotonic()
    hit = _cache.get(company_id)
    if hit and agora - hit[0] < _TTL:
        return hit[1]
    row = env.conn.execute("SELECT atividade FROM core_company WHERE id = %s", (company_id,)).fetchone()
    ok = bool(row and row[0] in ATIVIDADES_QUE_SINCRONIZAM)
    _cache[company_id] = (agora, ok)
    return ok


def publicar_existentes(env) -> dict:
    """Publica o que a empresa ativa já tinha antes de sincronizar (tipos, cadeiras, agenda e comandas).

    Registro que já tem evento na outbox não é enviado de novo. Devolve ``{modelo: quantidade enviada}``.
    """
    from mooduo.addons.mooduo_sync.models import _outbox_hook
    from mooduo.orm import Filter

    enviados: dict = {}
    if env.company_id is None or not empresa_sincroniza(env, env.company_id):
        return enviados
    for modelo in MODELOS_PUBLICADOS:
        ja = {r[0] for r in env.conn.execute(
            "SELECT aggregate_id FROM sync_outbox WHERE company_id = %s AND aggregate_type = %s",
            (env.company_id, modelo)).fetchall()}
        faltam = [r.id for r in env[modelo].search(Filter.TRUE, limit=100000) if r.id not in ja]
        if faltam:
            _outbox_hook(env[modelo].browse(faltam), "criado")
        enviados[modelo] = len(faltam)
    return enviados
