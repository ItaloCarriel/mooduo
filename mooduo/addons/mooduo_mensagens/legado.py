"""Espelho do histórico antigo da O.S.: cada ``svc.evento``/``svc.anexo`` novo é copiado para o fio da O.S. na mesma
transação (o Serviços continua gravando nas tabelas antigas, que o NFS-e, a conferência de fotos e a tela de anexos
ainda leem). Falha aqui nunca derruba a gravação: fica num savepoint, vai para o log e a cópia é refeita ao abrir a conversa.
"""

from __future__ import annotations

import logging

from mooduo.orm.registry import post_write_hooks

from .acesso import instalado

log = logging.getLogger("mooduo.mensagens")
_LEGADO = {"svc.evento", "svc.anexo"}


def depois_de_gravar(rs, action) -> None:
    if getattr(rs, "_name", "") in _LEGADO and action == "criado" and rs._records and instalado(rs.env):
        _espelhar_legado(rs)


def _espelhar_legado(rs) -> None:
    ordens = {r.get("ordem_id") for r in rs._records if r.get("ordem_id")}
    try:
        with rs.env.conn.transaction():
            for oid in ordens:
                rs.env.conn.execute("SELECT msg_migrar_legado_servicos(%s)", (oid,))
    except Exception:  # noqa: BLE001 — a cópia é refeita ao abrir o chatter da O.S.
        log.warning("histórico da OS não copiado para o fio agora", exc_info=True)


if depois_de_gravar not in post_write_hooks:
    post_write_hooks.append(depois_de_gravar)
