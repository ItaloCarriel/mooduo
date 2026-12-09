"""Mensagens e atividades: o chatter dos registros (mensagens, notas internas, anexos e seguidores), atividades com prazo
e responsável e planos de atividades. Equivale ao ``mail`` do Odoo (etapas M0, M1, M4 e M5 do plano de mensagens).

Uso nos módulos::

    from mooduo.addons.mooduo_mensagens import servico as M
    M.nota(env, "svc.ordem", os_id, "Cliente avisado por telefone")
"""

from . import atividades, canais, legado, models, planos  # noqa: F401
